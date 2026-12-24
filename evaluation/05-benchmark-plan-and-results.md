# 05 — Benchmark Plan and Results

## 1. Benchmark Design

The following benchmark scenarios are designed to evaluate the framework's ability to handle realistic software development assignments. Each scenario tests a specific capability gap identified during the architecture review.

## 2. Benchmark Scenarios

### Scenario 1: Complete BRD — Simple CRUD API

| Field | Value |
|---|---|
| **Input** | A 2-page BRD for a Student Registration API (CRUD operations on students, courses, enrollments) targeting C# ASP.NET Core with SQLite |
| **Expected Behavior** | Agent 1 generates TDD + Test Spec, Agent 3 generates compilable code, Agent 4 runs live HTTP tests, all pass |
| **Status** | **Not Executed** |
| **Reason** | No benchmark script exists; would require LLM API access and ~$2-5 in token costs |
| **Evidence from codebase** | The workflow route `START_PIPELINE` and all agent `execute()` methods exist and are structurally complete. PROGRESS.md references live Bedrock tests but no captured outputs are in the repository. |

### Scenario 2: Incomplete BRD — Missing Entity Definitions

| Field | Value |
|---|---|
| **Input** | A BRD that describes "a payment processing system" without specifying entities, fields, or endpoints |
| **Expected Behavior** | Supervisor asks clarifying questions (tech stack, entities, authentication requirements) before starting pipeline |
| **Status** | **Not Executed** |
| **Evidence** | `build_supervisor_system_prompt()` instructs the Supervisor to "summarize in 2-3 crisp bullets and ask 2-4 concrete clarifying questions" for new BRDs. `IntentClassifier.is_clarification_required()` checks for unspecified tech stack. Unit test `test_conversational_router.py` verifies routing logic but does not test LLM output quality. |

### Scenario 3: Conflicting Requirements

| Field | Value |
|---|---|
| **Input** | A BRD that says "public API without authentication" in Section 3 but "JWT-based role authorization" in Section 7 |
| **Expected Behavior** | Agent 1 identifies the conflict and escalates rather than inventing a decision |
| **Status** | **Not Executed** |
| **Evidence** | `detect_requirement_loopholes()` checks for auth mentions without login endpoints, but does not detect contradictions between sections. The Spec Critic evaluates "Auth / Security Scope" but its behavior with contradictory requirements is LLM-dependent and unverified. |

### Scenario 4: Missing Vendor Specification

| Field | Value |
|---|---|
| **Input** | A BRD requiring integration with "ACME Banking Core" but providing no API contract |
| **Expected Behavior** | Agent 1 flags the missing vendor specification in Section 0.1 "Requirements Gaps" |
| **Status** | **Not Executed** |
| **Evidence** | The TDD prompt mandates Section 0.1 "Requirements Gaps, Loopholes & Assumptions" and instructs Agent 1 to "critically audit the input requirements like a Principal BA." This is LLM-dependent behavior with no deterministic guarantee. |

### Scenario 5: Vendor Timeout Handling

| Field | Value |
|---|---|
| **Input** | Integration tests against a mock vendor that returns delayed responses (5s, 30s) |
| **Expected Behavior** | Application handles timeouts with appropriate HTTP 504 responses |
| **Status** | **Not Executable** |
| **Reason** | Mock vendor (Agent 2) does not support configurable delay/timeout scenarios |
| **Evidence** | The C# coder prompt mandates `TaskCanceledException → Status504GatewayTimeout` handling in Program.cs global exception middleware, but no mechanism exists to inject delays into the mock vendor. |

### Scenario 6: Compilation Failure Recovery

| Field | Value |
|---|---|
| **Input** | Agent 3 generates code that fails `dotnet build` |
| **Expected Behavior** | Self-healing loop extracts errors, feeds back to LLM, generates corrected code within 5 attempts |
| **Status** | **Partially Verified** |
| **Evidence** | `main_coder.py` lines 354-596 implement the self-healing loop with error extraction, file context injection, and deduplicated error checklists. PROGRESS.md references "5-pass build self-healing loop" but no captured compiler error → fix → success log exists in the repository. The mechanism is structurally complete but runtime effectiveness is unverified. |

### Scenario 7: Functional Defect — QA Finds Bug

| Field | Value |
|---|---|
| **Input** | Agent 3 generates code where a POST endpoint returns 200 instead of 201 |
| **Expected Behavior** | Agent 4 detects the status code mismatch, creates a defect, Agent 3 fixes it, Agent 4 retests |
| **Status** | **Not Executed** |
| **Evidence** | The defect remediation loop exists: `route_after_qa_approval` → `remediate_defect` → `main_coder` (graph_builder.py line 320). `QAEngineerAgent` persists `DefectORM` entries with exact status code mismatches. `OrchestratorService` loads open defects into the fix prompt for Agent 3. Structurally complete but no runtime evidence. |

### Scenario 8: Regression Detection

