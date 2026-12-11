# Business Requirements Document (BRD) — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-BRD-001` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built POC + Enterprise Target)` |
| **Git Baseline** | Branch `Independent-Agents` @ `f52a594` |
| **Last Updated** | `2026-12-11` |
| **Audience** | Executive Sponsors, Product Owners, Enterprise Architects, Engineering Leads |

## 1. Executive Summary

The **Autonomous AI Software Engineer (AAISE)** is a chat-first, multi-agent software engineering platform that automates end-to-end software delivery—from business requirements analysis and technical specification through mock vendor API simulation, main application coding, independent black-box QA testing, and static security auditing.

Unlike single-prompt code assistants, AAISE separates engineering responsibilities across **five specialized AI agents** coordinated by a **deterministic LangGraph orchestrator** (`src/infrastructure/orchestration/graph_builder.py`) with durable state persistence, configurable agent topologies, pre-/post-LLM safety guardrails, and mandatory human-in-the-loop (HITL) approval gates.

## 2. Business Problem Statement

Enterprise software teams face recurring delivery bottlenecks when building API-driven applications and third-party vendor integrations:

1. **Specification-to-Code Drift**: Requirements documents, technical designs, and test plans frequently fall out of sync with implementation.
2. **External Vendor Dependencies**: Engineering and QA teams are blocked waiting for third-party banking cores or vendor APIs that are unavailable or unstable in lower environments.
3. **Confirmation Bias in AI Code Generation**: Single-agent coding tools write and "test" their own code with full source visibility, masking integration defects and contract mismatches.
4. **Governance & Cost Risks**: Unbounded autonomous LLM loops risk runaway token consumption, prompt injection, secret leakage, and unapproved production changes.

## 3. Business Objectives

| ID | Business Objective | Target Outcome | Current POC Status |
| :--- | :--- | :--- | :--- |
| `BO-001` | Accelerate requirement-to-working-API delivery | Generate verified TDD, test specs, and runnable multi-file applications from natural-language requirements via chat | `Implemented` |
| `BO-002` | Decouple channel apps from external vendor dependencies | Provision isolated mock vendor APIs in a separate repository when third-party integrations are required | `Implemented` |
| `BO-003` | Enforce independent verification without bias | Separate coding agents from black-box QA (Agent 4) and read-only SAST security auditing (Agent 5) | `Implemented` |
| `BO-004` | Maintain human governance and operational safety | Require human approval on specifications and enforce pre-LLM guardrails, token/cost caps, and honest status reporting | `Implemented` |
| `BO-005` | Avoid LLM vendor lock-in | Support both local (Ollama) and cloud LLM providers (Gemini, Groq, OpenRouter, OpenAI, Anthropic, DeepSeek, Custom) via a unified gateway | `Implemented` |
| `BO-006` | Achieve enterprise production readiness | Support multi-user RBAC, enterprise RDBMS (PostgreSQL / SQL Server), and containerized sandbox execution | `Planned` |

## 4. Stakeholders & User Personas

| Persona | Role | Primary Interactions with AAISE |
| :--- | :--- | :--- |
| **Software Engineer / Tech Lead** | Primary Operator | Creates projects, submits requirements, reviews generated TDD/test specs, approves implementation gates, inspects diffs, downloads codebases |
| **QA Engineer** | Quality Verifier | Reviews automated black-box test specifications and Agent 4 HTTP test execution results, tracks defect remediation cycles |
| **Security Analyst / AppSec** | Governance Auditor | Reviews Agent 5 deterministic SAST + LLM security findings (CWE/OWASP) and approves/blocks release risk |
| **Platform Administrator** | Ops & Configuration | Configures LLM providers, API keys, token/cost caps, guardrail rules (`config/guardrails_config.json`), and runtime infrastructure |
| **Engineering Manager / Sponsor** | Decision Maker | Monitors token consumption, cost telemetry, and delivery progress via the Analytics & Telemetry dashboard |

## 5. Business Requirements (`BR-001` to `BR-010`)

