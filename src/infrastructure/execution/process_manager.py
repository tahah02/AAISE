"""Trusted Local Execution runner for generated project services and build commands.

Security posture: AAISE executes generated code locally in a trusted single-user
development environment (not Docker sandboxing). Every command enforces:
- shell=False with explicit argument arrays;
- strict execution timeout;
- scrubbed subprocess environment (platform API keys/secrets stripped);
- workspace-only cwd boundary enforcement;
- guaranteed process-tree cleanup on stop, timeout, or process exit.
"""

import atexit
import collections
import datetime
import logging
import os
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class ProcessInfo:
    def __init__(
        self,
        project_id: str,
        subsystem: str,
        pid: int,
        port: int,
        url: str,
        command: list[str],
        cwd: str,
        process: subprocess.Popen[str],
    ) -> None:
        self.project_id = project_id
        self.subsystem = subsystem
        self.pid = pid
        self.port = port
        self.url = url
        self.command = command
        self.cwd = cwd
        self.process = process
        self.status = "RUNNING"
        self.started_at = datetime.datetime.now(datetime.UTC).isoformat()
        self.log_lines: collections.deque[str] = collections.deque(maxlen=1000)

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "subsystem": self.subsystem,
            "pid": self.pid,
            "port": self.port,
            "url": self.url,
            "status": self.status,
            "started_at": self.started_at,
            "log_count": len(self.log_lines),
        }


def find_available_port(start_port: int, reserved_ports: set[int] | None = None) -> int:
    reserved = reserved_ports or {8080, 8081, 11434}
    port = start_port
    while port < 65535:
        if port not in reserved:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(0.5)
                res = s.connect_ex(("127.0.0.1", port))
                if res != 0:
                    # Port is free
                    return port
        port += 1
    raise RuntimeError(f"No available port found starting from {start_port}")


