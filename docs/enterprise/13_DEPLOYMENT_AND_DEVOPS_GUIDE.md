# Deployment & DevOps Guide — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-OPS-013` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Local POC + Enterprise Target)` |
| **Git Baseline** | Branch `Independent-Agents` @ `f52a594` |
| **Last Updated** | `2026-12-11` |
| **Audience** | DevOps Engineers, Platform Administrators, Release Engineers, SREs |

## 1. Deployment Architecture Diagram

*Diagram Scope: **As-Built Local POC** (`Independent-Agents @ f52a594`) alongside **Enterprise Target** components explicitly marked `(Planned)`.*

```mermaid
flowchart TB
    subgraph LocalHost["As-Built Local POC Host (Windows / Dev Workstation)"]
        Browser["Engineer Browser (http://localhost:8080)"]
        NextJS["Next.js 16 Frontend Server (Port 8080 - npm run dev)"]
        FastAPI["FastAPI / Uvicorn Backend (Port 8081 - run_backend.py)"]
        SQLite[("SQLite DB (./data/aaise.db - WAL Mode)")]
        Workspaces["Local Project Workspaces (./workspace/{Slug}_{id})"]
        GenApps["Generated App Subprocesses (Dynamic Free Ports via ProcessManager)"]
        Ollama["Local Ollama Runtime (Port 11434 - Optional)"]

        Browser -->|"HTTP / SSE"| NextJS
        Browser -->|"REST / SSE (/api/v1)"| FastAPI
        FastAPI <--> SQLite
        FastAPI <--> Workspaces
        FastAPI --> GenApps
        FastAPI --> Ollama
    end

    subgraph CloudExternal["External Cloud Services"]
        CloudLLMs["Cloud LLM APIs (Gemini, Groq, OpenRouter, OpenAI, Anthropic)"]
        RemoteGit["HTTPS Git Remotes (GitHub / GitLab - Optional Push)"]
    end

    subgraph EnterpriseTarget["Enterprise Production Target (Planned)"]
        LB["Reverse Proxy / TLS + OAuth2 Auth Gateway (Planned)"]
        AppPods["Containerized Frontend & FastAPI Services (Planned)"]
        Postgres[("PostgreSQL / SQL Server Managed DB (Planned)")]
        DockerPool["Ephemeral Docker Sandbox Pool (Planned)"]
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

## 2. Local POC Installation & Startup Runbook

### 2.1 Prerequisites

- Python `3.11+` with virtual environment (`.venv`)
- Node.js `20+` and `npm` (for Next.js frontend)
- Git CLI installed and on `PATH`
- Target runtime SDKs for generated projects (e.g., `.NET SDK` for C# projects, Python for FastAPI, Node.js for Next.js)
- At least one configured LLM API key in `.env` (copied from `.env.example`) or a running Ollama instance on port `11434`

### 2.2 Environment Setup & Database Migration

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

### 2.3 Launching the Platform

- **One-Command Windows Launch**: Run `.\start_all.ps1` (or `start_all.bat`), which spawns:
  - **Backend API**: `.venv\Scripts\python.exe run_backend.py` -> `http://localhost:8081` (Swagger UI: `http://localhost:8081/docs`)
  - **Frontend UI**: `npm run dev` (in `frontend/`) -> `http://localhost:8080`
- **Health Verification**: Confirm `GET http://localhost:8081/api/v1/health` returns HTTP `200` with database status healthy.

## 3. DevOps, Git Strategy & CI/CD Status

- **Generated Project Branching (`Implemented`)**: Modified GitFlow (`main`, `develop`, `feature/*`, `fix/*`, `security/*`, `release/*`) with Conventional Commits (`feat:`, `fix:`, `test:`, `sec:`, `docs:`) and paired commit hashes recorded in `git_release_manifests` (`src/infrastructure/git/git_service.py`).
- **Prompt Vault Compilation (`Implemented`)**: `python scripts/lock_prompts.py --compile` compiles `vault.py` to `vault.pyc` (optimization level 2) prior to packaging.
- **Automated CI/CD Pipelines (`Not Verified` / `Partial`)**: Local verification relies on `pytest -v`, `tsc --noEmit`, `npm run lint`, and `npm run build`. Full enterprise CI/CD deployment pipelines and container image builds are `Planned`.

## 4. Monitoring, Observability & Logging

| Signal | Source | Retention / Access | Status |
| :--- | :--- | :--- | :---: |
| **Application & Uvicorn Logs** | `run_backend.py` (`log_level="info"`), Python `logging` | Console / stdout | `Implemented` |
| **Generated App Process Logs** | `ProcessManager` (`process_manager.py`) | In-memory rolling deque (1,000 lines/process) via `GET /api/v1/projects/{id}/logs` | `Implemented` |
| **Workflow & Guardrail Events** | `workflow_events`, `llm_invocations`, `token_usage` tables | Durable in SQLite; surfaced via `/api/v1/analytics/*` and `AnalyticsDashboardModal.tsx` | `Implemented` |
| **Centralized APM / OpenTelemetry** | — | Export to Datadog / Prometheus / Grafana | `Not Implemented` (`Planned`) |

## 5. Disaster Recovery & Rollback Procedures

1. **Database Backup (SQLite POC)**: Stop the backend cleanly (or checkpoint WAL) and copy `./data/aaise.db` to an external backup location.
2. **Schema Migration Rollback**: Run `.\.venv\Scripts\alembic downgrade -1` (verify against `alembic/versions/` before downgrading in shared environments).
3. **Generated Codebase Rollback**: Every generated project repository maintains Git history (`channel-app/`, `mock-vendor-api/`) and paired commit hashes in `git_release_manifests`; roll back using standard `git checkout <commit_hash>` or `git revert`.
4. **Prompt Vault Recovery**: If locked with `scripts/lock_prompts.py --lock`, restore plaintext prompts via `python scripts/lock_prompts.py --restore` (from `vault.py.bak`).

## 6. Related Documents

- [09_DATABASE_DESIGN.md](./09_DATABASE_DESIGN.md) — Alembic migration history and PostgreSQL readiness
- [14_USER_AND_ADMINISTRATOR_MANUAL.md](./14_USER_AND_ADMINISTRATOR_MANUAL.md) — Day-2 administration and configuration
- [15_PROJECT_ROADMAP_AND_KNOWN_LIMITATIONS.md](./15_PROJECT_ROADMAP_AND_KNOWN_LIMITATIONS.md) — Enterprise deployment roadmap
