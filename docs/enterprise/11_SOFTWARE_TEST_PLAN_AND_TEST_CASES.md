# Software Test Plan & Test Cases — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-STP-011` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Independent-Agents` @ `f52a594` |
| **Last Updated** | `2026-12-11` |
| **Audience** | QA Engineers, Backend/Frontend Developers, Release Managers, Auditors |

## 1. Test Strategy & Scope

AAISE enforces a multi-layered automated testing strategy executed via **Pytest** (`pyproject.toml`, `.venv\Scripts\pytest`) and **TypeScript / ESLint** checks (`frontend/package.json`).

| Test Layer | Location | Module Count | Scope | Execution Status in This Baseline |
| :--- | :--- | :---: | :--- | :---: |
| **Unit Tests** | `tests/unit/test_*.py` | 41 | Domain models, agents, guardrails (6-layer Red-Team), LangGraph routing, LLM adapters, Git service, workspace naming, ZIP import | `Implemented` *(Full suite `Not Verified` in this doc-only pass; targeted suites verified in `docs/PROGRESS.md`)* |
| **Integration Tests** | `tests/integration/test_*.py` | 11 | FastAPI routes, SQLite DB CRUD, live LLM providers, black-box QA flow, security trap, E2E multi-agent topology scenarios | `Implemented` *(Full suite `Not Verified` in this doc-only pass)* |
| **Frontend Static Checks** | `frontend/` | — | `tsc --noEmit`, `npm run lint` (`eslint`), `npm run build` | `Implemented` *(Verified in `docs/PROGRESS.md`)* |
| **Performance / Load Tests** | — | 0 | Automated concurrency & stress benchmarking | `Not Implemented` |

## 2. Canonical Test Case Catalog (`TC-001` to `TC-015`)

| Test Case ID | Test Objective | Type | Primary Test Module | Linked Requirements |
| :---: | :--- | :---: | :--- | :--- |
| `TC-001` | Verify `/api/v1/health` liveness and SQLite `SELECT 1` connectivity | Integration | `tests/integration/test_api_health.py`, `tests/integration/test_db_connection.py` | `NFR-005` |
| `TC-002` | Verify project CRUD, readable workspace naming (`<Slug>_<id>`), legacy UUID compatibility, and ZIP import | Unit / Integration | `tests/unit/test_workspace_naming.py`, `tests/unit/test_zip_project_import.py`, `tests/integration/test_api_projects.py` | `BR-001`, `FR-001`, `FR-002` |
| `TC-003` | Verify intent classification (greetings, Q&A, build commands, framework clarification, solo-agent triggers) | Unit | `tests/unit/test_framework_clarification.py`, `tests/unit/test_universal_framework_intent.py` | `BR-001`, `FR-003` |
| `TC-004` | Verify dynamic LangGraph routing across all 5 agents, solo-agent isolation, and failed-build halt gate | Unit / Integration | `tests/unit/test_graph_builder.py`, `tests/integration/test_e2e_topology_scenarios.py` | `BR-003`, `FR-004`, `FR-005` |
| `TC-005` | Verify Agent 1 TDD & Test Spec generation, revision loop, and automated spec cross-check auto-repair | Unit | `tests/unit/test_doc_reviewer_agent.py`, `tests/unit/test_doc_reviewer_revision.py` | `BR-002`, `FR-006` |
| `TC-006` | Verify Agent 2 mock vendor API synthesis and isolated `mock-vendor-api` Git operations | Unit | `tests/unit/test_mock_developer_agent.py`, `tests/unit/test_git_service.py` | `BR-004`, `FR-007` |
| `TC-007` | Verify Agent 3 channel application code generation, build self-healing, and `channel-app` commits | Unit | `tests/unit/test_main_coder_agent.py`, `tests/unit/test_process_manager.py` | `BR-004`, `FR-008` |
| `TC-008` | Verify Agent 4 black-box QA execution, created-ID chaining, honest `UT-BUILD FAILED`, and `SKIPPED` when disabled | Unit / Integration | `tests/unit/test_qa_engineer_agent.py`, `tests/integration/test_qa_blackbox_flow.py` | `BR-005`, `FR-009` |
| `TC-009` | Verify Agent 5 read-only deterministic SAST + LLM dual-repo scanning and OWASP Top 10 Security Score | Unit / Integration | `tests/unit/test_security_reviewer_agent.py`, `tests/integration/test_security_trap.py` | `BR-006`, `FR-010`, `SEC-008` |
| `TC-010` | Verify HITL approval gate creation, resolution (`APPROVED` / `REJECTED`), revision routing, and cancellation | Unit / Integration | `tests/unit/test_approval_engine.py`, `tests/unit/test_approval_routing.py`, `tests/unit/test_workflow_qa_and_cancel.py` | `BR-007`, `FR-011` |
| `TC-011` | Verify provider-agnostic LLM gateway (`LiteLLMAdapter`, `OllamaAdapter`, `LLMProviderResolver`, `TokenTrackerService`) | Unit / Integration | `tests/unit/test_litellm_adapter.py`, `tests/unit/test_ollama_adapter.py`, `tests/unit/test_provider_resolver.py`, `tests/unit/test_token_tracker.py` | `BR-008`, `FR-004`, `FR-012` |
| `TC-012` | Verify 6-layer adversarial Red-Team guardrails (prompt injection, PII, tool gate, budget limits, output filter, SSRF/secret push block) | Unit | `tests/unit/test_guardrails_redteam.py`, `tests/unit/test_pre_llm_guardrail.py`, `tests/unit/test_tool_gate.py`, `tests/unit/test_execution_limits.py`, `tests/unit/test_output_guardrail.py`, `tests/unit/test_high_risk_guard.py` | `BR-009`, `FR-012`, `NFR-002`, `NFR-007`, `SEC-001`..`SEC-006` |
| `TC-013` | Verify analytics overview, token breakdown, guardrail block counters, and active drift alert generation | Unit | `tests/unit/test_analytics.py` | `BR-008`, `FR-012`, `SEC-006` |
| `TC-014` | Verify Prompt Engine Vault compilation (`vault.pyc`) and framework-specific prompt retrieval | Unit | `tests/unit/test_prompt_engine.py` | `FR-006`, `FR-008` |
| `TC-015` | Verify dual-repo Git push auto-init, SSRF URL blocking, and pre-push secret leak protection | Unit | `tests/unit/test_git_push_auto_init.py`, `tests/unit/test_git_push_dual_repo.py`, `tests/unit/test_git_remote.py` | `BR-004`, `SEC-005` |

