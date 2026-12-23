import json
import subprocess
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.application.agents.sast_runner import (
    DeterministicSASTRunner,
    merge_and_deduplicate_findings,
)
from src.application.agents.security_reviewer import SecurityReviewerAgent
from src.domain.enums import LLMProvider, RepositoryType
from src.infrastructure.db.models import Base, ProjectORM, SecurityFindingORM, SecurityScanORM
from src.ports.agent import AgentContext
from src.ports.llm_gateway import LLMResponse, TokenUsage


def test_bandit_and_semgrep_polyglot_parsing_extracts_cwe_and_rule_id(tmp_path: Path):
    bandit_payload = json.dumps({
        "results": [
            {
                "test_id": "B602",
                "test_name": "subprocess_popen_with_shell_equals_true",
                "issue_severity": "HIGH",
                "issue_text": "subprocess call with shell=True identified, security issue.",
                "issue_cwe": {"id": 78, "link": "https://cwe.mitre.org/data/definitions/78.html"},
                "filename": str(tmp_path / "app" / "runner.py"),
                "line_number": 42,
                "code": "subprocess.Popen(cmd, shell=True)",
                "more_info": "https://bandit.readthedocs.io/en/latest/plugins/b602.html",
            }
        ]
    })

    b_findings = DeterministicSASTRunner.parse_bandit_json(bandit_payload, repo_root=tmp_path)
    assert len(b_findings) == 1
    assert b_findings[0]["cwe"] == "CWE-78"
    assert b_findings[0]["rule_id"] == "bandit:B602"
    assert b_findings[0]["file_path"] == "app/runner.py"
    assert b_findings[0]["line_number"] == 42
    assert b_findings[0]["severity"] == "HIGH"
    assert b_findings[0]["source"] == "tool:bandit"

    # Polyglot Semgrep output covering C# (.cs), Python (.py), and TypeScript (.ts)
    semgrep_payload = json.dumps({
        "results": [
            {
                "check_id": "csharp.lang.security.sqli.efcore-raw-sql",
                "path": str(tmp_path / "Controllers" / "UsersController.cs"),
                "start": {"line": 27},
                "extra": {
                    "severity": "ERROR",
                    "message": "Unsanitized SQL interpolation in FromSqlRaw.",
                    "lines": 'db.Users.FromSqlRaw($"SELECT * FROM Users WHERE Name = {name}")',
                    "metadata": {
                        "cwe": ["CWE-89: Improper Neutralization of Special Elements used in an SQL Command"],
                        "impact": "HIGH",
                        "confidence": "HIGH",
                        "vulnerability_class": ["SQL Injection"],
                    },
                },
            },
            {
                "check_id": "typescript.react.security.audit.react-dangerouslysetinnerhtml",
                "path": str(tmp_path / "web" / "Banner.tsx"),
                "start": {"line": 14},
                "extra": {
                    "severity": "WARNING",
                    "message": "Detected dangerouslySetInnerHTML usage.",
                    "lines": "<div dangerouslySetInnerHTML={{ __html: userHtml }} />",
                    "metadata": {"cwe": "CWE-79"},
                },
            },
            {
                "check_id": "python.lang.security.audit.subprocess-shell-true",
                "path": str(tmp_path / "app" / "runner.py"),
                "start": {"line": 42},
                "extra": {
                    "severity": "ERROR",
                    "message": "subprocess shell=True command injection risk.",
                    "lines": "subprocess.Popen(cmd, shell=True)",
                    "metadata": {"cwe": ["CWE-78"]},
                },
            },
        ]
    })

    s_findings = DeterministicSASTRunner.parse_semgrep_json(semgrep_payload, repo_root=tmp_path)
    assert len(s_findings) == 3
    assert s_findings[0]["file_path"] == "Controllers/UsersController.cs"
    assert s_findings[0]["cwe"] == "CWE-89"
    assert s_findings[0]["severity"] == "CRITICAL"
    assert s_findings[0]["rule_id"] == "semgrep:csharp.lang.security.sqli.efcore-raw-sql"
    assert s_findings[1]["file_path"] == "web/Banner.tsx"
    assert s_findings[1]["cwe"] == "CWE-79"
    assert s_findings[2]["file_path"] == "app/runner.py"
    assert s_findings[2]["cwe"] == "CWE-78"


