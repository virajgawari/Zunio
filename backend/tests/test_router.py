"""Tests for Task 1.2: Agent 1 (Intake & Language Router) & Multi-Provider Fallback."""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.agents.router_agent import enforce_router_hard_rules, run_router_agent
from app.agents.schemas import RouterInput, RouterOutput
from app.core.config import Settings
from app.services.llm_client import (
    AllProvidersFailedError,
    LLMProviderError,
    LLMResult,
    MultiProviderLLMClient,
)


def _sample_input(message: str, state: str = "NEW") -> RouterInput:
    return RouterInput(
        tenant_id=uuid.uuid4(),
        lead_id=uuid.uuid4(),
        current_state=state,  # type: ignore[arg-type]
        business_name="Smile Dental Clinic",
        message_text=message,
        recent_history=[],
    )


def test_hard_rules_force_escalation_on_discount_even_if_llm_misroutes() -> None:
    raw = RouterOutput(
        detected_language="en",
        intent="discount_request",
        sentiment="neutral",
        requires_escalation=False,
        escalation_reason=None,
        extracted_service="Root Canal",
        extracted_date_time_text=None,
        target_agent="2_rag",  # LLM mistake
    )
    enforced = enforce_router_hard_rules(raw)
    assert enforced.requires_escalation is True
    assert enforced.target_agent == "escalate"
    assert enforced.escalation_reason is not None


def test_hard_rules_force_escalation_on_angry_sentiment() -> None:
    raw = RouterOutput(
        detected_language="hinglish",
        intent="faq_pricing",
        sentiment="angry",
        requires_escalation=False,
        escalation_reason=None,
        target_agent="2_rag",
    )
    enforced = enforce_router_hard_rules(raw)
    assert enforced.requires_escalation is True
    assert enforced.target_agent == "escalate"


def test_hard_rules_force_escalation_on_human_request() -> None:
    raw = RouterOutput(
        detected_language="mr",
        intent="human_request",
        sentiment="neutral",
        requires_escalation=False,
        target_agent="2_rag",
    )
    enforced = enforce_router_hard_rules(raw)
    assert enforced.requires_escalation is True
    assert enforced.target_agent == "escalate"


@pytest.mark.asyncio
async def test_router_routes_faq_pricing_to_rag() -> None:
    mock_client = AsyncMock(spec=MultiProviderLLMClient)
    mock_client.generate_structured.return_value = LLMResult(
        data=RouterOutput(
            detected_language="hinglish",
            intent="faq_pricing",
            sentiment="neutral",
            requires_escalation=False,
            extracted_service="Root Canal",
            target_agent="2_rag",
        ),
        provider="gemini",
        model="gemini-3.5-flash-lite",
        token_usage={"total_tokens": 90},
    )

    result = await run_router_agent(
        _sample_input("Root canal ka kitna charge hai?"), llm_client=mock_client
    )
    assert result.data.detected_language == "hinglish"
    assert result.data.target_agent == "2_rag"
    assert result.data.requires_escalation is False
    assert result.provider == "gemini"


@pytest.mark.asyncio
async def test_router_routes_booking_request_to_booking_agent() -> None:
    mock_client = AsyncMock(spec=MultiProviderLLMClient)
    mock_client.generate_structured.return_value = LLMResult(
        data=RouterOutput(
            detected_language="en",
            intent="booking_request",
            sentiment="positive",
            requires_escalation=False,
            extracted_service="Teeth Whitening",
            extracted_date_time_text="tomorrow 4pm",
            target_agent="3_booking",
        ),
        provider="groq",
        model="llama-3.1-8b-instant",
        token_usage={"total_tokens": 110},
    )

    result = await run_router_agent(
        _sample_input("Book teeth whitening for tomorrow 4pm"), llm_client=mock_client
    )
    assert result.data.target_agent == "3_booking"
    assert result.data.extracted_date_time_text == "tomorrow 4pm"


