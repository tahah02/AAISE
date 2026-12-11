# AI Governance, Guardrails & Security — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-SEC-008` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Independent-Agents` @ `f52a594` |
| **Last Updated** | `2026-12-11` |
| **Audience** | AppSec Engineers, Enterprise Security Architects, Compliance Leads, Platform Admins |

## 1. Six-Layer AI Guardrail Architecture

AAISE implements a verified **6-layer defense-in-depth guardrail model** (`src/application/guardrails/`, `src/api/routes/analytics.py`, `tests/unit/test_guardrails_redteam.py`):

| Layer | Security Control ID | Component & Source File | Enforced Policy | Status |
| :---: | :---: | :--- | :--- | :---: |
| **Layer 1** | `SEC-001` | Pre-LLM Guardrail (`src/application/guardrails/pre_llm_guardrail.py`, `config/guardrails_config.json`) | Blocks jailbreak/system-prompt extraction, malicious software requests (ransomware, keyloggers, reverse shells), system-internal model probing, off-domain requests, and redacts PII (CNIC, SSN, phone, non-example emails) | `Implemented` |
| **Layer 2** | `SEC-002` | Tool Gate & Env Scrubbing (`src/application/guardrails/tool_gate.py`) | Enforces per-agent tool allowlists (`AGENT_TOOL_ALLOWLIST`), workspace path containment (`is_relative_to`), blocks writes to `.git/`, `.env*`, private keys, and executable extensions (`.bat`, `.ps1`, `.exe`, `.sh`), and strips API keys/tokens from child process env (`scrub_subprocess_env`) | `Implemented` |
| **Layer 3** | `SEC-003` | Execution & Budget Limits (`src/application/guardrails/limits.py`) | Enforces project token cap (`AAISE_MAX_PROJECT_TOKENS`), cost cap (`AAISE_MAX_PROJECT_COST_USD`), graph recursion limit (`25`), and workflow timeout (`900s`) | `Implemented` |
| **Layer 4** | `SEC-004` | Output Guardrails (`src/application/guardrails/output_guardrail.py`) | Blocks destructive shell commands in generated code (`rm -rf /`, `Format-Volume`, encoded PowerShell, reverse shells), redacts leaked secrets in chat/code output, validates Pydantic v2 output schemas, and grounds Agent 5 security findings to real files on disk | `Implemented` |
| **Layer 5** | `SEC-005` | High-Risk External Guard (`src/application/guardrails/high_risk_guard.py`) | Enforces HTTPS-only Git remote push URLs (blocks `file://`, `http://`, `localhost`, private/loopback/link-local IPs for SSRF), scans repos for `.env`/key/API-key leaks prior to push, blocks `.git/` and `.env*` reads on `GET /{project_id}/file`, and renders release bypass warnings when QA or Security was skipped | `Implemented` |
| **Layer 6** | `SEC-006` | Monitoring & Drift Alerts (`src/api/routes/analytics.py`) | Emits real-time alerts in `/api/v1/analytics/overview` for `GUARDRAIL_BLOCKED`, `BUDGET_DRIFT` (>=80% cap), `QA_FAILURE_DRIFT` (<70% pass rate across >=2 runs), and open `CRITICAL`/`HIGH` `SECURITY_FINDINGS` | `Implemented` |

### Additional Enterprise Security Controls

| Control ID | Control Area | Status | Evidence & Gap |
| :---: | :--- | :---: | :--- |
| `SEC-007` | **Agent 4 Black-Box Isolation** | `Implemented` | `AGENT_TOOL_ALLOWLIST[AgentType.QA_ENGINEER] = frozenset()` (`tool_gate.py` line 12) |
| `SEC-008` | **Agent 5 Read-Only Audit & Deterministic SAST** | `Implemented` | `AGENT_TOOL_ALLOWLIST[AgentType.SECURITY_REVIEWER] = frozenset({"read_file", "list_files"})` + `src/application/agents/deterministic_sast.py` |
| `SEC-009` | **Containerized Sandbox Execution** | `Partial` | Current POC runs generated apps via host `subprocess.Popen` (`process_manager.py`) with scrubbed env (`SEC-002`); ephemeral Docker isolation is `Planned` |
| `SEC-010` | **Authentication, RBAC & Audit Attribution** | `Not Implemented` | `src/api/main.py` has CORS middleware only; JWT/OAuth2 and multi-user RBAC are `Planned` for enterprise deployment |

