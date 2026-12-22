"""Hardened Docker sandbox execution runner for generated project builds and tests."""

import atexit
import ctypes
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from src.application.guardrails.tool_gate import ToolGatePolicy
from src.domain.enums import SandboxPhase, SandboxRuntime
from src.domain.exceptions import SandboxPolicyError, SandboxUnavailableError
from src.infrastructure.config import settings

logger = logging.getLogger(__name__)

_DIGEST_RE = re.compile(r"^.+@sha256:[a-f0-9]{64}$")
_SAFE_TOKEN_RE = re.compile(r"[^a-z0-9-]+")
_FORBIDDEN_EXECUTABLES = frozenset({
    "sh",
    "bash",
    "dash",
    "zsh",
    "csh",
    "fish",
    "cmd",
    "cmd.exe",
    "powershell",
    "powershell.exe",
    "pwsh",
    "pwsh.exe",
    "curl",
    "wget",
    "nc",
    "ncat",
    "rm",
    "sudo",
    "su",
})
_RUNTIME_MANIFEST_NAME = ".aaise_runtime.json"

_FRAMEWORK_TO_RUNTIME: dict[str, SandboxRuntime] = {
    "dotnet": SandboxRuntime.DOTNET,
    "dotnet_csharp": SandboxRuntime.DOTNET,
    "csharp": SandboxRuntime.DOTNET,
    "aspnet": SandboxRuntime.DOTNET,
    "aspnet_core": SandboxRuntime.DOTNET,
    "python": SandboxRuntime.PYTHON,
    "python_fastapi": SandboxRuntime.PYTHON,
    "fastapi": SandboxRuntime.PYTHON,
    "flask": SandboxRuntime.PYTHON,
    "django": SandboxRuntime.PYTHON,
    "node": SandboxRuntime.NODE,
    "nodejs": SandboxRuntime.NODE,
    "node_express": SandboxRuntime.NODE,
    "express": SandboxRuntime.NODE,
    "nextjs": SandboxRuntime.NODE,
    "next.js": SandboxRuntime.NODE,
    "typescript": SandboxRuntime.NODE,
}


def resolve_repo_runtime(
    repo_path: Path | str,
    explicit_runtime: SandboxRuntime | str | None = None,
    fallback_framework: str | None = None,
) -> SandboxRuntime:
    if explicit_runtime is not None:
        if isinstance(explicit_runtime, SandboxRuntime):
            return explicit_runtime
        mapped = _FRAMEWORK_TO_RUNTIME.get(explicit_runtime.strip().lower())
        if mapped is not None:
            return mapped
        raise SandboxPolicyError(f"Unsupported explicit sandbox runtime: '{explicit_runtime}'")

    manifest_path = Path(repo_path) / _RUNTIME_MANIFEST_NAME
    if manifest_path.exists():
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            raw = str(data.get("runtime", "")).strip().lower()
            mapped = _FRAMEWORK_TO_RUNTIME.get(raw)
            if mapped is not None:
                return mapped
            raise SandboxPolicyError(f"Invalid runtime '{raw}' in {manifest_path}")
        except (OSError, json.JSONDecodeError) as exc:
            raise SandboxPolicyError(f"Failed reading runtime manifest {manifest_path}: {exc}") from exc

    if fallback_framework:
        fw_clean = fallback_framework.strip().lower()
        if fw_clean in _FRAMEWORK_TO_RUNTIME:
            return _FRAMEWORK_TO_RUNTIME[fw_clean]
        for key, rt in _FRAMEWORK_TO_RUNTIME.items():
            if key in fw_clean:
                return rt

    raise SandboxPolicyError(
        f"Cannot resolve typed SandboxRuntime for '{repo_path}'. "
        "Provide explicit runtime or repo-level .aaise_runtime.json."
    )


def validate_image_reference(
    image_ref: str,
    allowed_registries: list[str] | None = None,
) -> str:
    ref = image_ref.strip()
    if not _DIGEST_RE.match(ref):
        raise SandboxPolicyError(
            f"Sandbox image '{ref}' rejected: must be pinned by immutable SHA-256 digest (@sha256:...)."
        )
    registries = allowed_registries if allowed_registries is not None else settings.AAISE_SANDBOX_ALLOWED_REGISTRIES
    normalized_registries = [r.strip().rstrip("/") + "/" for r in registries if r.strip()]
    if not any(ref.startswith(prefix) for prefix in normalized_registries):
        raise SandboxPolicyError(
            f"Sandbox image '{ref}' rejected: registry not in allowlist {registries}."
        )
    return ref


def to_docker_mount_path(path: Path | str) -> str:
    raw = str(Path(path).resolve()).removeprefix("\\\\?\\")
    return raw.replace("\\", "/")


