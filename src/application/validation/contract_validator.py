import json
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from src.domain.enums import AgentType
from src.infrastructure.db.models import DefectORM
from src.infrastructure.observability import record_workflow_event

_HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
_VENDOR_SECTION_RE = re.compile(
    r"^#{1,4}\s+.*(?:vendor|mock|external|third[- ]party|core banking|downstream|upstream).*$",
    re.IGNORECASE,
)
_HEADING_RE = re.compile(r"^#{1,4}\s+")
_ROUTE_LINE_RE = re.compile(
    r"\b(GET|POST|PUT|PATCH|DELETE)\s+[`\"']?(/[A-Za-z0-9_\-./{}:]+)[`\"']?",
    re.IGNORECASE,
)
_TABLE_ROUTE_RE = re.compile(
    r"\|\s*`?(GET|POST|PUT|PATCH|DELETE)`?\s*\|\s*`?(/[A-Za-z0-9_\-./{}:]+)`?\s*\|",
    re.IGNORECASE,
)
_OPENAPI_FENCE_RE = re.compile(r"```json\s*(\{[\s\S]*?\"openapi\"[\s\S]*?\})\s*```", re.IGNORECASE)
_JSON_FENCE_RE = re.compile(r"```json\s*(\{[\s\S]*?\})\s*```", re.IGNORECASE)
_PATH_PARAM_RE = re.compile(r"(?:\{[^/}]+\}|:[A-Za-z_][A-Za-z0-9_]*)")

_PY_ROUTE_RE = re.compile(
    r"@\w+\.(get|post|put|patch|delete)\(\s*[\"'](/[^\"']+)[\"']",
    re.IGNORECASE,
)
_CS_ROUTE_PREFIX_RE = re.compile(r"\[Route\(\s*[\"']([^\"']+)[\"']\s*\)\]", re.IGNORECASE)
_CS_HTTP_ATTR_RE = re.compile(
    r"\[Http(Get|Post|Put|Patch|Delete)(?:\(\s*[\"']([^\"']*)[\"']\s*\))?\]",
    re.IGNORECASE,
)
_JS_ROUTE_RE = re.compile(
    r"\b(?:app|router)\.(get|post|put|patch|delete)\(\s*[\"'](/[^\"']+)[\"']",
    re.IGNORECASE,
)

_PY_CLIENT_RE = re.compile(
    r"\b(?:httpx|requests|client|session|self\.\w+)\.(get|post|put|patch|delete)\(\s*(?:f?[\"'][^\"']*?)(/[A-Za-z0-9_\-./{}:]+)",
    re.IGNORECASE,
)
_CS_CLIENT_RE = re.compile(
    r"\.(Get|Post|Put|Patch|Delete)(?:AsJson)?Async(?:<[^>]+>)?\(\s*\$?[\"'][^\"']*?(/[A-Za-z0-9_\-./{}:]+)",
    re.IGNORECASE,
)
_JS_FETCH_RE = re.compile(
    r"\b(?:fetch|axios\.(get|post|put|patch|delete))\(\s*[`\"'][^`\"']*?(/[A-Za-z0-9_\-./{}:$]+)",
    re.IGNORECASE,
)
_VENDOR_URL_HINT_RE = re.compile(
    r"(?:vendor|mock|external|downstream|banking|core|MOCK_VENDOR|VENDOR_API)",
    re.IGNORECASE,
)

_IGNORED_DIRS = frozenset({".git", "node_modules", "__pycache__", ".venv", "bin", "obj", "dist", ".next"})


def normalize_route_path(path: str) -> str:
    cleaned = path.strip().split("?", 1)[0]
    cleaned = re.sub(r"\$\{[^}]+\}", "{param}", cleaned)
    cleaned = _PATH_PARAM_RE.sub("{param}", cleaned)
    if not cleaned.startswith("/"):
        cleaned = "/" + cleaned
    if len(cleaned) > 1 and cleaned.endswith("/"):
        cleaned = cleaned.rstrip("/")
    return cleaned.lower()


def _infer_json_schema(sample: dict[str, Any]) -> dict[str, Any]:
    props: dict[str, Any] = {}
    required: list[str] = []
    for k, v in sample.items():
        required.append(k)
        if isinstance(v, bool):
            props[k] = {"type": "boolean"}
        elif isinstance(v, int):
            props[k] = {"type": "integer"}
        elif isinstance(v, float):
            props[k] = {"type": "number"}
        elif isinstance(v, list):
            props[k] = {"type": "array"}
        elif isinstance(v, dict):
            props[k] = _infer_json_schema(v)
        else:
            props[k] = {"type": "string"}
    return {"type": "object", "properties": props, "required": required}


