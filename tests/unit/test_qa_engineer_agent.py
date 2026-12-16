import json
import shutil
import tempfile
from pathlib import Path
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.application.agents.qa_engineer import QAEngineerAgent
from src.domain.enums import AgentType, LLMProvider
from src.domain.tools import execute_file_write
from src.infrastructure.db.models import (
    Base,
    ProjectORM,
    ProjectAgentConfigORM,
    AgentTaskORM,
    AgentExecutionORM,
    TestRunORM,
    TestResultORM,
    DefectORM,
)
from src.infrastructure.llm.provider_resolver import LLMProviderResolver
from src.infrastructure.llm.token_tracker import TokenTrackerService
from src.ports.agent import AgentContext
from src.ports.llm_gateway import ILLMGateway, LLMRequest, LLMResponse, TokenUsage


class FakeQALLMAdapter(ILLMGateway):
    def __init__(self, simulate_failure: bool = False):
        self.simulate_failure = simulate_failure

    async def complete(self, request: LLMRequest) -> LLMResponse:
        if self.simulate_failure:
            data = {
                "test_results": [
                    {
                        "test_key": "TC01",
                        "category": "CONTRACT",
                        "endpoint": "/api/v1/auth/login",
                        "http_method": "POST",
                        "expected_status": 200,
                        "actual_status": 500,
                        "status": "FAILED",
                        "severity": "CRITICAL",
                        "details": "Internal server error on database connection",
                    }
                ],
                "overall_summary": "1 test failed.",
            }
        else:
            data = {
                "test_results": [
                    {
                        "test_key": "TC01",
                        "category": "CONTRACT",
                        "endpoint": "/api/v1/auth/login",
                        "http_method": "POST",
                        "expected_status": 200,
                        "actual_status": 200,
                        "status": "PASSED",
                        "details": "Contract schema matches successfully",
                    }
                ],
                "test_files": {
                    "channel-app.Tests/channel-app.Tests.csproj": "<Project Sdk=\"Microsoft.NET.Sdk\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup><ItemGroup><PackageReference Include=\"Microsoft.NET.Test.Sdk\" Version=\"17.8.0\"/><PackageReference Include=\"xunit\" Version=\"2.6.2\"/><PackageReference Include=\"xunit.runner.visualstudio\" Version=\"2.5.4\"/></ItemGroup></Project>",
                    "channel-app.Tests/UnitTests.cs": "using Xunit;\npublic class DummyTests { [Fact] public void Test1() => Assert.True(true); }",
                },
                "overall_summary": "All tests passed.",
            }

        return LLMResponse(
            provider=request.provider,
            model=request.model or "fake-qa-model",
            finish_reason="stop",
            content=json.dumps(data),
            usage=TokenUsage(prompt_tokens=300, completion_tokens=100, total_tokens=400),
            latency_ms=150,
        )

    async def list_models(self, provider: LLMProvider) -> list[str]:
        return ["fake-qa-model"]


@pytest.fixture
def qa_setup():
    tmp = tempfile.mkdtemp(prefix="aaise_agent4_test_")
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    project = ProjectORM(name="QA Test Project", target_framework="fastapi")
    session.add(project)
    session.flush()

    config = ProjectAgentConfigORM(
        project_id=project.id,
        agent_type=AgentType.QA_ENGINEER.value,
        is_enabled=True,
        provider="groq",
        model_name="openai/gpt-oss-120b",
    )
    session.add(config)

    task = AgentTaskORM(
        project_id=project.id,
        agent_name="Agent 4: Independent QA Engineer",
        task_type="QA_VERIFICATION",
    )
    session.add(task)
    session.flush()

    execution = AgentExecutionORM(agent_task_id=task.id)
    session.add(execution)
    session.commit()

    # Place an XUnit Test Specification in workspace
    spec_content = "# XUnit Test Specification\n\n- TC01: POST /api/v1/auth/login expects 200"
    execute_file_write(tmp, "docs/XUNIT_TEST_SPEC.md", spec_content)

    yield session, project, task, execution, tmp

    session.close()
    shutil.rmtree(tmp, ignore_errors=True)


@pytest.mark.asyncio
async def test_qa_agent_executes_specs_and_records_passed_run(qa_setup, monkeypatch):
    session, project, task, execution, tmp = qa_setup

    channel_dir = Path(tmp) / "channel-app"
    channel_dir.mkdir(parents=True, exist_ok=True)
    (channel_dir / "main.py").write_text("# runnable stub", encoding="utf-8")

    resolver = LLMProviderResolver(litellm_adapter=FakeQALLMAdapter(simulate_failure=False))
    tracker = TokenTrackerService(db=session)

    agent = QAEngineerAgent(resolver=resolver, tracker=tracker, db=session)

    async def fake_live_run(project_id, target_framework, test_cases, workspace_path):
        executed = [
            {**tc, "actual_status": 200, "status": "PASSED", "latency": "12ms"}
            for tc in test_cases
        ]
        return True, executed, "Live runner passed"

    monkeypatch.setattr(agent, "_execute_live_http_tests", fake_live_run)

    context = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp,
    )

    result = await agent.execute(context, "Verify contract conformance.")

    assert result.success is True
    assert result.metadata["overall_status"] == "PASSED"
    assert result.metadata["passed_count"] == 1
    assert result.metadata["failed_count"] == 0

    # Verify database persistence
    test_run = session.query(TestRunORM).filter_by(project_id=project.id).first()
    assert test_run is not None
    assert test_run.status == "PASSED"
    assert test_run.passed_count == 1

    res = session.query(TestResultORM).filter_by(test_run_id=test_run.id).first()
    assert res is not None
    assert res.status == "PASSED"