def enforce_workspace_quota(workspace_path: Path, max_mb: int) -> int:
    limit_bytes = max(1, int(max_mb)) * 1024 * 1024
    total = 0
    for entry in workspace_path.rglob("*"):
        if entry.is_file() and not entry.is_symlink():
            try:
                total += entry.stat().st_size
            except OSError:
                continue
            if total > limit_bytes:
                raise SandboxPolicyError(
                    f"Workspace '{workspace_path}' exceeds sandbox disk quota ({max_mb} MB)."
                )
    return total


def _normalize_executable_name(raw_exe: str) -> str:
    name = Path(raw_exe).name.lower()
    if name.endswith((".exe", ".cmd", ".bat")):
        name = Path(name).stem
    return name


def validate_and_normalize_command(
    runtime: SandboxRuntime,
    phase: SandboxPhase,
    cmd: list[str],
    safe_cwd: Path,
) -> list[str]:
    if not cmd or not all(isinstance(part, str) and part != "" for part in cmd):
        raise SandboxPolicyError("Sandbox command must be a non-empty list of non-empty strings.")

    exe = _normalize_executable_name(cmd[0])
    if exe in _FORBIDDEN_EXECUTABLES:
        raise SandboxPolicyError(f"Executable '{cmd[0]}' is forbidden in Docker sandbox.")

    args = list(cmd[1:])
    normalized_args: list[str] = []
    for arg in args:
        normalized_args.append(_normalize_container_path_arg(arg, safe_cwd))

    if runtime == SandboxRuntime.DOTNET:
        if exe != "dotnet" or not normalized_args:
            raise SandboxPolicyError(f"Command '{cmd[0]}' not allowed for DOTNET runtime.")
        sub = normalized_args[0].lower()
        if phase == SandboxPhase.BUILD_TEST:
            allowed_dotnet_build = {"build", "test", "new", "sln", "--version"}
            if sub not in allowed_dotnet_build:
                raise SandboxPolicyError(f"'dotnet {sub}' not allowed in {phase.value} phase.")
            if sub == "new" and (len(normalized_args) < 2 or normalized_args[1].lower() != "sln"):
                raise SandboxPolicyError("Only 'dotnet new sln' is allowed in build_test phase.")
        elif phase == SandboxPhase.DEPENDENCY_RESTORE:
            if sub not in {"restore", "add"}:
                raise SandboxPolicyError(f"'dotnet {sub}' not allowed in {phase.value} phase.")
        elif phase == SandboxPhase.QA_SERVICE:
            if sub != "run" and not sub.endswith(".dll"):
                raise SandboxPolicyError(f"'dotnet {sub}' not allowed in {phase.value} phase.")
        else:
            raise SandboxPolicyError(f"Unsupported phase '{phase.value}' for DOTNET command.")
        return ["dotnet", *normalized_args]

    if runtime == SandboxRuntime.PYTHON:
        is_python_bin = exe in {"python", "python3"} or exe.startswith("python3.")
        if phase == SandboxPhase.BUILD_TEST:
            if exe == "pytest":
                return ["pytest", *normalized_args]
            if not is_python_bin or len(normalized_args) < 2 or normalized_args[0] != "-m":
                raise SandboxPolicyError(
                    f"Command '{cmd}' not allowed for PYTHON {phase.value} phase (only python -m <module> or pytest)."
                )
            mod = normalized_args[1].lower()
            if mod not in {"compileall", "pytest", "py_compile", "unittest"}:
                raise SandboxPolicyError(f"'python -m {mod}' not allowed in {phase.value} phase.")
            return ["python3", *normalized_args]
        if phase == SandboxPhase.DEPENDENCY_RESTORE:
            if exe in {"pip", "pip3"} and normalized_args and normalized_args[0] == "install":
                return ["python3", "-m", "pip", *normalized_args]
            if is_python_bin and len(normalized_args) >= 3 and normalized_args[0] == "-m" and normalized_args[1] == "pip" and normalized_args[2] == "install":
                return ["python3", *normalized_args]
            raise SandboxPolicyError(f"Command '{cmd}' not allowed for PYTHON {phase.value} phase.")
        if phase == SandboxPhase.QA_SERVICE:
            if exe == "uvicorn" and normalized_args:
                return ["uvicorn", *normalized_args]
            if is_python_bin and len(normalized_args) >= 3 and normalized_args[0] == "-m" and normalized_args[1].lower() == "uvicorn":
                return ["python3", *normalized_args]
            raise SandboxPolicyError(f"Command '{cmd}' not allowed for PYTHON {phase.value} phase.")
        raise SandboxPolicyError(f"Unsupported phase '{phase.value}' for PYTHON command.")

    if runtime == SandboxRuntime.NODE:
        if phase == SandboxPhase.BUILD_TEST:
            if exe == "node":
                if not normalized_args or normalized_args[0] not in {"--check", "--test", "--version"}:
                    raise SandboxPolicyError(f"'node' subcommand not allowed in {phase.value} phase.")
                return ["node", *normalized_args]
            if exe == "npm":
                if not normalized_args:
                    raise SandboxPolicyError("'npm' requires a subcommand.")
                sub = normalized_args[0].lower()
                if sub == "test":
                    return ["npm", *normalized_args]
                if sub == "run" and len(normalized_args) >= 2 and normalized_args[1].lower() in {"build", "lint", "test", "typecheck"}:
                    return ["npm", *normalized_args]
                raise SandboxPolicyError(f"'npm {sub}' not allowed in {phase.value} phase.")
            if exe == "npx":
                if not normalized_args or normalized_args[0].lower() not in {"tsc", "eslint", "vitest", "jest"}:
                    raise SandboxPolicyError(f"'npx' target not allowed in {phase.value} phase.")
                return ["npx", *normalized_args]
            raise SandboxPolicyError(f"Command '{cmd[0]}' not allowed for NODE {phase.value} phase.")
        if phase == SandboxPhase.DEPENDENCY_RESTORE:
            if exe == "npm" and normalized_args and normalized_args[0].lower() in {"ci", "install"}:
                return ["npm", *normalized_args]
            raise SandboxPolicyError(f"Command '{cmd}' not allowed for NODE {phase.value} phase.")
        if phase == SandboxPhase.QA_SERVICE:
            if exe == "node":
                if not normalized_args or normalized_args[0].startswith("-") or not normalized_args[0].endswith((".js", ".mjs", ".cjs")):
                    raise SandboxPolicyError(f"'node' entry not allowed in {phase.value} phase.")
                return ["node", *normalized_args]
            if exe == "npm" and normalized_args:
                sub = normalized_args[0].lower()
                if sub == "start":
                    return ["npm", *normalized_args]
                if sub == "run" and len(normalized_args) >= 2 and normalized_args[1].lower() == "start":
                    return ["npm", *normalized_args]
            raise SandboxPolicyError(f"Command '{cmd}' not allowed for NODE {phase.value} phase.")
        raise SandboxPolicyError(f"Unsupported phase '{phase.value}' for NODE command.")

    raise SandboxPolicyError(f"Unsupported sandbox runtime: '{runtime}'")


