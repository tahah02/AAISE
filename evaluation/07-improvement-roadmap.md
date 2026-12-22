# 07 — Improvement Roadmap

## Priority Definitions

| Priority | Meaning | Timeline |
|---|---|---|
| **P0** | Mandatory before any pilot or adoption | 0-4 weeks |
| **P1** | Required for enterprise deployment | 1-3 months |
| **P2** | Quality and reliability improvements | 3-6 months |
| **P3** | Future enhancements and scaling | 6-12 months |

---

## P0 — Mandatory Before Adoption

### P0-1: Produce End-to-End Demonstration Evidence

| Field | Value |
|---|---|
| **Finding** | F-001 |
| **Affected Components** | All agents, orchestrator, documentation |
| **Effort** | 1-2 weeks |
| **Description** | Run the platform against 3 canonical BRDs (simple CRUD, vendor-integration, brownfield patch) and capture complete evidence: agent prompts sent, LLM responses received, generated code, build output, test results, and final artifacts. Package these as reproducible samples. |
| **Acceptance Criteria** | (1) At least 1 BRD produces compilable, running code with passing tests. (2) All captured evidence is committed to a `samples/` directory. (3) A new evaluator can reproduce the result with only an LLM API key. |
| **Dependencies** | None |

### P0-2: Implement Sandboxed Code Execution

| Field | Value |
|---|---|
| **Finding** | F-002 |
| **Affected Components** | `main_coder.py`, `qa_engineer.py`, Docker infrastructure |
| **Effort** | 2-3 weeks |
| **Description** | Replace all `subprocess.run()` calls that execute generated code (build, test, run) with Docker container execution. Each build/test/run command must execute inside an ephemeral container with: read-only root filesystem (except workspace volume), restricted network (mock-vendor only), CPU/memory limits, and automatic cleanup. |
| **Acceptance Criteria** | (1) `dotnet build`, `python -m compileall`, `npm run build` execute inside containers. (2) Generated code cannot access the host filesystem. (3) Container is destroyed after each operation. (4) Build self-healing loop works within containers. |
| **Dependencies** | Docker available in deployment environment |

### P0-3: Configure LLM Fallback Providers

| Field | Value |
|---|---|
| **Finding** | F-003 |
| **Affected Components** | `config/llm_config.json`, `LLMProviderResolver` |
| **Effort** | 3-5 days |
| **Description** | Configure at least one fallback provider per agent in `llm_config.json`. Implement automatic failover in `LLMProviderResolver` when the primary provider returns 429, 500, or timeout errors. Add retry with exponential backoff before failover. |
| **Acceptance Criteria** | (1) Each agent has a configured fallback. (2) Provider failure triggers automatic failover within 30 seconds. (3) Failover events are logged with provider, error, and fallback target. |
| **Dependencies** | Access to at least 2 LLM providers |

---

## P1 — Required for Enterprise Deployment

### P1-1: Build Integration Test Suite

| Field | Value |
|---|---|
| **Finding** | F-005 |
| **Affected Components** | `tests/`, CI pipeline |
| **Effort** | 2-3 weeks |
| **Description** | Create an integration test suite using recorded LLM responses (VCR/cassette pattern). Tests should exercise the full pipeline: BRD input → Agent 1 TDD generation → Agent 3 code generation → build verification, using pre-recorded responses to avoid API costs. Add a CI-triggered smoke test with one live LLM call against a minimal BRD. |
| **Acceptance Criteria** | (1) At least 10 integration tests covering the primary workflow paths. (2) Tests run in CI without LLM API access (cassette mode). (3) One smoke test validates live LLM connectivity. (4) Test failures block merges. |
| **Dependencies** | P0-1 (sample outputs provide cassette data) |

### P1-2: Add Approval Gate Timeouts and Notifications

| Field | Value |
|---|---|
| **Finding** | F-006 |
| **Affected Components** | `approval_engine.py`, notification infrastructure |
| **Effort** | 1-2 weeks |
| **Description** | Add configurable timeout per approval gate type (default: 24 hours for spec, 4 hours for code/QA). Implement webhook-based notifications when an approval is created and when timeout is approaching. Auto-escalate to project admin on timeout. |
| **Acceptance Criteria** | (1) Each gate type has a configurable timeout. (2) Webhook fires on approval creation and at 75% of timeout. (3) Timed-out approvals are marked as `ESCALATED` with audit trail. |
| **Dependencies** | Webhook endpoint or notification service |

### P1-3: Strengthen Prompt Injection Defenses

| Field | Value |
|---|---|
| **Finding** | F-007 |
| **Affected Components** | Guardrail service, `guardrails_config.json` |
| **Effort** | 2-3 weeks |
| **Description** | Layer an LLM-as-judge classifier on top of the existing regex guardrails. The classifier evaluates whether BRD content contains instruction-like text that could manipulate agent behavior. Add output validation to verify agents did not follow injected instructions (e.g., agent response does not contain system prompt content or instructions to ignore previous context). |
| **Acceptance Criteria** | (1) LLM classifier catches 5 known injection patterns that bypass regex. (2) Output validator flags agent responses that contain prompt leakage. (3) Guardrail bypass rate < 10% on a test suite of 50 injection attempts. |
| **Dependencies** | LLM API access for classifier |

