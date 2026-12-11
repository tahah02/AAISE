# Database Design Document — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-DB-009` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Independent-Agents` @ `f52a594` |
| **Last Updated** | `2026-12-11` |
| **Audience** | Backend Engineers, Data Architects, DBAs, DevOps Engineers |

## 1. Persistence Architecture Overview

AAISE persists all platform state via **SQLAlchemy 2.x** declarative models (`src/infrastructure/db/models.py`) and **Alembic** schema migrations (`alembic/`):

- **Current POC Engine**: SQLite (`DATABASE_URL = "sqlite:///./data/aaise.db"` in `src/infrastructure/config.py`), configured in `src/infrastructure/db/session.py` with:
  - `connect_args={"check_same_thread": False, "timeout": 30.0}`
  - Connection hook (`set_sqlite_pragma`) enforcing `PRAGMA journal_mode=WAL`, `PRAGMA busy_timeout=30000`, `PRAGMA foreign_keys=ON`, and `PRAGMA synchronous=NORMAL`.
- **Enterprise Target Engines** (`Planned`): PostgreSQL and Microsoft SQL Server. `is_sqlite = settings.DATABASE_URL.startswith("sqlite")` already guards SQLite-specific connect args and `PRAGMA` hooks in `session.py`.

## 2. Entity Relationship Diagram (ERD)

*Diagram Scope: **As-Built** (`Independent-Agents @ f52a594`). Covers all **22 ORM tables** and foreign-key relationships verified in `src/infrastructure/db/models.py`.*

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

## 3. Complete Table Inventory (22 Tables)

### 3.1 Projects, Configuration & Conversations (5 Tables)

| Table Name | ORM Class | Columns | Foreign Keys | Purpose |
| :--- | :--- | :---: | :--- | :--- |
| `projects` | `ProjectORM` | 10 | — | Core project entity (name, framework, status, custom workspace path, audit timestamps) |
| `project_agent_configs` | `ProjectAgentConfigORM` | 11 | `projects` | Per-project agent enable/disable flags, LLM provider, model name, custom prompt |
| `project_files` | `ProjectFileORM` | 10 | `projects` | Indexed metadata of uploaded/generated project artifacts |
| `conversations` | `ConversationORM` | 7 | `projects` | Chat conversation sessions linked to a project |
| `messages` | `MessageORM` | 10 | `conversations` | Persisted user, agent, system, and orchestrator chat messages with metadata |

### 3.2 Workflow Orchestration & Approvals (4 Tables)

| Table Name | ORM Class | Columns | Foreign Keys | Purpose |
| :--- | :--- | :---: | :--- | :--- |
| `workflow_runs` | `WorkflowRunORM` | 10 | `projects` | Durable LangGraph run records (phase, status, requirement, timestamps) |
| `workflow_events` | `WorkflowEventORM` | 8 | `workflow_runs` | Structured SSE/audit timeline events emitted during workflow execution |
| `workflow_checkpoints` | `WorkflowCheckpointORM` | 9 | `workflow_runs` | Serialized `WorkflowState` snapshots enabling pause/resume and crash recovery |
| `human_approvals` | `HumanApprovalORM` | 12 | `workflow_runs` | HITL gate records (`PENDING`, `APPROVED`, `REJECTED`), gate type, reviewer comments |

### 3.3 Agent Execution, LLM Telemetry & Tool Audits (5 Tables)

| Table Name | ORM Class | Columns | Foreign Keys | Purpose |
| :--- | :--- | :---: | :--- | :--- |
| `agent_tasks` | `AgentTaskORM` | 9 | `projects` | Scheduled task units assigned to Agents 1–5 |
| `agent_executions` | `AgentExecutionORM` | 9 | `agent_tasks` | Individual execution attempts of an agent task |
| `llm_invocations` | `LLMInvocationORM` | 12 | `agent_executions` | Provider, model name, latency (`ms`), success flag, sanitized error text |
| `token_usage` | `TokenUsageORM` | 10 | `llm_invocations` | Prompt/completion/total token counts and nullable `estimated_cost_usd` |
| `tool_executions` | `ToolExecutionORM` | 11 | `agent_executions` | Audit trail of agent tool invocations and outcomes |

