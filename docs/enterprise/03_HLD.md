# High-Level Design (HLD) — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-HLD-003` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Independent-Agents` @ `f52a594` |
| **Last Updated** | `2026-12-11` |
| **Audience** | Enterprise Architects, Tech Leads, Platform Engineers, Security Reviewers |

## 1. Architectural Vision & Style

The **Autonomous AI Software Engineer (AAISE)** is implemented as a **Modular Monolith** following **Clean / Hexagonal Architecture (Ports and Adapters)** (`src/domain/`, `src/ports/`, `src/application/`, `src/infrastructure/`, `src/api/`), paired with a decoupled **Next.js App Router** web client (`frontend/`).

Key architectural tenets:

1. **Deterministic Orchestration**: The central LangGraph state machine (`src/infrastructure/orchestration/graph_builder.py`) controls transitions, retries, and approval pauses deterministically; it is **not** an LLM agent.
2. **Dynamic Configurable Topology**: Agents 1 and 3 are mandatory; Agents 2, 4, and 5 are toggled per project (`ProjectAgentConfigORM`) and dynamically routed via conditional graph edges.
3. **Defense-in-Depth Guardrails**: Six guardrail layers wrap user prompts, tool access, token/cost caps, generated code outputs, high-risk Git/file operations, and drift monitoring (`src/application/guardrails/`).
4. **Dual-Repository Isolation**: Generated projects keep `mock-vendor-api` and `channel-app` in separate local Git repositories (`src/infrastructure/git/git_service.py`).

## 2. System Architecture Diagram

*Diagram Scope: **As-Built** (`Independent-Agents @ f52a594`), with planned enterprise target components explicitly labeled `(Planned)`.*

```mermaid
flowchart TD
    subgraph Client["Presentation Layer (Next.js 16 / React 19 - Port 8080)"]
        UI["IDE Chat & Inspector UI (frontend/app/page.tsx)"]
        SSEClient["SSE Event Stream & REST Client (frontend/lib/api.ts)"]
        UI --> SSEClient
    end

    subgraph API["API Adapter Layer (FastAPI /api/v1 - src/api/main.py)"]
        ProjectsAPI["Projects Router (projects.py)"]
        WorkflowAPI["Workflow & SSE Router (workflow.py)"]
        AnalyticsAPI["Analytics & Telemetry Router (analytics.py)"]
        HealthAPI["Health Router (health.py)"]
    end

    subgraph App["Application & Orchestration Layer (src/application)"]
        Intent["Intent Classifier (intent_classifier.py)"]
        Guardrails["6-Layer Guardrails (pre_llm, tool_gate, limits, output, high_risk)"]
        Orch["OrchestratorService (orchestrator_service.py)"]
        Agents["5 Specialized Agents (doc, mock, coder, qa, security)"]
        Prompts["Prompt Vault (prompt_engine/vault.py)"]
    end

    subgraph Infra["Infrastructure Adapters (src/infrastructure)"]
        LangGraph["LangGraph Builder & Checkpointer (graph_builder.py)"]
        Approval["Approval Engine (approval_engine.py)"]
        LLM["LLM Gateway (LiteLLM + Ollama + Resolver + TokenTracker)"]
        Git["Git Service (git_service.py)"]
        ProcMgr["ProcessManager Subprocess Runtime (process_manager.py)"]
        DockerPlanned["Docker Sandbox Runtime (Planned)"]
    end

    subgraph Storage["Persistence & External Services"]
        SQLite["SQLite POC DB (./data/aaise.db)"]
        EnterpriseDB["PostgreSQL / SQL Server (Planned)"]
        Workspace["Project Workspaces (workspace/{Slug}_{id})"]
        CloudLLMs["Cloud LLMs (Gemini, Groq, OpenRouter, OpenAI, Anthropic, DeepSeek)"]
        LocalOllama["Local Ollama (http://localhost:11434)"]
    end

    SSEClient -->|"HTTP REST & SSE"| API
    WorkflowAPI --> Intent
    WorkflowAPI --> Guardrails
    WorkflowAPI --> Orch
    ProjectsAPI --> Git
    ProjectsAPI --> Guardrails
    ProjectsAPI --> SQLite
    AnalyticsAPI --> SQLite
    HealthAPI --> SQLite

    Orch --> LangGraph
    Orch --> Approval
    Orch --> Agents
    Agents --> Prompts
    Agents --> Guardrails
    Agents --> LLM
    Agents --> Git
    Agents --> ProcMgr

    LangGraph --> SQLite
    Approval --> SQLite
    LLM --> CloudLLMs
    LLM --> LocalOllama
    LLM --> SQLite
    Git --> Workspace
    ProcMgr --> Workspace
    SQLite -.->|"Enterprise Migration Target"| EnterpriseDB
    ProcMgr -.->|"Enterprise Isolation Target"| DockerPlanned
```

