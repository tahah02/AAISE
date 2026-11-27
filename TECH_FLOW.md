# AAISE — Technology & Execution Flow

This document outlines the end-to-end technology and execution flow of the **Autonomous AI Software Engineer (AAISE)** platform in exact chronological order, with 1-to-1 alignment between the architecture diagram, execution steps, and codebase paths.

---

## 1. End-to-End Architecture & Flow Diagram

```mermaid
flowchart TD
    N1["1. Frontend Chat UI (Next.js 16 / React 19)"] -->|HTTP / FormData + SSE| N2["2. API Intake & Parser (FastAPI / Uvicorn)"]
    N2 -->|Regex & Extraction| N3{"3. Intent Classifier & Framework Detector"}
    N3 -->|SRS / Build Prompt| N4["4. LangGraph Orchestrator & State Init"]
    
    subgraph MultiAgentLoop ["Multi-Agent Execution Pipeline"]
        N4 --> N5["5. Agent 1: Doc Reviewer & Architect"]
        N5 --> N6{"6. Human Gate 1: Spec Approval"}
        N6 -->|Approved| N7["7. Agent 2: Mock Vendor API Dev (Optional)"]
        N7 --> N8{"8. Human Gate 2: Mock Approval"}
        N8 -->|Approved| N9["9. Agent 3: Main Coder & Local Build"]
        N9 --> N10{"10. Human Gate 3: Code Approval"}
        N10 -->|Approved| N11["11. Agent 4: Black-Box QA (xUnit / ProcessMgr)"]
        N11 -->|Failed & Retries < 2| N12["12. Autonomous Defect Remediation Loop"]
        N12 --> N9
        N11 -->|Passed / Skipped| N13["13. Agent 5: Security SAST Audit"]
        N13 --> N14{"14. Human Gate 4: Security & Release Gate"}
    end
    
    N14 -->|Approved| N15["15. Release Promotion & Manifest (GitFlow)"]
    N15 --> N16["16. Remote Git Push (GitHub / GitLab)"]
```

---

## 2. Memory, Context & State Architecture

The platform coordinates memory across five explicit layers:

| Layer | Implementation in Codebase | What It Holds & Passes |
| :--- | :--- | :--- |
| **Short-Term Graph State** | `WorkflowState` (`src/domain/workflow_state.py`) | Shared TypedDict passed across LangGraph nodes holding project IDs, flags, current phase, defect counts, and approval booleans. |
| **Execution Task Context** | `AgentContext` (`src/ports/agent.py`) | Pydantic model passed into agent `.execute()` methods containing `project_id`, `task_id`, `agent_execution_id`, `workspace_path`, and `target_framework`. |
| **Durable Checkpoints** | `WorkflowCheckpointService` (`src/infrastructure/orchestration/checkpointer.py`) | Serialized JSON state snapshots saved to `WorkflowCheckpointORM` in SQLite (`./data/aaise.db`) at every phase boundary for crash recovery. |
| **Conversation Memory** | `save_chat_message` (`src/application/chat/chat_service.py`) | SQLite `ConversationORM` & `MessageORM` persisting multi-turn dialogue, telemetry, timestamps, and approval cards per project. |
| **Prompt File Context** | Dynamic File Injectors (`src/api/routes/workflow.py`, `src/application/agents/`) | Reads disk artifacts (`docs/TECHNICAL_DESIGN.md` up to 6k chars, `docs/XUNIT_TEST_SPEC.md`, or raw PDF text) directly into LLM prompts. |

---

## 3. Step-by-Step Chronological Execution Flow

### Step 1: User Interaction & Client Workspace
- **Component:** Client-side IDE layout, multi-turn chat, file upload, approval cards, and telemetry cards.
- **Tech & Stack:** Next.js 16 (App Router in `frontend/app/page.tsx`), React 19, TypeScript, Tailwind CSS v4, Lucide React, `EventSource` (SSE client), Fetch API (`frontend/lib/api.ts`).
- **Context & State:** Reads and updates client React state (`messages`, `selectedProject`, `currentRunId`, `streamStatus`). Listens to SSE event stream `/api/v1/workflow/stream/{run_id}`.
- **Why:** Delivers a responsive, desktop-grade AI IDE without the continuous polling overhead of standard REST APIs.