### P1-4: Add Observability Infrastructure

| Field | Value |
|---|---|
| **Finding** | F-008 |
| **Affected Components** | All services, infrastructure |
| **Effort** | 2-3 weeks |
| **Description** | Integrate OpenTelemetry for distributed tracing across agent calls. Expose Prometheus-compatible metrics: token usage per agent/project, LLM call latency (p50/p95/p99), error rates by provider, active workflow count, approval gate wait times. Add structured JSON logging with correlation IDs linking all operations within a workflow run. |
| **Acceptance Criteria** | (1) Every LLM call produces a trace span with provider, model, token count, and latency. (2) Prometheus `/metrics` endpoint exposes at least 10 operational metrics. (3) All log entries include `workflow_run_id` correlation. |
| **Dependencies** | None |

### P1-5: Implement Authentication and RBAC

| Field | Value |
|---|---|
| **Finding** | F-012 |
| **Affected Components** | API layer, database models, frontend |
| **Effort** | 3-4 weeks |
| **Description** | Add JWT-based authentication to all API endpoints. Define roles: Admin (full access), Architect (create projects, configure agents), Developer (view projects, approve gates), Viewer (read-only). Enforce project-level isolation so users see only their assigned projects. Populate `created_by` audit fields from authenticated identity. |
| **Acceptance Criteria** | (1) All API endpoints require valid JWT. (2) Role-based access control enforced on create/approve/configure operations. (3) `created_by` matches authenticated user identity. (4) Unauthenticated requests return 401. |
| **Dependencies** | Identity provider (Auth0, Entra ID, or built-in) |

### P1-6: Fix Security Reviewer Hardcoded Line Numbers

| Field | Value |
|---|---|
| **Finding** | F-004 |
| **Affected Components** | `security_reviewer.py` — `_generate_fallback_checks()` |
| **Effort** | 3-5 days |
| **Description** | Replace hardcoded line numbers in fallback security checks with actual file scanning. Use regex or AST parsing to identify the actual location of potential vulnerabilities (e.g., find `app.UseHttpsRedirection()` by parsing the file, not assuming line 24). If a pattern is not found, omit the line number rather than fabricating one. |
| **Acceptance Criteria** | (1) Fallback findings reference actual code locations. (2) No finding contains a hardcoded line number. (3) Findings without identifiable locations omit the line field. |
| **Dependencies** | None |

---

## P2 — Quality and Reliability Improvements

### P2-1: Implement Rate Limiting and Circuit Breakers

| Field | Value |
|---|---|
| **Finding** | F-010 |
| **Affected Components** | `agent_base.py`, LLM service layer |
| **Effort** | 1-2 weeks |
| **Description** | Add per-provider rate limiting (token bucket algorithm) to `execute_llm()`. Implement circuit breaker pattern: after 3 consecutive failures within 60 seconds, open the circuit and failover to the fallback provider. Add per-project and global token budgets with hard stops that pause workflows rather than failing them. |
| **Acceptance Criteria** | (1) Rate limiting prevents more than N requests/minute per provider. (2) Circuit breaker opens after 3 failures and auto-recovers after 5 minutes. (3) Budget exhaustion pauses (not kills) the workflow with human notification. |
| **Dependencies** | P0-3 (fallback providers must exist for circuit breaker failover) |

### P2-2: Add Contract Validation for Mock Vendor APIs

| Field | Value |
|---|---|
| **Finding** | F-011 |
| **Affected Components** | Agent 2, QA infrastructure |
| **Effort** | 2-3 weeks |
| **Description** | Generate an OpenAPI specification from Agent 1's TDD as a contract artifact. Validate Agent 2's mock vendor API against this spec using a schema validator. Validate Agent 3's HTTP client calls against the same spec. Flag any mismatches before QA testing begins. |
| **Acceptance Criteria** | (1) TDD generation includes OpenAPI spec for vendor endpoints. (2) Mock vendor API responses are validated against the spec. (3) Contract violations are reported as defects before QA runs. |
| **Dependencies** | None |

### P2-3: Migrate to Production-Grade Database

| Field | Value |
|---|---|
| **Finding** | F-009 |
| **Affected Components** | Database configuration, Docker Compose, Alembic migrations |
| **Effort** | 1-2 weeks |
| **Description** | Add PostgreSQL as the default database for non-POC deployments. Provide a Docker Compose file with PostgreSQL for local development. Test all Alembic migrations against PostgreSQL. Document the migration path from SQLite to PostgreSQL for existing installations. |
| **Acceptance Criteria** | (1) `docker-compose up` starts PostgreSQL. (2) All migrations run cleanly on PostgreSQL. (3) All queries work on both SQLite and PostgreSQL. (4) Migration guide exists for SQLite → PostgreSQL. |
| **Dependencies** | None |

### P2-4: Integrate Established SAST Tools