@pytest.mark.asyncio
async def test_llm_client_falls_back_from_gemini_to_groq_on_rate_limit() -> None:
    settings = Settings(
        llm_fallback_order="gemini,groq,openrouter",
        gemini_api_key="fake-gemini-key",
        groq_api_key="fake-groq-key",
        openrouter_api_key="fake-or-key",
    )
    client = MultiProviderLLMClient(settings=settings)

    expected_output = RouterOutput(
        detected_language="hi",
        intent="faq_pricing",
        sentiment="neutral",
        requires_escalation=False,
        target_agent="2_rag",
    )

    async def fake_invoke(**kwargs: object) -> LLMResult[RouterOutput]:
        provider = kwargs["provider"]
        if provider == "gemini":
            raise LLMProviderError("gemini", "429 RESOURCE_EXHAUSTED")
        if provider == "groq":
            return LLMResult(
                data=expected_output,
                provider="groq",
                model="llama-3.1-8b-instant",
                token_usage={"total_tokens": 75},
            )
        raise AssertionError("Should not reach openrouter when groq succeeds")

    client._invoke_provider = fake_invoke  # type: ignore[method-assign]

    res = await client.generate_structured(
        tier="fast",
        system_prompt="test",
        user_prompt="test",
        response_schema=RouterOutput,
    )
    assert res.provider == "groq"
    assert res.data.detected_language == "hi"


@pytest.mark.asyncio
async def test_llm_client_falls_back_to_openrouter_when_gemini_and_groq_fail() -> None:
    settings = Settings(
        llm_fallback_order="gemini,groq,openrouter",
        gemini_api_key="fake-gemini-key",
        groq_api_key="fake-groq-key",
        openrouter_api_key="fake-or-key",
    )
    client = MultiProviderLLMClient(settings=settings)

    expected_output = RouterOutput(
        detected_language="mr",
        intent="booking_request",
        sentiment="positive",
        requires_escalation=False,
        target_agent="3_booking",
    )

    async def fake_invoke(**kwargs: object) -> LLMResult[RouterOutput]:
        provider = kwargs["provider"]
        if provider in ("gemini", "groq"):
            raise LLMProviderError(str(provider), "429 rate limit exceeded")
        return LLMResult(
            data=expected_output,
            provider="openrouter",
            model="google/gemma-3-27b-it:free",
            token_usage={"total_tokens": 88},
        )

    client._invoke_provider = fake_invoke  # type: ignore[method-assign]

    res = await client.generate_structured(
        tier="fast",
        system_prompt="test",
        user_prompt="test",
        response_schema=RouterOutput,
    )
    assert res.provider == "openrouter"
    assert res.data.target_agent == "3_booking"


@pytest.mark.asyncio
async def test_llm_client_raises_when_all_providers_fail() -> None:
    settings = Settings(llm_fallback_order="gemini,groq,openrouter")
    client = MultiProviderLLMClient(settings=settings)

    async def always_fail(**kwargs: object) -> LLMResult[RouterOutput]:
        raise LLMProviderError(str(kwargs["provider"]), "rate limit")

    client._invoke_provider = always_fail  # type: ignore[method-assign]

    with pytest.raises(AllProvidersFailedError):
        await client.generate_structured(
            tier="fast",
            system_prompt="test",
            user_prompt="test",
            response_schema=RouterOutput,
        )


def test_hard_rules_force_genuine_on_business_intent_despite_chitchat_label() -> None:
    raw = RouterOutput(
        detected_language="en",
        intent="faq_pricing",
        sentiment="neutral",
        extracted_service="Scaling",
        target_agent="2_rag",
        engagement_quality="chitchat",
    )
    assert enforce_router_hard_rules(raw).engagement_quality == "genuine"


def test_hard_rules_keep_chitchat_for_out_of_scope() -> None:
    raw = RouterOutput(
        detected_language="en",
        intent="out_of_scope",
        sentiment="positive",
        target_agent="2_rag",
        engagement_quality="chitchat",
    )
    assert enforce_router_hard_rules(raw).engagement_quality == "chitchat"


def test_booking_disabled_routes_booking_request_to_rag() -> None:
    raw = RouterOutput(
        detected_language="en",
        intent="booking_request",
        sentiment="neutral",
        requires_escalation=False,
        escalation_reason=None,
        extracted_service=None,
        extracted_date_time_text=None,
        target_agent="3_booking",
    )
    assert enforce_router_hard_rules(raw, booking_enabled=True).target_agent == "3_booking"
    off = enforce_router_hard_rules(raw, booking_enabled=False)
    assert off.target_agent == "2_rag"
    assert off.intent == "faq_pricing"


