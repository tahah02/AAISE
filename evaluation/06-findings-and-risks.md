# 06 — Findings and Risks Register

## Finding Register

Each finding is assigned a unique ID, severity, and evidence-backed assessment.

**Severity Definitions:**
- **Critical**: Blocks production deployment; fundamental capability gap
- **High**: Significant risk to reliability, security, or correctness
- **Medium**: Quality or maintainability concern requiring attention
- **Low**: Minor improvement opportunity

---

### F-001: No Runtime Evidence of End-to-End Software Generation

| Field | Value |
|---|---|
| **Severity** | Critical |
| **Category** | Capability Verification |
| **Location** | Repository-wide |
| **Evidence** | No sample project outputs, no captured agent logs, no generated code artifacts, no terminal recordings exist in the repository. PROGRESS.md references live Bedrock tests but all captured evidence is of the platform's own test suite (pytest), not of agents producing working software from a BRD. |
| **Impact** | The core value proposition — autonomous software generation — is entirely unverified. No evaluator or adopter can confirm the platform works without provisioning LLM API access and running it themselves. |
| **Remediation** | Create a reproducible demo: include a sample BRD, run the pipeline end-to-end, capture all agent outputs, generated code, build logs, and test results into a `samples/` directory. Automate this as a CI-triggered smoke test. |
| **Risk if Unaddressed** | Adoption blocked; impossible to distinguish from vaporware without demonstration |

### F-002: Docker Sandbox Dropped — No Code Isolation

| Field | Value |
|---|---|
| **Severity** | Critical |
| **Category** | Security / Architecture |
| **Location** | PROGRESS.md Step 3.5-3.7, IMPLEMENTATION_PLAN.md Phase 3 |
| **Evidence** | IMPLEMENTATION_PLAN.md planned Docker sandboxing in Steps 3.5-3.7. PROGRESS.md records these as dropped. `main_coder.py` executes `dotnet build`, `python -m compileall`, and `npm run build` directly on the host via `subprocess.run()`. No `docker run` or container management code exists anywhere in the codebase. |
| **Impact** | LLM-generated code runs with full host privileges. A malicious or hallucinated `rm -rf /` in generated code could destroy the host system. This is an unacceptable security posture for any environment accepting untrusted LLM output. |
| **Remediation** | Implement sandboxed execution using Docker containers, nsjail, or Firecracker microVMs. At minimum, run all build/test commands inside ephemeral containers with read-only root filesystems and restricted network access. |
| **Risk if Unaddressed** | Host compromise; data exfiltration; denial of service from generated code |

### F-003: No Fallback LLM Providers Configured

| Field | Value |
|---|---|
| **Severity** | High |
| **Category** | Reliability |
| **Location** | [config/llm_config.json](config/llm_config.json) |
| **Evidence** | All 5 agents have `"fallback_provider": null` and `"fallback_model": null`. All agents are assigned to `bedrock / global.anthropic.claude-sonnet-4-6`. A single provider outage stops the entire pipeline. |
| **Impact** | Zero fault tolerance for LLM API availability. Any Bedrock rate limit, quota exhaustion, or outage halts all workflows. |
| **Remediation** | Configure at least one fallback provider per agent. Implement automatic failover in `LLMProviderResolver`. Consider heterogeneous provider assignment to avoid single-vendor dependency. |
| **Risk if Unaddressed** | Complete platform outage on single provider failure |

### F-004: Security Reviewer Uses Hardcoded Line Numbers

| Field | Value |
|---|---|
| **Severity** | High |
| **Category** | Correctness |
| **Location** | [src/application/agents/security_reviewer.py](src/application/agents/security_reviewer.py) — `_generate_fallback_checks()` |
| **Evidence** | The fallback check generator creates findings with hardcoded line numbers (24, 5, 15, 20) regardless of actual file content. These are presented as security findings but point to arbitrary code locations. |
| **Impact** | False security findings erode trust in the security audit. Developers investigating flagged lines find unrelated code, discrediting the entire security review process. |
| **Remediation** | Remove hardcoded line numbers. Either parse AST to find actual vulnerability locations or omit line numbers from fallback findings entirely. |
| **Risk if Unaddressed** | Security review produces misleading results; actual vulnerabilities missed while teams investigate phantom findings |

### F-005: No Integration or End-to-End Test Suite

| Field | Value |
|---|---|
| **Severity** | High |
| **Category** | Test Coverage |
| **Location** | [tests/](tests/) |
| **Evidence** | The test suite contains unit tests only (`tests/unit/`). No integration tests exercise the full agent → LLM → file system → build pipeline. No end-to-end tests verify the complete BRD → code → test → deploy workflow. Test files mock LLM responses, so they verify wiring but not actual agent behavior. |
| **Impact** | Regressions in agent behavior, prompt effectiveness, or orchestration routing cannot be detected by the test suite. All quality assurance depends on manual testing. |
| **Remediation** | Build an integration test suite that uses recorded LLM responses (cassette-based testing) to verify the full pipeline without live API costs. Add a CI-triggered end-to-end smoke test with a canonical BRD. |
| **Risk if Unaddressed** | Silent regressions; prompt changes break downstream agents without detection |