### 3.4 Git Repositories & Release Manifests (2 Tables)

| Table Name | ORM Class | Columns | Foreign Keys | Purpose |
| :--- | :--- | :---: | :--- | :--- |
| `git_repositories` | `GitRepositoryORM` | 8 | `projects` | Dual-repository registry (`MOCK_VENDOR_API`, `CHANNEL_APP`), local paths, branches |
| `git_release_manifests` | `GitReleaseManifestORM` | 11 | `projects`, `test_runs`, `security_scans` | Paired commit hashes (`channel_commit_hash`, `mock_commit_hash`) linked to QA and Security sign-off |

### 3.5 QA Testing, Defects & Security Scanning (6 Tables)

| Table Name | ORM Class | Columns | Foreign Keys | Purpose |
| :--- | :--- | :---: | :--- | :--- |
| `test_cases` | `TestCaseORM` | 11 | `projects` | Generated test case catalog (`POSITIVE`, `NEGATIVE`, `BOUNDARY`, `SECURITY`) |
| `test_runs` | `TestRunORM` | 11 | `projects` | Black-box QA execution summaries (`PASSED`, `FAILED`, `SKIPPED`) |
| `test_results` | `TestResultORM` | 10 | `test_cases`, `test_runs` | Per-test-case pass/fail status, HTTP evidence, and error details |
| `defects` | `DefectORM` | 10 | `projects` | Defects logged from QA/Security runs for remediation tracking |
| `security_scans` | `SecurityScanORM` | 9 | `projects` | Agent 5 security scan headers and aggregate status |
| `security_findings` | `SecurityFindingORM` | 15 | `security_scans` | Grounded CWE/OWASP findings with file path, severity, and remediation advice |

## 4. Alembic Migration History (`alembic/versions/`)

| Revision ID | File | Summary | Status |
| :--- | :--- | :--- | :---: |
| `fff15a5af7f9` | `alembic/versions/fff15a5af7f9_initial_schema.py` | Initial creation of all 22 core AAISE tables | `Implemented` |
| `3d72e7ac452c` | `alembic/versions/3d72e7ac452c_make_estimated_cost_usd_nullable.py` | Made `token_usage.estimated_cost_usd` nullable for unpriced/custom models | `Implemented` |
| `b10e66e27a04` | `alembic/versions/b10e66e27a04_add_audit_tracking_columns.py` | Added standardized audit tracking columns across ORM tables | `Implemented` |

## 5. Database Portability & Enterprise Migration Notes (SQLite -> PostgreSQL / SQL Server)

- **Already Portable (`Implemented`)**:
  - SQLAlchemy 2.x declarative models (`Mapped[...]`, `mapped_column(...)`) with zero raw SQL string concatenation.
  - `is_sqlite` guard in `src/infrastructure/db/session.py` isolates `check_same_thread` and SQLite `PRAGMA` statements.
- **Required for Production PostgreSQL Migration (`Planned`)**:
  - Install `psycopg[binary]` (or `psycopg2-binary`) driver in production dependencies.
  - Configure SQLAlchemy connection pooling (`pool_pre_ping=True`, `pool_size`, `max_overflow`) in `session.py`.
  - Audit UUID, JSON, and timezone-aware `DateTime` column types across all 3 Alembic migrations against a live PostgreSQL instance (`docs/TOMORROW_ACTION_PLAN.md` Part A, Item 1).

## 6. Related Documents

- [03_HLD.md](./03_HLD.md) — `ADR-004` (checkpointer) and `ADR-008` (SQLite POC)
- [10_API_AND_INTEGRATION_SPECIFICATION.md](./10_API_AND_INTEGRATION_SPECIFICATION.md) — API endpoints reading/writing these tables
- `docs/DATABASE_DESIGN.md` — Legacy database specification