---

### Step 2: API Gateway & Request Intake
- **Component:** Request reception, payload validation, and document parsing for text or PDF files.
- **Tech & Stack:** FastAPI, Starlette, Uvicorn (Port `8081` in `src/api/main.py`), Pydantic v2 schemas (`StartWorkflowRequest` in `src/api/routes/workflow.py`), `pdfplumber`, Python `io.BytesIO`.
- **Context & State:** Receives multipart form data (`user_requirement` string + optional uploaded files). `pdfplumber` extracts layout tables and text into `extracted_docs`.
- **Why:** FastAPI enforces asynchronous schema validation; `pdfplumber` preserves tabular API endpoint contracts in uploaded SRS PDFs.

---

### Step 3: Intent Classification & Framework Detection
- **Component:** Pre-orchestration intent routing and programming stack identification.
- **Tech & Stack:** Regex matchers (`TECHNICAL_KEYWORDS`, `GREETING_WORDS`, `RUN_PROJECT_PATTERNS`, `GIT_URL_REGEX`) + `detect_target_framework()` regex scoring in `src/api/routes/workflow.py`.
- **Context & State:** Evaluates raw user prompt. Routes to Git Push, Service Run/Stop, SRS Q&A explanation, Greeting, or initializes a Build run.
- **Why:** Prevents costly, unnecessary multi-agent workflow executions for simple questions, greetings, or shell management commands.

---

### Step 4: Orchestration & State Initialization
- **Component:** Multi-agent graph initialization and workflow run creation.
- **Tech & Stack:** LangGraph (`StateGraph` in `src/infrastructure/orchestration/graph_builder.py`), `OrchestratorService` (`src/application/orchestration/orchestrator_service.py`), SQLAlchemy 2.x ORM (`WorkflowRunORM`, `ProjectORM` in `src/infrastructure/db/models.py`), SQLite (`./data/aaise.db`), `WorkflowCheckpointService`.
- **Context & State:** Initializes `WorkflowState` dictionary with `project_id`, `run.id`, `workspace_path`, `enabled_agents`, and `current_phase = "SPECIFICATION"`.
- **Why:** LangGraph enables cyclical graphs and deterministic human-in-the-loop interruption/resume mechanisms with durable persistence.

---

### Step 5: Agent 1: Documentation Reviewer & Software Architect 
- **Component:** Requirements analysis, architectural boundary definition, and test specification synthesis.
- **Tech & Stack:** `DocumentationReviewerAgent` (`src/application/agents/doc_reviewer.py`), Google Gemini via OpenRouter (`google/gemini-2.0-flash-exp:free` via `LiteLLMAdapter` in `src/infrastructure/llm/litellm_adapter.py`), `TokenTrackerService` (`src/infrastructure/llm/token_tracker.py`).
- **Context & State:** Receives `AgentContext` and user requirements. Writes `docs/TECHNICAL_DESIGN.md` (TDD) and `docs/XUNIT_TEST_SPEC.md` into workspace disk and DB artifacts.
- **Why:** Enforces architectural design and contract boundaries before code generation. Gemini Flash delivers rapid token speeds across large context windows.

---

### Step 6: Human Gate 1: Specification Approval
- **Component:** Human-in-the-loop verification of technical design and test contracts.
- **Tech & Stack:** `ApprovalEngine` (`src/infrastructure/orchestration/approval_engine.py`), `HumanApprovalORM` (`src/infrastructure/db/models.py`, Gate: `SPECIFICATION`), SSE event `approval_requested`.
- **Context & State:** LangGraph halts at `spec_approval_gate` (`END` transition). State checkpointed to DB via `WorkflowCheckpointService`. Awaits user "Approve & Continue" or "Request Changes".
- **Why:** Prevents autonomous agents from implementing incorrect, unverified, or ambiguous architectural assumptions.

---

