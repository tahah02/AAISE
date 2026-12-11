# Low-Level & Technical Design (LLD / TDD) — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-LLD-004` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Independent-Agents` @ `f52a594` |
| **Last Updated** | `2026-12-11` |
| **Audience** | Backend Engineers, Frontend Engineers, Architects, Code Reviewers |

## 1. Purpose

This document specifies the internal module contracts, Python `Protocol` ports, domain entities, `WorkflowState` schema, execution sequence, frontend component hierarchy, and verified technical debt of the **AAISE** platform.

## 2. End-to-End Execution Sequence Diagram

*Diagram Scope: **As-Built** (`Independent-Agents @ f52a594`). Traces a standard Unified Pipeline run from user prompt through specification approval, coding, QA, and security audit.*

```mermaid
sequenceDiagram
    actor User as Engineer (Browser UI)
    participant API as FastAPI Workflow Router
    participant Guard as PreLLMGuardrail & IntentClassifier
    participant Orch as OrchestratorService / LangGraph
    participant A1 as Agent 1 (DocReviewer)
    participant A3 as Agent 3 (MainCoder)
    participant A4 as Agent 4 (QAEngineer)
    participant A5 as Agent 5 (SecurityReviewer)
    participant LLM as ILLMGateway (LiteLLM / Ollama)
    participant DB as SQLite DB (aaise.db)

    User->>API: POST /api/v1/workflow/chat (requirement)
    API->>Guard: inspect_user_prompt() & classify_intent()
    alt Guardrail Blocked
        Guard-->>API: GuardrailResult(allowed=False)
        API->>DB: Log blocked event
        API-->>User: SSE guardrail block response
    else Allowed Build Intent
        API->>Orch: run_workflow(project_id, requirement)
        Orch->>DB: Create WorkflowRunORM & Checkpoint
        Orch->>A1: execute(AgentContext, requirement)
        A1->>LLM: complete(LLMRequest) [via BaseAgent.execute_llm]
        LLM-->>A1: TDD + Test Spec + Self-Audit JSON
        A1->>DB: TokenTrackerService.record_invocation()
        A1-->>Orch: AgentResult(TECHNICAL_DESIGN.md, TEST_SPEC.md)
        Orch->>DB: Create HumanApprovalORM (PENDING)
        Orch-->>User: SSE Spec Summary + ApprovalCard (PAUSED)

        User->>API: POST /api/v1/workflow/approve (APPROVED)
        API->>Orch: resume_workflow(workflow_run_id)
        Orch->>A3: execute(AgentContext, approved TDD)
        A3->>LLM: complete(LLMRequest)
        LLM-->>A3: Multi-file application code
        A3-->>Orch: AgentResult(build_success, commit_hash)

        opt Agent 4 Enabled
            Orch->>A4: execute(AgentContext, test_spec, live_url)
            A4-->>Orch: AgentResult(qa_status, passed/failed, defects)
        end

        opt Agent 5 Enabled
            Orch->>A5: execute(AgentContext, repo_paths)
            A5->>LLM: complete(LLMRequest) [after deterministic SAST]
            LLM-->>A5: Grounded CWE/OWASP findings
            A5-->>Orch: AgentResult(security_score, findings)
        end

        Orch->>DB: Persist final state & GitReleaseManifestORM
        Orch-->>User: SSE Workflow Completed
    end
```

**Source Verification References**:

- API & SSE: `src/api/routes/workflow.py`
- Guardrails & Routing: `src/application/guardrails/pre_llm_guardrail.py`, `src/application/routing/intent_classifier.py`
- Orchestration: `src/application/orchestration/orchestrator_service.py`, `src/infrastructure/orchestration/graph_builder.py`, `src/infrastructure/orchestration/approval_engine.py`
- Agents & Base Lifecycle: `src/domain/agent_base.py`, `src/application/agents/doc_reviewer.py`, `src/application/agents/main_coder.py`, `src/application/agents/qa_engineer.py`, `src/application/agents/security_reviewer.py`

## 3. Core Port Contracts (`src/ports/`)

All external boundaries are typed as `@runtime_checkable` Python `Protocol` classes with Pydantic v2 DTOs:

### 3.1 `IAgent` (`src/ports/agent.py`)

| Type / Method | Signature / Fields | Purpose |
| :--- | :--- | :--- |
| `AgentContext` | `project_id: UUID`, `task_id: UUID`, `agent_execution_id: UUID`, `workspace_path: str`, `target_framework: str = "fastapi"`, `additional_metadata: dict[str, Any]` | Immutable execution envelope passed into each agent |
| `AgentResult` | `success: bool`, `summary: str`, `artifacts_created: list[str]`, `metadata: dict[str, Any]`, `error_message: str \| None` | Standardized agent execution return payload |
| `IAgent.execute` | `async def execute(self, context: AgentContext, input_text: str) -> AgentResult` | Contract implemented by all 5 agents via `BaseAgent` |

### 3.2 `ILLMGateway` (`src/ports/llm_gateway.py`)

