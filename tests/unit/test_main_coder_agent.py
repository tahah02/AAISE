import json
import os
import shutil
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.application.agents.main_coder import MainCodingAgent, get_coder_prompt_for_framework
from src.domain.enums import AgentType, LLMProvider, RepositoryType
from src.infrastructure.db.models import (
    AgentExecutionORM,
    AgentTaskORM,
    Base,
    ProjectAgentConfigORM,
    ProjectORM,
)
from src.infrastructure.git.git_service import GitService
from src.infrastructure.llm.provider_resolver import LLMProviderResolver
from src.infrastructure.llm.token_tracker import TokenTrackerService
from src.ports.agent import AgentContext
from src.ports.llm_gateway import ILLMGateway, LLMRequest, LLMResponse, TokenUsage


class FakeCoderLLMAdapter(ILLMGateway):
    async def complete(self, request: LLMRequest) -> LLMResponse:
        data = {
            "files": {
                "channel-app.csproj": "<Project Sdk=\"Microsoft.NET.Sdk.Web\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
                "Program.cs": "var builder = WebApplication.CreateBuilder(args); var app = builder.Build(); app.Run();",
                "Controllers/MockVendorController.cs": "// stray mock controller that must be automatically stripped",
            }
        }
        return LLMResponse(
            provider=request.provider,
            model=request.model or "fake-coder-model",
            finish_reason="stop",
            content=json.dumps(data),
            usage=TokenUsage(
                prompt_tokens=200,
                completion_tokens=100,
                total_tokens=300,
            ),
            latency_ms=150,
        )

    async def list_models(self, provider: LLMProvider) -> list[str]:
        return ["fake-coder-model"]


@pytest.fixture
def coder_agent_setup():
    tmp_workspace = tempfile.mkdtemp(prefix="aaise_agent3_test_")
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    project = ProjectORM(name="Coder Dev Test Project", target_framework="csharp")
    session.add(project)
    session.flush()

    config = ProjectAgentConfigORM(
        project_id=project.id,
        agent_type=AgentType.MAIN_CODING.value,
        is_enabled=True,
        provider="gemini",
        model_name="gemini-3-flash-preview",
    )
    session.add(config)

    task = AgentTaskORM(
        project_id=project.id,
        agent_name="Agent 3: Main Coding Agent",
        task_type="DEVELOPMENT",
    )
    session.add(task)
    session.flush()

    execution = AgentExecutionORM(agent_task_id=task.id)
    session.add(execution)
    session.commit()

    git_service = GitService(db=session, base_workspace_dir=tmp_workspace)
    git_service.initialize_repository(project.id, RepositoryType.CHANNEL_APP)

    yield session, project, task, execution, tmp_workspace, git_service

    session.close()
    shutil.rmtree(tmp_workspace, ignore_errors=True)


def test_coder_prompt_enforces_clean_architecture_and_no_mock_controllers():
    prompt = get_coder_prompt_for_framework("csharp")
    assert "NEVER create internal mock controllers" in prompt
    assert "MockVendorController" in prompt
    assert "MockVendor:BaseUrl" in prompt
    assert "504 Gateway Timeout" in prompt
    assert "502 Bad Gateway" in prompt
    assert "503 Service Unavailable" in prompt
    assert "checked" in prompt
    assert "channel-app.Tests/channel-app.Tests.csproj" in prompt
    assert "channel-app.Tests/UnitTests.cs" in prompt
    assert "channel-app.Tests/IntegrationTests.cs" in prompt


