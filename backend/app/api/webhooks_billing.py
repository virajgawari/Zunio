"""Razorpay Subscriptions & Dodo Payments Webhook + Plan Selection endpoints (Task 4.2)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import PlanStatus, Tenant
from app.services.billing import (
    PLAN_CATALOG,
    apply_billing_event,
    verify_dodo_signature,
    verify_razorpay_signature,
)

router = APIRouter(tags=["billing"])


class SelectPlanRequest(BaseModel):
    provider: Literal["razorpay", "dodo"]
    plan_tier: Literal["starter", "pro"]


class SelectPlanResponse(BaseModel):
    tenant_id: uuid.UUID
    billing_provider: str
    plan_tier: str
    plan_status: PlanStatus
    trial_ends_at: datetime | None = None
    checkout_hint: str


@router.get("/api/billing/plans")
async def get_billing_plans() -> dict[str, Any]:
    return {"plans": PLAN_CATALOG}


@router.post("/api/billing/tenants/{tenant_id}/select-plan", response_model=SelectPlanResponse)
async def select_tenant_plan(
    tenant_id: uuid.UUID,
    payload: SelectPlanRequest,
    db: AsyncSession = Depends(get_db),
) -> SelectPlanResponse:
    res = await db.execute(select(Tenant).where(Tenant.id == tenant_id))
    tenant = res.scalar_one_or_none()
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")

    tenant.billing_provider = payload.provider
    tenant.plan_tier = payload.plan_tier
    if tenant.plan_status != PlanStatus.ACTIVE:
        tenant.plan_status = PlanStatus.TRIAL
        tenant.trial_ends_at = datetime.now(UTC) + timedelta(days=7)

    await db.commit()

    hint = (
        "Razorpay ₹1 UPI AutoPay mandate ready (7-day trial -> ₹999/₹2,499/mo)."
        if payload.provider == "razorpay"
        else "Dodo Payments Global MoR subscription ready (7-day trial -> $39/$89/mo)."
    )
    return SelectPlanResponse(
        tenant_id=tenant.id,
        billing_provider=tenant.billing_provider,
        plan_tier=tenant.plan_tier,
        plan_status=tenant.plan_status,
        trial_ends_at=tenant.trial_ends_at,
        checkout_hint=hint,
    )


@router.post("/api/webhooks/razorpay")
async def razorpay_webhook(
    request: Request,
    x_razorpay_signature: str | None = Header(default=None, alias="X-Razorpay-Signature"),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    raw_body = await request.body()
    if not verify_razorpay_signature(raw_body, x_razorpay_signature, settings.razorpay_webhook_secret):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid X-Razorpay-Signature.",
        )

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed JSON payload.",
        ) from exc

    event_type = str(payload.get("event") or "")
    sub_entity = (
        ((payload.get("payload") or {}).get("subscription") or {}).get("entity") or {}
    )
    notes = sub_entity.get("notes") or {}

    result = await apply_billing_event(
        db,
        provider="razorpay",
        event_type=event_type,
        tenant_id_str=notes.get("tenant_id"),
        subscription_id=sub_entity.get("id"),
        customer_id=sub_entity.get("customer_id"),
        plan_tier=notes.get("plan_tier"),
    )
    return {
        "status": "processed" if result.matched else "ignored",
        "provider": result.provider,
        "event": result.event_type,
        "tenant_id": str(result.tenant_id) if result.tenant_id else None,
        "plan_status": result.new_status.value if result.new_status else None,
        "billing_active": result.billing_active,
    }


@router.post("/api/webhooks/dodo")
async def dodo_webhook(
    request: Request,
    webhook_signature: str | None = Header(default=None, alias="webhook-signature"),
    x_dodo_signature: str | None = Header(default=None, alias="X-Dodo-Signature"),
    webhook_id: str | None = Header(default=None, alias="webhook-id"),
    webhook_timestamp: str | None = Header(default=None, alias="webhook-timestamp"),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    raw_body = await request.body()
    signature = webhook_signature or x_dodo_signature
    if not verify_dodo_signature(
        raw_body,
        signature,
        settings.dodo_webhook_secret,
        webhook_id=webhook_id,
        webhook_timestamp=webhook_timestamp,
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid Dodo webhook signature.",
        )

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed JSON payload.",
        ) from exc

    event_type = str(payload.get("type") or payload.get("event") or "")
    data = payload.get("data") or {}
    metadata = data.get("metadata") or {}

    result = await apply_billing_event(
        db,
        provider="dodo",
        event_type=event_type,
        tenant_id_str=metadata.get("tenant_id"),
        subscription_id=data.get("subscription_id") or data.get("id"),
        customer_id=(data.get("customer") or {}).get("customer_id") or data.get("customer_id"),
        plan_tier=metadata.get("plan_tier"),
    )
    return {
        "status": "processed" if result.matched else "ignored",
        "provider": result.provider,
        "event": result.event_type,
        "tenant_id": str(result.tenant_id) if result.tenant_id else None,
        "plan_status": result.new_status.value if result.new_status else None,
        "billing_active": result.billing_active,
    }
