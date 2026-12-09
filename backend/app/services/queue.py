"""Live Token Queue service for local clinics, dentists, salons, and offices.

Supports:
- Patient token requests (from WhatsApp AI or public /q/{slug} link) -> `pending_approval`
- 1-tap receptionist approval -> atomically assigns sequential `token_number`
- Walk-in token creation -> immediately `waiting` with next `token_number`
- 1-tap `Next` advancement -> `called` -> `served`, firing dual WhatsApp alerts
  (automated Meta Cloud API when connected + 1-tap `wa.me` fallback link)
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.schemas import ChatAttachment
from app.core.config import get_settings
from app.core.models import Message, MessageDirection, QueueToken, QueueTokenStatus, Tenant
from app.core.security import decrypt_token
from app.services.whatsapp_v4 import WhatsAppCloudClient, normalize_phone_digits

logger = logging.getLogger(__name__)

DEFAULT_QUEUE_SESSIONS: list[dict[str, Any]] = [
    {
        "key": "morning",
        "label": "Morning Session",
        "start": "10:00",
        "end": "13:00",
        "max_tokens": 40,
    },
    {
        "key": "evening",
        "label": "Evening Session",
        "start": "17:00",
        "end": "20:00",
        "max_tokens": 40,
    },
]
DEFAULT_NOTIFY_AHEAD = [3, 1]
BOOKED_TOKEN_BUFFER_MINUTES = 10

_MINUTES_TEXT_RE = re.compile(r"\b(\d{1,3})\s*(?:min|mins|minute|minutes)\b", re.IGNORECASE)
_HOURS_TEXT_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:hr|hrs|hour|hours)\b", re.IGNORECASE)


def _clamp_duration_minutes(minutes: int) -> int:
    return max(5, min(240, minutes))


def slot_duration_minutes(start_iso: str | None, end_iso: str | None) -> int | None:
    """Return clamped duration in minutes between two ISO-8601 timestamps, or None."""
    if not start_iso or not end_iso:
        return None
    try:
        s_raw = start_iso.strip()
        e_raw = end_iso.strip()
        if s_raw.endswith("Z"):
            s_raw = s_raw[:-1] + "+00:00"
        if e_raw.endswith("Z"):
            e_raw = e_raw[:-1] + "+00:00"
        start_dt = datetime.fromisoformat(s_raw)
        end_dt = datetime.fromisoformat(e_raw)
    except ValueError:
        return None
    diff_secs = (end_dt - start_dt).total_seconds()
    if diff_secs <= 0:
        return None
    return _clamp_duration_minutes(int(round(diff_secs / 60)))


def infer_token_duration_minutes(
    tenant: Tenant,
    *,
    explicit_minutes: int | None = None,
    service_name: str | None = None,
    notes: str | None = None,
) -> int | None:
    """Resolve a token's booked duration in minutes from explicit value, catalog, or notes.

    Returns None for standard walk-in tokens so they fall back to `tenant.avg_token_minutes`.
    """
    if explicit_minutes is not None and explicit_minutes > 0:
        return _clamp_duration_minutes(int(explicit_minutes))

    combined = " ".join(p for p in ((service_name or "").strip(), (notes or "").strip()) if p).lower()
    if not combined:
        return None

    catalog = getattr(tenant, "service_catalog", None) or []
    if isinstance(catalog, list):
        best: tuple[int, int] | None = None
        for item in catalog:
            if not isinstance(item, dict):
                continue
            kw = str(item.get("service_keyword") or "").strip().lower()
            try:
                mins = int(item.get("duration_minutes") or 0)
            except (TypeError, ValueError):
                continue
            if not kw or mins <= 0:
                continue
            if kw in combined or combined in kw:
                if best is None or len(kw) > best[0]:
                    best = (len(kw), mins)
        if best is not None:
            return _clamp_duration_minutes(best[1])

    m_min = _MINUTES_TEXT_RE.search(combined)
    if m_min:
        val = int(m_min.group(1))
        if val > 0:
            return _clamp_duration_minutes(val)

    m_hr = _HOURS_TEXT_RE.search(combined)
    if m_hr:
        try:
            val = int(round(float(m_hr.group(1)) * 60))
        except ValueError:
            val = 0
        if val > 0:
            return _clamp_duration_minutes(val)

    return None


def effective_token_wait_minutes(
    token: QueueToken,
    avg_token_minutes: int,
    *,
    buffer_minutes: int = BOOKED_TOKEN_BUFFER_MINUTES,
) -> int:
    """Return how many minutes a token contributes to the wait time of those behind it."""
    dur = getattr(token, "duration_minutes", None)
    if isinstance(dur, int) and dur > 0:
        return dur + buffer_minutes
    return max(1, int(avg_token_minutes or 10))


def estimate_wait_minutes(tokens_ahead: list[QueueToken], avg_token_minutes: int) -> int:
    """Sum effective wait minutes across all tokens currently ahead in the queue."""
    return sum(effective_token_wait_minutes(tok, avg_token_minutes) for tok in tokens_ahead)


def compute_queue_est_wait(snap: QueueSnapshot) -> int:
    """Total estimated wait minutes for a new/next person joining the queue snapshot."""
    ahead = ([snap.now_serving] if snap.now_serving is not None else []) + list(snap.waiting)
    return estimate_wait_minutes(ahead, snap.avg_token_minutes)


@dataclass(slots=True)
class QueueAlertItem:
    token_id: uuid.UUID
    token_number: int
    customer_name: str
    customer_phone: str
    alert_type: str  # "approved" | "approaching" | "your_turn"
    people_ahead: int
    message_text: str
    wa_me_url: str
    sent_via_cloud_api: bool = False


@dataclass(slots=True)
class QueueSnapshot:
    queue_date: date
    session_key: str
    session_label: str
    sessions: list[dict[str, Any]]
    avg_token_minutes: int
    queue_paused: bool
    now_serving: QueueToken | None
    waiting: list[QueueToken] = field(default_factory=list)
    pending: list[QueueToken] = field(default_factory=list)
    served_count: int = 0
    skipped_count: int = 0


def tenant_tz(tenant: Tenant) -> ZoneInfo:
    try:
        return ZoneInfo(tenant.timezone or "Asia/Kolkata")
    except ZoneInfoNotFoundError:
        return ZoneInfo("Asia/Kolkata")


def tenant_local_date(tenant: Tenant, now_utc: datetime | None = None) -> date:
    now = (now_utc or datetime.now(timezone.utc)).astimezone(tenant_tz(tenant))
    return now.date()


def get_tenant_sessions(tenant: Tenant) -> list[dict[str, Any]]:
    raw = getattr(tenant, "queue_sessions", None) or []
    sessions: list[dict[str, Any]] = []
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            key = str(item.get("key") or "").strip().lower()
            label = str(item.get("label") or key.title()).strip()
            if not key:
                continue
            sessions.append(
                {
                    "key": key,
                    "label": label or key.title(),
                    "start": str(item.get("start") or "09:00"),
                    "end": str(item.get("end") or "18:00"),
                    "max_tokens": int(item.get("max_tokens") or 50),
                }
            )
    return sessions or [dict(s) for s in DEFAULT_QUEUE_SESSIONS]


def resolve_active_session(
    tenant: Tenant,
    requested_key: str | None = None,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    sessions = get_tenant_sessions(tenant)
    if requested_key:
        req = requested_key.strip().lower()
        for s in sessions:
            if s["key"] == req:
                return s
    now_local = (now_utc or datetime.now(timezone.utc)).astimezone(tenant_tz(tenant))
    hhmm = now_local.strftime("%H:%M")
    for s in sessions:
        if s["start"] <= hhmm <= s["end"]:
            return s
    for s in sessions:
        if hhmm < s["start"]:
            return s
    return sessions[0]


def _notify_ahead_thresholds(tenant: Tenant) -> tuple[int, int]:
    raw = getattr(tenant, "queue_notify_ahead", None)
    if isinstance(raw, list) and raw:
        nums = sorted({int(x) for x in raw if isinstance(x, (int, float)) and int(x) >= 1}, reverse=True)
        if len(nums) >= 2:
            return nums[0], nums[-1]
        if len(nums) == 1:
            return nums[0], 1
    return 3, 1


def build_wa_me_url(phone: str, text: str) -> str:
    digits = normalize_phone_digits(phone)
    if len(digits) == 10:
        digits = f"91{digits}"
    encoded = quote(text, safe="")
    if not digits:
        return f"https://wa.me/?text={encoded}"
    return f"https://wa.me/{digits}?text={encoded}"


async def dispatch_queue_whatsapp(
    tenant: Tenant,
    to_phone: str,
    text: str,
    *,
    whatsapp_client: WhatsAppCloudClient | None = None,
) -> tuple[bool, str]:
    """Send via Meta Cloud API when connected, and always return a `wa.me` fallback URL."""
    wa_url = build_wa_me_url(to_phone, text)
    phone_id = (getattr(tenant, "whatsapp_phone_id", None) or "").strip()
    token = (getattr(tenant, "whatsapp_access_token", None) or "").strip()
    if not phone_id or not token or not normalize_phone_digits(to_phone):
        return False, wa_url

    client = whatsapp_client or WhatsAppCloudClient()
    access_token = decrypt_token(token, get_settings())
    try:
        await client.send_text_message(
            phone_number_id=phone_id,
            access_token=access_token,
            to_phone=to_phone,
            body=text,
        )
        return True, wa_url
    except Exception as exc:  # noqa: BLE001 - fail-soft so desk never blocks on Meta API errors
        logger.warning("Queue WhatsApp Cloud API send failed for tenant %s: %s", tenant.id, exc)
        return False, wa_url


def build_whatsapp_chat_url(tenant: Tenant) -> str | None:
    """Return a clean https://wa.me/<digits> URL for the business's WhatsApp chat."""
    raw = (
        getattr(tenant, "whatsapp_display_phone", None)
        or getattr(tenant, "owner_whatsapp_phone", None)
        or ""
    ).strip()
    digits = normalize_phone_digits(raw)
    if len(digits) == 10:
        digits = f"91{digits}"
    if not digits:
        return None
    return f"https://wa.me/{digits}"


