# Software Requirements Specification (SRS) — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-SRS-002` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Independent-Agents` @ `f52a594` |
| **Last Updated** | `2026-12-11` |
| **Audience** | Software Architects, Backend/Frontend Engineers, QA Engineers, Security Auditors |

## 1. Purpose & Scope

This Software Requirements Specification defines the as-built **Functional Requirements (`FR-*`)**, **Non-Functional Requirements (`NFR-*`)**, external interface contracts, and system constraints for the **Autonomous AI Software Engineer (AAISE)** platform.

Where legacy design documents (`docs/REQUIREMENTS.md`, `docs/PROJECT_OVERVIEW.md`) differ from the current repository implementation, this SRS documents the actual codebase state and explicitly highlights the variance.

## 2. System Context & Technology Baseline

| Layer | As-Built Technology | Evidence |
| :--- | :--- | :--- |
| **Backend API** | Python 3.11+, FastAPI, Pydantic v2 (`API_VERSION = 0.1.0`) | `src/api/main.py`, `src/infrastructure/config.py` |
| **Orchestration** | LangGraph state graph + durable SQLite/SQLAlchemy checkpointer | `src/infrastructure/orchestration/graph_builder.py`, `src/infrastructure/orchestration/checkpointer.py` |
| **LLM Gateway** | LiteLLM + native Ollama adapter, JSON-driven provider config | `src/infrastructure/llm/litellm_adapter.py`, `src/infrastructure/llm/ollama_adapter.py`, `config/llm_config.json` |
| **Frontend UI** | Next.js `16.4.6` (App Router), React `19.3.0`, TypeScript 5, Tailwind CSS 4, Lucide React | `frontend/package.json` |
| **Database (POC)** | SQLite (`sqlite:///./data/aaise.db`), SQLAlchemy 2.x, Alembic | `src/infrastructure/db/session.py`, `src/infrastructure/db/models.py`, `alembic/` |
| **Version Control** | Local Git repositories per project (`channel-app`, optional `mock-vendor-api`) | `src/infrastructure/git/git_service.py` |
| **Process Runtime (POC)** | Local subprocess manager (`subprocess.Popen`) with dynamic port allocation | `src/infrastructure/execution/process_manager.py` |

> **Variance Note vs. Legacy Docs**:
>
> 1. `AGENTS.md` and `docs/PROJECT_OVERVIEW.md` mention `Recharts`, but `Recharts` is not installed in `frontend/package.json`.
> 2. `docs/REQUIREMENTS.md` specifies SQL Server (`AI_SoftwareEngineer`) and Docker container sandboxing; the current POC runs on SQLite (`./data/aaise.db`) and local `subprocess.Popen` via `ProcessManager`, with PostgreSQL/SQL Server and Docker sandboxing tracked as enterprise targets.

## 3. Functional Requirements (`FR-001` to `FR-012`)

### 3.1 Project Lifecycle, Chat & Workspace Management

| ID | Requirement | Parent BR | Status | Source Evidence |
| :--- | :--- | :---: | :---: | :--- |
| `FR-001` | **Project CRUD & Workspace Provisioning**: Create, list, retrieve, update, and delete projects with human-readable workspace directories (`workspace/<Slug>_<short_id>`) and backward compatibility for legacy UUID directories. | `BR-001` | `Implemented` | `src/api/routes/projects.py`, `src/domain/workspace_utils.py` |
| `FR-002` | **File Viewing, ZIP Import & Codebase Export**: Serve project files securely (with sensitive-path blocking), import existing ZIP codebases into a project workspace, and export full project repositories as downloadable ZIP archives. | `BR-001` | `Implemented` | `src/api/routes/projects.py`, `src/application/guardrails/high_risk_guard.py` |
| `FR-003` | **Conversational Chat & Intent Routing**: Accept natural-language requirements, classify user intent (greeting, Q&A, clarification, pipeline run, modular agent trigger, approval/resume), and persist conversation history across sessions. | `BR-001` | `Implemented` | `src/application/routing/intent_classifier.py`, `src/application/chat/chat_service.py`, `src/api/routes/workflow.py` |

### 3.2 Configurable Multi-Agent Topology & Orchestration

| ID | Requirement | Parent BR | Status | Source Evidence |
| :--- | :--- | :---: | :---: | :--- |
| `FR-004` | **Per-Project Agent Configuration**: Allow enabling/disabling optional agents (Agent 2 Mock Dev, Agent 4 QA, Agent 5 Security) and selecting per-agent LLM provider/model overrides while keeping Agent 1 and Agent 3 mandatory. | `BR-003`, `BR-008` | `Implemented` | `src/api/routes/projects.py`, `src/infrastructure/db/models.py`, `frontend/components/AgentConfigModal.tsx` |
| `FR-005` | **Unified Pipeline & Modular Agent Execution**: Support both end-to-end LangGraph pipeline execution and targeted individual agent execution from the chat workspace, streaming live events via SSE. | `BR-003` | `Implemented` | `src/infrastructure/orchestration/graph_builder.py`, `src/application/orchestration/orchestrator_service.py`, `src/api/routes/workflow.py` |