def test_deduplication_by_location_cwe_and_rule_id_preserves_distinct_rules():
    tool_findings = [
        {
            "file_path": "app/runner.py",
            "line_number": 42,
            "cwe": "CWE-78",
            "rule_id": "bandit:B602",
            "severity": "HIGH",
            "vulnerability_type": "COMMAND_INJECTION",
            "description": "Bandit shell=True",
            "remediation_advice": "Use shell=False",
            "source": "tool:bandit",
        },
        # Exact same (file, line, cwe, rule_id) duplicate -> must collapse & upgrade severity
        {
            "file_path": "./app\\runner.py",
            "line_number": 42,
            "cwe": "cwe-78",
            "rule_id": "bandit:B602",
            "severity": "CRITICAL",
            "vulnerability_type": "COMMAND_INJECTION",
            "description": "Bandit duplicate",
            "remediation_advice": "Use shell=False with strict allowlist.",
            "source": "tool:bandit",
        },
        # Different rule_id on same line -> MUST be preserved separately
        {
            "file_path": "app/runner.py",
            "line_number": 42,
            "cwe": "CWE-78",
            "rule_id": "semgrep:python.lang.security.audit.subprocess-shell-true",
            "severity": "HIGH",
            "vulnerability_type": "COMMAND_INJECTION",
            "description": "Semgrep shell=True",
            "remediation_advice": "Avoid shell=True",
            "source": "tool:semgrep",
        },
    ]
    llm_findings = [
        # Generic LLM finding (no rule_id) on same (file, line, CWE) -> collapses into tool finding
        {
            "file_path": "app/runner.py",
            "line_number": 42,
            "cwe": "CWE-78",
            "severity": "HIGH",
            "vulnerability_type": "COMMAND_INJECTION",
            "description": "LLM noticed command injection on line 42",
            "remediation_advice": "Sanitize input.",
        },
        # Distinct LLM semantic finding -> preserved
        {
            "file_path": "app/auth.py",
            "line_number": 19,
            "cwe": "CWE-639",
            "severity": "HIGH",
            "vulnerability_type": "IDOR",
            "description": "Missing ownership check on account endpoint.",
            "remediation_advice": "Verify current_user.id == resource.owner_id.",
        },
    ]

    merged = merge_and_deduplicate_findings(tool_findings, llm_findings)
    assert len(merged) == 3
    b602 = next(f for f in merged if f.get("rule_id") == "bandit:B602")
    assert b602["severity"] == "CRITICAL"
    assert set(b602["sources"]) == {"tool:bandit", "llm"}
    assert any(f.get("rule_id") == "semgrep:python.lang.security.audit.subprocess-shell-true" for f in merged)
    assert any(f.get("file_path") == "app/auth.py" and f.get("cwe") == "CWE-639" for f in merged)


def test_sast_runner_honest_unavailable_and_safe_scrubbed_env(tmp_path: Path, monkeypatch):
    (tmp_path / "main.py").write_text("print('ok')\n", encoding="utf-8")

    # 1. Tools missing -> honest UNAVAILABLE status (never PASSED)
    monkeypatch.setattr("src.application.agents.sast_runner.shutil.which", lambda _name: None)
    runner = DeterministicSASTRunner()
    res_unavail = runner.scan_directory(tmp_path)
    assert res_unavail.active_tools == []
    assert res_unavail.findings == []
    statuses = {s["tool"]: s["status"] for s in res_unavail.tool_status}
    assert statuses == {"semgrep": "UNAVAILABLE", "bandit": "UNAVAILABLE"}

    # 2. Tools present -> verify shell=False and secret env scrubbing
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSySecretKeyShouldNeverReachSASTTool12345")
    monkeypatch.setenv("AWS_BEARER_TOKEN_BEDROCK", "bedrock-api-key-super-secret-value-99999")
    monkeypatch.setattr("src.application.agents.sast_runner.shutil.which", lambda name: f"/usr/bin/{name}")

    seen_calls: list[dict[str, object]] = []

    def _fake_run(cmd, **kwargs):
        seen_calls.append({"cmd": cmd, "shell": kwargs.get("shell"), "env": kwargs.get("env")})
        return subprocess.CompletedProcess(cmd, 0, stdout='{"results": []}', stderr="")

    monkeypatch.setattr("src.application.agents.sast_runner.subprocess.run", _fake_run)
    res_ok = runner.scan_directory(tmp_path)
    assert set(res_ok.active_tools) == {"semgrep", "bandit"}
    assert len(seen_calls) == 2
    for call in seen_calls:
        assert call["shell"] is False
        child_env = call["env"]
        assert isinstance(child_env, dict)
        assert "GEMINI_API_KEY" not in child_env
        assert "AWS_BEARER_TOKEN_BEDROCK" not in child_env


