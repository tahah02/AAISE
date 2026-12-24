# Sample 03 — Student Registration Brownfield Patch

- **Framework**: `DOTNET_CSHARP`
- **LLM Provider / Model**: `gemini` / `gemini-3.5-flash-lite`
- **Agent 2 (Mock Vendor)**: `DISABLED`
- **Workflow Final Phase**: `COMPLETED` (`is_completed=True`)
- **Build Verification**: `FAILED`
- **QA Status**: `PASSED`
- **Security Status**: `PASSED`
- **Recorded LLM Calls**: `7` (total tokens: `82418`)

## Reproduce

```bash
python scripts/run_demo_samples.py --sample 03 --provider gemini --model gemini-3.5-flash-lite
```

## Captured Evidence

- `BRD.md` — Input business requirements
- `generated/docs/` — Agent 1 Technical Design, Test Spec, and OpenAPI contract
- `generated/channel-app/` — Generated C# ASP.NET Core application & unit tests
- `evidence/llm_transcript.json` — Sanitized prompts, responses, tokens & latencies
- `evidence/workflow_summary.json` — Phases, approvals, commits & release manifest
- `evidence/build_and_test.log` — Compiler & xUnit CLI verification output
- `evidence/qa_report.json` — Agent 4 black-box HTTP test runs & defects
- `evidence/security_report.json` — Agent 5 SAST & semantic security findings
- `evidence/brownfield_patch.diff` — Exact Git diff applied to the baseline repo
