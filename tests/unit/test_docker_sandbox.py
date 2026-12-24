import json
import os
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.domain.enums import SandboxPhase, SandboxRuntime
from src.domain.exceptions import SandboxPolicyError, SandboxUnavailableError
from src.infrastructure.config import settings
from src.infrastructure.execution.docker_sandbox import (
    DockerSandboxRunner,
    enforce_workspace_quota,
    resolve_repo_runtime,
    to_docker_mount_path,
    validate_and_normalize_command,
    validate_image_reference,
)
from src.infrastructure.execution.process_manager import ProcessInfo, ProjectProcessManager


def test_validate_image_reference_enforces_registry_allowlist_and_sha256_digest():
    valid = "mcr.microsoft.com/dotnet/sdk@sha256:" + ("a" * 64)
    assert validate_image_reference(valid) == valid

    # Reject mutable tags
    with pytest.raises(SandboxPolicyError, match="SHA-256 digest"):
        validate_image_reference("mcr.microsoft.com/dotnet/sdk:8.0")
    with pytest.raises(SandboxPolicyError, match="SHA-256 digest"):
        validate_image_reference("docker.io/library/python:3.11-slim")

    # Reject unapproved registry even with valid digest
    with pytest.raises(SandboxPolicyError, match="allowlist"):
        validate_image_reference("evil.registry.example/python@sha256:" + ("b" * 64))

    # Reject unapproved Docker Hub user repo
    with pytest.raises(SandboxPolicyError, match="allowlist"):
        validate_image_reference("docker.io/randomuser/python@sha256:" + ("c" * 64))


def test_resolve_repo_runtime_supports_different_stacks_per_repo(tmp_path: Path):
    channel = tmp_path / "channel-app"
    mock = tmp_path / "mock-vendor-api"
    channel.mkdir()
    mock.mkdir()

    (channel / ".aaise_runtime.json").write_text(json.dumps({"runtime": "dotnet"}), encoding="utf-8")
    (mock / ".aaise_runtime.json").write_text(json.dumps({"runtime": "python"}), encoding="utf-8")

    assert resolve_repo_runtime(channel) == SandboxRuntime.DOTNET
    assert resolve_repo_runtime(mock) == SandboxRuntime.PYTHON

    empty = tmp_path / "unknown-repo"
    empty.mkdir()
    with pytest.raises(SandboxPolicyError, match="Cannot resolve typed SandboxRuntime"):
        resolve_repo_runtime(empty)


def test_command_allowlist_blocks_shells_cross_phase_and_host_path_escape(tmp_path: Path):
    repo = tmp_path / "channel-app"
    repo.mkdir()
    csproj = repo / "channel-app.csproj"
    csproj.write_text("<Project />", encoding="utf-8")

    # Allowed commands normalize workspace paths to relative POSIX paths
    norm_dotnet = validate_and_normalize_command(
        SandboxRuntime.DOTNET,
        SandboxPhase.BUILD_TEST,
        ["dotnet", "build", str(csproj)],
        repo,
    )
    assert norm_dotnet == ["dotnet", "build", "channel-app.csproj"]

    norm_py = validate_and_normalize_command(
        SandboxRuntime.PYTHON,
        SandboxPhase.BUILD_TEST,
        ["C:\\venv\\Scripts\\python.exe", "-m", "compileall", "-q", str(repo)],
        repo,
    )
    assert norm_py == ["python3", "-m", "compileall", "-q", "."]

    # Forbidden shells & binaries rejected
    for bad_cmd in (
        ["sh", "-c", "id"],
        ["bash", "-c", "ls /"],
        ["powershell", "-Command", "Get-ChildItem"],
        ["C:\\Windows\\System32\\cmd.exe", "/c", "dir"],
        ["curl", "https://example.com"],
        ["python", "-c", "import os; print(os.listdir('/'))"],
        ["node", "-e", "console.log(process.env)"],
    ):
        with pytest.raises(SandboxPolicyError):
            validate_and_normalize_command(SandboxRuntime.PYTHON, SandboxPhase.BUILD_TEST, bad_cmd, repo)

    # Cross-phase command rejected (restore not allowed in BUILD_TEST)
    with pytest.raises(SandboxPolicyError):
        validate_and_normalize_command(
            SandboxRuntime.DOTNET,
            SandboxPhase.BUILD_TEST,
            ["dotnet", "restore"],
            repo,
        )

    # Restore IS allowed in DEPENDENCY_RESTORE phase
    assert validate_and_normalize_command(
        SandboxRuntime.DOTNET,
        SandboxPhase.DEPENDENCY_RESTORE,
        ["dotnet", "restore"],
        repo,
    ) == ["dotnet", "restore"]

    # Host path outside workspace rejected
    outside = tmp_path / "secret-outside.csproj"
    outside.write_text("secret", encoding="utf-8")
    with pytest.raises(SandboxPolicyError, match="outside mounted workspace"):
        validate_and_normalize_command(
            SandboxRuntime.DOTNET,
            SandboxPhase.BUILD_TEST,
            ["dotnet", "build", str(outside)],
            repo,
        )


