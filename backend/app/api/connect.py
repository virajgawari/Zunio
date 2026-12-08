"""OAuth 2.1 + PKCE Website Connect & Dashboard Connected Websites API."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dashboard import _get_tenant_or_404
from app.core.auth import (
    AuthClaims,
    ensure_unique_slug,
    require_authenticated_vendor,
    require_tenant_owner,
)
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import OAuthAuthCode, Tenant, WebsiteConnection
from app.core.rate_limit import extract_client_ip, rate_limiter

oauth_router = APIRouter(prefix="/api/oauth", tags=["oauth-connect"])
websites_router = APIRouter(prefix="/api/dashboard", tags=["connected-websites"])

AUTH_CODE_TTL_MINUTES = 5


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def normalize_origin(raw: str) -> str:
    """Parse a URL or origin and return strict lowercase `scheme://netloc`."""
    cleaned = (raw or "").strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Website URL / origin is required.",
        )
    if "://" not in cleaned:
        cleaned = f"https://{cleaned}"
    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    netloc = (parsed.netloc or "").lower()
    if scheme not in ("http", "https") or not netloc or "@" in netloc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Enter a valid http:// or https:// website URL.",
        )
    return f"{scheme}://{netloc}"


def _hostname_from_origin(origin: str) -> str:
    parsed = urlparse(origin)
    return parsed.hostname or parsed.netloc or origin


def hash_token(raw: str) -> str:
    """SHA-256 hex digest for publishable keys and authorization codes."""
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def generate_publishable_key() -> tuple[str, str, str]:
    """Return `(full_key, display_prefix, sha256_hash)` for a new `zl_pk_` key."""
    full_key = f"zl_pk_{secrets.token_urlsafe(24)}"
    prefix = full_key[:14]
    return full_key, prefix, hash_token(full_key)


def verify_pkce_s256(code_verifier: str, code_challenge: str) -> bool:
    """Verify RFC 7636 PKCE S256 challenge against the submitted verifier."""
    if not code_verifier or not (43 <= len(code_verifier) <= 128):
        return False
    try:
        digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    except UnicodeEncodeError:
        return False
    computed = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return hmac.compare_digest(computed, code_challenge.strip())


def _append_query_params(url: str, params: dict[str, str]) -> str:
    parsed = urlparse(url)
    existing = dict(parse_qsl(parsed.query, keep_blank_values=True))
    existing.update(params)
    return urlunparse(parsed._replace(query=urlencode(existing)))


async def _ensure_tenant_slug(db: AsyncSession, tenant: Tenant) -> str:
    if tenant.public_slug:
        return tenant.public_slug
    slug = await ensure_unique_slug(
        db, tenant.business_name, exclude_tenant_id=tenant.id
    )
    tenant.public_slug = slug
    return slug


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class OAuthAuthorizeRequest(BaseModel):
    redirect_uri: str = Field(..., min_length=8, max_length=1000)
    code_challenge: str = Field(..., min_length=43, max_length=128)
    code_challenge_method: Literal["S256"] = "S256"
    site_name: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=500)


class OAuthAuthorizeResponse(BaseModel):
    code: str
    redirect_to: str
    state: str | None = None
    origin: str
    site_name: str
    business_name: str
    public_slug: str


class OAuthTokenRequest(BaseModel):
    code: str = Field(..., min_length=16, max_length=512)
    code_verifier: str = Field(..., min_length=43, max_length=128)
    redirect_uri: str = Field(..., min_length=8, max_length=1000)


class OAuthConnectedBusiness(BaseModel):
    tenant_id: uuid.UUID
    public_slug: str
    business_name: str
    booking_mode: str
    booking_enabled: bool
    hosted_chat_url: str
    hosted_queue_url: str


class OAuthTokenResponse(BaseModel):
    connection_id: uuid.UUID
    publishable_key: str
    publishable_key_prefix: str
    origin: str
    site_name: str
    business: OAuthConnectedBusiness


class WebsiteConnectionItem(BaseModel):
    id: uuid.UUID
    site_name: str
    origin: str
    publishable_key_prefix: str
    is_active: bool
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None
    created_at: datetime


class WebsiteConnectionListResponse(BaseModel):
    connections: list[WebsiteConnectionItem] = Field(default_factory=list)


class WebsiteConnectionCreateRequest(BaseModel):
    site_name: str = Field(..., min_length=1, max_length=120)
    origin: str = Field(..., min_length=4, max_length=500)


class WebsiteConnectionCreatedResponse(BaseModel):
    connection: WebsiteConnectionItem
    publishable_key: str


# ---------------------------------------------------------------------------
# OAuth 2.1 + PKCE Endpoints
# ---------------------------------------------------------------------------


@oauth_router.post("/authorize", response_model=OAuthAuthorizeResponse)
async def oauth_authorize(
    payload: OAuthAuthorizeRequest,
    claims: AuthClaims = Depends(require_authenticated_vendor),
    db: AsyncSession = Depends(get_db),
) -> OAuthAuthorizeResponse:
    if claims.tenant_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Log in as a business owner to connect a website.",
        )
    if claims.staff_role not in ("owner", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only business owners or admins can connect external websites.",
        )

    parsed_redirect = urlparse(payload.redirect_uri.strip())
    if (
        parsed_redirect.scheme.lower() not in ("http", "https")
        or not parsed_redirect.netloc
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="redirect_uri must be a valid http:// or https:// URL.",
        )
    origin = normalize_origin(payload.redirect_uri)
    site_name = (payload.site_name or "").strip() or _hostname_from_origin(origin)

    tenant = await _get_tenant_or_404(db, claims.tenant_id)
    if getattr(tenant, "is_suspended", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This business account is currently suspended.",
        )
    slug = await _ensure_tenant_slug(db, tenant)

    raw_code = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    auth_code = OAuthAuthCode(
        code_hash=hash_token(raw_code),
        tenant_id=tenant.id,
        site_name=site_name,
        origin=origin,
        redirect_uri=payload.redirect_uri.strip(),
        code_challenge=payload.code_challenge.strip(),
        expires_at=now + timedelta(minutes=AUTH_CODE_TTL_MINUTES),
    )
    db.add(auth_code)
    await db.commit()

    query_params: dict[str, str] = {"code": raw_code}
    if payload.state:
        query_params["state"] = payload.state
    redirect_to = _append_query_params(payload.redirect_uri.strip(), query_params)

    return OAuthAuthorizeResponse(
        code=raw_code,
        redirect_to=redirect_to,
        state=payload.state,
        origin=origin,
        site_name=site_name,
        business_name=tenant.business_name,
        public_slug=slug,
    )


@oauth_router.post("/token", response_model=OAuthTokenResponse)
async def oauth_token(
    payload: OAuthTokenRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> OAuthTokenResponse:
    ip = extract_client_ip(request, settings=settings)
    allowed, _retry = rate_limiter.check(
        f"oauth_token:{ip}", limit=30, window_seconds=60
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many token exchange attempts. Please wait a moment.",
        )

    code_row = (
        await db.execute(
            select(OAuthAuthCode).where(
                OAuthAuthCode.code_hash == hash_token(payload.code.strip())
            )
        )
    ).scalar_one_or_none()

    now = datetime.now(UTC)
    if (
        code_row is None
        or code_row.used_at is not None
        or code_row.expires_at < now
        or code_row.redirect_uri != payload.redirect_uri.strip()
        or not verify_pkce_s256(payload.code_verifier, code_row.code_challenge)
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid, expired, or already-used authorization code.",
        )

    code_row.used_at = now
    tenant = await _get_tenant_or_404(db, code_row.tenant_id)
    if getattr(tenant, "is_suspended", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This business account is currently suspended.",
        )
    slug = await _ensure_tenant_slug(db, tenant)

    # Revoke any older active connection for the exact same (tenant_id, origin)
    existing_stmt = select(WebsiteConnection).where(
        WebsiteConnection.tenant_id == tenant.id,
        WebsiteConnection.origin == code_row.origin,
        WebsiteConnection.is_active.is_(True),
    )
    for old_conn in (await db.execute(existing_stmt)).scalars().all():
        old_conn.is_active = False
        old_conn.revoked_at = now

    full_key, prefix, key_hash = generate_publishable_key()
    conn = WebsiteConnection(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        site_name=code_row.site_name,
        origin=code_row.origin,
        publishable_key_prefix=prefix,
        publishable_key_hash=key_hash,
        is_active=True,
    )
    db.add(conn)
    await db.commit()
    await db.refresh(conn)

    web_base = settings.web_base_url.rstrip("/")
    return OAuthTokenResponse(
        connection_id=conn.id,
        publishable_key=full_key,
        publishable_key_prefix=prefix,
        origin=conn.origin,
        site_name=conn.site_name,
        business=OAuthConnectedBusiness(
            tenant_id=tenant.id,
            public_slug=slug,
            business_name=tenant.business_name,
            booking_mode=getattr(tenant, "booking_mode", "time_slots") or "time_slots",
            booking_enabled=getattr(tenant, "booking_enabled", True),
            hosted_chat_url=f"{web_base}/b/{slug}",
            hosted_queue_url=f"{web_base}/q/{slug}",
        ),
    )


# ---------------------------------------------------------------------------
# Dashboard Connected Websites Management
# ---------------------------------------------------------------------------


def _serialize_connection(row: WebsiteConnection) -> WebsiteConnectionItem:
    return WebsiteConnectionItem(
        id=row.id,
        site_name=row.site_name,
        origin=row.origin,
        publishable_key_prefix=row.publishable_key_prefix,
        is_active=row.is_active,
        last_used_at=row.last_used_at,
        revoked_at=row.revoked_at,
        created_at=row.created_at,
    )


@websites_router.get(
    "/{tenant_id}/websites",
    response_model=WebsiteConnectionListResponse,
)
async def list_website_connections(
    tenant_id: uuid.UUID,
    _claims: AuthClaims | None = Depends(require_tenant_owner),
    db: AsyncSession = Depends(get_db),
) -> WebsiteConnectionListResponse:
    await _get_tenant_or_404(db, tenant_id)
    stmt = (
        select(WebsiteConnection)
        .where(WebsiteConnection.tenant_id == tenant_id)
        .order_by(WebsiteConnection.created_at.desc())
    )
    rows = (await db.execute(stmt)).scalars().all()
    return WebsiteConnectionListResponse(
        connections=[_serialize_connection(r) for r in rows]
    )


@websites_router.post(
    "/{tenant_id}/websites",
    response_model=WebsiteConnectionCreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_website_connection(
    tenant_id: uuid.UUID,
    payload: WebsiteConnectionCreateRequest,
    _claims: AuthClaims | None = Depends(require_tenant_owner),
    db: AsyncSession = Depends(get_db),
) -> WebsiteConnectionCreatedResponse:
    tenant = await _get_tenant_or_404(db, tenant_id)
    origin = normalize_origin(payload.origin)
    await _ensure_tenant_slug(db, tenant)

    full_key, prefix, key_hash = generate_publishable_key()
    conn = WebsiteConnection(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        site_name=payload.site_name.strip(),
        origin=origin,
        publishable_key_prefix=prefix,
        publishable_key_hash=key_hash,
        is_active=True,
    )
    db.add(conn)
    await db.commit()
    await db.refresh(conn)
    return WebsiteConnectionCreatedResponse(
        connection=_serialize_connection(conn),
        publishable_key=full_key,
    )


@websites_router.delete(
    "/{tenant_id}/websites/{connection_id}",
    response_model=WebsiteConnectionItem,
)
async def revoke_website_connection(
    tenant_id: uuid.UUID,
    connection_id: uuid.UUID,
    _claims: AuthClaims | None = Depends(require_tenant_owner),
    db: AsyncSession = Depends(get_db),
) -> WebsiteConnectionItem:
    await _get_tenant_or_404(db, tenant_id)
    stmt = select(WebsiteConnection).where(
        WebsiteConnection.id == connection_id,
        WebsiteConnection.tenant_id == tenant_id,
    )
    conn = (await db.execute(stmt)).scalar_one_or_none()
    if conn is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Website connection not found.",
        )
    if conn.is_active:
        conn.is_active = False
        conn.revoked_at = datetime.now(UTC)
        await db.commit()
        await db.refresh(conn)
    return _serialize_connection(conn)
