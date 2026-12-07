"""Built-in JWT authentication, password hashing, slug generation & RBAC dependencies (Task 5.1)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.models import Tenant

SESSION_COOKIE_NAME = "zeroleak_session"
ADMIN_RETURN_COOKIE_NAME = "zeroleak_admin_return"
ADMIN_SESSION_MINUTES = 720  # standalone founder admin sessions last 12 h
PBKDF2_ITERATIONS = 600_000
_PBKDF2_SEMAPHORE = asyncio.Semaphore(4)
_DUMMY_PASSWORD_HASH = f"pbkdf2_sha256${PBKDF2_ITERATIONS}${'A' * 24}${'A' * 44}"
_SLUG_RE = re.compile(r"[^a-z0-9]+")

_bearer_scheme = HTTPBearer(auto_error=False)


# ---------------------------------------------------------------------------
# Claims Models
# ---------------------------------------------------------------------------


class AuthClaims(BaseModel):
    sub: str
    tenant_id: uuid.UUID | None = None  # None only for the standalone founder admin session
    email: str
    role: Literal["vendor", "admin"] = "vendor"
    staff_role: Literal["owner", "admin", "receptionist"] = "owner"
    staff_user_id: uuid.UUID | None = None
    staff_name: str | None = None
    token_type: Literal["vendor"] = "vendor"
    imp: str | None = None  # admin email when this session is an impersonation
    iat: int
    exp: int


class VisitorClaims(BaseModel):
    sub: str
    tenant_id: uuid.UUID
    visitor_id: str
    slug: str
    token_type: Literal["visitor"] = "visitor"
    iat: int
    exp: int


# ---------------------------------------------------------------------------
# Password Hashing (PBKDF2-SHA256)
# ---------------------------------------------------------------------------


def hash_password(password: str) -> str:
    """Hash a plaintext password using salted PBKDF2-HMAC-SHA256."""
    if not password or len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    salt_b64 = base64.urlsafe_b64encode(salt).decode("ascii")
    dk_b64 = base64.urlsafe_b64encode(dk).decode("ascii")
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt_b64}${dk_b64}"


def verify_password(password: str, stored_hash: str | None) -> bool:
    """Verify a plaintext password against a stored PBKDF2-SHA256 hash."""
    if not password or not stored_hash:
        return False
    try:
        scheme, iter_str, salt_b64, expected_b64 = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        salt = base64.urlsafe_b64decode(salt_b64.encode("ascii"))
        expected = base64.urlsafe_b64decode(expected_b64.encode("ascii"))
    except (ValueError, TypeError):
        return False
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(derived, expected)


async def hash_password_async(password: str) -> str:
    """Run PBKDF2 hashing in a bounded worker thread so it never blocks the event loop."""
    async with _PBKDF2_SEMAPHORE:
        return await asyncio.to_thread(hash_password, password)


async def verify_password_async(password: str, stored_hash: str | None) -> bool:
    """Run PBKDF2 verification in a bounded worker thread so it never blocks the event loop."""
    async with _PBKDF2_SEMAPHORE:
        return await asyncio.to_thread(verify_password, password, stored_hash)


async def verify_dummy_password_async(password: str) -> None:
    """Equalize timing when a user record is not found."""
    await verify_password_async(password, _DUMMY_PASSWORD_HASH)


# ---------------------------------------------------------------------------
# Public Slug Generation
# ---------------------------------------------------------------------------


def generate_slug(business_name: str) -> str:
    """Convert a business name into a URL-safe lowercase slug."""
    cleaned = _SLUG_RE.sub("-", business_name.strip().lower()).strip("-")
    if not cleaned:
        return f"business-{secrets.token_hex(3)}"
    return cleaned[:64].strip("-")


async def ensure_unique_slug(
    db: AsyncSession,
    business_name: str,
    *,
    preferred_slug: str | None = None,
    exclude_tenant_id: uuid.UUID | None = None,
) -> str:
    """Generate a unique `tenants.public_slug`, appending a numeric suffix on collision."""
    base = generate_slug(preferred_slug or business_name)
    candidate = base
    for suffix in range(2, 52):
        stmt = select(Tenant).where(Tenant.public_slug == candidate)
        res = await db.execute(stmt)
        existing = res.scalar_one_or_none()
        if (
            existing is None
            or existing.public_slug != candidate
            or (exclude_tenant_id and existing.id == exclude_tenant_id)
        ):
            return candidate
        candidate = f"{base[:56]}-{suffix}"
    return f"{base[:50]}-{secrets.token_hex(3)}"


# ---------------------------------------------------------------------------
# Minimal RFC 7519 HS256 JWT Helpers (Zero External Dependencies)
# ---------------------------------------------------------------------------


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * ((4 - len(segment) % 4) % 4)
    return base64.urlsafe_b64decode((segment + padding).encode("ascii"))


def _jwt_encode(payload: dict[str, Any], secret: str) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    header_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64url_encode(sig)}"


def _jwt_decode(token: str, secret: str) -> dict[str, Any]:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            raise ValueError("Malformed JWT")
        header_b64, payload_b64, sig_b64 = parts
        header = json.loads(_b64url_decode(header_b64))
        if header.get("alg") != "HS256":
            raise ValueError("Unsupported JWT algorithm")
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
        provided_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, provided_sig):
            raise ValueError("Invalid JWT signature")
        payload = json.loads(_b64url_decode(payload_b64))
        if not isinstance(payload, dict):
            raise ValueError("Invalid JWT payload")
        exp = int(payload.get("exp", 0))
        if exp <= int(datetime.now(UTC).timestamp()):
            raise ValueError("JWT expired")
        return payload
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Invalid JWT") from exc


def create_access_token(
    *,
    tenant_id: uuid.UUID | None,
    email: str,
    role: str = "vendor",
    staff_role: Literal["owner", "admin", "receptionist"] = "owner",
    staff_user_id: uuid.UUID | None = None,
    staff_name: str | None = None,
    settings: Settings | None = None,
    expires_minutes: int | None = None,
    impersonated_by: str | None = None,
) -> str:
    """Create an HS256 JWT for an authenticated vendor owner, staff member, or founder admin."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    ttl = expires_minutes if expires_minutes is not None else cfg.jwt_expire_minutes
    exp = now + timedelta(minutes=ttl)
    normalized_role = "admin" if role == "admin" else "vendor"
    if tenant_id is None:
        if normalized_role != "admin" or impersonated_by:
            raise ValueError("Only a plain admin session may have no tenant.")
    payload: dict[str, Any] = {
        "sub": str(tenant_id) if tenant_id else "founder-admin",
        "tenant_id": str(tenant_id) if tenant_id else None,
        "email": email.strip().lower(),
        "role": normalized_role,
        "staff_role": staff_role,
        "staff_user_id": str(staff_user_id) if staff_user_id else None,
        "staff_name": staff_name,
        "token_type": "vendor",
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    if impersonated_by:
        # Impersonation sessions are always plain vendor sessions.
        payload["role"] = "vendor"
        payload["staff_role"] = "owner"
        payload["staff_user_id"] = None
        payload["staff_name"] = None
        payload["imp"] = impersonated_by.strip().lower()
    return _jwt_encode(payload, cfg.secret_key)


PASSWORD_RESET_TTL_MINUTES = 30
STAFF_INVITE_TTL_HOURS = 72


def _password_fingerprint(password_hash: str | None) -> str:
    return hashlib.sha256((password_hash or "").encode("utf-8")).hexdigest()[:16]


def create_password_reset_token(
    *, tenant_id: uuid.UUID, password_hash: str | None, settings: Settings | None = None
) -> str:
    """Stateless single-use reset token: bound to the current password hash, so it dies on change."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": str(tenant_id),
        "token_type": "pwreset",
        "pwh": _password_fingerprint(password_hash),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=PASSWORD_RESET_TTL_MINUTES)).timestamp()),
    }
    return _jwt_encode(payload, cfg.secret_key)


def create_gcal_oauth_state(
    tenant_id: uuid.UUID, settings: Settings | None = None
) -> str:
    """Create a short-lived signed OAuth state token bound to a tenant_id."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": str(tenant_id),
        "token_type": "gcal_oauth",
        "nonce": secrets.token_hex(8),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=15)).timestamp()),
    }
    return _jwt_encode(payload, cfg.secret_key)