@pytest.mark.asyncio
async def test_main_coder_ingests_test_spec_from_workspace(coder_agent_setup):
    session, project, task, execution, tmp_workspace, git_service = coder_agent_setup

    captured_prompt = ""

    class CapturingLLMAdapter(ILLMGateway):
        async def complete(self, request: LLMRequest) -> LLMResponse:
            nonlocal captured_prompt
            if not captured_prompt:
                captured_prompt = request.messages[-1].content
            data = {"files": {"channel-app.csproj": "<Project Sdk=\"Microsoft.NET.Sdk.Web\"><PropertyGroup><TargetFramework>net8.0</TargetFramework><ImplicitUsings>enable</ImplicitUsings></PropertyGroup></Project>", "Program.cs": "using Microsoft.AspNetCore.Builder;\nvar b = WebApplication.CreateBuilder(args); var a = b.Build(); a.Run();"}}
            return LLMResponse(
                provider=request.provider,
                model=request.model or "fake",
                finish_reason="stop",
                content=json.dumps(data),
                usage=TokenUsage(prompt_tokens=10, completion_tokens=10, total_tokens=20),
                latency_ms=100,
            )

    resolver = LLMProviderResolver(litellm_adapter=CapturingLLMAdapter())
    agent = MainCodingAgent(resolver=resolver, git_service=git_service, db=session)

    # Write test spec in docs/
    docs_dir = Path(tmp_workspace) / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    test_spec_file = docs_dir / "XUNIT_TEST_SPEC.md"
    test_spec_file.write_text("# Test Spec\n### UT-01: Create student validation test", encoding="utf-8")

    context = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp_workspace,
        target_framework="csharp",
    )

    await agent.execute(context, "Implement application and tests")

    assert "Authoritative Test Specifications" in captured_prompt
    assert "UT-01: Create student validation test" in captured_prompt


@pytest.mark.asyncio
async def test_main_coder_removes_forbidden_mock_controllers(coder_agent_setup):
    session, project, task, execution, tmp_workspace, git_service = coder_agent_setup

    resolver = LLMProviderResolver(litellm_adapter=FakeCoderLLMAdapter())
    tracker = TokenTrackerService(db=session)

    agent = MainCodingAgent(
        resolver=resolver,
        git_service=git_service,
        tracker=tracker,
        db=session,
    )

    context = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp_workspace,
        target_framework="csharp",
    )

    result = await agent.execute(context, "Implement channel application")

    channel_repo_path = Path(git_service.get_repository_path(project.id, RepositoryType.CHANNEL_APP))
    forbidden_controller = channel_repo_path / "Controllers" / "MockVendorController.cs"

    # Must be stripped
    assert not forbidden_controller.exists()
    assert "Controllers/MockVendorController.cs" not in result.artifacts_created
    assert result.metadata["commit_hash"] is not None


class FakeFrontendLLMAdapter(ILLMGateway):
    async def complete(self, request: LLMRequest) -> LLMResponse:
        data = {
            "files": {
                "package.json": "{\"name\": \"student-portal\", \"dependencies\": {\"next\": \"15.0.0\"}}",
                "tsconfig.json": "{\"compilerOptions\": {\"paths\": {\"@/*\": [\"./*\"]}}}",
                "app/page.tsx": "'use client';\nexport default function Page() { return <div>Student Portal</div>; }",
            }
        }
        return LLMResponse(
            provider=request.provider,
            model="frontend-model",
            finish_reason="stop",
            content=json.dumps(data),
            usage=TokenUsage(prompt_tokens=100, completion_tokens=100, total_tokens=200),
            latency_ms=100,
        )

    async def list_models(self, provider: LLMProvider) -> list[str]:
        return ["frontend-model"]


@pytest.mark.asyncio
async def test_main_coder_synthesizes_frontend_in_dedicated_directory_when_incremental(coder_agent_setup):
    session, project, task, execution, tmp_workspace, git_service = coder_agent_setup

    # Pre-create backend files in channel-app
    channel_repo_path = Path(git_service.get_repository_path(project.id, RepositoryType.CHANNEL_APP))
    backend_file = channel_repo_path / "Program.cs"
    backend_file.write_text("// backend ASP.NET Core source code", encoding="utf-8")

    resolver = LLMProviderResolver(litellm_adapter=FakeFrontendLLMAdapter())
    tracker = TokenTrackerService(db=session)
    agent = MainCodingAgent(resolver=resolver, git_service=git_service, tracker=tracker, db=session)

    context = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp_workspace,
        target_framework="csharp",
        additional_metadata={
            "is_incremental": True,
            "target_subsystem": "frontend",
            "subsystem_framework": "TYPESCRIPT_NEXTJS",
        },
    )

    result = await agent.execute(context, "Scaffold Next.js student registration frontend portal")

    assert result.success is True
    assert result.metadata["target_subsystem"] == "frontend"
    assert result.metadata["repo"] == "frontend"

    # Verify frontend files created in workspace/frontend/
    frontend_dir = Path(tmp_workspace) / "frontend"
    assert (frontend_dir / "package.json").exists()
    assert (frontend_dir / "app/page.tsx").exists()

    # Crucial assertion: backend files MUST NOT be touched or overwritten
    assert backend_file.exists()
    assert backend_file.read_text(encoding="utf-8") == "// backend ASP.NET Core source code"
    assert not (channel_repo_path / "package.json").exists()