def _tracker_link(
    tenant: Tenant,
    web_base_url: str | None,
    *,
    session_key: str | None = None,
    phone: str | None = None,
    source: str | None = None,
) -> str:
    slug = (getattr(tenant, "public_slug", None) or "").strip()
    base = (web_base_url or "").rstrip("/")
    if not slug or not base:
        return ""
    params: dict[str, str] = {}
    if session_key and session_key.strip():
        params["session"] = session_key.strip()
    if phone:
        digits = normalize_phone_digits(phone)
        if digits:
            params["phone"] = digits
    src = (source or "").strip().lower()
    if src == "whatsapp":
        params["from"] = "whatsapp"
    elif src == "web":
        params["from"] = "web"
    qs = f"?{urlencode(params)}" if params else ""
    return f"{base}/q/{slug}{qs}"


_ISO_DT_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:[+-]\d{2}:\d{2}|Z)?)"
)


def format_iso_date_time(iso_str: str, tz_name: str = "Asia/Kolkata") -> tuple[str, str] | None:
    """Convert ISO-8601 datetime into ('Dec 9, 2026', '2:00 PM') in tenant timezone."""
    try:
        raw = iso_str.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    try:
        tz = ZoneInfo(tz_name or "Asia/Kolkata")
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("Asia/Kolkata")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    else:
        dt = dt.astimezone(tz)
    date_str = f"{dt.strftime('%b')} {dt.day}, {dt.year}"
    suffix = "AM" if dt.hour < 12 else "PM"
    hour_12 = dt.hour % 12 or 12
    time_str = f"{hour_12}:{dt.minute:02d} {suffix}"
    return date_str, time_str


