import json
from pathlib import Path

import pytest

from scripts.run_demo_samples import (
    SAMPLE_REGISTRY,
    RecordingLLMGateway,
    export_clean_tree,
    run_sample,
)
from src.domain.enums import LLMProvider
from src.ports.llm_gateway import ILLMGateway, LLMMessage, LLMRequest, LLMResponse, TokenUsage


class FakeDemoLLMAdapter(ILLMGateway):
    async def complete(self, request: LLMRequest) -> LLMResponse:
        prompt_text = "\n".join(m.content for m in request.messages)
        if "Agent 1" in prompt_text:
            payload = {
                "technical_design": (
                    "# Technical Design Document\n\n"
                    "## Endpoints\n- GET /health\n- POST /api/v1/students"
                ),
                "test_spec": "# Test Specification\n\n- TC01: GET /health returns 200",
            }
        elif "Agent 3" in prompt_text:
            payload = {
                "files": {
                    "channel-app.csproj": (
                        '<Project Sdk="Microsoft.NET.Sdk.Web">'
                        "<PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup>"
                        "</Project>"
                    ),
                    "Program.cs": (
                        "var app = WebApplication.CreateBuilder(args).Build(); app.Run();"
                    ),
                    "Controllers/StudentsController.cs": "public class StudentsController {}",
                    "Models/Student.cs": "public class Student { public Guid Id { get; set; } }",
                    "Data/AppDbContext.cs": (
                        "public class AppDbContext { public DbSet<Student> Students { get; set; } }"
                    ),
                }
            }
        elif "Agent 4" in prompt_text:
            payload = {
                "test_results": [
                    {
                        "test_key": "TC01",
                        "category": "CONTRACT",
                        "endpoint": "/health",
                        "http_method": "GET",
                        "expected_status": 200,
                        "actual_status": 200,
                        "status": "PASSED",
                        "details": "Healthy",
                    }
                ],
                "overall_summary": "All contract tests passed",
            }
        elif "Agent 5" in prompt_text:
            payload = {
                "findings": [],
                "overall_summary": "No security vulnerabilities found.",
            }
        else:
            payload = {"status": "ok"}

        return LLMResponse(
            provider=request.provider,
            model=request.model,
            content=json.dumps(payload),
            usage=TokenUsage(prompt_tokens=120, completion_tokens=60, total_tokens=180),
            latency_ms=42,
            finish_reason="stop",
        )

    async def list_models(self, provider: LLMProvider) -> list[str]:
        return ["fake-demo-model"]


@pytest.mark.asyncio
async def test_recording_gateway_captures_and_redacts_secrets():
    leaked_key = "AIzaSyA1234567890abcdefghijkLMNOPQRSTU9"

    class EchoAdapter(ILLMGateway):
        async def complete(self, request: LLMRequest) -> LLMResponse:
            return LLMResponse(
                provider=request.provider,
                model=request.model,
                content=f"response echoing {leaked_key}",
                usage=TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
                latency_ms=12,
                finish_reason="stop",
            )

        async def list_models(self, provider: LLMProvider) -> list[str]:
            return ["test-model"]

    recorder = RecordingLLMGateway(EchoAdapter())
    req = LLMRequest(
        provider=LLMProvider.GEMINI,
        model="gemini-2.5-flash",
        messages=[LLMMessage(role="user", content=f"prompt with {leaked_key}")],
        agent_key="AGENT_1",
    )
    await recorder.complete(req)

    assert len(recorder.entries) == 1
    entry = recorder.entries[0]
    assert leaked_key not in entry["request"]["messages"][0]["content"]
    assert "[REDACTED]" in entry["request"]["messages"][0]["content"]
    assert leaked_key not in entry["response"]["content"]
    assert "[REDACTED]" in entry["response"]["content"]