| Type / Method | Key Fields / Signature | Purpose |
| :--- | :--- | :--- |
| `LLMRequest` | `provider`, `model`, `messages`, `tools`, `response_schema`, `temperature=0.2`, `max_tokens`, `timeout_seconds=60.0`, `max_retries=2`, `fallback_provider`, `fallback_model` | Provider-agnostic completion request |
| `LLMResponse` | `provider`, `model`, `content`, `tool_calls`, `usage: TokenUsage`, `latency_ms`, `finish_reason` | Normalized completion output with cost/token metadata |
| `ILLMGateway.complete` | `async def complete(self, request: LLMRequest) -> LLMResponse` | Implemented by `LiteLLMAdapter` and `OllamaAdapter` |
| `ILLMGateway.list_models` | `async def list_models(self, provider: LLMProvider) -> list[str]` | Discovers available models per provider |

### 3.3 `IGitService` (`src/ports/git_service.py`)

Defines local Git lifecycle operations per `(project_id, repo_type)`:

- `initialize_repository`, `get_repository_path`
- `create_branch`, `checkout_branch`, `merge_branch`
- `commit_changes`, `get_current_commit_hash`
- `create_release_manifest`, `push_to_remote`

Implemented concretely by `LocalGitService` in `src/infrastructure/git/git_service.py`.

## 4. Domain Layer Design (`src/domain/`)

### 4.1 `BaseAgent` Execution Pipeline (`src/domain/agent_base.py`)

Every concrete agent inherits from `BaseAgent(ABC, IAgent)` and routes LLM calls through `execute_llm(...)`, which enforces a deterministic 5-step sequence:

1. **Provider Resolution**: Calls `self.resolver.resolve_agent_config(session, project_id, agent)` (`src/infrastructure/llm/provider_resolver.py`).
2. **Budget Enforcement**: Calls `ExecutionLimitsGuard.check_token_budget(self.db, context.project_id)` (`src/application/guardrails/limits.py`).
3. **Least-Privilege Tool Filtering**: Calls `ToolGatePolicy.filter_allowed_tools(self.agent_type, tools)` (`src/application/guardrails/tool_gate.py`).
4. **Gateway Completion**: Invokes `await adapter.complete(LLMRequest(...))` with primary + fallback provider/model.
5. **Telemetry Persistence**: Records tokens, cost, and latency via `TokenTrackerService.record_invocation(...)` (`src/infrastructure/llm/token_tracker.py`).

### 4.2 `WorkflowState` Schema (`src/domain/workflow_state.py`)

`WorkflowState(TypedDict, total=False)` is the shared state object passed across LangGraph nodes and serialized into `WorkflowCheckpointORM`:

| Field Group | Key Fields |
| :--- | :--- |
| **Identifiers** | `project_id`, `workflow_run_id`, `workspace_path`, `target_framework`, `user_requirement` |
| **Dynamic Topology** | `enabled_agents: dict[str, bool]`, `requires_mock_vendor: bool`, `solo_agent: str \| None` |
| **Artifacts & Git** | `tdd_path`, `xunit_spec_path`, `channel_repo_path`, `mock_repo_path`, `channel_commit_hash`, `mock_commit_hash`, `release_tag` |
| **QA & Defects** | `qa_status` (`PASSED`/`FAILED`/`SKIPPED`), `qa_passed_count`, `qa_failed_count`, `active_defects`, `defect_remediation_count` |
| **Security** | `security_status` (`PASSED`/`FAILED`/`NOT_SCANNED`), `security_findings_count` |
| **HITL Approvals** | `spec_approved`, `mock_approved`, `code_approved`, `qa_approved`, `security_approved`, `release_approved` (+ `*_comments`) |
| **Execution Control** | `current_phase`, `iteration`, `is_completed`, `error`, `is_incremental`, `target_subsystem`, `subsystem_framework` |

### 4.3 Domain Enums & Exception Hierarchy

- **Enums** (`src/domain/enums.py`): `ProjectStatus`, `TargetLanguage` (`python`, `dotnet`, `nodejs`), `LLMProvider` (8 values: `gemini`, `groq`, `openrouter`, `ollama`, `anthropic`, `openai`, `deepseek`, `custom`), `AgentType` (5 agents), `TaskStatus`, `WorkflowPhase` (9 phases), `ApprovalGateType` (7 gates), `ApprovalStatus`, `MessageSenderType`, `Severity`, `TestCaseCategory`, `TestStatus`, `RepositoryType`.
- **Exceptions** (`src/domain/exceptions.py`): Base `AAISEException` subclassed by `EntityNotFoundError`, `ValidationError`, `WorkflowStateError`, `ApprovalPendingError`, `ConfigurationError`, and `LLMError` (`LLMRateLimitError`, `LLMTimeoutError`, `LLMAuthError`, `LLMModelNotFoundError`).
- **Workspace Naming** (`src/domain/workspace_utils.py`): Resolves human-readable project folders (`workspace/<Slug>_<short_id>`) while preserving backward compatibility for legacy UUID folders (`workspace/<uuid>`).

