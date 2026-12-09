"""Customer contact-phone normalisation (Task 7.2). Stdlib only."""

from __future__ import annotations

import re
from typing import Protocol

_STRIP_RE = re.compile(r"[\s\-().]")
_E164_RE = re.compile(r"^\+\d{8,15}$")
_INDIAN_MOBILE_RE = re.compile(r"^[6-9]\d{9}$")


class _LeadLike(Protocol):
    customer_phone: str
    contact_phone: str | None


def normalize_phone(raw: str | None, default_cc: str = "+91") -> str | None:
    """Return an E.164 phone (e.g. `+919820012345`) or None when the input is not a valid number."""
    if not raw:
        return None
    s = _STRIP_RE.sub("", raw.strip())
    if not s:
        return None
    if s.startswith("00"):
        s = "+" + s[2:]
    if s.startswith("+"):
        return s if _E164_RE.match(s) else None
    if not s.isdigit():
        return None
    if s.startswith("0"):
        s = s.lstrip("0")
    if _INDIAN_MOBILE_RE.match(s):
        return f"{default_cc}{s}"
    cc_digits = default_cc.lstrip("+")
    if s.startswith(cc_digits) and _INDIAN_MOBILE_RE.match(s[len(cc_digits) :]):
        return f"+{s}"
    return None


def effective_contact_phone(lead: _LeadLike) -> str | None:
    """Best reachable phone for a lead: the captured contact phone, else an E.164 session key."""
    contact = getattr(lead, "contact_phone", None)
    if contact:
        return contact
    session_key = (lead.customer_phone or "").strip()
    if session_key.startswith("+") and _E164_RE.match(session_key):
        return session_key
    if session_key.isdigit() and 8 <= len(session_key) <= 15:
        return f"+{session_key}"
    return None