def format_appointment_notes(notes: str | None, tz_name: str = "Asia/Kolkata") -> str | None:
    """Format token appointment notes with readable Date / 12-hour Time lines."""
    clean = (notes or "").strip()
    if not clean:
        return None
    if "Date :" in clean and "Time :" in clean:
        return clean
    match = _ISO_DT_RE.search(clean)
    if not match:
        return clean
    parsed = format_iso_date_time(match.group(1), tz_name)
    if parsed is None:
        return clean
    date_str, time_str = parsed
    before = clean[: match.start()].strip(" ·-\n\t")
    after = clean[match.end() :].strip(" ·-\n\t")
    lines: list[str] = []
    if before:
        lines.append(f"Service: {before}")
    lines.append(f"Date : {date_str}")
    lines.append(f"Time : {time_str}")
    if after:
        lines.append(after)
    return "\n".join(lines)


async def _next_token_number(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    queue_date: date,
    session_key: str,
) -> int:
    stmt = select(func.max(QueueToken.token_number)).where(
        QueueToken.tenant_id == tenant_id,
        QueueToken.queue_date == queue_date,
        QueueToken.session_key == session_key,
    )
    current_max = (await db.execute(stmt)).scalar_one_or_none()
    return int(current_max or 0) + 1


async def get_queue_snapshot(
    db: AsyncSession,
    tenant: Tenant,
    *,
    queue_date: date | None = None,
    session_key: str | None = None,
) -> QueueSnapshot:
    q_date = queue_date or tenant_local_date(tenant)
    session = resolve_active_session(tenant, session_key)
    s_key = session["key"]

    stmt = (
        select(QueueToken)
        .where(
            QueueToken.tenant_id == tenant.id,
            QueueToken.queue_date == q_date,
            QueueToken.session_key == s_key,
        )
        .order_by(QueueToken.token_number.asc().nulls_last(), QueueToken.created_at.asc())
    )
    rows = list((await db.execute(stmt)).scalars().all())

    now_serving: QueueToken | None = None
    waiting: list[QueueToken] = []
    pending: list[QueueToken] = []
    served_count = 0
    skipped_count = 0

    for row in rows:
        if row.status == QueueTokenStatus.CALLED.value:
            now_serving = row
        elif row.status == QueueTokenStatus.WAITING.value:
            waiting.append(row)
        elif row.status == QueueTokenStatus.PENDING_APPROVAL.value:
            pending.append(row)
        elif row.status == QueueTokenStatus.SERVED.value:
            served_count += 1
        elif row.status == QueueTokenStatus.SKIPPED.value:
            skipped_count += 1

    waiting.sort(key=lambda r: (r.token_number or 0, r.created_at))
    pending.sort(key=lambda r: r.created_at)

    return QueueSnapshot(
        queue_date=q_date,
        session_key=s_key,
        session_label=session["label"],
        sessions=get_tenant_sessions(tenant),
        avg_token_minutes=max(1, int(getattr(tenant, "avg_token_minutes", 10) or 10)),
        queue_paused=bool(getattr(tenant, "queue_paused", False)),
        now_serving=now_serving,
        waiting=waiting,
        pending=pending,
        served_count=served_count,
        skipped_count=skipped_count,
    )


