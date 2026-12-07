"""Founder admin console API: costs, per-business drill-down, health, audit, controls.

All routes sit under /api/admin and are guarded by `require_founder_admin`.
Totals are computed in SQL; chat views and every action are written to admin_audit_log.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import Text, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import (
    ADMIN_RETURN_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    AuthClaims,
    create_access_token,
    require_founder_admin,
)
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import (
    AdminAuditLog,
    Appointment,
    KnowledgeChunk,
    Lead,
    LeadState,
    Message,
    PlanStatus,
    Tenant,
    UsageEvent,
)
from app.services.billing import (
    estimate_tenant_mrr_inr,
    estimate_tenant_mrr_usd,
    normalize_tier,
    usd_to_inr,
)

router = APIRouter(prefix="/api/admin", tags=["admin-console"])

_PLAN_TIERS = {"starter", "growth", "business", "pro"}


def _f(value: Any) -> float:
    return float(value or 0)


def _month_start() -> datetime:
    return datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _range(from_: datetime | None, to: datetime | None) -> tuple[datetime, datetime]:
    end = to or datetime.now(UTC)
    start = from_ or _month_start()
    return start, end


def _admin_email(admin: AuthClaims | None) -> str:
    return admin.email if admin else "founder-secret"


async def _audit(
    db: AsyncSession,
    admin: AuthClaims | None,
    action: str,
    tenant_id: uuid.UUID | None,
    details: dict[str, Any] | None = None,
) -> None:
    db.add(
        AdminAuditLog(
            admin_email=_admin_email(admin),
            action=action,
            tenant_id=tenant_id,
            details=details or {},
        )
    )


async def _get_tenant(db: AsyncSession, tenant_id: uuid.UUID) -> Tenant:
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Business not found.")
    return tenant


# ---------------------------------------------------------------- costs


class CostRow(BaseModel):
    key: str
    label: str | None = None
    cost_usd: float
    cost_inr: float = 0.0
    calls: int
    failures: int
    prompt_tokens: int
    completion_tokens: int


@router.get("/costs", response_model=list[CostRow])
async def get_costs(
    group_by: Literal["day", "provider", "model", "kind", "tenant"] = "day",
    tenant_id: uuid.UUID | None = None,
    from_: datetime | None = Query(default=None, alias="from"),
    to: datetime | None = None,
    db: AsyncSession = Depends(get_db),
    _admin: AuthClaims | None = Depends(require_founder_admin),
) -> list[CostRow]:
    start, end = _range(from_, to)
    cols = {
        "day": func.to_char(func.date_trunc("day", UsageEvent.created_at), "YYYY-MM-DD"),
        "provider": UsageEvent.provider,
        "model": func.coalesce(UsageEvent.model, "-"),
        "kind": UsageEvent.kind,
        "tenant": func.coalesce(cast(UsageEvent.tenant_id, Text), "unattributed"),
    }
    key = cols[group_by].label("k")
    stmt = select(
        key,
        func.coalesce(func.sum(UsageEvent.cost_usd), 0),
        func.count(),
        func.count().filter(UsageEvent.success.is_(False)),
        func.coalesce(func.sum(UsageEvent.prompt_tokens), 0),
        func.coalesce(func.sum(UsageEvent.completion_tokens), 0),
    ).where(UsageEvent.created_at >= start, UsageEvent.created_at <= end)
    if tenant_id is not None:
        stmt = stmt.where(UsageEvent.tenant_id == tenant_id)
    stmt = stmt.group_by(key).order_by(
        key if group_by == "day" else func.sum(UsageEvent.cost_usd).desc()
    )
    rows = (await db.execute(stmt)).all()

    tenant_names: dict[str, str] = {}
    if group_by == "tenant" and rows:
        valid_uuids: list[uuid.UUID] = []
        for r in rows:
            raw_key = str(r[0])
            if raw_key == "unattributed":
                continue
            try:
                valid_uuids.append(uuid.UUID(raw_key))
            except ValueError:
                pass
        if valid_uuids:
            name_rows = (
                await db.execute(
                    select(Tenant.id, Tenant.business_name).where(Tenant.id.in_(valid_uuids))
                )
            ).all()
            tenant_names = {str(tid): str(name) for tid, name in name_rows}

    out: list[CostRow] = []
    for r in rows:
        raw_key = str(r[0])
        cost_usd_val = round(_f(r[1]), 6)
        label: str | None = None
        if group_by == "tenant":
            label = "Unattributed" if raw_key == "unattributed" else tenant_names.get(raw_key)
        out.append(
            CostRow(
                key=raw_key,
                label=label,
                cost_usd=cost_usd_val,
                cost_inr=usd_to_inr(cost_usd_val, digits=4),
                calls=int(r[2]),
                failures=int(r[3]),
                prompt_tokens=int(r[4]),
                completion_tokens=int(r[5]),
            )
        )
    return out


# ---------------------------------------------------------------- tenants


class TenantSummary(BaseModel):
    id: uuid.UUID
    business_name: str
    owner_email: str
    plan_tier: str
    plan_status: str
    is_suspended: bool
    monthly_token_cap: int
    month_tokens: int
    month_cost_usd: float
    month_cost_inr: float = 0.0
    mrr_usd: float
    mrr_inr: float = 0.0
    margin_usd: float
    margin_inr: float = 0.0
    last_activity_at: datetime | None
    created_at: datetime | None


@router.get("/tenants", response_model=list[TenantSummary])
async def list_tenants(
    search: str | None = None,
    plan_status: PlanStatus | None = None,
    sort: Literal["created", "cost", "tokens", "activity"] = "created",
    limit: int = Query(default=100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    _admin: AuthClaims | None = Depends(require_founder_admin),
) -> list[TenantSummary]:
    ms = _month_start()
    usage = (
        select(
            UsageEvent.tenant_id.label("tid"),
            func.sum(UsageEvent.cost_usd).label("cost"),
            func.sum(UsageEvent.prompt_tokens + UsageEvent.completion_tokens).label("tokens"),
        )
        .where(UsageEvent.created_at >= ms, UsageEvent.tenant_id.is_not(None))
        .group_by(UsageEvent.tenant_id)
        .subquery()
    )
    activity = (
        select(Message.tenant_id.label("tid"), func.max(Message.created_at).label("last"))
        .group_by(Message.tenant_id)
        .subquery()
    )
    stmt = (
        select(Tenant, usage.c.cost, usage.c.tokens, activity.c.last)
        .outerjoin(usage, usage.c.tid == Tenant.id)
        .outerjoin(activity, activity.c.tid == Tenant.id)
    )
    if search:
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(Tenant.business_name.ilike(like), Tenant.owner_email.ilike(like)))
    if plan_status:
        stmt = stmt.where(Tenant.plan_status == plan_status)
    order = {
        "created": Tenant.created_at.desc(),
        "cost": func.coalesce(usage.c.cost, 0).desc(),
        "tokens": func.coalesce(usage.c.tokens, 0).desc(),
        "activity": activity.c.last.desc().nulls_last(),
    }[sort]
    rows = (await db.execute(stmt.order_by(order).limit(limit))).all()

    out: list[TenantSummary] = []
    for tenant, cost, tokens, last in rows:
        cost_usd_val = _f(cost)
        cost_inr_val = usd_to_inr(cost_usd_val, digits=4)
        mrr = estimate_tenant_mrr_usd(tenant)
        mrr_inr_val = estimate_tenant_mrr_inr(tenant)
        out.append(
            TenantSummary(
                id=tenant.id,
                business_name=tenant.business_name,
                owner_email=tenant.owner_email,
                plan_tier=tenant.plan_tier,
                plan_status=tenant.plan_status.value,
                is_suspended=bool(tenant.is_suspended),
                monthly_token_cap=tenant.monthly_token_cap,
                month_tokens=int(tokens or 0),
                month_cost_usd=round(cost_usd_val, 4),
                month_cost_inr=cost_inr_val,
                mrr_usd=mrr,
                mrr_inr=mrr_inr_val,
                margin_usd=round(mrr - cost_usd_val, 4),
                margin_inr=round(mrr_inr_val - cost_inr_val, 2),
                last_activity_at=last,
                created_at=tenant.created_at,
            )
        )
    return out


class TenantDetail(TenantSummary):
    owner_name: str
    business_category: str
    whatsapp_connected: bool
    gcal_connected: bool
    suspended_reason: str | None
    suspended_at: datetime | None
    trial_ends_at: datetime | None
    leads_by_state: dict[str, int]
    appointments_total: int
    knowledge_chunks: int
    token_cap_used_pct: float


@router.get("/tenants/{tenant_id}", response_model=TenantDetail)
async def get_tenant_detail(
    tenant_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _admin: AuthClaims | None = Depends(require_founder_admin),
) -> TenantDetail:
    tenant = await _get_tenant(db, tenant_id)
    ms = _month_start()
    cost, tokens = (
        await db.execute(
            select(
                func.coalesce(func.sum(UsageEvent.cost_usd), 0),
                func.coalesce(func.sum(UsageEvent.prompt_tokens + UsageEvent.completion_tokens), 0),
            ).where(UsageEvent.tenant_id == tenant_id, UsageEvent.created_at >= ms)
        )
    ).one()
    states = (
        await db.execute(
            select(Lead.state, func.count()).where(Lead.tenant_id == tenant_id).group_by(Lead.state)
        )
    ).all()
    appts = (
        await db.execute(select(func.count()).select_from(Appointment).where(Appointment.tenant_id == tenant_id))
    ).scalar_one()
    chunks = (
        await db.execute(
            select(func.count()).select_from(KnowledgeChunk).where(KnowledgeChunk.tenant_id == tenant_id)
        )
    ).scalar_one()
    last = (
        await db.execute(select(func.max(Message.created_at)).where(Message.tenant_id == tenant_id))
    ).scalar_one()
    cost_usd_val = _f(cost)
    cost_inr_val = usd_to_inr(cost_usd_val, digits=4)
    mrr = estimate_tenant_mrr_usd(tenant)
    mrr_inr_val = estimate_tenant_mrr_inr(tenant)
    cap = tenant.monthly_token_cap or 0
    return TenantDetail(
        id=tenant.id,
        business_name=tenant.business_name,
        owner_email=tenant.owner_email,
        plan_tier=tenant.plan_tier,
        plan_status=tenant.plan_status.value,
        is_suspended=bool(tenant.is_suspended),
        monthly_token_cap=cap,
        month_tokens=int(tokens),
        month_cost_usd=round(cost_usd_val, 4),
        month_cost_inr=cost_inr_val,
        mrr_usd=mrr,
        mrr_inr=mrr_inr_val,
        margin_usd=round(mrr - cost_usd_val, 4),
        margin_inr=round(mrr_inr_val - cost_inr_val, 2),
        last_activity_at=last,
        created_at=tenant.created_at,
        owner_name=tenant.owner_name,
        business_category=tenant.business_category,
        whatsapp_connected=bool(tenant.whatsapp_access_token and tenant.whatsapp_phone_id),
        gcal_connected=bool(tenant.gcal_access_token or tenant.gcal_refresh_token),
        suspended_reason=tenant.suspended_reason,
        suspended_at=tenant.suspended_at,
        trial_ends_at=tenant.trial_ends_at,
        leads_by_state={(s.value if hasattr(s, "value") else str(s)): int(n) for s, n in states},
        appointments_total=int(appts),
        knowledge_chunks=int(chunks),
        token_cap_used_pct=round(100 * int(tokens) / cap, 1) if cap else 0.0,
    )


# ---------------------------------------------------------------- customers & chats


class LeadRow(BaseModel):
    id: uuid.UUID
    customer_phone: str
    customer_name: str | None
    state: str
    message_count: int
    last_message_at: datetime | None


@router.get("/tenants/{tenant_id}/leads", response_model=list[LeadRow])
async def list_tenant_leads(
    tenant_id: uuid.UUID,
    state: LeadState | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    _admin: AuthClaims | None = Depends(require_founder_admin),
) -> list[LeadRow]:
    await _get_tenant(db, tenant_id)
    msgs = (
        select(
            Message.lead_id.label("lid"),
            func.count().label("n"),
            func.max(Message.created_at).label("last"),
        )
        .where(Message.tenant_id == tenant_id)
        .group_by(Message.lead_id)
        .subquery()
    )
    stmt = (
        select(Lead, msgs.c.n, msgs.c.last)
        .outerjoin(msgs, msgs.c.lid == Lead.id)
        .where(Lead.tenant_id == tenant_id)
    )
    if state:
        stmt = stmt.where(Lead.state == state)
    rows = (
        await db.execute(stmt.order_by(msgs.c.last.desc().nulls_last()).limit(limit).offset(offset))
    ).all()
    return [
        LeadRow(
            id=lead.id,
            customer_phone=lead.customer_phone,
            customer_name=lead.customer_name,
            state=lead.state.value,
            message_count=int(n or 0),
            last_message_at=last,
        )
        for lead, n, last in rows
    ]


class ChatMessage(BaseModel):
    id: uuid.UUID
    direction: str
    content: str
    agent_name: str | None
    created_at: datetime | None


@router.get("/tenants/{tenant_id}/leads/{lead_id}/messages", response_model=list[ChatMessage])
async def get_lead_chat(
    tenant_id: uuid.UUID,
    lead_id: uuid.UUID,
    limit: int = Query(default=200, ge=1, le=1000),
    db: AsyncSession = Depends(get_db),
    admin: AuthClaims | None = Depends(require_founder_admin),
) -> list[ChatMessage]:
    lead = await db.get(Lead, lead_id)
    if lead is None or lead.tenant_id != tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Customer not found.")
    rows = (
        await db.execute(
            select(Message)
            .where(Message.tenant_id == tenant_id, Message.lead_id == lead_id)
            .order_by(Message.created_at.asc())
            .limit(limit)
        )
    ).scalars().all()
    await _audit(db, admin, "view_chat", tenant_id, {"lead_id": str(lead_id)})
    await db.commit()
    return [
        ChatMessage(
            id=m.id,
            direction=m.direction.value,
            content=m.content,
            agent_name=m.agent_name,
            created_at=m.created_at,
        )
        for m in rows
    ]


# ---------------------------------------------------------------- health


class HealthResponse(BaseModel):
    llm_calls_24h: int
    llm_failures_24h: int
    failures_by_provider: dict[str, int]
    escalated_leads: int
    near_token_cap: list[dict[str, Any]]
    trials_ending_soon: list[dict[str, Any]]
    past_due: list[dict[str, Any]]
    whatsapp_not_connected: list[dict[str, Any]]


@router.get("/health", response_model=HealthResponse)
async def get_health(
    db: AsyncSession = Depends(get_db),
    _admin: AuthClaims | None = Depends(require_founder_admin),
) -> HealthResponse:
    now = datetime.now(UTC)
    since = now - timedelta(hours=24)
    calls, fails = (
        await db.execute(
            select(
                func.count(),
                func.count().filter(UsageEvent.success.is_(False)),
            ).where(UsageEvent.kind == "llm", UsageEvent.created_at >= since)
        )
    ).one()
    by_provider = (
        await db.execute(
            select(UsageEvent.provider, func.count())
            .where(
                UsageEvent.kind == "llm",
                UsageEvent.success.is_(False),
                UsageEvent.created_at >= since,
            )
            .group_by(UsageEvent.provider)
        )
    ).all()
    escalated = (
        await db.execute(
            select(func.count()).select_from(Lead).where(Lead.state == LeadState.ESCALATED)
        )
    ).scalar_one()

    tenants = (await db.execute(select(Tenant))).scalars().all()
    tokens = dict(
        (
            await db.execute(
                select(
                    UsageEvent.tenant_id,
                    func.sum(UsageEvent.prompt_tokens + UsageEvent.completion_tokens),
                )
                .where(UsageEvent.created_at >= _month_start(), UsageEvent.tenant_id.is_not(None))
                .group_by(UsageEvent.tenant_id)
            )
        ).all()
    )
    near, trials, past_due, no_wa = [], [], [], []
    for t in tenants:
        ref = {"id": str(t.id), "business_name": t.business_name}
        used = int(tokens.get(t.id) or 0)
        if t.monthly_token_cap and used >= 0.8 * t.monthly_token_cap:
            near.append({**ref, "used": used, "cap": t.monthly_token_cap})
        if (
            t.plan_status == PlanStatus.TRIAL
            and t.trial_ends_at
            and now <= t.trial_ends_at <= now + timedelta(days=3)
        ):
            trials.append({**ref, "trial_ends_at": t.trial_ends_at.isoformat()})
        if t.plan_status == PlanStatus.PAST_DUE:
            past_due.append(ref)
        if not (t.whatsapp_access_token and t.whatsapp_phone_id):
            no_wa.append(ref)
    return HealthResponse(
        llm_calls_24h=int(calls),
        llm_failures_24h=int(fails),
        failures_by_provider={str(p): int(n) for p, n in by_provider},
        escalated_leads=int(escalated),
        near_token_cap=near,
        trials_ending_soon=trials,
        past_due=past_due,
        whatsapp_not_connected=no_wa,
    )


# ---------------------------------------------------------------- audit


class AuditRow(BaseModel):
    id: uuid.UUID
    admin_email: str
    action: str
    tenant_id: uuid.UUID | None
    details: dict[str, Any]
    created_at: datetime | None


@router.get("/audit", response_model=list[AuditRow])
async def list_audit(
    tenant_id: uuid.UUID | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    _admin: AuthClaims | None = Depends(require_founder_admin),
) -> list[AuditRow]:
    stmt = select(AdminAuditLog).order_by(AdminAuditLog.created_at.desc()).limit(limit)
    if tenant_id:
        stmt = stmt.where(AdminAuditLog.tenant_id == tenant_id)
    rows = (await db.execute(stmt)).scalars().all()
    return [
        AuditRow(
            id=r.id,
            admin_email=r.admin_email,
            action=r.action,
            tenant_id=r.tenant_id,
            details=r.details or {},
            created_at=r.created_at,
        )
        for r in rows
    ]


# ---------------------------------------------------------------- actions


class SuspendRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class OkResponse(BaseModel):
    ok: bool = True


@router.post("/tenants/{tenant_id}/suspend", response_model=OkResponse)
async def suspend_tenant(
    tenant_id: uuid.UUID,
    body: SuspendRequest,
    db: AsyncSession = Depends(get_db),
    admin: AuthClaims | None = Depends(require_founder_admin),
) -> OkResponse:
    tenant = await _get_tenant(db, tenant_id)
    tenant.is_suspended = True
    tenant.suspended_reason = body.reason.strip()
    tenant.suspended_at = datetime.now(UTC)
    await _audit(db, admin, "suspend", tenant_id, {"reason": body.reason.strip()})
    await db.commit()
    return OkResponse()


@router.post("/tenants/{tenant_id}/reactivate", response_model=OkResponse)
async def reactivate_tenant(
    tenant_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    admin: AuthClaims | None = Depends(require_founder_admin),
) -> OkResponse:
    tenant = await _get_tenant(db, tenant_id)
    tenant.is_suspended = False
    tenant.suspended_reason = None
    tenant.suspended_at = None
    await _audit(db, admin, "reactivate", tenant_id)
    await db.commit()
    return OkResponse()


class PlanPatch(BaseModel):
    plan_tier: str | None = None
    plan_status: PlanStatus | None = None
    trial_ends_at: datetime | None = None
    monthly_token_cap: int | None = Field(default=None, ge=1000, le=1_000_000_000)
    grant_addon_packs: int | None = Field(default=None, ge=1, le=100)


@router.patch("/tenants/{tenant_id}/plan", response_model=OkResponse)
async def patch_tenant_plan(
    tenant_id: uuid.UUID,
    body: PlanPatch,
    db: AsyncSession = Depends(get_db),
    admin: AuthClaims | None = Depends(require_founder_admin),
) -> OkResponse:
    tenant = await _get_tenant(db, tenant_id)
    changes = body.model_dump(exclude_unset=True)
    if "plan_tier" in changes:
        tier = (changes["plan_tier"] or "").lower()
        if tier not in _PLAN_TIERS:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "plan_tier must be starter, growth or business.")
        changes["plan_tier"] = normalize_tier(tier)
    grant_packs = changes.pop("grant_addon_packs", None)
    if grant_packs:
        credit_addon_replies(tenant, grant_packs)
        changes["addon_replies"] = tenant.addon_replies
    before = {k: _jsonable(getattr(tenant, k)) for k in changes}
    for key, value in changes.items():
        if value is None and key != "trial_ends_at":
            continue
        setattr(tenant, key, value)
    await _audit(
        db, admin, "change_plan", tenant_id,
        {"before": before, "after": {k: _jsonable(v) for k, v in changes.items()}},
    )
    await db.commit()
    return OkResponse()


IMPERSONATION_MINUTES = 60


class ImpersonateResponse(BaseModel):
    ok: bool = True
    tenant_id: uuid.UUID
    expires_in: int


@router.post("/tenants/{tenant_id}/impersonate", response_model=ImpersonateResponse)
async def impersonate_tenant(
    tenant_id: uuid.UUID,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    admin: AuthClaims | None = Depends(require_founder_admin),
    settings: Settings = Depends(get_settings),
) -> ImpersonateResponse:
    """Swap the founder's session for a 1h vendor session on the tenant (audited)."""
    saved = request.cookies.get(SESSION_COOKIE_NAME, "")
    if admin is None or not saved:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Impersonation requires a signed-in admin session.",
        )
    tenant = await _get_tenant(db, tenant_id)
    token = create_access_token(
        tenant_id=tenant.id,
        email=tenant.owner_email,
        role="vendor",
        settings=settings,
        expires_minutes=IMPERSONATION_MINUTES,
        impersonated_by=admin.email,
    )
    response.set_cookie(
        key=ADMIN_RETURN_COOKIE_NAME,
        value=saved,
        httponly=True,
        secure=settings.app_env.strip().lower() == "production",
        samesite="lax",
        max_age=settings.jwt_expire_minutes * 60,
        path="/",
    )
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        secure=settings.app_env.strip().lower() == "production",
        samesite="lax",
        max_age=IMPERSONATION_MINUTES * 60,
        path="/",
    )
    await _audit(db, admin, "impersonate", tenant_id, {"minutes": IMPERSONATION_MINUTES})
    await db.commit()
    return ImpersonateResponse(tenant_id=tenant.id, expires_in=IMPERSONATION_MINUTES * 60)


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if hasattr(value, "value"):
        return value.value
    return value