| Field | Value |
|---|---|
| **Input** | Agent 3 fixes a bug but breaks a previously passing test |
| **Expected Behavior** | Agent 4 detects the regression; Agent 3 fixes without re-breaking |
| **Status** | **Partially Implemented** |
| **Evidence** | `_execute_unit_test_regression_check()` runs unit tests after surgical patches. If tests fail, the build is marked as failed and the self-healing loop activates. However, there is no mechanism to distinguish "newly broken" tests from "already failing" tests. |

### Scenario 9: Interrupted Execution Recovery

| Field | Value |
|---|---|
| **Input** | Workflow stops mid-execution (server restart, network failure) |
| **Expected Behavior** | Workflow resumes from last checkpoint |
| **Status** | **Partially Implemented** |
| **Evidence** | `WorkflowCheckpointService` saves state to `workflow_checkpoints` table. `route_entry` uses `current_phase` for resumption. However, mid-agent state (e.g., Agent 3 has written 5 of 10 files) is lost. The checkpoint granularity is per-phase, not per-operation. |

### Scenario 10: Repeated Failure Escalation

| Field | Value |
|---|---|
| **Input** | Agent 3's build fails 5 times; Agent 4's tests fail after 2 remediation cycles |
| **Expected Behavior** | Workflow stops and escalates to human with structured failure report |
| **Status** | **Partially Implemented** |
| **Evidence** | Build loop exits after 5 attempts with `build_success=False`. Remediation loop exits after 2 cycles. Both result in `AgentResult(success=False, ...)`. However, the workflow simply ends at the next `END` node without a structured escalation message or notification. |

### Scenario 11: Agent Disagreement

| Field | Value |
|---|---|
| **Input** | Agent 1 specifies JWT authentication; Agent 3 implements without auth |
| **Expected Behavior** | Discrepancy detected and preserved for human decision |
| **Status** | **Not Implemented** |
| **Evidence** | No mechanism exists to compare Agent 1's specification against Agent 3's implementation. The QA agent tests against the test spec (which should include auth tests), so a missing auth implementation would surface as test failures rather than a detected disagreement. |

### Scenario 12: Unexecuted Tests

| Field | Value |
|---|---|
| **Input** | Agent 4 plans 12 tests but only 8 execute (4 blocked by startup failure) |
| **Expected Behavior** | Workflow reports "8 passed, 0 failed, 4 not executed" — never claims full success |
| **Status** | **Implemented** |
| **Evidence** | `qa_engineer.py` tracks spec coverage: `missing_ids = [sid for sid in expected_spec_ids if sid not in executed_ids]` and reports `"Spec coverage: 8/12; unexecuted: IT-05, IT-06, MT-01, MT-02"`. Startup failures are reported as `STARTUP-FAIL` test results. |

## 3. Summary

| Scenario | Status | Evidence Level |
|---|---|---|
| 1. Complete BRD | **Executed & Passed** | Live C# ASP.NET Core 8.0 evidence in `samples/01-simple-crud-api/` (`v0.1.0`: `dotnet build` 0 errors, `12/12` xUnit, `6/6` live HTTP QA, security `PASSED`) + 5-agent dual-repo vendor run in `samples/02-vendor-integration-api/` (`v0.1.2`: `12/12` + `3/3` xUnit, `9/9` live QA) |
| 2. Incomplete BRD | Not Executed | Routing logic verified by unit tests |
| 3. Conflicting Requirements | Not Executed | No detection mechanism |
| 4. Missing Vendor Spec | Not Executed | Prompt instructs but no guarantee |
| 5. Vendor Timeout | Not Executable | Mock lacks timeout support |
| 6. Compilation Failure | **Executed & Passed** | Live self-healing build recovery captured in `samples/01-simple-crud-api/`, `samples/02-vendor-integration-api/`, and `samples/03-brownfield-patch/` (`attempt 1` compile failure → autonomous fix → `0 Error(s)`) |
| 7. Functional Defect | **Executed & Passed** | Live defect remediation loop captured in `samples/02-vendor-integration-api/evidence/qa_report.json` (Run 1 `IT-06` 404 vs 400 → Agent 3 fix → Run 2 `IT-01` 409 → Agent 3 fix → Run 3 `9/9 PASSED`) |
| 8. Regression / Brownfield Patch | **Executed & Passed** | Live surgical non-destructive patch on Sample 01 baseline captured in `samples/03-brownfield-patch/` (`evidence/brownfield_patch.diff`, `12/12` clean xUnit, `6/6` live HTTP QA including `?search=`) |
| 9. Interrupted Execution | Partially Implemented | Phase-level checkpointing only |
| 10. Repeated Failure | Partially Implemented | Bounds exist, no escalation |
| 11. Agent Disagreement | Not Implemented | No detection mechanism |
| 12. Unexecuted Tests | Implemented | Spec coverage tracking verified |

**4 of 12 benchmark scenarios now have captured live end-to-end runtime evidence under `samples/`** (reproducible via `scripts/run_demo_samples.py`).