**Source Verification References**:

- Presentation: `frontend/app/page.tsx`, `frontend/lib/api.ts`
- API Layer: `src/api/main.py`, `src/api/routes/projects.py`, `src/api/routes/workflow.py`, `src/api/routes/analytics.py`, `src/api/routes/health.py`
- Application Layer: `src/application/routing/intent_classifier.py`, `src/application/guardrails/`, `src/application/orchestration/orchestrator_service.py`, `src/application/agents/`, `src/application/prompt_engine/vault.py`
- Infrastructure Layer: `src/infrastructure/orchestration/graph_builder.py`, `src/infrastructure/orchestration/checkpointer.py`, `src/infrastructure/orchestration/approval_engine.py`, `src/infrastructure/llm/`, `src/infrastructure/git/git_service.py`, `src/infrastructure/execution/process_manager.py`, `src/infrastructure/db/session.py`

## 3. Data Flow Diagram (DFD — Level 1)

*Diagram Scope: **As-Built** (`Independent-Agents @ f52a594`). Shows how user requirements, artifacts, test requests, and telemetry flow across processes and data stores.*

```mermaid
flowchart LR
    User["End User / Engineer"]
    LLMs["External / Local LLM Providers"]

    P1["P1: Pre-LLM Guardrail & Intent Router"]
    P2["P2: LangGraph Orchestrator & Approval Engine"]
    P3["P3: Agent 1 Spec & Self-Audit"]
    P4["P4: Agents 2 & 3 Code Synthesis"]
    P5["P5: Agent 4 Black-Box QA & Agent 5 SAST"]
    P6["P6: Telemetry & Analytics Aggregator"]

    D1[("D1: SQLite DB (aaise.db)")]
    D2[("D2: Workspace Git Repos (docs, mock-vendor-api, channel-app)")]
    D3[("D3: Running Local App Processes")]

    User -->|"Prompt / SRS / Approval Decision"| P1
    P1 -->|"Validated Request"| P2
    P1 -->|"Blocked Event Log"| D1
    P2 <-->|"Checkpoints & Approvals"| D1
    P2 -->|"SSE Progress Events"| User

    P2 -->|"Requirements"| P3
    P3 <-->|"Spec Generation Prompts"| LLMs
    P3 -->|"TECHNICAL_DESIGN.md & TEST_SPEC.md"| D2
    P3 -->|"Spec Ready for Gate"| P2

    P2 -->|"Approved TDD"| P4
    P4 <-->|"Code Generation Prompts"| LLMs
    P4 -->|"Validated Source Files & Commits"| D2
    P4 -->|"Start Services"| D3

    P2 -->|"Test Spec & Repo Paths"| P5
    P5 -->|"HTTP Contract Requests (No Source Access)"| D3
    P5 -->|"Read-Only AST / SAST Scan"| D2
    P5 <-->|"Security Review Prompts"| LLMs
    P5 -->|"Test Results & Findings"| D1
    P5 -->|"Defects for Remediation"| P2

    P3 & P4 & P5 -->|"Token & Latency Records"| D1
    D1 --> P6
    P6 -->|"Cost, Drift & Alert Metrics"| User
```

**Source Verification References**:

- `P1`: `src/application/guardrails/pre_llm_guardrail.py`, `src/application/routing/intent_classifier.py`
- `P2`: `src/application/orchestration/orchestrator_service.py`, `src/infrastructure/orchestration/graph_builder.py`, `src/infrastructure/orchestration/approval_engine.py`
- `P3`: `src/application/agents/doc_reviewer.py`
- `P4`: `src/application/agents/mock_developer.py`, `src/application/agents/main_coder.py`, `src/infrastructure/execution/process_manager.py`
- `P5`: `src/application/agents/qa_engineer.py`, `src/application/agents/deterministic_sast.py`, `src/application/agents/security_reviewer.py`
- `P6`: `src/infrastructure/llm/token_tracker.py`, `src/api/routes/analytics.py`