def extract_vendor_openapi_from_tdd(
    tech_design: str,
    *,
    title: str = "AAISE Vendor API Contract",
) -> dict[str, Any]:
    for match in _OPENAPI_FENCE_RE.finditer(tech_design or ""):
        try:
            parsed = json.loads(match.group(1))
            if isinstance(parsed, dict) and isinstance(parsed.get("paths"), dict):
                parsed.setdefault("openapi", "3.0.3")
                return parsed
        except json.JSONDecodeError:
            continue

    paths: dict[str, dict[str, Any]] = {}
    lines = (tech_design or "").splitlines()
    in_vendor_section = False
    vendor_section_level = 99
    last_route: tuple[str, str] | None = None

    for idx, line in enumerate(lines):
        stripped = line.strip()
        if _HEADING_RE.match(stripped):
            level = len(stripped) - len(stripped.lstrip("#"))
            if _VENDOR_SECTION_RE.match(stripped):
                in_vendor_section = True
                vendor_section_level = level
            elif level <= vendor_section_level:
                in_vendor_section = False
                vendor_section_level = 99
            continue

        route_match = _TABLE_ROUTE_RE.search(line) or _ROUTE_LINE_RE.search(line)
        if route_match:
            method = route_match.group(1).upper()
            raw_path = route_match.group(2).strip()
            is_vendor_path = in_vendor_section or any(
                tok in raw_path.lower() for tok in ("/vendor", "/mock", "/external", "/core/")
            )
            if is_vendor_path:
                norm_path = re.sub(r":([A-Za-z_][A-Za-z0-9_]*)", r"{\1}", raw_path.split("?", 1)[0])
                if len(norm_path) > 1 and norm_path.endswith("/"):
                    norm_path = norm_path.rstrip("/")
                paths.setdefault(norm_path, {})
                paths[norm_path][method.lower()] = {
                    "summary": f"{method} {norm_path}",
                    "responses": {
                        "200": {
                            "description": "Successful vendor response",
                            "content": {"application/json": {"schema": {"type": "object"}}},
                        }
                    },
                }
                last_route = (norm_path, method.lower())
                lookahead = "\n".join(lines[idx + 1 : idx + 16])
                jf = _JSON_FENCE_RE.search(lookahead)
                if jf and last_route:
                    try:
                        sample = json.loads(jf.group(1))
                        if isinstance(sample, dict) and sample:
                            paths[norm_path][method.lower()]["responses"]["200"]["content"]["application/json"]["schema"] = (
                                _infer_json_schema(sample)
                            )
                    except json.JSONDecodeError:
                        pass

    return {
        "openapi": "3.0.3",
        "info": {"title": title, "version": "1.0.0"},
        "paths": paths,
    }


@dataclass(frozen=True)
class ContractViolation:
    source: str
    assigned_agent: str
    severity: str
    method: str
    path: str
    message: str


@dataclass
class ContractValidationReport:
    openapi_path: str | None = None
    spec_endpoints_count: int = 0
    mock_endpoints_found: int = 0
    channel_calls_found: int = 0
    violations: list[ContractViolation] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return len(self.violations) == 0


def _collect_spec_routes(openapi_spec: dict[str, Any]) -> dict[str, set[str]]:
    routes: dict[str, set[str]] = {}
    paths = openapi_spec.get("paths")
    if not isinstance(paths, dict):
        return routes
    for raw_path, ops in paths.items():
        if not isinstance(ops, dict):
            continue
        norm = normalize_route_path(str(raw_path))
        for method in ops:
            m_up = str(method).upper()
            if m_up in _HTTP_METHODS:
                routes.setdefault(norm, set()).add(m_up)
    return routes


def _iter_source_files(root: Path, exts: tuple[str, ...]) -> list[Path]:
    if not root.exists() or not root.is_dir():
        return []
    out: list[Path] = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        if any(part in _IGNORED_DIRS for part in p.parts):
            continue
        if p.suffix.lower() in exts:
            out.append(p)
    return out


def _extract_mock_routes(mock_repo_path: Path) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for file_path in _iter_source_files(mock_repo_path, (".py", ".cs", ".ts", ".js")):
        try:
            text = file_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        suffix = file_path.suffix.lower()
        if suffix == ".py":
            for m in _PY_ROUTE_RE.finditer(text):
                found.setdefault(normalize_route_path(m.group(2)), set()).add(m.group(1).upper())
        elif suffix == ".cs":
            prefix_match = _CS_ROUTE_PREFIX_RE.search(text)
            prefix = prefix_match.group(1).strip("/") if prefix_match else ""
            if "[controller]" in prefix.lower():
                ctrl_name = file_path.stem.removesuffix("Controller").lower()
                prefix = re.sub(r"\[controller\]", ctrl_name, prefix, flags=re.IGNORECASE)
            for m in _CS_HTTP_ATTR_RE.finditer(text):
                method = m.group(1).upper()
                sub = (m.group(2) or "").strip("/")
                full = f"/{prefix}/{sub}".replace("//", "/") if prefix else f"/{sub}"
                found.setdefault(normalize_route_path(full), set()).add(method)
        else:
            for m in _JS_ROUTE_RE.finditer(text):
                found.setdefault(normalize_route_path(m.group(2)), set()).add(m.group(1).upper())
    return found