## 3. Requirements Traceability Matrix (RTM)

| Business Req | Functional / NFR | Implementing Modules | Test Cases | Coverage Status |
| :---: | :--- | :--- | :--- | :---: |
| `BR-001` | `FR-001`, `FR-002`, `FR-003`, `NFR-004` | `projects.py`, `workflow.py`, `workspace_utils.py`, `intent_classifier.py`, `ChatPanel.tsx` | `TC-002`, `TC-003` | `Implemented` |
| `BR-002` | `FR-006` | `doc_reviewer.py`, `prompt_engine/vault.py` | `TC-005`, `TC-014` | `Implemented` |
| `BR-003` | `FR-004`, `FR-005` | `graph_builder.py`, `orchestrator_service.py`, `AgentConfigModal.tsx` | `TC-004` | `Implemented` |
| `BR-004` | `FR-007`, `FR-008` | `mock_developer.py`, `main_coder.py`, `git_service.py` | `TC-006`, `TC-007`, `TC-015` | `Implemented` |
| `BR-005` | `FR-009` | `qa_engineer.py`, `graph_builder.py` | `TC-008` | `Implemented` |
| `BR-006` | `FR-010` | `security_reviewer.py`, `deterministic_sast.py` | `TC-009` | `Implemented` |
| `BR-007` | `FR-011`, `NFR-005` | `approval_engine.py`, `checkpointer.py`, `ApprovalCard.tsx` | `TC-001`, `TC-010` | `Implemented` |
| `BR-008` | `FR-004`, `FR-012` | `litellm_adapter.py`, `ollama_adapter.py`, `provider_resolver.py`, `token_tracker.py`, `analytics.py` | `TC-011`, `TC-013` | `Implemented` |
| `BR-009` | `FR-012`, `NFR-002`, `NFR-007` | `pre_llm_guardrail.py`, `tool_gate.py`, `limits.py`, `output_guardrail.py`, `high_risk_guard.py` | `TC-012` | `Implemented` |
| `BR-010` | `NFR-001`, `NFR-003`, `NFR-006` | `process_manager.py`, `main.py`, `session.py` | *(Enterprise backlog)* | `Partial` / `Not Implemented` |

## 4. User Acceptance Testing (UAT) Criteria

Before releasing any milestone to pilot users, the following UAT gates must be verified with authentic CLI/UI evidence:

1. **End-to-End Pipeline Gate**: Creating a new project via chat produces non-empty `docs/TECHNICAL_DESIGN.md` and test specs viewable in the Artifacts pane, pauses at Specification Approval, generates buildable code on approval, runs Agent 4 & Agent 5 when enabled, and allows ZIP download.
2. **Honest Skip Gate**: Disabling Agent 4 or Agent 5 produces explicit `SKIPPED` / `NOT_SCANNED` records and displays the High-Risk Release Warning banner—never `PASSED`.
3. **Safety Gate**: Adversarial prompt injection, `.env` file read attempts, and non-HTTPS/private-IP Git push targets are visibly blocked and logged.

## 5. Related Documents

- [02_SRS.md](./02_SRS.md) — Source functional and non-functional requirements
- [08_AI_GOVERNANCE_GUARDRAILS_AND_SECURITY.md](./08_AI_GOVERNANCE_GUARDRAILS_AND_SECURITY.md) — Security controls verified by `TC-009` and `TC-012`
- [12_AI_EVALUATION_AND_PERFORMANCE_BENCHMARKING.md](./12_AI_EVALUATION_AND_PERFORMANCE_BENCHMARKING.md) — AI quality & benchmark methodology
