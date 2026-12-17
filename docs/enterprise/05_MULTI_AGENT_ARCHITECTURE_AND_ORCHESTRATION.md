# Multi-Agent Architecture & Orchestration — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-MAO-005` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Independent-Agents` @ `f52a594` |
| **Last Updated** | `2026-12-11` |
| **Audience** | AI Engineers, Platform Architects, Backend Engineers, QA Leads |

## 1. Architectural Principle: Deterministic Orchestrator + Five Specialized Agents

The AAISE orchestration core (`src/infrastructure/orchestration/graph_builder.py`, `src/application/orchestration/orchestrator_service.py`) is a **deterministic LangGraph state machine**, not an LLM agent. It owns state persistence, conditional routing, human approval pauses, honest skip recording, and retry bounds.

| Agent | Role & Scope | Mandatory / Optional | Primary Module | Repository / Tool Boundary |
| :--- | :--- | :---: | :--- | :--- |
| **Agent 1** | Documentation Reviewer & Defect Manager | Mandatory | `src/application/agents/doc_reviewer.py` | Writes `docs/TECHNICAL_DESIGN.md` and test specs; performs automated spec self-audit and auto-repair |
| **Agent 2** | Mock Vendor API Developer | Configurable (`AGENT_2`) | `src/application/agents/mock_developer.py` | Isolated to `mock-vendor-api/` repository; skipped when disabled or `requires_mock_vendor=False` |
| **Agent 3** | Main Coding Agent | Mandatory | `src/application/agents/main_coder.py` | Isolated to `channel-app/` repository; builds, unit-tests, self-heals, and commits code |
| **Agent 4** | Independent QA Engineer | Configurable (`AGENT_4`) | `src/application/agents/qa_engineer.py` | **Zero source code access**; executes HTTP contract tests + CLI test runners against running services |
| **Agent 5** | Security Reviewer | Configurable (`AGENT_5`) | `src/application/agents/security_reviewer.py`, `src/application/agents/deterministic_sast.py` | **Strictly read-only** across `channel-app/` and `mock-vendor-api/`; never edits code directly |

## 2. Multi-Agent Workflow Diagram

*Diagram Scope: **As-Built** (`Independent-Agents @ f52a594`). Reflects all 13 LangGraph nodes and conditional edges in `src/infrastructure/orchestration/graph_builder.py`.*

```mermaid
flowchart TD
    Entry["route_entry (Solo Agent / Resume Phase / Fresh Run)"]

    A1["doc_reviewer (Agent 1: Spec & Critic Self-Audit)"]
    G1{"spec_approval_gate"}
    A2["mock_developer (Agent 2: Mock Vendor API)"]
    G2{"mock_approval_gate"}
    A3["main_coder (Agent 3: Channel App + Build Heal)"]
    G3{"code_approval_gate"}
    A4["qa_engineer (Agent 4: Black-Box QA)"]
    G4{"qa_approval_gate"}
    Rem["remediate_defect (Increment Remediation Counter)"]
    SkipAudit["check_security (audit_qa_skip_node: SKIPPED / NOT_SCANNED)"]
    A5["security_reviewer (Agent 5: Deterministic SAST + LLM)"]
    G5{"security_approval_gate"}
    Rel["release_approval_gate (Release Manifest & Summary)"]
    EndNode(["END (Pause for Human / Completed / Cancelled)"])

    Entry -->|"Fresh or solo=agent1"| A1
    Entry -->|"Resume or solo=agent2"| A2
    Entry -->|"Resume or solo=agent3"| A3
    Entry -->|"Resume or solo=agent4"| A4
    Entry -->|"Resume or solo=agent5"| SkipAudit
    Entry -->|"Resume RELEASE"| Rel

    A1 --> G1
    G1 -->|"Revision comments"| A1
    G1 -->|"Pending or Solo"| EndNode
    G1 -->|"Approved + Mock enabled"| A2
    G1 -->|"Approved + Mock disabled"| A3

    A2 --> G2
    G2 -->|"Revision comments"| A2
    G2 -->|"Pending or Solo"| EndNode
    G2 -->|"Approved"| A3

    A3 --> G3
    G3 -->|"Revision comments (channel)"| A3
    G3 -->|"Revision comments (mock)"| A2
    G3 -->|"Pending or build_success=False"| EndNode
    G3 -->|"Approved + QA enabled"| A4
    G3 -->|"Approved + QA disabled"| SkipAudit

    A4 --> G4
    G4 -->|"FAILED and count < 2"| Rem
    Rem --> A3
    G4 -->|"Revision comments"| A3
    G4 -->|"Pending or Solo"| EndNode
    G4 -->|"Approved"| SkipAudit

    SkipAudit -->|"Agent 5 enabled"| A5
    SkipAudit -->|"Agent 5 disabled"| Rel

    A5 --> G5
    G5 -->|"Revision comments"| A3
    G5 -->|"Pending or Solo"| EndNode
    G5 -->|"Approved"| Rel
    Rel --> EndNode
```