def _normalize_container_path_arg(arg: str, safe_cwd: Path) -> str:
    if arg.startswith("-"):
        return arg
    # Detect Windows drive paths (e.g. D:\...) or POSIX absolute paths (/...)
    is_win_abs = len(arg) >= 3 and arg[1] == ":" and arg[2] in ("\\", "/")
    is_posix_abs = arg.startswith("/")
    if not (is_win_abs or is_posix_abs):
        return arg

    candidate = Path(arg).resolve()
    if candidate == safe_cwd:
        return "."
    if candidate.is_relative_to(safe_cwd):
        return candidate.relative_to(safe_cwd).as_posix()
    raise SandboxPolicyError(
        f"Argument '{arg}' references a host path outside mounted workspace '{safe_cwd}'."
    )


def _sanitize_slug(raw: str, default: str) -> str:
    cleaned = _SAFE_TOKEN_RE.sub("-", raw.strip().lower()).strip("-")
    return cleaned[:16] if cleaned else default


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        process_query_limited_information = 0x1000
        still_active = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return bool(exit_code.value == still_active)
            return False
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _should_reap_resource(
    labels: dict[str, str],
    now_ts: int,
    stale_after_seconds: int,
) -> bool:
    raw_pid = (labels.get("aaise.host_pid") or "").strip()
    if raw_pid:
        try:
            owner_pid = int(raw_pid)
        except ValueError:
            owner_pid = -1
        if owner_pid > 0:
            return not _is_pid_alive(owner_pid)

    raw_created = (labels.get("aaise.created_at") or "").strip()
    if not raw_created:
        return True
    try:
        created_ts = int(raw_created)
    except ValueError:
        return True
    return (now_ts - created_ts) >= max(0, stale_after_seconds)


