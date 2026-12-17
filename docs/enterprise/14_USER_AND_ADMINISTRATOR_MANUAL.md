# User & Administrator Manual — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-MAN-014` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Independent-Agents` @ `f52a594` |
| **Last Updated** | `2026-12-11` |
| **Audience** | End Users (Software Engineers, QA, AppSec) and Platform Administrators |

## Part 1 — End-User Manual

### 1.1 Workspace Layout (`http://localhost:8080`)

AAISE presents a three-pane IDE workspace (`frontend/app/page.tsx`):

1. **Left Sidebar (`ProjectSidebar.tsx`)**: Create (`+ New Project`), switch, or delete projects.
2. **Center Chat & Agent Activity (`ChatPanel.tsx`)**: Submit requirements, upload documents/ZIP codebases, switch between **Unified Pipeline** and **Modular Agent** modes, monitor real-time SSE agent progress, stop active runs (`Stop`), and act on Human Approval or Clarification cards.
3. **Right Inspector Panes (`frontend/components/panes/`)**:
   - **Artifacts (`ArtifactViewer.tsx`)**: Browse and copy generated files (`docs/TECHNICAL_DESIGN.md`, test specs, source files).
   - **Code Diff (`DiffViewer.tsx`)**: Inspect Git diffs across generated repositories.
   - **Test Results (`TestResultsTable.tsx`)**: View interactive Agent 4 HTTP contract & unit test outcomes.
   - **Security (`SecurityReportTable.tsx`)**: View Agent 5 Security Score (`0–100`), OWASP Top 10 posture, and CWE findings.
   - **Telemetry (`TelemetryPanel.tsx`)**: Track token usage, latency, and estimated USD cost.

### 1.2 Standard Unified Pipeline Workflow

1. Click **`+ New Project`** in the sidebar and select or specify your target stack (`.NET C#`, `Python FastAPI`, or `TypeScript Next.js`).
2. *(Optional)* Click **`Configure`** in the top header (`AgentConfigModal.tsx`) to enable/disable optional agents (Agent 2 Mock Dev, Agent 4 QA, Agent 5 Security) or override per-agent LLM provider/model settings.
3. Ensure **`Unified Pipeline`** is selected at the bottom of the chat panel, type your requirements (or attach a Markdown/PDF/DOCX/TXT SRS or existing ZIP codebase), and submit.
4. **Specification Review Gate**: Agent 1 generates `docs/TECHNICAL_DESIGN.md` and the test specification, runs its automated 5-dimension cross-check audit, and pauses at an **`ApprovalCard`**:
   - Review files in the **Artifacts** tab.
   - Click **`Approve & Continue`** to proceed to code generation, or **`Request Changes`** with feedback comments to revise the spec.
5. **Implementation, QA & Security**: Agents 2/3 generate and commit code; Agent 4 runs black-box QA (with up to 2 autonomous remediation cycles if failures occur); Agent 5 performs read-only deterministic SAST + LLM auditing.
6. **Run & Export**: Click **`Run Project`** in the top header to launch the generated app locally (`POST /api/v1/projects/{id}/run`), or use the download action to export the full workspace as a `.zip` archive.

### 1.3 Modular Agent Mode

Switch the chat mode toggle from **`Unified Pipeline`** to **`Modular Agent`** to invoke a single agent independently (`solo_agent = "agent1".."agent5"`) without auto-advancing the rest of the pipeline—useful for targeted doc reviews, re-running QA, or running a standalone security scan on an imported ZIP project.

### 1.4 Conversational Q&A & Stopping Runs

- Ask questions about an uploaded SRS or generated TDD directly in chat (e.g., *"Explain point 5 of the SRS"*); the intent classifier routes Q&A queries directly without starting a full build pipeline.
- Click the red **`Stop`** button at any time to invoke `POST /api/v1/workflow/{run_id}/cancel` and halt an in-flight run.

---

## Part 2 — Administrator Guide

### 2.1 Managing LLM Providers & API Keys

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

### 2.2 Configuring Guardrails & Execution Limits

- **Content & Safety Patterns (`config/guardrails_config.json`)**: Customize `jailbreak_patterns`, `malicious_request_patterns`, `system_internals_patterns`, `pii_patterns`, `software_domain_keywords`, and `secrets_patterns`.
- **Budget & Timeout Caps (Environment Variables read by `src/application/guardrails/limits.py`)**:
  - `AAISE_MAX_PROJECT_TOKENS` (default `10_000_000` in current testing baseline; recommended `500_000` for production)
  - `AAISE_MAX_PROJECT_COST_USD` (default `5.0`)
  - `AAISE_GRAPH_RECURSION_LIMIT` (default `25`)
  - `AAISE_WORKFLOW_TIMEOUT_SECONDS` (default `900.0`)

### 2.3 Locking Runtime Prompts

To protect intellectual property in distributed deployments (`scripts/lock_prompts.py`):

- Compile only: `python scripts/lock_prompts.py --compile`
- Compile and lock (removes plaintext `vault.py`, creates `vault.py.bak`): `python scripts/lock_prompts.py --lock`
- Restore plaintext source: `python scripts/lock_prompts.py --restore`

### 2.4 Monitoring Telemetry & Safety Alerts

Open **`Telemetry & QA`** in the top header (`AnalyticsDashboardModal.tsx`) to monitor cross-project token spend, cost breakdown, QA pass rates, security findings, and active **Safety & Drift Alerts** (`GUARDRAIL_BLOCKED`, `BUDGET_DRIFT`, `QA_FAILURE_DRIFT`, `SECURITY_FINDINGS`).

## 3. Related Documents

- [10_API_AND_INTEGRATION_SPECIFICATION.md](./10_API_AND_INTEGRATION_SPECIFICATION.md) — Underlying REST & SSE endpoints
- [13_DEPLOYMENT_AND_DEVOPS_GUIDE.md](./13_DEPLOYMENT_AND_DEVOPS_GUIDE.md) — Installation, startup, and rollback procedures
