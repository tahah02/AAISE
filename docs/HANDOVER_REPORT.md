# AAISE Platform — Remediation & Engineering Handover Report

**Branch:** `main` (merged from `Prod-Grade-Agents` via PR #4)  
**Evaluation Baseline:** `evaluation/06-findings-and-risks.md` & `evaluation/07-improvement-roadmap.md`

---

## 1. Executive Summary

| Priority | Completed | Pending | Highlights |
| :--- | :---: | :---: | :--- |
| **P0 - Adoption Blockers** | **3 / 3** | None | Live E2E demo evidence (`samples/`), 2-tier LLM failover & live-verified hardened Docker sandbox |
| **P1 - Enterprise Readiness** | **6 / 6** | None | Recorded-LLM Cassette CI Suite + Live Smoke, JWT Auth & RBAC + Login/Team UI, Semantic Guardrails, Observability, Approval Timeouts, SAST Fix |
| **P2 - Quality & Reliability** | **5 / 5** | None | Rate Limit/Circuit Breaker/Budget Pause, OpenAPI Contract Validation, Live PostgreSQL 16, Semgrep/Bandit SAST Merge, 23 Vitest + 3 Playwright E2E + CI |
| **P3 - Future Enhancements** | **0 / 3** | `P3-1`, `P3-2`, `P3-3` | Deferred to future roadmap (Chaos QA, Multi-Language Parity, Brownfield Pipeline) |

**Overall P0–P2 Feature & Hardening Completion:** **14 / 14 items completed and verified (100% of P0–P2 roadmap).**

---

## 2. Completed Remediations & Key Files

### P0 - Core Reliability & Isolation
| ID | Finding | Summary of Fix | Key Files |
| :--- | :--- | :--- | :--- |
| **P0-1** | `F-001` | Reproducible live end-to-end demonstration evidence across 3 canonical C# ASP.NET Core 8.0 BRDs (Simple CRUD, 5-Agent Vendor Integration, Brownfield Surgical Patch) executed on live Google Gemini (`gemini-3.5-flash-lite`), capturing secret-redacted LLM transcripts, compiled apps, passing `dotnet test` suites, live black-box QA & defect remediation logs, security audits, and Git release manifests. Also fixed Agent 4 synthetic test email PII redaction bug uncovered during live execution. | `scripts/run_demo_samples.py`, `samples/README.md`, `samples/01-simple-crud-api/`, `samples/02-vendor-integration-api/`, `samples/03-brownfield-patch/`, `src/application/agents/qa_engineer.py`, `tests/unit/test_demo_runner.py` |
| **P0-2** | `F-002` | Hardened fail-closed Docker sandbox: verified upstream SHA-256 image digests, non-root `--user`, `--read-only` rootfs, `--network=none` builds, workflow-scoped persistent cache volume, per-run `--internal` QA network + loopback TCP proxy sidecar, instance/PID-safe orphan reaper. | `src/infrastructure/execution/docker_sandbox.py`, `src/infrastructure/execution/process_manager.py`, `tests/integration/test_docker_sandbox_live.py` |
| **P0-3** | `F-003` | Cross-provider & regional 2-tier LLM fallback configured for all 5 agents, exponential backoff, secret-redacted failover logs, and accurate fallback provider/model token attribution. | `config/llm_config.json`, `src/infrastructure/llm/provider_resolver.py`, `tests/unit/test_provider_resolver.py` |

### P1 - Enterprise Security, Governance & Observability
| ID | Finding | Summary of Fix | Key Files |
| :--- | :--- | :--- | :--- |
| **P1-1** | `F-005` | Deterministic VCR/cassette replay gateway (`CassetteLLMGateway`) backed by the live Gemini transcripts in `samples/*/evidence/llm_transcript.json`, 11 full-pipeline integration tests covering Samples 01–03, self-healing, QA remediation, spec revision, optional QA/security bypass honesty, fail-closed security release blocking, checkpoints, and zero-secret cassette integrity; opt-in live LLM minimal-BRD smoke test + GitHub Actions CI gating (`backend-ci.yml`). Also fixed `GitService.create_release_manifest()` to accept `NOT_SCANNED` alongside `SKIPPED...` when Agent 5 is disabled. | `tests/cassettes/cassette_gateway.py`, `tests/integration/test_cassette_pipeline.py`, `tests/integration/test_live_llm_smoke.py`, `.github/workflows/backend-ci.yml`, `src/infrastructure/git/git_service.py` |
| **P1-2** | `F-006` | Gate-specific approval timeouts (Spec 24h, Code/QA/Security/Budget 4h), atomic idempotent stale-approval sweeper, `ESCALATED` status, in-app `notifications` table + SSE events (`approval_warning`, `approval_escalated`), and `409 Conflict` double-resolution guard. | `src/infrastructure/orchestration/approval_engine.py`, `alembic/versions/f6b2c4d8e910_add_approval_timeouts_and_notifications.py`, `tests/unit/test_approval_timeouts.py` |
| **P1-3** | `F-007` | Non-mutating bounded de-obfuscation (zero-width, NFKC, spaced letters, bounded base64/hex), fail-closed low-level LLM-as-judge classifier, type-aware output leakage validator (`chat`/`spec`/`code`/`diagnostic`), and pre-persistence guard in `save_chat_message()`. | `src/application/guardrails/pre_llm_guardrail.py`, `src/application/guardrails/output_guardrail.py`, `tests/unit/test_guardrails_semantic_redteam.py` |
| **P1-4** | `F-008` | Correlation-ID (`workflow_run_id`) structured JSON logging, 10 low-cardinality Prometheus metrics on `/metrics`, OTel-compatible trace spans, centralized secret-safe `WorkflowEventORM` writer, and startup/shutdown orphan `RUNNING` workflow reconciliation. | `src/infrastructure/observability.py`, `src/application/orchestration/orchestrator_service.py`, `tests/unit/test_observability.py`, `tests/unit/test_orphan_workflow_reconciliation.py` |
| **P1-5** | `F-012` | Built-in HS256 JWT auth (PBKDF2-HMAC-SHA256 600k iterations, `iss`/`aud`/UUID `jti`/TTL/weak-secret checks), 4 roles (`ADMIN`, `ARCHITECT`, `DEVELOPER`, `VIEWER`), project-level isolation, multi-process atomic DB bootstrap lock (`BEGIN IMMEDIATE` / `SELECT ... FOR UPDATE`), DB-backed workflow-bound one-time SSE tickets (SHA-256 hash only + Uvicorn `?ticket=` log redaction), `LoginGate` + `TeamAccessModal` UI, 100% `authFetch()` coverage, and environment-aware CSP/`Referrer-Policy: no-referrer`. | `src/infrastructure/auth.py`, `src/api/routes/auth.py`, `frontend/lib/api.ts`, `frontend/components/auth/LoginGate.tsx`, `frontend/components/auth/TeamAccessModal.tsx`, `tests/unit/test_auth_rbac.py`, `frontend/tests/api-auth.test.ts` |
| **P1-6** | `F-004` | Removed fabricated fallback line numbers in Agent 5; added offline `.env`/secret-file isolation (`CWE-798`, zero raw values sent to cloud LLMs). | `src/application/agents/security_reviewer.py`, `tests/unit/test_security_reviewer_agent.py` |

### P2 - Quality, Resilience & Production Database
| ID | Finding | Summary of Fix | Key Files |
| :--- | :--- | :--- | :--- |
| **P2-1** | `F-010` | Per-provider token-bucket rate limiter, failure-classified circuit breaker (retryable errors only, 3 failures/60s → `OPEN` → 300s single-probe `HALF_OPEN`), atomic DB `token_budget_ledger` (`global` → `project` lock order, `actual > estimated` delta enforcement), and idempotent `BUDGET_PAUSED` approval gate with `ADMIN`/`ARCHITECT`-only top-up & checkpoint resume. | `src/infrastructure/llm/resilience.py`, `src/application/guardrails/limits.py`, `alembic/versions/d0f6a8b2c453_add_token_budget_ledger.py`, `tests/unit/test_llm_resilience.py` |
| **P2-2** | `F-011` | Automatic OpenAPI 3.0.3 vendor contract extraction (`docs/VENDOR_OPENAPI.json`) from Agent 1 TDD, pre-QA validation of Agent 2 mock routes/response schemas and Agent 3 HTTP client calls, with automatic `DefectORM` and `WorkflowEventORM` logging. | `src/application/validation/contract_validator.py`, `src/application/agents/doc_reviewer.py`, `tests/unit/test_contract_validation.py` |
| **P2-3** | `F-009` | Production PostgreSQL 16 support via `docker-compose.yml`, fail-closed non-POC startup guard rejecting SQLite in `staging`/`production`, idempotent FK-ordered SQLite → PostgreSQL migration script + guide, and live PostgreSQL 16 integration verification. | `docker-compose.yml`, `src/infrastructure/db/session.py`, `scripts/migrate_sqlite_to_postgres.py`, `docs/POSTGRES_MIGRATION.md`, `tests/integration/test_postgres_migrations_live.py` |
| **P2-4** | `F-013` | Safe (`shell=False`, scrubbed env) deterministic SAST runner supporting polyglot **Semgrep** (Python, C#, TypeScript/JS) + **Bandit** (Python), CWE/rule extraction, `(file_path, line_number, cwe_id, rule_id)` deduplication & merge with Agent 5 LLM findings, and honest `UNAVAILABLE` reporting. | `src/application/agents/sast_runner.py`, `src/application/agents/security_reviewer.py`, `tests/unit/test_security_sast_merge.py` |
| **P2-5** | `F-015` | Vitest + React Testing Library setup with 23 component tests (`ApprovalCard`, `AgentConfigModal`, `ChatPanel`, `LoginGate`, `TeamAccessModal`, `TopHeader`, `ProjectSidebar`), 3 Playwright Chromium E2E journeys with managed `webServer`, and GitHub Actions CI workflow. | `frontend/vitest.config.ts`, `frontend/playwright.config.ts`, `frontend/tests/components/*.test.tsx`, `frontend/tests/e2e/workspace.spec.ts`, `.github/workflows/frontend-ci.yml` |

---

## 3. Quick-Start Guide for Review & Local Verification

### A. Backend & Database Setup
1. Copy `.env.example` to `.env`, configure LLM API keys, and generate a strong JWT secret:
   ```powershell
   .venv\Scripts\python.exe -c "import secrets; print('AAISE_JWT_SECRET=' + secrets.token_urlsafe(48))"
   ```
2. Apply all Alembic migrations (head: `d0f6a8b2c453`, 28 application tables):
   ```powershell
   .venv\Scripts\python.exe -m alembic upgrade head
   ```
3. Start backend & frontend:
   ```powershell
   .venv\Scripts\python.exe run_backend.py
   npm --prefix frontend run dev
   ```
4. Open `http://localhost:8080`:
   - On a fresh database, create the first **Admin** account (Bootstrap Secret is auto-hidden in local dev when unset).
   - Use the **Team** button in the top header to create `ARCHITECT`, `DEVELOPER`, and `VIEWER` accounts and assign project members.

### B. Optional Modes
- **Docker Sandbox Mode:** Set `AAISE_EXECUTION_MODE=docker` in `.env` (requires Docker Desktop running; fail-closed if unavailable).
- **PostgreSQL 16 Mode:** Run `docker compose up -d postgres`, set `DATABASE_URL=postgresql+psycopg://aaise:aaise_dev_password@127.0.0.1:5432/aaise` in `.env`, and run `python -m alembic upgrade head` (see `docs/POSTGRES_MIGRATION.md`).

---

## 4. Verification Commands & Recorded Results

| Check | Command | Recorded Result |
| :--- | :--- | :--- |
| **Backend Static Analysis** | `ruff check src tests scripts` | `All checks passed!` |
| **Backend Strict Typing** | `mypy src` | `Success: no issues found in 68 source files` |
| **Backend CI Pipeline** | `.github/workflows/backend-ci.yml` (Ruff, MyPy, Alembic SQLite + PostgreSQL 16, `pytest tests/unit tests/integration --ignore=tests/integration/test_docker_sandbox_live.py --ignore=tests/integration/test_llm_providers.py -v`) | Active on `main` (440 collected unit + integration tests; includes Linux cross-platform sandbox executable normalization, scoped SQLite FK listener & stale `.pyc` cleanup fixes) |
| **Live E2E Demo Samples (P0-1)** | `python scripts/run_demo_samples.py --sample all --provider gemini --model gemini-3.5-flash-lite` | All 3 C# ASP.NET Core samples `COMPLETED` (`01`: 12/12 xUnit + 6/6 live QA; `02`: 12/12 + 3/3 xUnit + 9/9 live dual-service QA; `03`: surgical patch diff + 12/12 clean xUnit + 6/6 live QA; 0 secret leaks) |
| **Recorded Cassette Pipeline (P1-1)** | `pytest tests/integration/test_cassette_pipeline.py tests/integration/test_live_llm_smoke.py -v` | `11 passed, 1 skipped in 28.95s` (offline CI mode); `AAISE_RUN_LIVE_SMOKE=1` live Gemini smoke `1 passed in 25.69s` |
| **Live Docker Sandbox (P0-2)** | `.venv\Scripts\python.exe -m pytest tests/integration/test_docker_sandbox_live.py -v` | `4 passed in 8.39s` |
| **Live PostgreSQL 16 (P2-3)** | `.venv\Scripts\python.exe -m pytest tests/integration/test_postgres_migrations_live.py -v` | `1 passed in 150.81s` |
| **Frontend Typecheck & Lint** | `frontend\node_modules\.bin\tsc.cmd -p frontend\tsconfig.json --noEmit` & `npm --prefix frontend run lint` | `0 errors, 0 warnings` |
| **Frontend Component Tests** | `npm --prefix frontend run test` | `5 files, 23 passed in 2.16s` |
| **Frontend Build & E2E** | `npm --prefix frontend run build` & `npm --prefix frontend run test:e2e` | `build exit 0`, `3/3 Chromium journeys passed` |

---

## 5. Remaining Items (Explicitly Tracked)

1. **Full-Stack Containerization (Optional):** PostgreSQL and generated-app sandboxes run in Docker; backend/frontend Dockerfiles for containerized platform deployment can be added if required.
2. **`P3-1` – `P3-3`:** Chaos QA fault injection, multi-language prompt parity, and full brownfield enhancement pipeline remain in the future backlog.  
  
  
  
# Folder Structure
AI-Software-Engineer-Agent-Fixes-Branch/
├── .github/
│   └── workflows/               # CI pipelines (backend-ci.yml, frontend-ci.yml)
├── alembic/
│   └── versions/                # SQLAlchemy/Alembic DB migrations (head: d0f6a8b2c453)
├── config/                      # llm_config.json, guardrails_config.json
├── data/                        # Local SQLite DB (aaise.db)
├── docs/                        # Architecture, HANDOVER_REPORT.md, POSTGRES_MIGRATION.md, enterprise/
├── evaluation/                  # Audit & roadmap MDs (01–07)
├── frontend/                    # Next.js 16 + React 19 + TypeScript + Tailwind
│   ├── app/                     # App Router pages (page.tsx, layout.tsx)
│   ├── components/              # UI components (auth/, chat/, layout/, panes/, sidebar/, modals)
│   ├── lib/                     # api.ts (centralized authFetch, SSE tickets, downloads)
│   ├── public/                  # Static assets
│   └── tests/                   # components/ (23 Vitest+RTL), e2e/ (3 Playwright), api-auth.test.ts
├── samples/                     # Reproducible P0-1 live E2E C# samples (01-crud, 02-vendor, 03-brownfield)
├── scripts/                     # Utility scripts (run_demo_samples.py, migrate_sqlite_to_postgres.py, etc.)
├── src/                         # Python 3.11+ FastAPI Backend (Hexagonal Architecture)
│   ├── api/                     # FastAPI app (main.py) & routes (auth, projects, workflow, analytics, health)
│   ├── application/             # Agents (1–5, sast_runner), chat, guardrails, orchestration, validation
│   ├── domain/                  # Core enums, exceptions, agent_base, tools, workspace utils
│   ├── infrastructure/          # auth, config, db (models/session), execution (docker_sandbox), git, llm (resilience/resolver), observability
│   └── ports/                   # Hexagonal interfaces (agent.py, llm_gateway.py)
├── tests/
│   ├── unit/                    # Unit tests (auth, resilience, SAST, contracts, guardrails, observability, etc.)
│   └── integration/             # Integration tests (live Docker sandbox, live PostgreSQL 16, CRUD)
├── workspace/                   # Generated project workspaces (gitignored runtime output)
├── docker-compose.yml           # PostgreSQL 16 service
├── pyproject.toml               # Python dependencies, Ruff, MyPy, Pytest config
├── run_backend.py               # FastAPI server entrypoint
└── .env / .env.example          # Environment configuration  
  
## Full Folder Structure
AI-Software-Engineer-Agent-Fixes-Branch/
├── .github/
│   └── workflows/
│       ├── backend-ci.yml
│       └── frontend-ci.yml
├── alembic/
│   ├── versions/
│   │   ├── fff15a5af7f9_initial_schema.py
│   │   ├── 3d72e7ac452c_make_estimated_cost_usd_nullable.py
│   │   ├── b10e66e27a04_add_audit_tracking_columns.py
│   │   ├── c2a9f1d48e11_add_git_remote_url_to_projects.py
│   │   ├── d4f8a2e91b03_add_release_evidence_and_custom_workspace.py
│   │   ├── e5a9c3b12f04_add_workflow_run_id_to_qa_and_security.py
│   │   ├── f6b2c4d8e910_add_approval_timeouts_and_notifications.py
│   │   ├── a7c3d5e9f120_add_auth_rbac_and_notification_recipient.py
│   │   ├── b8d4e6f0a231_add_sse_tickets_table.py
│   │   ├── c9e5f7a1b342_add_auth_bootstrap_state.py
│   │   └── d0f6a8b2c453_add_token_budget_ledger.py
│   ├── env.py
│   ├── README
│   └── script.py.mako
├── config/
│   ├── guardrails_config.json
│   └── llm_config.json
├── docs/
│   ├── enterprise/
│   │   ├── 01_BRD.md ... 15_PROJECT_ROADMAP_AND_KNOWN_LIMITATIONS.md
│   │   ├── AAISE_MASTER_DOCUMENTATION.md
│   │   └── README.md
│   ├── AGENT_ROLES.md
│   ├── ARCHITECTURE.md
│   ├── CODE_AUDIT_REPORT.md
│   ├── DATABASE_DESIGN.md
│   ├── DECISIONS.md
│   ├── DELIVERABLES.md
│   ├── ENGINEERING_STANDARDS.md
│   ├── FRONTEND_DESIGN_SYSTEM.md
│   ├── FRONTEND_TOOLKIT.md
│   ├── GIT_STRATEGY.md
│   ├── HANDOVER_REPORT.md
│   ├── IMPLEMENTATION_PLAN.md
│   ├── NEXT_PHASE_REQUIREMENTS.md
│   ├── POSTGRES_MIGRATION.md
│   ├── PROGRESS.md
│   ├── PROJECT_OVERVIEW.md
│   ├── REQUIREMENTS.md
│   ├── SENIOR_AUDIT_REMEDIATION_PLAN.md
│   ├── TOMORROW_ACTION_PLAN.md
│   └── WORKFLOW.md
├── evaluation/
│   ├── 01-executive-summary.md
│   ├── 02-architecture-assessment.md
│   ├── 03-agent-scorecards.md
│   ├── 04-orchestration-assessment.md
│   ├── 05-benchmark-plan-and-results.md
│   ├── 06-findings-and-risks.md
│   ├── 07-improvement-roadmap.md
│   └── 08-final-evaluation.md
├── frontend/
│   ├── app/
│   │   ├── favicon.ico
│   │   ├── globals.css
│   │   ├── layout.tsx
│   │   └── page.tsx
│   ├── components/
│   │   ├── auth/
│   │   │   ├── LoginGate.tsx
│   │   │   └── TeamAccessModal.tsx
│   │   ├── chat/
│   │   │   ├── ApprovalCard.tsx
│   │   │   ├── ChatPanel.tsx
│   │   │   ├── ClarificationCard.tsx
│   │   │   ├── EditableDecisionsTable.tsx
│   │   │   ├── FormattedMessageText.tsx
│   │   │   └── types.ts
│   │   ├── layout/
│   │   │   ├── ActivityBar.tsx
│   │   │   └── TopHeader.tsx
│   │   ├── panes/
│   │   │   ├── ArtifactViewer.tsx
│   │   │   ├── DiffViewer.tsx
│   │   │   ├── SecurityReportTable.tsx
│   │   │   ├── TelemetryPanel.tsx
│   │   │   └── TestResultsTable.tsx
│   │   ├── sidebar/
│   │   │   └── ProjectSidebar.tsx
│   │   ├── AgentConfigModal.tsx
│   │   └── AnalyticsDashboardModal.tsx
│   ├── lib/
│   │   └── api.ts
│   ├── public/
│   │   └── (svg assets)
│   ├── tests/
│   │   ├── components/
│   │   │   ├── AgentConfigModal.test.tsx
│   │   │   ├── ApprovalCard.test.tsx
│   │   │   ├── ChatAndLayout.test.tsx
│   │   │   ├── LoginGate.test.tsx
│   │   │   └── TeamAccessModal.test.tsx
│   │   ├── e2e/
│   │   │   └── workspace.spec.ts
│   │   └── api-auth.test.ts
│   ├── .env.local
│   ├── .gitignore
│   ├── eslint.config.mjs
│   ├── next.config.ts
│   ├── package.json
│   ├── package-lock.json
│   ├── playwright.config.ts
│   ├── tsconfig.json
│   ├── tsconfig.test.json
│   ├── vitest.config.ts
│   └── vitest.setup.ts
├── scripts/
│   ├── lock_prompts.py
│   ├── migrate_sqlite_to_postgres.py
│   ├── seed_projects.py
│   └── wipe_db.py
├── src/
│   ├── api/
│   │   ├── routes/
│   │   │   ├── analytics.py
│   │   │   ├── auth.py
│   │   │   ├── health.py
│   │   │   ├── projects.py
│   │   │   └── workflow.py
│   │   ├── __init__.py
│   │   └── main.py
│   ├── application/
│   │   ├── agents/
│   │   │   ├── chaos_probes.py
│   │   │   ├── deterministic_sast.py
│   │   │   ├── doc_reviewer.py
│   │   │   ├── main_coder.py
│   │   │   ├── mock_developer.py
│   │   │   ├── qa_engineer.py
│   │   │   ├── sast_runner.py
│   │   │   ├── scope_auditor.py
│   │   │   └── security_reviewer.py
│   │   ├── chat/
│   │   │   └── chat_service.py
│   │   ├── guardrails/
│   │   │   ├── brownfield_guard.py
│   │   │   ├── high_risk_guard.py
│   │   │   ├── limits.py
│   │   │   ├── output_guardrail.py
│   │   │   ├── pre_llm_guardrail.py
│   │   │   └── tool_gate.py
│   │   ├── orchestration/
│   │   │   ├── handoff_writer.py
│   │   │   ├── history_helper.py
│   │   │   └── orchestrator_service.py
│   │   ├── prompt_engine/
│   │   │   ├── __init__.py
│   │   │   ├── vault.py
│   │   │   └── wrapper.py
│   │   ├── routing/
│   │   │   ├── conversational_brain.py
│   │   │   ├── intent_classifier.py
│   │   │   └── supervisor.py
│   │   ├── validation/
│   │   │   ├── __init__.py
│   │   │   └── contract_validator.py
│   │   └── __init__.py
│   ├── domain/
│   │   ├── __init__.py
│   │   ├── agent_base.py
│   │   ├── enums.py
│   │   ├── exceptions.py
│   │   ├── models.py
│   │   ├── text_utils.py
│   │   ├── tools.py
│   │   ├── workflow_state.py
│   │   └── workspace_utils.py
│   ├── infrastructure/
│   │   ├── db/
│   │   │   ├── __init__.py
│   │   │   ├── models.py
│   │   │   └── session.py
│   │   ├── execution/
│   │   │   ├── docker_sandbox.py
│   │   │   └── process_manager.py
│   │   ├── git/
│   │   │   └── git_service.py
│   │   ├── llm/
│   │   │   ├── litellm_adapter.py
│   │   │   ├── ollama_adapter.py
│   │   │   ├── provider_resolver.py
│   │   │   ├── resilience.py
│   │   │   └── token_tracker.py
│   │   ├── orchestration/
│   │   │   ├── approval_engine.py
│   │   │   ├── checkpointer.py
│   │   │   └── graph_builder.py
│   │   ├── __init__.py
│   │   ├── auth.py
│   │   ├── config.py
│   │   ├── logging_sanitizer.py
│   │   └── observability.py
│   └── ports/
│       ├── __init__.py
│       ├── agent.py
│       ├── git_service.py
│       └── llm_gateway.py
├── tests/
│   ├── integration/             # 13 integration test suites (incl. live Docker sandbox & live Postgres 16)
│   ├── unit/                    # 62 unit test suites
│   ├── __init__.py
│   └── conftest.py
├── .env / .env.example
├── .gitignore
├── AGENTS.md
├── alembic.ini
├── docker-compose.yml
├── pyproject.toml
├── requirements.txt
├── run_backend.py
├── start_all.bat
└── start_all.ps1