def _phones_match(a: str | None, b: str | None) -> bool:
    da = normalize_phone_digits(a or "")
    db = normalize_phone_digits(b or "")
    if len(da) < 7 or len(db) < 7:
        return False
    if da == db:
        return True
    return len(da) >= 10 and len(db) >= 10 and da[-10:] == db[-10:]


async def find_active_token_for_phone(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    customer_phone: str,
    queue_date: date,
    session_key: str,
) -> QueueToken | None:
    """Return an active (pending/waiting/called) token for the same phone in this session."""
    if len(normalize_phone_digits(customer_phone)) < 7:
        return None
    stmt = (
        select(QueueToken)
        .where(
            QueueToken.tenant_id == tenant_id,
            QueueToken.queue_date == queue_date,
            QueueToken.session_key == session_key,
            QueueToken.status.in_(
                [
                    QueueTokenStatus.PENDING_APPROVAL.value,
                    QueueTokenStatus.WAITING.value,
                    QueueTokenStatus.CALLED.value,
                ]
            ),
        )
        .order_by(QueueToken.created_at.desc())
    )
    rows = list((await db.execute(stmt)).scalars().all())
    for row in rows:
        if _phones_match(row.customer_phone, customer_phone):
            return row
    return None


async def request_token(
    db: AsyncSession,
    tenant: Tenant,
    *,
    customer_name: str,
    customer_phone: str,
    session_key: str | None = None,
    source: str = "web",
    lead_id: uuid.UUID | None = None,
    notes: str | None = None,
    queue_date: date | None = None,
    duration_minutes: int | None = None,
) -> QueueToken:
    """Create a token request in `pending_approval` (token_number assigned on approval)."""
    q_date = queue_date or tenant_local_date(tenant)
    session = resolve_active_session(tenant, session_key)
    resolved_duration = infer_token_duration_minutes(
        tenant,
        explicit_minutes=duration_minutes,
        notes=notes,
    )
    row = QueueToken(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        lead_id=lead_id,
        queue_date=q_date,
        session_key=session["key"],
        token_number=None,
        status=QueueTokenStatus.PENDING_APPROVAL.value,
        source=source,
        customer_name=customer_name.strip() or "Customer",
        customer_phone=customer_phone.strip(),
        notes=(notes or "").strip() or None,
        duration_minutes=resolved_duration,
    )
    db.add(row)
    await db.flush()
    return row