## 5. Application & Infrastructure Module Map

| Module | File Path | Core Responsibility |
| :--- | :--- | :--- |
| **Orchestrator Driver** | `src/application/orchestration/orchestrator_service.py` | Binds LangGraph nodes to agents, DB sessions, SSE event streams, and approval interrupts |
| **LangGraph Topology** | `src/infrastructure/orchestration/graph_builder.py` | Builds state graph nodes and conditional edges for dynamic agent enablement and retry loops |
| **Durable Checkpointer** | `src/infrastructure/orchestration/checkpointer.py` | Persists and restores `WorkflowState` snapshots in `WorkflowCheckpointORM` |
| **Approval Engine** | `src/infrastructure/orchestration/approval_engine.py` | Creates, resolves, and queries `HumanApprovalORM` records |
| **Intent Classifier** | `src/application/routing/intent_classifier.py` | Routes chat messages among greetings, Q&A, build commands, framework clarification, Git push, and solo-agent triggers |
| **Prompt Vault** | `src/application/prompt_engine/vault.py`, `wrapper.py` | Centralized system prompts and stack-specific generation rules (supports compiled `.pyc` lock via `scripts/lock_prompts.py`) |
| **Deterministic SAST** | `src/application/agents/deterministic_sast.py` | Zero-token static scanner for CWE/OWASP patterns + 0–100 Security Score computation |
| **Process Runtime** | `src/infrastructure/execution/process_manager.py` | Spawns/stops local generated apps (`subprocess.Popen`), allocates free ports, captures rolling 1,000-line logs |
| **Configuration** | `src/infrastructure/config.py` | Pydantic `BaseSettings` loading `.env` and validating `config/llm_config.json` |

## 6. Frontend Component Architecture (`frontend/`)

Built on **Next.js 16.4.6** (App Router), **React 19.3.0**, **TypeScript 5**, **Tailwind CSS 4**, and **Lucide React** (`frontend/package.json`):

| Area | Key Files | Responsibility |
| :--- | :--- | :--- |
| **Root Workspace** | `frontend/app/page.tsx`, `frontend/app/layout.tsx` | Coordinates selected project, chat state, SSE stream lifecycle, and right-pane tabs |
| **Layout Chrome** | `frontend/components/layout/TopHeader.tsx`, `ActivityBar.tsx`, `frontend/components/sidebar/ProjectSidebar.tsx` | Project switcher, project creation/deletion, ZIP import/export, Run Project button, modal triggers |
| **Chat & HITL** | `frontend/components/chat/ChatPanel.tsx`, `ApprovalCard.tsx`, `ClarificationCard.tsx`, `FormattedMessageText.tsx` | Unified Pipeline / Modular Agent toggle, SSE streaming cards, Markdown/table rendering, approval and framework clarification controls |
| **Inspector Panes** | `frontend/components/panes/ArtifactViewer.tsx`, `DiffViewer.tsx`, `TestResultsTable.tsx`, `SecurityReportTable.tsx`, `TelemetryPanel.tsx` | Live file viewer (`GET /projects/{id}/file`), Git diff viewer, interactive QA test table, SAST report table, token/cost telemetry |
| **Configuration & Analytics** | `frontend/components/AgentConfigModal.tsx`, `AnalyticsDashboardModal.tsx` | Per-project agent enable/disable toggles, provider/model selectors, executive analytics and guardrail drift alerts |
| **API Client** | `frontend/lib/api.ts` | Typed REST client and SSE stream parser targeting `/api/v1` |

## 7. Known Architectural Debt (As-Built Observations)

1. **Domain-to-Infrastructure Coupling in `BaseAgent`**: `src/domain/agent_base.py` imports `sqlalchemy.orm.Session`, `LLMProviderResolver`, and `TokenTrackerService` directly. In strict Hexagonal Architecture, `BaseAgent` should live in `src/application/` or depend only on port protocols.
2. **Hardcoded Windows MinGit Path in Entrypoint**: `src/api/main.py` (line 4) prepends a machine-specific WinGet MinGit path to `os.environ["PATH"]`; this should be externalized to an optional environment variable for cross-platform portability.
3. **Host Process Execution**: `src/infrastructure/execution/process_manager.py` executes generated apps directly on the host via `subprocess.Popen` rather than isolated Docker containers (`NFR-001` = `Partial`).

## 8. Related Documents

- [03_HLD.md](./03_HLD.md) — System architecture, DFD, and ADR reconciliation
- [05_MULTI_AGENT_ARCHITECTURE_AND_ORCHESTRATION.md](./05_MULTI_AGENT_ARCHITECTURE_AND_ORCHESTRATION.md) — Deep dive into LangGraph nodes, state machine, and retry loops *(Pending)*
- [09_DATABASE_DESIGN.md](./09_DATABASE_DESIGN.md) — Full ORM schema and ERD *(Pending)*
