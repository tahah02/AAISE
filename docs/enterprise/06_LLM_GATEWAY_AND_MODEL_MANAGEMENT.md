# LLM Gateway & Model Management — AAISE

| Field | Value |
| :--- | :--- |
| **Document ID** | `DOC-LLM-006` |
| **Version** | `1.0.0` |
| **Status** | `Baseline (As-Built Verified)` |
| **Git Baseline** | Branch `Independent-Agents` @ `f52a594` |
| **Last Updated** | `2026-12-11` |
| **Audience** | AI Platform Engineers, Architects, FinOps / Operations Administrators |

## 1. Purpose & Gateway Architecture

AAISE decouples all five agents from vendor-specific SDKs via the `ILLMGateway` port (`src/ports/llm_gateway.py`). Concrete routing is managed by three infrastructure components:

| Component | Source File | Responsibility | Status |
| :--- | :--- | :--- | :---: |
| **Provider Resolver** | `src/infrastructure/llm/provider_resolver.py` | Resolves per-project DB overrides (`ProjectAgentConfigORM`) or `config/llm_config.json` defaults + fallback pairs | `Implemented` |
| **Cloud Adapter (`LiteLLMAdapter`)** | `src/infrastructure/llm/litellm_adapter.py` | Unified async completion across Gemini, Groq, OpenRouter, Anthropic, OpenAI, DeepSeek, and Custom OpenAI-compatible APIs | `Implemented` |
| **Local Adapter (`OllamaAdapter`)** | `src/infrastructure/llm/ollama_adapter.py` | Direct local inference against `OLLAMA_BASE_URL` (default `http://localhost:11434`) | `Implemented` |
| **Token & Cost Tracker** | `src/infrastructure/llm/token_tracker.py` | Persists `LLMInvocationORM` & `TokenUsageORM` records and computes USD cost from versioned pricing tables | `Implemented` |

## 2. Supported Providers & Configured Models

Validated from `src/domain/enums.py` (`LLMProvider`), `src/infrastructure/config.py`, and `config/llm_config.json` (version `1.0.0`):

| Provider | Adapter | Env Key / Endpoint | Default Model (`llm_config.json`) | Fallback Model (`llm_config.json`) |
| :--- | :--- | :--- | :--- | :--- |
| `gemini` | `LiteLLMAdapter` | `GEMINI_API_KEY` | `gemini-flash-lite-latest` | `gemini-flash-latest` |
| `groq` | `LiteLLMAdapter` | `GROQ_API_KEY` | `openai/gpt-oss-120b` | `qwen/qwen3.8-27b` |
| `openrouter` | `LiteLLMAdapter` | `OPENROUTER_API_KEY` | `google/gemini-2.0-flash-exp:free` | `meta-llama/llama-3.3-70b-instruct:free` |
| `ollama` | `OllamaAdapter` | `OLLAMA_BASE_URL` | `qwen3-coder:30b` | `qwen3-coder:30b` |
| `anthropic` | `LiteLLMAdapter` | `ANTHROPIC_API_KEY` | `claude-3-5-sonnet-20241022` | `claude-3-haiku-20240307` |
| `openai` | `LiteLLMAdapter` | `OPENAI_API_KEY` | `gpt-4o` | `gpt-4o-mini` |
| `deepseek` | `LiteLLMAdapter` | `DEEPSEEK_API_KEY` | *(Configured via env/override)* | — |
| `custom` | `LiteLLMAdapter` | `CUSTOM_LLM_API_KEY`, `CUSTOM_LLM_API_BASE` | *(Configured via override)* | — |

## 3. Current Default Per-Agent Assignments (`config/llm_config.json`)

| Agent Key | Role | Primary Provider | Primary Model | Fallback Provider | Fallback Model |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `AGENT_1` | Documentation Reviewer | `gemini` | `gemini-flash-lite-latest` | `gemini` | `gemini-flash-latest` |
| `AGENT_2` | Mock Vendor API Developer | `gemini` | `gemini-flash-latest` | `gemini` | `gemini-flash-lite-latest` |
| `AGENT_3` | Main Coding Agent | `gemini` | `gemini-flash-latest` | `gemini` | `gemini-flash-lite-latest` |
| `AGENT_4` | Independent QA Engineer | `gemini` | `gemini-flash-lite-latest` | `gemini` | `gemini-flash-latest` |
| `AGENT_5` | Security Reviewer | `gemini` | `gemini-flash-lite-latest` | `gemini` | `gemini-flash-latest` |