def _build_token_card(
    tenant: Tenant,
    row: QueueToken,
    *,
    session_label: str,
    people_ahead: int | None = None,
    est_wait: int | None = None,
    link: str | None = None,
) -> dict[str, Any]:
    """Build a serializable ChatAttachment token card from DB QueueToken fields."""
    tz_name = getattr(tenant, "timezone", None) or "Asia/Kolkata"
    return ChatAttachment(
        type="token",
        title=tenant.business_name,
        url=link,
        token_number=row.token_number,
        token_status=row.status,
        session_label=session_label,
        queue_date=row.queue_date.isoformat() if row.queue_date else None,
        people_ahead=people_ahead,
        est_wait_minutes=est_wait,
        customer_name=row.customer_name,
        appointment_info=format_appointment_notes(row.notes, tz_name),
    ).model_dump(mode="json")


def _record_lead_chat_message(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    lead_id: uuid.UUID | None,
    content: str,
    attachments: list[dict[str, Any]] | None = None,
) -> None:
    """Persist an outbound chat message for a web/WhatsApp lead when queue status changes."""
    if lead_id is None or not content.strip():
        return
    db.add(
        Message(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            lead_id=lead_id,
            direction=MessageDirection.OUTBOUND,
            content=content,
            attachments=attachments,
            agent_name="owner",
            critic_verdict="approved",
        )
    )


async def approve_token(
    db: AsyncSession,
    tenant: Tenant,
    token_id: uuid.UUID,
    *,
    web_base_url: str | None = None,
    whatsapp_client: WhatsAppCloudClient | None = None,
) -> tuple[QueueToken, QueueAlertItem]:
    """Approve a pending token request, assign next sequential number, and send/build alert."""
    stmt = select(QueueToken).where(
        QueueToken.id == token_id,
        QueueToken.tenant_id == tenant.id,
    )
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None or row.tenant_id != tenant.id:
        raise LookupError("Token request not found.")
    if row.status != QueueTokenStatus.PENDING_APPROVAL.value:
        raise ValueError(f"Token is already {row.status}.")

    next_num = await _next_token_number(db, tenant.id, row.queue_date, row.session_key)
    row.token_number = next_num
    row.status = QueueTokenStatus.WAITING.value

    active_stmt = select(QueueToken).where(
        QueueToken.tenant_id == tenant.id,
        QueueToken.queue_date == row.queue_date,
        QueueToken.session_key == row.session_key,
        QueueToken.status.in_(
            [QueueTokenStatus.CALLED.value, QueueTokenStatus.WAITING.value]
        ),
    )
    active_rows = list((await db.execute(active_stmt)).scalars().all())
    ahead_tokens = [
        r
        for r in active_rows
        if r.status == QueueTokenStatus.CALLED.value
        or (
            r.status == QueueTokenStatus.WAITING.value
            and r.token_number is not None
            and r.token_number < next_num
        )
    ]
    people_ahead = len(ahead_tokens)
    avg_min = max(1, int(getattr(tenant, "avg_token_minutes", 10) or 10))
    est_wait = estimate_wait_minutes(ahead_tokens, avg_min)

    session = resolve_active_session(tenant, row.session_key)
    wa_link = _tracker_link(
        tenant,
        web_base_url,
        session_key=row.session_key,
        phone=row.customer_phone,
        source="whatsapp",
    )
    card_link = _tracker_link(
        tenant,
        web_base_url,
        session_key=row.session_key,
        phone=row.customer_phone,
        source=row.source,
    )
    tz_name = getattr(tenant, "timezone", None) or "Asia/Kolkata"
    formatted_notes = format_appointment_notes(row.notes, tz_name)
    parts = [f"✅ *Token #{next_num} Confirmed* — {session['label']} at {tenant.business_name}"]
    if formatted_notes:
        parts.append(formatted_notes)
    if people_ahead == 0:
        parts.append("🔔 Queue: You are next in line!")
    else:
        parts.append(f"👥 Queue: {people_ahead} ahead (~{est_wait} min wait)")
    parts.append("📩 We will message you when your turn is near.")
    if wa_link:
        parts.append(f"🔗 Live queue: {wa_link}")
    msg = "\n".join(parts)

    sent, wa_url = await dispatch_queue_whatsapp(
        tenant, row.customer_phone, msg, whatsapp_client=whatsapp_client
    )
    token_card = _build_token_card(
        tenant,
        row,
        session_label=session["label"],
        people_ahead=people_ahead,
        est_wait=est_wait,
        link=card_link,
    )
    _record_lead_chat_message(
        db,
        tenant_id=tenant.id,
        lead_id=row.lead_id,
        content=msg,
        attachments=[token_card],
    )
    await db.flush()

    alert = QueueAlertItem(
        token_id=row.id,
        token_number=next_num,
        customer_name=row.customer_name,
        customer_phone=row.customer_phone,
        alert_type="approved",
        people_ahead=people_ahead,
        message_text=msg,
        wa_me_url=wa_url,
        sent_via_cloud_api=sent,
    )
    return row, alert