def test_export_clean_tree_strips_build_and_secret_artifacts(tmp_path: Path):
    src = tmp_path / "src_repo"
    (src / "Controllers").mkdir(parents=True)
    (src / "bin" / "Debug").mkdir(parents=True)
    (src / "obj").mkdir(parents=True)
    (src / ".git").mkdir(parents=True)

    (src / "Program.cs").write_text("// ok", encoding="utf-8")
    (src / "Controllers" / "HomeController.cs").write_text("// ok", encoding="utf-8")
    (src / "bin" / "Debug" / "app.dll").write_bytes(b"binary")
    (src / "obj" / "tmp.cache").write_text("junk", encoding="utf-8")
    (src / ".git" / "HEAD").write_text("ref: refs/heads/main", encoding="utf-8")
    (src / "app.db").write_bytes(b"sqlite")
    (src / ".env").write_text("GEMINI_API_KEY=secret", encoding="utf-8")

    dst = tmp_path / "exported"
    files = export_clean_tree(src, dst)
    assert files == ["Controllers/HomeController.cs", "Program.cs"]
    assert not (dst / "bin").exists()
    assert not (dst / ".git").exists()
    assert not (dst / ".env").exists()
    assert not (dst / "app.db").exists()


def test_canonical_sample_brds_exist_for_all_three_scenarios():
    repo_root = Path(__file__).resolve().parent.parent.parent
    for sid, spec in SAMPLE_REGISTRY.items():
        brd_path = repo_root / "samples" / spec.slug / "BRD.md"
        assert brd_path.exists(), f"Missing BRD for sample {sid}: {brd_path}"
        content = brd_path.read_text(encoding="utf-8")
        assert "C# ASP.NET Core" in content


@pytest.mark.asyncio
async def test_run_sample_packages_complete_evidence_with_mock_gateway(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    sample_dir = tmp_path / "01-simple-crud-api"
    sample_dir.mkdir(parents=True)
    (sample_dir / "BRD.md").write_text(
        "# Student Registration API\nBuild a C# ASP.NET Core CRUD API.",
        encoding="utf-8",
    )

    from src.application.agents.main_coder import MainCodingAgent
    from src.application.agents.qa_engineer import QAEngineerAgent
    from src.infrastructure.execution.process_manager import ProjectProcessManager
    from src.ports.agent import AgentResult

    monkeypatch.setattr(
        MainCodingAgent,
        "_execute_build_verification",
        lambda self, repo_path, fw: (True, "Build succeeded. 0 Error(s)."),
    )
    monkeypatch.setattr(
        MainCodingAgent,
        "_execute_unit_test_regression_check",
        lambda self, repo_path, fw: (True, "Passed! - Failed: 0, Passed: 2"),
    )
    monkeypatch.setattr(
        ProjectProcessManager,
        "start_project",
        lambda self, project_id, framework, subsystem="channel-app": {
            "status": "RUNNING",
            "info": {"port": 5001},
        },
    )
    monkeypatch.setattr(
        ProjectProcessManager,
        "stop_project",
        lambda self, project_id, subsystem=None: None,
    )

    async def fake_qa_execute(self, context, input_text):
        return AgentResult(
            success=True,
            summary="Mock QA passed",
            metadata={
                "overall_status": "PASSED",
                "passed_count": 1,
                "failed_count": 0,
                "test_results": [
                    {
                        "test_key": "TC01",
                        "category": "CONTRACT",
                        "endpoint": "/health",
                        "http_method": "GET",
                        "expected_status": 200,
                        "actual_status": 200,
                        "status": "PASSED",
                    }
                ],
            },
        )

    monkeypatch.setattr(QAEngineerAgent, "execute", fake_qa_execute)

    summary = await run_sample(
        "01",
        provider="gemini",
        model="gemini-2.5-flash",
        output_root=tmp_path,
        gateway_override=FakeDemoLLMAdapter(),
        run_dotnet_verify=False,
    )

    assert summary["sample_id"] == "01"
    assert summary["llm_calls_recorded"] >= 2
    assert (sample_dir / "README.md").exists()
    assert (sample_dir / "evidence" / "llm_transcript.json").exists()
    assert (sample_dir / "evidence" / "workflow_summary.json").exists()
    assert (sample_dir / "evidence" / "build_and_test.log").exists()
    assert (sample_dir / "evidence" / "qa_report.json").exists()
    assert (sample_dir / "evidence" / "security_report.json").exists()
    assert (sample_dir / "generated" / "channel-app" / "Program.cs").exists()
    assert (sample_dir / "generated" / "docs" / "TECHNICAL_DESIGN.md").exists()

    transcript_raw = (sample_dir / "evidence" / "llm_transcript.json").read_text(encoding="utf-8")
    transcript = json.loads(transcript_raw)
    assert len(transcript["calls"]) == summary["llm_calls_recorded"]
    assert transcript["calls"][0]["call_index"] == 1
