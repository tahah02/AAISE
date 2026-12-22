# 02 — Architecture Assessment

## 1. Current Architecture

AAISE follows a **Modular Monolith** with **Hexagonal Architecture (Ports and Adapters)** principles. The layer separation is genuine and enforced through directory structure and Python import conventions.

```
src/
  api/            # FastAPI routes (Presentation adapter)
    routes/       # projects, workflow, health, analytics
  application/    # Use cases and orchestration
    agents/       # 5 specialized agents + scope_auditor, chaos_probes, deterministic_sast
    chat/         # Chat service (message persistence)
    guardrails/   # Pre-LLM, output, brownfield, limits, tool gate
    orchestration/ # Orchestrator service, handoff writer, history helper
    prompt_engine/ # Vault (all prompts), wrapper (dispatch)
    routing/      # Supervisor, intent classifier, conversational brain
  domain/         # Pure domain (agent_base, enums, models, workflow_state, tools, text_utils)
  infrastructure/ # Adapters
    db/           # SQLAlchemy models, session factory
    execution/    # Process manager (start/stop app servers)
    git/          # Git CLI wrapper
    llm/          # LiteLLM adapter, Ollama adapter, provider resolver, token tracker
    orchestration/ # Graph builder, checkpointer, approval engine
  ports/          # Protocol interfaces (IAgent, IGitService, ILLMGateway)
frontend/         # Next.js App Router (React 19, TypeScript, Tailwind)
config/           # llm_config.json, guardrails_config.json
data/             # SQLite database (aaise.db)
alembic/          # Database migrations
tests/            # Unit and integration tests
```

### Verification Status

| Component | Status |
|---|---|
| Hexagonal layer separation | **Implemented and verified** |
| Port/Protocol interfaces | **Implemented** (3 protocols: IAgent, IGitService, ILLMGateway) |
| SQLAlchemy ORM (22 models) | **Implemented and verified** (Alembic migrations present) |
| LangGraph state machine | **Implemented and verified** (conditional routing, approval gates) |
| Five specialized agents | **Implemented** (all have execute() methods with real logic) |
| LLM provider abstraction | **Implemented and verified** (7 providers configured) |
| Git dual-repository management | **Implemented** (channel-app + mock-vendor-api) |
| Docker sandbox execution | **Documented but not implemented** (explicitly dropped per PROGRESS.md Phase 3) |
| Frontend SSE streaming | **Implemented** (ChatPanel with EventSource) |
| Frontend approval flow | **Partially implemented** (ApprovalCard renders but wiring to backend resolution is incomplete) |
| Playwright visual testing | **Documented but not implemented** |
| Figma MCP integration | **Documented but not implemented** |

## 2. Agent Interactions

```mermaid
graph TD
    User[User / Chat UI] -->|Requirements| Supervisor[Conversational Supervisor]
    Supervisor -->|CHAT| User
    Supervisor -->|START_PIPELINE| WF[LangGraph Workflow]
    Supervisor -->|FIX_CODE / RUN_QA / RUN_SECURITY| WF
    
    WF --> A1[Agent 1: Doc Reviewer]
    A1 -->|TDD + Test Spec| SpecGate{Spec Approval Gate}
    SpecGate -->|Approved| A2[Agent 2: Mock Developer]
    SpecGate -->|Revision| A1
    SpecGate -->|Rejected / Waiting| END1[END: Await Human]
    
    A2 -->|Mock API Files| MockGate{Mock Approval Gate}
    MockGate -->|Approved| A3[Agent 3: Main Coder]
    
    A3 -->|Generated Code + Build Result| CodeGate{Code Approval Gate}
    CodeGate -->|Approved + Build OK| A4[Agent 4: QA Engineer]
    
    A4 -->|Test Results + Defects| QAGate{QA Approval Gate}
    QAGate -->|FAILED + retries < 2| Remediate[Remediate Defect Node]
    Remediate --> A3
    QAGate -->|Approved| SecCheck[Check Security]
    
    SecCheck -->|Agent 5 enabled| A5[Agent 5: Security Reviewer]
    SecCheck -->|Agent 5 disabled| Release{Release Gate}
    A5 -->|Findings| SecGate{Security Approval Gate}
    SecGate --> Release
    
    Release --> DONE[END: Workflow Complete]
```

### Dynamic Topology

Agents 2, 4, and 5 are conditionally enabled per project via `ProjectAgentConfigORM.is_enabled`. The graph builder's `_is_agent_enabled()` function checks state flags, and conditional edges skip disabled agents. When Agent 4 (QA) is disabled, `qa_status` is set to `"SKIPPED"` — never `"PASSED"`. When Agent 5 (Security) is disabled, `security_status` is set to `"NOT_SCANNED"`. This honest reporting is verified by integration tests in `test_e2e_topology_scenarios.py`.

## 3. LangGraph Workflow