def test_build_run_command_hardening_network_scrubbed_env_and_uuid_naming(tmp_path: Path, monkeypatch):
    repo = tmp_path / "channel-app"
    repo.mkdir()
    runner = DockerSandboxRunner()

    run_id = "12345678-aaaa-bbbb-cccc-1234567890ab"
    cname = runner.build_container_name(run_id, "channel")
    assert cname.startswith("aaise-sbx-12345678aaaa-channel-")
    assert "my-project" not in cname

    docker_cmd = runner.build_run_command(
        runtime=SandboxRuntime.PYTHON,
        phase=SandboxPhase.BUILD_TEST,
        cmd=["python", "-m", "compileall", "-q", str(repo)],
        safe_cwd=repo,
        container_name=cname,
        workflow_run_id=run_id,
        project_id="proj-uuid-1",
        subsystem="channel",
        extra_env={
            "AWS_BEARER_TOKEN_BEDROCK": "secret-bedrock-token",
            "GEMINI_API_KEY": "secret-gemini-key",
            "SAFE_FLAG": "1",
        },
    )

    joined = " ".join(docker_cmd)
    assert "--rm" in docker_cmd
    assert "--read-only" in docker_cmd
    assert "--user" in docker_cmd and settings.AAISE_SANDBOX_USER in docker_cmd
    assert "--cap-drop" in docker_cmd and "ALL" in docker_cmd
    assert "--security-opt" in docker_cmd and "no-new-privileges:true" in docker_cmd
    assert "--privileged" not in docker_cmd
    assert "seccomp=unconfined" not in joined
    assert f"/tmp:rw,noexec,nosuid,size={settings.AAISE_SANDBOX_TMPFS_SIZE_MB}m" in docker_cmd
    assert "aaise-cache-12345678aaaa:/cache:ro" in docker_cmd
    assert "--cpus" in docker_cmd and str(settings.AAISE_SANDBOX_CPUS) in docker_cmd
    assert "--memory" in docker_cmd and str(settings.AAISE_SANDBOX_MEMORY) in docker_cmd
    assert "--memory-swap" in docker_cmd
    assert "--pids-limit" in docker_cmd and str(settings.AAISE_SANDBOX_PIDS_LIMIT) in docker_cmd

    # Network egress blocked in BUILD_TEST
    net_idx = docker_cmd.index("--network")
    assert docker_cmd[net_idx + 1] == "none"

    # API keys completely absent from container env; safe env kept
    assert "secret-bedrock-token" not in joined
    assert "secret-gemini-key" not in joined
    assert "AWS_BEARER_TOKEN_BEDROCK" not in joined
    assert "GEMINI_API_KEY" not in joined
    assert "SAFE_FLAG=1" in docker_cmd

    # Mount only workspace
    mount_idx = docker_cmd.index("-v")
    assert docker_cmd[mount_idx + 1] == f"{to_docker_mount_path(repo)}:/workspace:rw"

    # Separate DEPENDENCY_RESTORE phase uses restore network and writable workflow cache volume
    restore_cmd = runner.build_run_command(
        runtime=SandboxRuntime.DOTNET,
        phase=SandboxPhase.DEPENDENCY_RESTORE,
        cmd=["dotnet", "restore"],
        safe_cwd=repo,
        container_name=cname,
        workflow_run_id=run_id,
    )
    rnet_idx = restore_cmd.index("--network")
    assert restore_cmd[rnet_idx + 1] == settings.AAISE_SANDBOX_RESTORE_NETWORK
    assert "aaise-cache-12345678aaaa:/cache:rw" in restore_cmd


