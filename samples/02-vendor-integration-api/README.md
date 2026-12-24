# Sample 02 — Beneficiary Transfer Vendor API

- **Framework**: `DOTNET_CSHARP`
- **LLM Provider / Model**: `gemini` / `gemini-3.5-flash-lite`
- **Agent 2 (Mock Vendor)**: `ENABLED`
- **Workflow Final Phase**: `COMPLETED` (`is_completed=True`)
- **Build Verification**: `PASSED`
- **QA Status**: `PASSED`
- **Security Status**: `PASSED`
- **Recorded LLM Calls**: `15` (total tokens: `239515`)

## Reproduce

```bash
python scripts/run_demo_samples.py --sample 02 --provider gemini --model gemini-3.5-flash-lite
```

## Captured Evidence

- `BRD.md` — Input business requirements
- `generated/docs/` — Agent 1 Technical Design, Test Spec, and OpenAPI contract
- `generated/channel-app/` — Generated C# ASP.NET Core application & unit tests
- `generated/mock-vendor-api/` — Agent 2 generated Core Banking mock vendor API
- `evidence/llm_transcript.json` — Sanitized prompts, responses, tokens & latencies
- `evidence/workflow_summary.json` — Phases, approvals, commits & release manifest
- `evidence/build_and_test.log` — Compiler & xUnit CLI verification output
- `evidence/qa_report.json` — Agent 4 black-box HTTP test runs & defects
- `evidence/security_report.json` — Agent 5 SAST & semantic security findings