| Field | Value |
|---|---|
| **Finding** | F-013 |
| **Affected Components** | `security_reviewer.py`, SAST infrastructure |
| **Effort** | 2-3 weeks |
| **Description** | Integrate Semgrep (polyglot) or Bandit (Python) + Roslyn analyzers (C#) as the deterministic SAST layer. Run established tools first, then augment with LLM analysis for semantic patterns. Merge results with deduplication. |
| **Acceptance Criteria** | (1) Semgrep or equivalent runs as part of the security review. (2) Tool findings are merged with LLM findings. (3) Duplicate findings are deduplicated by location + pattern. (4) Tool findings include CWE identifiers. |
| **Dependencies** | Sandboxed execution (P0-2) for running SAST tools safely |

### P2-5: Add Frontend Test Suite

| Field | Value |
|---|---|
| **Finding** | F-015 |
| **Affected Components** | Frontend (Next.js) |
| **Effort** | 2-3 weeks |
| **Description** | Add Vitest + React Testing Library for component tests. Cover critical UI paths: chat message rendering, approval gate interaction, agent configuration, project creation. Add Playwright end-to-end tests for the primary user journey (create project → start pipeline → approve gates → view results). |
| **Acceptance Criteria** | (1) At least 20 component tests covering ChatPanel, ApprovalCard, and AgentConfigModal. (2) At least 3 Playwright end-to-end scenarios. (3) Frontend tests run in CI. |
| **Dependencies** | None |

---

## P3 — Future Enhancements

### P3-1: Chaos and Resilience Testing

| Field | Value |
|---|---|
| **Finding** | F-014 |
| **Affected Components** | QA agent, test infrastructure |
| **Effort** | 3-4 weeks |
| **Description** | Extend Agent 4's testing capabilities to include fault injection scenarios: network timeouts (mock vendor responds after 30s), partial failures (vendor returns 500 for 50% of requests), concurrent request storms (10 parallel requests), and malformed response bodies. |
| **Acceptance Criteria** | (1) At least 4 chaos scenarios are testable. (2) Generated applications handle timeout and partial failure gracefully. (3) Chaos test results are included in the QA report. |
| **Dependencies** | P0-2 (sandboxed execution for safe fault injection) |

### P3-2: Multi-Language Parity

| Field | Value |
|---|---|
| **Affected Components** | Agent 3 prompts, build verification |
| **Effort** | 4-6 weeks |
| **Description** | Achieve parity across C#, Python, and Node.js code generation. Currently the C# prompt (~4000 words) is significantly more detailed than Python (~500 words) and Node.js (~800 words). Bring Python and Node.js prompts to comparable depth with framework-specific compiler error prevention, test suite requirements, and architectural completeness validation. |
| **Acceptance Criteria** | (1) All 3 frameworks produce projects with equivalent structure (controllers, models, tests). (2) Build verification covers all 3 frameworks equally. (3) Benchmark pass rate is within 10% across frameworks. |
| **Dependencies** | P0-1 (benchmarks to measure parity) |

### P3-3: Incremental/Brownfield Enhancement Pipeline

| Field | Value |
|---|---|
| **Affected Components** | Orchestrator, all agents |
| **Effort** | 6-8 weeks |
| **Description** | Build the brownfield (incremental change) pipeline to full capability. Currently, `is_incremental` and `brownfield_guard` exist in the workflow state and Agent 3, but the full pipeline (Agent 1 analyzing existing code, Agent 3 making surgical changes, Agent 4 regression-testing existing + new functionality) is not wired end-to-end. |
| **Acceptance Criteria** | (1) Brownfield BRD triggers analysis of existing repository. (2) Agent 3 modifies only specified files. (3) Agent 4 runs regression tests on existing endpoints. (4) At least one brownfield benchmark passes. |
| **Dependencies** | P0-1, P1-1 |

---

## Roadmap Timeline

```
Week 1-4 (P0):
  ├── P0-1: End-to-end demo evidence
  ├── P0-2: Docker sandbox implementation
  └── P0-3: Fallback LLM providers

Month 2-3 (P1):
  ├── P1-1: Integration test suite
  ├── P1-2: Approval gate timeouts
  ├── P1-3: Prompt injection defenses
  ├── P1-4: Observability infrastructure
  ├── P1-5: Authentication and RBAC
  └── P1-6: Fix security reviewer line numbers

Month 3-6 (P2):
  ├── P2-1: Rate limiting and circuit breakers
  ├── P2-2: Contract validation
  ├── P2-3: PostgreSQL migration
  ├── P2-4: Established SAST tools
  └── P2-5: Frontend test suite

Month 6-12 (P3):
  ├── P3-1: Chaos testing
  ├── P3-2: Multi-language parity
  └── P3-3: Brownfield pipeline
```

## Estimated Total Effort

| Priority | Items | Estimated Effort |
|---|---|---|
| P0 | 3 | 5-8 weeks |
| P1 | 6 | 11-17 weeks |
| P2 | 5 | 8-13 weeks |
| P3 | 3 | 13-18 weeks |
| **Total** | **17** | **37-56 weeks** (1 engineer) |

With a team of 2-3 engineers working in parallel, the P0+P1 items could be completed in approximately 8-12 weeks.
