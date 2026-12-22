# System Architecture Specification — AAISE

## 1. Architectural Style & Boundaries

The Autonomous AI Software Engineer (AAISE) platform is engineered as a **Modular Monolith** applying **Clean Architecture** and **Hexagonal Architecture (Ports and Adapters)** principles. This pattern guarantees strict decoupling of business rules from database technologies, LLM providers, and execution runtimes.

```
+---------------------------------------------------------------------------------------+
|                                    PRESENTATION LAYER                                 |
|  Next.js App Router (React 19, TypeScript, Tailwind CSS, Lucide, Recharts)             |
|  - Governed by docs/FRONTEND_DESIGN_SYSTEM.md ("Developer's Workshop", Anti-Slop)      |
|  - Dynamic Agent Enable/Disable Toggle Controls per Project                          |
|  - Verified via Playwright MCP & Playwright CLI (Responsive, Visual Regression)       |
|  - Integrated with Figma MCP (figma-developer-mcp stdio bridge for design tokens)    |
+---------------------------------------------------------------------------------------+
                                           | HTTP / REST & Server-Sent Events (SSE)
                                           v
+---------------------------------------------------------------------------------------+
|                                  API / ADAPTERS LAYER                                 |
|             FastAPI Endpoints, SSE Event Streaming, Pydantic v2 Request Validation    |
+---------------------------------------------------------------------------------------+
                                           |
                                           v
+---------------------------------------------------------------------------------------+
|                                APPLICATION SERVICES LAYER                             |
|      ProjectService, ConversationService, WorkflowEngine (Dynamic LangGraph)          |
|      WorkflowRouter (Evaluates Enabled Agents), GitReleaseManager, ApprovalService    |
+---------------------------------------------------------------------------------------+
                  |                                                  |
                  v                                                  v
+-----------------------------------+              +------------------------------------+
|            DOMAIN CORE            |              |           PORTS (INTERFACES)       |
| Entities, State Models, Value     |              | IProjectRepository, ICheckpointer  |
| Objects, Domain Events, Invariants|              | ILLMGateway, IGitManager,          |
| (Zero external dependencies)      |              | ISandboxRunner, IToolExecutor      |
+-----------------------------------+              +------------------------------------+
                                                                     ^
                                                                     | Implements
+--------------------------------------------------------------------+------------------+
|                                INFRASTRUCTURE ADAPTERS LAYER                          |
|  - Persistence Adapter: SQLite for POC (SQLAlchemy 2.x, Alembic, foreign_keys=ON)     |
|    *Enterprise targets: SQL Server / PostgreSQL                                       |
|  - LLM Gateway Adapter (LiteLLM, Ollama Docker adapter, Gemini/Groq/OpenRouter)       |
|  - Git Adapter (Local Git CLI, Git worktrees, dual repository management)             |
|  - Local Execution Runner (Trusted Local Execution: shell=False, timeouts, env scrub) |
|  - LangGraph Durable Checkpointer (Persistent checkpointer implementation)            |
+---------------------------------------------------------------------------------------+
```

> **As-Built Scope & Deployment Boundaries**:
> - **Execution Model (Trusted Local Execution)**: Generated code builds, tests, and local runtime processes run on the trusted local workstation via `ProjectProcessManager.run_trusted_command()` (`shell=False`, strict timeouts, scrubbed environment secrets, workspace-root `cwd` confinement, and process-tree cleanup). Docker container sandboxing is **not** active in the current local build.
> - **Access Scope (Local Single-User Tool)**: AAISE is a trusted, local, single-user development tool (`localhost` / trusted local network). Platform login/RBAC is explicitly out of scope; **do not expose the AAISE platform publicly without adding an authentication layer**. Explicit confirmation is required before project deletion (`?confirm=true`) and external Git push. Generated applications still implement their own authentication when required by user specifications.
> - **Memory Model (Context & History Persistence)**: AAISE persists conversation history and workflow checkpoints in SQLite (`./data/aaise.db`) and injects bounded prior turns into prompts; it does **not** perform autonomous model fine-tuning or self-learning.

---

## 2. Component Breakdown

### 2.1 Backend Core Components
1. **API Layer (`src/api/`)**:
   - `projects.py`: Project lifecycle endpoints (create, list, get, delete, update agent configs).
   - `conversations.py`: Chat endpoints, message posting, SSE stream subscription.
   - `workflow.py`: Dynamic workflow initiation, artifact querying, approval resolution, stream events, project execution, and cancellation.
2. **Application Layer (`src/application/`)**:
   - `routing/`: `intent_classifier.py` providing decoupled pure classification for conversational greetings, technical stack detection, Q&A vs. build intent, and clarification state tracking.
   - `orchestration/`: LangGraph dynamic state graph definitions, conditional router edges, checkpoint manager, and human approval engine.
   - `agents/`: Five specialized agents (`DocReviewerAgent`, `MockDeveloperAgent`, `MainCoderAgent`, `QAEngineerAgent`, `SecurityReviewerAgent`), inheriting consolidated LLM execution and token tracking from `BaseAgent`.
   - `guardrails/`: Pre-LLM input sanitization and verification.
