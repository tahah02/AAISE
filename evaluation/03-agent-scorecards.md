# 03 — Agent Scorecards

## Agent 1: Documentation Reviewer & Specification Creator

**Score: 10 / 15** | Confidence: High

### Prompt Quality (8/10)

- **File**: [src/application/prompt_engine/vault.py:1-220](src/application/prompt_engine/vault.py)
- Clear role definition as "Senior Lead Architect, Documentation Reviewer & Specification Creator"
- Stack-aware prompts with separate normative rules for .NET, Python, and Node.js
- Explicit output format requirements (pure Markdown, no JSON wrapping)
- Exhaustive section structure mandated (8 TDD sections, traceability matrix)
- Critic prompt (`DOC_REVIEWER_CRITIC_SYSTEM_PROMPT`) with 5 audit dimensions and strict JSON schema
- **Weakness**: Prompts are extremely long (the C# TDD prompt alone is ~2000 words), risking instruction drift in smaller models

### Implementation Quality (9/10)

- **File**: [src/application/agents/doc_reviewer.py](src/application/agents/doc_reviewer.py)
- 3-pass generation pipeline: TDD generation, Test Spec generation, automated Spec Critic with auto-repair
- Deterministic pre-audit (`_run_deterministic_spec_audit`) catches route misalignment, missing business rules, and placeholder markers before LLM review
- Hard override prevents LLM from rubber-stamping PASSED when deterministic findings exist (line 727-748)
- Standalone document generation for SRS, BRD, HLD, LLD, PRD, API Spec
- Requirement loophole detection for missing auth endpoints, missing creation APIs, missing reconciliation triggers
- Conversation history injection (up to 6 turns) for context continuity
- Incremental mode preserves existing backend sections when adding frontend
- **Weakness**: No structured output validation — relies on `clean_markdown_fence()` which may silently corrupt malformed Markdown

### Demonstrated Capabilities

| Capability | Status |
|---|---|
| Understands BRDs and functional requirements | Implemented (via prompt engineering) |
| Identifies missing/conflicting requirements | Implemented (`detect_requirement_loopholes`, `_run_deterministic_spec_audit`) |
| Produces structured outputs for downstream agents | Implemented (TDD and Test Spec written to `docs/`) |
| Requests clarification | Partially implemented (Supervisor asks clarifying questions, not Agent 1 directly) |
| Maintains requirement traceability | Implemented (traceability matrix mandated in TDD prompt) |
| Auto-repairs specification gaps | Implemented (1-shot repair with post-repair verification) |

### Improvement Required for Full Marks

- Independent adversarial review behavior (currently relies on LLM compliance with long prompts)
- Structured diff tracking when revising existing documents
- Explicit handling of conflicting requirements (escalation to human, not LLM judgment)
- Runtime evidence of producing correct specifications from real BRDs

---

## Agent 2: Mock Vendor API Developer

**Score: 5 / 10** | Confidence: Medium

### Prompt Quality (7/10)

- **File**: [src/application/prompt_engine/vault.py:227-343](src/application/prompt_engine/vault.py)
- Three framework-specific prompts (Python FastAPI, C# ASP.NET Core, Node.js Express)
- Detailed structural requirements (dynamic port binding, Swagger UI, health check)
- Mandates executable test suite alongside mock server
- **Weakness**: No instruction for configurable failure scenarios, timeouts, or stateful mock journeys

### Implementation Quality (5/10)

- **File**: [src/application/agents/mock_developer.py](src/application/agents/mock_developer.py) (not fully read but structure follows same pattern as Agent 3)
- JSON-based file generation (LLM returns `{"files": {...}}`)
- Build verification for generated mock server
- Git integration (creates feature branch, commits to mock-vendor-api repo)
- **Weakness**: Generated mocks are deterministic in-memory stores — no support for:
  - Configurable error scenarios
  - Timeout/delay simulation
  - Stateful business journeys
  - QA-selectable mock scenarios
  - Contract versioning

### Demonstrated Capabilities

| Capability | Status |
|---|---|
| Understands external integration contracts | Implemented (via TDD prompt injection) |
| Produces executable mock services | Implemented (JSON file generation + build) |
| Supports configurable success/failure scenarios | **Not implemented** |
| Supports timeouts and delayed responses | **Not implemented** |
| Maintains consistent request/response contracts | Partially (derived from TDD, not independently validated) |
| Produces deterministic test data | Implemented (in-memory seed data) |
| Supports stateful business journeys | **Not implemented** |
| Allows QA to select specific scenarios | **Not implemented** |

### Improvement Required for Full Marks

- Configurable failure scenario API (inject errors, timeouts, partial responses)
- Stateful mock journeys for multi-step business processes
- Independent contract validation against TDD specifications
- Runtime evidence of generated mocks serving realistic integration tests

---

## Agent 3: Main Coding Agent

**Score: 14 / 25** | Confidence: High

### Prompt Quality (8/10)

- **File**: [src/application/prompt_engine/vault.py:350-584](src/application/prompt_engine/vault.py)
- Extremely detailed C# prompt (~4000 words) covering:
  - Complete directory structure and file naming
  - EF Core configuration with SQLite PRAGMA enforcement
  - Controller routing rules (avoid `[Route("api/[controller]s")]` pitfall)
  - Program.cs middleware ordering
  - Test project structure with realistic payload requirements
  - 10+ specific compiler error prevention rules
- Python and Next.js prompts are significantly less detailed
- **Weakness**: Prompt length risks exceeding context windows on smaller models; the C# prompt alone may consume 2000+ tokens

### Implementation Quality (9/10)

- **File**: [src/application/agents/main_coder.py](src/application/agents/main_coder.py)
- **Self-healing build loop** (lines 354-596): Up to 5 attempts with error extraction, file context injection, and deduplicated error checklists
- **Build verification**: Actual `dotnet build`, `compileall`, and JSON config validation
- **Architectural validation** (lines 121-149): Checks for Controllers/, Models/, and DbSet declarations before attempting build
- **Brownfield guard**: Prevents destruction of existing code during patch operations
- **Surgical target-file lock**: When user says "only fix X", restricts changes to named files
- **Git integration**: Creates feature branches, commits, merges to develop
- **Solution file management**: Auto-creates .sln and registers test projects
- **Stale file cleanup**: Removes orphan .cs files from prior revisions
- **Unit test regression gate**: Runs unit tests after surgical patches to prevent regressions
- **Process management**: Stops running servers before rebuilding to prevent Windows file locks

### Demonstrated Capabilities

| Capability | Status |
|---|---|
| Understands existing repository before changes | Implemented (`load_existing_codebase_context`, brownfield DNA extraction) |
| Follows existing architecture and coding standards | Partially (brownfield guard preserves structure, but LLM compliance varies) |
| Reuses existing components | Partially (patch mode attempts to modify only changed files) |
| Implements approved business requirements | Implemented (via TDD and test spec injection into prompt) |
| Handles validation, errors, edge cases | Delegated to LLM prompt compliance |
| Builds the actual solution | **Implemented and verified** (subprocess build execution) |
| Resolves compilation failures | **Implemented** (self-healing loop with error feedback) |
| Verifies application starts successfully | **Not implemented** (build verification only, no startup check) |
| Creates or updates automated tests | Implemented (xUnit test generation in C# prompt) |
| Reports incomplete work honestly | Implemented (`build_success` flag in result metadata) |

### Improvement Required for Full Marks

- **Runtime evidence**: No sample project demonstrating Agent 3 producing a working application
- **Startup verification**: Build success does not equal application starts
- **Multi-file coherence**: No validation that generated files reference each other correctly (e.g., DI registrations match service interfaces)
- **Python and Next.js parity**: C# path is well-engineered; Python and Next.js paths lack equivalent depth
- **Test quality verification**: Generated tests are written but not independently validated for correctness
- **Incremental change safety**: No regression testing of existing functionality after adding new features

---

## Agent 4: Independent QA Engineer

**Score: 9 / 15** | Confidence: Medium

### Prompt Quality (7/10)

- **File**: [src/application/prompt_engine/vault.py:591-622](src/application/prompt_engine/vault.py)
- Clear black-box constraint: "NEVER inspect, read, or rely on application source code"
- Authoritative route alignment with TDD Section 3
- Distinct record per positive creation test (prevents false 409 conflicts)
- Strict test-plan-only output (no simulated results)
- **Weakness**: No instruction for negative scenarios beyond what's in the test spec; no boundary testing guidance

### Implementation Quality (9/10)

- **File**: [src/application/agents/qa_engineer.py](src/application/agents/qa_engineer.py)
- **Live HTTP test execution** (lines 396-738): Actually starts application servers, sends HTTP requests via httpx, records real status codes
- **Process management**: Starts mock-vendor-api and channel-app, probes health endpoints, manages lifecycle
- **ID chaining** (lines 142-224): Uses IDs from creation responses in subsequent GET/conflict tests — a sophisticated testing pattern
- **Payload randomization** (lines 596-621): Randomizes unique fields to prevent false 409 conflicts with seed data
- **TRX parsing** (lines 265-345): Parses .NET xUnit test result files for unit test evidence
- **Defect creation**: Persists failing tests as `DefectORM` entries assigned to Agent 3
- **Chaos probes**: Optional edge-case testing (SQL injection attempts, oversized payloads, path traversal)
- **Conflict pre-seeding**: For 409 conflict tests, sends a preliminary POST to ensure the duplicate condition exists

### Demonstrated Capabilities

| Capability | Status |
|---|---|
| Independently derives test cases from requirements | Partially (LLM generates plan from test spec, not independently from BRD) |
| Tests positive, negative, and boundary scenarios | Partially (positive and negative via test spec; boundary testing via chaos probes) |
| Tests complete business journeys | **Not implemented** (individual endpoint tests only) |
| Executes actual automated tests | **Implemented** (live HTTP + xUnit CLI) |
| Validates application behavior independently | **Implemented** (black-box HTTP, no source code access) |
| Produces reproducible defect reports | Implemented (persisted DefectORM with status codes and payloads) |
| Verifies fixes through retesting | Implemented (remediation loop re-runs QA) |
| Reports unexecuted/skipped tests accurately | Implemented (spec coverage tracking, honest SKIPPED status) |

### Improvement Required for Full Marks

- Independent test derivation from requirements (not just executing the LLM-generated plan)
- Multi-step business journey testing (e.g., create account → transfer → verify balance)
- Regression testing awareness (track which tests are new vs. re-run)
- Runtime evidence of Agent 4 finding and reporting real defects
- More robust server startup detection (current 8-second probe may miss slow starts)

---

## Agent 5: Security Reviewer

**Score: 4 / 10** | Confidence: Medium

### Prompt Quality (6/10)

- **File**: [src/application/prompt_engine/vault.py:629-700](src/application/prompt_engine/vault.py)
- Clear read-only constraint
- Five OWASP-aligned categories (SQL injection, secrets, CORS, path traversal, information disclosure)
- Evidence-based format with file paths and line numbers
- Structured JSON output with findings and evaluated checks
- **Weakness**: No instruction for distinguishing confirmed findings from potential issues; no false positive handling

### Implementation Quality (5/10)

- **File**: [src/application/agents/security_reviewer.py](src/application/agents/security_reviewer.py)
- **Deterministic SAST** (`deterministic_sast.py`): Regex-based scanning for hardcoded secrets, SQL injection patterns, debug flags
- **LLM augmentation**: Sends source code to LLM for analysis, merges with deterministic findings
- **Finding grounding**: `OutputGuardrailService.validate_and_ground_security_audit()` validates findings against actual file contents
- **Security posture scoring**: Computes overall score and OWASP category summary
- **Read-only tool enforcement**: Only `file_read` and `list_files` tools available
- **Fallback checks** (lines 76-140): When LLM fails, generates baseline checks — but these have **hardcoded line numbers** (e.g., line 24, line 5, line 15) that bear no relation to the actual code

### Demonstrated Capabilities

| Capability | Status |
|---|---|
| Integrates security analysis tools | **Not implemented** (no Semgrep, Bandit, or AST-level tool) |
| Produces evidence-backed findings | Partially (deterministic regex + LLM, but no AST analysis) |
| Distinguishes confirmed from potential findings | **Not implemented** |
| Classifies findings by severity | Implemented (CRITICAL, HIGH, MEDIUM, LOW) |
| Communicates findings to coding agent | Implemented (via workflow state and defect records) |
| Tracks remediation status | Partially (security approval gate routes to Agent 3, but no re-scan) |
| Prevents release with blocking findings | Implemented (security approval gate before release) |
| Protects sensitive information in reports | Implemented (output guardrail redacts credentials) |

### Improvement Required for Full Marks

- **Real SAST tooling**: Integrate Semgrep, Bandit, or similar for genuine static analysis
- **AST-level scanning**: Current regex patterns miss context-dependent vulnerabilities
- **False positive handling**: No mechanism to distinguish confirmed from potential issues
- **Re-scan after remediation**: Security agent should re-verify after Agent 3 fixes issues
- **Fix hardcoded line numbers**: Fallback checks should reference actual code locations
- **Runtime evidence**: No sample security scan output demonstrating real finding detection