def validate_mock_repo_against_openapi(
    mock_repo_path: Path,
    openapi_spec: dict[str, Any],
) -> tuple[list[ContractViolation], int]:
    spec_routes = _collect_spec_routes(openapi_spec)
    if not spec_routes:
        return [], 0

    mock_routes = _extract_mock_routes(mock_repo_path)
    violations: list[ContractViolation] = []
    for norm_path, methods in sorted(spec_routes.items()):
        impl_methods = mock_routes.get(norm_path, set())
        for method in sorted(methods):
            if method not in impl_methods:
                violations.append(
                    ContractViolation(
                        source="mock_vendor_api",
                        assigned_agent=AgentType.MOCK_DEVELOPER.value,
                        severity="HIGH",
                        method=method,
                        path=norm_path,
                        message=(
                            f"Mock Vendor API is missing required OpenAPI endpoint '{method} {norm_path}' "
                            f"(implemented methods on path: {sorted(impl_methods) or 'none'})."
                        ),
                    )
                )
    total_mock = sum(len(ms) for ms in mock_routes.values())
    return violations, total_mock


def _extract_channel_vendor_calls(channel_repo_path: Path) -> list[tuple[str, str, str]]:
    calls: list[tuple[str, str, str]] = []
    for file_path in _iter_source_files(channel_repo_path, (".py", ".cs", ".ts", ".js")):
        try:
            text = file_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if not _VENDOR_URL_HINT_RE.search(text):
            continue
        rel = file_path.relative_to(channel_repo_path).as_posix()
        suffix = file_path.suffix.lower()
        if suffix == ".py":
            for m in _PY_CLIENT_RE.finditer(text):
                calls.append((m.group(1).upper(), normalize_route_path(m.group(2)), rel))
        elif suffix == ".cs":
            for m in _CS_CLIENT_RE.finditer(text):
                calls.append((m.group(1).upper(), normalize_route_path(m.group(2)), rel))
        else:
            for m in _JS_FETCH_RE.finditer(text):
                method = (m.group(1) or "GET").upper()
                calls.append((method, normalize_route_path(m.group(2)), rel))
    return calls


def validate_channel_client_against_openapi(
    channel_repo_path: Path,
    openapi_spec: dict[str, Any],
) -> tuple[list[ContractViolation], int]:
    spec_routes = _collect_spec_routes(openapi_spec)
    if not spec_routes:
        return [], 0

    calls = _extract_channel_vendor_calls(channel_repo_path)
    violations: list[ContractViolation] = []
    seen_violations: set[tuple[str, str]] = set()
    for method, norm_path, rel_file in calls:
        allowed_methods = spec_routes.get(norm_path)
        if allowed_methods is None or method not in allowed_methods:
            if (method, norm_path) in seen_violations:
                continue
            seen_violations.add((method, norm_path))
            violations.append(
                ContractViolation(
                    source="channel_app",
                    assigned_agent=AgentType.MAIN_CODING.value,
                    severity="HIGH",
                    method=method,
                    path=norm_path,
                    message=(
                        f"Channel app HTTP client ({rel_file}) calls '{method} {norm_path}', "
                        f"which does not match OpenAPI vendor contract (allowed on path: {sorted(allowed_methods) if allowed_methods else 'undefined'})."
                    ),
                )
            )
    return violations, len(calls)


def _check_json_type(val: Any, expected_type: str) -> bool:
    if expected_type == "string":
        return isinstance(val, str)
    if expected_type == "boolean":
        return isinstance(val, bool)
    if expected_type == "integer":
        return isinstance(val, int) and not isinstance(val, bool)
    if expected_type == "number":
        return isinstance(val, (int, float)) and not isinstance(val, bool)
    if expected_type == "array":
        return isinstance(val, list)
    if expected_type == "object":
        return isinstance(val, dict)
    return True