def test_docker_mode_fails_closed_when_docker_unavailable(tmp_path: Path, monkeypatch):
    repo = tmp_path / "channel-app"
    repo.mkdir()
    monkeypatch.setattr(settings, "AAISE_EXECUTION_MODE", "docker")

    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(args=args[0], returncode=1, stdout="", stderr="Cannot connect to Docker")

    monkeypatch.setattr(subprocess, "run", fake_run)
    popen_mock = MagicMock()
    monkeypatch.setattr(subprocess, "Popen", popen_mock)

    pm = ProjectProcessManager(base_workspace_dir=str(tmp_path))
    with pytest.raises(SandboxUnavailableError, match="fail-closed"):
        pm.run_trusted_command(
            cmd=["python", "-m", "compileall", "-q", str(repo)],
            cwd=repo,
            runtime=SandboxRuntime.PYTHON,
            phase=SandboxPhase.BUILD_TEST,
        )
    # Zero silent fallback to host Popen
    popen_mock.assert_not_called()


def test_timeout_triggers_force_remove_and_orphan_reaper_cleans_containers_and_networks(
    tmp_path: Path, monkeypatch
):
    repo = tmp_path / "channel-app"
    repo.mkdir()
    runner = DockerSandboxRunner()

    removed: list[list[str]] = []

    def fake_run(cmd, *args, **kwargs):
        if cmd[:2] == ["docker", "info"]:
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="29.9.2\n", stderr="")
        if cmd[:2] == ["docker", "ps"]:
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="cid-live\ncid-dead\n", stderr="")
        if cmd[:3] == ["docker", "network", "ls"]:
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="net-dead\n", stderr="")
        if cmd[:3] == ["docker", "volume", "ls"]:
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="aaise-cache-runabc\n", stderr="")
        if cmd[:3] == ["docker", "volume", "create"]:
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="aaise-cache-runabc\n", stderr="")
        if cmd[:2] == ["docker", "inspect"]:
            target = cmd[-1]
            if target == "cid-live":
                # Live PID with very old created_at=0 MUST NEVER be reaped
                labels = {
                    "aaise.managed": "true",
                    "aaise.instance_id": "other-inst",
                    "aaise.run_id": "other-run",
                    "aaise.host_pid": str(os.getpid()),
                    "aaise.created_at": "0",
                }
            else:
                labels = {
                    "aaise.managed": "true",
                    "aaise.instance_id": "dead-inst",
                    "aaise.run_id": "dead-run",
                    "aaise.host_pid": "99999999",
                    "aaise.created_at": "1",
                }
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=json.dumps(labels), stderr="")
        if cmd[:3] in (["docker", "network", "inspect"], ["docker", "volume", "inspect"]):
            labels = {
                "aaise.managed": "true",
                "aaise.instance_id": "dead-inst",
                "aaise.run_id": "dead-run",
                "aaise.host_pid": "99999999",
                "aaise.created_at": "1",
            }
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=json.dumps(labels), stderr="")
        removed.append(cmd)
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    class HangingProc:
        def __init__(self, *args, **kwargs):
            self.returncode = None
            self._calls = 0

        def communicate(self, timeout=None):
            self._calls += 1
            if self._calls == 1:
                raise subprocess.TimeoutExpired(cmd="docker", timeout=timeout or 1)
            return "", "killed"

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(subprocess, "Popen", HangingProc)

    with pytest.raises(subprocess.TimeoutExpired):
        runner.run_command(
            runtime=SandboxRuntime.PYTHON,
            phase=SandboxPhase.BUILD_TEST,
            cmd=["python", "-m", "compileall", "-q", str(repo)],
            safe_cwd=repo,
            timeout_seconds=1,
            workflow_run_id="run-abc",
            subsystem="channel",
        )

    assert any(cmd[:3] == ["docker", "rm", "-f"] and cmd[3].startswith("aaise-sbx-runabc-channel-") for cmd in removed)

    counts = runner.reap_orphan_sandboxes(stale_after_seconds=60)
    # cid-live was skipped despite created_at=0; only dead-PID cid-dead, net-dead, and aaise-cache-runabc were reaped
    assert counts == {"containers": 1, "networks": 1, "volumes": 1}
    assert not any(cmd == ["docker", "rm", "-f", "cid-live"] for cmd in removed)
    assert ["docker", "rm", "-f", "cid-dead"] in removed


