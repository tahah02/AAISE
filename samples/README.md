# AAISE End-to-End Live Demonstration Samples (`P0-1` / `F-001`)

This directory contains **authentic, reproducible end-to-end execution evidence** produced by running the real AAISE multi-agent platform (`OrchestratorService`, `GitService`, live Google Gemini `gemini-3.5-flash-lite`, real `.NET 8.0` builds/xUnit suites, live black-box HTTP QA, and Agent 5 security scanning) against three canonical **C# ASP.NET Core 8.0** BRDs.

## Recorded Live Results Summary

| Sample | Topology | Final Phase | Release Tag | `dotnet build` | `dotnet test` (Clean Repo) | Agent 4 Live HTTP QA | Agent 5 Security | LLM Calls / Tokens / Cost |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| [01-simple-crud-api](./01-simple-crud-api/) | 4-Agent Standalone CRUD (Agent 2 disabled) | `COMPLETED` | `v0.1.0` | `0 Errors, 0 Warnings` (self-healed) | **12 / 12 PASSED** | **6 / 6 PASSED** | `PASSED` (`0 findings`) | 7 calls · 76,998 tokens · ~$0.0097 |
| [02-vendor-integration-api](./02-vendor-integration-api/) | 5-Agent Dual-Repo Vendor Integration (`mock-vendor-api` + `channel-app`) | `COMPLETED` | `v0.1.2` | `0 Errors` (both repos; self-healed) | **12 / 12** (`channel-app`) + **3 / 3** (`mock-vendor-api`) | **9 / 9 PASSED** (remediated defect loop) | `PASSED` (`0 findings`) | 15 calls · 239,515 tokens · ~$0.0253 |
| [03-brownfield-patch](./03-brownfield-patch/) | 4-Agent Brownfield Surgical Patch on Sample 01 baseline | `COMPLETED` | `v0.1.0` | `0 Errors, 0 Warnings` (self-healed) | **12 / 12 PASSED**\* | **6 / 6 PASSED** (`?search=` verified) | `PASSED` (`0 findings`) | 7 calls · 82,418 tokens · ~$0.0091 |

> \*In Sample 03's initial live capture, the post-QA in-place `dotnet test` ran before cleaning Agent 4's leftover `app.db` (`11/12` passed, 1 conflict on QA's seeded row); clean-repo verification on `samples/03-brownfield-patch/generated/channel-app/` passed **12 / 12 (0 failed)**, and `scripts/run_demo_samples.py` was updated to run independent verification against the clean exported tree.

## What Each Sample Contains

- `BRD.md` — Input business requirements document
- `README.md` — Recorded summary and single-command reproduction instructions
- `generated/docs/` — Agent 1 Technical Design (`TECHNICAL_DESIGN.md`), xUnit Test Spec (`XUNIT_TEST_SPEC.md`), and OpenAPI contract (`VENDOR_OPENAPI.json` in Sample 02)
- `generated/channel-app/` — Generated C# ASP.NET Core 8.0 Clean Architecture app + xUnit suite
- `generated/mock-vendor-api/` — Generated C# ASP.NET Core 8.0 mock Core Banking vendor API + xUnit suite (Sample 02)
- `evidence/llm_transcript.json` — Complete secret-redacted prompt/response transcript, latencies, and token counts (also reusable as `P1-1` cassette seed data)
- `evidence/workflow_summary.json` — Phases, human-gate approval timestamps, Git commits, release manifest, and cost totals
- `evidence/build_and_test.log` — Authentic `dotnet build` and `dotnet test` CLI output
- `evidence/qa_report.json` — Agent 4 live black-box HTTP test runs and defect remediation trail
- `evidence/security_report.json` — Agent 5 security scan records
- `evidence/brownfield_patch.diff` — Exact surgical Git diff applied to the Sample 01 baseline (Sample 03)

## Reproduce with Only an LLM API Key

### Prerequisites
- Python 3.11+ with project dependencies installed (`pip install -e .`)
- .NET 8.0+ SDK (`dotnet --version`)
- One LLM API key in environment (e.g., `GEMINI_API_KEY`, `AWS_BEARER_TOKEN_BEDROCK`, `GROQ_API_KEY`, or `OPENAI_API_KEY`)

### Commands

```bash
# Run Sample 01 (Simple CRUD API)
python scripts/run_demo_samples.py --sample 01 --provider gemini --model gemini-3.5-flash-lite

# Run Sample 02 (Full 5-Agent Vendor-Integration API)
python scripts/run_demo_samples.py --sample 02 --provider gemini --model gemini-3.5-flash-lite

# Run Sample 03 (Brownfield Surgical Patch on top of Sample 01)
python scripts/run_demo_samples.py --sample 03 --provider gemini --model gemini-3.5-flash-lite

# Or run all three sequentially
python scripts/run_demo_samples.py --sample all --provider gemini --model gemini-3.5-flash-lite
```

To verify any already-generated sample locally without spending LLM tokens:

```bash
dotnet build samples/01-simple-crud-api/generated/channel-app/channel-app.sln
dotnet test samples/01-simple-crud-api/generated/channel-app/channel-app.Tests/channel-app.Tests.csproj
```
