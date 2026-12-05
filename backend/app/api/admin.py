"""Founder Internal Admin Table API endpoint (Task 4.4)."""

from __future__ import annotations

import base64
import hmac
import html
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, HTTPException, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthClaims, require_founder_admin
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import AutomationMode, Message, PlanStatus, Tenant
from app.services.billing import estimate_tenant_mrr_inr, estimate_tenant_mrr_usd

router = APIRouter(prefix="/api/admin", tags=["admin"])
internal_router = APIRouter(prefix="/internal", tags=["internal-console"])

# Blended Gemini Flash / Flash-Lite estimate: ~$0.30 per 1M tokens
BLENDED_USD_PER_MILLION_TOKENS = 0.30


class AdminTenantRow(BaseModel):
    id: uuid.UUID
    business_name: str
    owner_email: str
    plan_status: PlanStatus
    plan_tier: str
    billing_provider: str | None = None
    automation_mode: AutomationMode
    monthly_conversations: int
    monthly_tokens: int
    estimated_llm_cost_usd: float
    mrr_inr: float
    mrr_usd: float
    whatsapp_connected: bool
    gcal_connected: bool
    created_at: datetime | None = None


class AdminOverviewResponse(BaseModel):
    total_tenants: int
    active_tenants: int
    trial_tenants: int
    total_monthly_conversations: int
    total_monthly_tokens: int
    total_mrr_inr: float
    total_mrr_usd: float
    tenants: list[AdminTenantRow]


def _extract_tokens(token_usage: dict | None) -> int:
    if not token_usage:
        return 0
    if "total_tokens" in token_usage:
        return int(token_usage.get("total_tokens") or 0)
    prompt = int(token_usage.get("prompt_tokens") or token_usage.get("input_tokens") or 0)
    completion = int(
        token_usage.get("completion_tokens") or token_usage.get("output_tokens") or 0
    )
    return prompt + completion


@router.get("/overview", response_model=AdminOverviewResponse)
async def get_admin_overview(
    db: AsyncSession = Depends(get_db),
    _admin: AuthClaims | None = Depends(require_founder_admin),
) -> AdminOverviewResponse:
    now = datetime.now(UTC)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    tenants_res = await db.execute(select(Tenant).order_by(Tenant.created_at.desc()))
    tenants = list(tenants_res.scalars().all())

    msg_res = await db.execute(
        select(Message).where(Message.created_at >= month_start)
    )
    monthly_messages = list(msg_res.scalars().all())

    conv_sets: dict[uuid.UUID, set[uuid.UUID]] = {}
    token_sums: dict[uuid.UUID, int] = {}
    for msg in monthly_messages:
        conv_sets.setdefault(msg.tenant_id, set()).add(msg.lead_id)
        token_sums[msg.tenant_id] = token_sums.get(msg.tenant_id, 0) + _extract_tokens(
            msg.token_usage
        )

    rows: list[AdminTenantRow] = []
    for tenant in tenants:
        convs = len(conv_sets.get(tenant.id, set()))
        tokens = token_sums.get(tenant.id, 0)
        est_cost = round((tokens / 1_000_000.0) * BLENDED_USD_PER_MILLION_TOKENS, 4)
        mrr_inr = estimate_tenant_mrr_inr(tenant)
        mrr_usd = estimate_tenant_mrr_usd(tenant)
        rows.append(
            AdminTenantRow(
                id=tenant.id,
                business_name=tenant.business_name,
                owner_email=tenant.owner_email,
                plan_status=tenant.plan_status,
                plan_tier=tenant.plan_tier,
                billing_provider=tenant.billing_provider,
                automation_mode=tenant.automation_mode,
                monthly_conversations=convs,
                monthly_tokens=tokens,
                estimated_llm_cost_usd=est_cost,
                mrr_inr=mrr_inr,
                mrr_usd=mrr_usd,
                whatsapp_connected=bool(
                    tenant.whatsapp_access_token and tenant.whatsapp_phone_id
                ),
                gcal_connected=bool(
                    tenant.gcal_access_token or tenant.gcal_refresh_token
                ),
                created_at=tenant.created_at,
            )
        )

    return AdminOverviewResponse(
        total_tenants=len(rows),
        active_tenants=sum(1 for r in rows if r.plan_status == PlanStatus.ACTIVE),
        trial_tenants=sum(1 for r in rows if r.plan_status == PlanStatus.TRIAL),
        total_monthly_conversations=sum(r.monthly_conversations for r in rows),
        total_monthly_tokens=sum(r.monthly_tokens for r in rows),
        total_mrr_inr=round(sum(r.mrr_inr for r in rows), 2),
        total_mrr_usd=round(sum(r.mrr_usd for r in rows), 2),
        tenants=rows,
    )


