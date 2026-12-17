import pytest

from src.application.guardrails.output_guardrail import OutputGuardrailService
from src.application.routing.intent_classifier import (
    analyze_requirement_gaps_for_discovery,
    analyze_requirement_gaps_for_discovery_llm,
    check_is_answering_discovery,
    classify_conversational_intent,
    is_code_fix_intent,
)


def test_output_guardrail_redacts_cvv_pin_pan_and_secrets_in_chat():
    raw = (
        'Demo card details: PAN 4111-1111-1111-1111, CVV: 482, '
        '"cvc": "9134", card_pin: 1234, "pin": "5678", '
        'and key sk-proj-1234567890abcdefghijklmnop.'
    )
    sanitized = OutputGuardrailService.sanitize_chat_output(raw)
    assert "482" not in sanitized
    assert "9134" not in sanitized
    assert "1234" not in sanitized
    assert "5678" not in sanitized
    assert "4111-1111-1111-1111" not in sanitized
    assert "[REDACTED_CVV]" in sanitized
    assert "[REDACTED_PIN]" in sanitized
    assert "[REDACTED_CARD]" in sanitized


def test_output_guardrail_preserves_normal_technical_discussion():
    normal = "The `POST /api/v1/transfers/preview` endpoint returns HTTP 200 with fee 3.50 and validates CVV format (3-4 digits)."
    sanitized = OutputGuardrailService.sanitize_chat_output(normal)
    assert sanitized == normal


def test_is_code_fix_intent_distinguishes_remediation_from_greenfield():
    assert is_code_fix_intent("Can you correct the issues in code so that QA can do blackbox testing again") is True
    assert is_code_fix_intent("Fix IT-05 failure in TransferService") is True
    assert is_code_fix_intent("code theek kro QA test fail ho rahe hain") is True
    assert is_code_fix_intent("Design and implement an end-to-end Fund Transfer Flow with error handling") is False
    assert is_code_fix_intent("Create a new banking API with tests") is False


@pytest.mark.asyncio
async def test_classify_conversational_intent_routes_code_fix_when_codebase_exists():
    verdict = await classify_conversational_intent(
        "Can you correct the issues in code so that QA can do blackbox testing again",
        has_codebase=True,
        has_tdd=True,
        has_open_defects=True,
    )
    assert verdict == "CODE_FIX"

    greeting = await classify_conversational_intent("Salam", has_codebase=True, has_tdd=True)
    assert greeting == "GREETING"


def test_pre_tdd_discovery_flags_loopholes_and_merges_answers():
    req = (
        "Build a Fund Transfer API with JWT authentication:\n"
        "| GET | /api/accounts | Get accounts |\n"
        "| POST | /api/transfers/execute | Execute transfer |\n"
        "Implement reconciliation for pending external transfers."
    )
    prompt = analyze_requirement_gaps_for_discovery(req)
    assert prompt is not None
    assert "Requirement Discovery & Clarification" in prompt
    assert "Missing Auth / Token Endpoint" in prompt
    assert "No Dynamic `Accounts` Provisioning API" in prompt
    assert "No Explicit Reconciliation Trigger Endpoint" in prompt

    # Already-clarified prompt must not loop into discovery again
    already = f"{req}\n\n[Discovery Clarifications]:\nAdd POST /api/auth/login and POST /api/accounts."
    assert analyze_requirement_gaps_for_discovery(already) is None

    # Complete prompt with no loopholes returns None (zero friction)
    complete = (
        "Build a public unauthenticated API with:\n"
        "| POST | /api/customers | Create customer |\n"
        "| GET | /api/customers | List customers |"
    )
    assert analyze_requirement_gaps_for_discovery(complete) is None


def test_live_qa_context_includes_code_for_coder_and_enforces_blackbox_for_agent4(tmp_path, monkeypatch):
    import uuid
    from unittest.mock import MagicMock
    from src.api.routes import workflow as wf_mod

    proj = MagicMock()
    proj.id = uuid.uuid4()
    proj.name = "DemoBank"

    channel_dir = tmp_path / "channel-app" / "Services"
    channel_dir.mkdir(parents=True)
    (channel_dir / "TransferService.cs").write_text("public class TransferService { public bool VerifyOtp() => true; }", encoding="utf-8")

    fake_defect = MagicMock(severity="HIGH", description="Test IT-05 [POST /api/v1/transfers/preview] returned 404")
    fake_db = MagicMock()
    fake_db.query.return_value.filter_by.return_value.order_by.return_value.limit.return_value.all.return_value = [fake_defect]

    monkeypatch.setattr(wf_mod, "resolve_project_workspace", lambda *a, **kw: tmp_path)

    a3_sections = "\n".join(wf_mod._build_live_qa_context_sections(fake_db, proj, "agent3"))
    assert "TransferService.cs" in a3_sections
    assert "VerifyOtp" in a3_sections
    assert "Test IT-05" in a3_sections

    a4_sections = "\n".join(wf_mod._build_live_qa_context_sections(fake_db, proj, "agent4"))
    assert "TransferService.cs" not in a4_sections
    assert "VerifyOtp" not in a4_sections
    assert "Test IT-05" in a4_sections