@pytest.mark.asyncio
async def test_qa_agent_records_failure_and_creates_defect(qa_setup, monkeypatch):
    session, project, task, execution, tmp = qa_setup

    channel_dir = Path(tmp) / "channel-app"
    channel_dir.mkdir(parents=True, exist_ok=True)
    (channel_dir / "main.py").write_text("# runnable stub", encoding="utf-8")

    resolver = LLMProviderResolver(litellm_adapter=FakeQALLMAdapter(simulate_failure=True))
    tracker = TokenTrackerService(db=session)

    agent = QAEngineerAgent(resolver=resolver, tracker=tracker, db=session)

    async def fake_live_fail(project_id, target_framework, test_cases, workspace_path):
        executed = [
            {**tc, "actual_status": 500, "status": "FAILED", "details": "Internal server error"}
            for tc in test_cases
        ]
        return False, executed, "Live runner failed with 500"

    monkeypatch.setattr(agent, "_execute_live_http_tests", fake_live_fail)

    context = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp,
    )

    result = await agent.execute(context, "Verify contract conformance.")

    assert result.success is False
    assert result.metadata["overall_status"] == "FAILED"
    assert result.metadata["failed_count"] == 1
    assert result.metadata["defects_reported"] == 1

    # Verify DefectORM created
    defect = session.query(DefectORM).filter_by(project_id=project.id).first()
    assert defect is not None
    assert defect.status == "OPEN"
    assert defect.severity == "CRITICAL"
    assert "TC01" in defect.description


@pytest.mark.asyncio
async def test_qa_agent_scaffolds_physical_xunit_test_project(qa_setup):
    session, project, task, execution, tmp = qa_setup

    resolver = LLMProviderResolver(litellm_adapter=FakeQALLMAdapter(simulate_failure=False))
    tracker = TokenTrackerService(db=session)

    agent = QAEngineerAgent(resolver=resolver, tracker=tracker, db=session)

    # Create dummy channel-app directory with valid target framework
    channel_dir = Path(tmp) / "channel-app"
    channel_dir.mkdir(parents=True, exist_ok=True)
    (channel_dir / "channel-app.csproj").write_text(
        "<Project Sdk=\"Microsoft.NET.Sdk.Web\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
        encoding="utf-8"
    )

    context = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp,
        target_framework="csharp",
    )

    result = await agent.execute(context, "Verify contract conformance.")

    assert result.metadata["live_executed"] is False
    assert result.metadata["passed_count"] == 0
    # Verify physical test project files created dynamically
    tests_dir = Path(tmp) / "channel-app.Tests"
    assert tests_dir.exists()
    assert (tests_dir / "channel-app.Tests.csproj").exists()
    assert (tests_dir / "UnitTests.cs").exists()
    assert len(result.artifacts_created) >= 2


def test_qa_agent_parses_real_trx_results(tmp_path):
    trx_xml = """<?xml version="1.0" encoding="utf-8"?>
<TestRun id="123" name="TestRun" xmlns="http://microsoft.com/schemas/VisualStudio/TeamTest/2010">
  <Results>
    <UnitTestResult executionId="e1" testName="ChannelApp.Tests.UnitTests.UT_01_NameValidation" outcome="Passed" duration="00:00:00.0150000" />
    <UnitTestResult executionId="e2" testName="ChannelApp.Tests.IntegrationTests.IT_01_CreateStudent_Returns201" outcome="Passed" duration="00:00:00.0850000" />
    <UnitTestResult executionId="e3" testName="ChannelApp.Tests.IntegrationTests.IT_02_DuplicateEmail_Returns409" outcome="Failed" duration="00:00:00.0450000">
      <Output>
        <ErrorInfo>
          <Message>Assert.Equal() Failure: Expected 409, Actual 200</Message>
        </ErrorInfo>
      </Output>
    </UnitTestResult>
  </Results>
</TestRun>
"""
    trx_file = tmp_path / "test_results.trx"
    trx_file.write_text(trx_xml, encoding="utf-8")

    parsed = QAEngineerAgent._parse_trx_file(trx_file)

    assert len(parsed) == 3
    # Check UT-01
    assert parsed[0]["test_key"] == "UT-01"
    assert parsed[0]["category"] == "UNIT_TEST"
    assert parsed[0]["status"] == "PASSED"
    assert parsed[0]["duration"] == "15ms"

    # Check IT-01
    assert parsed[1]["test_key"] == "IT-01"
    assert parsed[1]["category"] == "INTEGRATION_TEST"
    assert parsed[1]["status"] == "PASSED"

    # Check IT-02 failure
    assert parsed[2]["test_key"] == "IT-02"
    assert parsed[2]["category"] == "INTEGRATION_TEST"
    assert parsed[2]["status"] == "FAILED"
    assert "Expected 409, Actual 200" in parsed[2]["details"]