### Step 7: Agent 2: Mock Vendor API Developer 
- **Component:** Independent simulation of external vendor APIs, banking cores, or partner gateways.
- **Tech & Stack:** `MockVendorDeveloperAgent` (`src/application/agents/mock_developer.py`), FastAPI / Python mock endpoints on port `5100`, `GitService` (`src/infrastructure/git/git_service.py`) initializing isolated Git repository `mock-vendor-api`.
- **Context & State:** Reads vendor endpoint schemas from `docs/TECHNICAL_DESIGN.md`. Writes mock server files and commits to `mock-vendor-api` on `develop` branch.
- **Why:** Dual-repository isolation ensures channel application logic remains completely uncontaminated by third-party simulation code.

---

### Step 8: Human Gate 2: Mock API Approval
- **Component:** Human inspection and sign-off on mock vendor endpoints.
- **Tech & Stack:** `ApprovalEngine` (`src/infrastructure/orchestration/approval_engine.py`, `MOCK_DEVELOPMENT` gate). Pauses workflow until approved.
- **Context & State:** Updates `state["mock_approved"] = True` upon approval; records reviewer feedback on rejection.
- **Why:** Validates that third-party mocks accurately mirror partner APIs before the main application is built against them.

---

### Step 9: Agent 3: Main Coding Agent & Local Build Verification (Mandatory)
- **Component:** Implementation of core application logic, controllers, database models, and automated build verification.
- **Tech & Stack:** `MainCodingAgent` (`src/application/agents/main_coder.py`), Google Gemini via OpenRouter (`google/gemini-2.0-flash-exp:free` via `LiteLLMAdapter` — with optional local `OllamaAdapter` supporting 30B/32B coder models at `http://localhost:11434` for offline mode), `GitService` (`channel-app` repo), Python `subprocess.run` (`dotnet build` / `python -m py_compile`).
- **Context & State:** Reads `docs/TECHNICAL_DESIGN.md` and `docs/XUNIT_TEST_SPEC.md`. Generates application code, runs build, and executes autonomous self-healing (up to 2 attempts) on compiler errors.
- **Why:** Gemini Flash provides rapid, high-context code synthesis. Local build verification ensures non-compiling code never proceeds downstream.

---

### Step 10: Human Gate 3: Code Implementation Approval
- **Component:** Human inspection of synthesized source code and build diagnostics.
- **Tech & Stack:** `ApprovalEngine` (`src/infrastructure/orchestration/approval_engine.py`, `DEVELOPMENT` gate).
- **Context & State:** Checks `state["code_approved"] = True`. Displays build diagnostics and compiler summary in chat.
- **Why:** Maintains senior developer oversight over codebase architecture and dependencies.

---

### Step 11: Agent 4: Independent Black-Box QA Testing 
- **Component:** Automated contract and integration test execution against the live application server.
- **Tech & Stack:** `QAEngineerAgent` (`src/application/agents/qa_engineer.py`), `ProjectProcessManager` (`src/infrastructure/execution/process_manager.py` running live web app e.g. .NET on port `5001`), Python `subprocess` running `dotnet test` (`channel-app.Tests`), randomized UUID payloads.
- **Context & State:** Agent 4 receives only `docs/XUNIT_TEST_SPEC.md` (zero source code access). Executes HTTP tests against `http://localhost:5001`. Records `qa_status`, `passed_count`, and `failed_count`.
- **Why:** Strict black-box contract isolation verifies true system behavior without overfitting to internal code implementations.

---

### Step 12: Autonomous Defect Remediation Loop
- **Component:** Self-healing cycle routing QA contract test failures back to Agent 3.
- **Tech & Stack:** LangGraph conditional edge `route_after_qa_approval`, node `remediate_defect` in `src/infrastructure/orchestration/graph_builder.py`.
- **Context & State:** Evaluates `state["defect_remediation_count"] < 2`. Injects failed test names and HTTP assertion mismatches into `state["user_requirement"]` and loops back to Agent 3 (`main_coder`).
- **Why:** Resolves routing typos, missing endpoints, and payload mismatches autonomously, strictly capped at 2 iterations to prevent infinite budget loops.

---

### Step 13: Agent 5: Security Reviewer (Configurable)
- **Component:** Read-only static AST and SAST security audit for vulnerabilities.
- **Tech & Stack:** `SecurityReviewerAgent` (`src/application/agents/security_reviewer.py`), Google Gemini via OpenRouter (`google/gemini-2.0-flash-exp:free` via `LiteLLMAdapter`).
- **Context & State:** Reads generated source code files from `channel-app`. Evaluates OWASP Top 10, SQLi, hardcoded secrets, and unsafe deserialization. Writes Security Findings Matrix to DB and chat.
- **Why:** Read-only security audit ensures code is evaluated for enterprise vulnerabilities without allowing the security agent to introduce functional regressions.

