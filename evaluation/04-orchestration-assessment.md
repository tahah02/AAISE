# 04 — Orchestration Assessment

## 1. Workflow Design

**File**: [src/infrastructure/orchestration/graph_builder.py](src/infrastructure/orchestration/graph_builder.py)

### Classification: Conditional Stateful Routing with Human Approval Gates

The LangGraph workflow implements genuine conditional routing — not a fixed sequential pipeline. Key routing decisions:

| Router Function | Decision Logic |
|---|---|
| `route_entry` | Solo agent bypass, phase-based resumption, agent enablement cascade |
| `route_after_spec_approval` | Human approval status, revision comments → loop back to doc_reviewer |
| `route_after_mock_approval` | Approval status, revision → loop back or proceed |
| `route_after_code_approval` | Approval, build success, mock-vendor revision detection |
| `route_after_qa_approval` | QA status, remediation count (<2), approval comments |
| `route_after_security_approval` | Approval status, revision routing |
| `route_check_security` | Agent 5 enabled → security_reviewer, else release gate |

### Design Strengths

1. **Dynamic agent topology**: Any combination of agents 2, 4, 5 can be disabled. The graph handles all 8 possible combinations (2^3) through cascading conditionals.
2. **Bounded defect remediation**: QA failure triggers `remediate_defect` → `main_coder` → `qa_engineer`, capped at 2 cycles (line 160).
3. **Honest skip recording**: `audit_qa_skip_node` (line 192) sets `qa_status = "SKIPPED"` and `security_status = "NOT_SCANNED"` when agents are disabled — never `"PASSED"`.
4. **Revision loops**: Each approval gate detects revision comments and routes back to the appropriate agent.
5. **Phase-aware resumption**: `route_entry` checks `current_phase` to resume workflows from the correct point after human approval.

### Design Weaknesses

1. **No parallel execution**: Agents 2 (Mock) and 3 (Coder) could run concurrently since they write to separate repositories, but they execute sequentially.
2. **No timeout on agent execution**: An agent that hangs (e.g., waiting for LLM response) blocks the entire workflow indefinitely.
3. **State mutation in routers**: `route_after_spec_approval` mutates `state["user_requirement"]` and `state["spec_approval_comments"]` directly (lines 94-98), which is a side effect in what should be a pure routing function.
4. **No cancellation within agent execution**: The `is_cancelled` flag is only checked at routing boundaries, not during long-running agent operations.

## 2. Shared State and Context Management

**File**: [src/domain/workflow_state.py](src/domain/workflow_state.py)

### State Schema

`WorkflowState` is a flat `TypedDict` with ~35 fields organized into:
- Core identifiers (project_id, workflow_run_id, workspace_path, target_framework)
- Agent topology flags (enabled_agents, requires_mock_vendor)
- Artifact paths (tdd_path, xunit_spec_path, channel_repo_path, mock_repo_path)
- QA tracking (qa_status, qa_passed_count, qa_failed_count, active_defects, defect_remediation_count)
- Security tracking (security_status, security_findings_count)
- 6 approval gate pairs (spec_approved + spec_approval_comments, etc.)
- Workflow execution state (current_phase, iteration, is_completed, error)
- Incremental/solo agent tracking

### Context Passing Assessment

| Aspect | Implementation | Assessment |
|---|---|---|
| State ownership | Each agent reads/writes specific fields | **Adequate** |
| Information between agents | Via workspace files (TDD, test spec on disk) | **Fragile** — file reads may fail or be stale |
| Context truncation | Character caps per document (150K SRS, 45K TDD, 25K test spec) | **Implemented but blunt** — no summarization |
| Persistence | `WorkflowCheckpointService` stores JSON state to `workflow_checkpoints` table | **Implemented** |
| Context isolation | Workspace paths are per-project (`data/workspaces/{project_id}`) | **Partially implemented** — no process isolation |
| Conflicting outputs | No detection or resolution mechanism | **Not implemented** |
| Artifact versioning | Overwrite in place | **Not implemented** |
| Recovery after interruption | Phase-based resumption via `route_entry` | **Basic** — loses mid-agent progress |

## 3. Feedback Loops

### Verified Loops

