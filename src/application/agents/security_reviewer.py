import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

from sqlalchemy.orm import Session

from src.application.agents.deterministic_sast import (
    compute_security_posture,
    run_deterministic_sast,
)
from src.application.agents.sast_runner import (
    DeterministicSASTRunner,
    merge_and_deduplicate_findings,
)
from src.application.prompt_engine import prompt_wrapper
from src.domain.agent_base import BaseAgent
from src.domain.enums import AgentType, RepositoryType
from src.domain.text_utils import extract_json_object
from src.domain.tools import (
    execute_file_read,
    execute_list_files,
    get_file_read_tool,
    get_list_files_tool,
)
from src.infrastructure.db.models import SecurityFindingORM, SecurityScanORM
from src.infrastructure.git.git_service import GitService
from src.infrastructure.llm.provider_resolver import LLMProviderResolver
from src.infrastructure.llm.token_tracker import TokenTrackerService
from src.ports.agent import AgentContext, AgentResult
from src.ports.llm_gateway import ToolDefinition

SECURITY_SYSTEM_PROMPT = prompt_wrapper.get_system_prompt(AgentType.SECURITY_REVIEWER, None)


class SecurityReviewerAgent(BaseAgent):
    def __init__(
        self,
        resolver: LLMProviderResolver,
        git_service: GitService,
        tracker: TokenTrackerService | None = None,
        db: Session | None = None,
    ) -> None:
        super().__init__(
            agent_type=AgentType.SECURITY_REVIEWER,
            resolver=resolver,
            tracker=tracker,
            db=db,
        )
        self.git_service = git_service

    def get_system_prompt(self, context: AgentContext) -> str:
        return prompt_wrapper.get_system_prompt(self.agent_type, context)

    def get_tools(self) -> list[ToolDefinition]:
        # Read-only tools strictly enforced
        return [get_file_read_tool(), get_list_files_tool()]

    @staticmethod
    def _is_secret_file(rel_lower: str) -> bool:
        base = Path(rel_lower).name
        return (
            base == ".env"
            or (base.startswith(".env.") and not base.endswith(".example") and not base.endswith(".sample"))
            or base.endswith((".pem", ".key", ".pfx", ".p12", ".jks"))
            or base in ("id_rsa", "id_ed25519", "secrets.json")
        )

    def _collect_repo_files(self, repo_path: str, prefix: str = "") -> dict[str, str]:
        files_content: dict[str, str] = {}
        if not Path(repo_path).exists():
            return files_content
        all_files = execute_list_files(repo_path)
        ignored_exts = (".deps.json", ".runtimeconfig.json", ".g.cs", ".AssemblyInfo.cs", ".AssemblyAttributes.cs")

        for rel in all_files:
            rel_lower = rel.lower().replace("\\", "/")
            if any(p in rel_lower for p in ("/bin/", "bin/", "/obj/", "obj/", "node_modules/", ".git/", ".vs/", "__pycache__/", ".venv/", "dist/", ".next/")):
                continue
            if any(rel_lower.endswith(ext) for ext in ignored_exts):
                continue
            # Never read raw .env / secret key files into cloud LLM payloads
            if self._is_secret_file(rel_lower):
                continue
            if any(rel_lower.endswith(ext) for ext in (".py", ".json", ".yaml", ".yml", ".ts", ".tsx", ".js", ".jsx", ".cs")):
                try:
                    content = execute_file_read(repo_path, rel)
                    key = f"{prefix}{rel}" if prefix else rel
                    files_content[key] = content[:5000]
                except OSError as exc:
                    logger.debug("Skipping unreadable file %s during security scan: %s", rel, exc)
                    continue
        return files_content

    def _scan_local_secret_files(self, repo_path: str, prefix: str = "") -> list[dict[str, Any]]:
        """Inspect local .env/secret files strictly offline and emit metadata-only findings (zero raw values persisted)."""
        findings: list[dict[str, Any]] = []
        if not Path(repo_path).exists():
            return findings
        target_repo = "MOCK_VENDOR_API" if prefix.startswith("mock-vendor-api") else "CHANNEL_APP"
        for rel in execute_list_files(repo_path):
            rel_lower = rel.lower().replace("\\", "/")
            if any(p in rel_lower for p in ("/bin/", "bin/", "/obj/", "obj/", "node_modules/", ".git/", ".venv/")):
                continue
            if not self._is_secret_file(rel_lower):
                continue
            key_path = f"{prefix}{rel}" if prefix else rel
            try:
                raw = execute_file_read(repo_path, rel)
            except OSError:
                raw = ""
            non_empty_vars: list[tuple[int, str]] = []
            for idx, line in enumerate(raw.splitlines(), 1):
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or "=" not in stripped:
                    continue
                var_name, var_val = stripped.split("=", 1)
                var_name = var_name.strip()
                var_val = var_val.strip().strip('"').strip("'")
                if var_name and var_val and var_val.lower() not in ("", "changeme", "your_api_key", "placeholder", "none", "null"):
                    non_empty_vars.append((idx, var_name))
            if non_empty_vars:
                first_line, first_var = non_empty_vars[0]
                var_names_preview = ", ".join(v for _, v in non_empty_vars[:5])
                findings.append(
                    {
                        "severity": "CRITICAL",
                        "vulnerability_type": "HARDCODED_SECRETS",
                        "cwe": "CWE-798",
                        "target_repo": target_repo,
                        "file_path": key_path,
                        "line_number": first_line,
                        "description": f"Live secret/environment file '{key_path}' committed in repository ({len(non_empty_vars)} populated key(s): {var_names_preview}). Raw values redacted.",
                        "scanned_snippet": f"{first_var}=[REDACTED_SECRET]",
                        "remediation_advice": f"Remove '{key_path}' from the repository, add it to .gitignore, and rotate all exposed credentials immediately.",
                    }
                )
            else:
                findings.append(
                    {
                        "severity": "HIGH",
                        "vulnerability_type": "HARDCODED_SECRETS",
                        "cwe": "CWE-798",
                        "target_repo": target_repo,
                        "file_path": key_path,
                        "line_number": 1,
                        "description": f"Sensitive environment/key file '{key_path}' is present in the repository.",
                        "scanned_snippet": "[REDACTED_SECRET_FILE]",
                        "remediation_advice": f"Remove '{key_path}' from version control and supply only a template (.env.example).",
                    }
                )
        return findings

    @staticmethod
    def _parse_sast_response(raw_content: str) -> dict[str, Any]:
        return extract_json_object(raw_content) or {}

    async def execute(self, context: AgentContext, input_text: str) -> AgentResult:
        channel_repo_path = self.git_service.get_repository_path(
            project_id=context.project_id,
            repo_type=RepositoryType.CHANNEL_APP,
        )
        mock_repo_path = self.git_service.get_repository_path(
            project_id=context.project_id,
            repo_type=RepositoryType.MOCK_VENDOR_API,
        )

        files_data = self._collect_repo_files(channel_repo_path)
        repos_scanned: list[str] = ["channel-app"] if files_data else []

        mock_files = self._collect_repo_files(mock_repo_path, prefix="mock-vendor-api/")
        if mock_files:
            files_data.update(mock_files)
            repos_scanned.append("mock-vendor-api")

        if not files_data and input_text and input_text.strip():
            files_data = {"submitted_code_input.txt": input_text[:12000]}
            repos_scanned = ["submitted-snippet"]

        local_secret_findings = self._scan_local_secret_files(channel_repo_path)
        local_secret_findings.extend(self._scan_local_secret_files(mock_repo_path, prefix="mock-vendor-api/"))

        sast_runner = DeterministicSASTRunner()
        channel_sast = sast_runner.scan_directory(channel_repo_path, target_repo="CHANNEL_APP")
        mock_sast = (
            sast_runner.scan_directory(mock_repo_path, target_repo="MOCK_VENDOR_API", prefix="mock-vendor-api/")
            if mock_files
            else None
        )
        tool_findings = list(channel_sast.findings) + (list(mock_sast.findings) if mock_sast else [])
        sast_tools_status = list(channel_sast.tool_status) + (list(mock_sast.tool_status) if mock_sast else [])
        active_sast_tools = sorted(
            set(channel_sast.active_tools) | (set(mock_sast.active_tools) if mock_sast else set())
        )

        det_findings, det_checks = run_deterministic_sast(files_data)
        det_findings = merge_and_deduplicate_findings(local_secret_findings + tool_findings + det_findings, [])
        from src.infrastructure.logging_sanitizer import redact_sensitive_text

        for df in det_findings:
            if df.get("scanned_snippet"):
                df["scanned_snippet"] = redact_sensitive_text(df["scanned_snippet"])
            if df.get("description"):
                df["description"] = redact_sensitive_text(df["description"])
        files_dump = json.dumps(files_data, indent=2)
        det_block = ""
        if det_findings:
            det_block = (
                "\n\n## Confirmed Deterministic Pre-Scan Findings (Do Not Dismiss):\n"
                f"```json\n{json.dumps(det_findings, indent=2)}\n```"
            )

        user_content = (
            f"## Repository Source Code to Audit ({', '.join(repos_scanned) or 'CHANNEL_APP'}):\n\n"
            f"```json\n{files_dump}\n```"
            f"{det_block}\n\n"
            f"## Audit Context:\n{input_text}"
        )

        messages = self.build_initial_messages(context, user_content)

        response = await self.execute_llm(context, messages, temperature=0.0)

        from src.application.guardrails.output_guardrail import OutputGuardrailService

        raw_content_data = self._parse_sast_response(response.content or "")
        content_data = OutputGuardrailService.validate_and_ground_security_audit(
            raw_content_data, files_data
        )
        llm_findings = content_data.get("findings", [])
        findings_list = merge_and_deduplicate_findings(det_findings, llm_findings)

        llm_checks = content_data.get("evaluated_checks", [])
        evaluated_checks = det_checks + [
            c for c in llm_checks
            if c.get("category") not in {dc.get("category") for dc in det_checks}
        ]
        scanned_files = content_data.get("scanned_files", list(files_data.keys()))
        summary = content_data.get("overall_summary", "Security review finished.")

        if not scanned_files:
            scanned_files = list(files_data.keys())

        for f in findings_list:
            if f.get("scanned_snippet"):
                f["scanned_snippet"] = redact_sensitive_text(f["scanned_snippet"])
            if f.get("description"):
                f["description"] = redact_sensitive_text(f["description"])

        posture = compute_security_posture(findings_list)
        security_score = posture["security_score"]
        owasp_summary = posture["owasp_summary"]

        critical_or_high = sum(
            1 for f in findings_list if str(f.get("severity", "")).upper() in ("CRITICAL", "HIGH")
        )
        scan_status = "FAILED" if critical_or_high > 0 else "PASSED"

        if det_findings and scan_status == "FAILED" and "no security vulnerabilities" in summary.lower():
            summary = (
                f"Deterministic SAST detected {len(det_findings)} confirmed security issue(s) "
                f"({critical_or_high} CRITICAL/HIGH). Security Score: {security_score}/100."
            )

        # Persist in database
        if self.db:
            import uuid as _uuid

            raw_wf_id = (context.additional_metadata or {}).get("workflow_run_id")
            wf_run_uuid = (
                raw_wf_id
                if isinstance(raw_wf_id, _uuid.UUID)
                else (_uuid.UUID(str(raw_wf_id)) if raw_wf_id else None)
            )
            scanner_label = (
                "AGENT_SAST_AUDIT+" + "+".join(t.upper() for t in active_sast_tools)
                if active_sast_tools
                else "AGENT_SAST_AUDIT"
            )
            scan = SecurityScanORM(
                project_id=context.project_id,
                workflow_run_id=wf_run_uuid,
                scanner_type=scanner_label,
                status=scan_status,
            )
            self.db.add(scan)
            self.db.flush()

            for f in findings_list:
                finding = SecurityFindingORM(
                    security_scan_id=scan.id,
                    severity=f.get("severity", "LOW"),
                    vulnerability_type=f.get("vulnerability_type", "GENERIC_VULNERABILITY"),
                    target_repo=f.get("target_repo", "CHANNEL_APP"),
                    file_path=f.get("file_path", "unknown"),
                    line_number=f.get("line_number"),
                    description=f.get("description", "Vulnerability detected"),
                    remediation_advice=f.get("remediation_advice", "Review code security"),
                    status="OPEN",
                )
                self.db.add(finding)

            self.db.flush()

        return AgentResult(
            success=(scan_status == "PASSED"),
            summary=summary,
            artifacts_created=[],
            metadata={
                "scan_status": scan_status,
                "security_score": security_score,
                "owasp_summary": owasp_summary,
                "total_findings": len(findings_list),
                "deterministic_findings_count": len(det_findings),
                "sast_tool_findings_count": len(tool_findings),
                "active_sast_tools": active_sast_tools,
                "sast_tools_status": sast_tools_status,
                "critical_or_high_count": critical_or_high,
                "repos_scanned": repos_scanned,
                "evaluated_checks": evaluated_checks,
                "scanned_files": scanned_files,
            },
        )
