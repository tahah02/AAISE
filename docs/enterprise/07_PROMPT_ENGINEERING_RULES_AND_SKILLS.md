# Prompt Engineering, Rules & Skills — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-PRS-007` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Independent-Agents` @ `f52a594` |
| **Last Updated** | `2026-12-11` |
| **Audience** | AI Engineers, Prompt Engineers, Tech Leads, Security Reviewers |

## 1. Prompt Engine Architecture

AAISE centralizes all runtime agent system prompts and dynamic user-prompt builders inside `src/application/prompt_engine/` rather than scattering prompt strings across individual agent files:

| Component | Path | Purpose | Status |
| :--- | :--- | :--- | :---: |
| **Prompt Vault** | `src/application/prompt_engine/vault.py` | Authoritative system prompts and stack-specific templates (`.NET C#`, `Python FastAPI`, `TypeScript Next.js`) | `Implemented` |
| **Compiled Vault Bytecode** | `src/application/prompt_engine/vault.pyc` | Optimization level-2 compiled bytecode (`-OO`) stripping docstrings/asserts for IP protection | `Implemented` |
| **Prompt Engine Wrapper** | `src/application/prompt_engine/wrapper.py` | Singleton `prompt_wrapper` (`PromptEngineWrapper`) exposing agent prompt routing and hot-reload (`reload()`) | `Implemented` |
| **Vault Locking Utility** | `scripts/lock_prompts.py` | CLI supporting `--compile`, `--lock` (backs up to `vault.py.bak` and removes plaintext `vault.py`), `--restore`, and `--verify` | `Implemented` |

## 2. Per-Agent Prompt Routing & Dynamic Assembly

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
- [08_AI_GOVERNANCE_GUARDRAILS_AND_SECURITY.md](./08_AI_GOVERNANCE_GUARDRAILS_AND_SECURITY.md) — Prompt injection defense and output guardrails *(Pending)*