class DockerSandboxRunner:
    def __init__(self) -> None:
        self.instance_id = uuid.uuid4().hex[:12]
        self._active_containers: set[str] = set()
        self._active_networks: set[str] = set()
        self._active_volumes: set[str] = set()
        self._service_proxies: dict[str, str] = {}
        self._lock = threading.Lock()
        atexit.register(self.cleanup_active_resources)

    def get_image_for_runtime(self, runtime: SandboxRuntime) -> str:
        raw_map = {
            SandboxRuntime.DOTNET: settings.AAISE_SANDBOX_IMAGE_DOTNET,
            SandboxRuntime.PYTHON: settings.AAISE_SANDBOX_IMAGE_PYTHON,
            SandboxRuntime.NODE: settings.AAISE_SANDBOX_IMAGE_NODE,
        }
        return validate_image_reference(raw_map[runtime])

    def ensure_docker_available(self) -> str:
        try:
            proc = subprocess.run(
                ["docker", "info", "--format", "{{.ServerVersion}}"],
                capture_output=True,
                text=True,
                timeout=5,
                shell=False,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise SandboxUnavailableError(
                f"Docker sandbox unavailable (fail-closed): {exc}"
            ) from exc
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "unknown error").strip()
            raise SandboxUnavailableError(
                f"Docker daemon unreachable (fail-closed): {detail}"
            )
        return proc.stdout.strip()

    def build_container_name(self, workflow_run_id: str | None, subsystem: str) -> str:
        run_slug = _sanitize_slug((workflow_run_id or uuid.uuid4().hex).replace("-", ""), uuid.uuid4().hex[:12])[:12]
        sub_slug = _sanitize_slug(subsystem, "build")
        op_id = uuid.uuid4().hex[:8]
        return f"aaise-sbx-{run_slug}-{sub_slug}-{op_id}"

    def build_cache_volume_name(self, workflow_run_id: str | None) -> str:
        run_slug = _sanitize_slug((workflow_run_id or self.instance_id).replace("-", ""), self.instance_id)[:12]
        return f"aaise-cache-{run_slug}"

    def build_network_name(self, workflow_run_id: str) -> str:
        cleaned = (workflow_run_id or "").strip()
        if not cleaned:
            raise SandboxPolicyError("Docker QA network requires an explicit workflow_run_id.")
        run_slug = _sanitize_slug(cleaned.replace("-", ""), "")[:12]
        if not run_slug:
            raise SandboxPolicyError(f"Invalid workflow_run_id '{workflow_run_id}' for Docker network.")
        return f"aaise-net-{run_slug}"

    def create_project_network(
        self,
        workflow_run_id: str,
        project_id: str | None = None,
    ) -> str:
        self.ensure_docker_available()
        network_name = self.build_network_name(workflow_run_id)
        inspect = subprocess.run(
            ["docker", "network", "inspect", network_name],
            capture_output=True,
            text=True,
            timeout=5,
            shell=False,
            check=False,
        )
        if inspect.returncode == 0:
            with self._lock:
                self._active_networks.add(network_name)
            return network_name

        cmd = [
            "docker",
            "network",
            "create",
            "--internal",
            "--label",
            "aaise.managed=true",
            "--label",
            f"aaise.instance_id={self.instance_id}",
            "--label",
            f"aaise.host_pid={os.getpid()}",
            "--label",
            f"aaise.created_at={int(time.time())}",
            "--label",
            f"aaise.run_id={workflow_run_id}",
        ]
        if project_id:
            cmd.extend(["--label", f"aaise.project_id={project_id}"])
        cmd.append(network_name)

        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10, shell=False, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            raise SandboxUnavailableError(f"Failed creating internal Docker network '{network_name}': {exc}") from exc
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "unknown error").strip()
            raise SandboxUnavailableError(f"Failed creating internal Docker network '{network_name}': {detail}")
        with self._lock:
            self._active_networks.add(network_name)
        return network_name

    def remove_project_network(self, network_name: str) -> None:
        try:
            subprocess.run(
                ["docker", "network", "rm", network_name],
                capture_output=True,
                text=True,
                timeout=10,
                shell=False,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("Failed to remove sandbox network %s: %s", network_name, exc)
        finally:
            with self._lock:
                self._active_networks.discard(network_name)

    def start_service_container(
        self,
        *,
        runtime: SandboxRuntime,
        cmd: list[str],
        safe_cwd: Path,
        workflow_run_id: str,
        subsystem: str,
        host_port: int,
        container_port: int = 8080,
        network_alias: str | None = None,
        project_id: str | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> tuple[str, str, str]:
        self.ensure_docker_available()
        enforce_workspace_quota(safe_cwd, settings.AAISE_SANDBOX_MAX_WORKSPACE_MB)

        network_name = self.create_project_network(workflow_run_id, project_id=project_id)
        cache_vol = self.build_cache_volume_name(workflow_run_id)
        self.ensure_cache_volume(cache_vol, workflow_run_id=workflow_run_id, project_id=project_id)

        container_name = self.build_container_name(workflow_run_id, subsystem)
        base_cmd = self.build_run_command(
            runtime=runtime,
            phase=SandboxPhase.QA_SERVICE,
            cmd=cmd,
            safe_cwd=safe_cwd,
            container_name=container_name,
            workflow_run_id=workflow_run_id,
            project_id=project_id,
            subsystem=subsystem,
            extra_env=extra_env,
            network_name=network_name,
            cache_volume_name=cache_vol,
        )
        # Launch untrusted service container strictly on --internal network (zero internet egress)
        insert_idx = base_cmd.index("--rm")
        detached_flags = ["-d"]
        if network_alias:
            detached_flags.extend(["--network-alias", network_alias])
        docker_cmd = [*base_cmd[:insert_idx], *detached_flags, *base_cmd[insert_idx:]]

        try:
            proc = subprocess.run(docker_cmd, capture_output=True, text=True, timeout=30, shell=False, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            raise SandboxUnavailableError(f"Failed starting QA service container '{container_name}': {exc}") from exc
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "unknown error").strip()
            raise SandboxUnavailableError(f"Failed starting QA service container '{container_name}': {detail}")

        container_id = proc.stdout.strip()
        with self._lock:
            self._active_containers.add(container_name)

        # Bridge host loopback 127.0.0.1:<host_port> -> --internal service via hardened stateless TCP proxy
        proxy_target = network_alias or container_name
        proxy_name = self._start_loopback_proxy(
            target_host=proxy_target,
            target_port=container_port,
            host_port=host_port,
            network_name=network_name,
            workflow_run_id=workflow_run_id,
            subsystem=subsystem,
            project_id=project_id,
        )
        with self._lock:
            self._service_proxies[container_name] = proxy_name
        return container_id, container_name, network_name

    def _start_loopback_proxy(
        self,
        *,
        target_host: str,
        target_port: int,
        host_port: int,
        network_name: str,
        workflow_run_id: str,
        subsystem: str,
        project_id: str | None = None,
    ) -> str:
        proxy_name = self.build_container_name(workflow_run_id, f"px-{subsystem}")
        node_image = self.get_image_for_runtime(SandboxRuntime.NODE)
        proxy_script = (
            "const net=require('node:net');"
            f"const s=net.createServer(c=>{{"
            f"const u=net.connect({target_port},{json.dumps(target_host)});"
            "c.pipe(u);u.pipe(c);"
            "c.on('error',()=>u.destroy());u.on('error',()=>c.destroy());"
            "});"
            f"s.listen({target_port},'0.0.0.0');"
        )
        cmd = [
            "docker",
            "run",
            "-d",
            "--rm",
            "--name",
            proxy_name,
            "--label",
            "aaise.managed=true",
            "--label",
            "aaise.kind=loopback_proxy",
            "--label",
            f"aaise.instance_id={self.instance_id}",
            "--label",
            f"aaise.host_pid={os.getpid()}",
            "--label",
            f"aaise.created_at={int(time.time())}",
            "--label",
            f"aaise.run_id={workflow_run_id}",
            "--user",
            settings.AAISE_SANDBOX_USER,
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges:true",
            "--cpus",
            "0.25",
            "--memory",
            "128m",
            "--memory-swap",
            "128m",
            "--pids-limit",
            "64",
            "-p",
            f"127.0.0.1:{host_port}:{target_port}",
        ]
        if project_id:
            cmd.extend(["--label", f"aaise.project_id={project_id}"])
        cmd.extend([node_image, "node", "-e", proxy_script])

        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20, shell=False, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            raise SandboxUnavailableError(f"Failed starting loopback proxy '{proxy_name}': {exc}") from exc
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "unknown error").strip()
            raise SandboxUnavailableError(f"Failed starting loopback proxy '{proxy_name}': {detail}")

        conn = subprocess.run(
            ["docker", "network", "connect", network_name, proxy_name],
            capture_output=True,
            text=True,
            timeout=10,
            shell=False,
            check=False,
        )
        if conn.returncode != 0:
            self.force_remove_container(proxy_name)
            detail = (conn.stderr or conn.stdout or "unknown error").strip()
            raise SandboxUnavailableError(f"Failed attaching loopback proxy to internal network: {detail}")

        with self._lock:
            self._active_containers.add(proxy_name)
        return proxy_name

    def is_container_running(self, container_name: str) -> bool:
        try:
            proc = subprocess.run(
                ["docker", "inspect", "--format", "{{.State.Running}}", container_name],
                capture_output=True,
                text=True,
                timeout=5,
                shell=False,
                check=False,
            )
            return proc.returncode == 0 and proc.stdout.strip().lower() == "true"
        except (OSError, subprocess.SubprocessError):
            return False

    def get_container_logs(self, container_name: str, tail: int = 100) -> list[str]:
        try:
            proc = subprocess.run(
                ["docker", "logs", "--tail", str(max(1, tail)), container_name],
                capture_output=True,
                text=True,
                timeout=10,
                shell=False,
                check=False,
            )
            combined = f"{proc.stdout}\n{proc.stderr}".strip()
            return combined.splitlines()[-tail:] if combined else []
        except (OSError, subprocess.SubprocessError):
            return []

    def ensure_cache_volume(
        self,
        volume_name: str,
        workflow_run_id: str | None = None,
        project_id: str | None = None,
    ) -> str:
        cmd = [
            "docker",
            "volume",
            "create",
            "--label",
            "aaise.managed=true",
            "--label",
            "aaise.kind=cache",
            "--label",
            f"aaise.instance_id={self.instance_id}",
            "--label",
            f"aaise.host_pid={os.getpid()}",
            "--label",
            f"aaise.created_at={int(time.time())}",
            "--label",
            f"aaise.run_id={workflow_run_id or 'standalone'}",
        ]
        if project_id:
            cmd.extend(["--label", f"aaise.project_id={project_id}"])
        cmd.append(volume_name)

        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10, shell=False, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            raise SandboxUnavailableError(f"Failed creating sandbox cache volume '{volume_name}': {exc}") from exc
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "unknown error").strip()
            raise SandboxUnavailableError(f"Failed creating sandbox cache volume '{volume_name}': {detail}")
        with self._lock:
            self._active_volumes.add(volume_name)
        return volume_name

    def remove_cache_volume(self, volume_name: str) -> None:
        try:
            subprocess.run(
                ["docker", "volume", "rm", "-f", volume_name],
                capture_output=True,
                text=True,
                timeout=10,
                shell=False,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("Failed to remove sandbox cache volume %s: %s", volume_name, exc)
        finally:
            with self._lock:
                self._active_volumes.discard(volume_name)

    def build_run_command(
        self,
        *,
        runtime: SandboxRuntime,
        phase: SandboxPhase,
        cmd: list[str],
        safe_cwd: Path,
        container_name: str,
        workflow_run_id: str | None = None,
        project_id: str | None = None,
        subsystem: str = "build",
        extra_env: dict[str, str] | None = None,
        network_name: str | None = None,
        cache_volume_name: str | None = None,
    ) -> list[str]:
        image = self.get_image_for_runtime(runtime)
        container_cmd = validate_and_normalize_command(runtime, phase, cmd, safe_cwd)
        mount_src = to_docker_mount_path(safe_cwd)
        resolved_cache_vol = cache_volume_name or self.build_cache_volume_name(workflow_run_id)
        cache_mode = "rw" if phase == SandboxPhase.DEPENDENCY_RESTORE else "ro"

        if phase == SandboxPhase.BUILD_TEST:
            effective_network = "none"
        elif phase == SandboxPhase.DEPENDENCY_RESTORE:
            effective_network = settings.AAISE_SANDBOX_RESTORE_NETWORK
        else:
            if not network_name:
                raise SandboxPolicyError("QA_SERVICE phase requires an explicit per-project network.")
            effective_network = network_name

        docker_cmd: list[str] = [
            "docker",
            "run",
            "--rm",
            "--name",
            container_name,
            "--label",
            "aaise.managed=true",
            "--label",
            f"aaise.instance_id={self.instance_id}",
            "--label",
            f"aaise.host_pid={os.getpid()}",
            "--label",
            f"aaise.created_at={int(time.time())}",
            "--label",
            f"aaise.run_id={workflow_run_id or 'standalone'}",
            "--label",
            f"aaise.subsystem={_sanitize_slug(subsystem, 'build')}",
        ]
        if project_id:
            docker_cmd.extend(["--label", f"aaise.project_id={project_id}"])

        docker_cmd.extend([
            "--user",
            settings.AAISE_SANDBOX_USER,
            "--read-only",
            "--tmpfs",
            f"/tmp:rw,noexec,nosuid,size={settings.AAISE_SANDBOX_TMPFS_SIZE_MB}m",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges:true",
            "--cpus",
            str(settings.AAISE_SANDBOX_CPUS),
            "--memory",
            str(settings.AAISE_SANDBOX_MEMORY),
            "--memory-swap",
            str(settings.AAISE_SANDBOX_MEMORY),
            "--pids-limit",
            str(settings.AAISE_SANDBOX_PIDS_LIMIT),
            "--network",
            effective_network,
            "-v",
            f"{mount_src}:/workspace:rw",
            "-v",
            f"{resolved_cache_vol}:/cache:{cache_mode}",
            "-w",
            "/workspace",
        ])

        sandbox_env: dict[str, str] = {
            "HOME": "/tmp/home",
            "DOTNET_CLI_HOME": "/tmp/dotnet-cli",
            "NUGET_PACKAGES": "/cache/nuget",
            "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
            "npm_config_cache": "/cache/npm",
            "PIP_CACHE_DIR": "/cache/pip",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        scrubbed_extra = ToolGatePolicy.scrub_subprocess_env({}, extra_env=extra_env)
        sandbox_env.update(scrubbed_extra)
        for key in sorted(sandbox_env):
            docker_cmd.extend(["-e", f"{key}={sandbox_env[key]}"])

        docker_cmd.append(image)
        docker_cmd.extend(container_cmd)
        return docker_cmd

    def run_command(
        self,
        *,
        runtime: SandboxRuntime,
        phase: SandboxPhase,
        cmd: list[str],
        safe_cwd: Path,
        timeout_seconds: int = 120,
        workflow_run_id: str | None = None,
        project_id: str | None = None,
        subsystem: str = "build",
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        self.ensure_docker_available()
        enforce_workspace_quota(safe_cwd, settings.AAISE_SANDBOX_MAX_WORKSPACE_MB)

        cache_vol = self.build_cache_volume_name(workflow_run_id)
        self.ensure_cache_volume(cache_vol, workflow_run_id=workflow_run_id, project_id=project_id)

        container_name = self.build_container_name(workflow_run_id, subsystem)
        docker_cmd = self.build_run_command(
            runtime=runtime,
            phase=phase,
            cmd=cmd,
            safe_cwd=safe_cwd,
            container_name=container_name,
            workflow_run_id=workflow_run_id,
            project_id=project_id,
            subsystem=subsystem,
            extra_env=extra_env,
            cache_volume_name=cache_vol,
        )

        clamped_timeout = max(1, min(int(timeout_seconds), 600))
        with self._lock:
            self._active_containers.add(container_name)

        proc = subprocess.Popen(
            docker_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
        )
        try:
            stdout, stderr = proc.communicate(timeout=clamped_timeout)
            enforce_workspace_quota(safe_cwd, settings.AAISE_SANDBOX_MAX_WORKSPACE_MB)
            return subprocess.CompletedProcess(
                args=cmd,
                returncode=proc.returncode,
                stdout=stdout,
                stderr=stderr,
            )
        except subprocess.TimeoutExpired:
            self.force_remove_container(container_name)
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
        finally:
            with self._lock:
                self._active_containers.discard(container_name)

    def force_remove_container(self, container_name: str) -> None:
        with self._lock:
            proxy_name = self._service_proxies.pop(container_name, None)
        if proxy_name:
            self.force_remove_container(proxy_name)
        try:
            subprocess.run(
                ["docker", "rm", "-f", container_name],
                capture_output=True,
                text=True,
                timeout=10,
                shell=False,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("Failed to force-remove sandbox container %s: %s", container_name, exc)

    def cleanup_active_resources(self) -> None:
        with self._lock:
            names = list(self._active_containers)
            networks = list(self._active_networks)
            volumes = list(self._active_volumes)
            self._active_containers.clear()
            self._active_networks.clear()
            self._active_volumes.clear()
        for name in names:
            self.force_remove_container(name)
        for net in networks:
            self.remove_project_network(net)
        for vol in volumes:
            self.remove_cache_volume(vol)

    def cleanup_active_containers(self) -> None:
        self.cleanup_active_resources()

    def cleanup_workflow_resources(self, workflow_run_id: str) -> dict[str, int]:
        run_id = str(workflow_run_id).strip()
        if not run_id:
            return {"containers": 0, "networks": 0, "volumes": 0}
        removed_containers = 0
        removed_networks = 0
        removed_volumes = 0
        run_filters = ["--filter", "label=aaise.managed=true", "--filter", f"label=aaise.run_id={run_id}"]
        try:
            ps_proc = subprocess.run(
                ["docker", "ps", "-aq", *run_filters],
                capture_output=True,
                text=True,
                timeout=10,
                shell=False,
                check=False,
            )
            if ps_proc.returncode == 0:
                for cid in (line.strip() for line in ps_proc.stdout.splitlines() if line.strip()):
                    rm_proc = subprocess.run(
                        ["docker", "rm", "-f", cid],
                        capture_output=True,
                        text=True,
                        timeout=10,
                        shell=False,
                        check=False,
                    )
                    if rm_proc.returncode == 0:
                        removed_containers += 1

            net_proc = subprocess.run(
                ["docker", "network", "ls", "-q", *run_filters],
                capture_output=True,
                text=True,
                timeout=10,
                shell=False,
                check=False,
            )
            if net_proc.returncode == 0:
                for nid in (line.strip() for line in net_proc.stdout.splitlines() if line.strip()):
                    nrm_proc = subprocess.run(
                        ["docker", "network", "rm", nid],
                        capture_output=True,
                        text=True,
                        timeout=10,
                        shell=False,
                        check=False,
                    )
                    if nrm_proc.returncode == 0:
                        removed_networks += 1

            vol_proc = subprocess.run(
                ["docker", "volume", "ls", "-q", *run_filters],
                capture_output=True,
                text=True,
                timeout=10,
                shell=False,
                check=False,
            )
            vol_names: set[str] = set()
            if vol_proc.returncode == 0:
                vol_names.update(line.strip() for line in vol_proc.stdout.splitlines() if line.strip())
            vol_names.add(self.build_cache_volume_name(run_id))
            for vid in sorted(vol_names):
                vrm_proc = subprocess.run(
                    ["docker", "volume", "rm", "-f", vid],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    shell=False,
                    check=False,
                )
                with self._lock:
                    self._active_volumes.discard(vid)
                if vrm_proc.returncode == 0:
                    removed_volumes += 1
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("Workflow sandbox cleanup skipped for run %s: %s", run_id, exc)
        return {"containers": removed_containers, "networks": removed_networks, "volumes": removed_volumes}

    @staticmethod
    def _inspect_labels(inspect_cmd: list[str]) -> dict[str, str]:
        proc = subprocess.run(
            inspect_cmd,
            capture_output=True,
            text=True,
            timeout=10,
            shell=False,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return {}
        try:
            parsed = json.loads(proc.stdout.strip())
            return {str(k): str(v) for k, v in parsed.items()} if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}

    def reap_orphan_sandboxes(self, stale_after_seconds: int = 3600) -> dict[str, int]:
        removed_containers = 0
        removed_networks = 0
        removed_volumes = 0
        now_ts = int(time.time())
        try:
            ps_proc = subprocess.run(
                ["docker", "ps", "-aq", "--filter", "label=aaise.managed=true"],
                capture_output=True,
                text=True,
                timeout=10,
                shell=False,
                check=False,
            )
            if ps_proc.returncode == 0:
                for cid in (line.strip() for line in ps_proc.stdout.splitlines() if line.strip()):
                    labels = self._inspect_labels(["docker", "inspect", "--format", "{{json .Config.Labels}}", cid])
                    if not _should_reap_resource(labels, now_ts, stale_after_seconds):
                        continue
                    rm_proc = subprocess.run(
                        ["docker", "rm", "-f", cid],
                        capture_output=True,
                        text=True,
                        timeout=10,
                        shell=False,
                        check=False,
                    )
                    if rm_proc.returncode == 0:
                        removed_containers += 1

            net_proc = subprocess.run(
                ["docker", "network", "ls", "-q", "--filter", "label=aaise.managed=true"],
                capture_output=True,
                text=True,
                timeout=10,
                shell=False,
                check=False,
            )
            if net_proc.returncode == 0:
                for nid in (line.strip() for line in net_proc.stdout.splitlines() if line.strip()):
                    labels = self._inspect_labels(["docker", "network", "inspect", "--format", "{{json .Labels}}", nid])
                    if not _should_reap_resource(labels, now_ts, stale_after_seconds):
                        continue
                    nrm_proc = subprocess.run(
                        ["docker", "network", "rm", nid],
                        capture_output=True,
                        text=True,
                        timeout=10,
                        shell=False,
                        check=False,
                    )
                    if nrm_proc.returncode == 0:
                        removed_networks += 1

            vol_proc = subprocess.run(
                ["docker", "volume", "ls", "-q", "--filter", "label=aaise.managed=true"],
                capture_output=True,
                text=True,
                timeout=10,
                shell=False,
                check=False,
            )
            if vol_proc.returncode == 0:
                for vid in (line.strip() for line in vol_proc.stdout.splitlines() if line.strip()):
                    labels = self._inspect_labels(["docker", "volume", "inspect", "--format", "{{json .Labels}}", vid])
                    if not _should_reap_resource(labels, now_ts, stale_after_seconds):
                        continue
                    vrm_proc = subprocess.run(
                        ["docker", "volume", "rm", "-f", vid],
                        capture_output=True,
                        text=True,
                        timeout=10,
                        shell=False,
                        check=False,
                    )
                    if vrm_proc.returncode == 0:
                        removed_volumes += 1
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("Orphan sandbox reap skipped (docker unavailable): %s", exc)
        return {"containers": removed_containers, "networks": removed_networks, "volumes": removed_volumes}