---

### Step 14: Human Gate 4: Security Audit & Release Gate
- **Component:** Final human release approval verifying test passes and security posture.
- **Tech & Stack:** `ApprovalEngine` (`src/infrastructure/orchestration/approval_engine.py`, `SECURITY_AUDIT` gate).
- **Context & State:** Updates `state["security_approved"] = True`, changes `run.current_phase = "RELEASE"`, and resumes orchestrator.
- **Why:** Serves as the ultimate human release authorization gate prior to version tagging and deployment packaging.

---

### Step 15: Release Promotion & Manifest Tagging
- **Component:** GitFlow promotion to `develop`, release manifest creation, and startup script synthesis.
- **Tech & Stack:** LangGraph node `release_approval_gate` (`release_node` in `src/application/orchestration/orchestrator_service.py`), `GitService` (`src/infrastructure/git/git_service.py`), `GitReleaseManifestORM` (`src/infrastructure/db/models.py`).
- **Context & State:** Generates semantic release tag (`v0.1.x`), records commit hashes in `GitReleaseManifestORM`, writes root workspace `README.md` and PowerShell launcher `run.ps1`, sets `run.status = "COMPLETED"`.
- **Why:** Guarantees release traceability and enables immediate local execution via `./run.ps1`.

---

### Step 16: Remote Git Push Integration
- **Component:** Remote synchronization to external GitHub or GitLab repositories.
- **Tech & Stack:** `GitService.push_to_remote()`, `git push origin develop --tags`, Dual-Repository Ambiguity Guard in `src/api/routes/workflow.py`.
- **Context & State:** Reads repository URL from user prompt (`push <url>`) or one-click `[ 🚀 Push to GitHub ]` button. Validates targets across `channel-app` and `mock-vendor-api` and pushes verified commits.
- **Why:** Completes the development lifecycle by pushing production-ready, verified code to client or enterprise remote repositories.

---

## 4. Cross-Cutting Technology Summary

| Capability | Tech / Component | Exact Codebase Path | Exact Role in Platform |
| :--- | :--- | :--- | :--- |
| **Primary LLM Engine** | Google Gemini via OpenRouter (`google/gemini-2.0-flash-exp:free`) | `src/infrastructure/llm/litellm_adapter.py` | Active default model across all 5 agents delivering enterprise stability, fast token generation, and zero 503 traffic issues. |
| **Local LLM Engine (Optional)** | Ollama in Docker (`dobai-ollama`, port `11434`) | `src/infrastructure/llm/ollama_adapter.py` | Built-in offline adapter supporting 30B/32B models (e.g. `qwen2.5-coder:32b`) when private local execution is required. |
| **Cloud LLM Gateway** | LiteLLM Adapter | `src/infrastructure/llm/litellm_adapter.py` | Provider-agnostic gateway routing Agent 1, 2, 4, 5 to Gemini Flash or Groq. |
| **Provider Resolver** | `LLMProviderResolver` | `src/infrastructure/llm/provider_resolver.py` | Resolves per-project model configurations against `config/llm_config.json`. |
| **Telemetry & Billing** | `TokenTrackerService` | `src/infrastructure/llm/token_tracker.py` | Calculates tokens, latency (ms), and dollar costs based on `config/llm_config.json`. |
| **Process Supervision** | `ProjectProcessManager` | `src/infrastructure/execution/process_manager.py` | Starts, probes (Swagger/Health checks), and terminates background servers (ports `5001`, `5100`, `8000`). |
| **Dual-Repo VCS** | `GitService` | `src/infrastructure/git/git_service.py` | Manages branch lifecycles, commits, and worktree isolation for `channel-app` and `mock-vendor-api`. |
| **Durable Storage** | SQLAlchemy 2.x & Alembic | `src/infrastructure/db/models.py`, `src/infrastructure/db/session.py` | Manages 22 ORM tables enforcing schema migrations and foreign keys (`./data/aaise.db`). |