@pytest.mark.asyncio
async def test_qa_agent_executes_live_http_contract_testing_and_clean_shutdown(qa_setup, monkeypatch):
    import http.server
    import threading
    from src.infrastructure.execution.process_manager import ProjectProcessManager

    session, project, task, execution, tmp = qa_setup

    # Start a real ephemeral test HTTP server
    class TestHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/health":
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"status":"healthy"}')
            elif self.path == "/api/users/1":
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"id":1,"name":"Alice"}')
            else:
                self.send_response(404)
                self.end_headers()

        def do_POST(self):
            content_length = int(self.headers.get("Content-Length", 0))
            if content_length > 0:
                self.rfile.read(content_length)
            if self.path == "/api/users":
                self.send_response(201)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"id":1,"name":"Alice"}')
            else:
                self.send_response(400)
                self.end_headers()

        def log_message(self, format, *args):
            pass  # Suppress console logging

    server = http.server.HTTPServer(("127.0.0.1", 0), TestHandler)
    server_port = server.server_address[1]
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    stop_called = False

    class MockPM:
        def start_project(self, project_id, target_framework, subsystem="channel-app"):
            return {
                "status": "RUNNING",
                "info": {"port": server_port, "pid": 99999},
            }

        def stop_project(self, project_id, subsystem=None):
            nonlocal stop_called
            stop_called = True
            server.shutdown()
            return {"status": "STOPPED"}

    monkeypatch.setattr(
        ProjectProcessManager,
        "get_instance",
        lambda *args, **kwargs: MockPM(),
    )

    test_cases = [
        {
            "test_key": "TC-01",
            "test_name": "Health check",
            "category": "HEALTH",
            "http_method": "GET",
            "endpoint": "/health",
            "expected_status": 200,
        },
        {
            "test_key": "TC-02",
            "test_name": "Create user",
            "category": "CONTRACT",
            "http_method": "POST",
            "endpoint": "/api/users",
            "payload": {"name": "Alice"},
            "expected_status": 201,
        },
    ]

    agent = QAEngineerAgent(
        resolver=LLMProviderResolver(litellm_adapter=FakeQALLMAdapter()),
        db=session,
    )

    all_passed, results, log = await agent._execute_live_http_tests(
        project_id=project.id,
        target_framework="python",
        test_cases=test_cases,
        workspace_path=tmp,
    )

    if not all_passed:
        for r in results:
            print("TEST RESULT:", r)
    assert all_passed is True
    assert len(results) == 2
    assert results[0]["status"] == "PASSED"
    assert results[0]["actual_status"] == 200
    assert results[1]["status"] == "PASSED"
    assert results[1]["actual_status"] == 201
    assert "curl -X POST" in results[1]["curl_command"]
    assert "Alice" in results[1]["curl_command"]
    # Verify clean shutdown was called
    assert stop_called is True


@pytest.mark.asyncio
async def test_qa_live_http_starts_and_stops_both_mock_and_channel_servers(qa_setup, monkeypatch):
    import httpx
    from src.infrastructure.execution.process_manager import ProjectProcessManager

    session, project, task, execution, tmp = qa_setup
    mock_dir = Path(tmp) / "mock-vendor-api"
    mock_dir.mkdir(parents=True, exist_ok=True)
    (mock_dir / "main.py").write_text("# mock", encoding="utf-8")

    started_order: list[str] = []
    stopped_subsystems: list[str] = []
    channel_extra_env: dict = {}

    class DualMockPM:
        def start_project(self, project_id, target_framework, subsystem="channel-app", extra_env=None):
            started_order.append(subsystem)
            if subsystem == "mock-vendor-api":
                return {"status": "RUNNING", "info": {"port": 5111, "pid": 11111}}
            if extra_env:
                channel_extra_env.update(extra_env)
            return {"status": "RUNNING", "info": {"port": 5011, "pid": 22222}}

        def stop_project(self, project_id, subsystem=None):
            if subsystem:
                stopped_subsystems.append(subsystem)
            return {"status": "STOPPED"}

    monkeypatch.setattr(ProjectProcessManager, "get_instance", lambda *args, **kwargs: DualMockPM())

    called_urls: list[str] = []

    class FakeResp:
        def __init__(self, status_code: int, text: str = "{}"):
            self.status_code = status_code
            self.text = text

    async def fake_get(self, url, *args, **kwargs):
        return FakeResp(200, '{"status":"healthy"}')

    async def fake_request(self, method, url, *args, **kwargs):
        called_urls.append(url)
        if "/api/v1/mock-vendor/verify-account" in url:
            return FakeResp(200, '{"success":true,"accountTitle":"Sarah Jenkins"}')
        if "/api/v1/beneficiaries" in url:
            return FakeResp(201, '{"id":"1","beneficiaryName":"Sarah Jenkins"}')
        return FakeResp(200, "{}")

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    monkeypatch.setattr(httpx.AsyncClient, "request", fake_request)

    agent = QAEngineerAgent(resolver=LLMProviderResolver(litellm_adapter=FakeQALLMAdapter()), db=session)
    test_cases = [
        {
            "test_key": "MT-01",
            "test_name": "Verify mock account",
            "category": "CONTRACT",
            "http_method": "POST",
            "endpoint": "/api/v1/mock-vendor/verify-account",
            "payload": {"accountNumber": "1234567890123", "bankCode": "1LINK001"},
            "expected_status": 200,
        },
        {
            "test_key": "IT-01",
            "test_name": "Add verified beneficiary",
            "category": "INTEGRATION",
            "http_method": "POST",
            "endpoint": "/api/v1/beneficiaries",
            "payload": {"accountNumber": "1234567890123", "bankCode": "1LINK001"},
            "expected_status": 201,
        },
    ]

    all_passed, results, _ = await agent._execute_live_http_tests(
        project_id=project.id,
        target_framework="DOTNET_CSHARP",
        test_cases=test_cases,
        workspace_path=tmp,
        stop_after_testing=True,
    )

    assert all_passed is True
    assert started_order == ["mock-vendor-api", "channel-app"]
    assert channel_extra_env["MockVendor__BaseUrl"] == "http://127.0.0.1:5111"
    assert channel_extra_env["MOCK_VENDOR_URL"] == "http://127.0.0.1:5111"
    assert any("127.0.0.1:5111/api/v1/mock-vendor/verify-account" in u for u in called_urls)
    assert any("localhost:5011/api/v1/beneficiaries" in u for u in called_urls)
    assert "channel-app" in stopped_subsystems
    assert "mock-vendor-api" in stopped_subsystems



