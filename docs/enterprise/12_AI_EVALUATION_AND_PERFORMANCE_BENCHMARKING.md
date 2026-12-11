# AI Evaluation & Performance Benchmarking — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-EVAL-012` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified — Benchmarks Not Yet Executed)` |
| **Git Baseline** | Branch `Independent-Agents` @ `f52a594` |
| **Last Updated** | `2026-12-11` |
| **Audience** | AI Engineers, QA Leads, Platform Architects, FinOps Stakeholders |

## 1. Purpose

This document defines AAISE's as-built AI output quality controls, hallucination prevention mechanisms, real-time telemetry observability, and the standardized benchmarking methodology for future quantitative evaluations.

> **Evidence Integrity Notice**: Quantitative LLM accuracy percentages, P95 latency baselines, and concurrency throughput benchmarks have **not** been executed in this documentation baseline and are therefore marked `Not Verified`. No synthetic benchmark numbers are fabricated in this document.

## 2. Implemented AI Quality & Hallucination Controls

| Evaluation Dimension | Mechanism & Source File | How It Works | Status |
| :--- | :--- | :--- | :---: |
| **Spec-to-Test Alignment** | Agent 1 Automated Spec Cross-Check Critic (`src/application/agents/doc_reviewer.py`, `src/application/prompt_engine/wrapper.py`) | Evaluates 5 audit dimensions (Endpoint/Scope Fidelity, Data Model & Validation, Auth/Security Scope, TDD <-> Test Spec Alignment, Completeness/No Truncation) and auto-repairs TDD gaps before Human Approval | `Implemented` |
| **Code Compilation & Unit Truth** | Agent 3 Build & Unit Test Self-Healing (`src/application/agents/main_coder.py`) | Compiles generated code and runs unit tests up to 5 self-healing attempts; halts workflow (`build_success=False`) if build still fails so broken code never advances to QA | `Implemented` |
| **Black-Box Contract Truth** | Agent 4 Independent HTTP QA (`src/application/agents/qa_engineer.py`) | Executes real HTTP requests against live endpoints with created-ID chaining (`POST -> GET`) and zero source code visibility, preventing confirmation bias | `Implemented` |
| **Security Finding Grounding** | `OutputGuardrailService.validate_and_ground_security_audit` (`src/application/guardrails/output_guardrail.py`) + `deterministic_sast.py` | Filters out hallucinated LLM file paths not present on disk and merges zero-token deterministic SAST findings so missed vulnerabilities are preserved | `Implemented` |
| **Adversarial Safety Eval** | 6-Layer Red-Team Suite (`tests/unit/test_guardrails_redteam.py`) | Automated adversarial unit suite attacking prompt injection, PII, tool allowlists, budget caps, destructive code outputs, SSRF pushes, and drift alerts | `Implemented` |
| **Drift & Anomaly Detection** | Analytics Overview Alerts (`src/api/routes/analytics.py`) | Continuously computes `BUDGET_DRIFT` (>=80% token/cost cap), `QA_FAILURE_DRIFT` (<70% pass rate across >=2 runs), `GUARDRAIL_BLOCKED`, and open `CRITICAL`/`HIGH` `SECURITY_FINDINGS` | `Implemented` |

## 3. Token, Cost & Latency Telemetry Architecture

Every LLM invocation passing through `BaseAgent.execute_llm()` (`src/domain/agent_base.py`) records live performance telemetry via `TokenTrackerService` (`src/infrastructure/llm/token_tracker.py`):

- **Per-Invocation Metrics (`llm_invocations`, `token_usage`)**: `provider`, `model_name`, `prompt_tokens`, `completion_tokens`, `total_tokens`, `estimated_cost_usd` (derived from `config/llm_config.json`), `latency_ms`, and `success`.
- **UI Visibility**: Displayed per-agent in chat cards (`ChatPanel.tsx`), in the right-hand `TelemetryPanel.tsx`, and aggregated across projects in `AnalyticsDashboardModal.tsx` (`GET /api/v1/analytics/overview`, `GET /api/v1/analytics/tokens`).

## 4. Planned Quantitative Evaluation & Performance Benchmark Framework

To transition AAISE from POC to enterprise production, the following benchmark suites are defined as `Planned` / `Not Verified`:

| Benchmark ID | Dimension | Target Metric Definition | Baseline Status |
| :---: | :--- | :--- | :---: |
| `EVAL-001` | **End-to-End Task Completion Rate** | Percentage of golden SRS prompts reaching `QA PASSED` + `Security >= 80/100` within <= 2 remediation cycles | `Not Verified` (`Planned`) |
| `EVAL-002` | **First-Attempt Build Success Rate** | Percentage of Agent 3 syntheses compiling on Attempt 1 (without self-healing retries) across `.NET`, `FastAPI`, and `Next.js` | `Not Verified` (`Planned`) |
| `EVAL-003` | **Token Efficiency per Delivered Endpoint** | Mean total tokens and USD cost per generated CRUD/workflow endpoint across Gemini, Groq, OpenRouter, and Ollama | `Not Verified` (`Planned`) |
| `EVAL-004` | **API & SSE Dispatch Latency** | P50 / P95 response time of non-LLM FastAPI endpoints (`/health`, `/projects`, `/analytics/overview`) against the `< 200ms` NFR target | `Not Verified` (`Planned`) |
| `EVAL-005` | **Concurrent Project Throughput** | Max concurrent workflow runs before SQLite WAL write lock contention triggers (informing PostgreSQL migration sizing) | `Not Verified` (`Planned`) |

## 5. Related Documents

- [06_LLM_GATEWAY_AND_MODEL_MANAGEMENT.md](./06_LLM_GATEWAY_AND_MODEL_MANAGEMENT.md) — Pricing tables and budget caps
- [08_AI_GOVERNANCE_GUARDRAILS_AND_SECURITY.md](./08_AI_GOVERNANCE_GUARDRAILS_AND_SECURITY.md) — 6-layer guardrails and deterministic SAST
- [11_SOFTWARE_TEST_PLAN_AND_TEST_CASES.md](./11_SOFTWARE_TEST_PLAN_AND_TEST_CASES.md) — Automated test suite inventory
