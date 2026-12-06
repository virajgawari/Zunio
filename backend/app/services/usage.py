"""Records every paid/external call to usage_events for the founder admin console.

Recording is best-effort: it runs in its own short DB session and swallows every
error, so a logging problem can never break a customer reply.
"""

from __future__ import annotations

import contextvars
import logging
import asyncio
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator

from app.core.db import get_session_factory
from app.core.models import UsageEvent
from app.services.pricing import compute_cost_usd

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class UsageContext:
    tenant_id: uuid.UUID | None = None
    lead_id: uuid.UUID | None = None
    agent_name: str | None = None


_ctx: contextvars.ContextVar[UsageContext] = contextvars.ContextVar(
    "usage_context", default=UsageContext()
)


@contextmanager
def usage_context(
    *,
    tenant_id: uuid.UUID | None = None,
    lead_id: uuid.UUID | None = None,
    agent_name: str | None = None,
) -> Iterator[None]:
    """Attribute every call made inside this block to a tenant / lead / agent.

    Unset fields inherit from the enclosing context, so an agent can add its name
    inside the orchestrator's tenant+lead context.
    """
    current = _ctx.get()
    token = _ctx.set(
        UsageContext(
            tenant_id=tenant_id or current.tenant_id,
            lead_id=lead_id or current.lead_id,
            agent_name=agent_name or current.agent_name,
        )
    )
    try:
        yield
    finally:
        _ctx.reset(token)


_background: set[asyncio.Task] = set()


async def _persist_event(event: UsageEvent) -> None:
    try:
        async with get_session_factory()() as session:
            session.add(event)
            await session.commit()
    except Exception:  # noqa: BLE001 - logging must never break the request path
        logger.warning("Failed to persist usage event", exc_info=True)


async def record_usage(
    *,
    kind: str,
    provider: str,
    model: str | None = None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    units: int = 1,
    success: bool = True,
    error: str | None = None,
    latency_ms: int | None = None,
    tenant_id: uuid.UUID | None = None,
    lead_id: uuid.UUID | None = None,
    agent_name: str | None = None,
) -> None:
    """Persist one usage event. Never raises."""
    try:
        ctx = _ctx.get()
        event = UsageEvent(
            tenant_id=tenant_id or ctx.tenant_id,
            lead_id=lead_id or ctx.lead_id,
            agent_name=agent_name or ctx.agent_name,
            kind=kind,
            provider=provider,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            units=units,
            cost_usd=compute_cost_usd(
                kind=kind,
                provider=provider,
                model=model,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                units=units,
            )
            if success
            else 0,
            success=success,
            error=(error[:500] if error else None),
            latency_ms=latency_ms,
        )
        task = asyncio.create_task(_persist_event(event))
        _background.add(task)
        task.add_done_callback(_background.discard)
    except Exception:  # noqa: BLE001 - logging must never break the request path
        logger.warning("Failed to record usage event (%s/%s)", kind, provider, exc_info=True)