### 3.3 Specialized Agent Capabilities

| ID | Requirement | Parent BR | Status | Source Evidence |
| :--- | :--- | :---: | :---: | :--- |
| `FR-006` | **Specification & Defect Analysis (Agent 1)**: Ingest requirements, clarify target framework when ambiguous, generate `docs/TECHNICAL_DESIGN.md` and test specifications (e.g., `docs/XUNIT_TEST_SPEC.md` / pytest specs), self-audit spec alignment, and translate QA/Security findings into remediation instructions. | `BR-002` | `Implemented` | `src/application/agents/doc_reviewer.py`, `src/application/prompt_engine/vault.py`, `frontend/components/chat/ClarificationCard.tsx` |
| `FR-007` | **Mock Vendor API Generation (Agent 2 — Optional)**: When enabled, initialize `mock-vendor-api`, generate deterministic mock endpoints for external vendor contracts, and commit changes. When disabled, bypass mock provisioning completely. | `BR-003`, `BR-004` | `Implemented` | `src/application/agents/mock_developer.py`, `src/infrastructure/git/git_service.py` |
| `FR-008` | **Channel Application Implementation (Agent 3 — Mandatory)**: Initialize `channel-app`, generate multi-file application code adhering to the approved TDD across supported stacks (Python/FastAPI, C#/.NET Core, TypeScript/Next.js), run developer builds/tests, and commit changes. | `BR-004` | `Implemented` | `src/application/agents/main_coder.py`, `src/infrastructure/git/git_service.py` |
| `FR-009` | **Independent Black-Box QA & Remediation Loop (Agent 4 — Optional)**: When enabled, execute automated black-box HTTP tests against running application endpoints without source code access, record structured test results, and route failures to remediation up to the configured retry limit. When disabled, record QA explicitly as `SKIPPED` (never `PASSED`). | `BR-005` | `Implemented` | `src/application/agents/qa_engineer.py`, `src/infrastructure/orchestration/graph_builder.py`, `frontend/components/panes/TestResultsTable.tsx` |
| `FR-010` | **Read-Only Security Auditing (Agent 5 — Optional)**: When enabled, run deterministic SAST pattern scanning (`deterministic_sast.py`) combined with LLM security review (`security_reviewer.py`) in strictly read-only mode to detect OWASP/CWE vulnerabilities and report severity/remediation advice. | `BR-006` | `Implemented` | `src/application/agents/security_reviewer.py`, `src/application/agents/deterministic_sast.py`, `frontend/components/panes/SecurityReportTable.tsx` |

### 3.4 Governance, Guardrails & Telemetry

| ID | Requirement | Parent BR | Status | Source Evidence |
| :--- | :--- | :---: | :---: | :--- |
| `FR-011` | **Human-in-the-Loop Approval Gates**: Pause workflow execution at approval checkpoints (e.g., specification review), persist pending approval state, and resume or route change requests upon explicit human action (`Approve & Continue` / `Request Changes`). | `BR-007` | `Implemented` | `src/infrastructure/orchestration/approval_engine.py`, `src/api/routes/workflow.py`, `frontend/components/chat/ApprovalCard.tsx` |
| `FR-012` | **Pre-/Post-LLM Guardrails, Budget Enforcement & Telemetry**: Enforce pre-LLM jailbreak/malicious/PII/domain filters (`config/guardrails_config.json`), post-LLM secret redaction, per-project token/cost caps (`limits.py`), and expose usage/cost/drift analytics via API and UI modals. | `BR-008`, `BR-009` | `Implemented` | `src/application/guardrails/`, `src/api/routes/analytics.py`, `src/infrastructure/llm/token_tracker.py`, `frontend/components/AnalyticsDashboardModal.tsx` |

## 4. Non-Functional Requirements (`NFR-001` to `NFR-008`)

| ID | Category | Requirement | Status | Source Evidence & Notes |
| :--- | :--- | :--- | :---: | :--- |
| `NFR-001` | **Execution Sandboxing** | Generated builds, mock servers, and test targets should run in isolated Docker containers with CPU/memory/network quotas. | `Partial` | Current POC executes apps via host `subprocess.Popen` (`src/infrastructure/execution/process_manager.py`). Full Docker sandbox isolation is `Planned`. |
| `NFR-002` | **Secrets & Path Security** | No plain-text provider API keys in database tables or Git commits; block traversal/sensitive file access (`.env`, `.git`, private keys). | `Implemented` | `src/infrastructure/config.py` (env-based keys), `src/application/guardrails/high_risk_guard.py`, `src/application/guardrails/output_guardrail.py` |
| `NFR-003` | **Authentication & RBAC** | Protect API endpoints with enterprise authentication (JWT/OAuth2) and role-based permissions. | `Not Implemented` | `src/api/main.py` has CORS middleware only; no auth middleware in POC. |
| `NFR-004` | **Real-Time Responsiveness** | Stream agent progress, reasoning updates, and approval prompts to the web UI in real time via SSE. | `Implemented` | `src/api/routes/workflow.py`, `frontend/components/chat/ChatPanel.tsx`, `frontend/lib/api.ts` |
| `NFR-005` | **Durability & Crash Recovery** | Persist projects, conversations, workflow runs, checkpoints, approvals, LLM invocations, and token usage durably to relational storage. | `Implemented` | `src/infrastructure/db/models.py`, `src/infrastructure/orchestration/checkpointer.py` |
| `NFR-006` | **Database Portability** | Support SQLite for local POC while preserving SQLAlchemy 2.x / Alembic compatibility for PostgreSQL and SQL Server enterprise deployments. | `Partial` | `src/infrastructure/db/session.py` guards SQLite `PRAGMA`s via `is_sqlite`; full PostgreSQL migration verification is `Planned`. |
| `NFR-007` | **Runaway Loop Protection** | Enforce configurable workflow timeout, graph recursion limits, and per-project token/cost ceilings (`AAISE_MAX_PROJECT_TOKENS`, `AAISE_MAX_PROJECT_COST_USD`, `AAISE_GRAPH_RECURSION_LIMIT`, `AAISE_WORKFLOW_TIMEOUT_SECONDS`). | `Implemented` | `src/application/guardrails/limits.py` |
| `NFR-008` | **Clean Modular Architecture** | Organize backend into Domain, Ports, Application, Infrastructure, and API layers with Pydantic v2 schemas and strict type hints. | `Implemented` | `src/domain/`, `src/ports/`, `src/application/`, `src/infrastructure/`, `src/api/` |

## 5. External Interface Requirements

### 5.1 User Interface

- Web application served on port `8080` (`frontend/package.json`: `next dev -p 8080`) with three-pane IDE-style layout: Project Sidebar (`frontend/components/sidebar/ProjectSidebar.tsx`), Conversational Chat & Activity Stream (`frontend/components/chat/ChatPanel.tsx`), and Right Inspector (`Artifacts`, `Code Diff`, `Test Results`, `Security`, `Telemetry` in `frontend/components/panes/`).

### 5.2 Backend REST & Streaming API

- FastAPI service mounted under `/api/v1` (`src/api/main.py`) exposing four router groups:
  - `health`: `src/api/routes/health.py`
  - `projects`: `src/api/routes/projects.py`
  - `workflow`: `src/api/routes/workflow.py`
  - `analytics`: `src/api/routes/analytics.py`
- CORS origins configured in `src/infrastructure/config.py` (`localhost:3000`, `127.0.0.1:3000`, `localhost:8080`, `127.0.0.1:8080`).

### 5.3 External Services & Tool Integrations

- **Cloud LLM APIs**: Google Gemini, Groq, OpenRouter, OpenAI, Anthropic, DeepSeek, and Custom OpenAI-compatible endpoints via LiteLLM (`src/infrastructure/llm/litellm_adapter.py`).
- **Local LLM Runtime**: Ollama HTTP API at `OLLAMA_BASE_URL` (`src/infrastructure/llm/ollama_adapter.py`).
- **Git CLI**: Local Git subprocess operations (`src/infrastructure/git/git_service.py`).

## 6. Requirements Traceability Summary (`BR` -> `FR` / `NFR`)

| Business Req | Mapped Functional & Non-Functional Requirements | Implementation Coverage |
| :--- | :--- | :--- |
| `BR-001` | `FR-001`, `FR-002`, `FR-003`, `NFR-004` | `Implemented` |
| `BR-002` | `FR-006` | `Implemented` |
| `BR-003` | `FR-004`, `FR-005`, `FR-007` | `Implemented` |
| `BR-004` | `FR-007`, `FR-008` | `Implemented` |
| `BR-005` | `FR-009` | `Implemented` |
| `BR-006` | `FR-010` | `Implemented` |
| `BR-007` | `FR-011`, `NFR-005` | `Implemented` |
| `BR-008` | `FR-004`, `FR-012` | `Implemented` |
| `BR-009` | `FR-012`, `NFR-002`, `NFR-007` | `Implemented` |
| `BR-010` | `NFR-001`, `NFR-003`, `NFR-006` | `Partial` / `Planned` |

*(Detailed `FR`/`NFR` -> `TC-*` test case traceability will be completed in `11_SOFTWARE_TEST_PLAN_AND_TEST_CASES.md`.)*

## 7. Related Documents

- [README.md](./README.md) — Suite index and status conventions
- [01_BRD.md](./01_BRD.md) — Business objectives, scope, and business requirements
- `docs/REQUIREMENTS.md` — Legacy baseline requirements specification