def test_workspace_quota_and_windows_mount_path_conversion(tmp_path: Path):
    repo = tmp_path / "channel-app"
    repo.mkdir()
    (repo / "big.bin").write_bytes(b"x" * (2 * 1024 * 1024))
    with pytest.raises(SandboxPolicyError, match="exceeds sandbox disk quota"):
        enforce_workspace_quota(repo, max_mb=1)

    mount_str = to_docker_mount_path(repo)
    assert "\\" not in mount_str
    assert not mount_str.startswith("\\\\?\\")


def test_docker_aware_process_info_and_stop_all():
    runner = MagicMock(spec=DockerSandboxRunner)
    pm = ProjectProcessManager(base_workspace_dir=".", docker_runner=runner)
    info = ProcessInfo(
        project_id="proj-1",
        subsystem="channel-app",
        pid=0,
        port=8100,
        url="http://127.0.0.1:8100",
        command=["dotnet", "run"],
        cwd="/workspace",
        process=None,
        execution_mode="docker",
        container_id="abc123",
        container_name="aaise-sbx-run1-channel",
        network_name="aaise-net-run1",
        published_ports={8100: 8080},
    )
    pm._processes["proj-1_channel-app"] = info

    assert info.is_alive() is True
    data = info.to_dict()
    assert data["execution_mode"] == "docker"
    assert data["container_name"] == "aaise-sbx-run1-channel"
    assert data["network_name"] == "aaise-net-run1"
    assert data["published_ports"] == {8100: 8080}

    pm.stop_all()
    runner.force_remove_container.assert_called_once_with("aaise-sbx-run1-channel")
    assert info.status == "STOPPED"


def test_agent3_self_healing_build_verification_runs_via_docker_mode(tmp_path: Path, monkeypatch):
    from src.application.agents.main_coder import MainCodingAgent

    repo = tmp_path / "channel-app"
    repo.mkdir()
    (repo / "app.py").write_text("def hello():\n    return 'ok'\n", encoding="utf-8")
    monkeypatch.setattr(settings, "AAISE_EXECUTION_MODE", "docker")

    invocations: list[list[str]] = []

    def fake_docker_run(self, *, runtime, phase, cmd, safe_cwd, **kwargs):
        invocations.append(cmd)
        assert runtime == SandboxRuntime.PYTHON
        assert phase == SandboxPhase.BUILD_TEST
        if len(invocations) == 1:
            return subprocess.CompletedProcess(args=cmd, returncode=1, stdout="", stderr="SyntaxError: invalid syntax")
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(DockerSandboxRunner, "run_command", fake_docker_run)

    agent = MainCodingAgent(resolver=MagicMock(), git_service=MagicMock())
    ok1, log1 = agent._execute_build_verification(str(repo), "python")
    assert ok1 is False
    assert "SyntaxError" in log1

    ok2, log2 = agent._execute_build_verification(str(repo), "python")
    assert ok2 is True
    assert "passed" in log2.lower()
    assert len(invocations) == 2


def test_cleanup_workflow_resources_and_atexit_remove_tracked_volumes(monkeypatch):
    runner = DockerSandboxRunner()
    docker_calls: list[list[str]] = []

    def fake_run(cmd, *args, **kwargs):
        docker_calls.append(cmd)
        if cmd[:2] == ["docker", "ps"]:
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="cid-run1\n", stderr="")
        if cmd[:3] == ["docker", "network", "ls"]:
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="net-run1\n", stderr="")
        if cmd[:3] == ["docker", "volume", "ls"]:
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="aaise-cache-run1\n", stderr="")
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    # Track volume & container then test workflow cleanup
    runner._active_volumes.add("aaise-cache-run1")
    counts = runner.cleanup_workflow_resources("run1")
    assert counts == {"containers": 1, "networks": 1, "volumes": 1}
    assert "aaise-cache-run1" not in runner._active_volumes
    assert any(cmd == ["docker", "volume", "rm", "-f", "aaise-cache-run1"] for cmd in docker_calls)

    # Test atexit cleanup removes both active containers and active volumes
    docker_calls.clear()
    runner._active_containers.add("aaise-sbx-live-c1")
    runner._active_volumes.add("aaise-cache-live-v1")
    runner.cleanup_active_resources()
    assert ["docker", "rm", "-f", "aaise-sbx-live-c1"] in docker_calls
    assert ["docker", "volume", "rm", "-f", "aaise-cache-live-v1"] in docker_calls
    assert not runner._active_containers
    assert not runner._active_volumes