async def create_walkin_token(
    db: AsyncSession,
    tenant: Tenant,
    *,
    customer_name: str,
    customer_phone: str,
    session_key: str | None = None,
    notes: str | None = None,
    queue_date: date | None = None,
    web_base_url: str | None = None,
    duration_minutes: int | None = None,
) -> tuple[QueueToken, str]:
    """Immediately issue a `waiting` token for a walk-in patient at the reception desk."""
    q_date = queue_date or tenant_local_date(tenant)
    session = resolve_active_session(tenant, session_key)
    next_num = await _next_token_number(db, tenant.id, q_date, session["key"])
    resolved_duration = infer_token_duration_minutes(
        tenant,
        explicit_minutes=duration_minutes,
        notes=notes,
    )
    row = QueueToken(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        lead_id=None,
        queue_date=q_date,
        session_key=session["key"],
        token_number=next_num,
        status=QueueTokenStatus.WAITING.value,
        source="walkin",
        customer_name=customer_name.strip() or "Walk-in",
        customer_phone=customer_phone.strip(),
        notes=(notes or "").strip() or None,
        duration_minutes=resolved_duration,
    )
    db.add(row)
    await db.flush()

    link = _tracker_link(
        tenant,
        web_base_url,
        session_key=session["key"],
        phone=row.customer_phone,
        source="whatsapp",
    )
    msg = f"🎟️ *Token #{next_num}* issued for {session['label']} at *{tenant.business_name}*."
    if link:
        msg += f"\n🔗 Live queue: {link}"
    return row, build_wa_me_url(row.customer_phone, msg)