@pytest.mark.asyncio
async def test_qa_agent_passes_tdd_context_and_merges_unit_with_live_http_results(qa_setup, monkeypatch):
    import httpx
    from src.infrastructure.execution.process_manager import ProjectProcessManager

    session, project, task, execution, tmp = qa_setup
    execute_file_write(
        tmp,
        "docs/TECHNICAL_DESIGN.md",
        "# TDD\n## 3.2 Mock Vendor\nPOST /api/v1/vendor/verify-account -> PK36SCBL0000001234567801",
    )
    execute_file_write(tmp, "channel-app/Program.cs", "// runnable channel app")
    execute_file_write(tmp, "channel-app/channel-app.Tests/channel-app.Tests.csproj", "<Project />")
    execute_file_write(tmp, "mock-vendor-api/main.py", "# runnable mock")

    captured_prompts: list[str] = []

    class ContractOnlyQAAdapter(ILLMGateway):
        async def complete(self, request: LLMRequest) -> LLMResponse:
            captured_prompts.append(request.messages[-1].content)
            data = {
                "test_results": [
                    {
                        "test_key": "MT-01",
                        "test_name": "Verify mock vendor account",
                        "category": "MOCK_VENDOR",
                        "http_method": "POST",
                        "endpoint": "/api/v1/vendor/verify-account",
                        "payload": {"accountNumber": "PK36SCBL0000001234567801"},
                        "expected_status": 200,
                    },
                    {
                        "test_key": "IT-01",
                        "test_name": "Create beneficiary",
                        "category": "INTEGRATION",
                        "http_method": "POST",
                        "endpoint": "/api/v1/beneficiaries",
                        "payload": {"accountNumber": "PK36SCBL0000001234567801"},
                        "expected_status": 201,
                    },
                ],
                "overall_summary": "All HTTP contracts specified.",
            }
            return LLMResponse(
                provider=request.provider,
                model="fake-qa",
                finish_reason="stop",
                content=json.dumps(data),
                usage=TokenUsage(prompt_tokens=100, completion_tokens=80, total_tokens=180),
                latency_ms=40,
            )

        async def list_models(self, provider: LLMProvider) -> list[str]:
            return ["fake-qa"]

    class StubPM:
        def start_project(self, project_id, target_framework, subsystem="channel-app", extra_env=None):
            port = 5155 if subsystem == "mock-vendor-api" else 5055
            return {"status": "RUNNING", "info": {"port": port, "pid": 33333}}

        def stop_project(self, project_id, subsystem=None):
            return {"status": "STOPPED"}

    class FakeResp:
        def __init__(self, code: int):
            self.status_code = code
            self.text = '{"ok":true}'

    async def fake_get(self, url, *args, **kwargs):
        return FakeResp(200)

    async def fake_req(self, method, url, *args, **kwargs):
        return FakeResp(200 if "/vendor/" in url else 201)

    monkeypatch.setattr(ProjectProcessManager, "get_instance", lambda *a, **kw: StubPM())
    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    monkeypatch.setattr(httpx.AsyncClient, "request", fake_req)

    agent = QAEngineerAgent(resolver=LLMProviderResolver(litellm_adapter=ContractOnlyQAAdapter()), db=session)
    monkeypatch.setattr(
        agent,
        "_execute_cli_tests",
        lambda *a, **kw: (
            True,
            "dotnet test passed",
            [{"test_key": "UT-01", "test_name": "UT01_Entity", "category": "UNIT_TEST", "status": "PASSED", "endpoint": "/", "http_method": "UNIT", "expected_status": 200, "actual_status": 200, "details": "Passed"}],
        ),
    )

    ctx = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp,
        target_framework="DOTNET_CSHARP",
    )
    res = await agent.execute(ctx, "Run full contract & unit QA")

    assert res.success is True
    assert res.metadata["live_executed"] is True
    assert "PK36SCBL0000001234567801" in captured_prompts[0]
    keys = [r["test_key"] for r in res.metadata["test_results"]]
    assert keys == ["UT-01", "MT-01", "IT-01"]


