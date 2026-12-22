import json
import subprocess
import time
import urllib.request
import uuid
from pathlib import Path

import pytest

from src.domain.enums import SandboxPhase, SandboxRuntime
from src.infrastructure.config import settings
from src.infrastructure.execution.docker_sandbox import DockerSandboxRunner
from src.infrastructure.execution.process_manager import ProjectProcessManager


def _is_docker_daemon_available() -> bool:
    try:
        proc = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=5,
            shell=False,
            check=False,
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _assert_zero_leftovers_for_run(run_id: str) -> None:
    filters = ["--filter", "label=aaise.managed=true", "--filter", f"label=aaise.run_id={run_id}"]
    ps = subprocess.run(["docker", "ps", "-aq", *filters], capture_output=True, text=True, timeout=10, check=False)
    nets = subprocess.run(
        ["docker", "network", "ls", "-q", *filters], capture_output=True, text=True, timeout=10, check=False
    )
    vols = subprocess.run(
        ["docker", "volume", "ls", "-q", *filters], capture_output=True, text=True, timeout=10, check=False
    )
    assert ps.stdout.strip() == "", f"Leftover containers for {run_id}: {ps.stdout}"
    assert nets.stdout.strip() == "", f"Leftover networks for {run_id}: {nets.stdout}"
    assert vols.stdout.strip() == "", f"Leftover volumes for {run_id}: {vols.stdout}"


pytestmark = pytest.mark.skipif(
    not _is_docker_daemon_available(),
    reason="Docker daemon unreachable (live Docker sandbox NOT verified)",
)


def test_live_python_workspace_rw_host_fs_blocked_env_scrubbed_egress_blocked(tmp_path: Path):
    run_id = f"livepy-{uuid.uuid4().hex[:10]}"
    repo = tmp_path / "channel-app"
    nested = repo / "nested_long_dir_segment_alpha" / "nested_long_dir_segment_beta"
    nested.mkdir(parents=True)
    (nested / "sample.py").write_text("VALUE = 42\n", encoding="utf-8")

    test_script = repo / "test_sandbox_guarantees.py"
    test_script.write_text(
        "import os, pathlib, socket, unittest\n"
        "class SandboxGuaranteesTest(unittest.TestCase):\n"
        "    def test_workspace_rw_and_host_fs_blocked(self):\n"
        "        ws = pathlib.Path('/workspace')\n"
        "        self.assertTrue((ws / 'nested_long_dir_segment_alpha' / 'nested_long_dir_segment_beta' / 'sample.py').exists())\n"
        "        (ws / 'probe_out.txt').write_text('written-inside-container', encoding='utf-8')\n"
        "        self.assertFalse(os.path.exists('C:\\\\Windows'))\n"
        "        self.assertFalse(os.path.exists('D:\\\\'))\n"
        "        with self.assertRaises(OSError):\n"
        "            pathlib.Path('/etc/aaise_escape_test').write_text('nope')\n"
        "    def test_cache_is_read_only_in_build_test(self):\n"
        "        with self.assertRaises(OSError):\n"
        "            pathlib.Path('/cache/mutate.txt').write_text('nope')\n"
        "    def test_api_keys_absent_in_container_env(self):\n"
        "        self.assertNotIn('AWS_BEARER_TOKEN_BEDROCK', os.environ)\n"
        "        self.assertNotIn('GEMINI_API_KEY', os.environ)\n"
        "        self.assertEqual(os.environ.get('SAFE_PROBE'), 'ok')\n"
        "    def test_external_network_egress_blocked(self):\n"
        "        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)\n"
        "        s.settimeout(2.0)\n"
        "        try:\n"
        "            with self.assertRaises(OSError):\n"
        "                s.connect(('1.1.1.1', 80))\n"
        "        finally:\n"
        "            s.close()\n",
        encoding="utf-8",
    )

    runner = DockerSandboxRunner()
    try:
        proc = runner.run_command(
            runtime=SandboxRuntime.PYTHON,
            phase=SandboxPhase.BUILD_TEST,
            cmd=["python3", "-m", "unittest", "discover", "-s", ".", "-p", "test_*.py", "-v"],
            safe_cwd=repo,
            timeout_seconds=120,
            workflow_run_id=run_id,
            subsystem="channel",
            extra_env={
                "AWS_BEARER_TOKEN_BEDROCK": "should-be-scrubbed-12345",
                "GEMINI_API_KEY": "should-be-scrubbed-67890",
                "SAFE_PROBE": "ok",
            },
        )
        assert proc.returncode == 0, f"Container test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        assert (repo / "probe_out.txt").read_text(encoding="utf-8") == "written-inside-container"
    finally:
        runner.cleanup_workflow_resources(run_id)

    _assert_zero_leftovers_for_run(run_id)
    assert (repo / "probe_out.txt").exists()
    assert (nested / "sample.py").exists()


def test_live_timeout_forces_container_removal(tmp_path: Path):
    run_id = f"liveto-{uuid.uuid4().hex[:10]}"
    repo = tmp_path / "channel-app"
    repo.mkdir(parents=True)
    (repo / "test_hang.py").write_text(
        "import time, unittest\n"
        "class HangTest(unittest.TestCase):\n"
        "    def test_sleep(self):\n"
        "        time.sleep(20)\n",
        encoding="utf-8",
    )

    runner = DockerSandboxRunner()
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            runner.run_command(
                runtime=SandboxRuntime.PYTHON,
                phase=SandboxPhase.BUILD_TEST,
                cmd=["python3", "-m", "unittest", "discover", "-s", ".", "-p", "test_*.py"],
                safe_cwd=repo,
                timeout_seconds=2,
                workflow_run_id=run_id,
                subsystem="channel",
            )
    finally:
        runner.cleanup_workflow_resources(run_id)

    _assert_zero_leftovers_for_run(run_id)
    assert (repo / "test_hang.py").exists()