### F-006: Approval Engine Lacks Timeout and Escalation

| Field | Value |
|---|---|
| **Severity** | High |
| **Category** | Workflow Reliability |
| **Location** | [src/infrastructure/orchestration/approval_engine.py](src/infrastructure/orchestration/approval_engine.py) |
| **Evidence** | The `ApprovalEngine` class (47 lines) creates approval requests and resolves them, but has no timeout mechanism, no escalation path, and no notification system. A workflow blocked at an approval gate remains blocked indefinitely until a human manually resolves it via the API. |
| **Impact** | Workflows silently stall. In production, an unattended approval gate could block pipeline progress for hours or days with no alert. |
| **Remediation** | Add configurable timeout per gate type. Implement escalation (email, Slack, webhook) when timeout threshold reached. Add a "stale approval" sweeper job. |
| **Risk if Unaddressed** | Silent workflow stalls; resource waste from stuck pipelines |

### F-007: Prompt Injection Guardrails Are Regex-Only

| Field | Value |
|---|---|
| **Severity** | High |
| **Category** | Security |
| **Location** | [config/guardrails_config.json](config/guardrails_config.json), guardrail service implementation |
| **Evidence** | Jailbreak detection uses 10 regex patterns (e.g., `"ignore.*previous.*instructions"`, `"you are now"`). No semantic analysis, no embedding-based detection, no LLM-as-judge guardrail. BRD content is passed directly into agent prompts after regex filtering only. |
| **Impact** | Trivially bypassable. Paraphrasing, encoding tricks (base64, Unicode), or indirect injection through BRD content could compromise agent behavior. |
| **Remediation** | Layer semantic guardrails: use an LLM-as-judge classifier or embedding similarity detection. Apply output validation to ensure agents don't follow injected instructions. Consider input sanitization beyond regex matching. |
| **Risk if Unaddressed** | Prompt injection via crafted BRDs; agent behavior manipulation |

### F-008: No Observability or Monitoring Infrastructure