@pytest.mark.asyncio
async def test_main_coder_cleans_stale_orphan_cs_files_on_full_rewrite(coder_agent_setup):
    session, project, task, execution, tmp_workspace, git_service = coder_agent_setup

    channel_repo_path = Path(git_service.get_repository_path(project.id, RepositoryType.CHANNEL_APP))
    stale_dir = channel_repo_path / "Services"
    stale_dir.mkdir(parents=True, exist_ok=True)
    stale_file = stale_dir / "VendorBankingService.cs"
    stale_file.write_text("namespace ChannelApp.Services { public class VendorBankingService {} }", encoding="utf-8")

    resolver = LLMProviderResolver(litellm_adapter=FakeCoderLLMAdapter())
    agent = MainCodingAgent(resolver=resolver, git_service=git_service, db=session)

    context = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp_workspace,
        target_framework="csharp",
    )

    await agent.execute(context, "Full revision rewrite")

    assert not stale_file.exists()
    assert (channel_repo_path / "Program.cs").exists()


@pytest.mark.asyncio
async def test_main_coder_multi_stage_self_healing_resolves_app_then_test_project_errors(coder_agent_setup, monkeypatch):
    session, project, task, execution, tmp_workspace, git_service = coder_agent_setup
    healing_prompts: list[str] = []
    call_idx = 0

    class MultiStageHealingAdapter(ILLMGateway):
        async def complete(self, request: LLMRequest) -> LLMResponse:
            nonlocal call_idx
            call_idx += 1
            if call_idx > 1:
                healing_prompts.append(request.messages[-1].content)
            if call_idx == 1:
                payload = {
                    "files": {
                        "channel-app.csproj": "<Project />",
                        "Program.cs": "// main",
                        "Models/Beneficiary.cs": "public class Beneficiary { public DateTime CreatedAtUtc { get; set; } }",
                        "DTOs/AddBeneficiaryRequest.cs": "public class AddBeneficiaryRequest { public string AccountNumber { get; set; } }",
                        "channel-app.Tests/UnitTests.cs": "await ctx.Database.EnsureCreated();",
                    }
                }
            elif call_idx == 2:
                payload = {"files": {"Models/Beneficiary.cs": "public class Beneficiary { public DateTime CreatedAt { get; set; } }"}}
            elif call_idx == 3:
                payload = {"files": {"DTOs/AddBeneficiaryRequest.cs": "public class AddBeneficiaryRequest { public string AccountNumber { get; set; } public string? Email { get; set; } }"}}
            else:
                payload = {"files": {"channel-app.Tests/UnitTests.cs": "await ctx.Database.EnsureCreatedAsync();"}}
            return LLMResponse(
                provider=request.provider,
                model="fake-coder",
                finish_reason="stop",
                content=json.dumps(payload),
                usage=TokenUsage(prompt_tokens=50, completion_tokens=50, total_tokens=100),
                latency_ms=20,
            )

        async def list_models(self, provider: LLMProvider) -> list[str]:
            return ["fake-coder"]

    agent = MainCodingAgent(resolver=LLMProviderResolver(litellm_adapter=MultiStageHealingAdapter()), git_service=git_service, db=session)
    build_step = 0

    def fake_build(repo_path: str, target_framework: str) -> tuple[bool, str]:
        nonlocal build_step
        build_step += 1
        if build_step == 1:
            return False, "Models/Beneficiary.cs(5,10): error CS0117: 'Beneficiary' mismatch\nModels/Beneficiary.cs(5,10): error CS0117: 'Beneficiary' mismatch"
        if build_step == 2:
            return (
                False,
                (
                    "channel-app.Tests/UnitTests.cs(43,17): error CS0117: 'AddBeneficiaryRequest' does not contain a definition for 'Email'\n"
                    "channel-app.Tests/UnitTests.cs(77,13): error CS1061: 'bool' does not contain a definition for 'GetAwaiter'"
                ),
            )
        if build_step == 3:
            return False, "channel-app.Tests/UnitTests.cs(77,13): error CS1061: 'bool' does not contain a definition for 'GetAwaiter'"
        return True, "Build succeeded. 0 Error(s)"

    monkeypatch.setattr(agent, "_execute_build_verification", fake_build)

    ctx = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp_workspace,
        target_framework="DOTNET_CSHARP",
    )
    res = await agent.execute(ctx, "Synthesize channel app and unit tests")

    assert res.success is True
    assert res.metadata["attempts"] == 4
    assert res.metadata["was_repaired"] is True
    # Deduplicated error checklist + both UnitTests.cs AND referenced AddBeneficiaryRequest.cs snippets included
    checklist_part = healing_prompts[0].split("Full Build Output:")[0]
    assert checklist_part.count("error CS0117: 'Beneficiary' mismatch") == 1
    assert "MANDATORY ERROR CHECKLIST" in healing_prompts[1]
    assert "### Current `channel-app.Tests/UnitTests.cs`:" in healing_prompts[1]
    assert "### Current `DTOs/AddBeneficiaryRequest.cs`:" in healing_prompts[1]
    repo_dir = Path(git_service.get_repository_path(project.id, RepositoryType.CHANNEL_APP))
    assert "EnsureCreatedAsync" in (repo_dir / "channel-app.Tests" / "UnitTests.cs").read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_main_coder_surgical_incremental_patch_preserves_untouched_files_and_cleans_stale_db(coder_agent_setup, monkeypatch):
    session, project, task, execution, tmp_workspace, git_service = coder_agent_setup
    channel_repo_path = Path(git_service.get_repository_path(project.id, RepositoryType.CHANNEL_APP))

    # Pre-seed an existing working codebase + stale SQLite DB
    (channel_repo_path / "Models").mkdir(parents=True, exist_ok=True)
    (channel_repo_path / "Services").mkdir(parents=True, exist_ok=True)
    (channel_repo_path / "Models" / "Student.cs").write_text(
        "public class Student { public string Name { get; set; } = \"\"; }", encoding="utf-8"
    )
    (channel_repo_path / "Services" / "UnrelatedService.cs").write_text(
        "public class UnrelatedService { public int Ping() => 200; }", encoding="utf-8"
    )
    stale_db = channel_repo_path / "app.db"
    stale_db.write_bytes(b"stale-sqlite-bytes")

    captured_prompt = ""

    class SurgicalPatchAdapter(ILLMGateway):
        async def complete(self, request: LLMRequest) -> LLMResponse:
            nonlocal captured_prompt
            captured_prompt = request.messages[-1].content
            # Return ONLY the patched file (using bare basename to verify basename->path resolution too)
            payload = {
                "files": {
                    "Student.cs": "public class Student { public string Name { get; set; } = \"\"; public int Age { get; set; } }"
                }
            }
            return LLMResponse(
                provider=request.provider,
                model="fake-patch",
                finish_reason="stop",
                content=json.dumps(payload),
                usage=TokenUsage(prompt_tokens=40, completion_tokens=30, total_tokens=70),
                latency_ms=15,
            )

        async def list_models(self, provider: LLMProvider) -> list[str]:
            return ["fake-patch"]

    agent = MainCodingAgent(resolver=LLMProviderResolver(litellm_adapter=SurgicalPatchAdapter()), git_service=git_service, db=session)
    monkeypatch.setattr(agent, "_execute_build_verification", lambda repo, fw: (True, "Build succeeded."))

    ctx = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp_workspace,
        target_framework="DOTNET_CSHARP",
    )
    res = await agent.execute(ctx, "Add Age property to Student model.")

    assert res.success is True
    assert res.metadata["patch_mode"] is True
    assert "SURGICAL INCREMENTAL PATCH MODE" in captured_prompt
    assert "Models/Student.cs" in captured_prompt
    assert "Services/UnrelatedService.cs" in captured_prompt

    # Patched file updated in-place under Models/ (not duplicated at root)
    assert not (channel_repo_path / "Student.cs").exists()
    assert "public int Age" in (channel_repo_path / "Models" / "Student.cs").read_text(encoding="utf-8")
    # Untouched file completely preserved
    assert (channel_repo_path / "Services" / "UnrelatedService.cs").read_text(encoding="utf-8") == "public class UnrelatedService { public int Ping() => 200; }"
    # Stale SQLite DB removed so new Age column creates cleanly
    assert not stale_db.exists()