## 2. Human-in-the-Loop (HITL) Governance Workflow Diagram

*Diagram Scope: **As-Built** (`Independent-Agents @ f52a594`). Depicts approval gate pauses, revision routing, and release bypass warnings (`src/infrastructure/orchestration/approval_engine.py`, `src/infrastructure/orchestration/graph_builder.py`, `frontend/components/chat/ApprovalCard.tsx`).*

```mermaid
flowchart TD
    AgentDone["Agent Node Completes (Spec / Mock / Code / QA / Security)"]
    CreateGate["ApprovalEngine Creates HumanApprovalORM (status=PENDING)"]
    PauseGraph["LangGraph Checkpoints State & Pauses at END"]
    RenderUI["Frontend Renders ApprovalCard (Approve & Continue / Request Changes)"]

    Decision{"Human Operator Decision"}
    Approve["POST /api/v1/workflow/approval/resolve (APPROVED)"]
    Reject["POST /api/v1/workflow/approval/resolve (REJECTED + Comments)"]

    CheckSkip{"Release Gate: QA or Security Skipped?"}
    BypassWarn["Display High-Risk Release Warning Banner"]
    ResumeNext["Resume LangGraph -> Advance to Next Enabled Agent / Release"]
    RouteFix["Inject Comments into WorkflowState -> Route Back to Responsible Agent"]

    AgentDone --> CreateGate
    CreateGate --> PauseGraph
    PauseGraph --> RenderUI
    RenderUI --> Decision

    Decision -->|"Approve"| Approve
    Decision -->|"Request Changes"| Reject

    Approve --> CheckSkip
    CheckSkip -->|"Yes"| BypassWarn
    BypassWarn --> ResumeNext
    CheckSkip -->|"No"| ResumeNext

    Reject --> RouteFix
    RouteFix --> AgentDone
```

**Source Verification References**:

- Approval Persistence: `src/infrastructure/orchestration/approval_engine.py`, `src/infrastructure/db/models.py` (`HumanApprovalORM`)
- API Resolution: `src/api/routes/workflow.py` (`POST /api/v1/workflow/approval/resolve`)
- UI Controls: `frontend/components/chat/ApprovalCard.tsx`, `frontend/components/chat/ClarificationCard.tsx`

## 3. Security Trust Boundary Diagram

*Diagram Scope: **As-Built** (`Independent-Agents @ f52a594`) with planned Docker sandbox boundary explicitly marked `(Planned)`.*

```mermaid
flowchart TB
    subgraph UntrustedZone["Zone 0: Untrusted External Input"]
        UserInput["User Chat Prompts, Uploaded SRS / ZIP Files"]
        ExternalRemotes["External Git Remotes & Cloud LLM APIs"]
    end

    subgraph PerimeterZone["Zone 1: API & Input Guardrail Boundary (FastAPI)"]
        CORS["CORS Middleware (src/api/main.py)"]
        PreGuard["Layer 1 PreLLMGuardrail (Jailbreak / PII / Domain)"]
        HighRisk["Layer 5 HighRiskGuard (SSRF / Secret Scan / Path Block)"]
    end

    subgraph CoreZone["Zone 2: Trusted Platform Control Plane"]
        Orch["LangGraph Orchestrator & ApprovalEngine"]
        ToolGate["Layer 2 ToolGatePolicy & Layer 3 ExecutionLimitsGuard"]
        OutGuard["Layer 4 OutputGuardrailService & Deterministic SAST"]
        DB[("SQLite DB (aaise.db) - Zero Plaintext API Keys")]
    end

    subgraph WorkspaceZone["Zone 3: Project Workspace & Local Execution (POC Host Process)"]
        Repos["Isolated Git Repos (docs, mock-vendor-api, channel-app)"]
        Proc["ProcessManager Local Subprocess (Scrubbed Env)"]
        DockerTarget["Ephemeral Docker Sandbox (Planned)"]
    end

    UserInput --> CORS
    CORS --> PreGuard
    PreGuard --> Orch
    Orch --> ToolGate
    ToolGate --> OutGuard
    OutGuard --> Repos
    ToolGate -->|"Scrubbed Env"| Proc
    Proc -.->|"Target Isolation"| DockerTarget
    Orch <--> DB
    Repos --> HighRisk
    HighRisk -->|"HTTPS Only + Zero Secrets"| ExternalRemotes
```