def validate_response_payload_against_openapi(
    openapi_spec: dict[str, Any],
    *,
    method: str,
    path: str,
    status_code: int,
    payload: Any,
) -> list[ContractViolation]:
    norm_target = normalize_route_path(path)
    m_low = method.strip().lower()
    paths = openapi_spec.get("paths") or {}
    matched_op: dict[str, Any] | None = None
    for raw_path, ops in paths.items():
        if normalize_route_path(str(raw_path)) == norm_target and isinstance(ops, dict):
            op = ops.get(m_low)
            if isinstance(op, dict):
                matched_op = op
                break

    if matched_op is None:
        return [
            ContractViolation(
                source="response_schema",
                assigned_agent=AgentType.MOCK_DEVELOPER.value,
                severity="HIGH",
                method=method.upper(),
                path=norm_target,
                message=f"Endpoint '{method.upper()} {norm_target}' is not defined in OpenAPI spec.",
            )
        ]

    responses = matched_op.get("responses") or {}
    resp_def = responses.get(str(status_code)) or responses.get("200") or {}
    schema = (
        resp_def.get("content", {})
        .get("application/json", {})
        .get("schema", {})
    )
    if not isinstance(schema, dict) or not schema:
        return []

    violations: list[ContractViolation] = []
    if schema.get("type") == "object":
        if not isinstance(payload, dict):
            return [
                ContractViolation(
                    source="response_schema",
                    assigned_agent=AgentType.MOCK_DEVELOPER.value,
                    severity="HIGH",
                    method=method.upper(),
                    path=norm_target,
                    message=f"Response payload for '{method.upper()} {norm_target}' must be a JSON object.",
                )
            ]
        for req_field in schema.get("required", []):
            if req_field not in payload:
                violations.append(
                    ContractViolation(
                        source="response_schema",
                        assigned_agent=AgentType.MOCK_DEVELOPER.value,
                        severity="HIGH",
                        method=method.upper(),
                        path=norm_target,
                        message=f"Mock response for '{method.upper()} {norm_target}' missing required field '{req_field}'.",
                    )
                )
        props = schema.get("properties") or {}
        for k, prop_schema in props.items():
            if (
                k in payload
                and isinstance(prop_schema, dict)
                and "type" in prop_schema
                and not _check_json_type(payload[k], str(prop_schema["type"]))
            ):
                    violations.append(
                        ContractViolation(
                            source="response_schema",
                            assigned_agent=AgentType.MOCK_DEVELOPER.value,
                            severity="MEDIUM",
                            method=method.upper(),
                            path=norm_target,
                            message=(
                                f"Mock response field '{k}' on '{method.upper()} {norm_target}' "
                                f"expected type '{prop_schema['type']}', got '{type(payload[k]).__name__}'."
                            ),
                        )
                    )
    return violations


def run_pre_qa_contract_validation(
    *,
    workspace_path: str | Path,
    mock_repo_path: str | Path,
    channel_repo_path: str | Path,
    db: Session | None = None,
    project_id: uuid.UUID | None = None,
    workflow_run_id: uuid.UUID | None = None,
) -> ContractValidationReport:
    ws = Path(workspace_path)
    openapi_file = ws / "docs" / "VENDOR_OPENAPI.json"
    openapi_spec: dict[str, Any] = {}

    if openapi_file.exists():
        try:
            openapi_spec = json.loads(openapi_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            openapi_spec = {}
    else:
        tdd_file = ws / "docs" / "TECHNICAL_DESIGN.md"
        if tdd_file.exists():
            openapi_spec = extract_vendor_openapi_from_tdd(tdd_file.read_text(encoding="utf-8", errors="ignore"))

    spec_routes = _collect_spec_routes(openapi_spec)
    report = ContractValidationReport(
        openapi_path=str(openapi_file) if openapi_file.exists() else None,
        spec_endpoints_count=sum(len(ms) for ms in spec_routes.values()),
    )
    if not spec_routes:
        return report

    mock_violations, mock_count = validate_mock_repo_against_openapi(Path(mock_repo_path), openapi_spec)
    client_violations, client_count = validate_channel_client_against_openapi(Path(channel_repo_path), openapi_spec)
    report.mock_endpoints_found = mock_count
    report.channel_calls_found = client_count
    report.violations = mock_violations + client_violations

    if db is not None and project_id is not None:
        for v in report.violations:
            db.add(
                DefectORM(
                    project_id=project_id,
                    assigned_agent=v.assigned_agent,
                    severity=v.severity,
                    description=f"[OpenAPI Contract Violation] {v.message}",
                    status="OPEN",
                )
            )
        if workflow_run_id is not None:
            record_workflow_event(
                db,
                workflow_run_id,
                "CONTRACT_VALIDATION_PASSED" if report.passed else "CONTRACT_VALIDATION_FAILED",
                phase="PRE_QA_CONTRACT_VALIDATION",
                payload={
                    "spec_endpoints": report.spec_endpoints_count,
                    "mock_endpoints": report.mock_endpoints_found,
                    "channel_calls": report.channel_calls_found,
                    "violations_count": len(report.violations),
                },
                commit=False,
            )
        db.commit()

    return report