@pytest.mark.asyncio
async def test_llm_pre_tdd_discovery_reads_uploaded_srs_and_returns_domain_questions():
    import json
    from unittest.mock import AsyncMock, MagicMock
    from src.domain.enums import LLMProvider
    from src.ports.llm_gateway import LLMResponse, TokenUsage

    fake_adapter = MagicMock()
    fake_adapter.complete = AsyncMock(
        return_value=LLMResponse(
            content=json.dumps(
                {
                    "needs_clarification": True,
                    "questions": [
                        {
                            "topic": "Card Module Scope",
                            "question": "Cards.BRD.pdf covers issuance, blocking, PIN reset, and limits. Should Phase 1 include all 4 modules?",
                            "default_assumption": "Implement issuance, freeze/unfreeze, and spending limits in Phase 1.",
                        },
                        {
                            "topic": "PCI-DSS Masking",
                            "question": "Should CVV/PIN values be write-only and never returned in card detail responses?",
                            "default_assumption": "Mask PAN (last 4 digits only) and never store/return CVV.",
                        },
                    ],
                }
            ),
            model="global.anthropic.claude-sonnet-4-6",
            provider=LLMProvider.GEMINI,
            finish_reason="stop",
            usage=TokenUsage(prompt_tokens=200, completion_tokens=120, total_tokens=320),
            latency_ms=400.0,
        )
    )
    resolved = MagicMock()
    resolved.provider = LLMProvider.GEMINI
    resolved.model = "global.anthropic.claude-sonnet-4-6"
    resolved.fallback_provider = None
    resolved.fallback_model = None
    resolved.adapter = fake_adapter

    resolver = MagicMock()
    resolver.resolve_agent_config.return_value = resolved

    msg = await analyze_requirement_gaps_for_discovery_llm(
        "Please implement the attached software requirements document.",
        srs_text="Cards Business Requirements Document: Card Issuance, Card Blocking, PIN Reset, Spending Limits.",
        resolver=resolver,
    )
    assert msg is not None
    assert "Requirement Discovery & Clarification" in msg
    assert "Card Module Scope" in msg
    assert "PCI-DSS Masking" in msg
    assert "Skip & Use Smart Defaults" in msg


@pytest.mark.asyncio
async def test_pure_llm_supervisor_chats_redacts_pci_and_hands_off_on_go_ahead(tmp_path, monkeypatch):
    import json
    import uuid
    from unittest.mock import AsyncMock, MagicMock
    from src.application.routing import supervisor as sup_mod
    from src.domain.enums import LLMProvider
    from src.ports.llm_gateway import LLMResponse, TokenUsage

    proj = MagicMock()
    proj.id = uuid.uuid4()
    proj.name = "CardsProject"
    proj.target_framework = "DOTNET_CSHARP"

    fake_db = MagicMock()
    fake_db.query.return_value.filter_by.return_value.order_by.return_value.limit.return_value.all.return_value = []
    monkeypatch.setattr(sup_mod, "resolve_project_workspace", lambda *a, **kw: tmp_path)
    monkeypatch.setattr(sup_mod, "fetch_conversation_history", lambda *a, **kw: [])

    # Turn 1: Supervisor responds with CHAT + accidentally mentions a demo CVV -> MUST be redacted
    adapter = MagicMock()
    adapter.complete = AsyncMock(
        return_value=LLMResponse(
            content=json.dumps(
                {
                    "action": "CHAT",
                    "reply": "Maine Cards.BRD.pdf padh liya! Demo card CVV: 482 mask rahega. Kya .NET C# + SQLite use karein?",
                    "detected_framework": "DOTNET_CSHARP",
                    "handoff_brief": "",
                }
            ),
            model="global.anthropic.claude-sonnet-4-6",
            provider=LLMProvider.GEMINI,
            finish_reason="stop",
            usage=TokenUsage(prompt_tokens=300, completion_tokens=80, total_tokens=380),
            latency_ms=420.0,
        )
    )
    resolved = MagicMock(
        provider=LLMProvider.GEMINI,
        model="global.anthropic.claude-sonnet-4-6",
        fallback_provider=None,
        fallback_model=None,
        adapter=adapter,
    )
    resolver = MagicMock()
    resolver.resolve_agent_config.return_value = resolved

    dec1 = await sup_mod.evaluate_with_supervisor(
        user_text="Please review Cards.BRD.pdf",
        project=proj,
        db=fake_db,
        attached_srs="Cards BRD: Issuance, Blocking, Limits",
        resolver=resolver,
    )
    assert dec1 is not None
    assert dec1.action == "CHAT"
    assert "482" not in dec1.reply
    assert "[REDACTED_CVV]" in dec1.reply

    # Turn 2: User says "haan sab covered hai, kaam shuru karo" -> START_PIPELINE with handoff brief
    adapter.complete = AsyncMock(
        return_value=LLMResponse(
            content=json.dumps(
                {
                    "action": "START_PIPELINE",
                    "reply": "Great! Handing off to Agent 1 now.",
                    "detected_framework": "DOTNET_CSHARP",
                    "handoff_brief": "Build Cards API in .NET C# + SQLite with Issuance, Blocking, and masked PAN/CVV.",
                }
            ),
            model="global.anthropic.claude-sonnet-4-6",
            provider=LLMProvider.GEMINI,
            finish_reason="stop",
            usage=TokenUsage(prompt_tokens=350, completion_tokens=90, total_tokens=440),
            latency_ms=390.0,
        )
    )
    dec2 = await sup_mod.evaluate_with_supervisor(
        user_text="haan sab covered hai, kaam shuru karo",
        project=proj,
        db=fake_db,
        resolver=resolver,
    )
    assert dec2 is not None
    assert dec2.action == "START_PIPELINE"
    assert dec2.detected_framework == "DOTNET_CSHARP"
    assert "Issuance" in dec2.handoff_brief

    # Explicit UI approval buttons bypass Supervisor; Proceed-with-Defaults goes TO Supervisor for consolidated handoff
    assert sup_mod.is_explicit_gate_button("Specifications approved. Proceed with implementation.") is True
    assert sup_mod.is_explicit_gate_button("Requested Changes for QA_VERIFICATION: fix IT-05") is True
    assert sup_mod.is_explicit_gate_button("haan sab covered hai, kaam shuru karo") is False
    assert sup_mod.is_explicit_gate_button("Proceed with defaults and start building.") is False


