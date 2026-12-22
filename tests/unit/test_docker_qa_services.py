import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.domain.enums import SandboxPhase, SandboxRuntime
from src.domain.exceptions import SandboxPolicyError, SandboxUnavailableError
from src.infrastructure.config import settings
from src.infrastructure.execution.docker_sandbox import (
    DockerSandboxRunner,
    validate_and_normalize_command,
)
from src.infrastructure.execution.process_manager import ProjectProcessManager


def test_qa_service_command_allowlist_for_dotnet_python_and_node(tmp_path: Path):
    repo = tmp_path / "channel-app"
    repo.mkdir()

    assert validate_and_normalize_command(
        SandboxRuntime.DOTNET,
        SandboxPhase.QA_SERVICE,
        ["dotnet", "run", "--project", "channel-app.csproj", "--urls", "http://0.0.0.0:8080"],
        repo,
    )[:2] == ["dotnet", "run"]

    assert validate_and_normalize_command(
        SandboxRuntime.DOTNET,
        SandboxPhase.QA_SERVICE,
        ["dotnet", "ChannelApp.dll"],
        repo,
    ) == ["dotnet", "ChannelApp.dll"]

    assert validate_and_normalize_command(
        SandboxRuntime.PYTHON,
        SandboxPhase.QA_SERVICE,
        ["python3", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8080"],
        repo,
    )[:3] == ["python3", "-m", "uvicorn"]

    assert validate_and_normalize_command(
        SandboxRuntime.NODE,
        SandboxPhase.QA_SERVICE,
        ["node", "server.js", "--host", "0.0.0.0", "--port", "8080"],
        repo,
    )[:2] == ["node", "server.js"]

    assert validate_and_normalize_command(
        SandboxRuntime.NODE,
        SandboxPhase.QA_SERVICE,
        ["npm", "run", "start", "--", "-H", "0.0.0.0", "-p", "8080"],
        repo,
    )[:3] == ["npm", "run", "start"]

    # Reject disallowed commands in QA_SERVICE
    for rt, bad_cmd in (
        (SandboxRuntime.DOTNET, ["dotnet", "build"]),
        (SandboxRuntime.PYTHON, ["python3", "-c", "print(1)"]),
        (SandboxRuntime.NODE, ["node", "-e", "process.exit(0)"]),
        (SandboxRuntime.NODE, ["sh", "-c", "node server.js"]),
    ):
        with pytest.raises(SandboxPolicyError):
            validate_and_normalize_command(rt, SandboxPhase.QA_SERVICE, bad_cmd, repo)


def test_docker_start_project_requires_explicit_workflow_run_id(tmp_path: Path, monkeypatch):
    proj_dir = tmp_path / "proj-1"
    (proj_dir / "channel-app").mkdir(parents=True)
    (proj_dir / "channel-app" / "main.py").write_text("app = None\n", encoding="utf-8")
    monkeypatch.setattr(settings, "AAISE_EXECUTION_MODE", "docker")

    pm = ProjectProcessManager(base_workspace_dir=str(tmp_path))
    with pytest.raises(SandboxPolicyError, match="workflow_run_id"):
        pm.start_project("proj-1", "fastapi", subsystem="channel-app")


def test_docker_qa_services_internal_network_dns_loopback_and_teardown(tmp_path: Path, monkeypatch):
    proj_dir = tmp_path / "proj-qa"
    mock_dir = proj_dir / "mock-vendor-api"
    chan_dir = proj_dir / "channel-app"
    mock_dir.mkdir(parents=True)
    chan_dir.mkdir(parents=True)
    (mock_dir / "main.py").write_text("app = None\n", encoding="utf-8")
    (chan_dir / "channel-app.csproj").write_text("<Project />\n", encoding="utf-8")

    monkeypatch.setattr(settings, "AAISE_EXECUTION_MODE", "docker")

    docker_calls: list[list[str]] = []
    running_containers: set[str] = set()

    def fake_run(cmd, *args, **kwargs):
        docker_calls.append(cmd)
        if cmd[:2] == ["docker", "info"]:
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="29.9.2\n", stderr="")
        if cmd[:3] == ["docker", "network", "inspect"]:
            return subprocess.CompletedProcess(args=cmd, returncode=1, stdout="", stderr="not found")
        if cmd[:3] == ["docker", "network", "create"]:
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="net-id-1\n", stderr="")
        if cmd[:3] == ["docker", "volume", "create"]:
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="vol-1\n", stderr="")
        if cmd[:2] == ["docker", "run"]:
            name = cmd[cmd.index("--name") + 1]
            running_containers.add(name)
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=f"cid-{name}\n", stderr="")
        if cmd[:2] == ["docker", "inspect"]:
            target = cmd[-1]
            return subprocess.CompletedProcess(
                args=cmd,
                returncode=0,
                stdout="true\n" if target in running_containers else "false\n",
                stderr="",
            )
        if cmd[:2] == ["docker", "logs"]:
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="listening on 0.0.0.0:8080\n", stderr="")
        if cmd[:3] == ["docker", "rm", "-f"]:
            running_containers.discard(cmd[3])
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    pm = ProjectProcessManager(base_workspace_dir=str(tmp_path))
    run_id = "run-99887766-aabb"

    # 1. Start mock-vendor-api on --internal network
    mock_res = pm.start_project("proj-qa", "python", subsystem="mock-vendor-api", workflow_run_id=run_id)
    assert mock_res["status"] == "STARTED"
    assert mock_res["info"]["url"].startswith("http://127.0.0.1:")
    assert mock_res["info"]["network_name"] == "aaise-net-run99887766a"

    net_create_cmds = [c for c in docker_calls if c[:3] == ["docker", "network", "create"]]
    assert len(net_create_cmds) == 1
    assert "--internal" in net_create_cmds[0]
    assert "aaise.managed=true" in net_create_cmds[0]

    mock_run_cmds = [c for c in docker_calls if c[:2] == ["docker", "run"]]
    mock_service_cmd = mock_run_cmds[0]
    mock_proxy_cmd = mock_run_cmds[1]
    assert "-d" in mock_service_cmd
    assert "--network-alias" in mock_service_cmd and "mock-vendor-api" in mock_service_cmd
    assert "0.0.0.0" in mock_service_cmd
    assert f"127.0.0.1:{mock_res['info']['port']}:8080" in mock_proxy_cmd
    assert "aaise.kind=loopback_proxy" in mock_proxy_cmd

    # 2. Start channel-app requiring mock -> receives Docker internal DNS URL (not localhost!)
    chan_res = pm.start_project(
        "proj-qa",
        "dotnet",
        subsystem="channel-app",
        workflow_run_id=run_id,
        requires_mock=True,
    )
    assert chan_res["status"] == "STARTED"
    assert chan_res["info"]["url"].startswith("http://127.0.0.1:")

    all_run_cmds = [c for c in docker_calls if c[:2] == ["docker", "run"]]
    chan_service_cmd = all_run_cmds[-2]
    chan_proxy_cmd = all_run_cmds[-1]
    assert "MockVendor__BaseUrl=http://mock-vendor-api:8080" in chan_service_cmd
    assert "MOCK_VENDOR_URL=http://mock-vendor-api:8080" in chan_service_cmd
    assert "ASPNETCORE_URLS=http://0.0.0.0:8080" in chan_service_cmd
    assert f"127.0.0.1:{chan_res['info']['port']}:8080" in chan_proxy_cmd

    # 3. Logs & status work via Docker
    logs = pm.get_logs("proj-qa", subsystem="channel-app")
    assert "listening on 0.0.0.0:8080" in logs
    status = pm.get_status("proj-qa", subsystem="channel-app")
    assert status["status"] == "RUNNING"

    # 4. Stop all tears down both containers AND the per-run --internal network
    pm.stop_all()
    assert any(c[:3] == ["docker", "network", "rm"] and c[3] == "aaise-net-run99887766a" for c in docker_calls)


