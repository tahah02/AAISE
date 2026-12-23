# Autonomous AI Software Engineer (AAISE) — Master Enterprise Documentation

| Field | Value |
| :--- | :--- |
| **Document ID** | DOC-MASTER-000 |
| **Version** | 1.1.0 |
| **Status** | Current as-built reference for the remediation working tree |
| **Git Baseline** | Branch `Prod-Grade-Agents`; `evaluation/` contains the pre-remediation audit baseline |
| **Last Updated** | 2026-12-23 |
| **Source Suite** | `docs/enterprise/01_BRD.md` through `15_PROJECT_ROADMAP_AND_KNOWN_LIMITATIONS.md`. This master revision includes corrections that may differ from those source chapters. |

## Executive Overview

This document consolidates 15 enterprise sections and 10 Mermaid diagrams for the **Autonomous AI Software Engineer (AAISE)** platform. Its implementation statuses reflect the current `src/`, `frontend/`, `config/`, `alembic/`, `tests/`, and `.agents/` working tree after the P0–P2 remediation work. The `evaluation/` Markdown files remain the lead-provided pre-remediation audit and are intentionally not rewritten. Runtime evidence is recorded in `docs/HANDOVER_REPORT.md` and `docs/PROGRESS.md`; local verification includes backend tests, frontend tests, static checks, Docker sandbox tests, and live PostgreSQL migration tests where the required service is available.

### Current As-Built Correction Overlay

The following controls are implemented in the current branch and supersede older source-section wording that described them as planned: hardened Docker sandbox execution for generated applications, JWT/RBAC and project isolation, approval timeout escalation, semantic prompt-injection and output-leakage guardrails, structured observability, LLM rate limiting/circuit breaking and budget pause/resume, OpenAPI contract validation, PostgreSQL 16 support, deterministic Bandit/Semgrep SAST integration, and frontend Vitest/Playwright coverage. The default local mode remains trusted local execution with SQLite; PostgreSQL and Docker are supported options, while full platform deployment containers, cassette integration coverage, and live `samples/` demo evidence remain pending or out of scope.

## Table of Contents

