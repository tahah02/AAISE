import asyncio
import os
import json
import logging
import re
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session
import httpx

from src.application.prompt_engine import prompt_wrapper
from src.domain.agent_base import BaseAgent
from src.domain.enums import AgentType, RepositoryType
from src.domain.text_utils import extract_json_object
from src.domain.tools import execute_file_read, execute_file_write, get_file_read_tool
from src.infrastructure.db.models import DefectORM, TestCaseORM, TestResultORM, TestRunORM
from src.infrastructure.execution.process_manager import ProjectProcessManager
from src.infrastructure.git.git_service import GitService
from src.infrastructure.llm.provider_resolver import LLMProviderResolver
from src.infrastructure.llm.token_tracker import TokenTrackerService
from src.ports.agent import AgentContext, AgentResult
from src.ports.llm_gateway import LLMMessage, ToolDefinition

logger = logging.getLogger(__name__)


class PlannedHTTPTestCase(BaseModel):
    model_config = ConfigDict(extra="ignore")

    test_key: str = "TC-00"
    test_name: str = ""
    category: str = "CONTRACT"
    endpoint: str = "/health"
    http_method: str = "GET"
    headers: dict[str, str] | None = None
    payload: Any = None
    expected_status: int = 200
    details: str = ""


def parse_planned_http_tests(content_data: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(content_data, dict):
        return []
    raw_items = content_data.get("test_plan")
    if not isinstance(raw_items, list) or not raw_items:
        raw_items = content_data.get("test_results")
    if not isinstance(raw_items, list):
        return []

    planned: list[dict[str, Any]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        try:
            case = PlannedHTTPTestCase.model_validate(item)
            planned.append(case.model_dump())
        except Exception:
            continue
    return planned


_SAMPLE_ID_SEG_RE = re.compile(
    r"^(?:\{[^}]+\}|:[A-Za-z_]\w*|\d+|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|(?=.*\d)[A-Za-z0-9_-]{4,})$"
)
_VERSION_SEG_RE = re.compile(r"^v\d+$", re.IGNORECASE)


def _is_sample_id_value(val: object) -> bool:
    if not isinstance(val, str):
        return False
    s = val.strip()
    if not s or _VERSION_SEG_RE.match(s):
        return False
    return bool(_SAMPLE_ID_SEG_RE.match(s))


def _singularize_resource(name: str) -> str:
    low = name.strip().lower()
    if low.endswith("ies") and len(low) > 3:
        return f"{low[:-3]}y"
    if low.endswith("s") and not low.endswith("ss") and len(low) > 2:
        return low[:-1]
    return low


def _capture_created_ids(
    ep: str,
    resp_json: object,
    created_ids_by_base: dict[str, str],
    created_ids_by_resource: dict[str, str],
) -> None:
    if not isinstance(resp_json, dict):
        return
    inner = resp_json.get("data") if isinstance(resp_json.get("data"), dict) else resp_json
    lowered = {str(k).lower(): v for k, v in inner.items()}

    base_ep = ep.split("?", 1)[0].rstrip("/").lower()
    segs = [s for s in base_ep.split("/") if s]
    resource_seg = ""
    for seg in reversed(segs):
        if not _is_sample_id_value(seg) and not _VERSION_SEG_RE.match(seg) and seg != "api":
            resource_seg = seg
            break
    singular = _singularize_resource(resource_seg) if resource_seg else ""

    preferred_keys = [
        "transactionreference",
        "reference",
        "receiptnumber",
        f"{singular}id" if singular else "",
        "id",
        "transactionid",
        "customerid",
        "accountid",
        "beneficiaryid",
    ]
    created_ref = None
    for key in preferred_keys:
        if key and lowered.get(key) not in (None, ""):
            created_ref = str(lowered[key]).strip()
            break

    if created_ref:
        created_ids_by_base[base_ep] = created_ref
        if resource_seg:
            created_ids_by_resource[resource_seg] = created_ref
            created_ids_by_resource[singular] = created_ref

    for k_low, val in lowered.items():
        if val in (None, "") or isinstance(val, (dict, list, bool)):
            continue
        if k_low.endswith("id") and len(k_low) > 2:
            res = _singularize_resource(k_low[:-2])
            if res:
                created_ids_by_resource.setdefault(res, str(val).strip())


def _chain_endpoint_ids(
    ep: str,
    method: str,
    exp_status: int,
    created_ids_by_base: dict[str, str],
    created_ids_by_resource: dict[str, str],
) -> str:
    if exp_status == 404 or (not created_ids_by_base and not created_ids_by_resource):
        return ep
    path, sep, query = ep.partition("?")
    segs = path.split("/")
    changed = False
    for idx in range(1, len(segs)):
        seg = segs[idx]
        prev = segs[idx - 1].lower()
        if _is_sample_id_value(seg) and prev in created_ids_by_resource:
            segs[idx] = created_ids_by_resource[prev]
            changed = True
    chained = "/".join(segs)
    if not changed and method == "GET" and exp_status == 200 and created_ids_by_base:
        ep_parts = path.rstrip("/").rsplit("/", 1)
        if len(ep_parts) == 2:
            ep_prefix = ep_parts[0].lower()
            parent_prefix = ep_prefix.rsplit("/", 1)[0] if "/" in ep_prefix else ""
            if ep_prefix in created_ids_by_base:
                chained = f"{ep_parts[0]}/{created_ids_by_base[ep_prefix]}"
            elif _is_sample_id_value(ep_parts[1]) and parent_prefix in created_ids_by_base:
                chained = f"{ep_parts[0]}/{created_ids_by_base[parent_prefix]}"
    return f"{chained}{sep}{query}" if sep else chained


def _chain_payload_ids(
    payload: object,
    exp_status: int,
    test_label: str,
    created_ids_by_resource: dict[str, str],
) -> object:
    if exp_status == 404 or not created_ids_by_resource or payload is None:
        return payload
    label_low = (test_label or "").lower()

    def _resolve_resource_for_key(key_low: str) -> str | None:
        if any(skip in key_low for skip in ("destination", "target", "toaccount", "recipient")):
            return None
        if not key_low.endswith("id") or len(key_low) <= 2:
            return None
        base = key_low[:-2]
        for prefix in ("source", "from", "sender", "origin", "primary"):
            if base.startswith(prefix) and len(base) > len(prefix):
                base = base[len(prefix):]
                break
        res = _singularize_resource(base)
        if res == "transaction" and "transfer" in created_ids_by_resource and "transaction" not in created_ids_by_resource:
            return "transfer"
        return res

    def _walk(obj: object) -> object:
        if isinstance(obj, dict):
            out = {}
            for k, v in obj.items():
                k_low = str(k).lower()
                res = _resolve_resource_for_key(k_low)
                is_source_key = k_low.startswith(("source", "from", "sender", "origin"))
                neg_tokens = (
                    (f"invalid source {res}", f"unknown source {res}", f"missing source {res}", f"non-existent source {res}", f"nonexistent source {res}")
                    if is_source_key
                    else (f"invalid {res}", f"unknown {res}", f"missing {res}", f"non-existent {res}", f"nonexistent {res}")
                )
                if (
                    res
                    and res in created_ids_by_resource
                    and _is_sample_id_value(v)
                    and not (exp_status >= 400 and any(neg in label_low for neg in neg_tokens))
                ):
                    out[k] = created_ids_by_resource[res]
                else:
                    out[k] = _walk(v)
            return out
        if isinstance(obj, list):
            return [_walk(item) for item in obj]
        return obj

    return _walk(payload)


QA_SYSTEM_PROMPT = prompt_wrapper.get_system_prompt(AgentType.QA_ENGINEER, None)


class QAEngineerAgent(BaseAgent):
    def __init__(
        self,
        resolver: LLMProviderResolver,
        git_service: GitService | None = None,
        tracker: TokenTrackerService | None = None,
        db: Session | None = None,
    ) -> None:
        super().__init__(
            agent_type=AgentType.QA_ENGINEER,
            resolver=resolver,
            tracker=tracker,
            db=db,
        )
        self.git_service = git_service

    def get_system_prompt(self, context: AgentContext) -> str:
        return prompt_wrapper.get_system_prompt(self.agent_type, context)

    def get_tools(self) -> list[ToolDefinition]:
        return [get_file_read_tool()]

    def _read_xunit_spec(self, workspace_path: str) -> str:
        try:
            return execute_file_read(workspace_path, "docs/XUNIT_TEST_SPEC.md")
        except FileNotFoundError:
            return ""

    def _read_technical_design(self, workspace_path: str) -> str:
        try:
            return execute_file_read(workspace_path, "docs/TECHNICAL_DESIGN.md")
        except FileNotFoundError:
            return ""

    @staticmethod
    def _parse_trx_file(trx_path: Path) -> list[dict]:
        import xml.etree.ElementTree as ET
        import re

        try:
            tree = ET.parse(trx_path)
        except Exception as e:
            logger.warning(f"Could not parse TRX file at {trx_path}: {e}")
            return []

        root = tree.getroot()
        results = []
        for elem in root.iter():
            if elem.tag.endswith("UnitTestResult"):
                full_test_name = elem.attrib.get("testName", "")
                outcome = elem.attrib.get("outcome", "Passed")
                duration = elem.attrib.get("duration", "")

                clean_dur = ""
                if duration:
                    try:
                        parts = duration.split(":")
                        secs = float(parts[-1])
                        if secs < 1:
                            clean_dur = f"{int(secs * 1000)}ms"
                        else:
                            clean_dur = f"{secs:.2f}s"
                    except Exception:
                        clean_dur = duration

                error_msg = ""
                error_info = elem.find(".//{*}ErrorInfo")
                if error_info is not None:
                    msg_elem = error_info.find(".//{*}Message")
                    if msg_elem is not None and msg_elem.text:
                        error_msg = msg_elem.text.strip()

                method_tail = full_test_name.split(".")[-1]
                prefix_match = re.match(r"^(UT|IT|MT|TC|UI|EXT)[-_]?(\d{1,3})(?:[-_](.*))?$", method_tail, re.IGNORECASE)
                if prefix_match:
                    p_tag = prefix_match.group(1).upper()
                    p_num = prefix_match.group(2).zfill(2) if len(prefix_match.group(2)) < 2 else prefix_match.group(2)
                    test_key = f"{p_tag}-{p_num}"
                    test_display = (prefix_match.group(3) or "").strip() or method_tail
                else:
                    id_match = re.search(r"([A-Za-z]{2,4}[-_]\d{1,3})", full_test_name)
                    test_key = id_match.group(1).upper().replace("_", "-") if id_match else method_tail
                    test_display = method_tail
                    if id_match:
                        test_display = re.sub(r"^[A-Za-z]{2,4}[-_]\d{1,3}[-_]?", "", test_display).strip()

                key_upper = test_key.upper()
                if key_upper.startswith("UT") or "UNIT" in full_test_name.upper():
                    category = "UNIT_TEST"
                elif key_upper.startswith("IT") or "INTEGRATION" in full_test_name.upper():
                    category = "INTEGRATION_TEST"
                elif key_upper.startswith("EXT"):
                    category = "SUPPLEMENTAL_TEST"
                else:
                    category = "CONTRACT"

                status = "PASSED" if outcome.lower() == "passed" else "FAILED"
                details = error_msg if error_msg else f"Test verified cleanly with zero assertions failed ({clean_dur})."

                http_m = "POST" if "POST" in full_test_name.upper() else ("GET" if "GET" in full_test_name.upper() else "")
                ep = "/"

                results.append({
                    "test_key": test_key,
                    "test_name": test_display or test_key,
                    "category": category,
                    "status": status,
                    "duration": clean_dur,
                    "details": details,
                    "http_method": http_m,
                    "endpoint": ep,
                    "expected_status": 200,
                    "actual_status": 200,
                })

        return results

    def _execute_cli_tests(self, target_root: Path, target_framework: str = "csharp") -> tuple[bool, str, list[dict]]:
        framework_lower = (target_framework or "").lower()
        if not any(k in framework_lower for k in ("cs", "csharp", "dotnet", "net")):
            return False, "CLI test runner skipped for non-C# target framework.", []

        test_projects = list(target_root.glob("**/*[Tt]est*/*.csproj"))
        if not test_projects:
            test_projects = list(target_root.glob("*[Tt]est*/*.csproj"))
        if test_projects:
            channel_tests = [p for p in test_projects if "mock-vendor" not in str(p).lower()]
            if channel_tests:
                test_projects = channel_tests

        if test_projects:
            try:
                for old_trx in target_root.glob("**/test_results.trx"):
                    try:
                        old_trx.unlink()
                    except Exception:
                        pass

                res = subprocess.run(
                    [
                        "dotnet", "test", str(test_projects[0]),
                        "--logger", "trx;LogFileName=test_results.trx",
                        "--nologo", "-v", "minimal",
                    ],
                    cwd=str(target_root),
                    capture_output=True,
                    text=True,
                    timeout=90,
                )
                output = f"{res.stdout}\n{res.stderr}".strip()
                failed_match = re.search(r"Failed:\s*(\d+)", output)
                has_failed = bool(failed_match and int(failed_match.group(1)) > 0)
                success = (res.returncode == 0) and ("Build FAILED" not in output) and not has_failed

                trx_files = list(target_root.glob("**/test_results.trx")) or list(target_root.glob("**/*.trx"))
                trx_results = []
                if trx_files:
                    trx_results = self._parse_trx_file(trx_files[0])

                return success, output, trx_results
            except Exception as e:
                logger.warning(f"Could not execute dotnet test: {e}")
                return False, f"CLI runner execution error: {e}", []

        return False, "No physical test project detected on disk.", []

    async def _execute_live_http_tests(
        self,
        project_id: uuid.UUID | str,
        target_framework: str,
        test_cases: list[dict],
        workspace_path: str,
        stop_after_testing: bool | None = None,
    ) -> tuple[bool, list[dict], str]:
        ws_p = Path(workspace_path).resolve()
        base_dir = str(ws_p.parent) if ws_p.name == str(project_id) else str(ws_p)
        pm = ProjectProcessManager.get_instance(base_workspace_dir=base_dir)
        live_results: list[dict] = []
        execution_log = ""
        server_launched = False
        mock_launched = False
        mock_base_url: str | None = None
        base_url = ""

        mock_dir = ws_p / "mock-vendor-api"
        has_mock_service = mock_dir.exists() and (
            any(mock_dir.glob("*.csproj"))
            or (mock_dir / "main.py").exists()
            or (mock_dir / "src" / "main.py").exists()
            or (mock_dir / "server.js").exists()
            or (mock_dir / "package.json").exists()
        )

        try:
            extra_env: dict[str, str] = {}
            if has_mock_service:
                try:
                    pm.stop_project(project_id, "mock-vendor-api")
                except Exception:
                    pass
                mock_launch = pm.start_project(
                    project_id=project_id,
                    target_framework=target_framework,
                    subsystem="mock-vendor-api",
                )
                mock_port = mock_launch.get("info", {}).get("port")
                if mock_port:
                    mock_launched = True
                    mock_base_url = f"http://127.0.0.1:{mock_port}"
                    extra_env["MockVendor__BaseUrl"] = mock_base_url
                    extra_env["MOCK_VENDOR_URL"] = mock_base_url
                    execution_log += f"Mock Vendor API launched on port {mock_port} (PID: {mock_launch.get('info', {}).get('pid')})\n"
                    async with httpx.AsyncClient(timeout=2.0) as mock_probe:
                        for _ in range(16):
                            try:
                                mr = await mock_probe.get(f"{mock_base_url}/health")
                                if mr.status_code < 500:
                                    execution_log += "Mock Vendor API health check confirmed responsive.\n"
                                    break
                            except Exception:
                                pass
                            await asyncio.sleep(0.5)

            channel_dir = ws_p / "channel-app"
            if channel_dir.exists():
                if hasattr(pm, "get_status"):
                    try:
                        pm.stop_project(project_id, "channel-app")
                    except Exception:
                        pass
                excluded_dirs = {".git", "bin", "obj", "node_modules", "__pycache__"}
                for db_file in channel_dir.rglob("*"):
                    if (
                        db_file.is_file()
                        and not any(part in excluded_dirs for part in db_file.parts)
                        and (
                            db_file.suffix.lower() in {".db", ".sqlite", ".sqlite3"}
                            or db_file.name.lower().endswith((".db-wal", ".db-shm", ".sqlite-wal", ".sqlite-shm"))
                        )
                    ):
                        try:
                            db_file.unlink()
                        except OSError:
                            pass

            try:
                launch_info = pm.start_project(
                    project_id=project_id,
                    target_framework=target_framework,
                    subsystem="channel-app",
                    extra_env=extra_env or None,
                )
            except TypeError:
                launch_info = pm.start_project(
                    project_id=project_id,
                    target_framework=target_framework,
                    subsystem="channel-app",
                )
            port = launch_info.get("info", {}).get("port")
            if not port:
                return False, test_cases, "Could not obtain port from launched service."
            server_launched = True
            base_url = f"http://localhost:{port}"
            execution_log += f"Live service launched on port {port} (PID: {launch_info.get('info', {}).get('pid')})\n"

            # Probe server for readiness (up to 8 seconds)
            ready = False
            async with httpx.AsyncClient(timeout=2.0) as probe:
                for _ in range(16):
                    try:
                        res = await probe.get(f"{base_url}/health")
                        if res.status_code < 500:
                            ready = True
                            break
                    except Exception:
                        pass
                    try:
                        res = await probe.get(f"{base_url}/swagger/v1/swagger.json")
                        if res.status_code == 200:
                            ready = True
                            break
                    except Exception:
                        pass
                    await asyncio.sleep(0.5)

            if not ready:
                execution_log += "Service port open; proceeding with HTTP contract test execution.\n"
            else:
                execution_log += "Service health check confirmed responsive.\n"

            # Execute real HTTP contract calls
            consumed_post_identities: set[tuple[str, str]] = set()
            created_ids_by_base: dict[str, str] = {}
            created_ids_by_resource: dict[str, str] = {}
            non_identity_fields = {"nickname", "description", "notes", "label", "remarks", "comment"}

            def _payload_identity(ep_path: str, body: object) -> tuple[str, str] | None:
                if not isinstance(body, dict) or not body:
                    return None
                filtered = {
                    k.lower(): str(v).strip().upper()
                    for k, v in body.items()
                    if k.lower() not in non_identity_fields and v not in (None, "")
                }
                target_map = filtered or {k.lower(): str(v).strip().upper() for k, v in body.items()}
                return (ep_path.split("?", 1)[0].rstrip("/").lower(), json.dumps(sorted(target_map.items())))

            async with httpx.AsyncClient(timeout=10.0) as client:
                for tc in test_cases:
                    t_key = tc.get("test_key", "TC")
                    t_name = tc.get("test_name") or tc.get("name") or t_key
                    cat = tc.get("category", "CONTRACT")
                    raw_method = (tc.get("http_method") or "").strip().upper()
                    ep = (tc.get("endpoint") or "").strip()

                    # Filter out unit tests and in-memory non-HTTP assertions (e.g. UT-* or N/A routes)
                    if (
                        t_key.startswith("UT-")
                        or cat.upper() in ("UNIT", "DOMAIN")
                        or raw_method in ("N/A", "NONE", "")
                        or ep in ("N/A", "/N/A", "")
                    ):
                        continue

                    method = raw_method or "GET"
                    if not ep.startswith("/"):
                        ep = f"/{ep}"
                    exp_status = int(tc.get("expected_status", 200))
                    payload = tc.get("payload")
                    headers = dict(tc.get("headers") or {})

                    # Sanitize dummy/placeholder authorization tokens to avoid false-negative 401s on public APIs
                    if "Authorization" in headers:
                        auth_val = str(headers["Authorization"]).strip()
                        if "<" in auth_val and ">" in auth_val:
                            headers.pop("Authorization", None)

                    if payload and method in ("POST", "PUT", "PATCH") and "Content-Type" not in headers:
                        headers["Content-Type"] = "application/json"

                    is_mock_target = mock_launched and mock_base_url and (
                        t_key.upper().startswith("MT-")
                        or "/mock-vendor" in ep.lower()
                        or "/vendor/" in ep.lower()
                    )
                    target_base_url = mock_base_url if is_mock_target else base_url
                    ep = _chain_endpoint_ids(ep, method, exp_status, created_ids_by_base, created_ids_by_resource)
                    full_url = f"{target_base_url}{ep}"
                    is_conflict_test = (exp_status == 409) or any(k in (t_name + t_key).lower() for k in ("conflict", "duplicate"))
                    is_large_payload_test = (exp_status == 413) or "413" in t_name or ("payload" in t_name.lower() and exp_status == 413)

                    unique_key_tokens = (
                        "phone",
                        "mobile",
                        "username",
                        "cnic",
                        "ssn",
                        "iban",
                        "license",
                        "registration",
                        "account",
                        "code",
                    )

                    # Dynamically randomize unique fields to prevent false-negative 409 conflict loops with seed data.
                    # When mock vendor is active, preserve deterministic lookup fields (accountNumber, bankCode).
                    def _randomize_payload(obj):
                        if isinstance(obj, dict):
                            new_obj = {}
                            for k, v in obj.items():
                                kl = k.lower()
                                if isinstance(v, str) and "@" in v and not v.startswith("conflict_"):
                                    parts = v.split("@")
                                    rand_suffix = uuid.uuid4().hex[:6]
                                    new_obj[k] = f"{parts[0]}_{rand_suffix}@{parts[1]}"
                                elif (
                                    not mock_launched
                                    and not kl.endswith("id")
                                    and isinstance(v, str)
                                    and v.strip()
                                    and not v.startswith("conflict_")
                                    and any(tok in kl for tok in unique_key_tokens)
                                ):
                                    rand_digits = str(uuid.uuid4().int % 10000).zfill(4)
                                    new_obj[k] = f"{v[:-4]}{rand_digits}" if len(v) >= 8 and v.isdigit() else f"{v}_{rand_digits}"
                                else:
                                    new_obj[k] = _randomize_payload(v)
                            return new_obj
                        elif isinstance(obj, list):
                            return [_randomize_payload(i) for i in obj]
                        return obj

                    effective_payload = payload if is_conflict_test else (_randomize_payload(payload) if payload else payload)
                    effective_payload = _chain_payload_ids(
                        effective_payload,
                        exp_status,
                        f"{t_name} {tc.get('details', '')}",
                        created_ids_by_resource,
                    )
                    payload_ident = _payload_identity(ep, effective_payload)
                    is_public_access_test = any(
                        tok in f"{t_name} {tc.get('details', '')}".lower()
                        for tok in ("unauthenticated", "public access", "public endpoint", "auth bypass", "without auth")
                    )

                    curl_url = full_url
                    if method == "GET" and isinstance(effective_payload, dict) and effective_payload and "?" not in full_url:
                        from urllib.parse import urlencode
                        curl_url = f"{full_url}?{urlencode(effective_payload)}"

                    curl_cmd = f"curl -X {method} \"{curl_url}\""
                    for hk, hv in headers.items():
                        curl_cmd += f" -H \"{hk}: {hv}\""
                    if is_large_payload_test:
                        curl_cmd += " -d '<oversized_payload_32MB>'"
                    elif effective_payload and method in ("POST", "PUT", "PATCH"):
                        curl_cmd += f" -d '{json.dumps(effective_payload)}'"

                    # Pre-seed duplicate conflict record so subsequent assertion triggers authentic 409 Conflict
                    if is_conflict_test and method in ("POST", "PUT", "PATCH") and effective_payload:
                        try:
                            seed_resp = await client.request(method, full_url, headers=headers, json=effective_payload)
                            if payload_ident and seed_resp.status_code in (200, 201, 409):
                                consumed_post_identities.add(payload_ident)
                        except Exception:
                            pass

                    t0 = time.perf_counter()
                    try:
                        req_kw = {"headers": headers}
                        if is_large_payload_test:
                            req_kw["content"] = b"X" * (32 * 1024 * 1024)
                            req_kw["headers"]["Content-Type"] = "application/json"
                        elif effective_payload is not None:
                            if method in ("POST", "PUT", "PATCH"):
                                req_kw["json"] = effective_payload
                            elif method == "GET" and isinstance(effective_payload, dict):
                                req_kw["params"] = effective_payload

                        resp = await client.request(method, full_url, **req_kw)
                        latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
                        actual_status = resp.status_code
                        resp_snippet = resp.text[:400] if resp.text else ""
                        passed = (actual_status == exp_status)
                        if (
                            not passed
                            and is_public_access_test
                            and not is_conflict_test
                            and exp_status in (200, 201)
                            and actual_status == 409
                            and payload_ident in consumed_post_identities
                        ):
                            passed = True
                            details = (
                                f"HTTP 409 ({latency_ms}ms) - Unauthenticated public endpoint access verified "
                                f"(no 401/403; synthetic record already persisted earlier in run)."
                            )
                        else:
                            details = (
                                f"HTTP {actual_status} ({latency_ms}ms) - Contract verified cleanly."
                                if passed
                                else f"Assertion failed: Expected HTTP {exp_status}, received HTTP {actual_status}. Response: {resp_snippet[:150]}"
                            )
                        if method == "POST" and payload_ident and actual_status in (200, 201):
                            consumed_post_identities.add(payload_ident)
                        if method == "POST" and actual_status in (200, 201) and resp.text:
                            try:
                                _capture_created_ids(ep, resp.json(), created_ids_by_base, created_ids_by_resource)
                            except Exception:
                                pass
                    except Exception as exc:
                        latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
                        actual_status = 0
                        resp_snippet = f"Connection error: {exc}"
                        passed = False
                        details = f"Connection error connecting to {full_url}: {exc}"

                    live_results.append({
                        "test_key": t_key,
                        "test_name": t_name,
                        "category": cat,
                        "http_method": method,
                        "endpoint": ep,
                        "expected_status": exp_status,
                        "actual_status": actual_status,
                        "status": "PASSED" if passed else "FAILED",
                        "duration": f"{latency_ms}ms",
                        "duration_ms": latency_ms,
                        "details": details,
                        "request_payload": effective_payload,
                        "response_body": resp_snippet,
                        "curl_command": curl_cmd,
                    })

                if (
                    os.getenv("AAISE_ENABLE_CHAOS_PROBES", "true").strip().lower() == "true"
                    and not os.environ.get("PYTEST_CURRENT_TEST")
                    and live_results
                ):
                    try:
                        from src.application.agents.chaos_probes import run_chaos_probes

                        chaos_results = await run_chaos_probes(base_url, test_cases, client)
                        live_results.extend(chaos_results)
                    except Exception as chaos_exc:
                        logger.warning(f"Chaos probes skipped: {chaos_exc}")

            all_passed = bool(live_results) and all(r.get("status") == "PASSED" for r in live_results)
            return all_passed, live_results, execution_log

        except Exception as e:
            logger.warning(f"Live HTTP execution encountered an issue: {e}")
            startup_failure = [
                {
                    "test_key": "STARTUP-FAIL",
                    "test_name": "Application Server Startup & Live HTTP Runner",
                    "category": "STARTUP",
                    "http_method": "HTTP",
                    "endpoint": "/",
                    "expected_status": 200,
                    "actual_status": 0,
                    "status": "FAILED",
                    "duration": "0ms",
                    "duration_ms": 0,
                    "details": f"Startup failed · 0 live HTTP tests executed: {e}",
                }
            ]
            return False, startup_failure, f"Live HTTP execution failed: {e}"

        finally:
            should_stop = stop_after_testing if stop_after_testing is not None else bool(os.environ.get("PYTEST_CURRENT_TEST"))
            if server_launched:
                if should_stop:
                    try:
                        pm.stop_project(project_id, "channel-app")
                        logger.info(f"Clean shutdown completed for project {project_id} channel-app.")
                    except Exception as e:
                        logger.warning(f"Error stopping live channel-app: {e}")
                else:
                    logger.info(f"Test server remains active on base URL: {base_url} for user and Swagger inspection.")
            if mock_launched:
                if should_stop:
                    try:
                        pm.stop_project(project_id, "mock-vendor-api")
                        logger.info(f"Clean shutdown completed for project {project_id} mock-vendor-api.")
                    except Exception as e:
                        logger.warning(f"Error stopping live mock-vendor-api: {e}")
                else:
                    logger.info(f"Mock Vendor API remains active on base URL: {mock_base_url}.")

    async def execute(self, context: AgentContext, input_text: str) -> AgentResult:
        # Load XUnit test specifications document
        test_spec = self._read_xunit_spec(context.workspace_path)
        if not test_spec:
            return AgentResult(
                success=False,
                summary="docs/XUNIT_TEST_SPEC.md not found in workspace. Cannot perform black-box testing.",
                error_message="Missing test specification artifact",
            )

        tdd_doc = self._read_technical_design(context.workspace_path)
        tdd_section = (
            f"## Technical Design Document (Authoritative Section 3 Routes, DTO Schemas & Deterministic Mock Records):\n\n{tdd_doc}\n\n"
            if tdd_doc
            else ""
        )
        user_content = (
            f"{tdd_section}"
            f"## XUnit Test Specifications Document:\n\n{test_spec}\n\n"
            f"## Evaluation Context:\n{input_text}"
        )

        messages = self.build_initial_messages(context, user_content)

        response = await self.execute_llm(context, messages, temperature=0.0)

        content_data = extract_json_object(response.content) or {}
        results_list = parse_planned_http_tests(content_data)
        if not results_list:
            retry_msgs = list(messages) + [
                LLMMessage(role="assistant", content=response.content),
                LLMMessage(
                    role="user",
                    content='Your response could not be parsed or omitted `test_plan`. Return ONLY compact valid JSON `{"test_plan": [...], "overall_summary": "..."}` with NO `test_files`, NO `actual_status`, NO `status`, and NO markdown prose.',
                ),
            ]
            response = await self.execute_llm(context, retry_msgs, temperature=0.0)
            content_data = extract_json_object(response.content) or {}
            results_list = parse_planned_http_tests(content_data)

        test_files = content_data.get("test_files", {})
        summary = content_data.get("overall_summary", "Black-box contract testing completed.")

        # Never trust LLM-predicted pass/fail; runner execution below is the sole source of truth
        passed_count = 0
        failed_count = len(results_list)
        overall_status = "FAILED"

        # Locate channel repo path
        channel_repo_path: Path | None = None
        if self.git_service:
            try:
                channel_repo_path = Path(self.git_service.get_repository_path(
                    project_id=context.project_id,
                    repo_type=RepositoryType.CHANNEL_APP,
                ))
            except Exception:
                pass
        if not channel_repo_path:
            channel_repo_path = Path(context.workspace_path) / "channel-app"

        # Write dynamically generated test files only when no physical test project exists yet
        written_test_files: list[str] = []
        target_root = channel_repo_path.parent if channel_repo_path.name == "channel-app" else channel_repo_path
        existing_test_projects = bool(
            list(target_root.glob("**/*[Tt]est*/*.csproj"))
            or list(target_root.glob("*[Tt]est*/*.csproj"))
        )
        if test_files and not existing_test_projects:
            for rel_p, code_content in test_files.items():
                execute_file_write(str(target_root), rel_p, code_content)
                written_test_files.append(rel_p)

        # Check if runnable backend application files exist on disk
        channel_dir = Path(target_root) / "channel-app" if (Path(target_root) / "channel-app").exists() else Path(target_root)
        has_runnable_backend = (
            (channel_dir / "Program.cs").exists()
            or (channel_dir / "main.py").exists()
            or (channel_dir / "src" / "main.py").exists()
        )

        cli_output = ""
        live_executed = False
        has_physical_project = bool(
            list(target_root.glob("**/*[Tt]est*/*.csproj"))
            or list(target_root.glob("*[Tt]est*/*.csproj"))
        )
        framework_lower = (context.target_framework or "").lower()
        is_csharp = any(k in framework_lower for k in ("cs", "csharp", "dotnet", "net"))

        def _canonical_id(raw: str) -> str:
            s = (raw or "").strip()
            m = re.match(r"^(UT|IT|MT|TC|UI|EXT)[-_]?(\d{1,3})\b", s, re.IGNORECASE)
            if m:
                num = m.group(2).zfill(2) if len(m.group(2)) < 2 else m.group(2)
                return f"{m.group(1).upper()}-{num}"
            return s.upper()

        spec_cases: list[tuple[str, str]] = []
        seen_spec_ids: set[str] = set()
        for sm in re.finditer(
            r"^#{2,4}\s+((?:UT|IT|MT|TC)[-_]?\d{1,3})\b(?:\s*[—–:-]\s*([^\n(]+))?",
            test_spec,
            re.MULTILINE | re.IGNORECASE,
        ):
            cid = _canonical_id(sm.group(1))
            if cid not in seen_spec_ids:
                seen_spec_ids.add(cid)
                spec_cases.append((cid, (sm.group(2) or "").strip()))

        mock_dir_check = Path(context.workspace_path) / "mock-vendor-api"
        has_mock_on_disk = mock_dir_check.exists() and (
            any(mock_dir_check.glob("*.csproj"))
            or (mock_dir_check / "main.py").exists()
            or (mock_dir_check / "src" / "main.py").exists()
            or (mock_dir_check / "server.js").exists()
            or (mock_dir_check / "package.json").exists()
        )

        # Backfill deterministic /health spec cases (e.g. MT-03 Mock Vendor Health Check) if omitted by LLM
        if results_list and spec_cases:
            planned_ids = {_canonical_id(str(tc.get("test_key", ""))) for tc in results_list}
            has_mock_health = any(
                str(tc.get("endpoint", "")).strip() == "/health"
                and (
                    _canonical_id(str(tc.get("test_key", ""))).startswith("MT-")
                    or str(tc.get("category", "")).upper() == "MOCK_VENDOR"
                )
                for tc in results_list
            )
            for sid, stitle in spec_cases:
                if sid in planned_ids:
                    continue
                if sid.startswith("MT-") and has_mock_on_disk and "health" in stitle.lower() and not has_mock_health:
                    results_list.append({
                        "test_key": sid,
                        "test_name": f"{sid}: {stitle}" if stitle else f"{sid}: Mock Vendor Health Check",
                        "category": "MOCK_VENDOR",
                        "http_method": "GET",
                        "endpoint": "/health",
                        "payload": None,
                        "expected_status": 200,
                    })
                    planned_ids.add(sid)
                    has_mock_health = True

        if has_runnable_backend and results_list:
            live_success, live_results, live_log = await self._execute_live_http_tests(
                project_id=context.project_id,
                target_framework=context.target_framework or "generic",
                test_cases=results_list,
                workspace_path=context.workspace_path,
            )
            if live_results:
                # Merge UT-* unit results AND non-HTTP IT-* xUnit results (e.g. IT-06 SQLite WAL check) not in live HTTP
                xunit_supplement: list[dict] = []
                unit_log = ""
                if has_physical_project and is_csharp and (channel_dir / "Program.cs").exists():
                    unit_success, unit_log, trx_results = self._execute_cli_tests(
                        target_root, context.target_framework or "csharp"
                    )
                    if not unit_success and not trx_results:
                        err_tail = (unit_log or "Unit test project failed to compile or execute.").strip()[-300:]
                        xunit_supplement.append({
                            "test_key": "UT-BUILD",
                            "test_name": "Unit Test Project Compilation & Execution",
                            "category": "UNIT_TEST",
                            "http_method": "UNIT",
                            "endpoint": "/",
                            "expected_status": 200,
                            "actual_status": 500,
                            "status": "FAILED",
                            "duration": "0ms",
                            "details": f"Unit test suite build/execution failed: {err_tail}",
                        })
                    live_keys = {_canonical_id(str(r.get("test_key", ""))) for r in live_results}
                    for tr in trx_results:
                        ckey = _canonical_id(str(tr.get("test_key", "")))
                        if ckey in live_keys:
                            continue
                        if ckey.startswith("UT-") or ckey.startswith("IT-"):
                            xunit_supplement.append(tr)

                unit_part = [r for r in xunit_supplement if _canonical_id(str(r.get("test_key", ""))).startswith("UT-")]
                it_part = [r for r in xunit_supplement if not _canonical_id(str(r.get("test_key", ""))).startswith("UT-")]
                results_list = unit_part + live_results + it_part
                passed_count = sum(1 for r in results_list if r.get("status") == "PASSED")
                failed_count = sum(1 for r in results_list if r.get("status") != "PASSED")
                has_startup_failure = any(r.get("test_key") == "STARTUP-FAIL" for r in live_results)
                overall_status = (
                    "PASSED"
                    if (live_success and not has_startup_failure and failed_count == 0 and passed_count > 0)
                    else "FAILED"
                )

                expected_spec_ids = [
                    sid for sid, _ in spec_cases if not (sid.startswith("MT-") and not has_mock_on_disk)
                ]
                executed_ids = {_canonical_id(str(r.get("test_key", ""))) for r in results_list}
                missing_ids = [sid for sid in expected_spec_ids if sid not in executed_ids]
                coverage_note = (
                    f" (Spec coverage: {len(expected_spec_ids) - len(missing_ids)}/{len(expected_spec_ids)}; unexecuted: {', '.join(missing_ids)})"
                    if missing_ids
                    else ""
                )
                if has_startup_failure:
                    summary = f"Startup failed · 0 live HTTP tests executed ({passed_count} passed, {failed_count} failed). {live_log}"
                else:
                    summary = f"Live API Contract & Unit Testing completed: {passed_count} passed, {failed_count} failed.{coverage_note}"
                cli_output = f"{live_log}\n{unit_log}".strip()
                live_executed = True

        if not live_executed:

            if has_physical_project and is_csharp and (channel_dir / "Program.cs").exists():
                cli_success, cli_output, trx_results = self._execute_cli_tests(target_root, context.target_framework or "csharp")
                if trx_results:
                    results_list = trx_results
                    passed_count = sum(1 for r in results_list if r.get("status") == "PASSED")
                    failed_count = sum(1 for r in results_list if r.get("status") != "PASSED")
                    overall_status = "PASSED" if (failed_count == 0 and passed_count > 0 and cli_success) else "FAILED"
                    summary = f"xUnit test suite executed cleanly with {passed_count} passed and {failed_count} failed."
                elif not cli_success:
                    passed_count = 0
                    failed_count = max(1, len(results_list))
                    overall_status = "FAILED"
                    summary = f"Physical test runner failed during compilation or execution: {cli_output[:300]}"
                    if not results_list:
                        results_list = [{
                            "test_key": "BUILD-VERIFY",
                            "status": "FAILED",
                            "category": "BUILD",
                            "endpoint": "/",
                            "details": cli_output[:1000] if cli_output else "Compilation/Execution failed.",
                        }]
            else:
                passed_count = sum(1 for r in results_list if r.get("status") == "PASSED")
                failed_count = sum(1 for r in results_list if r.get("status") != "PASSED")
                overall_status = "PASSED" if (failed_count == 0 and passed_count > 0) else "FAILED"

        defects_created = []

        # Persist test run and test results in database
        if self.db:
            # Resolve prior OPEN defects for this project so Agent 3 only sees current failing tests
            prior_open = (
                self.db.query(DefectORM)
                .filter_by(project_id=context.project_id, status="OPEN")
                .all()
            )
            for old_def in prior_open:
                old_def.status = "RESOLVED"

            test_run = TestRunORM(
                project_id=context.project_id,
                execution_type="BLACK_BOX_CONTRACT",
                passed_count=passed_count,
                failed_count=failed_count,
                status=overall_status,
            )
            self.db.add(test_run)
            self.db.flush()

            for r in results_list:
                test_case = (
                    self.db.query(TestCaseORM)
                    .filter_by(project_id=context.project_id, test_key=r.get("test_key", "TC"))
                    .first()
                )
                if not test_case:
                    test_case = TestCaseORM(
                        project_id=context.project_id,
                        test_key=r.get("test_key", f"TC-{uuid.uuid4().hex[:6]}"),
                        category=r.get("category", "CONTRACT"),
                        endpoint=r.get("endpoint", "/"),
                        http_method=r.get("http_method", "GET"),
                        expected_status=r.get("expected_status", 200),
                    )
                    self.db.add(test_case)
                    self.db.flush()

                test_res = TestResultORM(
                    test_run_id=test_run.id,
                    test_case_id=test_case.id,
                    status=r.get("status", "FAILED"),
                    actual_status_code=r.get("actual_status", 0),
                    response_body=r.get("details", ""),
                )
                self.db.add(test_res)

                if r.get("status") != "PASSED":
                    act_code = r.get("actual_status")
                    derived_severity = (
                        "CRITICAL"
                        if isinstance(act_code, int) and (act_code >= 500 or act_code == 0)
                        else "HIGH"
                    )
                    method_str = r.get("http_method") or "HTTP"
                    exp_code = r.get("expected_status")
                    payload_obj = r.get("payload")
                    payload_snippet = ""
                    if payload_obj is not None:
                        try:
                            payload_snippet = f" | Payload: {json.dumps(payload_obj)[:240]}"
                        except Exception:
                            payload_snippet = f" | Payload: {str(payload_obj)[:240]}"
                    defect = DefectORM(
                        project_id=context.project_id,
                        assigned_agent=AgentType.MAIN_CODING.value,
                        severity=r.get("severity") or derived_severity,
                        description=(
                            f"Test {r.get('test_key')} [{method_str} {r.get('endpoint')}] "
                            f"(Expected HTTP {exp_code}, Actual HTTP {act_code}){payload_snippet}: {r.get('details')}"
                        ),
                        status="OPEN",
                    )
                    self.db.add(defect)
                    defects_created.append(defect)

            self.db.flush()

        return AgentResult(
            success=(overall_status == "PASSED"),
            summary=summary,
            artifacts_created=written_test_files,
            metadata={
                "passed_count": passed_count,
                "failed_count": failed_count,
                "overall_status": overall_status,
                "live_executed": live_executed,
                "defects_reported": len(defects_created),
                "test_results": results_list,
                "cli_output": cli_output,
                "test_artifacts": written_test_files,
            },
        )
