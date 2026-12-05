"""Tests for Task 5.3: Human-in-the-Loop Inbox Controls (Draft Approve, Owner Reply, Handback)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient

from app.core.auth import create_access_token
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import (
    AutomationMode,
    Lead,
    LeadState,
    Message,
    MessageDirection,
    PlanStatus,
    Tenant,
)
from app.main import create_app


class _FakeResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalar_one_or_none(self) -> Any:
        return self._items[0] if self._items else None

    def scalars(self) -> _FakeResult:
        return self

    def all(self) -> list[Any]:
        return list(self._items)


class _HitlDB:
    def __init__(
        self,
        tenants: list[Tenant],
        leads: list[Lead],
        messages: list[Message],
    ) -> None:
        self.tenants = list(tenants)
        self.leads = list(leads)
        self.messages = list(messages)

    def add(self, obj: object) -> None:
        if isinstance(obj, Message):
            if obj.id is None:
                obj.id = uuid.uuid4()
            self.messages.append(obj)

    async def commit(self) -> None:
        return None

    async def execute(self, stmt: Any) -> _FakeResult:
        sql = str(stmt)
        params = stmt.compile().params

        if "FROM tenants" in sql:
            tid = next((v for k, v in params.items() if k.startswith("id")), None)
            return _FakeResult([t for t in self.tenants if tid is None or t.id == tid])

        if "FROM leads" in sql:
            lid = next((v for k, v in params.items() if k.startswith("id")), None)
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            return _FakeResult(
                [
                    l
                    for l in self.leads
                    if (lid is None or l.id == lid) and (tid is None or l.tenant_id == tid)
                ]
            )

        if "FROM messages" in sql:
            mid = next((v for k, v in params.items() if k.startswith("id")), None)
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            lid = next((v for k, v in params.items() if "lead_id" in k), None)
            return _FakeResult(
                [
                    m
                    for m in self.messages
                    if (mid is None or m.id == mid)
                    and (tid is None or m.tenant_id == tid)
                    and (lid is None or m.lead_id == lid)
                ]
            )

        return _FakeResult([])


def _setup() -> tuple[TestClient, Tenant, Tenant, Lead, Message, str, str]:
    now = datetime.now(UTC)
    t1 = Tenant(
        id=uuid.uuid4(),
        business_name="SmileCare Dental",
        business_category="clinic",
        timezone="Asia/Kolkata",
        owner_name="Dr. Ananya",
        owner_email="ananya@smilecare.in",
        owner_whatsapp_phone="+919820012345",
        public_slug="smilecare-dental",
        automation_mode=AutomationMode.DRAFT,
        plan_status=PlanStatus.TRIAL,
        created_at=now,
    )
    t2 = Tenant(
        id=uuid.uuid4(),
        business_name="Other Clinic",
        business_category="clinic",
        timezone="Asia/Kolkata",
        owner_name="Dr. Other",
        owner_email="other@clinic.in",
        owner_whatsapp_phone="+919820099999",
        public_slug="other-clinic",
        automation_mode=AutomationMode.DRAFT,
        plan_status=PlanStatus.TRIAL,
        created_at=now,
    )
    lead = Lead(
        id=uuid.uuid4(),
        tenant_id=t1.id,
        customer_phone="+919900011111",
        customer_name="Priya",
        preferred_language="en",
        state=LeadState.ESCALATED,
        escalation_reason="Requested 50% discount",
        created_at=now,
    )
    draft_msg = Message(
        id=uuid.uuid4(),
        tenant_id=t1.id,
        lead_id=lead.id,
        direction=MessageDirection.DRAFT,
        content="Teeth scaling is Rs. 1,500.",
        agent_name="rag",
        critic_verdict="approved",
        created_at=now,
    )

    settings = Settings(auth_required=True, secret_key="hitl-test-secret-key")
    db = _HitlDB([t1, t2], [lead], [draft_msg])
    app = create_app()

    async def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings
    client = TestClient(app)

    tok1 = create_access_token(tenant_id=t1.id, email=t1.owner_email, settings=settings)
    tok2 = create_access_token(tenant_id=t2.id, email=t2.owner_email, settings=settings)
    return client, t1, t2, lead, draft_msg, tok1, tok2


def test_approve_draft_with_optional_edit_and_rbac() -> None:
    client, t1, _t2, lead, draft_msg, tok1, tok2 = _setup()

    # Cross-tenant owner cannot approve t1's draft -> 403
    idor = client.post(
        f"/api/dashboard/{t1.id}/leads/{lead.id}/drafts/{draft_msg.id}/approve",
        headers={"Authorization": f"Bearer {tok2}"},
    )
    assert idor.status_code == 403

    # Owner approves and edits the draft -> becomes OUTBOUND
    res = client.post(
        f"/api/dashboard/{t1.id}/leads/{lead.id}/drafts/{draft_msg.id}/approve",
        json={"edited_content": "Teeth scaling & polishing is Rs. 1,500 (30 mins)."},
        headers={"Authorization": f"Bearer {tok1}"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["direction"] == "outbound"
    assert body["content"] == "Teeth scaling & polishing is Rs. 1,500 (30 mins)."
    assert draft_msg.direction == MessageDirection.OUTBOUND

    # Re-approving an already OUTBOUND message -> 400
    again = client.post(
        f"/api/dashboard/{t1.id}/leads/{lead.id}/drafts/{draft_msg.id}/approve",
        headers={"Authorization": f"Bearer {tok1}"},
    )
    assert again.status_code == 400


def test_owner_reply_and_escalation_handback_via_state_machine() -> None:
    client, t1, _t2, lead, _draft_msg, tok1, _tok2 = _setup()

    # Reply WITHOUT hand_back_to_ai -> lead stays ESCALATED
    r1 = client.post(
        f"/api/dashboard/{t1.id}/leads/{lead.id}/reply",
        json={"content": "Hi Priya, Dr. Ananya here — we can offer a free consultation.", "hand_back_to_ai": False},
        headers={"Authorization": f"Bearer {tok1}"},
    )
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["message"]["direction"] == "outbound"
    assert b1["message"]["agent_name"] == "owner"
    assert b1["lead_state"] == "ESCALATED"
    assert b1["escalation_reason"] == "Requested 50% discount"

    # Reply WITH hand_back_to_ai=True -> transitions ESCALATED -> QUALIFYING and clears reason
    r2 = client.post(
        f"/api/dashboard/{t1.id}/leads/{lead.id}/reply",
        json={"content": "All set! Our assistant can now help you pick a slot.", "hand_back_to_ai": True},
        headers={"Authorization": f"Bearer {tok1}"},
    )
    assert r2.status_code == 200
    b2 = r2.json()
    assert b2["lead_state"] == "QUALIFYING"
    assert b2["escalation_reason"] is None
    assert lead.state == LeadState.QUALIFYING