1. [Business Requirements Document (BRD) — AAISE](#01-business-requirements-document-brd--aaise)
2. [Software Requirements Specification (SRS) — AAISE](#02-software-requirements-specification-srs--aaise)
3. [High-Level Design (HLD) — AAISE](#03-high-level-design-hld--aaise)
4. [Low-Level & Technical Design (LLD / TDD) — AAISE](#04-low-level--technical-design-lld--tdd--aaise)
5. [Multi-Agent Architecture & Orchestration — AAISE](#05-multi-agent-architecture--orchestration--aaise)
6. [LLM Gateway & Model Management — AAISE](#06-llm-gateway--model-management--aaise)
7. [Prompt Engineering, Rules & Skills — AAISE](#07-prompt-engineering-rules--skills--aaise)
8. [AI Governance, Guardrails & Security — AAISE](#08-ai-governance-guardrails--security--aaise)
9. [Database Design Document — AAISE](#09-database-design-document--aaise)
10. [API & Integration Specification — AAISE](#10-api--integration-specification--aaise)
11. [Software Test Plan & Test Cases — AAISE](#11-software-test-plan--test-cases--aaise)
12. [AI Evaluation & Performance Benchmarking — AAISE](#12-ai-evaluation--performance-benchmarking--aaise)
13. [Deployment & DevOps Guide — AAISE](#13-deployment--devops-guide--aaise)
14. [User & Administrator Manual — AAISE](#14-user--administrator-manual--aaise)
15. [Project Roadmap & Known Limitations — AAISE](#15-project-roadmap--known-limitations--aaise)

---

## 01. Business Requirements Document (BRD) — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-BRD-001` |
| **Version** | `1.0.0` |
| **Status** | `Current as-built POC with P0–P2 remediation controls` |
| **Git Baseline** | Branch `Prod-Grade-Agents`; `evaluation/` is the pre-remediation audit baseline |
| **Last Updated** | `2026-12-23` |
| **Audience** | Executive Sponsors, Product Owners, Enterprise Architects, Engineering Leads |

### 1. Executive Summary

The **Autonomous AI Software Engineer (AAISE)** is a chat-first, multi-agent software engineering platform that automates end-to-end software delivery—from business requirements analysis and technical specification through mock vendor API simulation, main application coding, independent black-box QA testing, and static security auditing.

Unlike single-prompt code assistants, AAISE separates engineering responsibilities across **five specialized AI agents** coordinated by a **deterministic LangGraph orchestrator** (`src/infrastructure/orchestration/graph_builder.py`) with durable state persistence, configurable agent topologies, pre-/post-LLM safety guardrails, and mandatory human-in-the-loop (HITL) approval gates.

### 2. Business Problem Statement

Enterprise software teams face recurring delivery bottlenecks when building API-driven applications and third-party vendor integrations:

1. **Specification-to-Code Drift**: Requirements documents, technical designs, and test plans frequently fall out of sync with implementation.
2. **External Vendor Dependencies**: Engineering and QA teams are blocked waiting for third-party banking cores or vendor APIs that are unavailable or unstable in lower environments.
3. **Confirmation Bias in AI Code Generation**: Single-agent coding tools write and "test" their own code with full source visibility, masking integration defects and contract mismatches.
4. **Governance & Cost Risks**: Unbounded autonomous LLM loops risk runaway token consumption, prompt injection, secret leakage, and unapproved production changes.

### 3. Business Objectives

| ID | Business Objective | Target Outcome | Current POC Status |
| :--- | :--- | :--- | :--- |
| `BO-001` | Accelerate requirement-to-working-API delivery | Generate verified TDD, test specs, and runnable multi-file applications from natural-language requirements via chat | `Implemented` |
| `BO-002` | Decouple channel apps from external vendor dependencies | Provision isolated mock vendor APIs in a separate repository when third-party integrations are required | `Implemented` |
| `BO-003` | Enforce independent verification without bias | Separate coding agents from black-box QA (Agent 4) and read-only SAST security auditing (Agent 5) | `Implemented` |
| `BO-004` | Maintain human governance and operational safety | Require human approval on specifications and enforce pre-LLM guardrails, token/cost caps, and honest status reporting | `Partial` |
| `BO-005` | Avoid LLM vendor lock-in | Support both local (Ollama) and cloud LLM providers (Gemini, Groq, OpenRouter, OpenAI, Anthropic, DeepSeek, Custom) via a unified gateway | `Implemented` |
| `BO-006` | Achieve enterprise production readiness | Support project-scoped RBAC, PostgreSQL migration, and hardened containerized execution for generated applications | `Partial` — platform deployment and cassette/demo evidence remain pending |

### 4. Stakeholders & User Personas

| Persona | Role | Primary Interactions with AAISE |
| :--- | :--- | :--- |
| **Software Engineer / Tech Lead** | Primary Operator | Creates projects, submits requirements, reviews generated TDD/test specs, approves implementation gates, inspects diffs, downloads codebases |
| **QA Engineer** | Quality Verifier | Reviews automated black-box test specifications and Agent 4 HTTP test execution results, tracks defect remediation cycles |
| **Security Analyst / AppSec** | Governance Auditor | Reviews Agent 5 deterministic SAST + LLM security findings (CWE/OWASP) and approves/blocks release risk |
| **Platform Administrator** | Ops & Configuration | Configures LLM providers, API keys, token/cost caps, guardrail rules (`config/guardrails_config.json`), and runtime infrastructure |
| **Engineering Manager / Sponsor** | Decision Maker | Monitors token consumption, cost telemetry, and delivery progress via the Analytics & Telemetry dashboard |

### 5. Business Requirements (`BR-001` to `BR-010`)

| ID | Business Requirement | Priority | Status | Evidence / Primary Reference |
| :--- | :--- | :---: | :---: | :--- |
| `BR-001` | **Conversational Project Workspace**: Provide a chat-first web workspace to create/manage projects, upload requirements or ZIP codebases, stream agent progress, and inspect artifacts/diffs. | High | `Implemented` | `frontend/app/page.tsx`, `frontend/components/chat/ChatPanel.tsx`, `src/api/routes/projects.py` |
| `BR-002` | **Automated Specification & Test Design**: Analyze requirements to produce a Technical Design Document (TDD) and test specification before writing code. | Critical | `Implemented` | `src/application/agents/doc_reviewer.py` |
| `BR-003` | **Configurable Multi-Agent Topology**: Keep Agent 1 and Agent 3 mandatory while allowing projects to enable or disable optional agents (Agent 2 Mock Dev, Agent 4 QA, Agent 5 Security). | Critical | `Implemented` | `src/infrastructure/orchestration/graph_builder.py`, `src/api/routes/projects.py` |
| `BR-004` | **Dual-Repository Isolation**: Isolate external mock vendor services (`mock-vendor-api`) from core application code (`channel-app`) in independent local Git repositories. | High | `Implemented` | `src/infrastructure/git/git_service.py`, `src/application/agents/mock_developer.py`, `src/application/agents/main_coder.py` |
| `BR-005` | **Independent Black-Box QA & Remediation**: Execute automated HTTP contract tests against running services without source code access, feeding defects back into remediation loops. | High | `Partial` | `src/application/agents/qa_engineer.py`, `src/infrastructure/orchestration/graph_builder.py` |
| `BR-006` | **Read-Only Security Auditing**: Inspect generated repositories for OWASP/CWE vulnerabilities via deterministic SAST and LLM review without modifying code directly. | Critical | `Implemented` | `src/application/agents/security_reviewer.py`, `src/application/agents/deterministic_sast.py` |
| `BR-007` | **Human-in-the-Loop Governance**: Pause autonomous workflows at defined gates (specification review, clarification) for explicit human approval or change requests. | Critical | `Partial` | `src/infrastructure/orchestration/approval_engine.py`, `frontend/components/chat/ApprovalCard.tsx` |
| `BR-008` | **Provider-Agnostic LLM Management & Cost Visibility**: Route per-agent LLM calls across configurable cloud/local providers while tracking token usage, latency, and estimated cost. | High | `Implemented` | `src/infrastructure/llm/litellm_adapter.py`, `src/infrastructure/llm/provider_resolver.py`, `src/infrastructure/llm/token_tracker.py` |
| `BR-009` | **AI Safety Guardrails & Budget Enforcement**: Block prompt injection, malicious code requests, PII/secret exposure, and runaway token/cost loops before and after LLM invocation. | Critical | `Implemented` | `src/application/guardrails/pre_llm_guardrail.py`, `src/application/guardrails/output_guardrail.py`, `src/application/guardrails/limits.py` |
| `BR-010` | **Enterprise Production Hardening**: Provide user authentication/RBAC, containerized sandbox execution for generated apps, and production RDBMS deployment (PostgreSQL / SQL Server). | High | `Partial` | JWT/RBAC, Docker sandbox mode, and PostgreSQL 16 migration are implemented; full platform deployment and SQL Server validation remain future work. |

### 6. Project Scope

#### 6.1 In-Scope (Current Enterprise POC Baseline)

- Five specialized runtime agents (`doc_reviewer`, `mock_developer`, `main_coder`, `qa_engineer`, `security_reviewer`) orchestrated by LangGraph (`src/infrastructure/orchestration/graph_builder.py`).
- Dual execution modes: **Unified Pipeline** and **Modular Agent** invocation (`src/api/routes/workflow.py`, `frontend/components/chat/ChatPanel.tsx`).
- Real-time Server-Sent Events (SSE) streaming chat UI with Artifacts, Code Diff, Test Results, Security, and Telemetry panes (`frontend/components/panes/`).
- Local Git repository initialization and commit management per project (`src/infrastructure/git/git_service.py`) with human-readable workspace directories (`src/domain/workspace_utils.py`).
- SQLite persistence via SQLAlchemy 2.x and Alembic migrations (`src/infrastructure/db/session.py`, `alembic/`), with a verified PostgreSQL 16 path and migration utility (`docker-compose.yml`, `scripts/migrate_sqlite_to_postgres.py`).
- Pre-LLM guardrails, output guardrails, high-risk path protection, and project token/cost budget limits (`src/application/guardrails/`).
- Project ZIP import and codebase ZIP export (`src/api/routes/projects.py`).

#### 6.2 Out-of-Scope (Current POC)

- SSO/OAuth2 and tenant administration beyond project-scoped JWT/RBAC (`Planned`). JWT authentication, four roles, project isolation, and admin bootstrap are implemented.
- Remote pull-request automation (`Not Implemented`). Guarded, user-triggered HTTPS Git push is `Implemented` through the chat workflow. See `src/api/routes/workflow.py` and `src/infrastructure/git/git_service.py`.
- Direct deployment to production cloud or banking core environments (`Not Implemented`).
- Full platform deployment containerization (`Planned`). Generated application builds, tests, and QA services support hardened Docker sandbox mode; trusted local execution remains the default local-development mode.

### 7. Assumptions, Dependencies & Constraints

- **LLM Connectivity**: Cloud execution requires valid API keys in `.env` (`GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, etc.); local execution requires a running Ollama instance at `OLLAMA_BASE_URL` (default `http://localhost:11434`).
- **Host Toolchains**: Building and running generated projects in the current POC requires the corresponding host SDKs (Python 3.11+, .NET SDK for C# projects, Node.js for TypeScript/Next.js projects, and Git).
- **Honest Status Policy**: Per platform governance, skipped optional agents (Agent 4 QA or Agent 5 Security) must never be reported as `PASSED`.

### 8. Success Criteria

| Criterion | Verification Basis |
| :--- | :--- |
| End-to-end spec -> code -> QA -> security workflow completes with durable DB state | Verified via workflow execution and persistence tests (`tests/unit/`, `tests/integration/`) |
| Disabled optional agents are cleanly bypassed without failing the pipeline | Verified via `tests/unit/test_graph_builder.py` |
| Guardrails block prompt injection, malicious requests, and budget exhaustion | Verified via `tests/unit/test_pre_llm_guardrail.py` and `src/application/guardrails/limits.py` |
| Generated artifacts and diffs are viewable and exportable from the UI | Verified via `GET /api/v1/projects/{project_id}/file` and `GET /api/v1/projects/{project_id}/download` |

*(Note: Quantitative SLA/latency benchmarks and LLM accuracy scores are not fabricated here; evaluation methodology and measurable baselines are tracked separately in `12_AI_EVALUATION_AND_PERFORMANCE_BENCHMARKING.md`.)*

### 9. Related Documents

- [README.md](./README.md) — Documentation index and status taxonomy
- [02_SRS.md](./02_SRS.md) — Functional and non-functional requirements mapped to `BR-001`..`BR-010`
- `docs/PROJECT_OVERVIEW.md` — Current high-level overview for the local SQLite default, PostgreSQL path, sandbox modes, and remaining scope

---

## 02. Software Requirements Specification (SRS) — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-SRS-002` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Prod-Grade-Agents`; current remediation working tree |
| **Last Updated** | `2026-12-11` |
| **Audience** | Software Architects, Backend/Frontend Engineers, QA Engineers, Security Auditors |

### 1. Purpose & Scope

This Software Requirements Specification defines the as-built **Functional Requirements (`FR-*`)**, **Non-Functional Requirements (`NFR-*`)**, external interface contracts, and system constraints for the **Autonomous AI Software Engineer (AAISE)** platform.

Where legacy design documents (`docs/REQUIREMENTS.md`, `docs/PROJECT_OVERVIEW.md`) differ from the current repository implementation, this SRS documents the actual codebase state and explicitly highlights the variance.

### 2. System Context & Technology Baseline

| Layer | As-Built Technology | Evidence |
| :--- | :--- | :--- |
| **Backend API** | Python 3.11+, FastAPI, Pydantic v2 (`API_VERSION = 0.1.0`) | `src/api/main.py`, `src/infrastructure/config.py` |
| **Orchestration** | LangGraph state graph + durable SQLite/SQLAlchemy checkpointer | `src/infrastructure/orchestration/graph_builder.py`, `src/infrastructure/orchestration/checkpointer.py` |
| **LLM Gateway** | LiteLLM + native Ollama adapter, JSON-driven provider config | `src/infrastructure/llm/litellm_adapter.py`, `src/infrastructure/llm/ollama_adapter.py`, `config/llm_config.json` |
| **Frontend UI** | Next.js `16.4.6` (App Router), React `19.3.0`, TypeScript 5, Tailwind CSS 4, Lucide React | `frontend/package.json` |
| **Database** | SQLite by default (`sqlite:///./data/aaise.db`), with PostgreSQL 16 support and Alembic migrations | `src/infrastructure/db/session.py`, `src/infrastructure/db/models.py`, `alembic/`, `docker-compose.yml` |
| **Version Control** | Local Git repositories per project (`channel-app`, optional `mock-vendor-api`) | `src/infrastructure/git/git_service.py` |
| **Process Runtime** | Trusted local subprocess mode by default; fail-closed Docker sandbox mode for generated builds, tests, and QA services | `src/infrastructure/execution/process_manager.py`, `src/infrastructure/execution/docker_sandbox.py` |

> **Variance Note vs. Legacy Docs**:
>
> 1. `AGENTS.md` and `docs/PROJECT_OVERVIEW.md` mention `Recharts`, but `Recharts` is not installed in `frontend/package.json`.
> 2. Legacy requirement documents mention SQL Server and Docker as targets. The current branch keeps SQLite/trusted-local mode as the local default, but adds a live-verified PostgreSQL 16 path and hardened Docker sandbox mode for generated application execution.

### 3. Functional Requirements (`FR-001` to `FR-012`)

#### 3.1 Project Lifecycle, Chat & Workspace Management

| ID | Requirement | Parent BR | Status | Source Evidence |
| :--- | :--- | :---: | :---: | :--- |
| `FR-001` | **Project Lifecycle & Workspace Provisioning**: Create, list, and delete projects with human-readable workspace directories (`workspace/<Slug>_<short_id>`) and backward compatibility for legacy UUID directories. | `BR-001` | `Implemented` | `src/api/routes/projects.py`, `src/domain/workspace_utils.py` |
| `FR-002` | **File Viewing, ZIP Import & Codebase Export**: View individual project files with sensitive-path blocking, import ZIP codebases through the workflow, and download filtered workspace archives. The ZIP exporter excludes selected directories and has no equivalent sensitive-file filter. | `BR-001` | `Partial` | `src/api/routes/projects.py`, `src/application/guardrails/high_risk_guard.py` |
| `FR-003` | **Conversational Chat & Intent Routing**: Accept natural-language requirements, classify user intent (greeting, Q&A, clarification, pipeline run, modular agent trigger, approval/resume), and persist conversation history across sessions. | `BR-001` | `Implemented` | `src/application/routing/intent_classifier.py`, `src/application/chat/chat_service.py`, `src/api/routes/workflow.py` |

#### 3.2 Configurable Multi-Agent Topology & Orchestration

| ID | Requirement | Parent BR | Status | Source Evidence |
| :--- | :--- | :---: | :---: | :--- |
| `FR-004` | **Per-Project Agent Configuration**: Allow enabling/disabling optional agents (Agent 2 Mock Dev, Agent 4 QA, Agent 5 Security) and selecting per-agent LLM provider/model overrides while keeping Agent 1 and Agent 3 mandatory. | `BR-003`, `BR-008` | `Implemented` | `src/api/routes/projects.py`, `src/infrastructure/db/models.py`, `frontend/components/AgentConfigModal.tsx` |
| `FR-005` | **Unified Pipeline & Modular Agent Execution**: Support both end-to-end LangGraph pipeline execution and targeted individual agent execution from the chat workspace, streaming live events via SSE. | `BR-003` | `Implemented` | `src/infrastructure/orchestration/graph_builder.py`, `src/application/orchestration/orchestrator_service.py`, `src/api/routes/workflow.py` |

#### 3.3 Specialized Agent Capabilities

| ID | Requirement | Parent BR | Status | Source Evidence |
| :--- | :--- | :---: | :---: | :--- |
| `FR-006` | **Specification & Defect Analysis (Agent 1)**: Ingest requirements, clarify target framework when ambiguous, generate `docs/TECHNICAL_DESIGN.md` and test specifications (e.g., `docs/XUNIT_TEST_SPEC.md` / pytest specs), self-audit spec alignment, and translate QA/Security findings into remediation instructions. | `BR-002` | `Implemented` | `src/application/agents/doc_reviewer.py`, `src/application/prompt_engine/vault.py`, `frontend/components/chat/ClarificationCard.tsx` |
| `FR-007` | **Mock Vendor API Generation (Agent 2 — Optional)**: When enabled, initialize `mock-vendor-api`, generate deterministic mock endpoints for external vendor contracts, and commit changes. When disabled, bypass mock provisioning completely. | `BR-003`, `BR-004` | `Implemented` | `src/application/agents/mock_developer.py`, `src/infrastructure/git/git_service.py` |
| `FR-008` | **Channel Application Implementation (Agent 3 — Mandatory)**: Initialize `channel-app`, generate multi-file application code adhering to the approved TDD across supported stacks (Python/FastAPI, C#/.NET Core, TypeScript/Next.js), run stack-specific build or configuration checks, and commit changes. | `BR-004` | `Implemented` | `src/application/agents/main_coder.py`, `src/infrastructure/git/git_service.py` |
| `FR-009` | **Independent QA & Remediation (Agent 4, optional)**. Runs live HTTP contract checks and can supplement .NET runs with xUnit results. Failed QA can trigger bounded remediation. Disabled QA is recorded as `SKIPPED`. A live startup failure can carry planned cases into the report, so its reported counts do not establish execution. | `BR-005` | `Partial` | `src/application/agents/qa_engineer.py`, `src/infrastructure/orchestration/graph_builder.py` |
| `FR-010` | **Read-Only Security Auditing (Agent 5 — Optional)**: When enabled, run deterministic SAST pattern scanning (`deterministic_sast.py`) combined with LLM security review (`security_reviewer.py`) in strictly read-only mode to detect OWASP/CWE vulnerabilities and report severity/remediation advice. | `BR-006` | `Implemented` | `src/application/agents/security_reviewer.py`, `src/application/agents/deterministic_sast.py`, `frontend/components/panes/SecurityReportTable.tsx` |

#### 3.4 Governance, Guardrails & Telemetry

| ID | Requirement | Parent BR | Status | Source Evidence |
| :--- | :--- | :---: | :---: | :--- |
| `FR-011` | **Human-in-the-Loop Approval Gates**. Persists approval requests and handles approval or revision. The current orchestrator can infer specification approval from an existing TDD when no revision was requested, so explicit approval is not enforced on every coding path. | `BR-007` | `Partial` | `src/application/orchestration/orchestrator_service.py`, `src/infrastructure/orchestration/approval_engine.py`, `src/api/routes/workflow.py` |
| `FR-012` | **Pre-/Post-LLM Guardrails, Budget Enforcement & Telemetry**: Enforce pre-LLM jailbreak/malicious/PII/domain filters (`config/guardrails_config.json`), post-LLM secret redaction, per-project token/cost caps (`limits.py`), and expose usage/cost/drift analytics via API and UI modals. | `BR-008`, `BR-009` | `Implemented` | `src/application/guardrails/`, `src/api/routes/analytics.py`, `src/infrastructure/llm/token_tracker.py`, `frontend/components/AnalyticsDashboardModal.tsx` |

### 4. Non-Functional Requirements (`NFR-001` to `NFR-008`)

| ID | Category | Requirement | Status | Source Evidence & Notes |
| :--- | :--- | :--- | :---: | :--- |
| `NFR-001` | **Execution Sandboxing** | Generated builds, mock servers, and test targets should run in isolated Docker containers with CPU/memory/network quotas. | `Implemented` | `AAISE_EXECUTION_MODE=docker` uses digest-pinned, non-root, read-only containers, resource limits, isolated networks, loopback proxy ingress, and orphan cleanup. Trusted local mode remains an explicit development option. |
| `NFR-002` | **Secrets & Path Security** | No plain-text provider API keys in database tables or Git commits; block traversal/sensitive file access (`.env`, `.git`, private keys). | `Implemented` | `src/infrastructure/config.py` (env-based keys), `src/application/guardrails/high_risk_guard.py`, `src/application/guardrails/output_guardrail.py` |
| `NFR-003` | **Authentication & RBAC** | Protect API endpoints with enterprise authentication (JWT/OAuth2) and role-based permissions. | `Implemented` | HS256 JWT auth, PBKDF2 password hashing, four roles, project isolation, bootstrap hardening, route protection, and workflow-bound SSE tickets are implemented. SSO/OAuth2 is future scope. |
| `NFR-004` | **Real-Time Responsiveness** | Stream workflow status, chat updates, and approval prompts to the web UI in real time via SSE. | `Implemented` | `src/api/routes/workflow.py`, `frontend/components/chat/ChatPanel.tsx`, `frontend/lib/api.ts` |
| `NFR-005` | **Durability & Crash Recovery** | Persist projects, conversations, workflow runs, checkpoints, approvals, LLM invocations, and token usage durably to relational storage. | `Implemented` | `src/infrastructure/db/models.py`, `src/infrastructure/orchestration/checkpointer.py` |
| `NFR-006` | **Database Portability** | Support SQLite for local POC while preserving SQLAlchemy 2.x / Alembic compatibility for PostgreSQL and SQL Server enterprise deployments. | `Partial` | SQLite remains the local default; PostgreSQL 16 migrations, locking, CRUD, analytics, and SQLite-to-PostgreSQL transfer have been live-verified. SQL Server remains unverified. |
| `NFR-007` | **Runaway Loop Protection** | Enforce configurable workflow timeout, graph recursion limits, and per-project token/cost ceilings (`AAISE_MAX_PROJECT_TOKENS`, `AAISE_MAX_PROJECT_COST_USD`, `AAISE_GRAPH_RECURSION_LIMIT`, `AAISE_WORKFLOW_TIMEOUT_SECONDS`). | `Implemented` | `src/application/guardrails/limits.py` |
| `NFR-008` | **Clean Modular Architecture** | Organize backend into Domain, Ports, Application, Infrastructure, and API layers with Pydantic v2 schemas and strict type hints. `src/domain/agent_base.py` still imports infrastructure and SQLAlchemy. | `Partial` | `src/domain/`, `src/ports/`, `src/application/`, `src/infrastructure/`, `src/api/` |

### 5. External Interface Requirements

#### 5.1 User Interface

- Web application served on port `8080` (`frontend/package.json`: `next dev -p 8080`) with three-pane IDE-style layout: Project Sidebar (`frontend/components/sidebar/ProjectSidebar.tsx`), Conversational Chat & Activity Stream (`frontend/components/chat/ChatPanel.tsx`), and Right Inspector (`Artifacts`, `Code Diff`, `Test Results`, `Security`, `Telemetry` in `frontend/components/panes/`).

#### 5.2 Backend REST & Streaming API

- FastAPI service mounted under `/api/v1` (`src/api/main.py`) exposing four router groups:
  - `health`: `src/api/routes/health.py`
  - `projects`: `src/api/routes/projects.py`
  - `workflow`: `src/api/routes/workflow.py`
  - `analytics`: `src/api/routes/analytics.py`
- CORS origins configured in `src/infrastructure/config.py` (`localhost:3000`, `127.0.0.1:3000`, `localhost:8080`, `127.0.0.1:8080`).

#### 5.3 External Services & Tool Integrations

- **Cloud LLM APIs**: Google Gemini, Groq, OpenRouter, OpenAI, Anthropic, DeepSeek, and Custom OpenAI-compatible endpoints via LiteLLM (`src/infrastructure/llm/litellm_adapter.py`).
- **Local LLM Runtime**: Ollama HTTP API at `OLLAMA_BASE_URL` (`src/infrastructure/llm/ollama_adapter.py`).
- **Git CLI**: Local Git subprocess operations (`src/infrastructure/git/git_service.py`).

### 6. Requirements Traceability Summary (`BR` -> `FR` / `NFR`)

| Business Req | Mapped Functional & Non-Functional Requirements | Implementation Coverage |
| :--- | :--- | :--- |
| `BR-001` | `FR-001`, `FR-002`, `FR-003`, `NFR-004` | `Partial` |
| `BR-002` | `FR-006` | `Implemented` |
| `BR-003` | `FR-004`, `FR-005`, `FR-007` | `Implemented` |
| `BR-004` | `FR-007`, `FR-008` | `Implemented` |
| `BR-005` | `FR-009` | `Partial` |
| `BR-006` | `FR-010` | `Implemented` |
| `BR-007` | `FR-011`, `NFR-005` | `Partial` |
| `BR-008` | `FR-004`, `FR-012` | `Implemented` |
| `BR-009` | `FR-012`, `NFR-002`, `NFR-007` | `Implemented` |
| `BR-010` | `NFR-001`, `NFR-003`, `NFR-006` | `Partial` / `Planned` |

*(Detailed `FR`/`NFR` -> `TC-*` test case traceability will be completed in `11_SOFTWARE_TEST_PLAN_AND_TEST_CASES.md`.)*

### 7. Related Documents

- [README.md](./README.md) — Suite index and status conventions
- [01_BRD.md](./01_BRD.md) — Business objectives, scope, and business requirements
- `docs/REQUIREMENTS.md` — Legacy baseline requirements specification

---

## 03. High-Level Design (HLD) — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-HLD-003` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Prod-Grade-Agents`; current remediation working tree |
| **Last Updated** | `2026-12-11` |
| **Audience** | Enterprise Architects, Tech Leads, Platform Engineers, Security Reviewers |

### 1. Architectural Vision & Style

The **Autonomous AI Software Engineer (AAISE)** is implemented as a **Modular Monolith** following **Clean / Hexagonal Architecture (Ports and Adapters)** (`src/domain/`, `src/ports/`, `src/application/`, `src/infrastructure/`, `src/api/`), paired with a decoupled **Next.js App Router** web client (`frontend/`).

Key architectural tenets:

1. **Deterministic Orchestration**: The central LangGraph state machine (`src/infrastructure/orchestration/graph_builder.py`) controls transitions, retries, and approval pauses deterministically; it is **not** an LLM agent.
2. **Dynamic Configurable Topology**: Agents 1 and 3 are mandatory; Agents 2, 4, and 5 are toggled per project (`ProjectAgentConfigORM`) and dynamically routed via conditional graph edges.
3. **Defense-in-Depth Guardrails**: Six guardrail layers wrap user prompts, tool access, token/cost caps, generated code outputs, high-risk Git/file operations, and drift monitoring (`src/application/guardrails/`).
4. **Dual-Repository Isolation**: Generated projects keep `mock-vendor-api` and `channel-app` in separate local Git repositories (`src/infrastructure/git/git_service.py`).

### 2. System Architecture Diagram

*Diagram Scope: **As-Built** (`Prod-Grade-Agents current remediation working tree`), with planned enterprise target components explicitly labeled `(Planned)`.*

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
        ProcMgr["ProcessManager Runtime (process_manager.py)"]
        DockerRuntime["Hardened Docker Sandbox (docker_sandbox.py)"]
    end

    subgraph Storage["Persistence & External Services"]
        SQLite["SQLite Local DB (./data/aaise.db)"]
        EnterpriseDB["PostgreSQL 16 (Supported) / SQL Server (Future)"]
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
    SQLite -.->|"Migration Path"| EnterpriseDB
    ProcMgr --> DockerRuntime
```

**Source Verification References**:

- Presentation: `frontend/app/page.tsx`, `frontend/lib/api.ts`
- API Layer: `src/api/main.py`, `src/api/routes/projects.py`, `src/api/routes/workflow.py`, `src/api/routes/analytics.py`, `src/api/routes/health.py`
- Application Layer: `src/application/routing/intent_classifier.py`, `src/application/guardrails/`, `src/application/orchestration/orchestrator_service.py`, `src/application/agents/`, `src/application/prompt_engine/vault.py`
- Infrastructure Layer: `src/infrastructure/orchestration/graph_builder.py`, `src/infrastructure/orchestration/checkpointer.py`, `src/infrastructure/orchestration/approval_engine.py`, `src/infrastructure/llm/`, `src/infrastructure/git/git_service.py`, `src/infrastructure/execution/process_manager.py`, `src/infrastructure/db/session.py`

### 3. Data Flow Diagram (DFD — Level 1)

*Diagram Scope: **As-Built** (`Prod-Grade-Agents current remediation working tree`). Shows how user requirements, artifacts, test requests, and telemetry flow across processes and data stores.*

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

### 4. Layer Responsibilities & Boundary Rules

| Layer | Directory | Responsibility | As-Built Compliance Status |
| :--- | :--- | :--- | :---: |
| **Domain Core** | `src/domain/` | Enums, exceptions, domain models, `WorkflowState`, text/workspace utilities, `BaseAgent` | `Partial` *(see LLD note: `agent_base.py` imports SQLAlchemy `Session` and LLM infrastructure directly)* |
| **Ports** | `src/ports/` | Runtime-checkable Python `Protocol` contracts (`IAgent`, `ILLMGateway`, `IGitService`) | `Implemented` |
| **Application** | `src/application/` | Five agents, deterministic SAST, 6-layer guardrails, intent routing, prompt vault, `OrchestratorService` | `Implemented` |
| **Infrastructure** | `src/infrastructure/` | SQLAlchemy 2.x models/session, LangGraph graph/checkpointer/approvals, LiteLLM/Ollama adapters, Git CLI, `ProcessManager` | `Implemented` |
| **API Adapters** | `src/api/` | FastAPI app factory, CORS middleware, `/api/v1` REST and SSE routers | `Implemented` |
| **Frontend** | `frontend/` | Next.js App Router 3-pane IDE UI, SSE streaming client, configuration & analytics modals | `Implemented` |

### 5. Architecture Decision Records Summary (`ADR-001` to `ADR-008`)

Decisions are originally recorded in `docs/DECISIONS.md`. The table below reconciles each ADR with its **as-built** status in the current codebase:

| ADR ID | Decision Summary | Original Status | As-Built Status | Variance / Implementation Note |
| :--- | :--- | :---: | :---: | :--- |
| `ADR-001` | Modular Monolith with Clean / Hexagonal Architecture | Accepted | `Implemented` | `src/domain/`, `src/ports/`, `src/application/`, `src/infrastructure/`, `src/api/` |
| `ADR-002` | Dual-Repository Model (`mock-vendor-api` + `channel-app`) | Accepted | `Implemented` | Enforced in `src/infrastructure/git/git_service.py` with `GitReleaseManifestORM` |
| `ADR-003` | Strict Black-Box QA Isolation for Agent 4 | Accepted | `Implemented` | Enforced via `ToolGatePolicy` (`src/application/guardrails/tool_gate.py`) and HTTP-only execution in `qa_engineer.py` |
| `ADR-004` | Durable LangGraph Checkpointing via Relational DB | Accepted | `Implemented` | Implemented on SQLite (`WorkflowCheckpointORM` in `checkpointer.py`), portable to SQL Server/PostgreSQL |
| `ADR-005` | Sandboxed Code Execution via Docker | Accepted | `Implemented` | Hardened Docker mode is available through `AAISE_EXECUTION_MODE=docker`; trusted local execution remains the explicit local-development fallback. |
| `ADR-006` | Dedicated Per-Agent LLM Model Selection | Accepted | `Implemented` | Configured via `config/llm_config.json` and per-project overrides in `ProjectAgentConfigORM` |
| `ADR-007` | Dynamic Multi-Agent Orchestration & Configurability | Accepted | `Implemented` | Conditional routing in `graph_builder.py` with honest `SKIPPED` / `NOT_SCANNED` reporting |
| `ADR-008` | SQLite for POC Persistence | Accepted | `Implemented` | `sqlite:///./data/aaise.db` with WAL mode & `PRAGMA foreign_keys=ON` (`session.py`) |

### 6. Related Documents

- [02_SRS.md](./02_SRS.md) — Requirements baseline mapped to these architectural layers
- [04_LLD_TDD.md](./04_LLD_TDD.md) — Detailed module contracts, class diagrams, and execution sequence
- [05_MULTI_AGENT_ARCHITECTURE_AND_ORCHESTRATION.md](./05_MULTI_AGENT_ARCHITECTURE_AND_ORCHESTRATION.md) — LangGraph node topology and retry mechanics
- `docs/DECISIONS.md` — Full original ADR prose

---

## 04. Low-Level & Technical Design (LLD / TDD) — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-LLD-004` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Prod-Grade-Agents`; current remediation working tree |
| **Last Updated** | `2026-12-11` |
| **Audience** | Backend Engineers, Frontend Engineers, Architects, Code Reviewers |

### 1. Purpose

This document specifies the internal module contracts, Python `Protocol` ports, domain entities, `WorkflowState` schema, execution sequence, frontend component hierarchy, and verified technical debt of the **AAISE** platform.

### 2. End-to-End Execution Sequence Diagram

*Diagram Scope: **As-Built** (`Prod-Grade-Agents current remediation working tree`). Traces a Unified Pipeline run where the user explicitly approves the specification. See `FR-011` for the existing-TDD path.*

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

### 3. Core Port Contracts (`src/ports/`)

All external boundaries are typed as `@runtime_checkable` Python `Protocol` classes with Pydantic v2 DTOs:

#### 3.1 `IAgent` (`src/ports/agent.py`)

| Type / Method | Signature / Fields | Purpose |
| :--- | :--- | :--- |
| `AgentContext` | `project_id: UUID`, `task_id: UUID`, `agent_execution_id: UUID`, `workspace_path: str`, `target_framework: str = "fastapi"`, `additional_metadata: dict[str, Any]` | Immutable execution envelope passed into each agent |
| `AgentResult` | `success: bool`, `summary: str`, `artifacts_created: list[str]`, `metadata: dict[str, Any]`, `error_message: str \| None` | Standardized agent execution return payload |
| `IAgent.execute` | `async def execute(self, context: AgentContext, input_text: str) -> AgentResult` | Contract implemented by all 5 agents via `BaseAgent` |

#### 3.2 `ILLMGateway` (`src/ports/llm_gateway.py`)

| Type / Method | Key Fields / Signature | Purpose |
| :--- | :--- | :--- |
| `LLMRequest` | `provider`, `model`, `messages`, `tools`, `response_schema`, `temperature=0.2`, `max_tokens`, `timeout_seconds=60.0`, `max_retries=2`, `fallback_provider`, `fallback_model` | Provider-agnostic completion request |
| `LLMResponse` | `provider`, `model`, `content`, `tool_calls`, `usage: TokenUsage`, `latency_ms`, `finish_reason` | Normalized completion output with cost/token metadata |
| `ILLMGateway.complete` | `async def complete(self, request: LLMRequest) -> LLMResponse` | Implemented by `LiteLLMAdapter` and `OllamaAdapter` |
| `ILLMGateway.list_models` | `async def list_models(self, provider: LLMProvider) -> list[str]` | Discovers available models per provider |

#### 3.3 `IGitService` (`src/ports/git_service.py`)

Defines local Git lifecycle operations per `(project_id, repo_type)`:

- `initialize_repository`, `get_repository_path`
- `create_branch`, `checkout_branch`, `merge_branch`
- `commit_changes`, `get_current_commit_hash`
- `create_release_manifest`, `push_to_remote`

Implemented concretely by `LocalGitService` in `src/infrastructure/git/git_service.py`.

### 4. Domain Layer Design (`src/domain/`)

#### 4.1 `BaseAgent` Execution Pipeline (`src/domain/agent_base.py`)

Every concrete agent inherits from `BaseAgent(ABC, IAgent)` and routes LLM calls through `execute_llm(...)`, which enforces a deterministic 5-step sequence:

1. **Provider Resolution**: Calls `self.resolver.resolve_agent_config(session, project_id, agent)` (`src/infrastructure/llm/provider_resolver.py`).
2. **Budget Enforcement**: Calls `ExecutionLimitsGuard.check_token_budget(self.db, context.project_id)` (`src/application/guardrails/limits.py`).
3. **Least-Privilege Tool Filtering**: Calls `ToolGatePolicy.filter_allowed_tools(self.agent_type, tools)` (`src/application/guardrails/tool_gate.py`).
4. **Gateway Completion**: Invokes `await adapter.complete(LLMRequest(...))` with primary + fallback provider/model.
5. **Telemetry Persistence**: Records tokens, cost, and latency via `TokenTrackerService.record_invocation(...)` (`src/infrastructure/llm/token_tracker.py`).

#### 4.2 `WorkflowState` Schema (`src/domain/workflow_state.py`)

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
3. **Execution Mode Selection**: `src/infrastructure/execution/process_manager.py` supports explicit trusted local execution and fail-closed Docker sandbox execution. Docker mode is the isolation path for generated builds, tests, and QA services; local mode remains a deliberate development option.

## 8. Related Documents

- [03_HLD.md](./03_HLD.md) — System architecture, DFD, and ADR reconciliation
- [05_MULTI_AGENT_ARCHITECTURE_AND_ORCHESTRATION.md](./05_MULTI_AGENT_ARCHITECTURE_AND_ORCHESTRATION.md) — Deep dive into LangGraph nodes, state machine, and retry loops
- [09_DATABASE_DESIGN.md](./09_DATABASE_DESIGN.md) — Full ORM schema and ERD

---

## 05. Multi-Agent Architecture & Orchestration — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-MAO-005` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Prod-Grade-Agents`; current remediation working tree |
| **Last Updated** | `2026-12-11` |
| **Audience** | AI Engineers, Platform Architects, Backend Engineers, QA Leads |

### 1. Architectural Principle: Deterministic Orchestrator + Five Specialized Agents

The AAISE orchestration core (`src/infrastructure/orchestration/graph_builder.py`, `src/application/orchestration/orchestrator_service.py`) is a **deterministic LangGraph state machine**, not an LLM agent. It owns state persistence, conditional routing, human approval pauses, honest skip recording, and retry bounds.

| Agent | Role & Scope | Mandatory / Optional | Primary Module | Repository / Tool Boundary |
| :--- | :--- | :---: | :--- | :--- |
| **Agent 1** | Documentation Reviewer & Defect Manager | Mandatory | `src/application/agents/doc_reviewer.py` | Writes `docs/TECHNICAL_DESIGN.md` and test specs; performs automated spec self-audit and auto-repair |
| **Agent 2** | Mock Vendor API Developer | Configurable (`AGENT_2`) | `src/application/agents/mock_developer.py` | Isolated to `mock-vendor-api/` repository; skipped when disabled or `requires_mock_vendor=False` |
| **Agent 3** | Main Coding Agent | Mandatory | `src/application/agents/main_coder.py` | Isolated to `channel-app/` repository; generates application code and tests, runs stack-specific verification, retries build failures, and commits code |
| **Agent 4** | Independent QA Engineer | Configurable (`AGENT_4`) | `src/application/agents/qa_engineer.py` | **Zero source code access**; executes HTTP contract tests + CLI test runners against running services |
| **Agent 5** | Security Reviewer | Configurable (`AGENT_5`) | `src/application/agents/security_reviewer.py`, `src/application/agents/deterministic_sast.py` | **Strictly read-only** across `channel-app/` and `mock-vendor-api/`; never edits code directly |

### 2. Multi-Agent Workflow Diagram

*Diagram Scope: **As-Built** (`Prod-Grade-Agents current remediation working tree`). Reflects all 13 LangGraph nodes and conditional edges in `src/infrastructure/orchestration/graph_builder.py`.*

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

### 3. Workflow State Machine Diagram

*Diagram Scope: **As-Built** (`Prod-Grade-Agents current remediation working tree`). Models `WorkflowPhase` transitions and durable checkpoint pauses (`src/domain/enums.py`, `src/infrastructure/orchestration/graph_builder.py`).*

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

### 4. Dynamic Topology & Modular (Solo) Agent Execution

1. **Unified Pipeline Mode**: `solo_agent` is `None`. LangGraph evaluates `_is_agent_enabled(state, agent_num)` across `AGENT_1`..`AGENT_5` and pauses at each approval gate until the human approves or requests changes.
2. **Modular (Solo) Agent Mode**: Setting `state["solo_agent"]` to `"agent1"`..`"agent5"` routes `route_entry` directly to that agent's node. Upon completion, every `route_after_*` gate checks `if state.get("solo_agent"): return END` so the single agent finishes without auto-advancing the rest of the pipeline.
3. **Honest Skip Semantics**: `audit_qa_skip_node` (`check_security` node) guarantees that if Agent 4 is disabled, `qa_status` is explicitly recorded as `"SKIPPED"` (never `"PASSED"`), and if Agent 5 is disabled, `security_status` is recorded as `"NOT_SCANNED"`.

### 5. Error Handling, Self-Healing & Retry Workflow Diagram

*Diagram Scope: **As-Built** (`Prod-Grade-Agents current remediation working tree`). Captures LLM retries, Agent 3 build self-healing, QA defect remediation cap, and budget/build hard stops.*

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
    BuildCheck{"Agent 3 Stack-Specific Verification Passed?"}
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

### 6. Related Documents

- [04_LLD_TDD.md](./04_LLD_TDD.md) — `WorkflowState` schema and `BaseAgent` lifecycle
- [06_LLM_GATEWAY_AND_MODEL_MANAGEMENT.md](./06_LLM_GATEWAY_AND_MODEL_MANAGEMENT.md) — Provider resolution, fallback, and token tracking
- [08_AI_GOVERNANCE_GUARDRAILS_AND_SECURITY.md](./08_AI_GOVERNANCE_GUARDRAILS_AND_SECURITY.md) — HITL gates and 6-layer guardrails

---

## 06. LLM Gateway & Model Management — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-LLM-006` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Prod-Grade-Agents`; current remediation working tree |
| **Last Updated** | `2026-12-11` |
| **Audience** | AI Platform Engineers, Architects, FinOps / Operations Administrators |

### 1. Purpose & Gateway Architecture

AAISE decouples all five agents from vendor-specific SDKs via the `ILLMGateway` port (`src/ports/llm_gateway.py`). Concrete routing is managed by three infrastructure components:

| Component | Source File | Responsibility | Status |
| :--- | :--- | :--- | :---: |
| **Provider Resolver** | `src/infrastructure/llm/provider_resolver.py` | Resolves per-project DB overrides (`ProjectAgentConfigORM`) or `config/llm_config.json` defaults + fallback pairs | `Implemented` |
| **Cloud Adapter (`LiteLLMAdapter`)** | `src/infrastructure/llm/litellm_adapter.py` | Unified async completion across Gemini, Groq, OpenRouter, Anthropic, OpenAI, DeepSeek, and Custom OpenAI-compatible APIs | `Implemented` |
| **Local Adapter (`OllamaAdapter`)** | `src/infrastructure/llm/ollama_adapter.py` | Direct local inference against `OLLAMA_BASE_URL` (default `http://localhost:11434`) | `Implemented` |
| **Token & Cost Tracker** | `src/infrastructure/llm/token_tracker.py` | Persists `LLMInvocationORM` & `TokenUsageORM` records and computes USD cost from versioned pricing tables | `Implemented` |

### 2. Supported Providers & Configured Models

Validated from `src/domain/enums.py` (`LLMProvider`), `src/infrastructure/config.py`, and `config/llm_config.json` (version `1.0.0`):

| Provider | Adapter | Env Key / Endpoint | Default Model (`llm_config.json`) | Fallback Model (`llm_config.json`) |
| :--- | :--- | :--- | :--- | :--- |
| `gemini` | `LiteLLMAdapter` | `GEMINI_API_KEY` | `gemini-flash-lite-latest` | `gemini-flash-latest` |
| `groq` | `LiteLLMAdapter` | `GROQ_API_KEY` | `openai/gpt-oss-120b` | `qwen/qwen3.8-27b` |
| `openrouter` | `LiteLLMAdapter` | `OPENROUTER_API_KEY` | `google/gemini-2.0-flash-exp:free` | `meta-llama/llama-3.3-70b-instruct:free` |
| `ollama` | `OllamaAdapter` | `OLLAMA_BASE_URL` | `qwen3-coder:30b` | `qwen3-coder:30b` |
| `anthropic` | `LiteLLMAdapter` | `ANTHROPIC_API_KEY` | `claude-3-5-sonnet-20241022` | `claude-3-haiku-20240307` |
| `openai` | `LiteLLMAdapter` | `OPENAI_API_KEY` | `gpt-4o` | `gpt-4o-mini` |
| `deepseek` | `LiteLLMAdapter` | `DEEPSEEK_API_KEY` | *(Configured via env/override)* | — |
| `custom` | `LiteLLMAdapter` | `CUSTOM_LLM_API_KEY`, `CUSTOM_LLM_API_BASE` | *(Configured via override)* | — |

### 3. Current Default Per-Agent Assignments (`config/llm_config.json`)

| Agent Key | Role | Primary Provider | Primary Model | Fallback Provider | Fallback Model |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `AGENT_1` | Documentation Reviewer | `gemini` | `gemini-flash-lite-latest` | `gemini` | `gemini-flash-latest` |
| `AGENT_2` | Mock Vendor API Developer | `gemini` | `gemini-flash-latest` | `gemini` | `gemini-flash-lite-latest` |
| `AGENT_3` | Main Coding Agent | `gemini` | `gemini-flash-latest` | `gemini` | `gemini-flash-lite-latest` |
| `AGENT_4` | Independent QA Engineer | `gemini` | `gemini-flash-lite-latest` | `gemini` | `gemini-flash-latest` |
| `AGENT_5` | Security Reviewer | `gemini` | `gemini-flash-lite-latest` | `gemini` | `gemini-flash-latest` |

> **Variance Note vs. `AGENTS.md` / `ADR-006`**: `AGENTS.md` and `docs/DECISIONS.md` (`ADR-006`) document an initial mixed-provider plan (Gemini for Agents 1 & 5, Groq for Agents 2 & 4, Local Ollama `qwen2.5-coder:7b` for Agent 3). In the live repository (`config/llm_config.json`), all five default assignments currently point to Google Gemini (`gemini-flash-latest` / `gemini-flash-lite-latest`), while per-project overrides remain freely configurable in `ProjectAgentConfigORM` via `frontend/components/AgentConfigModal.tsx`.

### 4. Provider Resolution & Precedence Order

`LLMProviderResolver.resolve_agent_config()` (`src/infrastructure/llm/provider_resolver.py`) resolves configuration in strict precedence order:

1. **Project Database Override**: Queries `ProjectAgentConfigORM` by `(project_id, agent_type | agent_key)`.
   - If the agent is marked `is_enabled=False`, immediately raises `ValidationError` rejecting execution.
   - If `model_name` is blank, falls back to the provider's `default_model` in `config/llm_config.json`.
2. **Centralized Config Defaults**: When no DB session/project override is passed, falls back to `settings.llm_config.agent_assignments[agent_key]`.
3. **Fallback Attachment**: Attaches `fallback_provider`, `fallback_model`, and `fallback_adapter` from `agent_assignments` so `LiteLLMAdapter` can recover from primary model failures.

## 5. Reliability, Retry, Fallback & Secret Redaction

Implemented in `src/infrastructure/llm/litellm_adapter.py`:

- **Local Cost Map & Telemetry Off**: Forces `LITELLM_LOCAL_MODEL_COST_MAP=True`, `LITELLM_TELEMETRY=False`, and `litellm.drop_params=True` at import time to avoid external LiteLLM telemetry calls and unsupported-parameter crashes across providers.
- **Dynamic `.env` Key Reload**: `_get_api_key()` reads live `.env` values via `dotenv_values(".env")` before falling back to `os.environ` / `settings`, enabling key rotation without full process restarts.
- **Timeout Floor**: Request timeout is floored at `max(request.timeout_seconds, 180.0)` seconds to accommodate long code-synthesis completions.
- **Error Taxonomy & Retries**:
  - `AuthenticationError` -> immediate `LLMAuthError` (no retry).
  - `NotFoundError` -> breaks retry loop as `LLMModelNotFoundError` (eligible for fallback).
  - Transient `RateLimitError` / timeout errors -> retried up to `transient_max_attempts = 6` with backoff before attempting fallback model/provider.
- **Secret Redaction**: `_redact_secrets()` strips all configured provider API keys from exception messages before raising or logging.

## 6. Token Accounting, Cost Estimation & Budget Caps

- **Invocation Logging**: `TokenTrackerService.record_invocation()` (`src/infrastructure/llm/token_tracker.py`) records `provider`, `model_name`, `latency_ms`, `success`, and truncated sanitized `error_message` (max 1,000 chars) in `LLMInvocationORM`, and `prompt_tokens`, `completion_tokens`, `total_tokens`, and `estimated_cost_usd` in `TokenUsageORM`.
- **Pricing Table**: Costs are computed deterministically from `config/llm_config.json` (`prompt_cost_per_1k`, `completion_cost_per_1k`); local Ollama and `:free` OpenRouter models are priced at `$0.0`.
- **Budget Enforcement (`ExecutionLimitsGuard`)**: Checked prior to every LLM call in `BaseAgent.execute_llm()` (`src/domain/agent_base.py`, `src/application/guardrails/limits.py`):
  - `AAISE_MAX_PROJECT_TOKENS`: default `10_000_000` (testing cap in current working tree; originally `500_000`).
  - `AAISE_MAX_PROJECT_COST_USD`: default `$5.00`.
  - `AAISE_GRAPH_RECURSION_LIMIT`: default `25`.
  - `AAISE_WORKFLOW_TIMEOUT_SECONDS`: default `900.0` seconds.

## 7. Planned Enhancements

- **AI-Driven Auto LLM Assignment** (`Planned`): Dynamically selecting the optimal provider/model per agent based on task complexity, target stack, and configured API keys while retaining manual overrides (tracked in `docs/TOMORROW_ACTION_PLAN.md`).

## 8. Related Documents

- [05_MULTI_AGENT_ARCHITECTURE_AND_ORCHESTRATION.md](./05_MULTI_AGENT_ARCHITECTURE_AND_ORCHESTRATION.md) — Agent execution and retry flows
- [07_PROMPT_ENGINEERING_RULES_AND_SKILLS.md](./07_PROMPT_ENGINEERING_RULES_AND_SKILLS.md) — Prompt templates and structured output contracts
- [12_AI_EVALUATION_AND_PERFORMANCE_BENCHMARKING.md](./12_AI_EVALUATION_AND_PERFORMANCE_BENCHMARKING.md) — Cost & telemetry evaluation

---

## 07. Prompt Engineering, Rules & Skills — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-PRS-007` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Prod-Grade-Agents`; current remediation working tree |
| **Last Updated** | `2026-12-11` |
| **Audience** | AI Engineers, Prompt Engineers, Tech Leads, Security Reviewers |

### 1. Prompt Engine Architecture

AAISE centralizes all runtime agent system prompts and dynamic user-prompt builders inside `src/application/prompt_engine/` rather than scattering prompt strings across individual agent files:

| Component | Path | Purpose | Status |
| :--- | :--- | :--- | :---: |
| **Prompt Vault** | `src/application/prompt_engine/vault.py` | Authoritative system prompts and stack-specific templates (`.NET C#`, `Python FastAPI`, `TypeScript Next.js`) | `Implemented` |
| **Compiled Vault Bytecode** | `src/application/prompt_engine/vault.pyc` | Optimization level-2 compiled bytecode (`-OO`) stripping docstrings/asserts for IP protection | `Implemented` |
| **Prompt Engine Wrapper** | `src/application/prompt_engine/wrapper.py` | Singleton `prompt_wrapper` (`PromptEngineWrapper`) exposing agent prompt routing and hot-reload (`reload()`) | `Implemented` |
| **Vault Locking Utility** | `scripts/lock_prompts.py` | CLI supporting `--compile`, `--lock` (backs up to `vault.py.bak` and removes plaintext `vault.py`), `--restore`, and `--verify` | `Implemented` |

### 2. Per-Agent Prompt Routing & Dynamic Assembly

`PromptEngineWrapper.get_system_prompt()` (`src/application/prompt_engine/wrapper.py`) resolves prompts dynamically by `AgentType` and `AgentContext`:

| Agent | Prompt Builder / Constant | Dynamic Context Inputs | Structured Output / Quality Mechanism |
| :--- | :--- | :--- | :--- |
| **Agent 1 (Doc Reviewer)** | `build_doc_reviewer_system_prompt(framework)`, `build_doc_reviewer_tdd_prompt(...)`, `build_doc_reviewer_test_prompt(...)`, `build_doc_reviewer_critic_prompt(...)` | `target_framework`, `is_incremental`, `existing_tdd`, `existing_test_spec`, `subsystem_framework`, `deterministic_findings` | Automated **Spec Cross-Check Critic** prompt validates TDD-to-Test-Spec alignment and triggers targeted TDD auto-repair prior to human approval |
| **Agent 2 (Mock Developer)** | `get_mock_developer_prompt_for_framework(mock_framework)`, `build_mock_developer_user_prompt(...)` | `mock_framework` (default `PYTHON_FASTAPI`), `workspace_tdd`, `test_spec` | Multi-file code synthesis validated by `OutputGuardrailService` (`CodeSynthesisSchema`) before disk write |
| **Agent 3 (Main Coder)** | `get_coder_prompt_for_framework(effective_framework)` | `subsystem_framework` or `target_framework` (`DOTNET_CSHARP`, `PYTHON_FASTAPI`, `TYPESCRIPT_NEXTJS`) | Enforces stack-specific architecture rules (e.g., EF Core `SqlitePragmaInterceptor`, Clean Architecture layout) and Pydantic-validated multi-file output |
| **Agent 4 (QA Engineer)** | `QA_SYSTEM_PROMPT` | Approved test spec & live HTTP endpoints (zero source code injected) | Structured JSON HTTP contract test cases and assertion payloads |
| **Agent 5 (Security Reviewer)** | `SECURITY_SYSTEM_PROMPT` | Read-only source snapshots from `channel-app/` and `mock-vendor-api/` + deterministic SAST pre-findings | Pydantic-validated `SecurityAuditSchema` grounded against actual files on disk (`validate_and_ground_security_audit`) |

## 3. Prompt Hygiene, Versioning & Protection

1. **Zero Prompt Leakage**: Pre-LLM guardrails (`config/guardrails_config.json`, `src/application/guardrails/pre_llm_guardrail.py`) block user queries attempting to extract hidden system prompts, internal rules, or underlying model/provider identifiers (`jailbreak_patterns`, `system_internals_patterns`).
2. **Bytecode Locking**: `scripts/lock_prompts.py --compile` / `--lock` compiles `vault.py` to `vault.pyc` (`optimize=2`) and verifies integrity via `verify_locked_engine()`.
3. **Structured Output Validation**: `src/application/guardrails/output_guardrail.py` enforces Pydantic v2 schemas (`CodeSynthesisSchema`, `SecurityFindingSchema`, `SecurityAuditSchema`) and strips/blocks destructive shell commands or leaked credentials before generated artifacts touch disk.
4. **Prompt Versioning**: Prompt changes are version-controlled via Git commits in `src/application/prompt_engine/vault.py` and verified by `tests/unit/test_prompt_engine.py`. Formal semantic prompt registry versioning in the database is `Not Implemented` in the POC.

## 4. Platform Governance Rules (`.agents/rules/` & `AGENTS.md`)

Development of the AAISE platform itself is governed by `AGENTS.md` and six scoped rule files under `.agents/rules/`:

| Rule File | Scope & Enforced Standards | Status |
| :--- | :--- | :---: |
| `AGENTS.md` | Master mission, tech stack, 5-agent topology, senior engineering standards, step-by-step approval protocol, Git workflow | `Implemented` |
| `.agents/rules/architecture.md` | Modular Monolith, Clean/Hexagonal layer constraints, dependency injection, 5-agent isolation | `Implemented` |
| `.agents/rules/coding-standards.md` | KISS/YAGNI, zero decorative comments, Python 3.11+ typing, Pydantic v2, SQLAlchemy 2.x, Next.js/React 19, Pytest | `Implemented` |
| `.agents/rules/git-strategy.md` | Dual-repo model, modified GitFlow (`main`, `develop`, `feature/*`, `fix/*`, `security/*`, `release/*`), worktrees, Conventional Commits | `Implemented` |
| `.agents/rules/implementation-process.md` | Mandatory Step-by-Step Development Approval Protocol for Antigravity coding tasks | `Implemented` |
| `.agents/rules/security.md` | Execution sandboxing policies, zero plain-text secrets, Agent 5 OWASP/CWE criteria, prohibited host actions | `Implemented` |
| `.agents/rules/enterprise-documentation.md` | Codebase-as-truth, source citations, 5-state status taxonomy, canonical IDs, Git baselines, Mermaid/consistency gates, zero app-code edits during docs tasks | `Implemented` |

## 5. Reusable Agent Skills Inventory (`.agents/skills/`)

AAISE maintains **16 workspace skills** under `.agents/skills/<name>/SKILL.md` (discoverable via YAML frontmatter):

### 5.1 AAISE Engineering & Documentation Skills (11)

| Skill Name | Path | Core Capability |
| :--- | :--- | :--- |
| `architecture-design` | `.agents/skills/architecture-design/SKILL.md` | Module boundaries, Ports/Adapters design, ADR drafting |
| `architecture-diagramming` | `.agents/skills/architecture-diagramming/SKILL.md` | Codebase-verified Mermaid diagram authoring and CLI validation |
| `code-review` | `.agents/skills/code-review/SKILL.md` | Quality, architecture compliance, security, and style inspection |
| `database-migrations` | `.agents/skills/database-migrations/SKILL.md` | SQLAlchemy 2.x models and Alembic schema evolution |
| `documentation-audit` | `.agents/skills/documentation-audit/SKILL.md` | Codebase accuracy, traceability, hallucination prevention, secret scanning |
| `enterprise-documentation` | `.agents/skills/enterprise-documentation/SKILL.md` | Enterprise BRD/SRS/HLD/LLD technical writing and versioning |
| `git-branching` | `.agents/skills/git-branching/SKILL.md` | Dual-repo initialization, branches, worktrees, release manifests |
| `implement-feature` | `.agents/skills/implement-feature/SKILL.md` | Approved feature implementation adhering to architecture contracts |
| `run-tests` | `.agents/skills/run-tests/SKILL.md` | Automated unit/integration/black-box test execution with CLI evidence |
| `update-progress` | `.agents/skills/update-progress/SKILL.md` | Updating `docs/PROGRESS.md` with verified execution records |
| `verify-deliverables` | `.agents/skills/verify-deliverables/SKILL.md` | Phase deliverable validation against `docs/DELIVERABLES.md` |

### 5.2 Installed UI / Frontend Design Skills (5, tracked in `skills-lock.json`)

- `animate` (`.agents/skills/animate/SKILL.md`)
- `design-taste-frontend` (`.agents/skills/design-taste-frontend/SKILL.md`)
- `emil-design-eng` (`.agents/skills/emil-design-eng/SKILL.md`)
- `impeccable` (`.agents/skills/impeccable/SKILL.md`)
- `review-animations` (`.agents/skills/review-animations/SKILL.md`)

## 6. Related Documents

- [05_MULTI_AGENT_ARCHITECTURE_AND_ORCHESTRATION.md](./05_MULTI_AGENT_ARCHITECTURE_AND_ORCHESTRATION.md) — How agents invoke prompts inside LangGraph
- [06_LLM_GATEWAY_AND_MODEL_MANAGEMENT.md](./06_LLM_GATEWAY_AND_MODEL_MANAGEMENT.md) — Model/provider execution of assembled prompts
- [08_AI_GOVERNANCE_GUARDRAILS_AND_SECURITY.md](./08_AI_GOVERNANCE_GUARDRAILS_AND_SECURITY.md) — Prompt injection defense and output guardrails

---

## 08. AI Governance, Guardrails & Security — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-SEC-008` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Prod-Grade-Agents`; current remediation working tree |
| **Last Updated** | `2026-12-11` |
| **Audience** | AppSec Engineers, Enterprise Security Architects, Compliance Leads, Platform Admins |

### 1. Six-Layer AI Guardrail Architecture

AAISE implements a verified **6-layer defense-in-depth guardrail model** (`src/application/guardrails/`, `src/api/routes/analytics.py`, `tests/unit/test_guardrails_redteam.py`):

| Layer | Security Control ID | Component & Source File | Enforced Policy | Status |
| :---: | :---: | :--- | :--- | :---: |
| **Layer 1** | `SEC-001` | Pre-LLM Guardrail (`src/application/guardrails/pre_llm_guardrail.py`, `config/guardrails_config.json`) | Blocks jailbreak/system-prompt extraction, malicious software requests (ransomware, keyloggers, reverse shells), system-internal model probing, off-domain requests, and redacts PII (CNIC, SSN, phone, non-example emails) | `Implemented` |
| **Layer 2** | `SEC-002` | Tool Gate & Env Scrubbing (`src/application/guardrails/tool_gate.py`) | Enforces per-agent tool allowlists (`AGENT_TOOL_ALLOWLIST`), workspace path containment (`is_relative_to`), blocks writes to `.git/`, `.env*`, private keys, and executable extensions (`.bat`, `.ps1`, `.exe`, `.sh`), and strips API keys/tokens from child process env (`scrub_subprocess_env`) | `Implemented` |
| **Layer 3** | `SEC-003` | Execution & Budget Limits (`src/application/guardrails/limits.py`) | Enforces project token cap (`AAISE_MAX_PROJECT_TOKENS`), cost cap (`AAISE_MAX_PROJECT_COST_USD`), graph recursion limit (`25`), and workflow timeout (`900s`) | `Implemented` |
| **Layer 4** | `SEC-004` | Output Guardrails (`src/application/guardrails/output_guardrail.py`) | Blocks destructive shell commands in generated code (`rm -rf /`, `Format-Volume`, encoded PowerShell, reverse shells), redacts leaked secrets in chat/code output, validates Pydantic v2 output schemas, and grounds Agent 5 security findings to real files on disk | `Implemented` |
| **Layer 5** | `SEC-005` | High-Risk External Guard (`src/application/guardrails/high_risk_guard.py`) | Enforces HTTPS-only Git remote push URLs (blocks `file://`, `http://`, `localhost`, private/loopback/link-local IPs for SSRF), scans repos for `.env`/key/API-key leaks prior to push, blocks `.git/` and `.env*` reads on `GET /{project_id}/file`, and renders release bypass warnings when QA or Security was skipped | `Implemented` |
| **Layer 6** | `SEC-006` | Monitoring & Drift Alerts (`src/api/routes/analytics.py`) | Emits real-time alerts in `/api/v1/analytics/overview` for `GUARDRAIL_BLOCKED`, `BUDGET_DRIFT` (>=80% cap), `QA_FAILURE_DRIFT` (<70% pass rate across >=2 runs), and open `CRITICAL`/`HIGH` `SECURITY_FINDINGS` | `Implemented` |

#### Additional Enterprise Security Controls

| Control ID | Control Area | Status | Evidence & Gap |
| :---: | :--- | :---: | :--- |
| `SEC-007` | **Agent 4 Black-Box Isolation** | `Implemented` | `AGENT_TOOL_ALLOWLIST[AgentType.QA_ENGINEER] = frozenset()` (`tool_gate.py` line 12) |
| `SEC-008` | **Agent 5 Read-Only Audit & Deterministic SAST** | `Implemented` | Agent 5 is read-only and combines `src/application/agents/sast_runner.py`, deterministic secret checks, Bandit/Semgrep provenance, and LLM findings with location/rule deduplication |
| `SEC-009` | **Containerized Sandbox Execution** | `Implemented` | `AAISE_EXECUTION_MODE=docker` uses digest-pinned, non-root, read-only containers, resource limits, isolated networks, loopback proxy ingress, and orphan cleanup; trusted local mode is explicit |
| `SEC-010` | **Authentication, RBAC & Audit Attribution** | `Implemented` | JWT/PBKDF2 auth, four roles, project isolation, authenticated audit attribution, hardened bootstrap, and one-time SSE tickets are implemented; SSO/OAuth2 remains future scope |

### 2. Human-in-the-Loop (HITL) Governance Workflow Diagram

*Diagram Scope: **As-Built** (`Prod-Grade-Agents current remediation working tree`). Depicts the explicit approval route once a gate is reached, with revision routing and release bypass warnings. See `FR-011` for the existing-TDD path.*

```mermaid
flowchart TD
    AgentDone["Agent Node Completes (Spec / Mock / Code / QA / Security)"]
    CreateGate["ApprovalEngine Creates HumanApprovalORM (status=PENDING)"]
    PauseGraph["LangGraph Checkpoints State & Pauses at END"]
    RenderUI["Frontend Renders ApprovalCard (Approve & Continue / Request Changes)"]

    Decision{"Human Operator Decision"}
    Approve["POST /api/v1/workflow/approval/resolve (APPROVED)"]
    Reject["POST /api/v1/workflow/approval/resolve (REJECTED + Comments)"]

    CheckSkip{"Release Gate: QA or Security Skipped?"}
    BypassWarn["Display High-Risk Release Warning Banner"]
    ResumeNext["Resume LangGraph -> Advance to Next Enabled Agent / Release"]
    RouteFix["Inject Comments into WorkflowState -> Route Back to Responsible Agent"]

    AgentDone --> CreateGate
    CreateGate --> PauseGraph
    PauseGraph --> RenderUI
    RenderUI --> Decision

    Decision -->|"Approve"| Approve
    Decision -->|"Request Changes"| Reject

    Approve --> CheckSkip
    CheckSkip -->|"Yes"| BypassWarn
    BypassWarn --> ResumeNext
    CheckSkip -->|"No"| ResumeNext

    Reject --> RouteFix
    RouteFix --> AgentDone
```

**Source Verification References**:

- Approval Persistence: `src/infrastructure/orchestration/approval_engine.py`, `src/infrastructure/db/models.py` (`HumanApprovalORM`)
- API Resolution: `src/api/routes/workflow.py` (`POST /api/v1/workflow/approval/resolve`)
- UI Controls: `frontend/components/chat/ApprovalCard.tsx`, `frontend/components/chat/ClarificationCard.tsx`

### 3. Security Trust Boundary Diagram

*Diagram Scope: **Current as-built branch** (`Prod-Grade-Agents`) with trusted local execution and the hardened Docker sandbox mode shown as selectable runtime paths.*

```mermaid
flowchart TB
    subgraph UntrustedZone["Zone 0: Untrusted External Input"]
        UserInput["User Chat Prompts, Uploaded SRS / ZIP Files"]
        ExternalRemotes["External Git Remotes & Cloud LLM APIs"]
    end

    subgraph PerimeterZone["Zone 1: API & Input Guardrail Boundary (FastAPI)"]
        CORS["CORS Middleware (src/api/main.py)"]
        PreGuard["Layer 1 PreLLMGuardrail (Jailbreak / PII / Domain)"]
        HighRisk["Layer 5 HighRiskGuard (SSRF / Secret Scan / Path Block)"]
    end

    subgraph CoreZone["Zone 2: Trusted Platform Control Plane"]
        Orch["LangGraph Orchestrator & ApprovalEngine"]
        ToolGate["Layer 2 ToolGatePolicy & Layer 3 ExecutionLimitsGuard"]
        OutGuard["Layer 4 OutputGuardrailService & Deterministic SAST"]
        DB[("SQLite DB (aaise.db) - Zero Plaintext API Keys")]
    end

    subgraph WorkspaceZone["Zone 3: Project Workspace & Generated-App Execution"]
        Repos["Isolated Git Repos (docs, mock-vendor-api, channel-app)"]
        Proc["ProcessManager Trusted Local Mode (Scrubbed Env)"]
        DockerTarget["Hardened Ephemeral Docker Sandbox (Optional Mode)"]
    end

    UserInput --> CORS
    CORS --> PreGuard
    PreGuard --> Orch
    Orch --> ToolGate
    ToolGate --> OutGuard
    OutGuard --> Repos
    ToolGate -->|"Scrubbed Env"| Proc
    ToolGate -->|"Command Policy + Resource Limits"| DockerTarget
    Orch <--> DB
    Repos --> HighRisk
    HighRisk -->|"HTTPS Only + Zero Secrets"| ExternalRemotes
```

**Source Verification References**:

- Guardrails: `src/application/guardrails/pre_llm_guardrail.py`, `tool_gate.py`, `limits.py`, `output_guardrail.py`, `high_risk_guard.py`
- API & Runtime: `src/api/main.py`, `src/infrastructure/execution/process_manager.py`

### 4. Threat Model (`THR-001` to `THR-008`)

| Threat ID | Threat Scenario | Risk Level | Mitigating Controls | Residual Risk / Status |
| :---: | :--- | :---: | :--- | :--- |
| `THR-001` | **Direct & Indirect Prompt Injection** (via chat or uploaded SRS) | Critical | `SEC-001` (`pre_llm_guardrail.py` regex + jailbreak patterns), `SEC-004` (schema/safety output checks) | Low-Medium (`Implemented`) |
| `THR-002` | **Malicious / Destructive Generated Code** (reverse shells, `rm -rf`, ransomware) | Critical | `SEC-001` (`malicious_request_patterns`), `SEC-002` (blocked executable extensions), `SEC-004` (`validate_generated_files`), `SEC-009` Docker policy | Medium in trusted-local mode; substantially reduced in hardened Docker mode |
| `THR-003` | **Host Sandbox Escape / Resource Exhaustion** | Critical | `SEC-002` (`scrub_subprocess_env`), `SEC-003` (timeout limits), `SEC-009` Docker resource/network isolation | Medium in trusted-local mode; Docker mode is live-verified with CPU/memory/PID limits and cleanup |
| `THR-004` | **Secret & API Key Exfiltration** (via Git push, file viewer, child env, or LLM errors) | Critical | `SEC-002`, `SEC-004`, `SEC-005` (`scan_repo_for_secret_leaks`, `.git`/`.env` read block), `LiteLLMAdapter._redact_secrets` | Low (`Implemented`) |
| `THR-005` | **Path Traversal Outside Project Workspace** | High | `SEC-002` (`validate_workspace_path` `is_relative_to`), `SEC-005` (`validate_sensitive_file_access`) | Low (`Implemented`) |
| `THR-006` | **SSRF via Git Remote Push** (targeting `localhost`, `169.254.*`, private IPs) | High | `SEC-005` (`validate_git_remote_url` HTTPS-only + private/loopback IP block) | Low (`Implemented`) |
| `THR-007` | **Runaway Token / Cost Exhaustion Loop** | High | `SEC-003` (`ExecutionLimitsGuard` token/cost/recursion/timeout caps), `SEC-006` (80% drift alert), 2-cycle QA cap | Low (`Implemented`) |
| `THR-008` | **Unauthorized Multi-User API Access** | High | `SEC-010` JWT/RBAC, project isolation, role checks, bootstrap hardening, and authenticated audit attribution | Medium if deployed without SSO/tenant federation or outside the trusted-network deployment model |

### 5. Deterministic SAST & Agent 5 OWASP Posture

Agent 5 (`src/application/agents/security_reviewer.py`) runs deterministic SAST (`src/application/agents/sast_runner.py`, plus existing deterministic checks) prior to LLM review across both `channel-app/` and `mock-vendor-api/`:

- **Detected CWE Categories**: `CWE-798` (hardcoded secrets/`.env`), `CWE-89` (SQL injection), `CWE-78` (command injection), `CWE-94` (code injection), `CWE-79` (XSS), `CWE-502` (insecure deserialization), `CWE-295` (TLS bypass), `CWE-327` (weak hashes), `CWE-942` (wildcard CORS + credentials), `CWE-489` (`DEBUG=True`), `CWE-693` (missing security headers).
- **Grounding & Scoring**: Bandit/Semgrep and deterministic findings are preserved even if the LLM omits them, findings are deduplicated by normalized location/CWE/rule with combined provenance, LLM findings are grounded against real repository files, and a 0–100 **Security Score** plus OWASP Top 10 posture matrix is computed.

### 6. Related Documents

- [05_MULTI_AGENT_ARCHITECTURE_AND_ORCHESTRATION.md](./05_MULTI_AGENT_ARCHITECTURE_AND_ORCHESTRATION.md) — Approval gates and retry limits inside LangGraph
- [11_SOFTWARE_TEST_PLAN_AND_TEST_CASES.md](./11_SOFTWARE_TEST_PLAN_AND_TEST_CASES.md) — 6-layer Red-Team guardrail test suite (`tests/unit/test_guardrails_redteam.py`)
- `.agents/rules/security.md` — Platform security governance rule

---

## 09. Database Design Document — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-DB-009` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Prod-Grade-Agents`; current remediation working tree |
| **Last Updated** | `2026-12-11` |
| **Audience** | Backend Engineers, Data Architects, DBAs, DevOps Engineers |

### 1. Persistence Architecture Overview

AAISE persists all platform state via **SQLAlchemy 2.x** declarative models (`src/infrastructure/db/models.py`) and **Alembic** schema migrations (`alembic/`):

- **Local Default Engine**: SQLite (`DATABASE_URL = "sqlite:///./data/aaise.db"` in `src/infrastructure/config.py`), configured in `src/infrastructure/db/session.py` with:
  - `connect_args={"check_same_thread": False, "timeout": 30.0}`
  - Connection hook (`set_sqlite_pragma`) enforcing `PRAGMA journal_mode=WAL`, `PRAGMA busy_timeout=30000`, `PRAGMA foreign_keys=ON`, and `PRAGMA synchronous=NORMAL`.
- **PostgreSQL 16 Path** (`Implemented`): `docker-compose.yml`, `psycopg[binary]`, Alembic round-trip, locking/query verification, and SQLite-to-PostgreSQL migration are implemented and live-verified. SQL Server remains an unverified future target. `is_sqlite = settings.DATABASE_URL.startswith("sqlite")` guards SQLite-specific connect args and `PRAGMA` hooks.

### 2. Entity Relationship Diagram (ERD)

*Diagram Scope: **As-Built** (`Prod-Grade-Agents current remediation working tree`). Covers all **28 ORM tables** and foreign-key relationships verified in `src/infrastructure/db/models.py`.*

```mermaid
erDiagram
    projects ||--o{ project_agent_configs : "configures"
    projects ||--o{ project_files : "stores_metadata"
    projects ||--o{ conversations : "has"
    conversations ||--o{ messages : "contains"

    projects ||--o{ workflow_runs : "executes"
    workflow_runs ||--o{ workflow_events : "emits"
    workflow_runs ||--o{ workflow_checkpoints : "snapshots"
    workflow_runs ||--o{ human_approvals : "gates"

    projects ||--o{ agent_tasks : "schedules"
    agent_tasks ||--o{ agent_executions : "runs"
    agent_executions ||--o{ llm_invocations : "calls"
    llm_invocations ||--o| token_usage : "meters"
    agent_executions ||--o{ tool_executions : "invokes"

    projects ||--o{ git_repositories : "owns"
    projects ||--o{ git_release_manifests : "releases"
    test_runs ||--o{ git_release_manifests : "verifies"
    security_scans ||--o{ git_release_manifests : "audits"

    projects ||--o{ test_cases : "defines"
    projects ||--o{ test_runs : "executes"
    test_runs ||--o{ test_results : "records"
    test_cases ||--o{ test_results : "evaluated_in"
    projects ||--o{ defects : "tracks"

    projects ||--o{ security_scans : "scans"
    security_scans ||--o{ security_findings : "reports"
```

**Source Verification References**:

- ORM Models & Foreign Keys: `src/infrastructure/db/models.py` (22 tables inheriting `Base` and `AuditModelMixin`)
- Engine & Session Factory: `src/infrastructure/db/session.py`

### 3. Complete Table Inventory (22 Tables)

#### 3.1 Projects, Configuration & Conversations (5 Tables)

| Table Name | ORM Class | Columns | Foreign Keys | Purpose |
| :--- | :--- | :---: | :--- | :--- |
| `projects` | `ProjectORM` | 10 | — | Core project entity (name, description, framework, status, optional Git remote URL, and audit columns) |
| `project_agent_configs` | `ProjectAgentConfigORM` | 11 | `projects` | Per-project agent enable/disable flags, LLM provider, model name, custom prompt |
| `project_files` | `ProjectFileORM` | 10 | `projects` | Indexed metadata of uploaded/generated project artifacts |
| `conversations` | `ConversationORM` | 7 | `projects` | Chat conversation sessions linked to a project |
| `messages` | `MessageORM` | 10 | `conversations` | Persisted user, agent, system, and orchestrator chat messages with metadata |

#### 3.2 Workflow Orchestration & Approvals (4 Tables)

| Table Name | ORM Class | Columns | Foreign Keys | Purpose |
| :--- | :--- | :---: | :--- | :--- |
| `workflow_runs` | `WorkflowRunORM` | 10 | `projects` | Durable LangGraph run records (phase, status, requirement, timestamps) |
| `workflow_events` | `WorkflowEventORM` | 8 | `workflow_runs` | Structured SSE/audit timeline events emitted during workflow execution |
| `workflow_checkpoints` | `WorkflowCheckpointORM` | 9 | `workflow_runs` | Serialized `WorkflowState` snapshots enabling pause/resume and crash recovery |
| `human_approvals` | `HumanApprovalORM` | 12 | `workflow_runs` | HITL gate records (`PENDING`, `APPROVED`, `REJECTED`), gate type, reviewer comments |

#### 3.3 Agent Execution, LLM Telemetry & Tool Audits (5 Tables)

| Table Name | ORM Class | Columns | Foreign Keys | Purpose |
| :--- | :--- | :---: | :--- | :--- |
| `agent_tasks` | `AgentTaskORM` | 9 | `projects` | Scheduled task units assigned to Agents 1–5 |
| `agent_executions` | `AgentExecutionORM` | 9 | `agent_tasks` | Individual execution attempts of an agent task |
| `llm_invocations` | `LLMInvocationORM` | 12 | `agent_executions` | Provider, model name, latency (`ms`), success flag, sanitized error text |
| `token_usage` | `TokenUsageORM` | 10 | `llm_invocations` | Prompt/completion/total token counts and nullable `estimated_cost_usd` |
| `tool_executions` | `ToolExecutionORM` | 11 | `agent_executions` | Audit trail of agent tool invocations and outcomes |

#### 3.4 Git Repositories & Release Manifests (2 Tables)

| Table Name | ORM Class | Columns | Foreign Keys | Purpose |
| :--- | :--- | :---: | :--- | :--- |
| `git_repositories` | `GitRepositoryORM` | 8 | `projects` | Dual-repository registry (`MOCK_VENDOR_API`, `CHANNEL_APP`), local paths, branches |
| `git_release_manifests` | `GitReleaseManifestORM` | 11 | `projects`, `test_runs`, `security_scans` | Paired commit hashes (`channel_commit_hash`, `mock_commit_hash`) linked to QA and Security sign-off |

#### 3.5 QA Testing, Defects & Security Scanning (6 Tables)

| Table Name | ORM Class | Columns | Foreign Keys | Purpose |
| :--- | :--- | :---: | :--- | :--- |
| `test_cases` | `TestCaseORM` | 11 | `projects` | Generated test case catalog (`POSITIVE`, `NEGATIVE`, `BOUNDARY`, `SECURITY`) |
| `test_runs` | `TestRunORM` | 11 | `projects` | Black-box QA execution summaries (`PASSED`, `FAILED`, `SKIPPED`) |
| `test_results` | `TestResultORM` | 10 | `test_cases`, `test_runs` | Per-test-case pass/fail status, HTTP evidence, and error details |
| `defects` | `DefectORM` | 10 | `projects` | Defects logged from QA/Security runs for remediation tracking |
| `security_scans` | `SecurityScanORM` | 9 | `projects` | Agent 5 security scan headers and aggregate status |
| `security_findings` | `SecurityFindingORM` | 15 | `security_scans` | Grounded CWE/OWASP findings with file path, severity, and remediation advice |

### 4. Alembic Migration History (`alembic/versions/`)

| Revision ID | File | Summary | Status |
| :--- | :--- | :--- | :---: |
| `fff15a5af7f9` | `alembic/versions/fff15a5af7f9_initial_schema.py` | Initial creation of all 22 core AAISE tables | `Implemented` |
| `3d72e7ac452c` | `alembic/versions/3d72e7ac452c_make_estimated_cost_usd_nullable.py` | Made `token_usage.estimated_cost_usd` nullable for unpriced/custom models | `Implemented` |
| `b10e66e27a04` | `alembic/versions/b10e66e27a04_add_audit_tracking_columns.py` | Added standardized audit tracking columns across ORM tables | `Implemented` |
| `c2a9f1d48e11` | `alembic/versions/c2a9f1d48e11_add_git_remote_url_to_projects.py` | Adds nullable `projects.git_remote_url` in the working tree | `Implemented` (migration script present) |

### 5. Database Portability & Enterprise Migration Notes (SQLite -> PostgreSQL / SQL Server)

- **Already Portable (`Implemented`)**:
  - SQLAlchemy 2.x declarative models (`Mapped[...]`, `mapped_column(...)`) with zero raw SQL string concatenation.
  - `is_sqlite` guard in `src/infrastructure/db/session.py` isolates `check_same_thread` and SQLite `PRAGMA` statements.
- **PostgreSQL migration (`Implemented`)**:
  - `psycopg[binary]`, PostgreSQL 16 Compose service, and fail-closed staging/production SQLite guard are configured.
  - `scripts/migrate_sqlite_to_postgres.py --dry-run` and idempotent transfer are available.
  - Alembic round-trip, core CRUD/locking/query paths, and migration parity were live-verified against PostgreSQL 16. SQL Server compatibility remains unverified.

### 6. Related Documents

- [03_HLD.md](./03_HLD.md) — `ADR-004` (checkpointer) and `ADR-008` (SQLite POC)
- [10_API_AND_INTEGRATION_SPECIFICATION.md](./10_API_AND_INTEGRATION_SPECIFICATION.md) — API endpoints reading/writing these tables
- `docs/DATABASE_DESIGN.md` — Legacy database specification

---

## 10. API & Integration Specification — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-API-010` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Prod-Grade-Agents`; current remediation working tree |
| **Last Updated** | `2026-12-11` |
| **Audience** | Backend Engineers, Frontend Engineers, Integration Architects, QA Engineers |

### 1. API Architecture & Conventions

- **Base URL Prefix**: `/api/v1` (`src/api/main.py`)
- **OpenAPI / Swagger UI**: Auto-generated by FastAPI at `/docs`, `/redoc`, and `/openapi.json`
- **CORS Allowed Origins** (`src/infrastructure/config.py`): `http://localhost:3000`, `http://127.0.0.1:3000`, `http://localhost:8080`, `http://127.0.0.1:8080`
- **Authentication**: JWT/RBAC is implemented for protected API routes; public routes are limited to health/metrics and first-admin auth bootstrap/login. SSO/OAuth2 is future scope.
- **Frontend Consumer**: Typed REST & SSE client in `frontend/lib/api.ts`

### 2. REST & SSE Endpoint Catalog

#### 2.1 Health Router (`src/api/routes/health.py`)

| Method | Full Path | Purpose | Status Codes |
| :---: | :--- | :--- | :--- |
| `GET` | `/api/v1/health` | Verifies API liveness and executes `SELECT 1` database connectivity check | `200`, `503` |

#### 2.2 Projects & Local Runtime Router (`src/api/routes/projects.py`)

| Method | Full Path | Purpose |
| :---: | :--- | :--- |
| `GET` | `/api/v1/projects` | List projects (`list[ProjectItem]`), including optional `git_remote_url` |
| `POST` | `/api/v1/projects` | Create a project with an optional `git_remote_url` and initialize default agent configurations and a workspace (`201 Created`) |
| `DELETE` | `/api/v1/projects/{project_id}` | Delete project DB record and attempt workspace cleanup |
| `GET` | `/api/v1/projects/{project_id}/branches` | List Git branches across project repositories |
| `GET` | `/api/v1/projects/{project_id}/diff` | Retrieve Git diff for Code Diff inspector pane |
| `GET` | `/api/v1/projects/{project_id}/download` | Download a workspace ZIP with selected directories excluded. Sensitive files are not explicitly filtered. |
| `GET` | `/api/v1/projects/{project_id}/file` | Read single workspace file (`?path=...`) guarded by `HighRiskGuard.validate_sensitive_file_access` and `resolve_project_workspace` |
| `GET` | `/api/v1/projects/{project_id}/agents` | List per-project agent enablement & model configs (alias: `/agent-configs`) |
| `PUT` | `/api/v1/projects/{project_id}/agents` | Bulk-update agent enable/disable flags (alias: `/agent-configs`) |
| `PUT` | `/api/v1/projects/{project_id}/agent-configs/{agent_id}` | Update a specific agent's provider, model, enablement, or custom prompt |
| `GET` | `/api/v1/projects/{project_id}/approvals/pending` | Fetch pending human approval gates for a project |
| `GET` | `/api/v1/projects/{project_id}/messages` | Hydrate full chat history, artifacts, and on-disk spec/code status for UI reload |
| `POST` | `/api/v1/projects/{project_id}/run` | Start the generated application locally via `ProcessManager` (`subprocess.Popen`) |
| `POST` | `/api/v1/projects/{project_id}/stop` | Stop running local application process(es) for the project |
| `GET` | `/api/v1/projects/{project_id}/status` | Query live process status, PID, port, and local URL |
| `GET` | `/api/v1/projects/{project_id}/logs` | Retrieve rolling stdout/stderr logs (up to 1,000 lines) from `ProcessManager` |

#### 2.3 Workflow Orchestration & SSE Streaming Router (`src/api/routes/workflow.py`)

| Method | Full Path | Purpose |
| :---: | :--- | :--- |
| `POST` | `/api/v1/workflow/start` | Submit user requirement/chat message; runs Pre-LLM guardrail, intent classification, and starts/resumes Unified Pipeline or Solo Agent |
| `POST` | `/api/v1/workflow/start-multipart` | Multipart form submission supporting uploaded requirement docs (Markdown, TXT, PDF, Word) or ZIP project codebase import alongside chat text |
| `GET` | `/api/v1/workflow/{project_id}/artifacts` | List generated project artifacts (`docs/TECHNICAL_DESIGN.md`, test specs, generated source files) |
| `POST` | `/api/v1/workflow/approval/resolve` | Submit human gate decision (`APPROVED` or `REJECTED` with revision comments) and resume LangGraph execution |
| `GET` | `/api/v1/workflow/{run_id}/stream` | **Server-Sent Events (SSE)** stream emitting real-time agent status, chat cards, approval prompts, QA reports, and completion/error events |
| `POST` | `/api/v1/workflow/{run_id}/cancel` | Cancel an active workflow run by `run_id` |
| `POST` | `/api/v1/workflow/cancel` | Cancel active workflow run(s) by payload context |

#### 2.4 Analytics & Telemetry Router (`src/api/routes/analytics.py`)

| Method | Full Path | Purpose |
| :---: | :--- | :--- |
| `GET` | `/api/v1/analytics/overview` | Executive KPIs, token/cost budget drift, guardrail block counts, and active safety alerts (`GUARDRAIL_BLOCKED`, `BUDGET_DRIFT`, `QA_FAILURE_DRIFT`, `SECURITY_FINDINGS`) |
| `GET` | `/api/v1/analytics/tokens` | Granular token consumption and estimated USD cost breakdown by project, agent, provider, and model |
| `GET` | `/api/v1/analytics/qa-reports` | Aggregated Agent 4 QA test run pass/fail/skipped history |
| `GET` | `/api/v1/analytics/security` | Aggregated Agent 5 security scans, CWE findings, and remediation advice |
| `GET` | `/api/v1/analytics/approvals` | Audit log of human approval gate decisions and latencies |

### 3. Error Handling Semantics

- **HTTP 400 / 422**: Invalid request payload, invalid provider/model selection, or disabled agent execution attempt (`ValidationError`).
- **HTTP 403**: Blocked by `HighRiskGuard` (e.g., path traversal or sensitive `.env`/`.git` read on `GET /{project_id}/file`).
- **HTTP 404**: Missing project, workflow run, or workspace file (`EntityNotFoundError`).
- **HTTP 503**: Database connectivity failure on `GET /api/v1/health`.
- **SSE Error / Guardrail Events**: Pre-LLM blocks and `TokenBudgetExceededError` are surfaced cleanly as structured chat/SSE metadata (`guardrail_blocked: true`) without crashing the HTTP server.

### 4. External System Integrations

| Integration | Adapter / Module | Protocol / Mechanism | Security & Reliability Controls | Status |
| :--- | :--- | :--- | :--- | :---: |
| **Cloud LLM Providers** (Gemini, Groq, OpenRouter, OpenAI, Anthropic, DeepSeek, Custom) | `src/infrastructure/llm/litellm_adapter.py` | Async HTTPS via LiteLLM (`acompletion`) | Env-based keys, secret redaction, 6 transient retries, fallback provider/model | `Implemented` |
| **Local LLM Runtime (Ollama)** | `src/infrastructure/llm/ollama_adapter.py` | HTTP REST (`OLLAMA_BASE_URL`, default `http://localhost:11434`) | Local-only inference, zero token cost | `Implemented` |
| **Local Git & Remote Push** | `src/infrastructure/git/git_service.py` | Subprocess Git CLI (`channel-app`, `mock-vendor-api`) | Conventional commits, `HighRiskGuard` HTTPS-only SSRF check + pre-push secret scan | `Implemented` |
| **Generated App Runtime** | `src/infrastructure/execution/process_manager.py`, `docker_sandbox.py` | Trusted local subprocess mode or hardened Docker mode with dynamic ports | Env scrubbing, command allowlists, digest-pinned images, read-only rootfs, CPU/memory/PID/network limits, cleanup | `Implemented` *(Docker mode live-verified; local mode explicit)* |
| **Relational Database** | `src/infrastructure/db/session.py` | SQLAlchemy 2.x + Alembic | SQLite WAL locally; PostgreSQL 16 path with transactional migrations and locking | `Implemented` *(PostgreSQL live-verified; SQL Server future target)* |

### 5. Related Documents

- [04_LLD_TDD.md](./04_LLD_TDD.md) — Internal port protocols and frontend `api.ts` integration
- [06_LLM_GATEWAY_AND_MODEL_MANAGEMENT.md](./06_LLM_GATEWAY_AND_MODEL_MANAGEMENT.md) — Detailed LLM provider routing and pricing
- [08_AI_GOVERNANCE_GUARDRAILS_AND_SECURITY.md](./08_AI_GOVERNANCE_GUARDRAILS_AND_SECURITY.md) — Guardrails enforced at API boundaries
- [09_DATABASE_DESIGN.md](./09_DATABASE_DESIGN.md) — Underlying 22-table database schema

---

## 11. Software Test Plan & Test Cases — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-STP-011` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Prod-Grade-Agents`; current remediation working tree |
| **Last Updated** | `2026-12-11` |
| **Audience** | QA Engineers, Backend/Frontend Developers, Release Managers, Auditors |

### 1. Test Strategy & Scope

AAISE enforces a multi-layered automated testing strategy executed via **Pytest** (`pyproject.toml`, `.venv\Scripts\pytest`) and **TypeScript / ESLint** checks (`frontend/package.json`).

| Test Layer | Location | Module Count | Scope | Execution Status in This Baseline |
| :--- | :--- | :---: | :--- | :---: |
| **Unit Tests** | `tests/unit/test_*.py` | Current repository suite | Domain models, agents, guardrails, LangGraph routing, LLM resilience, Git, SAST, contract validation, auth, observability, and database portability | `Implemented` *(targeted and full runs recorded in `docs/PROGRESS.md`/handover; environment-sensitive DB tests require the selected database service)* |
| **Integration Tests** | `tests/integration/test_*.py` | Current repository suite | FastAPI routes, SQLite/PostgreSQL DB paths, live LLM probes, black-box QA, Docker sandbox, and topology scenarios | `Implemented` *(live Docker/PostgreSQL suites require Docker Desktop and are explicitly environment-gated)* |
| **Frontend Static Checks** | `frontend/` | — | `tsc --noEmit`, `npm run lint` (`eslint`), `npm run build` | `Implemented` *(Verified in `docs/PROGRESS.md`)* |
| **Performance / Load Tests** | — | 0 | Automated concurrency & stress benchmarking | `Not Implemented` |

### 2. Canonical Test Case Catalog (`TC-001` to `TC-015`)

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

### 3. Requirements Traceability Matrix (RTM)

| Business Req | Functional / NFR | Implementing Modules | Test Cases | Coverage Status |
| :---: | :--- | :--- | :--- | :---: |
| `BR-001` | `FR-001`, `FR-002`, `FR-003`, `NFR-004` | `projects.py`, `workflow.py`, `workspace_utils.py`, `intent_classifier.py`, `ChatPanel.tsx` | `TC-002`, `TC-003` | `Partial` |
| `BR-002` | `FR-006` | `doc_reviewer.py`, `prompt_engine/vault.py` | `TC-005`, `TC-014` | `Implemented` |
| `BR-003` | `FR-004`, `FR-005` | `graph_builder.py`, `orchestrator_service.py`, `AgentConfigModal.tsx` | `TC-004` | `Implemented` |
| `BR-004` | `FR-007`, `FR-008` | `mock_developer.py`, `main_coder.py`, `git_service.py` | `TC-006`, `TC-007`, `TC-015` | `Implemented` |
| `BR-005` | `FR-009` | `qa_engineer.py`, `graph_builder.py` | `TC-008` | `Partial` |
| `BR-006` | `FR-010` | `security_reviewer.py`, `deterministic_sast.py` | `TC-009` | `Implemented` |
| `BR-007` | `FR-011`, `NFR-005` | `approval_engine.py`, `checkpointer.py`, `ApprovalCard.tsx` | `TC-001`, `TC-010` | `Partial` |
| Architecture requirement | `NFR-008` | `src/domain/`, `src/ports/`, `src/application/`, `src/infrastructure/`, `src/api/` | Layer structure inspected. No dedicated dependency-boundary test is mapped. | `Not Verified` (automated boundary check) |
| `BR-008` | `FR-004`, `FR-012` | `litellm_adapter.py`, `ollama_adapter.py`, `provider_resolver.py`, `token_tracker.py`, `analytics.py` | `TC-011`, `TC-013` | `Implemented` |
| `BR-009` | `FR-012`, `NFR-002`, `NFR-007` | `pre_llm_guardrail.py`, `tool_gate.py`, `limits.py`, `output_guardrail.py`, `high_risk_guard.py` | `TC-012` | `Implemented` |
| `BR-010` | `NFR-001`, `NFR-003`, `NFR-006` | `docker_sandbox.py`, `auth.py`, `session.py`, `docker-compose.yml` | Docker mode, JWT/RBAC, and PostgreSQL 16 are implemented; platform deployment containers and SQL Server remain future scope | `Partial` |

### 4. User Acceptance Testing (UAT) Criteria

Before releasing any milestone to pilot users, the following UAT gates must be verified with authentic CLI/UI evidence:

1. **End-to-End Pipeline Gate**: Creating a new project via chat produces non-empty `docs/TECHNICAL_DESIGN.md` and test specs viewable in the Artifacts pane, pauses at Specification Approval, generates buildable code on approval, runs Agent 4 & Agent 5 when enabled, and allows ZIP download.
2. **Honest Skip Gate**: Disabling Agent 4 or Agent 5 produces explicit `SKIPPED` / `NOT_SCANNED` records and displays the High-Risk Release Warning banner—never `PASSED`.
3. **Safety Gate**: Adversarial prompt injection, `.env` file read attempts, and non-HTTPS/private-IP Git push targets are visibly blocked and logged.

### 5. Related Documents

- [02_SRS.md](./02_SRS.md) — Source functional and non-functional requirements
- [08_AI_GOVERNANCE_GUARDRAILS_AND_SECURITY.md](./08_AI_GOVERNANCE_GUARDRAILS_AND_SECURITY.md) — Security controls verified by `TC-009` and `TC-012`
- [12_AI_EVALUATION_AND_PERFORMANCE_BENCHMARKING.md](./12_AI_EVALUATION_AND_PERFORMANCE_BENCHMARKING.md) — AI quality & benchmark methodology

---

## 12. AI Evaluation & Performance Benchmarking — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-EVAL-012` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified — Benchmarks Not Yet Executed)` |
| **Git Baseline** | Branch `Prod-Grade-Agents`; current remediation working tree |
| **Last Updated** | `2026-12-11` |
| **Audience** | AI Engineers, QA Leads, Platform Architects, FinOps Stakeholders |

### 1. Purpose

This document defines AAISE's as-built AI output quality controls, hallucination prevention mechanisms, real-time telemetry observability, and the standardized benchmarking methodology for future quantitative evaluations.

> **Evidence Integrity Notice**: Quantitative LLM accuracy percentages, P95 latency baselines, and concurrency throughput benchmarks have **not** been executed in this documentation baseline and are therefore marked `Not Verified`. No synthetic benchmark numbers are fabricated in this document.

### 2. Implemented AI Quality & Hallucination Controls

| Evaluation Dimension | Mechanism & Source File | How It Works | Status |
| :--- | :--- | :--- | :---: |
| **Spec-to-Test Alignment** | Agent 1 Automated Spec Cross-Check Critic (`src/application/agents/doc_reviewer.py`, `src/application/prompt_engine/wrapper.py`) | Evaluates 5 audit dimensions (Endpoint/Scope Fidelity, Data Model & Validation, Auth/Security Scope, TDD <-> Test Spec Alignment, Completeness/No Truncation) and auto-repairs TDD gaps before Human Approval | `Implemented` |
| **Stack-Specific Code Verification** | Agent 3 (`src/application/agents/main_coder.py`) | .NET runs `dotnet build`, Python runs `compileall` for syntax, and Next.js checks JSON configuration when present. The coding loop allows up to five attempts. These checks do not execute unit tests. | `Implemented` |
| **HTTP and .NET Test Execution** | Agent 4 (`src/application/agents/qa_engineer.py`) | Can execute live HTTP checks and run `dotnet test` when an xUnit project exists. A failed server startup can return planned cases, which leaves execution unverified even if the report contains pass labels. | `Partial` |
| **Security Finding Grounding** | `OutputGuardrailService.validate_and_ground_security_audit` (`src/application/guardrails/output_guardrail.py`) + `deterministic_sast.py` | Filters out hallucinated LLM file paths not present on disk and merges zero-token deterministic SAST findings so missed vulnerabilities are preserved | `Implemented` |
| **Adversarial Safety Eval** | 6-Layer Red-Team Suite (`tests/unit/test_guardrails_redteam.py`) | Automated adversarial unit suite attacking prompt injection, PII, tool allowlists, budget caps, destructive code outputs, SSRF pushes, and drift alerts | `Implemented` |
| **Drift & Anomaly Detection** | Analytics Overview Alerts (`src/api/routes/analytics.py`) | Continuously computes `BUDGET_DRIFT` (>=80% token/cost cap), `QA_FAILURE_DRIFT` (<70% pass rate across >=2 runs), `GUARDRAIL_BLOCKED`, and open `CRITICAL`/`HIGH` `SECURITY_FINDINGS` | `Implemented` |

### 3. Token, Cost & Latency Telemetry Architecture

Every LLM invocation passing through `BaseAgent.execute_llm()` (`src/domain/agent_base.py`) records live performance telemetry via `TokenTrackerService` (`src/infrastructure/llm/token_tracker.py`):

- **Per-Invocation Metrics (`llm_invocations`, `token_usage`)**: `provider`, `model_name`, `prompt_tokens`, `completion_tokens`, `total_tokens`, `estimated_cost_usd` (derived from `config/llm_config.json`), `latency_ms`, and `success`.
- **UI Visibility**: Displayed per-agent in chat cards (`ChatPanel.tsx`), in the right-hand `TelemetryPanel.tsx`, and aggregated across projects in `AnalyticsDashboardModal.tsx` (`GET /api/v1/analytics/overview`, `GET /api/v1/analytics/tokens`).

### 4. Planned Quantitative Evaluation & Performance Benchmark Framework

To transition AAISE from POC to enterprise production, the following benchmark suites are defined as `Planned` / `Not Verified`:

| Benchmark ID | Dimension | Target Metric Definition | Baseline Status |
| :---: | :--- | :--- | :---: |
| `EVAL-001` | **End-to-End Task Completion Rate** | Percentage of golden SRS prompts reaching `QA PASSED` + `Security >= 80/100` within <= 2 remediation cycles | `Not Verified` (`Planned`) |
| `EVAL-002` | **First-Attempt Build Success Rate** | Percentage of Agent 3 syntheses compiling on Attempt 1 (without self-healing retries) across `.NET`, `FastAPI`, and `Next.js` | `Not Verified` (`Planned`) |
| `EVAL-003` | **Token Efficiency per Delivered Endpoint** | Mean total tokens and USD cost per generated CRUD/workflow endpoint across Gemini, Groq, OpenRouter, and Ollama | `Not Verified` (`Planned`) |
| `EVAL-004` | **API & SSE Dispatch Latency** | P50 / P95 response time of non-LLM FastAPI endpoints (`/health`, `/projects`, `/analytics/overview`) against the `< 200ms` NFR target | `Not Verified` (`Planned`) |
| `EVAL-005` | **Concurrent Project Throughput** | Max concurrent workflow runs before SQLite WAL write lock contention triggers (informing PostgreSQL migration sizing) | `Not Verified` (`Planned`) |

### 5. Related Documents

- [06_LLM_GATEWAY_AND_MODEL_MANAGEMENT.md](./06_LLM_GATEWAY_AND_MODEL_MANAGEMENT.md) — Pricing tables and budget caps
- [08_AI_GOVERNANCE_GUARDRAILS_AND_SECURITY.md](./08_AI_GOVERNANCE_GUARDRAILS_AND_SECURITY.md) — 6-layer guardrails and deterministic SAST
- [11_SOFTWARE_TEST_PLAN_AND_TEST_CASES.md](./11_SOFTWARE_TEST_PLAN_AND_TEST_CASES.md) — Automated test suite inventory

---

## 13. Deployment & DevOps Guide — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-OPS-013` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Local POC + Enterprise Target)` |
| **Git Baseline** | Branch `Prod-Grade-Agents`; current remediation working tree |
| **Last Updated** | `2026-12-11` |
| **Audience** | DevOps Engineers, Platform Administrators, Release Engineers, SREs |

### 1. Deployment Architecture Diagram

*Diagram Scope: **Current local POC with optional production database/sandbox paths** (`Prod-Grade-Agents`). Full platform deployment containers remain a future target.*

```mermaid
flowchart TB
    subgraph LocalHost["As-Built Local POC Host (Windows / Dev Workstation)"]
        Browser["Engineer Browser (http://localhost:8080)"]
        NextJS["Next.js 16 Frontend Server (Port 8080 - npm run dev)"]
        FastAPI["FastAPI / Uvicorn Backend (Port 8081 - run_backend.py)"]
        SQLite[("SQLite DB (./data/aaise.db - WAL Mode)")]
        Workspaces["Local Project Workspaces (./workspace/{Slug}_{id})"]
        GenApps["Generated Apps (Trusted Local or Docker Sandbox Mode)"]
        Sandbox["Hardened Docker Sandbox (Optional Runtime Mode)"]
        Ollama["Local Ollama Runtime (Port 11434 - Optional)"]

        Browser -->|"HTTP / SSE"| NextJS
        Browser -->|"REST / SSE (/api/v1)"| FastAPI
        FastAPI <--> SQLite
        FastAPI <--> Workspaces
        FastAPI --> GenApps
        GenApps -.-> Sandbox
        FastAPI --> Ollama
    end

    subgraph CloudExternal["External Cloud Services"]
        CloudLLMs["Cloud LLM APIs (Gemini, Groq, OpenRouter, OpenAI, Anthropic)"]
        RemoteGit["HTTPS Git Remotes (GitHub / GitLab - Optional Push)"]
    end

    subgraph EnterpriseTarget["Future Full-Platform Deployment Target"]
        LB["Reverse Proxy / TLS + OAuth2 Auth Gateway (Planned)"]
        AppPods["Containerized Frontend & FastAPI Services (Planned)"]
        Postgres[("Managed PostgreSQL (Supported) / SQL Server (Future)")]
        DockerPool["Ephemeral Docker Sandbox Pool (Supported Runtime Pattern)"]
        LB --> AppPods
        AppPods --> Postgres
        AppPods --> DockerPool
    end

    FastAPI -->|"HTTPS (LiteLLM)"| CloudLLMs
    FastAPI -->|"HTTPS Only (HighRiskGuard)"| RemoteGit
```

**Source Verification References**:

- Local Startup: `start_all.ps1`, `start_all.bat`, `run_backend.py`, `frontend/package.json`
- Database & Migrations: `alembic.ini`, `alembic/versions/`, `src/infrastructure/db/session.py`
- Process Runtime: `src/infrastructure/execution/process_manager.py`

### 2. Local POC Installation & Startup Runbook

#### 2.1 Prerequisites

- Python `3.11+` with virtual environment (`.venv`)
- Node.js `20+` and `npm` (for Next.js frontend)
- Git CLI installed and on `PATH`
- Target runtime SDKs for generated projects (e.g., `.NET SDK` for C# projects, Python for FastAPI, Node.js for Next.js)
- At least one configured LLM API key in `.env` (copied from `.env.example`) or a running Ollama instance on port `11434`

#### 2.2 Environment Setup & Database Migration

1. Copy `.env.example` to `.env` and populate required provider API keys (e.g., `GEMINI_API_KEY=<GEMINI_API_KEY>`). Never commit `.env`.
2. Install Python dependencies inside `.venv`:

   ```powershell
   .\.venv\Scripts\pip install -r requirements.txt
   ```

3. Apply Alembic migrations to initialize `./data/aaise.db`:

   ```powershell
   .\.venv\Scripts\alembic upgrade head
   ```

4. Install frontend dependencies:

   ```powershell
   Set-Location frontend
   npm install
   ```

#### 2.3 Launching the Platform

- **One-Command Windows Launch**: Run `.\start_all.ps1` (or `start_all.bat`), which spawns:
  - **Backend API**: `.venv\Scripts\python.exe run_backend.py` -> `http://localhost:8081` (Swagger UI: `http://localhost:8081/docs`)
  - **Frontend UI**: `npm run dev` (in `frontend/`) -> `http://localhost:8080`
- **Health Verification**: Confirm `GET http://localhost:8081/api/v1/health` returns HTTP `200` with database status healthy.

### 3. DevOps, Git Strategy & CI/CD Status

- **Generated Project Branching (`Implemented`)**: Modified GitFlow (`main`, `develop`, `feature/*`, `fix/*`, `security/*`, `release/*`) with Conventional Commits (`feat:`, `fix:`, `test:`, `sec:`, `docs:`) and paired commit hashes recorded in `git_release_manifests` (`src/infrastructure/git/git_service.py`).
- **Prompt Vault Compilation (`Implemented`)**: `python scripts/lock_prompts.py --compile` compiles `vault.py` to `vault.pyc` (optimization level 2) prior to packaging.
- **Automated CI/CD Pipelines (`Not Verified` / `Partial`)**: Local verification relies on `pytest -v`, `tsc --noEmit`, `npm run lint`, and `npm run build`. Full enterprise CI/CD deployment pipelines and container image builds are `Planned`.

### 4. Monitoring, Observability & Logging

| Signal | Source | Retention / Access | Status |
| :--- | :--- | :--- | :---: |
| **Application & Uvicorn Logs** | `run_backend.py` (`log_level="info"`), Python `logging` | Console / stdout | `Implemented` |
| **Generated App Process Logs** | `ProcessManager` (`process_manager.py`) | In-memory rolling deque (1,000 lines/process) via `GET /api/v1/projects/{id}/logs` | `Implemented` |
| **Workflow & Guardrail Events** | `workflow_events`, `llm_invocations`, `token_usage` tables | Durable in SQLite; surfaced via `/api/v1/analytics/*` and `AnalyticsDashboardModal.tsx` | `Implemented` |
| **Centralized Observability** | `src/infrastructure/observability.py`, `/metrics` | Structured JSON logs, low-cardinality Prometheus metrics, OTel-compatible spans, workflow event audit rows | `Implemented`; external collector/export dashboards remain future deployment work |

### 5. Disaster Recovery & Rollback Procedures

1. **Database Backup (SQLite POC)**: Stop the backend cleanly (or checkpoint WAL) and copy `./data/aaise.db` to an external backup location.
2. **Schema Migration Rollback**: Run `.\.venv\Scripts\alembic downgrade -1` (verify against `alembic/versions/` before downgrading in shared environments).
3. **Generated Codebase Rollback**: Every generated project repository maintains Git history (`channel-app/`, `mock-vendor-api/`) and paired commit hashes in `git_release_manifests`; roll back using standard `git checkout <commit_hash>` or `git revert`.
4. **Prompt Vault Recovery**: If locked with `scripts/lock_prompts.py --lock`, restore plaintext prompts via `python scripts/lock_prompts.py --restore` (from `vault.py.bak`).

### 6. Related Documents

- [09_DATABASE_DESIGN.md](./09_DATABASE_DESIGN.md) — Alembic migration history and PostgreSQL readiness
- [14_USER_AND_ADMINISTRATOR_MANUAL.md](./14_USER_AND_ADMINISTRATOR_MANUAL.md) — Day-2 administration and configuration
- [15_PROJECT_ROADMAP_AND_KNOWN_LIMITATIONS.md](./15_PROJECT_ROADMAP_AND_KNOWN_LIMITATIONS.md) — Enterprise deployment roadmap

---

## 14. User & Administrator Manual — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-MAN-014` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Prod-Grade-Agents`; current remediation working tree |
| **Last Updated** | `2026-12-11` |
| **Audience** | End Users (Software Engineers, QA, AppSec) and Platform Administrators |

### Part 1 — End-User Manual

#### 1.1 Workspace Layout (`http://localhost:8080`)

AAISE presents a three-pane IDE workspace (`frontend/app/page.tsx`):

1. **Left Sidebar (`ProjectSidebar.tsx`)**: Create (`+ New Project`), switch, or delete projects.
2. **Center Chat & Agent Activity (`ChatPanel.tsx`)**: Submit requirements, upload documents/ZIP codebases, switch between **Unified Pipeline** and **Modular Agent** modes, monitor real-time SSE agent progress, stop active runs (`Stop`), and act on Human Approval or Clarification cards.
3. **Right Inspector Panes (`frontend/components/panes/`)**:
   - **Artifacts (`ArtifactViewer.tsx`)**: Browse and copy generated files (`docs/TECHNICAL_DESIGN.md`, test specs, source files).
   - **Code Diff (`DiffViewer.tsx`)**: Inspect Git diffs across generated repositories.
   - **Test Results (`TestResultsTable.tsx`)**: View interactive Agent 4 HTTP contract & unit test outcomes.
   - **Security (`SecurityReportTable.tsx`)**: View Agent 5 Security Score (`0–100`), OWASP Top 10 posture, and CWE findings.
   - **Telemetry (`TelemetryPanel.tsx`)**: Track token usage, latency, and estimated USD cost.

#### 1.2 Standard Unified Pipeline Workflow

1. Click **`+ New Project`** in the sidebar and select or specify your target stack (`.NET C#`, `Python FastAPI`, or `TypeScript Next.js`).
2. *(Optional)* Click **`Configure`** in the top header (`AgentConfigModal.tsx`) to enable/disable optional agents (Agent 2 Mock Dev, Agent 4 QA, Agent 5 Security) or override per-agent LLM provider/model settings.
3. Ensure **`Unified Pipeline`** is selected at the bottom of the chat panel, type your requirements (or attach a Markdown/PDF/DOCX/TXT SRS or existing ZIP codebase), and submit.
4. **Specification Review Gate**: Agent 1 generates `docs/TECHNICAL_DESIGN.md` and the test specification, runs its automated 5-dimension cross-check audit, and pauses at an **`ApprovalCard`**:
   - Review files in the **Artifacts** tab.
   - Click **`Approve & Continue`** to proceed to code generation, or **`Request Changes`** with feedback comments to revise the spec.
5. **Implementation, QA & Security**: Agents 2/3 generate and commit code; Agent 4 runs black-box QA (with up to 2 autonomous remediation cycles if failures occur); Agent 5 performs read-only deterministic SAST + LLM auditing.
6. **Run & Export**: Click **`Run Project`** in the top header to launch the generated app locally (`POST /api/v1/projects/{id}/run`), or use the download action to export the full workspace as a `.zip` archive.

#### 1.3 Modular Agent Mode

Switch the chat mode toggle from **`Unified Pipeline`** to **`Modular Agent`** to invoke a single agent independently (`solo_agent = "agent1".."agent5"`) without auto-advancing the rest of the pipeline—useful for targeted doc reviews, re-running QA, or running a standalone security scan on an imported ZIP project.

#### 1.4 Conversational Q&A & Stopping Runs

- Ask questions about an uploaded SRS or generated TDD directly in chat (e.g., *"Explain point 5 of the SRS"*); the intent classifier routes Q&A queries directly without starting a full build pipeline.
- Click the red **`Stop`** button at any time to invoke `POST /api/v1/workflow/{run_id}/cancel` and halt an in-flight run.

---

### Part 2 — Administrator Guide

#### 2.1 Managing LLM Providers & API Keys

1. **API Keys (`.env`)**: Store cloud keys strictly in `.env` (never in `config/llm_config.json` or the database):
   - `GEMINI_API_KEY=<GEMINI_API_KEY>`
   - `GROQ_API_KEY=<GROQ_API_KEY>`
   - `OPENROUTER_API_KEY=<OPENROUTER_API_KEY>`
   - `ANTHROPIC_API_KEY=<ANTHROPIC_API_KEY>`
   - `OPENAI_API_KEY=<OPENAI_API_KEY>`
   - `DEEPSEEK_API_KEY=<DEEPSEEK_API_KEY>`
   - `OLLAMA_BASE_URL=http://localhost:11434`
   *(Note: `LiteLLMAdapter._get_api_key()` reads `.env` dynamically, so key updates take effect on the next LLM call.)*
2. **Default Models & Pricing (`config/llm_config.json`)**: Update `providers.<name>.default_model`, `available_models`, `pricing`, and `agent_assignments` (`AGENT_1`..`AGENT_5`).

#### 2.2 Configuring Guardrails & Execution Limits

- **Content & Safety Patterns (`config/guardrails_config.json`)**: Customize `jailbreak_patterns`, `malicious_request_patterns`, `system_internals_patterns`, `pii_patterns`, `software_domain_keywords`, and `secrets_patterns`.
- **Budget & Timeout Caps (Environment Variables read by `src/application/guardrails/limits.py`)**:
  - `AAISE_MAX_PROJECT_TOKENS` (default `10_000_000` in current testing baseline; recommended `500_000` for production)
  - `AAISE_MAX_PROJECT_COST_USD` (default `5.0`)
  - `AAISE_GRAPH_RECURSION_LIMIT` (default `25`)
  - `AAISE_WORKFLOW_TIMEOUT_SECONDS` (default `900.0`)

#### 2.3 Locking Runtime Prompts

To protect intellectual property in distributed deployments (`scripts/lock_prompts.py`):

- Compile only: `python scripts/lock_prompts.py --compile`
- Compile and lock (removes plaintext `vault.py`, creates `vault.py.bak`): `python scripts/lock_prompts.py --lock`
- Restore plaintext source: `python scripts/lock_prompts.py --restore`

#### 2.4 Monitoring Telemetry & Safety Alerts

Open **`Telemetry & QA`** in the top header (`AnalyticsDashboardModal.tsx`) to monitor cross-project token spend, cost breakdown, QA pass rates, security findings, and active **Safety & Drift Alerts** (`GUARDRAIL_BLOCKED`, `BUDGET_DRIFT`, `QA_FAILURE_DRIFT`, `SECURITY_FINDINGS`).

### 3. Related Documents

- [10_API_AND_INTEGRATION_SPECIFICATION.md](./10_API_AND_INTEGRATION_SPECIFICATION.md) — Underlying REST & SSE endpoints
- [13_DEPLOYMENT_AND_DEVOPS_GUIDE.md](./13_DEPLOYMENT_AND_DEVOPS_GUIDE.md) — Installation, startup, and rollback procedures

---

## 15. Project Roadmap & Known Limitations — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-RMP-015` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Prod-Grade-Agents`; current remediation working tree |
| **Last Updated** | `2026-12-11` |
| **Audience** | Executive Sponsors, Product Owners, Engineering Leads, Platform Users |

### 1. Current Release Baseline Summary (Enterprise POC v0.1.0)

Milestones completed through the `Prod-Grade-Agents` remediation working tree (verified in `docs/PROGRESS.md` and `docs/HANDOVER_REPORT.md`):

- **Core platform**: Clean Modular Monolith foundation, SQLite local persistence with a verified PostgreSQL 16 path (28 ORM tables at current head), provider-agnostic LLM Gateway, dual-repository local Git manager, five specialized AI agents, dynamic LangGraph orchestrator with durable checkpointing, Next.js 16 / React 19 streaming chat IDE, and E2E topology scenarios.
- **Hardening & Governance (Steps 118–151)**:
  - 6-layer defense-in-depth AI Guardrails + automated Red-Team test suite (`tests/unit/test_guardrails_redteam.py`).
  - Deterministic pre-LLM SAST engine + dual-repo scanning + 0–100 OWASP Top 10 Security Score (`deterministic_sast.py`).
  - Agent 1 automated 5-dimension Spec Cross-Check Critic & targeted TDD auto-repair (`doc_reviewer.py`).
  - Human-readable project workspace naming (`workspace_utils.py`) and ZIP codebase import/export (`projects.py`).
  - Complete 15-document enterprise documentation suite (`docs/enterprise/`).

### 2. Known Limitations (As-Built POC)

| Limitation ID | Area | Current POC Behavior | Risk / Impact | Target Mitigation |
| :---: | :--- | :--- | :--- | :--- |
| `LIM-001` | **Trusted Local Execution Option** | Local mode still uses `subprocess.Popen`; Docker mode provides the hardened isolated runtime | Local mode is suitable only for trusted development workspaces | Use `AAISE_EXECUTION_MODE=docker` for untrusted generated-code execution |
| `LIM-002` | **Identity Scope** | JWT/RBAC and project isolation are implemented; SSO/OAuth2 and tenant administration are not | Enterprise identity federation is not yet available | Add SSO/OAuth2 and tenant-level administration if required |
| `LIM-003` | **SQLite Write Concurrency** | SQLite remains single-writer and local-file-bound by default | Limits horizontal scaling when local mode is used | Use the verified PostgreSQL 16 path for concurrent/shared deployments |
| `LIM-004` | **Static Per-Agent Model Defaults** | Default provider/model per agent is statically read from `config/llm_config.json` unless manually overridden per project | Does not automatically optimize model selection for task complexity or available API keys | Implement AI-driven Auto LLM Assignment with manual override |
| `LIM-005` | **Full QA Suite Re-Run on Remediation** | During QA remediation cycles, Agent 4 re-runs and displays the entire test suite instead of only previously failed test cases | Extra runtime, token overhead, and noisy remediation reports | Implement targeted failed-test-only remediation retesting |
| `LIM-006` | **Modular Mode Guidance** | Modular Agent mode runs a single selected agent and stops without suggesting the logical next agent | Users must manually decide the next step in modular workflows | Emit clickable `next_agent_suggestions` after modular runs |
| `LIM-007` | **Hardcoded Windows MinGit Path** | `src/api/main.py` prepends a workstation-specific WinGet MinGit path to `PATH` | Non-portable on Linux/macOS or different Windows Git install locations | Move optional Git binary path to an environment variable |
| `LIM-008` | **Domain Coupling in `BaseAgent`** | `src/domain/agent_base.py` imports SQLAlchemy `Session` and concrete LLM infrastructure classes | Minor Hexagonal Architecture boundary violation | Move `BaseAgent` to `src/application/` or inject port abstractions |
| `LIM-009` | **Unverified Quantitative Benchmarks** | No automated P95 latency, load, or golden-dataset LLM accuracy benchmark suite has been executed yet | Lack of formal SLA baselines for capacity planning | Execute `EVAL-001`..`EVAL-005` benchmark suite (`12_AI_EVALUATION_AND_PERFORMANCE_BENCHMARKING.md`) |
| `LIM-010` | **QA startup evidence** | On startup failure, the live runner can return planned cases to reporting | Pass labels can appear without executed requests | Record startup failure separately from executed test results |
| `LIM-011` | **Specification approval inference** | An existing TDD can count as approved without a recorded decision | Coding can proceed without a fresh approval for that specification | Require recorded approval for the reviewed artifact |
| `LIM-012` | **ZIP export filtering** | The archive skips selected directories and can include sensitive files present in the workspace | Exported archives may carry local secrets | Apply sensitive-file filtering in the export path |

### 3. Reconciled Variances vs. Legacy Documentation

| Topic | Legacy Docs (`AGENTS.md` / `docs/REQUIREMENTS.md`) | Current Remediation Working Tree (`Prod-Grade-Agents`) |
| :--- | :--- | :--- |
| **Database** | Microsoft SQL Server (`AI_SoftwareEngineer`) in legacy docs | SQLite local default plus supported PostgreSQL 16 path via SQLAlchemy 2.x/Alembic |
| **Execution Sandbox** | Ephemeral Docker containers (`ADR-005`) | Trusted local mode by default, hardened Docker mode available and live-verified |
| **Default Agent Models** | Mixed Gemini + Groq + Local Ollama (`ADR-006`) | All 5 default to Gemini Flash/Flash-Lite in `config/llm_config.json` |
| **QA Remediation Cap** | Default 3 iterations (`FR-07.3`) | Strictly capped at 2 cycles (`graph_builder.py` line 158) |
| **Frontend Charting** | `Recharts` listed in stack | Not installed in `frontend/package.json` |
| **Token Budget Default** | `500,000` tokens | Temporarily raised to `10,000,000` for testing (`limits.py` line 14) |

### 4. Product Roadmap

#### Phase A — Near-Term Engineering Enhancements (Tracked in `docs/TOMORROW_ACTION_PLAN.md`)

1. **DB-Agnostic PostgreSQL Readiness**: Completed for PostgreSQL 16; keep SQL Server compatibility as a future validation target.
2. **AI-Driven Auto LLM Assignment**: Dynamically recommend/assign optimal provider & model per agent based on role, stack, complexity, and live API key availability.
3. **Next-Agent Suggestions in Modular Mode**: Surface one-click recommended next-agent actions after each modular run in `ChatPanel.tsx`.
4. **Targeted QA Remediation Retesting**: Track previously failed test IDs and execute/display only those failed cases during remediation passes (with optional full regression).

#### Phase B — Remaining Enterprise Hardening (`In Progress`)

1. **Containerized Platform Deployment**: Add backend/frontend deployment containers if deployment outside trusted local development is required; generated-app Docker sandbox is already implemented.
2. **Enterprise Identity Federation**: Add SSO/OAuth2 and tenant administration on top of implemented JWT/RBAC.
3. **Cassette and Runtime Evidence**: Complete recorded-LLM integration coverage and reproducible `samples/` demonstrations.
4. **Quantitative AI Benchmarking**: Automated golden-dataset evaluation harness (`EVAL-001`..`EVAL-005`) and performance load testing.

### 5. Related Documents

- [README.md](./README.md) — Complete 15-document suite index
- [01_BRD.md](./01_BRD.md) — Business scope and objectives
- `docs/TOMORROW_ACTION_PLAN.md` — Active near-term engineering backlog
- `docs/PROGRESS.md` — Chronological development and verification log