| Loop | Implementation | Bounded? | Termination Condition |
|---|---|---|---|
| Doc Reviewer → Human → Doc Reviewer (revision) | `route_after_spec_approval` returns `"doc_reviewer"` on comments | Yes | Human approves or workflow reaches END |
| Mock Developer → Human → Mock Developer | `route_after_mock_approval` on comments | Yes | Human approval |
| Main Coder → Build Failure → Main Coder (self-heal) | `main_coder.py` lines 354-596, 5-attempt loop | Yes | Build succeeds or 5 attempts exhausted |
| QA → Main Coder → QA (defect remediation) | `route_after_qa_approval` → `remediate_defect` → `main_coder` | Yes | 2 cycles max |
| Security → Human → Main Coder (via comments) | `route_after_security_approval` on comments | Yes | Human approval |
| Agent 1 Spec Critic → Auto-repair → Re-verify | `_review_and_repair_specs` in doc_reviewer.py | Yes | 1-shot repair only |

### Missing Loops

| Expected Loop | Status |
|---|---|
| Security Agent → Coder → Security re-scan | **Not implemented** — security agent does not automatically re-verify after Agent 3 fixes |
| Code changes → impacted regression tests | **Partially implemented** — unit test regression gate runs on patches, but no selective regression for specific changes |
| Unresolved issues → human escalation | **Not implemented** — after max retries, workflow simply ends with failure status |
| Agent disagreement → preserve and escalate | **Not implemented** — no mechanism to detect or handle conflicting agent outputs |

## 4. Tool Execution and Permissions

**File**: [src/application/guardrails/tool_gate.py](src/application/guardrails/tool_gate.py)

### Permission Matrix

| Agent | file_read | file_write | list_files | subprocess (build) | subprocess (test) | httpx (HTTP) | git |
|---|---|---|---|---|---|---|---|
| Agent 1 (Docs) | Yes | Yes | No | No | No | No | No |
| Agent 2 (Mock) | Yes | Yes | No | Yes (build) | No | No | Yes |
| Agent 3 (Coder) | Yes | Yes | No | Yes (build) | Yes (unit tests) | No | Yes |
| Agent 4 (QA) | Yes | No | No | Yes (dotnet test) | Yes | Yes | No |
| Agent 5 (Security) | Yes | No | Yes | No | No | No | No |

### Human Approval Points

1. **Specification Approval**: After Agent 1 generates TDD + Test Spec
2. **Mock Approval**: After Agent 2 generates mock API (when enabled)
3. **Code Approval**: After Agent 3 generates and builds code
4. **QA Approval**: After Agent 4 runs tests
5. **Security Approval**: After Agent 5 completes scan
6. **Release Promotion**: Final gate before marking workflow complete

### Gap: No approval for destructive operations

Agent 3 can:
- Delete files from the repository (`stale_path.unlink()` at line 423)
- Delete SQLite database files (line 450-455)
- Execute arbitrary builds via subprocess

These operations proceed without human confirmation.

## 5. Failure Handling

| Failure Scenario | Handling | Assessment |
|---|---|---|
| LLM provider unavailable | `BaseAgent.execute_llm` relies on adapter; LiteLLM has fallback_provider/model but all currently set to `null` | **Degraded** — fallback disabled |
| Agent returns malformed output | JSON extraction with regex fallback (`extract_json_object`); retry once for QA | **Partial** |
| Tool execution fails | Individual try/except blocks, logged as warnings | **Inconsistent** — some failures silently continue |
| Build fails repeatedly | 5-attempt self-healing loop in Agent 3 | **Implemented** |
| Tests fail repeatedly | 2-cycle remediation loop capped by `defect_remediation_count` | **Implemented** |
| Required dependency unavailable | No detection or handling | **Not implemented** |
| Execution interrupted | Phase-based resumption via graph state | **Basic** — mid-agent work is lost |
| Token budget exceeded | `ExecutionLimitsGuard.check_token_budget()` raises exception | **Implemented** but exception is not caught gracefully in workflow |
| Conflicting agent decisions | No detection | **Not implemented** |
| Process manager port conflict | Port allocation attempts multiple ports | **Partial** |

### Critical Gap: No deterministic failure escalation

When an agent fails after all retries, the workflow silently ends at the next `END` node. There is no:
- Notification to the user that the workflow failed
- Structured failure report explaining what went wrong
- Recommendation for manual intervention
- Option to resume from the point of failure with different parameters