def test_docker_channel_fails_closed_when_required_mock_unavailable(tmp_path: Path, monkeypatch):
    proj_dir = tmp_path / "proj-nomock"
    chan_dir = proj_dir / "channel-app"
    chan_dir.mkdir(parents=True)
    (chan_dir / "main.py").write_text("app = None\n", encoding="utf-8")
    monkeypatch.setattr(settings, "AAISE_EXECUTION_MODE", "docker")

    pm = ProjectProcessManager(base_workspace_dir=str(tmp_path))
    with pytest.raises(SandboxUnavailableError, match="Mock vendor API container is unavailable"):
        pm.start_project(
            "proj-nomock",
            "fastapi",
            subsystem="channel-app",
            workflow_run_id="run-fail-mock",
            requires_mock=True,
        )


def test_node_docker_service_command_includes_explicit_host_and_port_flags(tmp_path: Path):
    express_dir = tmp_path / "express-app"
    express_dir.mkdir()
    (express_dir / "server.js").write_text("console.log('hi');\n", encoding="utf-8")
    express_cmd = ProjectProcessManager._build_docker_service_command(SandboxRuntime.NODE, express_dir, 8080)
    assert express_cmd == ["node", "server.js", "--host", "0.0.0.0", "--port", "8080"]

    next_dir = tmp_path / "next-app"
    next_dir.mkdir()
    (next_dir / "package.json").write_text(json.dumps({"dependencies": {"next": "15.0.0"}}), encoding="utf-8")
    next_cmd = ProjectProcessManager._build_docker_service_command(SandboxRuntime.NODE, next_dir, 8080)
    assert next_cmd == ["npm", "run", "start", "--", "-H", "0.0.0.0", "-p", "8080"]


@pytest.mark.asyncio
async def test_fastapi_lifespan_reaps_orphans_only_in_docker_mode(monkeypatch):
    from src.api.main import create_app, lifespan

    monkeypatch.setattr("src.api.main.check_database_connection", lambda: None)
    reap_mock = MagicMock(return_value={"containers": 1, "networks": 1, "volumes": 1})
    monkeypatch.setattr(DockerSandboxRunner, "reap_orphan_sandboxes", reap_mock)

    app = create_app()

    monkeypatch.setattr(settings, "AAISE_EXECUTION_MODE", "local")
    async with lifespan(app):
        pass
    reap_mock.assert_not_called()

    monkeypatch.setattr(settings, "AAISE_EXECUTION_MODE", "docker")
    async with lifespan(app):
        pass
    reap_mock.assert_called_once()
