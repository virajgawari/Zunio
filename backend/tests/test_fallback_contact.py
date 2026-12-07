"""Tests for unlimited founder test account and fallback contact / non-stopping chat."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.agents.schemas import (
    CriticOutput,
    RagOutput,
    RetrievedChunk,
    RouterOutput,
)
from app.api.onboarding import ProfileUpdateRequest, update_tenant_profile
from app.core.auth import AuthClaims
from app.core.models import AutomationMode, Lead, LeadState, PlanStatus, Tenant
from app.core.orchestrator import process_inbound_message
from app.core.rate_limit import check_monthly_token_cap, reply_allowance_ok
from app.services.billing import (
    FOUNDER_UNLIMITED_SUBSCRIPTION_ID,
    UNLIMITED_CRAWL_PAGE_LIMIT,
    UNLIMITED_KNOWLEDGE_CHUNK_LIMIT,
    UNLIMITED_REPLY_LIMIT,
    crawl_page_limit_for,
    estimate_tenant_mrr_inr,
    estimate_tenant_mrr_usd,
    is_unlimited_account,
    knowledge_chunk_limit_for,
    reply_limit_for,
    tenant_has_feature,
)
from app.services.llm_client import LLMResult


def _make_tenant(**overrides) -> Tenant:
    defaults = dict(
        id=uuid.uuid4(),
        business_name="Glow Dental",
        business_category="clinic",
        timezone="Asia/Kolkata",
        owner_name="Dr. Asha",
        owner_email="asha@glowdental.in",
        owner_whatsapp_phone="+919876543210",
        public_slug="glow-dental",
        role="vendor",
        monthly_token_cap=500000,
        working_hours={},
        service_intake_rules=[],
        service_catalog=[],
        capacity=1,
        automation_mode=AutomationMode.AUTOPILOT,
        plan_tier="starter",
        plan_status=PlanStatus.ACTIVE,
        escalation_contact_name=None,
        escalation_contact_phone=None,
        escalation_contact_email=None,
        continue_chat_on_no_context=True,
    )
    defaults.update(overrides)
    return Tenant(**defaults)


def _make_lead(tenant_id: uuid.UUID, state: LeadState = LeadState.NEW) -> Lead:
    return Lead(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        customer_phone="+919000000001",
        preferred_language="en",
        state=state,
        proposed_slots=[],
        chaser_step=0,
        offtopic_count=0,
    )


def _fake_db() -> AsyncMock:
    db = AsyncMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    return db


class _QueuedLLM:
    def __init__(self, responses: list[object]) -> None:
        self._responses = list(responses)

    async def generate_structured(self, *, response_schema, **kwargs) -> LLMResult:
        if not self._responses:
            raise AssertionError("No queued LLM responses left")
        item = self._responses.pop(0)
        return LLMResult(
            data=item,
            provider="mock",
            model="mock-model",
            token_usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        )


def test_unlimited_founder_account_has_no_caps_and_zero_mrr() -> None:
    tenant = _make_tenant(
        plan_tier="starter",
        plan_status=PlanStatus.ACTIVE,
        billing_subscription_id=FOUNDER_UNLIMITED_SUBSCRIPTION_ID,
        monthly_token_cap=0,
    )
    assert is_unlimited_account(tenant) is True
    assert tenant_has_feature(tenant, "owner_reports") is True
    assert crawl_page_limit_for(tenant) == UNLIMITED_CRAWL_PAGE_LIMIT
    assert knowledge_chunk_limit_for(tenant) == UNLIMITED_KNOWLEDGE_CHUNK_LIMIT
    assert reply_limit_for(tenant) == UNLIMITED_REPLY_LIMIT
    assert estimate_tenant_mrr_usd(tenant) == 0.0
    assert estimate_tenant_mrr_inr(tenant) == 0.0


@pytest.mark.asyncio
async def test_unlimited_founder_account_and_zero_token_cap_bypass_limits() -> None:
    db = AsyncMock()
    unlimited = _make_tenant(
        billing_subscription_id=FOUNDER_UNLIMITED_SUBSCRIPTION_ID,
        monthly_token_cap=0,
    )
    assert await reply_allowance_ok(db, unlimited) is True
    within, used, cap = await check_monthly_token_cap(db, tenant=unlimited)
    assert (within, used, cap) == (True, 0, 0)
    db.execute.assert_not_called()

    normal_zero_cap = _make_tenant(billing_subscription_id=None, monthly_token_cap=0)
    within2, used2, cap2 = await check_monthly_token_cap(db, tenant=normal_zero_cap)
    assert (within2, used2, cap2) == (True, 0, 0)


@pytest.mark.asyncio
async def test_no_context_keeps_chat_open_shares_custom_contact_and_allows_followup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.core.orchestrator.reply_allowance_ok", AsyncMock(return_value=True))
    tenant = _make_tenant(
        escalation_contact_name="Front Desk Priya",
        escalation_contact_phone="+919111122222",
        escalation_contact_email="desk@glowdental.in",
        continue_chat_on_no_context=True,
    )
    lead = _make_lead(tenant.id, state=LeadState.NEW)
    db = _fake_db()
    escalation_hook = AsyncMock()

    chunk_id = uuid.uuid4()
    cleaning_chunk = RetrievedChunk(
        chunk_id=chunk_id,
        source_label="Rate Card",
        content="Teeth cleaning costs Rs. 1500.",
        similarity=0.92,
    )

    async def fake_chunks(_db, _tid, query: str):
        if "cleaning" in query.lower():
            return [cleaning_chunk]
        return []

    async def fake_products(_db, _tid, _query):
        return []

    llm = _QueuedLLM(
        [
            RouterOutput(
                detected_language="en",
                intent="faq_pricing",
                sentiment="neutral",
                target_agent="2_rag",
                engagement_quality="genuine",
            ),
            # Second turn: customer asks a question we DO have context for
            RouterOutput(
                detected_language="en",
                intent="faq_pricing",
                sentiment="neutral",
                target_agent="2_rag",
                engagement_quality="genuine",
            ),
            RagOutput(
                draft_reply="Teeth cleaning is Rs. 1500.",
                cited_chunk_ids=[chunk_id],
                has_sufficient_context=True,
                suggested_next_state="QUALIFYING",
            ),
            CriticOutput(approved=True, reason="Grounded."),
        ]
    )

    first = await process_inbound_message(
        db,
        tenant=tenant,
        lead=lead,
        message_text="Do you do porcelain veneers?",
        llm_client=llm,  # type: ignore[arg-type]
        chunk_retriever=fake_chunks,
        product_retriever=fake_products,
        escalation_hook=escalation_hook,
    )

    assert first.status == "replied"
    assert first.lead_state == LeadState.QUALIFYING
    assert lead.state == LeadState.QUALIFYING
    assert "Front Desk Priya" in (first.reply_text or "")
    assert "+919111122222" in (first.reply_text or "")
    assert "desk@glowdental.in" in (first.reply_text or "")
    assert "other questions" in (first.reply_text or "").lower()
    escalation_hook.assert_not_awaited()

    second = await process_inbound_message(
        db,
        tenant=tenant,
        lead=lead,
        message_text="How much is teeth cleaning?",
        llm_client=llm,  # type: ignore[arg-type]
        chunk_retriever=fake_chunks,
        product_retriever=fake_products,
        escalation_hook=escalation_hook,
    )

    assert second.status == "replied"
    assert "1500" in (second.reply_text or "")


@pytest.mark.asyncio
async def test_no_context_escalates_and_pauses_when_continue_flag_is_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.core.orchestrator.reply_allowance_ok", AsyncMock(return_value=True))
    tenant = _make_tenant(continue_chat_on_no_context=False)
    lead = _make_lead(tenant.id, state=LeadState.NEW)
    db = _fake_db()
    escalation_hook = AsyncMock()

    async def fake_chunks(_db, _tid, _query):
        return []

    async def fake_products(_db, _tid, _query):
        return []

    llm = _QueuedLLM(
        [
            RouterOutput(
                detected_language="en",
                intent="faq_pricing",
                sentiment="neutral",
                target_agent="2_rag",
                engagement_quality="genuine",
            ),
        ]
    )

    res = await process_inbound_message(
        db,
        tenant=tenant,
        lead=lead,
        message_text="Do you do veneers?",
        llm_client=llm,  # type: ignore[arg-type]
        chunk_retriever=fake_chunks,
        product_retriever=fake_products,
        escalation_hook=escalation_hook,
    )

    assert res.status == "escalated"
    assert res.lead_state == LeadState.ESCALATED
    assert lead.state == LeadState.ESCALATED
    escalation_hook.assert_awaited_once()

    follow_up = await process_inbound_message(
        db,
        tenant=tenant,
        lead=lead,
        message_text="How much is teeth cleaning?",
        llm_client=llm,  # type: ignore[arg-type]
        chunk_retriever=fake_chunks,
        product_retriever=fake_products,
        escalation_hook=escalation_hook,
    )
    assert follow_up.status == "skipped_paused"


@pytest.mark.asyncio
async def test_update_tenant_profile_persists_fallback_contact_fields() -> None:
    tenant = _make_tenant()
    db = _fake_db()
    res = MagicMock()
    res.scalar_one_or_none.return_value = tenant
    db.execute.return_value = res

    claims = AuthClaims(
        sub=str(tenant.id),
        tenant_id=tenant.id,
        email=tenant.owner_email,
        role="vendor",
        iat=1,
        exp=9999999999,
    )
    payload = ProfileUpdateRequest(
        escalation_contact_name="  Reception Desk  ",
        escalation_contact_phone=" +919800011122 ",
        escalation_contact_email=" frontdesk@glowdental.in ",
        continue_chat_on_no_context=False,
    )

    out = await update_tenant_profile(
        tenant_id=tenant.id,
        payload=payload,
        db=db,
        _auth=claims,
        geocode_fn=AsyncMock(return_value=None),
    )

    assert out.tenant.escalation_contact_name == "Reception Desk"
    assert out.tenant.escalation_contact_phone == "+919800011122"
    assert out.tenant.escalation_contact_email == "frontdesk@glowdental.in"
    assert out.tenant.continue_chat_on_no_context is False
    assert out.tenant.monthly_token_cap == 500000