@pytest.mark.asyncio
async def test_qa_live_http_resets_stale_sqlite_db_and_guards_consumed_public_access_record(qa_setup, monkeypatch):
    import httpx
    from src.infrastructure.execution.process_manager import ProjectProcessManager

    session, project, task, execution, tmp = qa_setup
    channel_dir = Path(tmp) / "channel-app"
    channel_dir.mkdir(parents=True, exist_ok=True)
    stale_db = channel_dir / "beneficiaries.db"
    stale_wal = channel_dir / "beneficiaries.db-wal"
    stale_db.write_bytes(b"stale-sqlite-bytes")
    stale_wal.write_bytes(b"stale-wal-bytes")
    mock_dir = Path(tmp) / "mock-vendor-api"
    mock_dir.mkdir(parents=True, exist_ok=True)
    (mock_dir / "main.py").write_text("# runnable mock", encoding="utf-8")

    class StubPMWithStatus:
        def get_status(self, project_id, subsystem=None):
            return {"status": "STOPPED"}

        def start_project(self, project_id, target_framework, subsystem="channel-app", extra_env=None):
            port = 5166 if subsystem == "mock-vendor-api" else 5066
            return {"status": "RUNNING", "info": {"port": port, "pid": 44444}}

        def stop_project(self, project_id, subsystem=None):
            return {"status": "STOPPED"}

    persisted_accounts: set[tuple[str, str]] = set()

    class FakeResp:
        def __init__(self, status_code: int, text: str = "{}"):
            self.status_code = status_code
            self.text = text

    async def fake_get(self, url, *args, **kwargs):
        return FakeResp(200, '{"status":"healthy"}')

    async def fake_request(self, method, url, *args, **kwargs):
        if method == "POST" and "/api/v1/beneficiaries" in url:
            body = kwargs.get("json") or {}
            key = (body.get("accountNumber", ""), body.get("bankCode", ""))
            if key in persisted_accounts:
                return FakeResp(409, '{"title":"Conflict","status":409}')
            persisted_accounts.add(key)
            return FakeResp(201, '{"id":"1"}')
        return FakeResp(200, "{}")

    monkeypatch.setattr(ProjectProcessManager, "get_instance", lambda *a, **kw: StubPMWithStatus())
    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    monkeypatch.setattr(httpx.AsyncClient, "request", fake_request)

    agent = QAEngineerAgent(resolver=LLMProviderResolver(litellm_adapter=FakeQALLMAdapter()), db=session)
    test_cases = [
        {
            "test_key": "IT-02",
            "test_name": "IT-02: SQLite Database Persistence Verification",
            "category": "INTEGRATION",
            "http_method": "POST",
            "endpoint": "/api/v1/beneficiaries",
            "payload": {"accountNumber": "9876543210987", "bankCode": "1LINK01", "nickname": "Secondary Savings"},
            "expected_status": 201,
        },
        {
            "test_key": "IT-03",
            "test_name": "IT-03: Duplicate Beneficiary Conflict Rejection",
            "category": "CONFLICT",
            "http_method": "POST",
            "endpoint": "/api/v1/beneficiaries",
            "payload": {"accountNumber": "9876543210987", "bankCode": "1LINK01", "nickname": "Duplicate"},
            "expected_status": 409,
        },
        {
            "test_key": "IT-05",
            "test_name": "IT-05: Unauthenticated Public Endpoint Access",
            "category": "INTEGRATION",
            "http_method": "POST",
            "endpoint": "/api/v1/beneficiaries",
            "payload": {"accountNumber": "9876543210987", "bankCode": "1LINK01", "nickname": "Test Auth Bypass"},
            "expected_status": 201,
        },
    ]

    all_passed, results, _ = await agent._execute_live_http_tests(
        project_id=project.id,
        target_framework="DOTNET_CSHARP",
        test_cases=test_cases,
        workspace_path=tmp,
        stop_after_testing=True,
    )

    assert not stale_db.exists()
    assert not stale_wal.exists()
    assert all_passed is True
    assert [r["status"] for r in results] == ["PASSED", "PASSED", "PASSED"]
    assert results[2]["actual_status"] == 409
    assert "Unauthenticated public endpoint access verified" in results[2]["details"]


