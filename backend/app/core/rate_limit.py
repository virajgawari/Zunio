"""Sliding-window per-IP/per-tenant rate limiter and monthly LLM token cap guardrail (Task 5.1)."""

from __future__ import annotations

import math
import threading
import time
import uuid
from collections import deque
from datetime import UTC, datetime

from fastapi import HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.models import Message, MessageDirection, Tenant


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter keyed by IP or tenant."""

    def __init__(self) -> None:
        self._buckets: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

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


# Singleton instance shared by FastAPI routes (resettable in tests)
rate_limiter = SlidingWindowRateLimiter()


def extract_client_ip(request: Request) -> str:
    """Resolve client IP honoring X-Forwarded-For when behind Render/Vercel proxies."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first = forwarded.split(",", 1)[0].strip()
        if first:
            return first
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
    cap = int(getattr(tenant, "monthly_token_cap", 500_000) or 500_000)
    if cap <= 0:
        return True, 0, cap

    now = datetime.now(UTC)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    stmt = select(Message).where(
        Message.tenant_id == tenant.id,
        Message.created_at >= month_start,
    )
    rows = (await db.execute(stmt)).scalars().all()
    used = sum(_extract_message_tokens(m.token_usage) for m in rows)
    return used < cap, used, cap


# Messages written by these senders do not consume the owner's AI-reply allowance.
NON_AI_REPLY_AGENTS: tuple[str, ...] = ("owner", "4_chaser", "quota", "reminder", "6_digest")


async def count_ai_replies_this_month(
    db: AsyncSession, tenant_id: uuid.UUID, now: datetime | None = None
) -> int:
    """AI-written replies (outbound or draft) sent by this tenant in the current UTC month."""
    current = (now or datetime.now(UTC)).astimezone(UTC)
    month_start = current.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    stmt = select(func.count()).select_from(Message).where(
        Message.tenant_id == tenant_id,
        Message.direction.in_((MessageDirection.OUTBOUND, MessageDirection.DRAFT)),
        Message.agent_name.is_not(None),
        Message.agent_name.not_in(NON_AI_REPLY_AGENTS),
        Message.created_at >= month_start,
    )
    return int((await db.execute(stmt)).scalar_one() or 0)


async def reply_usage(db: AsyncSession, tenant: Tenant) -> tuple[int, int]:
    """Return ``(used, limit)`` AI replies for the current month, add-on included."""
    from app.services.billing import reply_limit_for

    used = await count_ai_replies_this_month(db, tenant.id)
    return used, reply_limit_for(tenant)


async def reply_allowance_ok(db: AsyncSession, tenant: Tenant) -> bool:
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
        client_ip=extract_client_ip(request),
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
