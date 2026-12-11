# Project Roadmap & Known Limitations — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-RMP-015` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Independent-Agents` @ `f52a594` |
| **Last Updated** | `2026-12-11` |
| **Audience** | Executive Sponsors, Product Owners, Engineering Leads, Platform Users |

## 1. Current Release Baseline Summary (Enterprise POC v0.1.0)

Milestones completed through `Independent-Agents @ f52a594` (verified in `docs/PROGRESS.md`):

- **Phases 0–7**: Clean Modular Monolith foundation, SQLite POC persistence (22 ORM tables, 3 Alembic migrations), provider-agnostic LLM Gateway, dual-repository local Git manager, five specialized AI agents, dynamic LangGraph orchestrator with durable checkpointing, Next.js 16 / React 19 streaming chat IDE, and E2E topology scenarios.
- **Hardening & Governance (Steps 118–151)**:
  - 6-layer defense-in-depth AI Guardrails + automated Red-Team test suite (`tests/unit/test_guardrails_redteam.py`).
  - Deterministic pre-LLM SAST engine + dual-repo scanning + 0–100 OWASP Top 10 Security Score (`deterministic_sast.py`).
  - Agent 1 automated 5-dimension Spec Cross-Check Critic & targeted TDD auto-repair (`doc_reviewer.py`).
  - Human-readable project workspace naming (`workspace_utils.py`) and ZIP codebase import/export (`projects.py`).
  - Complete 15-document enterprise documentation suite (`docs/enterprise/`).

## 2. Known Limitations (As-Built POC)

| Limitation ID | Area | Current POC Behavior | Risk / Impact | Target Mitigation |
| :---: | :--- | :--- | :--- | :--- |
| `LIM-001` | **Host Process Execution** | Generated apps build and run as local `subprocess.Popen` processes via `ProcessManager` (`process_manager.py`) rather than ephemeral Docker containers | High security/isolation risk if running untrusted prompts on shared servers | Re-introduce Docker container sandboxing with CPU/RAM/network quotas (`NFR-001`) |
| `LIM-002` | **No Authentication / RBAC** | FastAPI backend (`src/api/main.py`) has CORS middleware only; no JWT/OAuth2 or multi-user access control | Restricts deployment strictly to trusted local/private dev workstations | Add OAuth2/JWT auth middleware and role-based permissions (`NFR-003`) |
| `LIM-003` | **SQLite Write Concurrency** | SQLite (`./data/aaise.db`, WAL mode) is single-writer and local-file-bound | Limits horizontal scaling and concurrent multi-user workflows | Complete PostgreSQL / SQL Server portability audit and connection pooling (`NFR-006`) |
| `LIM-004` | **Static Per-Agent Model Defaults** | Default provider/model per agent is statically read from `config/llm_config.json` unless manually overridden per project | Does not automatically optimize model selection for task complexity or available API keys | Implement AI-driven Auto LLM Assignment with manual override |
| `LIM-005` | **Full QA Suite Re-Run on Remediation** | During QA remediation cycles, Agent 4 re-runs and displays the entire test suite instead of only previously failed test cases | Extra runtime, token overhead, and noisy remediation reports | Implement targeted failed-test-only remediation retesting |
| `LIM-006` | **Modular Mode Guidance** | Modular Agent mode runs a single selected agent and stops without suggesting the logical next agent | Users must manually decide the next step in modular workflows | Emit clickable `next_agent_suggestions` after modular runs |
| `LIM-007` | **Hardcoded Windows MinGit Path** | `src/api/main.py` prepends a workstation-specific WinGet MinGit path to `PATH` | Non-portable on Linux/macOS or different Windows Git install locations | Move optional Git binary path to an environment variable |
| `LIM-008` | **Domain Coupling in `BaseAgent`** | `src/domain/agent_base.py` imports SQLAlchemy `Session` and concrete LLM infrastructure classes | Minor Hexagonal Architecture boundary violation | Move `BaseAgent` to `src/application/` or inject port abstractions |
| `LIM-009` | **Unverified Quantitative Benchmarks** | No automated P95 latency, load, or golden-dataset LLM accuracy benchmark suite has been executed yet | Lack of formal SLA baselines for capacity planning | Execute `EVAL-001`..`EVAL-005` benchmark suite (`12_AI_EVALUATION_AND_PERFORMANCE_BENCHMARKING.md`) |

## 3. Reconciled Variances vs. Legacy Documentation

| Topic | Legacy Docs (`AGENTS.md` / `docs/REQUIREMENTS.md`) | As-Built Codebase (`f52a594`) |
| :--- | :--- | :--- |
| **Database** | Microsoft SQL Server (`AI_SoftwareEngineer`) | SQLite (`./data/aaise.db`) via SQLAlchemy 2.x (`ADR-008`) |
| **Execution Sandbox** | Ephemeral Docker containers (`ADR-005`) | Local `subprocess.Popen` (`process_manager.py`) |
| **Default Agent Models** | Mixed Gemini + Groq + Local Ollama (`ADR-006`) | All 5 default to Gemini Flash/Flash-Lite in `config/llm_config.json` |
| **QA Remediation Cap** | Default 3 iterations (`FR-07.3`) | Strictly capped at 2 cycles (`graph_builder.py` line 158) |
| **Frontend Charting** | `Recharts` listed in stack | Not installed in `frontend/package.json` |
| **Token Budget Default** | `500,000` tokens | Temporarily raised to `10,000,000` for testing (`limits.py` line 14) |

## 4. Product Roadmap

### Phase A — Near-Term Engineering Enhancements (Tracked in `docs/TOMORROW_ACTION_PLAN.md`)

1. **DB-Agnostic PostgreSQL Readiness**: Audit ORM types/migrations, add `psycopg[binary]` & pool settings, and validate end-to-end execution on PostgreSQL.
2. **AI-Driven Auto LLM Assignment**: Dynamically recommend/assign optimal provider & model per agent based on role, stack, complexity, and live API key availability.
3. **Next-Agent Suggestions in Modular Mode**: Surface one-click recommended next-agent actions after each modular run in `ChatPanel.tsx`.
4. **Targeted QA Remediation Retesting**: Track previously failed test IDs and execute/display only those failed cases during remediation passes (with optional full regression).

### Phase B — Enterprise Production Hardening (`Planned`)

1. **Containerized Sandbox Runtime**: Re-enable ephemeral Docker sandboxes with strict CPU/RAM/network quotas (`NFR-001`).
2. **Enterprise Identity & RBAC**: JWT/OAuth2 authentication, tenant/project isolation, and user-attributed audit trails (`NFR-003`).
3. **CI/CD & Observability**: GitHub Actions / GitLab CI pipelines, OpenTelemetry tracing, and Prometheus/Grafana dashboards.
4. **Quantitative AI Benchmarking**: Automated golden-dataset evaluation harness (`EVAL-001`..`EVAL-005`) and performance load testing.

## 5. Related Documents

- [README.md](./README.md) — Complete 15-document suite index
- [01_BRD.md](./01_BRD.md) — Business scope and objectives
- `docs/TOMORROW_ACTION_PLAN.md` — Active near-term engineering backlog
- `docs/PROGRESS.md` — Chronological development and verification log