**Source Verification References**:

- Graph Nodes & Edges: `src/infrastructure/orchestration/graph_builder.py` (`WorkflowGraphBuilder.build_graph`, `route_entry`, `route_after_*`, `audit_qa_skip_node`, `remediate_defect_node`)
- Node Implementations: `src/application/orchestration/orchestrator_service.py`

## 3. Workflow State Machine Diagram

*Diagram Scope: **As-Built** (`Independent-Agents @ f52a594`). Models `WorkflowPhase` transitions and durable checkpoint pauses (`src/domain/enums.py`, `src/infrastructure/orchestration/graph_builder.py`).*

```mermaid
stateDiagram-v2
    [*] --> SPECIFICATION: Start Unified Pipeline
    SPECIFICATION --> SPEC_APPROVAL: Agent 1 completes TDD & Test Spec
    SPEC_APPROVAL --> SPECIFICATION: Human Request Changes
    SPEC_APPROVAL --> MOCK_DEVELOPMENT: Approved (Agent 2 enabled & mock required)
    SPEC_APPROVAL --> DEVELOPMENT: Approved (Agent 2 disabled or no mock)

    MOCK_DEVELOPMENT --> MOCK_APPROVAL: Agent 2 commits mock-vendor-api
    MOCK_APPROVAL --> MOCK_DEVELOPMENT: Human Request Changes
    MOCK_APPROVAL --> DEVELOPMENT: Approved

    DEVELOPMENT --> CODE_APPROVAL: Agent 3 completes build/commit
    CODE_APPROVAL --> DEVELOPMENT: Human Request Changes (channel)
    CODE_APPROVAL --> MOCK_DEVELOPMENT: Human Request Changes (mock)
    CODE_APPROVAL --> QA_VERIFICATION: Approved & build_success=True (Agent 4 enabled)
    CODE_APPROVAL --> SECURITY_AUDIT: Approved & build_success=True (Agent 4 disabled -> SKIPPED)

    QA_VERIFICATION --> QA_APPROVAL: Agent 4 completes HTTP & CLI tests
    QA_APPROVAL --> DEFECT_REMEDIATION: QA FAILED & remediation_count < 2
    DEFECT_REMEDIATION --> DEVELOPMENT: Dispatch defects to Agent 3
    QA_APPROVAL --> SECURITY_AUDIT: Approved (Agent 5 enabled)
    QA_APPROVAL --> RELEASE: Approved (Agent 5 disabled -> NOT_SCANNED)

    SECURITY_AUDIT --> SECURITY_APPROVAL: Agent 5 completes SAST + LLM audit
    SECURITY_APPROVAL --> DEVELOPMENT: Human Request Security Fix
    SECURITY_APPROVAL --> RELEASE: Approved

    RELEASE --> COMPLETED: Release Manifest Persisted
    COMPLETED --> [*]
```

**Source Verification References**:

- Phases: `src/domain/enums.py` (`WorkflowPhase`, `ApprovalGateType`)
- Transitions: `src/infrastructure/orchestration/graph_builder.py`
- Durable Checkpointing: `src/infrastructure/orchestration/checkpointer.py`

## 4. Dynamic Topology & Modular (Solo) Agent Execution

1. **Unified Pipeline Mode**: `solo_agent` is `None`. LangGraph evaluates `_is_agent_enabled(state, agent_num)` across `AGENT_1`..`AGENT_5` and pauses at each approval gate until the human approves or requests changes.
2. **Modular (Solo) Agent Mode**: Setting `state["solo_agent"]` to `"agent1"`..`"agent5"` routes `route_entry` directly to that agent's node. Upon completion, every `route_after_*` gate checks `if state.get("solo_agent"): return END` so the single agent finishes without auto-advancing the rest of the pipeline.
3. **Honest Skip Semantics**: `audit_qa_skip_node` (`check_security` node) guarantees that if Agent 4 is disabled, `qa_status` is explicitly recorded as `"SKIPPED"` (never `"PASSED"`), and if Agent 5 is disabled, `security_status` is recorded as `"NOT_SCANNED"`.