def test_live_node_build_test_under_noexec_tmp_and_ro_cache(tmp_path: Path):
    run_id = f"livend-{uuid.uuid4().hex[:10]}"
    repo = tmp_path / "channel-app"
    repo.mkdir(parents=True)
    (repo / "server.js").write_text("module.exports = { ok: true };\n", encoding="utf-8")
    (repo / "server.test.js").write_text(
        "const test = require('node:test');\n"
        "const assert = require('node:assert');\n"
        "const app = require('./server.js');\n"
        "test('exports ok', () => { assert.strictEqual(app.ok, true); });\n",
        encoding="utf-8",
    )

    runner = DockerSandboxRunner()
    try:
        chk = runner.run_command(
            runtime=SandboxRuntime.NODE,
            phase=SandboxPhase.BUILD_TEST,
            cmd=["node", "--check", "server.js"],
            safe_cwd=repo,
            timeout_seconds=120,
            workflow_run_id=run_id,
            subsystem="channel",
        )
        assert chk.returncode == 0, f"node --check failed: {chk.stderr}"

        tst = runner.run_command(
            runtime=SandboxRuntime.NODE,
            phase=SandboxPhase.BUILD_TEST,
            cmd=["node", "--test", "server.test.js"],
            safe_cwd=repo,
            timeout_seconds=120,
            workflow_run_id=run_id,
            subsystem="channel",
        )
        assert tst.returncode == 0, f"node --test failed: {tst.stdout}\n{tst.stderr}"
    finally:
        runner.cleanup_workflow_resources(run_id)

    _assert_zero_leftovers_for_run(run_id)
    assert (repo / "server.js").exists()


def test_live_qa_service_loopback_http_resource_limits_and_egress_blocked(tmp_path: Path, monkeypatch):
    run_id = f"liveqa-{uuid.uuid4().hex[:10]}"
    proj_id = f"proj-{uuid.uuid4().hex[:8]}"
    proj_dir = tmp_path / proj_id
    chan_dir = proj_dir / "channel-app"
    chan_dir.mkdir(parents=True)

    (chan_dir / "server.js").write_text(
        "const http = require('node:http');\n"
        "const net = require('node:net');\n"
        "const port = Number(process.env.PORT || 8080);\n"
        "const server = http.createServer((req, res) => {\n"
        "  if (req.url === '/health') {\n"
        "    res.writeHead(200, { 'Content-Type': 'application/json' });\n"
        "    res.end(JSON.stringify({ ok: true }));\n"
        "    return;\n"
        "  }\n"
        "  if (req.url === '/egress') {\n"
        "    const sock = net.createConnection({ host: '1.1.1.1', port: 80, timeout: 1500 });\n"
        "    sock.on('connect', () => { sock.destroy(); res.writeHead(200); res.end(JSON.stringify({ egress_blocked: false })); });\n"
        "    sock.on('error', () => { res.writeHead(200); res.end(JSON.stringify({ egress_blocked: true })); });\n"
        "    sock.on('timeout', () => { sock.destroy(); res.writeHead(200); res.end(JSON.stringify({ egress_blocked: true })); });\n"
        "    return;\n"
        "  }\n"
        "  res.writeHead(404); res.end();\n"
        "});\n"
        "server.listen(port, '0.0.0.0', () => console.log('READY on 0.0.0.0:' + port));\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(settings, "AAISE_EXECUTION_MODE", "docker")
    runner = DockerSandboxRunner()
    pm = ProjectProcessManager(base_workspace_dir=str(tmp_path), docker_runner=runner)
    try:
        res = pm.start_project(
            proj_id,
            "node",
            subsystem="channel-app",
            workflow_run_id=run_id,
            runtime=SandboxRuntime.NODE,
        )
        assert res["status"] == "STARTED"
        host_port = res["info"]["port"]
        cname = res["info"]["container_name"]

        # Verify container hardening & resource limits via docker inspect
        insp = subprocess.run(
            ["docker", "inspect", cname],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        host_cfg = json.loads(insp.stdout)[0]["HostConfig"]
        assert host_cfg["ReadonlyRootfs"] is True
        assert host_cfg["CapDrop"] == ["ALL"]
        assert host_cfg["PidsLimit"] == settings.AAISE_SANDBOX_PIDS_LIMIT
        assert host_cfg["NanoCpus"] > 0
        assert host_cfg["Memory"] > 0

        # Wait for Node HTTP server to become reachable on host loopback (Agent 4 path)
        health_body = None
        deadline = time.time() + 15.0
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{host_port}/health", timeout=2) as resp:
                    if resp.status == 200:
                        health_body = json.loads(resp.read().decode("utf-8"))
                        break
            except OSError:
                time.sleep(0.3)

        assert health_body == {"ok": True}, f"Loopback QA failed; container logs: {pm.get_logs(proj_id, 'channel-app')}"

        with urllib.request.urlopen(f"http://127.0.0.1:{host_port}/egress", timeout=5) as resp:
            egress_body = json.loads(resp.read().decode("utf-8"))
        assert egress_body == {"egress_blocked": True}
    finally:
        pm.stop_all()
        runner.cleanup_workflow_resources(run_id)

    _assert_zero_leftovers_for_run(run_id)
    assert (chan_dir / "server.js").exists()