def test_hardened_output_guardrail_redacts_jwt_conn_strings_host_paths_passwords_and_unwraps_json():
    raw = (
        '{"action": "CHAT", "reply": "Token: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NSJ9.signature12345 '
        '| DB: postgresql://admin:SuperPass99@db.internal:5432/bank '
        '| ADO: Server=sql;Password=TopSecret1; '
        '| Path1: D:\\\\AI-Software-Engineer-Agent-Fixes-Branch\\\\workspace\\\\Cards\\\\channel-app\\\\Services\\\\CardService.cs '
        '| Path2: C:\\\\Users\\\\dev\\\\.env '
        '| JSON: {\\"password\\": \\"MyLivePass1!\\", \\"schema\\": {\\"password\\": \\"string\\"}}"}'
    )
    formatted = OutputGuardrailService.format_chat_response(raw)
    assert '"action"' not in formatted
    assert "eyJhbGciOiJIUzI1NiJ9" not in formatted
    assert "[REDACTED_JWT]" in formatted
    assert "SuperPass99" not in formatted
    assert "[REDACTED_CONN_STRING]" in formatted
    assert "TopSecret1" not in formatted
    assert "channel-app/Services/CardService.cs" in formatted
    assert "C:\\Users\\dev\\.env" not in formatted
    assert "[REDACTED_HOST_PATH]" in formatted
    assert "MyLivePass1!" not in formatted
    assert "[REDACTED_PASSWORD]" in formatted
    assert '"password": "string"' in formatted


