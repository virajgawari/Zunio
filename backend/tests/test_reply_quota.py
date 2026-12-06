"""Reply-based pricing: tier limits, add-on packs, and the over-limit gate (zero LLM calls)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.core.orchestrator import process_inbound_message
from app.services.billing import (
    ADDON_PACK,
    TIER_REPLY_LIMITS,
    credit_addon_replies,
    current_month_key,
    normalize_tier,
    reply_limit_for,
)
from tests.test_critic import _FakeAsyncSession, _make_lead, _make_tenant, _QueuedLLMClient


def test_tier_limits_and_legacy_pro_maps_to_growth() -> None:
    assert TIER_REPLY_LIMITS == {"starter": 5000, "growth": 12000, "business": 30000}
    assert normalize_tier("pro") == "growth"
    assert normalize_tier("PRO") == "growth"
    assert normalize_tier("starter") == "starter"


def test_addon_adds_to_limit_only_in_credited_month() -> None:
    t = SimpleNamespace(plan_tier="starter", addon_replies=0, addon_month=None)
    assert reply_limit_for(t) == 5000
    credit_addon_replies(t, packs=2)
    assert t.addon_replies == 2 * ADDON_PACK["replies"]
    assert reply_limit_for(t) == 5000 + 2 * ADDON_PACK["replies"]
    credit_addon_replies(t)  # stacks within the same month
    assert t.addon_replies == 3 * ADDON_PACK["replies"]
    t.addon_month = "2000-01"  # expired
    assert reply_limit_for(t) == 5000
    assert current_month_key() != "2000-01"


@pytest.mark.asyncio
async def test_over_limit_returns_canned_owner_reply_with_zero_llm_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _over(*a: object, **k: object) -> int:
        return 10**6

    monkeypatch.setattr("app.core.rate_limit.count_ai_replies_this_month", _over)
    tenant = _make_tenant()
    lead = _make_lead(tenant.id)
    llm = _QueuedLLMClient([])

    async def _no_chunks(db, tenant_id, query):
        return []

    res = await process_inbound_message(
        _FakeAsyncSession(),  # type: ignore[arg-type]
        tenant=tenant,
        lead=lead,
        message_text="price?",
        llm_client=llm,  # type: ignore[arg-type]
        chunk_retriever=_no_chunks,
    )
    assert res.source_agent == "quota"
    assert tenant.owner_name in (res.reply_text or "")
    assert llm.calls == []
