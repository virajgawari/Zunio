"""Sliding-window per-IP/per-tenant rate limiter and monthly LLM token cap guardrail (Task 5.1)."""

from __future__ import annotations

import math
import threading
import time
import uuid
from collections import deque
from datetime import UTC, datetime

from fastapi import HTTPException, Request, status
from sqlalchemy import BigInteger, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.models import Lead, Message, MessageDirection, Tenant


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter keyed by IP or tenant."""

    def __init__(self, *, max_keys: int = 50_000) -> None:
        self._buckets: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        self._max_keys = max(1, max_keys)
        self._ops = 0

    def _evict_stale(self, cutoff: float) -> None:
        stale = [k for k, q in self._buckets.items() if not q or q[-1] <= cutoff]
        for k in stale:
            del self._buckets[k]
        # Hard cap: if still above max_keys, drop oldest-inserted entries
        while len(self._buckets) >= self._max_keys:
            oldest_key = next(iter(self._buckets))
            del self._buckets[oldest_key]

    def check(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: float = 60.0,
        now: float | None = None,
    ) -> tuple[bool, int]:
        """Record a request if under `limit` within `window_seconds`.

        Returns `(allowed, retry_after_seconds)`.
        """
        if limit <= 0:
            return True, 0
        ts = time.monotonic() if now is None else now
        cutoff = ts - window_seconds

        with self._lock:
            self._ops += 1
            if key not in self._buckets and (
                len(self._buckets) >= self._max_keys or self._ops % 512 == 0
            ):
                self._evict_stale(cutoff)

            bucket = self._buckets.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= limit:
                oldest = bucket[0]
                retry_after = max(1, math.ceil((oldest + window_seconds) - ts))
                return False, retry_after

            bucket.append(ts)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
            self._ops = 0


# Singleton instance shared by FastAPI routes (resettable in tests)
rate_limiter = SlidingWindowRateLimiter()


def extract_client_ip(request: Request, *, settings: Settings | None = None) -> str:
    """Resolve client IP from X-Forwarded-For using trusted proxy hop count from the right.

    Behind a reverse proxy (Render/Cloudflare/Vercel), the client controls leftmost entries
    while each trusted proxy appends to the right. Reading `parts[-hops]` defeats spoofing.
    """
    hops = getattr(settings, "trusted_proxy_hops", 1) if settings is not None else 1
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded and hops > 0:
        parts = [p.strip() for p in forwarded.split(",") if p.strip()]
        if parts:
            idx = max(0, len(parts) - hops)
            return parts[idx]
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _extract_message_tokens(token_usage: dict | None) -> int:
    if not token_usage:
        return 0
    if "total_tokens" in token_usage:
        return int(token_usage.get("total_tokens") or 0)
    prompt = int(token_usage.get("prompt_tokens") or token_usage.get("input_tokens") or 0)
    completion = int(
        token_usage.get("completion_tokens") or token_usage.get("output_tokens") or 0
    )
    return prompt + completion


async def check_monthly_token_cap(
    db: AsyncSession,
    *,
    tenant: Tenant,
) -> tuple[bool, int, int]:
    """Return `(within_cap, used_tokens, cap)` for the current UTC calendar month."""
    from app.services.billing import is_unlimited_account

    if is_unlimited_account(tenant):
        return True, 0, 0
    raw_cap = getattr(tenant, "monthly_token_cap", None)
    cap = 500_000 if raw_cap is None else int(raw_cap)
    if cap <= 0:
        return True, 0, cap

    now = datetime.now(UTC)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    total_expr = func.coalesce(
        cast(Message.token_usage["total_tokens"].astext, BigInteger),
        func.coalesce(
            cast(Message.token_usage["prompt_tokens"].astext, BigInteger),
            cast(Message.token_usage["input_tokens"].astext, BigInteger),
            0,
        )
        + func.coalesce(
            cast(Message.token_usage["completion_tokens"].astext, BigInteger),
            cast(Message.token_usage["output_tokens"].astext, BigInteger),
            0,
        ),
    )
    stmt = select(func.coalesce(func.sum(total_expr), 0)).where(
        Message.tenant_id == tenant.id,
        Message.created_at >= month_start,
    )
    used = int((await db.execute(stmt)).scalar_one() or 0)
    return used < cap, used, cap


# Messages written by these senders do not consume the owner's AI-reply allowance.
NON_AI_REPLY_AGENTS: tuple[str, ...] = ("owner", "4_chaser", "quota", "reminder", "6_digest")


async def count_ai_replies_this_month(
    db: AsyncSession, tenant_id: uuid.UUID, now: datetime | None = None
) -> int:
    """AI-written replies (outbound or draft) sent by this tenant in the current UTC month."""
    current = (now or datetime.now(UTC)).astimezone(UTC)
    month_start = current.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    stmt = (
        select(func.count())
        .select_from(Message)
        .join(Lead, Message.lead_id == Lead.id)
        .where(
            Message.tenant_id == tenant_id,
            Lead.is_test.is_(False),
            Message.direction.in_((MessageDirection.OUTBOUND, MessageDirection.DRAFT)),
            Message.agent_name.is_not(None),
            Message.agent_name.not_in(NON_AI_REPLY_AGENTS),
            Message.created_at >= month_start,
        )
    )
    return int((await db.execute(stmt)).scalar_one() or 0)


async def reply_usage(db: AsyncSession, tenant: Tenant) -> tuple[int, int]:
    """Return ``(used, limit)`` AI replies for the current month, add-on included."""
    from app.services.billing import reply_limit_for

    used = await count_ai_replies_this_month(db, tenant.id)
    return used, reply_limit_for(tenant)


async def reply_allowance_ok(db: AsyncSession, tenant: Tenant) -> bool:
    from app.services.billing import is_unlimited_account

    if is_unlimited_account(tenant):
        return True
    used, limit = await reply_usage(db, tenant)
    return used < limit


def enforce_request_rate_limit(
    *,
    client_ip: str,
    tenant_id: uuid.UUID,
    settings: Settings,
    limiter: SlidingWindowRateLimiter = rate_limiter,
) -> None:
    """Enforce sliding-window per-IP and per-tenant limits, raising HTTP 429 on excess."""
    ip_ok, ip_retry = limiter.check(
        f"ip:{client_ip}",
        limit=settings.rate_limit_ip_per_minute,
        window_seconds=60.0,
    )
    if not ip_ok:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded for this IP address. Please wait a moment.",
            headers={"Retry-After": str(ip_retry)},
        )

    tenant_ok, tenant_retry = limiter.check(
        f"tenant:{tenant_id}",
        limit=settings.rate_limit_tenant_per_minute,
        window_seconds=60.0,
    )
    if not tenant_ok:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded for this business. Please try again shortly.",
            headers={"Retry-After": str(tenant_retry)},
        )


async def enforce_chat_guardrails(
    db: AsyncSession,
    *,
    tenant: Tenant,
    request: Request,
    settings: Settings,
    limiter: SlidingWindowRateLimiter = rate_limiter,
) -> None:
    """Enforce per-IP/per-tenant rate limits and monthly LLM token cap before calling Gemini."""
    enforce_request_rate_limit(
        client_ip=extract_client_ip(request, settings=settings),
        tenant_id=tenant.id,
        settings=settings,
        limiter=limiter,
    )
    within_cap, used, cap = await check_monthly_token_cap(db, tenant=tenant)
    if not within_cap:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Monthly AI token cap reached ({used:,}/{cap:,} tokens). "
                "Please contact support or upgrade your plan."
            ),
        )
