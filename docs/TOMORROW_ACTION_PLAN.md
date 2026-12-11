# AAISE — Tomorrow's Action Plan

- **Created**: 2026-12-10
- **Branch / Baseline**: `Independent-Agents` (`f52a594` + local uncommitted fixes)
- **Status**: Pending Execution

---

## Completed Today (Context)

- Created 3 enterprise documentation skills under `.agents/skills/`:
  - `enterprise-documentation/SKILL.md`
  - `architecture-diagramming/SKILL.md`
  - `documentation-audit/SKILL.md`
- Created documentation governance rule: `.agents/rules/enterprise-documentation.md`
- Installed & verified `markdownlint-cli2` (`v0.24.2`, isolated global install)
- Fixed empty Artifacts viewer bug (`GET /{project_id}/file`, history check, and `tdd_exists` now use `resolve_project_workspace`)
- Increased `DEFAULT_MAX_PROJECT_TOKENS` from `500,000` to `10,000,000` for testing (`src/application/guardrails/limits.py` & `frontend/components/AnalyticsDashboardModal.tsx`)

---

## Part A — Platform Engineering Enhancements (4 Items)

### 1. DB-Agnostic Architecture Audit & PostgreSQL Readiness
- **Objective**: Ensure switching `DATABASE_URL` from SQLite (`./data/aaise.db`) to PostgreSQL works cleanly without breaking ORM queries, migrations, or runtime behavior.
- **Tasks**:
  - [x] Audit `src/infrastructure/db/session.py`, `src/infrastructure/db/models.py`, and `alembic/versions/` for SQLite-specific types, `UUID` serialization, `JSON`/`JSONB`, datetime/timezone defaults, and `PRAGMA` guards.
  - [x] Search `src/` for any direct `sqlite3` imports or SQLite-only SQL syntax.
  - [x] Document all PostgreSQL migration challenges, required driver dependencies (`psycopg[binary]`), connection pool settings (`pool_pre_ping`, `pool_size`), and exact code/migration changes needed.
  - [x] Apply DB-agnostic fixes (with step-by-step approval) and verify existing unit/integration tests pass.

### 2. AI-Driven Auto LLM Assignment for Agents
- **Objective**: Allow the platform (AI router) to dynamically recommend/assign the best LLM provider & model per agent instead of relying only on hardcoded defaults.
- **Tasks**:
  - [ ] Design an Auto-Assignment strategy evaluating: agent role (Doc Review, Mock API, Main Coder, QA, Security), task complexity, target language/framework, and currently configured/available provider API keys (Gemini, Groq, OpenRouter, Ollama).
  - [ ] Expose an `Auto-Assign Models` toggle/mode in backend config/API and frontend project configuration UI while preserving manual per-agent override.
  - [ ] Log assignment rationale cleanly in workflow telemetry/chat metadata.
  - [ ] Add unit tests covering provider fallback and deterministic selection when keys are missing.

### 3. Next Agent Suggestion in Modular Mode
- **Objective**: Surface clear, clickable next-agent suggestions in **Modular Agent** mode (just like guided transitions in Unified Pipeline).
- **Tasks**:
  - [x] Inspect how modular agent execution finishes in `src/api/routes/workflow.py` and renders in `frontend/components/chat/ChatPanel.tsx`.
  - [x] Emit structured `next_agent_suggestions` after each modular agent completes (e.g., Agent 1 -> Agent 2 / Agent 3; Agent 3 -> Agent 4 / Agent 5; Agent 4 fail -> Remediation / Agent 3; Agent 5 findings -> Security Fix / Agent 3).
  - [x] Render clickable suggestion chips/buttons in the Modular Mode chat UI to trigger the recommended next agent in one click.

### 4. Targeted QA Remediation Retesting (Failed Tests Only)
- **Objective**: Stop Agent 4 from re-running and re-displaying the entire test suite during remediation cycles; re-run and report **only** the previously failed test cases.
- **Tasks**:
  - [ ] Persist/pass the exact list of failed test case IDs / endpoint cases from the initial QA run into the remediation state (`src/domain/workflow_state.py`, `src/infrastructure/orchestration/graph_builder.py`, `src/application/agents/qa_engineer.py`).
  - [ ] Update Agent 4 remediation execution to run **only** those targeted failed test cases after Agent 3 applies fixes.
  - [ ] Update QA report output & UI rendering so the retest pass clearly displays only those previously failed cases with their updated status (`FIXED / PASSED` vs `STILL FAILED`), while keeping full-suite regression as an optional separate action.
  - [ ] Add unit tests verifying targeted subset selection and status reporting.

---

## Part B — AAISE Enterprise Documentation Suite (`docs/enterprise/`)

### Pre-Flight Tooling Check
- [ ] Complete local Mermaid CLI install: `npm install -g @mermaid-js/mermaid-cli` (reuses local Chrome).
- [ ] Add **Context7** plugin from Antigravity Marketplace for version-specific library docs.
- [ ] Verify `markdownlint-cli2` and `mmdc` before generating/auditing docs.

### 15 Consolidated Enterprise Documents (5-Step Execution)

#### Step 1 — Index & Business / Functional
- [x] `docs/enterprise/README.md` (Master index, checklist & traceability map)
- [x] `docs/enterprise/01_BRD.md` — Business Requirements Document (BRD)
- [x] `docs/enterprise/02_SRS.md` — Software Requirements Specification (SRS)

#### Step 2 — Core Architecture & Technical Design
- [x] `docs/enterprise/03_HLD.md` — High-Level Design (HLD) *(Mermaid: System Architecture Diagram, Data Flow Diagram)*
- [x] `docs/enterprise/04_LLD_TDD.md` — Low-Level & Technical Design (LLD/TDD) *(Mermaid: Sequence Diagram)*

#### Step 3 — AI & Multi-Agent Specifications
- [x] `docs/enterprise/05_MULTI_AGENT_ARCHITECTURE_AND_ORCHESTRATION.md` *(Mermaid: Multi-Agent Workflow, State Machine, Error Handling & Retry Workflow)*
- [x] `docs/enterprise/06_LLM_GATEWAY_AND_MODEL_MANAGEMENT.md`
- [x] `docs/enterprise/07_PROMPT_ENGINEERING_RULES_AND_SKILLS.md`

#### Step 4 — Governance, Data & APIs
- [x] `docs/enterprise/08_AI_GOVERNANCE_GUARDRAILS_AND_SECURITY.md` *(Mermaid: Human-in-the-Loop Workflow, Security Trust Boundary)*
- [x] `docs/enterprise/09_DATABASE_DESIGN.md` *(Mermaid: Entity Relationship Diagram)*
- [x] `docs/enterprise/10_API_AND_INTEGRATION_SPECIFICATION.md`

#### Step 5 — QA, Evaluation, Operations & Roadmap
- [x] `docs/enterprise/11_SOFTWARE_TEST_PLAN_AND_TEST_CASES.md`
- [x] `docs/enterprise/12_AI_EVALUATION_AND_PERFORMANCE_BENCHMARKING.md`
- [x] `docs/enterprise/13_DEPLOYMENT_AND_DEVOPS_GUIDE.md` *(Mermaid: Deployment Architecture Diagram)*
- [x] `docs/enterprise/14_USER_AND_ADMINISTRATOR_MANUAL.md`
- [x] `docs/enterprise/15_PROJECT_ROADMAP_AND_KNOWN_LIMITATIONS.md`

### Post-Generation Audit Gate
- [x] Run `documentation-audit` skill across all 15 documents (codebase accuracy, 5-state status taxonomy, ID traceability, Mermaid validation, Markdownlint, zero secrets).
