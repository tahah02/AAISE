import sys
import tempfile
import uuid
import pytest
from pathlib import Path
from src.infrastructure.execution.process_manager import (
    ProjectProcessManager,
    find_available_port,
)


def test_find_available_port():
    port = find_available_port(5200, reserved_ports={5200})
    assert port > 5200


def test_resolve_launch_details_csharp(tmp_path):
    mgr = ProjectProcessManager(base_workspace_dir=str(tmp_path))
    proj_id = uuid.uuid4()
    channel_dir = tmp_path / str(proj_id) / "channel-app"
    channel_dir.mkdir(parents=True)
    (channel_dir / "channel-app.csproj").write_text("<Project />", encoding="utf-8")

    cmd, cwd, port, url = mgr._resolve_launch_details(proj_id, "DOTNET_CSHARP")
    assert "dotnet" in cmd[0]
    assert "run" in cmd[1]
    assert str(cwd) == str(channel_dir)
    assert f":{port}/swagger" in url


def test_resolve_launch_details_fastapi(tmp_path):
    mgr = ProjectProcessManager(base_workspace_dir=str(tmp_path))
    proj_id = uuid.uuid4()
    channel_dir = tmp_path / str(proj_id) / "channel-app"
    channel_dir.mkdir(parents=True)
    (channel_dir / "src").mkdir()
    (channel_dir / "src" / "main.py").write_text("# api", encoding="utf-8")

    cmd, cwd, port, url = mgr._resolve_launch_details(proj_id, "PYTHON_FASTAPI")
    assert "uvicorn" in " ".join(cmd)
    assert f":{port}/docs" in url


def test_resolve_launch_details_frontend(tmp_path):
    mgr = ProjectProcessManager(base_workspace_dir=str(tmp_path))
    proj_id = uuid.uuid4()
    frontend_dir = tmp_path / str(proj_id) / "frontend"
    frontend_dir.mkdir(parents=True)
    (frontend_dir / "package.json").write_text("{}", encoding="utf-8")

    cmd, cwd, port, url = mgr._resolve_launch_details(proj_id, "TYPESCRIPT_NEXTJS", subsystem="frontend")
    assert "npm" in cmd[0]
    assert "run" in cmd[1]
    assert str(cwd) == str(frontend_dir)
    assert f":{port}" in url


def test_start_and_stop_mock_process(tmp_path):
    mgr = ProjectProcessManager(base_workspace_dir=str(tmp_path))
    proj_id = uuid.uuid4()
    channel_dir = tmp_path / str(proj_id) / "channel-app"
    channel_dir.mkdir(parents=True)

    # Monkeypatch launch details to run a safe python echo process
    def dummy_launch(*args, **kwargs):
        cmd = [sys.executable, "-c", "import time, sys; sys.stdout.write('Service started\\n'); sys.stdout.flush(); time.sleep(5)"]
        return cmd, channel_dir, 5555, "http://localhost:5555"

    mgr._resolve_launch_details = dummy_launch

    res = mgr.start_project(proj_id, "DOTNET_CSHARP")
    assert res["status"] == "RUNNING"
    assert res["info"]["port"] == 5555
    assert res["info"]["pid"] > 0

    status = mgr.get_status(proj_id)
    assert status["status"] == "RUNNING"

    # Stop process
    stop_res = mgr.stop_project(proj_id)
    assert stop_res["status"] == "STOPPED"

    status_after = mgr.get_status(proj_id)
    assert status_after["status"] == "STOPPED"


def test_resolve_launch_details_mock_vendor_csharp(tmp_path):
    mgr = ProjectProcessManager(base_workspace_dir=str(tmp_path))
    proj_id = uuid.uuid4()
    mock_dir = tmp_path / str(proj_id) / "mock-vendor-api"
    mock_dir.mkdir(parents=True)
    (mock_dir / "mock-vendor-api.csproj").write_text("<Project />", encoding="utf-8")

    cmd, cwd, port, url = mgr._resolve_launch_details(proj_id, "DOTNET_CSHARP", subsystem="mock-vendor-api")
    assert cmd[0] == "dotnet"
    assert "run" in cmd
    assert port >= 5100
    assert str(cwd) == str(mock_dir)
    assert f":{port}/swagger" in url


def test_resolve_launch_details_mock_vendor_mixed_stack_python_in_csharp_project(tmp_path):
    mgr = ProjectProcessManager(base_workspace_dir=str(tmp_path))
    proj_id = uuid.uuid4()
    mock_dir = tmp_path / str(proj_id) / "mock-vendor-api"
    mock_dir.mkdir(parents=True)
    (mock_dir / "main.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n", encoding="utf-8")

    # Even though project target_framework is DOTNET_CSHARP, disk files reveal Python FastAPI mock
    cmd, cwd, port, url = mgr._resolve_launch_details(proj_id, "DOTNET_CSHARP", subsystem="mock-vendor-api")
    assert "uvicorn" in " ".join(cmd)
    assert port >= 5100
    assert f":{port}/docs" in url


def test_resolve_launch_details_mock_vendor_node(tmp_path):
    mgr = ProjectProcessManager(base_workspace_dir=str(tmp_path))
    proj_id = uuid.uuid4()
    mock_dir = tmp_path / str(proj_id) / "mock-vendor-api"
    mock_dir.mkdir(parents=True)
    (mock_dir / "package.json").write_text('{"scripts":{"start":"node server.js"}}', encoding="utf-8")

    cmd, cwd, port, url = mgr._resolve_launch_details(proj_id, "DOTNET_CSHARP", subsystem="mock-vendor-api")
    assert "npm" in cmd[0]
    assert "start" in cmd
    assert port >= 5100


def test_start_channel_auto_injects_running_mock_vendor_url(tmp_path, monkeypatch):
    mgr = ProjectProcessManager(base_workspace_dir=str(tmp_path))
    proj_id = uuid.uuid4()
    mock_dir = tmp_path / str(proj_id) / "mock-vendor-api"
    channel_dir = tmp_path / str(proj_id) / "channel-app"
    mock_dir.mkdir(parents=True)
    channel_dir.mkdir(parents=True)

    captured_envs: dict[str, dict[str, str]] = {}

    class DummyPopen:
        def __init__(self, cmd, cwd, env, **kwargs):
            self.pid = 42424
            self.returncode = None
            self.stdout = None
            captured_envs[Path(cwd).name] = dict(env)

        def poll(self):
            return None

        def terminate(self):
            self.returncode = 0

        def wait(self, timeout=None):
            return 0

    import subprocess
    monkeypatch.setattr(subprocess, "Popen", DummyPopen)

    def fake_resolve(pid, tf, subsystem="channel-app"):
        if subsystem == "mock-vendor-api":
            return ["mock"], mock_dir, 5123, "http://localhost:5123/swagger"
        return ["channel"], channel_dir, 5023, "http://localhost:5023/swagger"

    mgr._resolve_launch_details = fake_resolve

    mgr.start_project(proj_id, "DOTNET_CSHARP", subsystem="mock-vendor-api")
    mgr.start_project(proj_id, "DOTNET_CSHARP", subsystem="channel-app")

    assert captured_envs["channel-app"]["MockVendor__BaseUrl"] == "http://127.0.0.1:5123"
    assert captured_envs["channel-app"]["MOCK_VENDOR_URL"] == "http://127.0.0.1:5123"
    mgr._processes.clear()