async def advance_queue_next(
    db: AsyncSession,
    tenant: Tenant,
    *,
    queue_date: date | None = None,
    session_key: str | None = None,
    web_base_url: str | None = None,
    whatsapp_client: WhatsAppCloudClient | None = None,
) -> tuple[QueueSnapshot, list[QueueAlertItem]]:
    """Mark current `called` as `served`, promote next `waiting` to `called`, and send alerts."""
    q_date = queue_date or tenant_local_date(tenant)
    session = resolve_active_session(tenant, session_key)
    s_key = session["key"]
    now_utc = datetime.now(timezone.utc)

    stmt = (
        select(QueueToken)
        .where(
            QueueToken.tenant_id == tenant.id,
            QueueToken.queue_date == q_date,
            QueueToken.session_key == s_key,
            QueueToken.status.in_(
                [QueueTokenStatus.CALLED.value, QueueTokenStatus.WAITING.value]
            ),
        )
        .order_by(QueueToken.token_number.asc().nulls_last(), QueueToken.created_at.asc())
    )
    active = list((await db.execute(stmt)).scalars().all())

    waiting: list[QueueToken] = []
    for row in active:
        if row.status == QueueTokenStatus.CALLED.value:
            row.status = QueueTokenStatus.SERVED.value
        elif row.status == QueueTokenStatus.WAITING.value:
            waiting.append(row)

    waiting.sort(key=lambda r: (r.token_number or 0, r.created_at))
    alerts: list[QueueAlertItem] = []
    avg_min = max(1, int(getattr(tenant, "avg_token_minutes", 10) or 10))
    far_ahead, near_ahead = _notify_ahead_thresholds(tenant)

    if waiting:
        next_patient = waiting.pop(0)
        next_patient.status = QueueTokenStatus.CALLED.value
        if next_patient.notified_next_at is None and next_patient.token_number is not None:
            next_link = _tracker_link(
                tenant,
                web_base_url,
                session_key=next_patient.session_key,
                phone=next_patient.customer_phone,
                source=next_patient.source,
            )
            msg = (
                f"🔔 *Token #{next_patient.token_number}*: It's your turn now at *{tenant.business_name}*! "
                f"Please proceed to reception. 🙌"
            )
            sent, wa_url = await dispatch_queue_whatsapp(
                tenant, next_patient.customer_phone, msg, whatsapp_client=whatsapp_client
            )
            _record_lead_chat_message(
                db,
                tenant_id=tenant.id,
                lead_id=next_patient.lead_id,
                content=msg,
                attachments=[
                    _build_token_card(
                        tenant,
                        next_patient,
                        session_label=session["label"],
                        people_ahead=0,
                        est_wait=0,
                        link=next_link,
                    )
                ],
            )
            next_patient.notified_next_at = now_utc
            alerts.append(
                QueueAlertItem(
                    token_id=next_patient.id,
                    token_number=next_patient.token_number,
                    customer_name=next_patient.customer_name,
                    customer_phone=next_patient.customer_phone,
                    alert_type="your_turn",
                    people_ahead=0,
                    message_text=msg,
                    wa_me_url=wa_url,
                    sent_via_cloud_api=sent,
                )
            )

        # Notify remaining waiting patients who are `near_ahead` (e.g. 1) or `far_ahead` (e.g. 3) away.
        for idx, patient in enumerate(waiting, start=1):
            if patient.token_number is None:
                continue
            ahead_tokens = [next_patient, *waiting[: idx - 1]]
            est_mins = estimate_wait_minutes(ahead_tokens, avg_min)
            if idx == near_ahead and patient.notified_next_at is None:
                msg = (
                    f"⏳ *Token #{patient.token_number}*: You are next ({idx} ahead, ~{est_mins} min) "
                    f"at *{tenant.business_name}*. Please be near reception."
                )
                sent, wa_url = await dispatch_queue_whatsapp(
                    tenant, patient.customer_phone, msg, whatsapp_client=whatsapp_client
                )
                patient_link = _tracker_link(
                    tenant,
                    web_base_url,
                    session_key=patient.session_key,
                    phone=patient.customer_phone,
                    source=patient.source,
                )
                _record_lead_chat_message(
                    db,
                    tenant_id=tenant.id,
                    lead_id=patient.lead_id,
                    content=msg,
                    attachments=[
                        _build_token_card(
                            tenant,
                            patient,
                            session_label=session["label"],
                            people_ahead=idx,
                            est_wait=est_mins,
                            link=patient_link,
                        )
                    ],
                )
                patient.notified_next_at = now_utc
                alerts.append(
                    QueueAlertItem(
                        token_id=patient.id,
                        token_number=patient.token_number,
                        customer_name=patient.customer_name,
                        customer_phone=patient.customer_phone,
                        alert_type="your_turn",
                        people_ahead=idx,
                        message_text=msg,
                        wa_me_url=wa_url,
                        sent_via_cloud_api=sent,
                    )
                )
            elif idx == far_ahead and patient.notified_approaching_at is None:
                unit = "person" if idx == 1 else "people"
                msg = (
                    f"🚶 *Token #{patient.token_number}*: {idx} {unit} ahead of you "
                    f"(~{est_mins} min) at *{tenant.business_name}*. Please start heading over."
                )
                sent, wa_url = await dispatch_queue_whatsapp(
                    tenant, patient.customer_phone, msg, whatsapp_client=whatsapp_client
                )
                patient_link = _tracker_link(
                    tenant,
                    web_base_url,
                    session_key=patient.session_key,
                    phone=patient.customer_phone,
                    source=patient.source,
                )
                _record_lead_chat_message(
                    db,
                    tenant_id=tenant.id,
                    lead_id=patient.lead_id,
                    content=msg,
                    attachments=[
                        _build_token_card(
                            tenant,
                            patient,
                            session_label=session["label"],
                            people_ahead=idx,
                            est_wait=est_mins,
                            link=patient_link,
                        )
                    ],
                )
                patient.notified_approaching_at = now_utc
                alerts.append(
                    QueueAlertItem(
                        token_id=patient.id,
                        token_number=patient.token_number,
                        customer_name=patient.customer_name,
                        customer_phone=patient.customer_phone,
                        alert_type="approaching",
                        people_ahead=idx,
                        message_text=msg,
                        wa_me_url=wa_url,
                        sent_via_cloud_api=sent,
                    )
                )

    await db.flush()
    snapshot = await get_queue_snapshot(db, tenant, queue_date=q_date, session_key=s_key)
    return snapshot, alerts