## 5. Error Handling, Self-Healing & Retry Workflow Diagram

*Diagram Scope: **As-Built** (`Independent-Agents @ f52a594`). Captures LLM retries, Agent 3 build self-healing, QA defect remediation cap, and budget/build hard stops.*

```mermaid
flowchart TD
    Start["Agent Task Invoked"]
    Budget{"ExecutionLimitsGuard: Token/Cost Cap OK?"}
    BudgetFail["Halt: TokenBudgetExceededError (Workflow Paused)"]

    LLMCall["LiteLLMAdapter / OllamaAdapter Request"]
    LLMRetry{"Transient RateLimit / Timeout and attempts < 6?"}
    LLMFallback{"Fallback Provider / Model Configured?"}
    LLMFail["Raise LLMError -> Record Failure"]

    AgentWork["Write Artifacts / Code (OutputGuardrailService)"]
    BuildCheck{"Agent 3 Build & Unit Test Passed?"}
    HealCheck{"Self-Healing Attempts < 5?"}
    BuildHalt["Set build_success=False & code_approved=False (Human Review Gate)"]

    QACheck{"Agent 4 QA Status == PASSED?"}
    RemCap{"defect_remediation_count < 2?"}
    RemLoop["remediate_defect -> Dispatch Defects to Agent 3"]
    HumanEsc["Escalate to Human Approval Gate (Review Failures)"]
    Success["Advance to Next Gate / Release"]

    Start --> Budget
    Budget -->|"Exceeded"| BudgetFail
    Budget -->|"Within Cap"| LLMCall

    LLMCall -->|"Success"| AgentWork
    LLMCall -->|"Error"| LLMRetry
    LLMRetry -->|"Yes (Backoff)"| LLMCall
    LLMRetry -->|"No"| LLMFallback
    LLMFallback -->|"Yes"| LLMCall
    LLMFallback -->|"No"| LLMFail

    AgentWork --> BuildCheck
    BuildCheck -->|"No"| HealCheck
    HealCheck -->|"Yes"| LLMCall
    HealCheck -->|"No"| BuildHalt
    BuildCheck -->|"Yes"| QACheck

    QACheck -->|"Passed"| Success
    QACheck -->|"Failed"| RemCap
    RemCap -->|"Yes"| RemLoop
    RemLoop --> LLMCall
    RemCap -->|"No (Cap Reached)"| HumanEsc
```

**Source Verification References**:

- Budget & Timeout Guard: `src/application/guardrails/limits.py`
- LLM Retry & Fallback: `src/infrastructure/llm/litellm_adapter.py` (`transient_max_attempts = 6`), `src/infrastructure/llm/provider_resolver.py`
- Agent 3 Build Self-Healing & Build-Failure Gate: `src/application/agents/main_coder.py`, `src/application/orchestration/orchestrator_service.py`, `src/infrastructure/orchestration/graph_builder.py` (`if not state.get("build_success", True): return END`)
- QA Remediation Cap: `src/infrastructure/orchestration/graph_builder.py` line 158 (`remediation_count < 2`)

> **Variance Note vs. Legacy Docs**: Legacy `docs/REQUIREMENTS.md` (`FR-07.3`) mentioned a default of 3 remediation iterations. The as-built LangGraph router (`graph_builder.py` line 158) enforces a strict cap of **2 autonomous remediation cycles** (`remediation_count < 2`) before escalating to human review.

## 6. Related Documents

- [04_LLD_TDD.md](./04_LLD_TDD.md) — `WorkflowState` schema and `BaseAgent` lifecycle
- [06_LLM_GATEWAY_AND_MODEL_MANAGEMENT.md](./06_LLM_GATEWAY_AND_MODEL_MANAGEMENT.md) — Provider resolution, fallback, and token tracking
- [08_AI_GOVERNANCE_GUARDRAILS_AND_SECURITY.md](./08_AI_GOVERNANCE_GUARDRAILS_AND_SECURITY.md) — HITL gates and 6-layer guardrails *(Pending)*
