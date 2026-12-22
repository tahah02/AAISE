# Final Locked Remediation Plan

Date: 2026-12-18  
Current release decision: **REMEDIATION COMPLETE — ALL GATES GREEN (Local Trusted Single-User Scope)**

This plan converts the audit findings into separately approved implementation steps. Completion of one step does not authorize the next step.

> [!WARNING]
> **Local Deployment Assumption & Public Exposure Warning**: AAISE is currently a trusted, local, single-user development tool intended for `localhost` or trusted local-network use only. It **must not be exposed publicly** on untrusted networks without implementing a dedicated platform authentication and authorization layer in a future phase.

## Accepted Local Single-User Scope Limitations (Historical Audit Findings Preserved)

The following historical audit findings are intentionally **preserved as accepted scope limitations** rather than erased or misreported as fixed enterprise capabilities:

1. **No AAISE Platform Authentication / RBAC (Accepted Local Single-User Scope Limitation)**:
   - Historical finding: AAISE APIs have no platform login, JWT, RBAC, users, roles, or project ownership enforcement.
   - Decision: Explicitly **OUT OF SCOPE** for the AAISE platform itself. Do **NOT** create or implement `UserORM` / `users` table, `ProjectORM.owner_id`, JWT access/refresh tokens, `/auth/login` / `/auth/me` / user-creation endpoints, `admin`/`developer` roles, password hashing or admin seeding, frontend login screen, Bearer-token API handling, or SSE authentication tokens.
   - Preservation boundary: Authentication logic that **generated applications** implement based on their own user requirements is fully preserved.
   - Retained local safety controls:
     - Explicit confirmation required before project deletion.
     - Explicit confirmation required before external Git push.
     - `localhost` / local-network deployment assumption clearly documented.
     - Explicit warning against public network exposure without a future authentication layer.
2. **Trusted Local Execution Instead of Docker Sandboxing (Accepted Scope Decision)**:
   - Historical finding: Generated code executes on the host rather than inside Docker containers.
   - Decision: Docker sandboxing is removed from this remediation plan. Host execution is explicitly documented and hardened as **Trusted Local Execution** (`shell=False`, strict timeout, environment secrets scrub, workspace-only `cwd`, guaranteed process cleanup).

## Exit Criteria

Remediation is complete only when:

- provider API keys use `SecretStr`, secrets are scrubbed across logs, exceptions, and telemetry, and Agent 5 never reads or transmits `.env`/secret files to cloud LLMs or persists raw secret values;
- multipart uploads enforce bounded chunked streaming (`10 MB` per file / `25 MB` total → HTTP `413`);
- Trusted Local Execution enforces `shell=False`, strict timeouts, scrubbed subprocess environments, workspace-only `cwd`, and guaranteed process cleanup;
- Agent 1 and Agent 3 are mandatory and disabled optional checks are recorded as `SKIPPED`, never `PASSED`;
- Agent 4 has zero file, tool, Git, or process-helper access (strict black-box HTTP contract testing);
- releases reference genuine Git hashes, real build evidence, applicable QA/security evidence (or explicit `SKIPPED` + `bypass_reason`), and human approver identity;
- destructive local actions (project deletion and external Git push) require explicit confirmation;
- SSE streams real terminal states and frontend UI never fabricates completion, approval, cancellation, or pass statuses;
- all collected backend tests pass (`0 failed`; skips only for explicitly approved live-provider checks), and `ruff`, `mypy`, `tsc`, `eslint`, and `next build` all pass with `0` errors;
- documentation reflects exact as-built truth (trusted local execution, single-user local scope, context/history instead of "learning").

## Locked Remediation Sequence

### Step 210 — Secret protection, Agent 5 and uploads (**COMPLETED**)

Objective: contain secret leakage across config/logs/telemetry, isolate Agent 5 from `.env`/secret files, delete fabricated security fallback checks, and enforce bounded upload streaming.

Completed changes:

- `src/infrastructure/config.py`: Converted provider API keys to Pydantic `SecretStr` with `get_secret()` and `iter_secret_values()`.
- `src/infrastructure/logging_sanitizer.py`: Centralized `redact_sensitive_text()`, `SecretRedactingFilter`, and `install_global_log_sanitizer()`.
- `src/infrastructure/llm/litellm_adapter.py`, `src/infrastructure/llm/token_tracker.py`, `src/api/main.py`: Wired global log sanitizer, sanitized unhandled 500 exception handler, and scrubbed persisted `LLMInvocationORM.error_message`.
- `src/application/agents/security_reviewer.py`: Excluded `.env`/key files from cloud LLM payloads; added offline metadata-only `_scan_local_secret_files()` (zero raw secret values persisted); deleted fabricated `_generate_fallback_checks()`.
- `src/api/routes/workflow.py`: Enforced `64 KB` chunked upload streaming with `10 MB` per-file and `25 MB` total limits (`HTTP 413`).
- `tests/unit/test_phase1_security_hardening.py`: Verified (`23 passed in 4.10s`).

### Step 211 — Trusted execution, workflow integrity, Agent 4 and Git (**COMPLETED**)

Objective: harden trusted local execution, eliminate runtime/workflow integrity bugs, enforce Agent 4 true black-box isolation, require real build + QA/security release evidence, preserve explicit local confirmation controls, and make Git operations honest.

Targets:

- `src/infrastructure/execution/process_manager.py`
- `src/application/orchestration/orchestrator_service.py` & graph routing
- `src/api/routes/projects.py` & `src/api/routes/workflow.py`
- `src/application/agents/qa_engineer.py`
- `src/infrastructure/git/git_service.py` & `src/ports/git_service.py`
- `src/infrastructure/db/models.py` (release manifest build evidence fields)
- unit & integration tests