> **Variance Note vs. `AGENTS.md` / `ADR-006`**: `AGENTS.md` and `docs/DECISIONS.md` (`ADR-006`) document an initial mixed-provider plan (Gemini for Agents 1 & 5, Groq for Agents 2 & 4, Local Ollama `qwen2.5-coder:7b` for Agent 3). In the live repository (`config/llm_config.json`), all five default assignments currently point to Google Gemini (`gemini-flash-latest` / `gemini-flash-lite-latest`), while per-project overrides remain freely configurable in `ProjectAgentConfigORM` via `frontend/components/AgentConfigModal.tsx`.

## 4. Provider Resolution & Precedence Order

`LLMProviderResolver.resolve_agent_config()` (`src/infrastructure/llm/provider_resolver.py`) resolves configuration in strict precedence order:

1. **Project Database Override**: Queries `ProjectAgentConfigORM` by `(project_id, agent_type | agent_key)`.
   - If the agent is marked `is_enabled=False`, immediately raises `ValidationError` rejecting execution.
   - If `model_name` is blank, falls back to the provider's `default_model` in `config/llm_config.json`.
2. **Centralized Config Defaults**: When no DB session/project override is passed, falls back to `settings.llm_config.agent_assignments[agent_key]`.
3. **Fallback Attachment**: Attaches `fallback_provider`, `fallback_model`, and `fallback_adapter` from `agent_assignments` so `LiteLLMAdapter` can recover from primary model failures.

## 5. Reliability, Retry, Fallback & Secret Redaction

Implemented in `src/infrastructure/llm/litellm_adapter.py`:

- **Local Cost Map & Telemetry Off**: Forces `LITELLM_LOCAL_MODEL_COST_MAP=True`, `LITELLM_TELEMETRY=False`, and `litellm.drop_params=True` at import time to avoid external LiteLLM telemetry calls and unsupported-parameter crashes across providers.
- **Dynamic `.env` Key Reload**: `_get_api_key()` reads live `.env` values via `dotenv_values(".env")` before falling back to `os.environ` / `settings`, enabling key rotation without full process restarts.
- **Timeout Floor**: Request timeout is floored at `max(request.timeout_seconds, 180.0)` seconds to accommodate long code-synthesis completions.
- **Error Taxonomy & Retries**:
  - `AuthenticationError` -> immediate `LLMAuthError` (no retry).
  - `NotFoundError` -> breaks retry loop as `LLMModelNotFoundError` (eligible for fallback).
  - Transient `RateLimitError` / timeout errors -> retried up to `transient_max_attempts = 6` with backoff before attempting fallback model/provider.
- **Secret Redaction**: `_redact_secrets()` strips all configured provider API keys from exception messages before raising or logging.

## 6. Token Accounting, Cost Estimation & Budget Caps

- **Invocation Logging**: `TokenTrackerService.record_invocation()` (`src/infrastructure/llm/token_tracker.py`) records `provider`, `model_name`, `latency_ms`, `success`, and truncated sanitized `error_message` (max 1,000 chars) in `LLMInvocationORM`, and `prompt_tokens`, `completion_tokens`, `total_tokens`, and `estimated_cost_usd` in `TokenUsageORM`.
- **Pricing Table**: Costs are computed deterministically from `config/llm_config.json` (`prompt_cost_per_1k`, `completion_cost_per_1k`); local Ollama and `:free` OpenRouter models are priced at `$0.0`.
- **Budget Enforcement (`ExecutionLimitsGuard`)**: Checked prior to every LLM call in `BaseAgent.execute_llm()` (`src/domain/agent_base.py`, `src/application/guardrails/limits.py`):
  - `AAISE_MAX_PROJECT_TOKENS`: default `10_000_000` (testing cap in current working tree; originally `500_000`).
  - `AAISE_MAX_PROJECT_COST_USD`: default `$5.00`.
  - `AAISE_GRAPH_RECURSION_LIMIT`: default `25`.
  - `AAISE_WORKFLOW_TIMEOUT_SECONDS`: default `900.0` seconds.

## 7. Planned Enhancements

- **AI-Driven Auto LLM Assignment** (`Planned`): Dynamically selecting the optimal provider/model per agent based on task complexity, target stack, and configured API keys while retaining manual overrides (tracked in `docs/TOMORROW_ACTION_PLAN.md`).

## 8. Related Documents

- [05_MULTI_AGENT_ARCHITECTURE_AND_ORCHESTRATION.md](./05_MULTI_AGENT_ARCHITECTURE_AND_ORCHESTRATION.md) — Agent execution and retry flows
- [07_PROMPT_ENGINEERING_RULES_AND_SKILLS.md](./07_PROMPT_ENGINEERING_RULES_AND_SKILLS.md) — Prompt templates and structured output contracts
- [12_AI_EVALUATION_AND_PERFORMANCE_BENCHMARKING.md](./12_AI_EVALUATION_AND_PERFORMANCE_BENCHMARKING.md) — Cost & telemetry evaluation *(Pending)*