async def set_token_status(
    db: AsyncSession,
    tenant: Tenant,
    token_id: uuid.UUID,
    new_status: QueueTokenStatus,
) -> QueueToken:
    stmt = select(QueueToken).where(
        QueueToken.id == token_id,
        QueueToken.tenant_id == tenant.id,
    )
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None or row.tenant_id != tenant.id:
        raise LookupError("Token not found.")
    row.status = new_status.value
    if new_status == QueueTokenStatus.CANCELLED and row.lead_id is not None:
        _record_lead_chat_message(
            db,
            tenant_id=tenant.id,
            lead_id=row.lead_id,
            content=(
                f"Your appointment request at {tenant.business_name} could not be accepted. "
                "Please message us here to pick another time."
            ),
        )
    await db.flush()
    return row


def _fmt_hhmm_12h(hhmm: str) -> str:
    """Convert 'HH:MM' 24-hour string into 12-hour AM/PM clock (e.g. '5:00 PM')."""
    try:
        hour_s, minute_s = hhmm.strip().split(":", 1)
        hour = int(hour_s)
        minute = int(minute_s)
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            return hhmm
        suffix = "AM" if hour < 12 else "PM"
        hour_12 = hour % 12 or 12
        return f"{hour_12}:{minute:02d} {suffix}"
    except (ValueError, AttributeError):
        return hhmm


async def summarize_queue_for_ai(db: AsyncSession, tenant: Tenant) -> str:
    """Build a factual live queue summary string for Agent 3 / Critic grounding."""
    snap = await get_queue_snapshot(db, tenant)
    sessions_text = ", ".join(
        f"{s['label']} ({_fmt_hhmm_12h(s['start'])}–{_fmt_hhmm_12h(s['end'])})" for s in snap.sessions
    )
    now_num = (
        f"#{snap.now_serving.token_number}"
        if snap.now_serving and snap.now_serving.token_number is not None
        else "none yet"
    )
    waiting_count = len(snap.waiting)
    est_wait = compute_queue_est_wait(snap)
    paused_note = " Queue is currently PAUSED." if snap.queue_paused else ""
    return (
        f"Live Token Queue for {tenant.business_name} ({snap.queue_date.isoformat()}): "
        f"Current session is {snap.session_label}. Sessions: {sessions_text}. "
        f"Now serving: {now_num}. Customers waiting: {waiting_count} (~{est_wait} min wait, "
        f"~{snap.avg_token_minutes} min/customer). Tokens are assigned after receptionist approval.{paused_note}"
    )