Implementation:

- Harden Trusted Local Execution: `shell=False`, strict timeout, environment secrets scrub, workspace-only `cwd`, guaranteed process cleanup.
- Fix undefined variable (`NameError`) runtime bug paths.
- Lock mandatory `AGENT_1` and `AGENT_3` (`HTTP 400` on disable attempts) and remove success-biased workflow defaults.
- Enforce Agent 4 true black-box boundary: remove `get_file_read_tool()` and direct file/Git/process helper access from `QAEngineerAgent`; orchestrator manages service lifecycle and supplies typed spec/URLs.
- Conditional `GitReleaseManifest`: require real **build evidence** + `test_run_id` + `security_scan_id` + `approver` (or explicit `SKIPPED` + `bypass_reason` + `approver` when optional gates are disabled).
- Honest Git: raise typed `GitOperationError` instead of swallowing failures, validate `git_remote_url` at creation and push, validate/honor `custom_workspace_path`, and implement real `git worktree` lifecycle.
- Preserve local safety controls: explicit confirmation required before project deletion and before external Git push.

Verification:

- Trusted local execution, mandatory agent lock, Agent 4 black-box boundary, conditional release manifest (with real build evidence), explicit delete/push confirmation, and Git/worktree tests all pass.

### Step 212 — SSE and honest frontend (**COMPLETED**)

Objective: ensure real-time terminal-state SSE streaming and remove all optimistic/fabricated UI states.

Targets:

- backend workflow SSE endpoint & event persistence
- `frontend/lib/api.ts`
- `frontend/app/page.tsx`
- chat approval, cancellation, and QA/security status components

Implementation:

- Stream real workflow events until an authentic terminal state (`COMPLETED`, `FAILED`, `CANCELLED`, `AWAITING_APPROVAL`).
- Remove optimistic approval and cancellation success on failed HTTP requests.
- Never display running/missing QA or security states as `PASSED` / `VERIFIED CLEAN`, and remove fabricated `"built with 0 errors"` messages.
- Remove hardcoded `localhost:8081` fallback for production frontend builds (deployment-safe API configuration).

Verification:

- Backend SSE tests + `npx tsc --noEmit` + frontend build pass.

### Step 213 — Full test gate (**COMPLETED**)

Objective: fix global configuration contamination, provider/model configuration drift, and all remaining backend, E2E, QA, and security test failures.

Targets:

- `tests/conftest.py` & isolated config fixtures
- `config/llm_config.json` & provider tests
- all failing unit, integration, E2E, QA, and security tests

Verification:

- Full `pytest` suite: **all collected tests, `0 failed`** (skips only for explicitly approved live-provider checks).

### Step 214 — Static quality gates and honest documentation (**COMPLETED**)

Objective: achieve zero static-analysis errors, fix deterministic artifact-test path issue, and align all documentation with exact as-built truth.

Completed changes:

- Fixed deterministic Windows `MAX_PATH` `FileNotFoundError` in `tests/integration/test_project_runner_flow.py::test_artifacts_endpoint_lists_both_mock_vendor_and_channel_files` using short `tempfile.mkdtemp(prefix="aaise_art_")`.
- Backend Ruff (`ruff check src tests`): resolved all 548 findings → **`All checks passed!` (0 issues)**; configured FastAPI `extend-immutable-calls` in `pyproject.toml`, fixed real duplicate `init_repository` and closure binding bugs, replaced silent `except Exception: pass` with narrowed exceptions/logging, and recompiled prompt vault (`scripts/lock_prompts.py --compile`).
- Backend MyPy (`mypy src`): resolved all 153 strict typing errors across 60 source files → **`Success: no issues found in 60 source files` (0 errors)**; fixed real `ApprovalEngine` pending query bug in `projects.py` and `Mapped[datetime]` SQLAlchemy 2.x annotations in `models.py`.
- Frontend ESLint & TypeScript (`npm --prefix frontend run lint`, `tsc --noEmit`, `npm --prefix frontend run build`): resolved all 56 ESLint problems (22 errors, 34 warnings) across 8 files → **`0 errors, 0 warnings`**, `tsc --noEmit` `0 errors`, Next.js build `4/4 static pages` exit `0`.
- Aligned `docs/ARCHITECTURE.md`, `docs/REQUIREMENTS.md`, `docs/WORKFLOW.md`, `docs/AGENT_ROLES.md`, and `docs/DELIVERABLES.md` with exact as-built reality (Trusted Local Execution, Local Single-User Scope + public-exposure warning, Context/History Persistence).

Verification:

- `.venv\Scripts\ruff.exe check src tests` → `All checks passed!` (exit `0`)
- `.venv\Scripts\mypy.exe src` → `Success: no issues found in 60 source files` (exit `0`)
- `npm --prefix frontend run lint` → `0 errors, 0 warnings` (exit `0`)
- `frontend\node_modules\.bin\tsc.cmd -p frontend\tsconfig.json --noEmit` → `0 errors` (exit `0`)
- `npm --prefix frontend run build` → `4/4 static pages` (exit `0`)
- `.venv\Scripts\python.exe -m pytest -q --tb=short` → **`374 passed, 4 skipped, 0 failed in 92.05s`** (skips are the 4 live external LLM connectivity probes in `tests/integration/test_llm_providers.py` only).

## Status

All 5 locked steps (Steps 210–214) of the **Final Locked Remediation Plan** are complete and independently verified green.