@pytest.mark.asyncio
async def test_qa_merges_non_http_it06_from_trx_and_backfills_mt03_health(qa_setup, monkeypatch, tmp_path):
    import httpx
    from src.infrastructure.execution.process_manager import ProjectProcessManager

    # 1. Verify _parse_trx_file normalizes unhyphenated UT01_ / IT06_ method names
    trx_xml = """<?xml version="1.0" encoding="utf-8"?>
<TestRun id="456" name="TestRun" xmlns="http://microsoft.com/schemas/VisualStudio/TeamTest/2010">
  <Results>
    <UnitTestResult executionId="u1" testName="ChannelApp.Tests.UnitTests.UT01_BeneficiaryEntityEncapsulation" outcome="Passed" duration="00:00:00.0050000" />
    <UnitTestResult executionId="i1" testName="ChannelApp.Tests.IntegrationTests.IT01_SuccessfulBeneficiaryCreation" outcome="Passed" duration="00:00:00.0500000" />
    <UnitTestResult executionId="i6" testName="ChannelApp.Tests.IntegrationTests.IT06_SqliteWalModePersistenceCheck" outcome="Passed" duration="00:00:00.0120000" />
  </Results>
</TestRun>"""
    trx_path = tmp_path / "compact_names.trx"
    trx_path.write_text(trx_xml, encoding="utf-8")
    parsed_trx = QAEngineerAgent._parse_trx_file(trx_path)
    assert [p["test_key"] for p in parsed_trx] == ["UT-01", "IT-01", "IT-06"]
    assert parsed_trx[0]["test_name"] == "BeneficiaryEntityEncapsulation"

    # 2. Verify execute() retains IT-06 from xUnit, deduplicates IT-01, and auto-backfills MT-03 /health
    session, project, task, execution, tmp = qa_setup
    spec_md = (
        "# Test Spec\n"
        "### UT-01 — Beneficiary Entity Encapsulation\n"
        "### IT-01 — Successful Beneficiary Creation\n"
        "### IT-06 — SQLite Database WAL Mode and Persistence Integrity Check\n"
        "### MT-01 — Valid Deterministic Account Verification\n"
        "### MT-03 — Mock Vendor Health Check Endpoint\n"
    )
    execute_file_write(tmp, "docs/XUNIT_TEST_SPEC.md", spec_md)
    execute_file_write(tmp, "docs/TECHNICAL_DESIGN.md", "# TDD\nPOST /api/v1/vendor/verify-account")
    execute_file_write(tmp, "channel-app/Program.cs", "// app")
    execute_file_write(tmp, "channel-app/channel-app.Tests/channel-app.Tests.csproj", "<Project />")
    execute_file_write(tmp, "mock-vendor-api/Program.cs", "// mock")
    execute_file_write(tmp, "mock-vendor-api/mock-vendor-api.csproj", "<Project />")

    class PartialSpecQAAdapter(ILLMGateway):
        async def complete(self, request: LLMRequest) -> LLMResponse:
            # Simulates LLM omitting non-HTTP IT-06 and forgetting MT-03 /health
            data = {
                "test_results": [
                    {
                        "test_key": "IT-01",
                        "test_name": "Successful Beneficiary Creation",
                        "category": "INTEGRATION",
                        "http_method": "POST",
                        "endpoint": "/api/v1/beneficiaries",
                        "payload": {"accountNumber": "PK33SCBL0000001234567801"},
                        "expected_status": 201,
                    },
                    {
                        "test_key": "MT-01",
                        "test_name": "Valid Deterministic Account Verification",
                        "category": "MOCK_VENDOR",
                        "http_method": "POST",
                        "endpoint": "/api/v1/vendor/verify-account",
                        "payload": {"accountNumber": "PK33SCBL0000001234567801"},
                        "expected_status": 200,
                    },
                ],
                "overall_summary": "Contracts planned.",
            }
            return LLMResponse(
                provider=request.provider,
                model="fake-qa",
                finish_reason="stop",
                content=json.dumps(data),
                usage=TokenUsage(prompt_tokens=80, completion_tokens=60, total_tokens=140),
                latency_ms=30,
            )

        async def list_models(self, provider: LLMProvider) -> list[str]:
            return ["fake-qa"]

    class StubPM:
        def start_project(self, project_id, target_framework, subsystem="channel-app", extra_env=None):
            return {"status": "RUNNING", "info": {"port": 5177 if subsystem == "mock-vendor-api" else 5077, "pid": 55555}}

        def stop_project(self, project_id, subsystem=None):
            return {"status": "STOPPED"}

    class FakeResp:
        def __init__(self, code: int):
            self.status_code = code
            self.text = '{"status":"healthy"}'

    called_targets: list[str] = []

    async def fake_get(self, url, *a, **kw):
        return FakeResp(200)

    async def fake_req(self, method, url, *a, **kw):
        called_targets.append(f"{method} {url}")
        return FakeResp(201 if "/beneficiaries" in url else 200)

    monkeypatch.setattr(ProjectProcessManager, "get_instance", lambda *a, **kw: StubPM())
    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    monkeypatch.setattr(httpx.AsyncClient, "request", fake_req)

    agent = QAEngineerAgent(resolver=LLMProviderResolver(litellm_adapter=PartialSpecQAAdapter()), db=session)
    monkeypatch.setattr(agent, "_execute_cli_tests", lambda *a, **kw: (True, "dotnet test passed", parsed_trx))

    ctx = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp,
        target_framework="DOTNET_CSHARP",
    )
    res = await agent.execute(ctx, "Verify all spec tests")

    assert res.success is True
    final_keys = [r["test_key"] for r in res.metadata["test_results"]]
    assert final_keys == ["UT-01", "IT-01", "MT-01", "MT-03", "IT-06"]
    assert "GET http://127.0.0.1:5177/health" in called_targets
    assert "unexecuted" not in res.summary