def verify_gcal_oauth_state(state: str, settings: Settings | None = None) -> uuid.UUID:
    """Verify signed OAuth state token and return the bound tenant_id."""
    cfg = settings or get_settings()
    raw = _jwt_decode(state, cfg.secret_key)
    if raw.get("token_type") != "gcal_oauth":
        raise ValueError("Invalid OAuth state type.")
    return uuid.UUID(str(raw["sub"]))


def peek_password_reset_tenant_id(token: str, settings: Settings | None = None) -> uuid.UUID:
    """Validate signature/expiry/type and return the tenant id (hash binding checked separately)."""
    cfg = settings or get_settings()
    raw = _jwt_decode(token, cfg.secret_key)
    if raw.get("token_type") != "pwreset":
        raise ValueError("Not a password reset token")
    return uuid.UUID(str(raw.get("sub")))


def verify_password_reset_token(
    token: str, password_hash: str | None, settings: Settings | None = None
) -> uuid.UUID:
    """Return the tenant id if the token is valid and still matches the current password hash."""
    cfg = settings or get_settings()
    raw = _jwt_decode(token, cfg.secret_key)
    if raw.get("token_type") != "pwreset":
        raise ValueError("Not a password reset token")
    if not hmac.compare_digest(str(raw.get("pwh", "")), _password_fingerprint(password_hash)):
        raise ValueError("Reset link already used")
    return uuid.UUID(str(raw.get("sub")))


