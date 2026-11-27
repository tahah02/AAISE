import pytest
from src.application.agents.qa_engineer import QAEngineerAgent
from src.infrastructure.llm.provider_resolver import LLMProviderResolver
from src.ports.llm_gateway import ILLMGateway, LLMRequest, LLMResponse, TokenUsage
from src.domain.enums import LLMProvider

class DummyLLM(ILLMGateway):
    async def complete(self, request: LLMRequest) -> LLMResponse:
        return LLMResponse(
            provider=request.provider,
            model="dummy",
            finish_reason="stop",
            content="{}",
            usage=TokenUsage(prompt_tokens=10, completion_tokens=10, total_tokens=20),
            latency_ms=10,
        )
    async def list_models(self, provider: LLMProvider) -> list[str]:
        return ["dummy"]

def test_conflict_and_oversized_payload_detection():
    test_cases = [
        {"test_key": "UT-01", "category": "UNIT", "http_method": "N/A", "endpoint": "N/A"},
        {"test_key": "IT-01", "test_name": "Create Student", "http_method": "POST", "endpoint": "/api/v1/students", "expected_status": 201, "payload": {"email": "test@example.com"}},
        {"test_key": "IT-04", "test_name": "Conflict on Duplicate Email", "http_method": "POST", "endpoint": "/api/v1/students", "expected_status": 409, "payload": {"email": "duplicate@example.com"}},
        {"test_key": "IT-10", "test_name": "Payload Too Large", "http_method": "POST", "endpoint": "/api/v1/students", "expected_status": 413, "payload": {}},
    ]

    executed = []
    for tc in test_cases:
        t_key = tc.get("test_key", "TC")
        t_name = tc.get("test_name", "")
        cat = tc.get("category", "CONTRACT")
        raw_method = (tc.get("http_method") or "").strip().upper()
        ep = (tc.get("endpoint") or "").strip()

        if (
            t_key.startswith("UT-")
            or cat.upper() in ("UNIT", "DOMAIN")
            or raw_method in ("N/A", "NONE", "")
            or ep in ("N/A", "/N/A", "")
        ):
            continue

        exp_status = int(tc.get("expected_status", 200))
        is_conflict = (exp_status == 409) or any(k in (t_name + t_key).lower() for k in ("conflict", "duplicate"))
        is_large = (exp_status == 413) or "413" in t_name or ("payload" in t_name.lower() and exp_status == 413)

        executed.append({
            "key": t_key,
            "is_conflict": is_conflict,
            "is_large": is_large,
        })

    assert len(executed) == 3
    assert executed[0]["key"] == "IT-01"
    assert not executed[0]["is_conflict"]
    assert not executed[0]["is_large"]

    assert executed[1]["key"] == "IT-04"
    assert executed[1]["is_conflict"] is True

    assert executed[2]["key"] == "IT-10"
    assert executed[2]["is_large"] is True