## 4. Layer Responsibilities & Boundary Rules

| Layer | Directory | Responsibility | As-Built Compliance Status |
| :--- | :--- | :--- | :---: |
| **Domain Core** | `src/domain/` | Enums, exceptions, domain models, `WorkflowState`, text/workspace utilities, `BaseAgent` | `Partial` *(see LLD note: `agent_base.py` imports SQLAlchemy `Session` and LLM infrastructure directly)* |
| **Ports** | `src/ports/` | Runtime-checkable Python `Protocol` contracts (`IAgent`, `ILLMGateway`, `IGitService`) | `Implemented` |
| **Application** | `src/application/` | Five agents, deterministic SAST, 6-layer guardrails, intent routing, prompt vault, `OrchestratorService` | `Implemented` |
| **Infrastructure** | `src/infrastructure/` | SQLAlchemy 2.x models/session, LangGraph graph/checkpointer/approvals, LiteLLM/Ollama adapters, Git CLI, `ProcessManager` | `Implemented` |
| **API Adapters** | `src/api/` | FastAPI app factory, CORS middleware, `/api/v1` REST and SSE routers | `Implemented` |
| **Frontend** | `frontend/` | Next.js App Router 3-pane IDE UI, SSE streaming client, configuration & analytics modals | `Implemented` |

## 5. Architecture Decision Records Summary (`ADR-001` to `ADR-008`)

Decisions are originally recorded in `docs/DECISIONS.md`. The table below reconciles each ADR with its **as-built** status in the current codebase:

| ADR ID | Decision Summary | Original Status | As-Built Status | Variance / Implementation Note |
| :--- | :--- | :---: | :---: | :--- |
| `ADR-001` | Modular Monolith with Clean / Hexagonal Architecture | Accepted | `Implemented` | `src/domain/`, `src/ports/`, `src/application/`, `src/infrastructure/`, `src/api/` |
| `ADR-002` | Dual-Repository Model (`mock-vendor-api` + `channel-app`) | Accepted | `Implemented` | Enforced in `src/infrastructure/git/git_service.py` with `GitReleaseManifestORM` |
| `ADR-003` | Strict Black-Box QA Isolation for Agent 4 | Accepted | `Implemented` | Enforced via `ToolGatePolicy` (`src/application/guardrails/tool_gate.py`) and HTTP-only execution in `qa_engineer.py` |
| `ADR-004` | Durable LangGraph Checkpointing via Relational DB | Accepted | `Implemented` | Implemented on SQLite (`WorkflowCheckpointORM` in `checkpointer.py`), portable to SQL Server/PostgreSQL |
| `ADR-005` | Sandboxed Code Execution via Docker | Accepted | `Planned` | Dropped for local POC (`docs/PROGRESS.md` Phase 3); replaced by host `ProcessManager` (`process_manager.py`). Re-introducing Docker sandboxing is a target enterprise control. |
| `ADR-006` | Dedicated Per-Agent LLM Model Selection | Accepted | `Implemented` | Configured via `config/llm_config.json` and per-project overrides in `ProjectAgentConfigORM` |
| `ADR-007` | Dynamic Multi-Agent Orchestration & Configurability | Accepted | `Implemented` | Conditional routing in `graph_builder.py` with honest `SKIPPED` / `NOT_SCANNED` reporting |
| `ADR-008` | SQLite for POC Persistence | Accepted | `Implemented` | `sqlite:///./data/aaise.db` with WAL mode & `PRAGMA foreign_keys=ON` (`session.py`) |

## 6. Related Documents

- [02_SRS.md](./02_SRS.md) — Requirements baseline mapped to these architectural layers
- [04_LLD_TDD.md](./04_LLD_TDD.md) — Detailed module contracts, class diagrams, and execution sequence
- [05_MULTI_AGENT_ARCHITECTURE_AND_ORCHESTRATION.md](./05_MULTI_AGENT_ARCHITECTURE_AND_ORCHESTRATION.md) — LangGraph node topology and retry mechanics *(Pending)*
- `docs/DECISIONS.md` — Full original ADR prose