def create_staff_invite_token(
    *, staff_user_id: uuid.UUID, password_hash: str | None, settings: Settings | None = None
) -> str:
    """Stateless single-use staff invite token bound to the current password hash."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": str(staff_user_id),
        "token_type": "staff_invite",
        "pwh": _password_fingerprint(password_hash),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=STAFF_INVITE_TTL_HOURS)).timestamp()),
    }
    return _jwt_encode(payload, cfg.secret_key)


def peek_staff_invite_user_id(token: str, settings: Settings | None = None) -> uuid.UUID:
    """Validate signature/expiry/type and return the staff_user_id."""
    cfg = settings or get_settings()
    raw = _jwt_decode(token, cfg.secret_key)
    if raw.get("token_type") != "staff_invite":
        raise ValueError("Not a staff invite token")
    return uuid.UUID(str(raw.get("sub")))


def verify_staff_invite_token(
    token: str, password_hash: str | None, settings: Settings | None = None
) -> uuid.UUID:
    """Return staff_user_id if invite token is valid and still matches the current password hash."""
    cfg = settings or get_settings()
    raw = _jwt_decode(token, cfg.secret_key)
    if raw.get("token_type") != "staff_invite":
        raise ValueError("Not a staff invite token")
    if not hmac.compare_digest(str(raw.get("pwh", "")), _password_fingerprint(password_hash)):
        raise ValueError("Invite link already used")
    return uuid.UUID(str(raw.get("sub")))


def decode_access_token(token: str, settings: Settings | None = None) -> AuthClaims:
    """Decode and validate a vendor/admin JWT."""
    cfg = settings or get_settings()
    raw = _jwt_decode(token, cfg.secret_key)
    if raw.get("token_type") != "vendor":
        raise ValueError("Token is not a vendor access token")
    claims = AuthClaims.model_validate(raw)
    if claims.tenant_id is None and (claims.role != "admin" or claims.imp):
        raise ValueError("Token has no tenant")
    return claims


def create_visitor_token(
    *,
    tenant_id: uuid.UUID,
    visitor_id: str,
    slug: str,
    settings: Settings | None = None,
    expires_minutes: int | None = None,
) -> str:
    """Create a short-lived signed Visitor Session Token scoped to (tenant_id, visitor_id, slug)."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    ttl = expires_minutes if expires_minutes is not None else cfg.visitor_token_expire_minutes
    exp = now + timedelta(minutes=ttl)
    payload = {
        "sub": visitor_id,
        "tenant_id": str(tenant_id),
        "visitor_id": visitor_id,
        "slug": slug,
        "token_type": "visitor",
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    return _jwt_encode(payload, cfg.secret_key)


def decode_visitor_token(token: str, settings: Settings | None = None) -> VisitorClaims:
    """Decode and validate a public chat Visitor Session Token."""
    cfg = settings or get_settings()
    raw = _jwt_decode(token, cfg.secret_key)
    if raw.get("token_type") != "visitor":
        raise ValueError("Token is not a visitor session token")
    return VisitorClaims.model_validate(raw)


# ---------------------------------------------------------------------------
# FastAPI Auth & RBAC Dependencies
# ---------------------------------------------------------------------------


def _extract_raw_token(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None,
) -> str | None:
    if credentials is not None and credentials.credentials:
        return credentials.credentials.strip()
    cookie_val = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie_val:
        return cookie_val.strip()
    return None


async def get_optional_claims(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> AuthClaims | None:
    """Return validated AuthClaims if a token is supplied; raise 401 if supplied token is invalid."""
    raw_token = _extract_raw_token(request, credentials)
    if not raw_token:
        return None
    try:
        return decode_access_token(raw_token, settings)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired authentication token: {exc}",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


async def require_authenticated_vendor(
    claims: AuthClaims | None = Depends(get_optional_claims),
) -> AuthClaims:
    """Always require a valid vendor/admin JWT (used on /api/auth/me)."""
    if claims is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return claims


async def require_tenant_member(
    tenant_id: uuid.UUID,
    claims: AuthClaims | None = Depends(get_optional_claims),
    settings: Settings = Depends(get_settings),
) -> AuthClaims | None:
    """Enforce tenant-scoped RBAC for all tenant staff roles (owner, admin, receptionist)."""
    if claims is None:
        if settings.is_auth_enforced:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return None

    if claims.role == "admin" or claims.tenant_id == tenant_id:
        return claims

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Forbidden: token does not have access to this tenant.",
    )


async def require_tenant_owner(
    tenant_id: uuid.UUID,
    claims: AuthClaims | None = Depends(get_optional_claims),
    settings: Settings = Depends(get_settings),
) -> AuthClaims | None:
    """Enforce tenant-scoped RBAC for owners/admins; blocks receptionist-only accounts."""
    checked = await require_tenant_member(tenant_id, claims=claims, settings=settings)
    if checked is not None and checked.staff_role == "receptionist":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: receptionist accounts can only access the Reception Desk.",
        )
    return checked