| ID | Business Requirement | Priority | Status | Evidence / Primary Reference |
| :--- | :--- | :---: | :---: | :--- |
| `BR-001` | **Conversational Project Workspace**: Provide a chat-first web workspace to create/manage projects, upload requirements or ZIP codebases, stream agent progress, and inspect artifacts/diffs. | High | `Implemented` | `frontend/app/page.tsx`, `frontend/components/chat/ChatPanel.tsx`, `src/api/routes/projects.py` |
| `BR-002` | **Automated Specification & Test Design**: Analyze requirements to produce a Technical Design Document (TDD) and test specification before writing code. | Critical | `Implemented` | `src/application/agents/doc_reviewer.py` |
| `BR-003` | **Configurable Multi-Agent Topology**: Keep Agent 1 and Agent 3 mandatory while allowing projects to enable or disable optional agents (Agent 2 Mock Dev, Agent 4 QA, Agent 5 Security). | Critical | `Implemented` | `src/infrastructure/orchestration/graph_builder.py`, `src/api/routes/projects.py` |
| `BR-004` | **Dual-Repository Isolation**: Isolate external mock vendor services (`mock-vendor-api`) from core application code (`channel-app`) in independent local Git repositories. | High | `Implemented` | `src/infrastructure/git/git_service.py`, `src/application/agents/mock_developer.py`, `src/application/agents/main_coder.py` |
| `BR-005` | **Independent Black-Box QA & Remediation**: Execute automated HTTP contract tests against running services without source code access, feeding defects back into remediation loops. | High | `Implemented` | `src/application/agents/qa_engineer.py`, `src/infrastructure/orchestration/graph_builder.py` |
| `BR-006` | **Read-Only Security Auditing**: Inspect generated repositories for OWASP/CWE vulnerabilities via deterministic SAST and LLM review without modifying code directly. | Critical | `Implemented` | `src/application/agents/security_reviewer.py`, `src/application/agents/deterministic_sast.py` |
| `BR-007` | **Human-in-the-Loop Governance**: Pause autonomous workflows at defined gates (specification review, clarification) for explicit human approval or change requests. | Critical | `Implemented` | `src/infrastructure/orchestration/approval_engine.py`, `frontend/components/chat/ApprovalCard.tsx` |
| `BR-008` | **Provider-Agnostic LLM Management & Cost Visibility**: Route per-agent LLM calls across configurable cloud/local providers while tracking token usage, latency, and estimated cost. | High | `Implemented` | `src/infrastructure/llm/litellm_adapter.py`, `src/infrastructure/llm/provider_resolver.py`, `src/infrastructure/llm/token_tracker.py` |
| `BR-009` | **AI Safety Guardrails & Budget Enforcement**: Block prompt injection, malicious code requests, PII/secret exposure, and runaway token/cost loops before and after LLM invocation. | Critical | `Implemented` | `src/application/guardrails/pre_llm_guardrail.py`, `src/application/guardrails/output_guardrail.py`, `src/application/guardrails/limits.py` |
| `BR-010` | **Enterprise Production Hardening**: Provide user authentication/RBAC, containerized sandbox execution for generated apps, and production RDBMS deployment (PostgreSQL / SQL Server). | High | `Planned` | `src/api/main.py` (no auth middleware), `src/infrastructure/execution/process_manager.py` (host subprocess in POC), `src/infrastructure/db/session.py` (SQLite POC default) |

## 6. Project Scope

### 6.1 In-Scope (Current Enterprise POC Baseline)

- Five specialized runtime agents (`doc_reviewer`, `mock_developer`, `main_coder`, `qa_engineer`, `security_reviewer`) orchestrated by LangGraph (`src/infrastructure/orchestration/graph_builder.py`).
- Dual execution modes: **Unified Pipeline** and **Modular Agent** invocation (`src/api/routes/workflow.py`, `frontend/components/chat/ChatPanel.tsx`).
- Real-time Server-Sent Events (SSE) streaming chat UI with Artifacts, Code Diff, Test Results, Security, and Telemetry panes (`frontend/components/panes/`).
- Local Git repository initialization and commit management per project (`src/infrastructure/git/git_service.py`) with human-readable workspace directories (`src/domain/workspace_utils.py`).
- SQLite persistence via SQLAlchemy 2.x and Alembic migrations (`src/infrastructure/db/session.py`, `alembic/`).
- Pre-LLM guardrails, output guardrails, high-risk path protection, and project token/cost budget limits (`src/application/guardrails/`).
- Project ZIP import and codebase ZIP export (`src/api/routes/projects.py`).

### 6.2 Out-of-Scope (Current POC)

- Multi-tenant authentication, SSO/OAuth2, and role-based access control (`Not Implemented`).
- Remote Git hosting push/PR automation (GitHub, GitLab, Azure DevOps) (`Not Implemented`).
- Direct deployment to production cloud or banking core environments (`Not Implemented`).
- Full ephemeral Docker container isolation for every generated app build/run—current POC executes generated apps via `ProcessManager` local subprocesses (`src/infrastructure/execution/process_manager.py`), while Docker sandboxing remains a `Planned` enterprise control.

## 7. Assumptions, Dependencies & Constraints

- **LLM Connectivity**: Cloud execution requires valid API keys in `.env` (`GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, etc.); local execution requires a running Ollama instance at `OLLAMA_BASE_URL` (default `http://localhost:11434`).
- **Host Toolchains**: Building and running generated projects in the current POC requires the corresponding host SDKs (Python 3.11+, .NET SDK for C# projects, Node.js for TypeScript/Next.js projects, and Git).
- **Honest Status Policy**: Per platform governance, skipped optional agents (Agent 4 QA or Agent 5 Security) must never be reported as `PASSED`.

## 8. Success Criteria

| Criterion | Verification Basis |
| :--- | :--- |
| End-to-end spec -> code -> QA -> security workflow completes with durable DB state | Verified via workflow execution and persistence tests (`tests/unit/`, `tests/integration/`) |
| Disabled optional agents are cleanly bypassed without failing the pipeline | Verified via `tests/unit/test_graph_builder.py` |
| Guardrails block prompt injection, malicious requests, and budget exhaustion | Verified via `tests/unit/test_pre_llm_guardrail.py` and `src/application/guardrails/limits.py` |
| Generated artifacts and diffs are viewable and exportable from the UI | Verified via `GET /api/v1/projects/{project_id}/file` and `GET /api/v1/projects/{project_id}/download` |

*(Note: Quantitative SLA/latency benchmarks and LLM accuracy scores are not fabricated here; evaluation methodology and measurable baselines are tracked separately in `12_AI_EVALUATION_AND_PERFORMANCE_BENCHMARKING.md`.)*

## 9. Related Documents

- [README.md](./README.md) — Documentation index and status taxonomy
- [02_SRS.md](./02_SRS.md) — Functional and non-functional requirements mapped to `BR-001`..`BR-010`
- `docs/PROJECT_OVERVIEW.md` — Legacy high-level overview (note: references SQL Server target rather than SQLite POC default)