| Field | Value |
|---|---|
| **Severity** | High |
| **Category** | Operations |
| **Location** | Repository-wide |
| **Evidence** | No OpenTelemetry, Prometheus, Datadog, or any metrics/tracing integration exists. No structured logging framework (all logging uses Python's stdlib `logging`). No health check endpoints beyond basic FastAPI `/docs`. Token usage is tracked in the database but not exposed as metrics. |
| **Impact** | Cannot monitor agent latency, error rates, token consumption trends, or system health in production. Incident detection and debugging require manual log analysis. |
| **Remediation** | Integrate OpenTelemetry for distributed tracing across agent calls. Expose Prometheus metrics for token usage, latency percentiles, error rates, and queue depths. Add structured JSON logging with correlation IDs. |
| **Risk if Unaddressed** | Blind operations; slow incident detection; no capacity planning data |

### F-009: SQLite in Production Path

| Field | Value |
|---|---|
| **Severity** | Medium |
| **Category** | Scalability |
| **Location** | [.env.example](.env.example), database configuration |
| **Evidence** | `DATABASE_URL=sqlite:///./data/aaise.db` with no migration path to PostgreSQL or SQL Server documented. SQLite has a single-writer lock, 2GB practical limit, and no concurrent access support suitable for multi-user production deployment. |
| **Impact** | Cannot support concurrent workflows, multiple users, or high-throughput operations. Data corruption risk under concurrent writes. |
| **Remediation** | Document and test PostgreSQL/SQL Server migration path. Provide Docker Compose with PostgreSQL for local development. Ensure all queries are compatible with both SQLite and PostgreSQL via SQLAlchemy dialect abstraction. |
| **Risk if Unaddressed** | Data corruption under concurrent access; scalability ceiling |

### F-010: No Rate Limiting or Backpressure on LLM Calls

| Field | Value |
|---|---|
| **Severity** | Medium |
| **Category** | Reliability / Cost |
| **Location** | [src/domain/agent_base.py](src/domain/agent_base.py) — `execute_llm()` |
| **Evidence** | `execute_llm()` calls the LLM provider directly without rate limiting, circuit breaking, or backpressure. `ExecutionLimitsGuard` checks token budget but not request rate. A burst of concurrent workflows could exhaust API quotas or trigger provider throttling. |
| **Impact** | API quota exhaustion causes cascading failures across all active workflows. Cost runaway from uncontrolled parallel agent execution. |
| **Remediation** | Implement per-provider rate limiting with token bucket or leaky bucket algorithm. Add circuit breaker pattern for provider failures. Configure per-project and global token budgets with hard stops. |
| **Risk if Unaddressed** | Cost overruns; cascading failures from API throttling |

### F-011: Mock Vendor API Has No Contract Validation

| Field | Value |
|---|---|
| **Severity** | Medium |
| **Category** | Correctness |
| **Location** | Agent 2 prompts in [src/application/prompt_engine/vault.py](src/application/prompt_engine/vault.py) |
| **Evidence** | The mock vendor API is generated entirely by LLM from the BRD. No OpenAPI schema validation, no contract testing framework, no pact/consumer-driven contract verification exists. The mock may diverge from both the real vendor API and from what Agent 3 expects. |
| **Impact** | Mock-vendor / channel-app integration succeeds against an incorrect mock, then fails against the real vendor in production. False confidence in integration correctness. |
| **Remediation** | Generate OpenAPI specs from the TDD and validate both mock-vendor and channel-app against them. Implement consumer-driven contract testing (Pact or similar). |
| **Risk if Unaddressed** | False integration confidence; production failures against real vendor APIs |

### F-012: No RBAC or Multi-Tenancy

| Field | Value |
|---|---|
| **Severity** | Medium |
| **Category** | Enterprise Readiness |
| **Location** | Repository-wide |
| **Evidence** | No authentication or authorization on any API endpoint. No user model, no role definitions, no tenant isolation. The `created_by` audit field exists but is not enforced. Any client with network access can invoke any endpoint, approve any gate, or access any project. |
| **Impact** | Unsuitable for any multi-user or enterprise deployment. No audit trail integrity. |
| **Remediation** | Implement JWT-based authentication. Define roles (Admin, Architect, Developer, Viewer). Add project-level tenant isolation. Enforce audit trail `created_by` from authenticated identity. |
| **Risk if Unaddressed** | Unauthorized access; audit trail unreliable; compliance failure |

### F-013: Deterministic SAST Scanner Has Limited Coverage

| Field | Value |
|---|---|
| **Severity** | Medium |
| **Category** | Security |
| **Location** | SAST implementation |
| **Evidence** | The deterministic SAST scanner uses regex-based pattern matching for common vulnerabilities (hardcoded secrets, SQL injection patterns, etc.). It does not perform AST parsing, data flow analysis, or taint tracking. Coverage is limited to pattern-matched string literals. |
| **Impact** | Sophisticated vulnerabilities (second-order injection, insecure deserialization, SSRF via variable construction) are not detected. The scanner provides a false sense of security coverage. |
| **Remediation** | Integrate established SAST tools (Semgrep, Bandit for Python, Roslyn analyzers for C#) as the deterministic layer. Use the LLM for semantic analysis of patterns that static tools miss. |
| **Risk if Unaddressed** | Vulnerabilities pass security review; false confidence in security posture |

### F-014: No Chaos or Resilience Testing

| Field | Value |
|---|---|
| **Severity** | Low |
| **Category** | Reliability |
| **Location** | QA agent implementation |
| **Evidence** | `qa_engineer.py` references "chaos probes" but the implementation is limited to payload randomization to avoid 409 conflicts. No network fault injection, no latency simulation, no resource exhaustion testing exists. |
| **Impact** | Generated applications are only tested under ideal conditions. Production resilience is unknown. |
| **Remediation** | Implement chaos probe scenarios: network timeouts, partial failures, concurrent request storms, malformed responses from vendor APIs. |
| **Risk if Unaddressed** | Generated applications fail under non-ideal conditions |

### F-015: Frontend Has No Automated Tests

| Field | Value |
|---|---|
| **Severity** | Low |
| **Category** | Test Coverage |
| **Location** | Frontend (Next.js) |
| **Evidence** | No Jest, Vitest, React Testing Library, Playwright, or Cypress configuration exists in the frontend directory. All frontend components (ChatPanel, ApprovalCard, AgentConfigModal, etc.) are untested. |
| **Impact** | Frontend regressions go undetected. UI/UX issues discovered only through manual testing. |
| **Remediation** | Add component tests with React Testing Library for critical UI flows (chat, approval, configuration). Add Playwright end-to-end tests for the primary user journey. |
| **Risk if Unaddressed** | Frontend regressions; degraded user experience |

---

## Risk Matrix

| ID | Severity | Likelihood | Impact | Risk Score |
|---|---|---|---|---|
| F-001 | Critical | Certain | Critical | **Extreme** |
| F-002 | Critical | Likely | Critical | **Extreme** |
| F-003 | High | Likely | High | **High** |
| F-004 | High | Certain | Medium | **High** |
| F-005 | High | Certain | High | **High** |
| F-006 | High | Likely | Medium | **High** |
| F-007 | High | Possible | Critical | **High** |
| F-008 | High | Certain | Medium | **High** |
| F-009 | Medium | Possible | Medium | **Medium** |
| F-010 | Medium | Likely | Medium | **Medium** |
| F-011 | Medium | Possible | High | **Medium** |
| F-012 | Medium | Certain | Medium | **Medium** |
| F-013 | Medium | Likely | Medium | **Medium** |
| F-014 | Low | Possible | Medium | **Low** |
| F-015 | Low | Likely | Low | **Low** |

## Risk Summary

- **2 Extreme risks** (F-001, F-002): Block any production or pilot deployment
- **6 High risks** (F-003 through F-008): Must be addressed for enterprise adoption
- **5 Medium risks** (F-009 through F-013): Quality and scalability concerns
- **2 Low risks** (F-014, F-015): Improvement opportunities