async def require_founder_admin(
    claims: AuthClaims | None = Depends(get_optional_claims),
    x_admin_secret: str | None = Header(default=None, alias="X-Admin-Secret"),
    settings: Settings = Depends(get_settings),
) -> AuthClaims | None:
    """Protect /api/admin/* endpoints with founder admin role, email, or X-Admin-Secret."""
    configured_secret = settings.founder_admin_secret.strip()
    if configured_secret and x_admin_secret and hmac.compare_digest(
        x_admin_secret.strip(), configured_secret
    ):
        return claims

    if claims is not None:
        if claims.imp:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: impersonation sessions cannot access admin routes.",
            )
        founder_email = settings.founder_admin_email.strip().lower()
        if claims.role == "admin" or (founder_email and claims.email == founder_email):
            return claims
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: founder admin privileges required.",
        )

    if settings.is_auth_enforced or configured_secret:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Founder admin authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return None


async def require_visitor_session(
    slug: str,
    x_visitor_token: str | None = Header(default=None, alias="X-Visitor-Token"),
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> VisitorClaims:
    """Validate a signed Visitor Session Token for public `/api/public/{slug}/*` endpoints."""
    raw_token = (x_visitor_token or "").strip()
    if not raw_token and credentials is not None:
        raw_token = credentials.credentials.strip()
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing visitor session token.",
        )
    try:
        claims = decode_visitor_token(raw_token, settings)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired visitor session token: {exc}",
        ) from exc
    if claims.slug != slug:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Visitor session token does not match this business.",
        )
    return claims