3. **Domain Layer (`src/domain/`)**:
   - Pure domain models: `agent_base.py` (`BaseAgent.execute_llm()` with automated provider fallback & token tracking), `text_utils.py` (`clean_markdown_fence()`, `extract_json_object()`).
   - Domain enums & entities: `AgentType`, `ProjectStatus`, `RepositoryType`, `LLMProvider`.
4. **Ports Layer (`src/ports/`)**:
   - Protocol definitions establishing contracts for persistence, Git, LLM calls, and process execution.
5. **Infrastructure Layer (`src/infrastructure/`)**:
   - `db/`: SQLAlchemy 2.x declarative models, SQLite session factory (`./data/aaise.db`), Alembic migrations.
   - `llm/`: Unified LLM Gateway wrapping LiteLLM, local Ollama handler (`qwen2.5-coder:7b` / `qwen2.5:3b`), cloud providers, and `TokenTrackerService`.
   - `git/`: Git CLI manager, branch lifecycle, worktrees, and release manifest generator.
   - `execution/`: Subsystem process manager (`ProjectProcessManager`) for running live preview servers.

### 2.2 Presentation Layer Components (`frontend/`)
The frontend is constructed with Next.js App Router (React 19, Tailwind CSS, TypeScript) organized into modular, domain-specific sub-components:
- `components/layout/`: `ActivityBar.tsx` (navigation views) and `TopHeader.tsx` (project switcher & live runner controls).
- `components/sidebar/`: `ProjectSidebar.tsx` (project list, dynamic agent toggle modal, new project modal).
- `components/chat/`: `ChatPanel.tsx` (SSE message feed, stream status, input form), `ApprovalCard.tsx` (human-in-the-loop review cards), `FormattedMessageText.tsx` (markdown renderer).
- `components/panes/`: Inspection panels for `DiffViewer.tsx`, `ArtifactViewer.tsx`, `TestResultsTable.tsx`, `SecurityReportTable.tsx`, and `TelemetryPanel.tsx`.

---

## 3. Dynamic Multi-Agent Orchestration & Data Flow

```
                      User (Chat UI / Project Settings)
                                    |
            1. Configure Enabled Agents (e.g., Disable Agent 2 or 4)
                                    v
                         FastAPI Project Service
                                    |
            2. Persist to Database (ProjectAgentConfigs)
                                    v
                      LangGraph Central Orchestrator
                                    |
            +-----------------------+-----------------------+
            |                                               |
            v                                               v
    [Agent 1: Doc Reviewer]                       [Requirements Analysis]
      (Always Enabled)                                      |
            |                                               v
            +----------------------------------> [Human Approval Gate 1: Specs]
                                                            |
                     +--------------------------------------+--------------------------------------+
                     | (Conditional Edge)                                                          | (Conditional Edge)
                     | IF Agent 2 ENABLED                                                          | Always (Agent 3)
                     v                                                                             v
           [Agent 2: Mock API Dev]                                                       [Agent 3: Main Coding Agent]
          (Generates mock-vendor-api)                                                    (Generates channel-app)
                     |                                                                             |
                     +--------------------------------------+--------------------------------------+
                                                            | (Barrier / Join)
                                                            v
                                           [Trusted Local Runtime Launch]
                                    (Starts Mock service ONLY if Agent 2 enabled)
                                                            |
                     +--------------------------------------+--------------------------------------+
                     | (Conditional Edge)                                                          | (Conditional Edge)
                     | IF Agent 4 ENABLED                                                          | IF Agent 5 ENABLED
                     v                                                                             v
           [Agent 4: Black-Box QA]                                                       [Agent 5: Security Reviewer]
           (Zero source code access)                                                     (Read-only SAST & Secrets)
           *If Disabled: Status = SKIPPED                                                *If Disabled: Status = NOT_SCANNED
                     |                                                                             |
                     +--------------------------------------+--------------------------------------+
                                                            | (Barrier / Join)
                                                            v
                                                [Quality Gate Evaluation]
                                                            |
                                                            v
                                        [Human Approval Gate 2: Release Promotion]
```

---

## 4. LLM Gateway & Provider Abstraction

The LLM Gateway (`ILLMGateway`) provides a unified, provider-agnostic interface across local and cloud models:

```
                          +------------------------+
                          |      ILLMGateway       |
                          +------------------------+
                                      |
                 +--------------------+--------------------+
                 |                                         |
                 v                                         v
   +----------------------------+            +----------------------------+
   |   Local Ollama Adapter     |            |    LiteLLM Cloud Adapter   |
   | (Docker `dobai-ollama`)    |            | (Gemini, Groq, OpenRouter) |
   | Port 11434                 |            | Dynamic API Key Injection  |
   | qwen2.5-coder:7b & 3b      |            | gemini-3.8-flash, etc.     |
   +----------------------------+            +----------------------------+
                 |                                         |
                 +--------------------+--------------------+
                                      |
                                      v
                          +------------------------+
                          | Token Metric Tracker & |
                          | Invocation Audit Logger|
                          +------------------------+
```

Every agent's provider and model identifier are configured dynamically per project in `ProjectAgentConfigs` in the database, avoiding any hardcoded provider bindings in business logic.