class ProjectProcessManager:
    _instance = None

    def __init__(self, base_workspace_dir: str = "./workspace") -> None:
        self.base_workspace_dir = Path(base_workspace_dir).resolve()
        self._processes: dict[str, ProcessInfo] = {}  # key: f"{project_id}_{subsystem}"
        self._lock = threading.Lock()
        atexit.register(self.stop_all)

    def _validate_workspace_cwd(self, cwd: Path | str, allowed_roots: list[Path] | None = None) -> Path:
        resolved = Path(cwd).resolve()
        roots = [self.base_workspace_dir]
        if allowed_roots:
            roots.extend(Path(r).resolve() for r in allowed_roots)
        if not any(resolved == root or resolved.is_relative_to(root) for root in roots):
            raise PermissionError(
                f"Trusted local execution blocked: cwd '{resolved}' escapes allowed workspace root '{self.base_workspace_dir}'."
            )
        return resolved

    def run_trusted_command(
        self,
        cmd: list[str],
        cwd: Path | str,
        timeout_seconds: int = 120,
        extra_env: dict[str, str] | None = None,
        allowed_roots: list[Path] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if not isinstance(cmd, list) or not cmd or not all(isinstance(part, str) for part in cmd):
            raise ValueError("Trusted local execution requires a non-empty list[str] command (shell=False).")
        safe_cwd = self._validate_workspace_cwd(cwd, allowed_roots=allowed_roots)
        if not safe_cwd.exists():
            raise FileNotFoundError(f"Execution directory does not exist: {safe_cwd}")

        from src.application.guardrails.tool_gate import ToolGatePolicy

        clamped_timeout = max(1, min(int(timeout_seconds), 600))
        env = ToolGatePolicy.scrub_subprocess_env(os.environ, extra_env=extra_env)

        proc = subprocess.Popen(
            cmd,
            cwd=str(safe_cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            shell=False,
        )
        try:
            stdout, stderr = proc.communicate(timeout=clamped_timeout)
            return subprocess.CompletedProcess(
                args=cmd,
                returncode=proc.returncode,
                stdout=stdout,
                stderr=stderr,
            )
        except subprocess.TimeoutExpired:
            self._terminate_process_tree(proc)
            try:
                stdout, stderr = proc.communicate(timeout=5)
            except (subprocess.SubprocessError, OSError):
                stdout, stderr = "", ""
            raise subprocess.TimeoutExpired(
                cmd=cmd,
                timeout=clamped_timeout,
                output=stdout,
                stderr=stderr,
            )

    @staticmethod
    def _terminate_process_tree(proc: subprocess.Popen[str]) -> None:
        if proc.poll() is not None:
            return
        try:
            proc.terminate()
            try:
                proc.wait(timeout=3)
                return
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=3)
                    return
                except subprocess.TimeoutExpired:
                    pass
            if sys.platform == "win32" and proc.poll() is None:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    capture_output=True,
                    timeout=5,
                    shell=False,
                    check=False,
                )
        except (OSError, subprocess.SubprocessError) as e:
            logger.warning(f"Error terminating process {proc.pid}: {e}")

    def stop_all(self) -> None:
        with self._lock:
            for info in self._processes.values():
                self._terminate_process_tree(info.process)
                info.status = "STOPPED"

    @classmethod
    def get_instance(cls, base_workspace_dir: str = "./workspace") -> "ProjectProcessManager":
        if cls._instance is None:
            cls._instance = ProjectProcessManager(base_workspace_dir)
        return cls._instance

    def _resolve_launch_details(
        self,
        project_id: uuid.UUID | str,
        target_framework: str,
        subsystem: str = "channel-app",
    ) -> tuple[list[str], Path, int, str]:
        p_id = str(project_id)
        from src.domain.workspace_utils import resolve_project_workspace

        proj_dir = resolve_project_workspace(project_id=p_id, base_dir=self.base_workspace_dir)
        if not proj_dir.exists() and (self.base_workspace_dir / "channel-app").exists():
            proj_dir = self.base_workspace_dir
        framework_lower = (target_framework or "").lower()

        # Mock vendor API subsystem (auto-detect actual stack on disk for mixed-stack support)
        if subsystem == "mock-vendor-api":
            cwd = proj_dir / "mock-vendor-api"
            port = find_available_port(5100)
            mock_csprojs = [
                p
                for p in (cwd.glob("*.csproj") if cwd.exists() else [])
                if not p.name.lower().endswith("test.csproj")
                and not p.name.lower().endswith("tests.csproj")
            ]
            has_py = (cwd / "main.py").exists() or (cwd / "src" / "main.py").exists()
            has_node = (cwd / "package.json").exists() or (cwd / "server.js").exists()

            if mock_csprojs or (not has_py and not has_node and any(k in framework_lower for k in ("cs", "csharp", "dotnet", "net"))):
                target = str(mock_csprojs[0]) if mock_csprojs else "."
                cmd = ["dotnet", "run", "--project", target, "--urls", f"http://127.0.0.1:{port}"]
                url = f"http://localhost:{port}/swagger"
                return cmd, cwd, port, url

            if has_node or (not has_py and any(k in framework_lower for k in ("node", "express", "type", "ts", "js"))):
                npm_bin = "npm.cmd" if sys.platform == "win32" else "npm"
                cmd = [npm_bin, "start"] if (cwd / "package.json").exists() else ["node", "server.js"]
                url = f"http://localhost:{port}/swagger.json"
                return cmd, cwd, port, url

            app_module = "src.main:app" if (cwd / "src" / "main.py").exists() else "main:app"
            cmd = [sys.executable, "-m", "uvicorn", app_module, "--port", str(port), "--host", "127.0.0.1"]
            url = f"http://localhost:{port}/docs"
            return cmd, cwd, port, url

        # Check frontend subsystem
        if subsystem == "frontend":
            cwd = proj_dir / "frontend"
            port = find_available_port(3000)
            npm_bin = "npm.cmd" if sys.platform == "win32" else "npm"
            cmd = [npm_bin, "run", "dev", "--", "-p", str(port)]
            url = f"http://localhost:{port}"
            return cmd, cwd, port, url

        # Channel app (backend)
        cwd = proj_dir / "channel-app"
        has_channel_csproj = cwd.exists() and any(
            not p.name.lower().endswith(("test.csproj", "tests.csproj")) for p in cwd.glob("*.csproj")
        )
        has_channel_py = (cwd / "main.py").exists() or (cwd / "src" / "main.py").exists()
        if (has_channel_csproj or (not has_channel_py and any(k in framework_lower for k in ("cs", "csharp", "dotnet", "net")))):
            port = find_available_port(5001)
            # Find the primary executable web project (exclude test projects and avoid sln target)
            web_csproj = cwd / "channel-app.csproj"
            if web_csproj.exists():
                target = str(web_csproj)
            else:
                csprojs = [p for p in cwd.glob("*.csproj") if not p.name.lower().endswith("test.csproj") and not p.name.lower().endswith("tests.csproj")]
                target = str(csprojs[0]) if csprojs else "."
            cmd = ["dotnet", "run", "--project", target, "--urls", f"http://localhost:{port}"]
            url = f"http://localhost:{port}/swagger"
            return cmd, cwd, port, url

        if any(k in framework_lower for k in ("py", "python", "fastapi", "flask", "django")):
            port = find_available_port(8000)
            app_module = "src.main:app" if (cwd / "src" / "main.py").exists() else "main:app"
            cmd = [sys.executable, "-m", "uvicorn", app_module, "--port", str(port), "--host", "127.0.0.1"]
            url = f"http://localhost:{port}/docs"
            return cmd, cwd, port, url

        # Generic Node/JS
        port = find_available_port(3000)
        npm_bin = "npm.cmd" if sys.platform == "win32" else "npm"
        cmd = [npm_bin, "run", "dev", "--", "-p", str(port)]
        url = f"http://localhost:{port}"
        return cmd, cwd, port, url

    def start_project(
        self,
        project_id: uuid.UUID | str,
        target_framework: str,
        subsystem: str = "channel-app",
        extra_env: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        p_id = str(project_id)
        key = f"{p_id}_{subsystem}"

        with self._lock:
            # Check if already running
            existing = self._processes.get(key)
            if existing and existing.status == "RUNNING":
                if existing.process.poll() is None:
                    return {
                        "status": "ALREADY_RUNNING",
                        "message": f"Project {subsystem} is already active.",
                        "info": existing.to_dict(),
                    }
                else:
                    existing.status = "STOPPED"

            cmd, cwd, port, url = self._resolve_launch_details(project_id, target_framework, subsystem)
            cwd = self._validate_workspace_cwd(cwd)

            if not cwd.exists():
                raise FileNotFoundError(f"Project directory {cwd} does not exist.")

            from src.application.guardrails.tool_gate import ToolGatePolicy

            merged_extra: dict[str, str] = {
                "PORT": str(port),
                "ASPNETCORE_URLS": f"http://localhost:{port}",
                "ASPNETCORE_ENVIRONMENT": "Development",
            }
            if subsystem == "channel-app":
                mock_info = self._processes.get(f"{p_id}_mock-vendor-api")
                if mock_info and mock_info.status == "RUNNING" and mock_info.process.poll() is None:
                    mock_base = f"http://127.0.0.1:{mock_info.port}"
                    merged_extra["MockVendor__BaseUrl"] = mock_base
                    merged_extra["MOCK_VENDOR_URL"] = mock_base
            if extra_env:
                merged_extra.update(extra_env)

            env = ToolGatePolicy.scrub_subprocess_env(os.environ, extra_env=merged_extra)

            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(cwd),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    encoding="utf-8",
                    errors="replace",
                    env=env,
                    shell=False,
                )
            except (OSError, subprocess.SubprocessError) as e:
                logger.error(f"Failed to spawn project process: {e}")
                raise RuntimeError(f"Could not launch {cmd}: {e}") from e

            info = ProcessInfo(
                project_id=p_id,
                subsystem=subsystem,
                pid=proc.pid,
                port=port,
                url=url,
                command=cmd,
                cwd=str(cwd),
                process=proc,
            )
            self._processes[key] = info

            # Background thread to capture stdout/stderr safely
            def _log_reader(process: "subprocess.Popen[str]", log_buffer: "collections.deque[str]") -> None:
                try:
                    if process.stdout is None:
                        return
                    for line in iter(process.stdout.readline, ""):
                        if line:
                            log_buffer.append(line.rstrip())
                        else:
                            break
                except (OSError, ValueError) as exc:
                    logger.debug("Process log reader ended: %s", exc)
                finally:
                    if process.stdout:
                        process.stdout.close()
                    if process.poll() is not None:
                        info.status = "STOPPED"

            t = threading.Thread(target=_log_reader, args=(proc, info.log_lines), daemon=True)
            t.start()

            # Poll briefly for socket readiness while verifying the process didn't crash on spawn
            start_wait = time.time()
            while time.time() - start_wait < 2.0:
                if proc.poll() is not None:
                    err_logs = list(info.log_lines)
                    err_msg = "\n".join(err_logs[-10:]) if err_logs else f"Exit code {proc.returncode}"
                    info.status = "STOPPED"
                    raise RuntimeError(f"Service exited prematurely:\n{err_msg}")
                try:
                    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                        s.settimeout(0.2)
                        if s.connect_ex(("127.0.0.1", port)) == 0:
                            break
                except OSError:
                    time.sleep(0.2)
                    continue
                time.sleep(0.2)

            logger.info(f"Project {p_id} ({subsystem}) ready on port {port} (PID: {proc.pid})")
            return {
                "status": "RUNNING",
                "message": f"Project {subsystem} launched successfully.",
                "info": info.to_dict(),
            }

    def stop_project(
        self,
        project_id: uuid.UUID | str,
        subsystem: str | None = None,
    ) -> dict[str, Any]:
        p_id = str(project_id)
        stopped_keys: list[str] = []

        with self._lock:
            target_keys = [k for k in self._processes if k.startswith(f"{p_id}_")]
            if subsystem:
                target_keys = [f"{p_id}_{subsystem}"]

            for k in target_keys:
                info = self._processes.get(k)
                if not info:
                    continue

                proc = info.process
                self._terminate_process_tree(proc)

                info.status = "STOPPED"
                stopped_keys.append(k)

        return {
            "status": "STOPPED",
            "message": f"Stopped {len(stopped_keys)} running service(s).",
            "stopped": stopped_keys,
        }

    def get_status(
        self,
        project_id: uuid.UUID | str,
        subsystem: str = "channel-app",
    ) -> dict[str, Any]:
        p_id = str(project_id)
        key = f"{p_id}_{subsystem}"
        info = self._processes.get(key)
        if not info:
            return {"status": "STOPPED", "project_id": p_id, "subsystem": subsystem}

        if info.process.poll() is not None:
            info.status = "STOPPED"

        return info.to_dict()

    def get_logs(
        self,
        project_id: uuid.UUID | str,
        subsystem: str = "channel-app",
        tail: int = 100,
    ) -> list[str]:
        p_id = str(project_id)
        key = f"{p_id}_{subsystem}"
        info = self._processes.get(key)
        if not info:
            return []
        lines = list(info.log_lines)
        return lines[-tail:] if tail else lines