def test_main_coder_does_not_hardcode_delete_jobs_domain_files():
    import inspect

    from src.application.agents.main_coder import MainCodingAgent

    src = inspect.getsource(MainCodingAgent)
    assert "Controllers/JobsController.cs" not in src
    assert "DTOs/JobDtos.cs" not in src
    assert "Models/Job.cs" not in src
    assert "Controllers/MockVendorController.cs" in src


def test_framework_classification_uses_strict_tokens_and_honest_verification_labels():
    from src.application.agents.main_coder import MainCodingAgent
    from src.application.prompt_engine import vault

    assert MainCodingAgent._classify_framework_stack("DOTNET_CSHARP") == "dotnet"
    assert MainCodingAgent._classify_framework_stack("PYTHON_FASTAPI") == "python"
    assert MainCodingAgent._classify_framework_stack("TYPESCRIPT_NEXTJS") == "nextjs"
    # Broad substrings like 'net' inside 'internet_app' or 'ts' inside 'assets' must NOT false-match
    assert MainCodingAgent._classify_framework_stack("internet_app") == "unknown"
    assert MainCodingAgent._classify_framework_stack("assets_service") == "unknown"

    assert MainCodingAgent._verification_label_for_stack("dotnet") == "dotnet build (C# compiler)"
    assert MainCodingAgent._verification_label_for_stack("python") == "Python syntax check (compileall)"
    assert MainCodingAgent._verification_label_for_stack("nextjs") == "Next.js / TypeScript config check (JSON)"
    assert vault.get_coder_prompt_for_framework("internet_app") == vault.MAIN_CODER_PYTHON_PROMPT
    assert vault.get_coder_prompt_for_framework("assets_service") == vault.MAIN_CODER_PYTHON_PROMPT