@pytest.mark.asyncio
async def test_qa_fails_honestly_on_unit_test_compile_failure_and_chains_created_id(qa_setup, monkeypatch):
    import httpx
    from src.infrastructure.execution.process_manager import ProjectProcessManager

    session, project, task, execution, tmp = qa_setup
    execute_file_write(tmp, "docs/XUNIT_TEST_SPEC.md", "### IT-01 — Create\n### IT-02 — Get by ID\n")
    execute_file_write(tmp, "channel-app/Program.cs", "// app")
    execute_file_write(tmp, "channel-app/channel-app.Tests/channel-app.Tests.csproj", "<Project />")

    class TwoStepQAAdapter(ILLMGateway):
        async def complete(self, request: LLMRequest) -> LLMResponse:
            data = {
                "test_results": [
                    {
                        "test_key": "IT-01",
                        "test_name": "Create beneficiary",
                        "category": "INTEGRATION",
                        "http_method": "POST",
                        "endpoint": "/api/v1/beneficiaries",
                        "payload": {"accountNumber": "PK33MEZN0000000012345678"},
                        "expected_status": 201,
                    },
                    {
                        "test_key": "IT-02",
                        "test_name": "Get beneficiary by ID",
                        "category": "INTEGRATION",
                        "http_method": "GET",
                        "endpoint": "/api/v1/beneficiaries/a1b2c3d4-e5f6-7a8b-9c0d-1e2f3a4b5c6d",
                        "payload": None,
                        "expected_status": 200,
                    },
                ],
                "overall_summary": "Planned.",
            }
            return LLMResponse(
                provider=request.provider,
                model="fake-qa",
                finish_reason="stop",
                content=json.dumps(data),
                usage=TokenUsage(prompt_tokens=50, completion_tokens=50, total_tokens=100),
                latency_ms=20,
            )

        async def list_models(self, provider: LLMProvider) -> list[str]:
            return ["fake-qa"]

    class StubPM:
        def start_project(self, project_id, target_framework, subsystem="channel-app", extra_env=None):
            return {"status": "RUNNING", "info": {"port": 5088, "pid": 66666}}

        def stop_project(self, project_id, subsystem=None):
            return {"status": "STOPPED"}

    class FakeResp:
        def __init__(self, code: int, text: str = "{}"):
            self.status_code = code
            self.text = text

        def json(self):
            return json.loads(self.text)

    seen_get_urls: list[str] = []

    async def fake_get(self, url, *a, **kw):
        return FakeResp(200, '{"status":"healthy"}')

    async def fake_req(self, method, url, *a, **kw):
        if method == "POST":
            return FakeResp(201, '{"id":"real-uuid-9999","accountNumber":"PK33MEZN0000000012345678"}')
        seen_get_urls.append(url)
        return FakeResp(200 if "real-uuid-9999" in url else 404, '{"id":"real-uuid-9999"}')

    monkeypatch.setattr(ProjectProcessManager, "get_instance", lambda *a, **kw: StubPM())
    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    monkeypatch.setattr(httpx.AsyncClient, "request", fake_req)

    agent = QAEngineerAgent(resolver=LLMProviderResolver(litellm_adapter=TwoStepQAAdapter()), db=session)
    # Simulate UnitTests.cs failing to compile (cli_success=False, trx_results=[])
    monkeypatch.setattr(
        agent,
        "_execute_cli_tests",
        lambda *a, **kw: (False, "UnitTests.cs(102,38): error CS0103: JsonUnmappedMemberHandling", []),
    )

    ctx = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp,
        target_framework="DOTNET_CSHARP",
    )
    res = await agent.execute(ctx, "Verify QA")

    # 1. Created ID from IT-01 was chained into IT-02 GET URL (avoiding 404 on fake GUID)
    assert any("real-uuid-9999" in u for u in seen_get_urls)
    # 2. Because UnitTests.cs failed to compile, QA MUST report FAILED with UT-BUILD entry
    assert res.success is False
    assert res.metadata["overall_status"] == "FAILED"
    assert any(r["test_key"] == "UT-BUILD" and r["status"] == "FAILED" for r in res.metadata["test_results"])


@pytest.mark.asyncio
async def test_qa_startup_failure_never_reports_false_pass(qa_setup, monkeypatch):
    from src.infrastructure.execution.process_manager import ProjectProcessManager

    session, project, task, execution, tmp = qa_setup

    class FailingPM:
        def start_project(self, project_id, target_framework, subsystem="channel-app"):
            raise RuntimeError("Simulated port binding / startup crash")

        def stop_project(self, project_id, subsystem=None):
            return {"status": "STOPPED"}

    monkeypatch.setattr(
        ProjectProcessManager,
        "get_instance",
        lambda *args, **kwargs: FailingPM(),
    )

    # Even if LLM-planned test cases carry status=PASSED, startup failure MUST fail honestly
    planned_cases = [
        {
            "test_key": "IT-01",
            "test_name": "Planned Happy Path",
            "http_method": "GET",
            "endpoint": "/health",
            "expected_status": 200,
            "status": "PASSED",
        }
    ]
    agent = QAEngineerAgent(resolver=None, db=session)
    live_success, live_results, live_log = await agent._execute_live_http_tests(
        project_id=project.id,
        target_framework="python",
        test_cases=planned_cases,
        workspace_path=str(tmp),
    )

    assert live_success is False
    assert len(live_results) == 1
    assert live_results[0]["test_key"] == "STARTUP-FAIL"
    assert live_results[0]["status"] == "FAILED"
    assert "0 live HTTP tests executed" in live_results[0]["details"]
    assert "Simulated port binding" in live_log


def test_parse_planned_http_tests_strips_hallucinated_status_fields():
    from src.application.agents.qa_engineer import parse_planned_http_tests

    raw = {
        "test_plan": [
            {
                "test_key": "IT-01",
                "test_name": "Create Transfer",
                "category": "INTEGRATION",
                "endpoint": "/api/v1/transfers",
                "http_method": "POST",
                "expected_status": 201,
                "actual_status": 201,
                "status": "PASSED",
                "details": "Returns 201 Created",
            }
        ]
    }
    planned = parse_planned_http_tests(raw)
    assert len(planned) == 1
    assert planned[0]["test_key"] == "IT-01"
    assert "actual_status" not in planned[0]
    assert "status" not in planned[0]