**File**: [src/infrastructure/orchestration/graph_builder.py](src/infrastructure/orchestration/graph_builder.py)

The workflow uses LangGraph's `StateGraph` with `WorkflowState` (a TypedDict with ~35 fields). Key design decisions:

- **Conditional entry point** (`route_entry`): Dispatches based on `solo_agent`, `current_phase`, and enabled agents.
- **6 approval gates**: Each agent's output flows through an approval gate node before the next agent.
- **Defect remediation loop**: `route_after_qa_approval` → `remediate_defect` → `main_coder`, capped at 2 cycles.
- **Resumption routing**: The entry router inspects `current_phase` to resume workflows after human approval.
- **Solo agent mode**: `solo_agent` field bypasses the full pipeline and routes directly to a single agent, then to END.

### What LangGraph adds beyond sequential calls

1. Conditional edges that dynamically skip disabled agents
2. Approval gate interrupts (workflow pauses at END, resumes on API call)
3. Defect remediation cycle with bounded retry
4. State persistence through checkpoints
5. Phase-aware resumption after interrupts

### What LangGraph does NOT provide here

1. No parallel execution (Agents 2+3 or 4+5 could run concurrently but don't)
2. No streaming of intermediate state to the frontend during agent execution
3. No interrupt mechanism within an agent's execution (only between agents)
4. Checkpointing stores state but recovery from mid-agent failure is not implemented

## 4. State and Context Management

**File**: [src/domain/workflow_state.py](src/domain/workflow_state.py)

`WorkflowState` is a flat TypedDict (~35 keys). State flows through the graph as function return values merged into the accumulator.

**Strengths**:
- Clear ownership: each agent reads specific fields and writes specific outputs
- Approval gates track per-stage comments and approval status
- Defect remediation counter prevents infinite loops

**Weaknesses**:
- Context passed to agents is rebuilt from workspace files (re-reading TDD, test spec from disk) rather than from graph state, creating potential staleness
- No context summarization or truncation strategy for long documents — the full TDD and test spec are injected into prompts, potentially exceeding token limits
- No versioning of artifacts — a revision overwrites the previous document with no diff tracking
- No mechanism for conflicting agent outputs (e.g., Agent 1 says "needs auth" but Agent 3 implements without auth)

## 5. Tool Integrations

| Tool | Agent Access | Implementation |
|---|---|---|
| `file_write` | Agents 1, 2, 3 | Writes files to workspace with path traversal protection |
| `file_read` | Agents 1, 3, 4, 5 | Reads workspace files with traversal guard |
| `list_files` | Agent 5 | Lists files in repository (excludes bin/obj/node_modules) |
| `dotnet build` | Agent 3 | Subprocess execution with 90s timeout |
| `dotnet test` | Agent 4 | Subprocess with TRX output parsing |
| `compileall` | Agent 3 | Python syntax verification |
| `httpx` | Agent 4 | Live HTTP requests against running services |
| `subprocess (git)` | Agent 3 (via GitService) | Branch creation, commit, merge |
| `ProjectProcessManager` | Agent 4 | Start/stop application servers |

**Tool Gate Policy** (`src/application/guardrails/tool_gate.py`): Filters allowed tools per agent type. Agent 5 (Security) is restricted to read-only tools. Agent 4 (QA) has file_read but not file_write.

## 6. Architecture Gaps

1. **No sandbox boundary**: Generated code builds and runs in the host OS process space. A malicious or buggy LLM output could execute arbitrary commands via `subprocess.run()`.
2. **No artifact versioning**: Documents and code are overwritten in place. No rollback capability.
3. **No event sourcing or audit log**: While `WorkflowEventORM` exists in the schema, events are not systematically recorded during workflow execution.
4. **No rate limiting on API endpoints**: The FastAPI routes have no authentication or rate limiting.
5. **Frontend-backend approval gap**: The `ApprovalCard.tsx` component renders but the resolution endpoint requires specific approval IDs that the frontend may not have.
6. **No WebSocket/SSE for workflow progress**: The frontend polls or uses SSE for chat messages, but workflow phase transitions are not streamed in real time.

## 7. Recommended Target Architecture

The current architecture is structurally sound for a prototype. To reach enterprise readiness:

1. **Add container isolation layer**: Each agent's build/test/run operations should execute inside ephemeral Docker containers with restricted network access and resource limits.
2. **Add artifact store with versioning**: Track every generated document and code artifact with version history, enabling rollback and diff comparison.
3. **Add event bus**: Publish workflow events (agent start, agent complete, approval requested, approval resolved) to enable real-time UI updates and audit logging.
4. **Add execution isolation**: Each project execution should have isolated working directories, port ranges, and database schemas.
5. **Add observability pipeline**: Structured logging with correlation IDs, distributed tracing spans per agent execution, and cost/latency dashboards.