**Source Verification References**:

- Guardrails: `src/application/guardrails/pre_llm_guardrail.py`, `tool_gate.py`, `limits.py`, `output_guardrail.py`, `high_risk_guard.py`
- API & Runtime: `src/api/main.py`, `src/infrastructure/execution/process_manager.py`

## 4. Threat Model (`THR-001` to `THR-008`)

| Threat ID | Threat Scenario | Risk Level | Mitigating Controls | Residual Risk / Status |
| :---: | :--- | :---: | :--- | :--- |
| `THR-001` | **Direct & Indirect Prompt Injection** (via chat or uploaded SRS) | Critical | `SEC-001` (`pre_llm_guardrail.py` regex + jailbreak patterns), `SEC-004` (schema/safety output checks) | Low-Medium (`Implemented`) |
| `THR-002` | **Malicious / Destructive Generated Code** (reverse shells, `rm -rf`, ransomware) | Critical | `SEC-001` (`malicious_request_patterns`), `SEC-002` (blocked executable extensions), `SEC-004` (`validate_generated_files`) | Medium until Docker sandbox (`SEC-009`) |
| `THR-003` | **Host Sandbox Escape / Resource Exhaustion** | Critical | `SEC-002` (`scrub_subprocess_env`), `SEC-003` (timeout limits) | **High in POC** — host `subprocess.Popen` lacks OS/container isolation (`SEC-009` = `Partial`) |
| `THR-004` | **Secret & API Key Exfiltration** (via Git push, file viewer, child env, or LLM errors) | Critical | `SEC-002`, `SEC-004`, `SEC-005` (`scan_repo_for_secret_leaks`, `.git`/`.env` read block), `LiteLLMAdapter._redact_secrets` | Low (`Implemented`) |
| `THR-005` | **Path Traversal Outside Project Workspace** | High | `SEC-002` (`validate_workspace_path` `is_relative_to`), `SEC-005` (`validate_sensitive_file_access`) | Low (`Implemented`) |
| `THR-006` | **SSRF via Git Remote Push** (targeting `localhost`, `169.254.*`, private IPs) | High | `SEC-005` (`validate_git_remote_url` HTTPS-only + private/loopback IP block) | Low (`Implemented`) |
| `THR-007` | **Runaway Token / Cost Exhaustion Loop** | High | `SEC-003` (`ExecutionLimitsGuard` token/cost/recursion/timeout caps), `SEC-006` (80% drift alert), 2-cycle QA cap | Low (`Implemented`) |
| `THR-008` | **Unauthorized Multi-User API Access** | High | CORS origin restriction only (`src/api/main.py`) | **High if network-exposed** — `SEC-010` (`Not Implemented` in local POC) |

## 5. Deterministic SAST & Agent 5 OWASP Posture

Agent 5 (`src/application/agents/security_reviewer.py`) runs a zero-token **Deterministic SAST Engine** (`src/application/agents/deterministic_sast.py`) prior to LLM review across both `channel-app/` and `mock-vendor-api/`:

- **Detected CWE Categories**: `CWE-798` (hardcoded secrets/`.env`), `CWE-89` (SQL injection), `CWE-78` (command injection), `CWE-94` (code injection), `CWE-79` (XSS), `CWE-502` (insecure deserialization), `CWE-295` (TLS bypass), `CWE-327` (weak hashes), `CWE-942` (wildcard CORS + credentials), `CWE-489` (`DEBUG=True`), `CWE-693` (missing security headers).
- **Grounding & Scoring**: Deterministic findings are preserved even if the LLM omits them (`merge_security_findings`), LLM findings are grounded against real repository files (`validate_and_ground_security_audit`), and a 0–100 **Security Score** plus OWASP Top 10 posture matrix is computed (`compute_security_posture`).

## 6. Related Documents

- [05_MULTI_AGENT_ARCHITECTURE_AND_ORCHESTRATION.md](./05_MULTI_AGENT_ARCHITECTURE_AND_ORCHESTRATION.md) — Approval gates and retry limits inside LangGraph
- [11_SOFTWARE_TEST_PLAN_AND_TEST_CASES.md](./11_SOFTWARE_TEST_PLAN_AND_TEST_CASES.md) — 6-layer Red-Team guardrail test suite (`tests/unit/test_guardrails_redteam.py`) *(Pending)*
- `.agents/rules/security.md` — Platform security governance rule