@pytest.mark.asyncio
async def test_qa_resolves_stale_open_defects_and_records_payload_details(qa_setup, monkeypatch):
    session, project, task, execution, tmp = qa_setup

    # Seed a stale OPEN defect from a prior QA attempt
    stale = DefectORM(
        project_id=project.id,
        assigned_agent=AgentType.MAIN_CODING.value,
        severity="HIGH",
        description="Stale IT-99 defect from prior attempt",
        status="OPEN",
    )
    session.add(stale)
    session.commit()

    channel_dir = Path(tmp) / "channel-app"
    channel_dir.mkdir(parents=True, exist_ok=True)
    (channel_dir / "main.py").write_text("# runnable stub", encoding="utf-8")

    resolver = LLMProviderResolver(litellm_adapter=FakeQALLMAdapter(simulate_failure=True))
    agent = QAEngineerAgent(resolver=resolver, tracker=TokenTrackerService(db=session), db=session)

    async def fake_live_fail(project_id, target_framework, test_cases, workspace_path):
        return False, [
            {
                **tc,
                "payload": {"amount": 50000},
                "actual_status": 400,
                "status": "FAILED",
                "details": "Expected 201 got 400",
            }
            for tc in test_cases
        ], "Live runner failed"

    monkeypatch.setattr(agent, "_execute_live_http_tests", fake_live_fail)
    context = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp,
    )
    await agent.execute(context, "Run QA")

    open_defs = session.query(DefectORM).filter_by(project_id=project.id, status="OPEN").all()
    resolved_defs = session.query(DefectORM).filter_by(project_id=project.id, status="RESOLVED").all()
    assert len(resolved_defs) == 1
    assert "IT-99" in resolved_defs[0].description
    assert len(open_defs) == 1
    assert "POST /api/v1/auth/login" in open_defs[0].description
    assert '"amount": 50000' in open_defs[0].description


def test_qa_multi_step_id_chaining_handles_nested_post_urls_and_payloads_while_preserving_404():
    from src.application.agents.qa_engineer import (
        _capture_created_ids,
        _chain_endpoint_ids,
        _chain_payload_ids,
    )

    by_base: dict[str, str] = {}
    by_resource: dict[str, str] = {}

    # IT-01 creates a customer
    _capture_created_ids("/api/v1/customers", {"customerId": "real-cust-1111"}, by_base, by_resource)
    assert by_resource["customers"] == "real-cust-1111"
    assert by_resource["customer"] == "real-cust-1111"

    # IT-02 nested POST /customers/<fake-uuid>/accounts chains real customer ID
    ep2 = _chain_endpoint_ids(
        "/api/v1/customers/c7b322a8-1234-4b56-890a-1234567890ab/accounts",
        "POST",
        201,
        by_base,
        by_resource,
    )
    assert ep2 == "/api/v1/customers/real-cust-1111/accounts"
    _capture_created_ids(ep2, {"id": "real-acct-2222"}, by_base, by_resource)
    assert by_resource["accounts"] == "real-acct-2222"
    assert by_resource["account"] == "real-acct-2222"

    # IT-03 nested POST /customers/<fake-uuid>/beneficiaries chains real customer ID
    ep3 = _chain_endpoint_ids(
        "/api/v1/customers/c7b322a8-1234-4b56-890a-1234567890ab/beneficiaries",
        "POST",
        201,
        by_base,
        by_resource,
    )
    assert ep3 == "/api/v1/customers/real-cust-1111/beneficiaries"
    _capture_created_ids(ep3, {"beneficiaryId": "real-ben-3333"}, by_base, by_resource)

    # IT-04 nested POST /accounts/<fake-uuid>/deposit chains real account ID
    ep4 = _chain_endpoint_ids(
        "/api/v1/accounts/99999999-1234-4b56-890a-1234567890ab/deposit",
        "POST",
        200,
        by_base,
        by_resource,
    )
    assert ep4 == "/api/v1/accounts/real-acct-2222/deposit"

    # IT-06 POST /transfers/preview chains sourceAccountId, customerId, beneficiaryId but NOT destinationAccountId
    chained_body = _chain_payload_ids(
        {
            "customerId": "c7b322a8-1234-4b56-890a-1234567890ab",
            "sourceAccountId": "99999999-1234-4b56-890a-1234567890ab",
            "beneficiaryId": "88888888-1234-4b56-890a-1234567890ab",
            "destinationAccountId": "77777777-1234-4b56-890a-1234567890ab",
            "amount": 500,
        },
        200,
        "IT-06: Transfer Preview",
        by_resource,
    )
    assert chained_body["customerId"] == "real-cust-1111"
    assert chained_body["sourceAccountId"] == "real-acct-2222"
    assert chained_body["beneficiaryId"] == "real-ben-3333"
    assert chained_body["destinationAccountId"] == "77777777-1234-4b56-890a-1234567890ab"

    # Negative 404 test MUST keep fake UUID untouched
    ep_404 = _chain_endpoint_ids(
        "/api/v1/customers/c7b322a8-1234-4b56-890a-1234567890ab/accounts",
        "POST",
        404,
        by_base,
        by_resource,
    )
    assert ep_404 == "/api/v1/customers/c7b322a8-1234-4b56-890a-1234567890ab/accounts"

    # Negative invalid-beneficiary 400 test preserves invalid beneficiaryId while chaining sourceAccountId
    neg_body = _chain_payload_ids(
        {
            "sourceAccountId": "99999999-1234-4b56-890a-1234567890ab",
            "beneficiaryId": "88888888-1234-4b56-890a-1234567890ab",
        },
        400,
        "Invalid beneficiary ID returns 400",
        by_resource,
    )
    assert neg_body["sourceAccountId"] == "real-acct-2222"
    assert neg_body["beneficiaryId"] == "88888888-1234-4b56-890a-1234567890ab"

    # Negative 422 test mentioning "unknown account" for destination MUST still chain sourceAccountId
    insufficient_body = _chain_payload_ids(
        {
            "sourceAccountId": "6fb23c12-9811-4770-9821-4d1122334455",
            "destinationAccountNumber": "ACC-UNKNOWN-999",
            "amount": 100000.0,
        },
        422,
        "Insufficient Balance and Invalid Beneficiary Error Handling (unknown account ACC-UNKNOWN-999)",
        by_resource,
    )
    assert insufficient_body["sourceAccountId"] == "real-acct-2222"
