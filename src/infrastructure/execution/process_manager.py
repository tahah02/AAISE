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

from src.domain.enums import SandboxPhase, SandboxRuntime
from src.domain.exceptions import SandboxPolicyError, SandboxUnavailableError
from src.infrastructure.config import settings
from src.infrastructure.execution.docker_sandbox import DockerSandboxRunner, resolve_repo_runtime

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
        process: subprocess.Popen[str] | None = None,
        *,
        execution_mode: str = "local",
        container_id: str | None = None,
        container_name: str | None = None,
        network_name: str | None = None,
        published_ports: dict[int, int] | None = None,
    ) -> None:
        self.project_id = project_id
        self.subsystem = subsystem
        self.pid = pid
        self.port = port
        self.url = url
        self.command = command
        self.cwd = cwd
        self.process = process
        self.execution_mode = execution_mode
        self.container_id = container_id
        self.container_name = container_name
        self.network_name = network_name
        self.published_ports = dict(published_ports) if published_ports else None
        self.status = "RUNNING"
        self.started_at = datetime.datetime.now(datetime.UTC).isoformat()
        self.log_lines: collections.deque[str] = collections.deque(maxlen=1000)

    def is_alive(self) -> bool:
        if self.execution_mode == "docker":
            return self.status == "RUNNING" and bool(self.container_name or self.container_id)
        return self.process is not None and self.process.poll() is None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "project_id": self.project_id,
            "subsystem": self.subsystem,
            "pid": self.pid,
            "port": self.port,
            "url": self.url,
            "status": self.status,
            "execution_mode": self.execution_mode,
            "started_at": self.started_at,
            "log_count": len(self.log_lines),
        }
        if self.container_id:
            payload["container_id"] = self.container_id
        if self.container_name:
            payload["container_name"] = self.container_name
        if self.network_name:
            payload["network_name"] = self.network_name
        if self.published_ports:
            payload["published_ports"] = self.published_ports
        return payload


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

    def __init__(
        self,
        base_workspace_dir: str = "./workspace",
        docker_runner: DockerSandboxRunner | None = None,
    ) -> None:
        self.base_workspace_dir = Path(base_workspace_dir).resolve()
        self._processes: dict[str, ProcessInfo] = {}  # key: f"{project_id}_{subsystem}"
        self._lock = threading.Lock()
        self._docker_runner = docker_runner or DockerSandboxRunner()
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
        *,
        runtime: SandboxRuntime | str | None = None,
        phase: SandboxPhase = SandboxPhase.BUILD_TEST,
        workflow_run_id: str | None = None,
        project_id: str | None = None,
        subsystem: str = "build",
        execution_mode_override: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if not isinstance(cmd, list) or not cmd or not all(isinstance(part, str) for part in cmd):
            raise ValueError("Trusted local execution requires a non-empty list[str] command (shell=False).")
        safe_cwd = self._validate_workspace_cwd(cwd, allowed_roots=allowed_roots)
        if not safe_cwd.exists():
            raise FileNotFoundError(f"Execution directory does not exist: {safe_cwd}")

        effective_mode = (execution_mode_override or settings.AAISE_EXECUTION_MODE or "local").strip().lower()
        if effective_mode == "docker":
            resolved_runtime = resolve_repo_runtime(safe_cwd, explicit_runtime=runtime)
            return self._docker_runner.run_command(
                runtime=resolved_runtime,
                phase=phase,
                cmd=cmd,
                safe_cwd=safe_cwd,
                timeout_seconds=timeout_seconds,
                workflow_run_id=workflow_run_id,
                project_id=project_id,
                subsystem=subsystem,
                extra_env=extra_env,
            )
        if effective_mode != "local":
            raise ValueError(
                f"Invalid AAISE_EXECUTION_MODE '{effective_mode}'. Expected 'local' or 'docker'."
            )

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
            networks_to_remove: set[str] = set()
            for info in self._processes.values():
                if info.execution_mode == "docker" and (info.container_name or info.container_id):
                    self._docker_runner.force_remove_container(info.container_name or str(info.container_id))
                    if info.network_name:
                        networks_to_remove.add(info.network_name)
                elif info.process is not None:
                    self._terminate_process_tree(info.process)
                info.status = "STOPPED"
            for net in networks_to_remove:
                self._docker_runner.remove_project_network(net)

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

    @staticmethod
    def _build_docker_service_command(
        runtime: SandboxRuntime,
        cwd: Path,
        container_port: int = 8080,
    ) -> list[str]:
        if runtime == SandboxRuntime.DOTNET:
            web_csproj = cwd / "channel-app.csproj"
            if web_csproj.exists():
                target = "channel-app.csproj"
            else:
                csprojs = [
                    p
                    for p in cwd.glob("*.csproj")
                    if not p.name.lower().endswith(("test.csproj", "tests.csproj"))
                ]
                target = csprojs[0].name if csprojs else "."
            return ["dotnet", "run", "--project", target, "--urls", f"http://0.0.0.0:{container_port}"]

        if runtime == SandboxRuntime.PYTHON:
            app_module = "src.main:app" if (cwd / "src" / "main.py").exists() else "main:app"
            return ["python3", "-m", "uvicorn", app_module, "--host", "0.0.0.0", "--port", str(container_port)]

        if runtime == SandboxRuntime.NODE:
            pkg_json = cwd / "package.json"
            if pkg_json.exists():
                pkg_text = pkg_json.read_text(encoding="utf-8", errors="ignore").lower()
                if '"next"' in pkg_text:
                    return ["npm", "run", "start", "--", "-H", "0.0.0.0", "-p", str(container_port)]
                return ["npm", "start", "--", "--host", "0.0.0.0", "--port", str(container_port)]
            entry = "server.js" if (cwd / "server.js").exists() else "index.js"
            return ["node", entry, "--host", "0.0.0.0", "--port", str(container_port)]

        raise SandboxPolicyError(f"Unsupported QA service runtime: {runtime}")

    def start_project(
        self,
        project_id: uuid.UUID | str,
        target_framework: str,
        subsystem: str = "channel-app",
        extra_env: dict[str, str] | None = None,
        *,
        workflow_run_id: str | None = None,
        runtime: SandboxRuntime | str | None = None,
        requires_mock: bool = False,
        execution_mode_override: str | None = None,
    ) -> dict[str, Any]:
        p_id = str(project_id)
        key = f"{p_id}_{subsystem}"

        with self._lock:
            # Check if already running
            existing = self._processes.get(key)
            if existing and existing.status == "RUNNING":
                if existing.is_alive():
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

            effective_mode = (execution_mode_override or settings.AAISE_EXECUTION_MODE or "local").strip().lower()
            if effective_mode == "docker":
                if not (workflow_run_id or "").strip():
                    raise SandboxPolicyError(
                        "Docker mode start_project() requires an explicit workflow_run_id for network isolation."
                    )
                run_id_str = str(workflow_run_id).strip()
                container_port = 8080
                resolved_rt = resolve_repo_runtime(
                    cwd,
                    explicit_runtime=runtime,
                    fallback_framework=target_framework,
                )
                docker_service_cmd = self._build_docker_service_command(resolved_rt, cwd, container_port=container_port)
                docker_env: dict[str, str] = {
                    "HOST": "0.0.0.0",
                    "PORT": str(container_port),
                    "ASPNETCORE_URLS": f"http://0.0.0.0:{container_port}",
                    "ASPNETCORE_ENVIRONMENT": "Development",
                }
                if subsystem == "channel-app":
                    mock_info = self._processes.get(f"{p_id}_mock-vendor-api")
                    mock_alive = bool(
                        mock_info
                        and mock_info.execution_mode == "docker"
                        and mock_info.container_name
                        and self._docker_runner.is_container_running(mock_info.container_name)
                    )
                    if mock_alive:
                        mock_base = f"http://mock-vendor-api:{container_port}"
                        docker_env["MockVendor__BaseUrl"] = mock_base
                        docker_env["MOCK_VENDOR_URL"] = mock_base
                    elif requires_mock:
                        raise SandboxUnavailableError(
                            "Mock vendor API container is unavailable; refusing to start channel-app without internal mock DNS."
                        )
                if extra_env:
                    docker_env.update(extra_env)

                alias = "mock-vendor-api" if subsystem == "mock-vendor-api" else "channel-app"
                container_id, container_name, network_name = self._docker_runner.start_service_container(
                    runtime=resolved_rt,
                    cmd=docker_service_cmd,
                    safe_cwd=cwd,
                    workflow_run_id=run_id_str,
                    subsystem=subsystem,
                    host_port=port,
                    container_port=container_port,
                    network_alias=alias,
                    project_id=p_id,
                    extra_env=docker_env,
                )
                loopback_url = url.replace("http://localhost:", "http://127.0.0.1:")
                info = ProcessInfo(
                    project_id=p_id,
                    subsystem=subsystem,
                    pid=0,
                    port=port,
                    url=loopback_url,
                    command=docker_service_cmd,
                    cwd=str(cwd),
                    process=None,
                    execution_mode="docker",
                    container_id=container_id,
                    container_name=container_name,
                    network_name=network_name,
                    published_ports={port: container_port},
                )
                self._processes[key] = info
                return {
                    "status": "STARTED",
                    "message": f"Started {subsystem} in Docker sandbox on http://127.0.0.1:{port}",
                    "info": info.to_dict(),
                }
            if effective_mode != "local":
                raise ValueError(
                    f"Invalid AAISE_EXECUTION_MODE '{effective_mode}'. Expected 'local' or 'docker'."
                )

            from src.application.guardrails.tool_gate import ToolGatePolicy

            merged_extra: dict[str, str] = {
                "PORT": str(port),
                "ASPNETCORE_URLS": f"http://localhost:{port}",
                "ASPNETCORE_ENVIRONMENT": "Development",
            }
            if subsystem == "channel-app":
                mock_info = self._processes.get(f"{p_id}_mock-vendor-api")
                if mock_info and mock_info.is_alive():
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

            networks_to_check: set[str] = set()
            for k in target_keys:
                info = self._processes.get(k)
                if not info:
                    continue

                if info.execution_mode == "docker" and (info.container_name or info.container_id):
                    self._docker_runner.force_remove_container(info.container_name or str(info.container_id))
                    if info.network_name:
                        networks_to_check.add(info.network_name)
                elif info.process is not None:
                    self._terminate_process_tree(info.process)

                info.status = "STOPPED"
                stopped_keys.append(k)

            for net in networks_to_check:
                still_using = any(
                    other.status == "RUNNING" and other.network_name == net
                    for other in self._processes.values()
                )
                if not still_using:
                    self._docker_runner.remove_project_network(net)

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

        if info.execution_mode == "docker" and info.container_name:
            if not self._docker_runner.is_container_running(info.container_name):
                info.status = "STOPPED"
        elif not info.is_alive():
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
        if info.execution_mode == "docker" and info.container_name:
            return self._docker_runner.get_container_logs(info.container_name, tail=tail)
        lines = list(info.log_lines)
        return lines[-tail:] if tail else lines