def test_should_reap_resource_live_owner_never_reaped_and_unknown_owner_uses_stale_age():
    from src.infrastructure.execution.docker_sandbox import _should_reap_resource

    # Live owner is NEVER reaped even when stale_after_seconds=0 and created_at=0
    assert (
        _should_reap_resource(
            {"aaise.host_pid": str(os.getpid()), "aaise.created_at": "0", "aaise.instance_id": "inst-1"},
            now_ts=9999999999,
            stale_after_seconds=0,
        )
        is False
    )

    # Unknown owner (no host_pid): fresh resource is preserved, stale resource is reaped
    assert _should_reap_resource({"aaise.created_at": "1000"}, now_ts=1100, stale_after_seconds=3600) is False
    assert _should_reap_resource({"aaise.created_at": "1000"}, now_ts=5000, stale_after_seconds=3600) is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("final_status", "final_phase", "raise_exc", "expect_cleanup"),
    [
        ("AWAITING_APPROVAL", "SPEC_APPROVAL", False, False),
        ("COMPLETED", "COMPLETED", False, True),
        ("FAILED", "DEVELOPMENT", False, True),
        ("CANCELLED", "DEVELOPMENT", False, True),
        ("RELEASE_BLOCKED", "RELEASE_BLOCKED", False, True),
        ("RUNNING", "DEVELOPMENT", True, True),
    ],
)
async def test_orchestrator_finally_cleanup_policy(
    tmp_path: Path,
    monkeypatch,
    final_status: str,
    final_phase: str,
    raise_exc: bool,
    expect_cleanup: bool,
):
    from unittest.mock import AsyncMock

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from src.application.orchestration.orchestrator_service import OrchestratorService
    from src.domain.enums import AgentType
    from src.infrastructure.db.models import Base, ProjectAgentConfigORM, ProjectORM, WorkflowRunORM
    from src.infrastructure.git.git_service import GitService
    from src.infrastructure.llm.provider_resolver import LLMProviderResolver
    from src.infrastructure.orchestration.graph_builder import WorkflowGraphBuilder

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
    try:
        project = ProjectORM(name="CleanupTest", target_framework="python", custom_workspace_path=str(tmp_path))
        db.add(project)
        db.flush()
        for at in (AgentType.DOC_REVIEWER, AgentType.MAIN_CODING):
            db.add(
                ProjectAgentConfigORM(
                    project_id=project.id,
                    agent_type=at.value,
                    provider="bedrock",
                    model_name="global.anthropic.claude-sonnet-4-6",
                    is_enabled=True,
                )
            )
        db.commit()

        monkeypatch.setattr(settings, "AAISE_EXECUTION_MODE", "docker")
        cleaned_runs: list[str] = []

        def fake_cleanup(self, workflow_run_id: str):
            cleaned_runs.append(workflow_run_id)
            return {"containers": 0, "networks": 0, "volumes": 1}

        monkeypatch.setattr(DockerSandboxRunner, "cleanup_workflow_resources", fake_cleanup)

        async def fake_ainvoke(state, config=None):
            run_obj = db.query(WorkflowRunORM).first()
            assert run_obj is not None
            run_obj.status = final_status
            run_obj.current_phase = final_phase
            db.flush()
            if raise_exc:
                raise RuntimeError("boom")
            return state

        fake_graph = MagicMock()
        fake_graph.ainvoke = AsyncMock(side_effect=fake_ainvoke)
        monkeypatch.setattr(WorkflowGraphBuilder, "build_graph", lambda self: fake_graph)

        svc = OrchestratorService(
            db=db,
            resolver=LLMProviderResolver(),
            git_service=GitService(db=db, base_workspace_dir=str(tmp_path)),
        )

        if raise_exc:
            with pytest.raises(RuntimeError, match="boom"):
                await svc.start_workflow(project.id, "Build API")
        else:
            await svc.start_workflow(project.id, "Build API")

        assert bool(cleaned_runs) is expect_cleanup
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