def test_surgical_target_file_lock_extracts_explicit_targets_only_when_constrained():
    existing = [
        "Services/TransferValidationService.cs",
        "Services/FundTransferService.cs",
        "Controllers/TransfersController.cs",
    ]
    locked = MainCodingAgent._extract_explicit_target_files(
        "Fix UT-05 in TransferValidationService without changing any other files.",
        existing,
    )
    assert locked == {"Services/TransferValidationService.cs"}

    locked_only = MainCodingAgent._extract_explicit_target_files(
        "In FundTransferService.cs only: run balance check before OTP.",
        existing,
    )
    assert locked_only == {"Services/FundTransferService.cs"}

    unconstrained = MainCodingAgent._extract_explicit_target_files(
        "Update TransferValidationService and wire TransfersController.",
        existing,
    )
    assert unconstrained == set()


def test_unit_test_regression_check_catches_python_pytest_failures_and_passes_when_fixed(tmp_path):
    calc_file = tmp_path / "calc.py"
    calc_file.write_text("def fee(): return 25\n", encoding="utf-8")
    orig_stat = calc_file.stat()
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_calc.py").write_text(
        "from calc import fee\ndef test_fee(): assert fee() == 50\n", encoding="utf-8"
    )

    agent = MainCodingAgent(resolver=LLMProviderResolver(litellm_adapter=FakeCoderLLMAdapter()), git_service=None)
    ok_fail, out_fail = agent._execute_unit_test_regression_check(str(tmp_path), "PYTHON_FASTAPI")
    assert ok_fail is False
    assert "assert 25 == 50" in out_fail

    calc_file.write_text("def fee(): return 50\n", encoding="utf-8")
    os.utime(calc_file, (orig_stat.st_atime, orig_stat.st_mtime))
    ok_pass, out_pass = agent._execute_unit_test_regression_check(str(tmp_path), "PYTHON_FASTAPI")
    assert ok_pass is True, out_pass