@pytest.mark.asyncio
async def test_security_reviewer_merges_tool_and_llm_findings_into_db(tmp_path: Path, monkeypatch):
    channel_dir = tmp_path / "channel-app"
    channel_dir.mkdir()
    (channel_dir / "service.py").write_text("import os\ndef run(x):\n    return os.system(x)\n", encoding="utf-8")

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()

    try:
        proj = ProjectORM(name="SASTProj", target_framework="python")
        db.add(proj)
        db.commit()

        monkeypatch.setattr("src.application.agents.sast_runner.shutil.which", lambda name: f"/usr/bin/{name}")

        def _fake_run(cmd, **kwargs):
            if "semgrep" in str(cmd[0]):
                out = json.dumps({
                    "results": [
                        {
                            "check_id": "python.lang.security.os-system",
                            "path": str(channel_dir / "service.py"),
                            "start": {"line": 3},
                            "extra": {
                                "severity": "ERROR",
                                "message": "Command injection via os.system.",
                                "lines": "return os.system(x)",
                                "metadata": {"cwe": ["CWE-78"], "impact": "HIGH", "confidence": "HIGH"},
                            },
                        }
                    ]
                })
                return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")
            return subprocess.CompletedProcess(cmd, 0, stdout='{"results": []}', stderr="")

        monkeypatch.setattr("src.application.agents.sast_runner.subprocess.run", _fake_run)

        git_svc = MagicMock()
        git_svc.get_repository_path.side_effect = lambda project_id, repo_type: (
            str(channel_dir) if repo_type == RepositoryType.CHANNEL_APP else str(tmp_path / "missing-mock")
        )

        llm_payload = json.dumps({
            "findings": [
                {
                    "severity": "HIGH",
                    "vulnerability_type": "COMMAND_INJECTION",
                    "cwe": "CWE-78",
                    "file_path": "service.py",
                    "line_number": 3,
                    "description": "os.system allows command injection.",
                    "remediation_advice": "Use subprocess.run with shell=False.",
                }
            ],
            "overall_summary": "Found command injection.",
        })
        agent = SecurityReviewerAgent(resolver=MagicMock(), git_service=git_svc, db=db)
        monkeypatch.setattr(
            agent,
            "execute_llm",
            AsyncMock(
                return_value=LLMResponse(
                    content=llm_payload,
                    provider=LLMProvider.GEMINI,
                    model="gemini-2.5-flash",
                    usage=TokenUsage(prompt_tokens=10, completion_tokens=10, total_tokens=20),
                    latency_ms=10.0,
                    finish_reason="stop",
                )
            ),
        )

        ctx = AgentContext(
            project_id=proj.id,
            task_id=uuid.uuid4(),
            agent_execution_id=uuid.uuid4(),
            workspace_path=str(tmp_path),
            additional_metadata={},
        )
        res = await agent.execute(ctx, "Audit code")

        assert res.success is False
        assert res.metadata["active_sast_tools"] == ["bandit", "semgrep"]
        assert res.metadata["sast_tool_findings_count"] == 1
        scan = db.query(SecurityScanORM).filter_by(project_id=proj.id).first()
        assert scan is not None
        assert scan.scanner_type == "AGENT_SAST_AUDIT+BANDIT+SEMGREP"
        assert db.query(SecurityFindingORM).filter_by(security_scan_id=scan.id).count() >= 1
        assert uuid.UUID(str(scan.id)) == scan.id
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