@pytest.mark.asyncio
async def test_groq_fallback_passes_max_tokens_and_recovers_from_retired_model() -> None:
    settings = Settings(
        llm_fallback_order="groq",
        groq_api_key="fake-groq-key",
        groq_fast_model="llama-3.1-8b-instant",
        groq_max_tokens=768,
    )
    client = MultiProviderLLMClient(settings=settings)
    calls: list[tuple[str, int]] = []
    expected = RouterOutput(
        detected_language="en",
        intent="faq_pricing",
        sentiment="neutral",
        target_agent="2_rag",
    )

    async def fake_compat(**kwargs: object) -> LLMResult[RouterOutput]:
        model = str(kwargs["model"])
        max_tokens = int(kwargs["max_tokens"])  # type: ignore[arg-type]
        calls.append((model, max_tokens))
        if model == "llama-3.1-8b-instant":
            raise LLMProviderError("groq", "HTTP 404: model_not_found")
        return LLMResult(data=expected, provider="groq", model=model, token_usage={})

    client._call_openai_compat = fake_compat  # type: ignore[method-assign]

    res = await client._invoke_provider(
        provider="groq",
        tier="fast",
        system_prompt="sys",
        user_prompt="usr",
        response_schema=RouterOutput,
        temperature=0.0,
    )
    assert res.model == "openai/gpt-oss-20b"
    assert calls == [("llama-3.1-8b-instant", 768), ("openai/gpt-oss-20b", 768)]


@pytest.mark.asyncio
async def test_openrouter_fallback_recovers_from_retired_free_slug() -> None:
    settings = Settings(
        llm_fallback_order="openrouter",
        openrouter_api_key="fake-or-key",
        openrouter_fast_model="google/gemma-3-27b-it:free",
        openrouter_max_tokens=1024,
    )
    client = MultiProviderLLMClient(settings=settings)
    calls: list[tuple[str, int]] = []
    expected = RouterOutput(
        detected_language="en",
        intent="faq_pricing",
        sentiment="neutral",
        target_agent="2_rag",
    )

    async def fake_compat(**kwargs: object) -> LLMResult[RouterOutput]:
        model = str(kwargs["model"])
        max_tokens = int(kwargs["max_tokens"])  # type: ignore[arg-type]
        calls.append((model, max_tokens))
        if model == "google/gemma-3-27b-it:free":
            raise LLMProviderError("openrouter", "HTTP 404: unavailable for free")
        return LLMResult(data=expected, provider="openrouter", model=model, token_usage={})

    client._call_openai_compat = fake_compat  # type: ignore[method-assign]

    res = await client._invoke_provider(
        provider="openrouter",
        tier="fast",
        system_prompt="sys",
        user_prompt="usr",
        response_schema=RouterOutput,
        temperature=0.0,
    )
    assert res.model == "openrouter/free"
    assert calls == [("google/gemma-3-27b-it:free", 1024), ("openrouter/free", 1024)]


@pytest.mark.asyncio
async def test_groq_auth_error_does_not_retry_other_models() -> None:
    settings = Settings(
        llm_fallback_order="groq",
        groq_api_key="bad-key",
        groq_fast_model="llama-3.1-8b-instant",
    )
    client = MultiProviderLLMClient(settings=settings)
    calls: list[str] = []

    async def fake_compat(**kwargs: object) -> LLMResult[RouterOutput]:
        calls.append(str(kwargs["model"]))
        raise LLMProviderError("groq", "HTTP 401: Invalid API Key", retryable=False)

    client._call_openai_compat = fake_compat  # type: ignore[method-assign]

    with pytest.raises(LLMProviderError, match="HTTP 401"):
        await client._invoke_provider(
            provider="groq",
            tier="fast",
            system_prompt="sys",
            user_prompt="usr",
            response_schema=RouterOutput,
            temperature=0.0,
        )
    assert calls == ["llama-3.1-8b-instant"]


@pytest.mark.asyncio
async def test_call_openai_compat_includes_max_tokens_in_payload() -> None:
    settings = Settings(groq_api_key="fake-groq-key")
    client = MultiProviderLLMClient(settings=settings)
    expected_json = RouterOutput(
        detected_language="en",
        intent="faq_pricing",
        sentiment="neutral",
        target_agent="2_rag",
    ).model_dump_json()

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "choices": [{"message": {"content": expected_json}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
    }
    mock_http = MagicMock()
    mock_http.post = AsyncMock(return_value=mock_resp)

    with patch("app.services.llm_client._shared_http", return_value=mock_http):
        res = await client._call_openai_compat(
            provider="groq",
            api_key="fake-groq-key",
            base_url="https://api.groq.com/openai/v1",
            model="openai/gpt-oss-20b",
            max_tokens=768,
            system_prompt="sys",
            user_prompt="usr",
            response_schema=RouterOutput,
            temperature=0.0,
        )

    assert res.provider == "groq"
    sent_payload = mock_http.post.call_args.kwargs["json"]
    assert sent_payload["max_tokens"] == 768
    assert sent_payload["model"] == "openai/gpt-oss-20b"