@pytest.mark.asyncio
async def test_self_healing_includes_untouched_existing_files_in_patch_mode(coder_agent_setup, monkeypatch):
    session, project, task, execution, tmp_workspace, git_service = coder_agent_setup
    channel_repo_path = Path(git_service.get_repository_path(project.id, RepositoryType.CHANNEL_APP))
    (channel_repo_path / "Services").mkdir(parents=True, exist_ok=True)
    (channel_repo_path / "DTOs").mkdir(parents=True, exist_ok=True)
    (channel_repo_path / "Services" / "IBankingServices.cs").write_text(
        "public interface IBeneficiaryService { Task GetAsync(); }", encoding="utf-8"
    )
    (channel_repo_path / "DTOs" / "ExternalClearingResponse.cs").write_text(
        "public record ExternalClearingResponse(bool Ok, string Code);", encoding="utf-8"
    )
    (channel_repo_path / "Services" / "InterbankGatewayClient.cs").write_text(
        "public class InterbankGatewayClient {}", encoding="utf-8"
    )

    healing_prompts: list[str] = []
    calls = 0

    class PatchHealAdapter(ILLMGateway):
        async def complete(self, request: LLMRequest) -> LLMResponse:
            nonlocal calls
            calls += 1
            if calls > 1:
                healing_prompts.append(request.messages[-1].content)
            payload = {"files": {"Services/InterbankGatewayClient.cs": "public class InterbankGatewayClient { /* fixed */ }"}}
            return LLMResponse(
                provider=request.provider,
                model="fake-coder",
                finish_reason="stop",
                content=json.dumps(payload),
                usage=TokenUsage(prompt_tokens=40, completion_tokens=40, total_tokens=80),
                latency_ms=10,
            )

        async def list_models(self, provider: LLMProvider) -> list[str]:
            return ["fake-coder"]

    agent = MainCodingAgent(resolver=LLMProviderResolver(litellm_adapter=PatchHealAdapter()), git_service=git_service, db=session)
    build_calls = 0

    def fake_build(repo_path: str, target_framework: str) -> tuple[bool, str]:
        nonlocal build_calls
        build_calls += 1
        if build_calls == 1:
            return False, (
                "Services/InterbankGatewayClient.cs(10,5): error CS1729: 'ExternalClearingResponse' does not contain a constructor that takes 5 arguments\n"
                "Services/IBankingServices.cs(1,1): error CS0111: duplicate member"
            )
        return True, "Build succeeded."

    monkeypatch.setattr(agent, "_execute_build_verification", fake_build)
    monkeypatch.setattr(agent, "_execute_unit_test_regression_check", lambda r, f: (True, "ok"))

    context = AgentContext(
        project_id=project.id,
        task_id=task.id,
        agent_execution_id=execution.id,
        workspace_path=tmp_workspace,
        target_framework="DOTNET_CSHARP",
    )
    res = await agent.execute(context, "Fix InterbankGatewayClient.cs")
    assert res.success is True
    assert len(healing_prompts) == 1
    assert "### Current `Services/IBankingServices.cs`:" in healing_prompts[0]
    assert "### Current `DTOs/ExternalClearingResponse.cs`:" in healing_prompts[0]


def test_summarize_unit_test_failures_strips_fluent_assertions_stack_noise():
    raw = (
        "Failed ChannelApp.Tests.UnitTests.UT_05_FeeCalculation [12 ms]\n"
        "  Error Message:\n"
        "   Expected res.Fee to be 50.00M, but found 25.00M.\n"
        "  Stack Trace:\n"
        "     at FluentAssertions.Execution.XUnit2TestFramework.Throw(String message)\n"
        "     at FluentAssertions.Execution.AssertionScope.FailWith(Func`1 failReasonFunc)\n"
        "     at ChannelApp.Tests.UnitTests.UT_05_FeeCalculation() in UnitTests.cs:line 88\n"
    )
    summary = MainCodingAgent._summarize_unit_test_failures(raw)
    assert "UT_05_FeeCalculation" in summary
    assert "Expected res.Fee to be 50.00M" in summary
    assert "FluentAssertions.Execution" not in summary