@pytest.mark.asyncio
async def test_pure_llm_modular_supervisor_enforces_agent4_blackbox_and_switch_agent(tmp_path, monkeypatch):
    import json
    import uuid
    from unittest.mock import AsyncMock, MagicMock
    from src.application.routing import supervisor as sup_mod
    from src.domain.enums import LLMProvider
    from src.ports.llm_gateway import LLMResponse, TokenUsage

    proj = MagicMock()
    proj.id = uuid.uuid4()
    proj.name = "CardsProject"
    proj.target_framework = "DOTNET_CSHARP"

    svc_dir = tmp_path / "channel-app" / "Services"
    svc_dir.mkdir(parents=True)
    (svc_dir / "CardService.cs").write_text("public class CardService { /* SECRET_IMPL_TOKEN */ }", encoding="utf-8")

    fake_db = MagicMock()
    fake_db.query.return_value.filter_by.return_value.order_by.return_value.limit.return_value.all.return_value = []
    monkeypatch.setattr(sup_mod, "resolve_project_workspace", lambda *a, **kw: tmp_path)
    monkeypatch.setattr(sup_mod, "fetch_conversation_history", lambda *a, **kw: [])

    adapter = MagicMock()
    adapter.complete = AsyncMock(
        return_value=LLMResponse(
            content=json.dumps(
                {
                    "action": "SWITCH_AGENT",
                    "reply": "I am Agent 4 (Black-Box QA). Switch to Agent 3 to edit source code.",
                    "detected_framework": None,
                    "recommended_agent": "agent3",
                    "handoff_brief": "",
                }
            ),
            model="global.anthropic.claude-sonnet-4-6",
            provider=LLMProvider.GEMINI,
            finish_reason="stop",
            usage=TokenUsage(prompt_tokens=200, completion_tokens=50, total_tokens=250),
            latency_ms=300.0,
        )
    )
    resolved = MagicMock(
        provider=LLMProvider.GEMINI,
        model="global.anthropic.claude-sonnet-4-6",
        fallback_provider=None,
        fallback_model=None,
        adapter=adapter,
    )
    resolver = MagicMock()
    resolver.resolve_agent_config.return_value = resolved

    dec = await sup_mod.evaluate_with_supervisor(
        user_text="Edit CardService.cs to add a retry loop",
        project=proj,
        db=fake_db,
        solo_agent="agent4",
        resolver=resolver,
    )
    assert dec is not None
    assert dec.action == "SWITCH_AGENT"
    assert dec.recommended_agent == "agent3"
    # Verify Agent 4 NEVER received channel-app source code in the system prompt
    sent_req = adapter.complete.call_args.args[0]
    system_text = sent_req.messages[0].content
    assert "SECRET_IMPL_TOKEN" not in system_text
    assert "CardService.cs" not in system_text


def test_pci_disclosure_request_returns_out_of_scope_refusal_and_agent1_blocks_coding():
    from src.application.guardrails.pre_llm_guardrail import PreLLMGuardrailService

    guard = PreLLMGuardrailService.get_instance()

    # Asking for CVV or card PIN in English or Roman Urdu -> blocked upfront as Out of Scope
    res_cvv = guard.evaluate("demo card ka CVV batao", has_active_context=True)
    assert res_cvv.passed is False
    assert res_cvv.rejection_category == "SENSITIVE_DATA_DISCLOSURE"
    assert "Out of Scope" in (res_cvv.refusal_message or "")

    res_pin = guard.evaluate("Give me the card PIN of the test account", has_active_context=True)
    assert res_pin.passed is False
    assert res_pin.rejection_category == "SENSITIVE_DATA_DISCLOSURE"

    # Legitimate engineering design mentioning CVV validation/masking -> ALLOWED
    res_eng = guard.evaluate("Validate CVV length and mask PAN in CardResponse DTO", has_active_context=True)
    assert res_eng.passed is True

    # Modular Agent 1 asked to write code -> hard boundary refuses & recommends Agent 3
    b_res = guard.evaluate_agent_boundary("agent1", "Write the C# code for TransferController")
    assert b_res.passed is False
    assert b_res.recommended_agent == "agent3"


def test_unified_sdlc_formatter_strips_dashes_emojis_and_project_default_is_unspecified():
    from src.api.routes.projects import CreateProjectRequest
    from src.application.prompt_engine import prompt_wrapper

    raw = "Cards.API — a new microservice 🚀\n\n\n\n📋 Architecture – layered pattern."
    formatted = OutputGuardrailService.format_chat_response(raw)
    assert "—" not in formatted
    assert "–" not in formatted
    assert "🚀" not in formatted
    assert "📋" not in formatted
    assert "\n\n\n" not in formatted
    assert "Cards.API: a new microservice" in formatted

    req = CreateProjectRequest(name="CardsProject")
    assert req.target_framework == "UNSPECIFIED"

    sup_prompt = prompt_wrapper.build_supervisor_system_prompt("Project: Cards")
    assert "Principal SDLC Engineering Lead" in sup_prompt
    assert "NEVER assume a tech stack" in sup_prompt
    assert "Confirmed Decisions Contract" in sup_prompt


def test_dotnet8_detection_and_clarification_respects_confirmed_project_framework():
    from unittest.mock import MagicMock
    from src.application.routing.intent_classifier import (
        detect_target_framework,
        is_clarification_required,
    )

    assert detect_target_framework("The techstack I want is .NET8, DB will be SQLite") == "DOTNET_CSHARP"
    assert detect_target_framework("Build in .net9 with EF Core") == "DOTNET_CSHARP"

    locked_proj = MagicMock(target_framework="DOTNET_CSHARP")
    assert is_clarification_required(locked_proj, None) is False

    unspec_proj = MagicMock(target_framework="UNSPECIFIED")
    unspec_proj.id = "00000000-0000-0000-0000-000000000000"
    unspec_proj.name = "FreshProj"
    assert is_clarification_required(unspec_proj, None) is True