def _verify_internal_console_auth(
    *,
    authorization: str | None,
    x_admin_secret: str | None,
    settings: Settings,
) -> None:
    secret = settings.founder_admin_secret.strip()
    if not secret:
        if settings.is_auth_enforced:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="FOUNDER_ADMIN_SECRET must be configured in production.",
                headers={"WWW-Authenticate": 'Basic realm="ZeroLeak Founder Console"'},
            )
        return

    if x_admin_secret and hmac.compare_digest(x_admin_secret.strip(), secret):
        return

    if authorization and authorization.startswith("Basic "):
        try:
            decoded = base64.b64decode(authorization[6:].strip()).decode("utf-8")
            _, password = decoded.split(":", 1)
            if hmac.compare_digest(password, secret):
                return
        except Exception:
            pass

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Founder console authentication required.",
        headers={"WWW-Authenticate": 'Basic realm="ZeroLeak Founder Console"'},
    )


@internal_router.get("/admin", response_class=HTMLResponse)
async def render_internal_founder_console(
    authorization: str | None = Header(default=None),
    x_admin_secret: str | None = Header(default=None, alias="X-Admin-Secret"),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    """Render-hosted internal Founder Console (never exposed on the user-facing frontend)."""
    _verify_internal_console_auth(
        authorization=authorization,
        x_admin_secret=x_admin_secret,
        settings=settings,
    )
    overview = await get_admin_overview(db=db, _admin=None)

    table_rows = "".join(
        f"""
        <tr>
          <td><strong>{html.escape(t.business_name)}</strong><br><small>{html.escape(t.owner_email)}</small></td>
          <td><span class="pill">{html.escape(t.plan_status.value)} · {html.escape(t.plan_tier)}</span></td>
          <td>{html.escape(t.automation_mode.value)}</td>
          <td class="num">{t.monthly_conversations}</td>
          <td class="num">{t.monthly_tokens:,}</td>
          <td class="num">${t.estimated_llm_cost_usd:.4f}</td>
          <td class="num">₹{t.mrr_inr:,.0f} / ${t.mrr_usd:,.0f}</td>
        </tr>
        """
        for t in overview.tenants
    )
    if not table_rows:
        table_rows = '<tr><td colspan="7" style="text-align:center;color:#6B7280;padding:24px;">No tenants onboarded yet.</td></tr>'

    page = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>ZeroLeak Internal Console (Backend Only)</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background:#F9FAFB; color:#111827; margin:0; padding:32px; }}
    .wrap {{ max-width:1100px; margin:0 auto; }}
    h1 {{ font-size:20px; margin:0 0 4px; }}
    .sub {{ font-size:13px; color:#6B7280; margin:0 0 24px; }}
    .kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:12px; margin-bottom:24px; }}
    .card {{ background:#fff; border:1px solid #E5E7EB; border-radius:10px; padding:16px; }}
    .card dt {{ font-size:12px; color:#6B7280; }}
    .card dd {{ font-size:22px; font-weight:600; margin:6px 0 0; }}
    table {{ width:100%; border-collapse:collapse; background:#fff; border:1px solid #E5E7EB; border-radius:10px; overflow:hidden; font-size:13px; }}
    th, td {{ text-align:left; padding:12px 14px; border-bottom:1px solid #F3F4F6; }}
    th {{ font-size:11px; text-transform:uppercase; letter-spacing:0.04em; color:#6B7280; background:#F9FAFB; }}
    .num {{ text-align:right; font-variant-numeric:tabular-nums; }}
    .pill {{ display:inline-block; padding:2px 8px; border-radius:999px; background:#F3F4F6; font-size:11px; }}
    small {{ color:#6B7280; }}
  </style>
</head>
<body>
  <div class="wrap">
    <h1>ZeroLeak Internal Founder Console</h1>
    <p class="sub">Served exclusively by the Render backend · Env: {html.escape(settings.app_env)} · LLM Order: {html.escape(", ".join(settings.fallback_providers))}</p>
    <dl class="kpis">
      <div class="card"><dt>Total Tenants</dt><dd>{overview.total_tenants}</dd></div>
      <div class="card"><dt>Active / Trial</dt><dd>{overview.active_tenants} / {overview.trial_tenants}</dd></div>
      <div class="card"><dt>Monthly Conversations</dt><dd>{overview.total_monthly_conversations:,}</dd></div>
      <div class="card"><dt>Monthly Tokens</dt><dd>{overview.total_monthly_tokens:,}</dd></div>
      <div class="card"><dt>MRR (INR / USD)</dt><dd>₹{overview.total_mrr_inr:,.0f} / ${overview.total_mrr_usd:,.0f}</dd></div>
    </dl>
    <table>
      <thead>
        <tr>
          <th>Business &amp; Owner</th>
          <th>Plan</th>
          <th>Mode</th>
          <th class="num">Convs (Mo)</th>
          <th class="num">Tokens (Mo)</th>
          <th class="num">Est. LLM Cost</th>
          <th class="num">MRR</th>
        </tr>
      </thead>
      <tbody>{table_rows}</tbody>
    </table>
  </div>
</body>
</html>"""
    return HTMLResponse(content=page, status_code=200)
