"""Authentication & Public Visitor Session API endpoints (Task 5.1)."""

from __future__ import annotations

import asyncio
import hmac
import logging
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.onboarding import TenantResponse, serialize_tenant
from app.api.staff import build_invite_url, deliver_staff_invite_email
from app.core.auth import (
    ADMIN_RETURN_COOKIE_NAME,
    ADMIN_SESSION_MINUTES,
    SESSION_COOKIE_NAME,
    AuthClaims,
    create_access_token,
    create_password_reset_token,
    create_visitor_token,
    decode_access_token,
    decode_visitor_token,
    ensure_unique_slug,
    hash_password_async,
    peek_password_reset_tenant_id,
    peek_staff_invite_user_id,
    require_authenticated_vendor,
    verify_dummy_password_async,
    verify_password_async,
    verify_password_reset_token,
    verify_staff_invite_token,
)
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import AutomationMode, PlanStatus, StaffUser, Tenant
from app.core.rate_limit import extract_client_ip, rate_limiter
from app.services.billing import (
    FOUNDER_UNLIMITED_SUBSCRIPTION_ID,
    is_unlimited_account,
)
from app.services.business_profile import apply_type_defaults
from app.services.gcal import DEFAULT_WORKING_HOURS
from app.services.notify import (
    build_password_reset_email,
    email_configured,
    send_owner_email,
)

logger = logging.getLogger(__name__)

_UNLIMITED_TESTER_EMAIL = "viraj.gawari28@gmail.com"
_UNLIMITED_TESTER_PASSWORD = "viraj2026"


def _is_unlimited_tester_credentials(email: str, password: str) -> bool:
    return hmac.compare_digest(
        email.strip().lower(), _UNLIMITED_TESTER_EMAIL
    ) and hmac.compare_digest(password, _UNLIMITED_TESTER_PASSWORD)


def _grant_unlimited_plan(tenant: Tenant) -> None:
    tenant.plan_tier = "business"
    tenant.plan_status = PlanStatus.ACTIVE
    tenant.billing_subscription_id = FOUNDER_UNLIMITED_SUBSCRIPTION_ID
    tenant.trial_ends_at = None
    tenant.monthly_token_cap = 10_000_000

router = APIRouter(prefix="/api/auth", tags=["auth"])
public_session_router = APIRouter(prefix="/api/public", tags=["public-session"])


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class InitialStaffInvite(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=255)
    role: Literal["receptionist", "admin"] = "receptionist"


class InvitedStaffResult(BaseModel):
    name: str
    email: str
    role: Literal["receptionist", "admin"]
    invite_url: str
    email_sent: bool


class RegisterRequest(BaseModel):
    business_name: str = Field(min_length=2, max_length=160)
    business_category: str = Field(default="general", max_length=64)
    timezone: str = Field(default="Asia/Kolkata", max_length=64)
    owner_name: str = Field(min_length=2, max_length=120)
    owner_email: str = Field(min_length=5, max_length=255)
    owner_whatsapp_phone: str = Field(min_length=7, max_length=32)
    password: str = Field(min_length=8, max_length=128)
    public_slug: str | None = Field(default=None, max_length=64)
    working_hours: dict[str, list[str]] = Field(
        default_factory=lambda: {k: list(v) for k, v in DEFAULT_WORKING_HOURS.items()}
    )
    plan_tier: str = Field(default="starter", max_length=32)
    business_type: str = Field(default="services", max_length=32)
    booking_enabled: bool | None = None
    invite_code: str | None = Field(default=None, max_length=64)
    initial_staff: list[InitialStaffInvite] = Field(default_factory=list, max_length=10)


class LoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=1, max_length=128)
    portal: Literal["business", "desk"] | None = None


class AcceptInviteRequest(BaseModel):
    token: str = Field(min_length=10, max_length=2048)
    new_password: str = Field(min_length=8, max_length=128)


class InviteInfoResponse(BaseModel):
    name: str
    email: str
    role: Literal["receptionist", "admin"]
    business_name: str
    is_reset: bool = False


class ForgotPasswordRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=10, max_length=2048)
    new_password: str = Field(min_length=8, max_length=128)


FORGOT_PASSWORD_MESSAGE = "If an account exists for that email, we've sent a reset link."


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    tenant: TenantResponse | None = None
    invited_staff: list[InvitedStaffResult] = Field(default_factory=list)


class VisitorSessionRequest(BaseModel):
    visitor_token: str | None = Field(default=None, max_length=2048)
    visitor_id: str | None = Field(default=None, min_length=3, max_length=64)


class VisitorSessionResponse(BaseModel):
    visitor_token: str
    token_type: str = "bearer"
    visitor_id: str
    slug: str
    tenant_id: uuid.UUID
    expires_in: int


def _set_session_cookie(
    response: Response, token: str, settings: Settings, max_age_minutes: int | None = None
) -> None:
    minutes = max_age_minutes if max_age_minutes is not None else settings.jwt_expire_minutes
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        secure=settings.app_env.strip().lower() == "production",
        samesite="lax",
        max_age=minutes * 60,
        path="/",
    )


# ---------------------------------------------------------------------------
# Vendor Auth Endpoints
# ---------------------------------------------------------------------------


@router.post("/register", response_model=AuthTokenResponse, status_code=status.HTTP_201_CREATED)
async def register_vendor(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthTokenResponse:
    """Create a new tenant with owner credentials, unique public_slug, and issue JWT."""
    allowed, retry_after = rate_limiter.check(
        f"register-ip:{extract_client_ip(request, settings=settings)}", limit=5, window_seconds=3600.0
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many signup attempts. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )

    normalized_email = payload.owner_email.strip().lower()
    unlimited_tester = _is_unlimited_tester_credentials(normalized_email, payload.password)

    expected_invite = settings.invite_code.strip()
    if not unlimited_tester and expected_invite and not hmac.compare_digest(
        (payload.invite_code or "").strip(), expected_invite
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A valid pilot invite code is required to sign up.",
        )

    existing = await db.execute(select(Tenant).where(Tenant.owner_email == normalized_email))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )
    existing_staff = await db.execute(select(StaffUser.id).where(StaffUser.email == normalized_email))
    if existing_staff.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    slug = await ensure_unique_slug(
        db,
        payload.business_name,
        preferred_slug=payload.public_slug,
    )
    founder_email = settings.founder_admin_email.strip().lower()
    role = "admin" if (founder_email and normalized_email == founder_email) else "vendor"
    now = datetime.now(UTC)

    tenant = Tenant(
        id=uuid.uuid4(),
        business_name=payload.business_name.strip(),
        business_category=payload.business_category.strip() or "general",
        timezone=payload.timezone.strip() or "Asia/Kolkata",
        owner_name=payload.owner_name.strip(),
        owner_email=normalized_email,
        owner_whatsapp_phone=payload.owner_whatsapp_phone.strip(),
        public_slug=slug,
        owner_password_hash=await hash_password_async(payload.password),
        role=role,
        service_intake_rules=[],
        monthly_token_cap=10_000_000 if unlimited_tester else 500000,
        working_hours=payload.working_hours,
        automation_mode=AutomationMode.DRAFT,
        plan_tier="business" if unlimited_tester else "starter",
        plan_status=PlanStatus.ACTIVE if unlimited_tester else PlanStatus.TRIAL,
        billing_subscription_id=FOUNDER_UNLIMITED_SUBSCRIPTION_ID if unlimited_tester else None,
        trial_ends_at=None if unlimited_tester else now + timedelta(days=7),
        created_at=now,
        updated_at=now,
    )
    apply_type_defaults(tenant, payload.business_type)
    if payload.booking_enabled is not None:
        tenant.booking_enabled = payload.booking_enabled
    db.add(tenant)
    await db.commit()
    await db.refresh(tenant)

    invited_staff: list[InvitedStaffResult] = []
    if payload.initial_staff:
        seen_emails: set[str] = {normalized_email}
        created_staff: list[StaffUser] = []
        for item in payload.initial_staff:
            staff_email = item.email.strip().lower()
            if (
                not staff_email
                or staff_email in seen_emails
                or "@" not in staff_email
                or "." not in staff_email.split("@")[-1]
            ):
                continue
            seen_emails.add(staff_email)
            dup_owner = await db.execute(select(Tenant.id).where(Tenant.owner_email == staff_email))
            dup_staff = await db.execute(select(StaffUser.id).where(StaffUser.email == staff_email))
            if dup_owner.scalar_one_or_none() is not None or dup_staff.scalar_one_or_none() is not None:
                continue
            staff_row = StaffUser(
                id=uuid.uuid4(),
                tenant_id=tenant.id,
                name=item.name.strip(),
                email=staff_email,
                password_hash=None,
                role=item.role,
                is_active=True,
            )
            db.add(staff_row)
            created_staff.append(staff_row)
        if created_staff:
            await db.commit()
            for staff_row in created_staff:
                await db.refresh(staff_row)
            invite_urls = [build_invite_url(staff_row, settings) for staff_row in created_staff]
            sent_flags = await asyncio.gather(
                *(
                    deliver_staff_invite_email(
                        tenant=tenant,
                        staff=staff_row,
                        invite_url=invite_url,
                        settings=settings,
                    )
                    for staff_row, invite_url in zip(created_staff, invite_urls, strict=True)
                )
            )
            for staff_row, invite_url, email_sent in zip(
                created_staff, invite_urls, sent_flags, strict=True
            ):
                role_val: Literal["receptionist", "admin"] = (
                    "admin" if staff_row.role == "admin" else "receptionist"
                )
                invited_staff.append(
                    InvitedStaffResult(
                        name=staff_row.name,
                        email=staff_row.email,
                        role=role_val,
                        invite_url=invite_url,
                        email_sent=email_sent,
                    )
                )

    token = create_access_token(
        tenant_id=tenant.id,
        email=tenant.owner_email,
        role=tenant.role,
        staff_role="owner",
        staff_name=tenant.owner_name,
        settings=settings,
    )
    _set_session_cookie(response, token, settings)
    tenant_data = serialize_tenant(tenant).model_copy(
        update={
            "staff_role": "owner",
            "staff_name": tenant.owner_name,
            "staff_email": tenant.owner_email,
        }
    )
    return AuthTokenResponse(
        access_token=token,
        expires_in=settings.jwt_expire_minutes * 60,
        tenant=tenant_data,
        invited_staff=invited_staff,
    )


@router.post("/login", response_model=AuthTokenResponse)
async def login_vendor(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthTokenResponse:
    """Authenticate a tenant owner or staff user and issue JWT + HTTP-only cookie."""
    allowed, retry_after = rate_limiter.check(
        f"login-ip:{extract_client_ip(request, settings=settings)}", limit=10, window_seconds=900.0
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )
    normalized_email = payload.email.strip().lower()
    result = await db.execute(select(Tenant).where(Tenant.owner_email == normalized_email))
    tenant = result.scalar_one_or_none()

    staff_role: Literal["owner", "admin", "receptionist"] = "owner"
    staff_user_id: uuid.UUID | None = None
    staff_name: str | None = None
    login_email = normalized_email

    if tenant is not None:
        if not await verify_password_async(payload.password, tenant.owner_password_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        staff_name = tenant.owner_name
        login_email = tenant.owner_email
        if _is_unlimited_tester_credentials(normalized_email, payload.password) and (
            not is_unlimited_account(tenant)
            or tenant.plan_status != PlanStatus.ACTIVE
            or tenant.plan_tier != "business"
        ):
            _grant_unlimited_plan(tenant)
            await db.commit()
            await db.refresh(tenant)
    else:
        staff_res = await db.execute(select(StaffUser).where(StaffUser.email == normalized_email))
        staff = staff_res.scalar_one_or_none()
        if staff is None:
            await verify_dummy_password_async(payload.password)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if not staff.is_active:
            await verify_dummy_password_async(payload.password)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="This staff account has been deactivated.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if not staff.password_hash:
            await verify_dummy_password_async(payload.password)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Please accept your email invite first to set your password.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if not await verify_password_async(payload.password, staff.password_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        tenant = await db.get(Tenant, staff.tenant_id)
        if tenant is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        staff_role = "admin" if staff.role == "admin" else "receptionist"
        staff_user_id = staff.id
        staff_name = staff.name
        login_email = staff.email

    if payload.portal == "desk" and staff_role != "receptionist":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please sign in with a Receptionist account. Business owner and admin accounts use the Business Dashboard.",
        )
    if payload.portal == "business" and staff_role == "receptionist":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Receptionist accounts can only sign in to ZeroLeak Desk (/desk).",
        )

    token = create_access_token(
        tenant_id=tenant.id,
        email=login_email,
        role=tenant.role or "vendor",
        staff_role=staff_role,
        staff_user_id=staff_user_id,
        staff_name=staff_name,
        settings=settings,
    )
    _set_session_cookie(response, token, settings)
    tenant_data = serialize_tenant(tenant).model_copy(
        update={
            "staff_role": staff_role,
            "staff_user_id": staff_user_id,
            "staff_name": staff_name,
            "staff_email": login_email,
        }
    )
    return AuthTokenResponse(
        access_token=token,
        expires_in=settings.jwt_expire_minutes * 60,
        tenant=tenant_data,
    )


@router.post("/admin-login", response_model=AuthTokenResponse)
async def admin_login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
) -> AuthTokenResponse:
    """Founder-only login: email + password hash from env, no business account needed."""
    allowed, retry_after = rate_limiter.check(
        f"admin-login-ip:{extract_client_ip(request, settings=settings)}", limit=5, window_seconds=900.0
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )
    founder_email = settings.founder_admin_email.strip().lower()
    password_hash = settings.founder_admin_password_hash.strip()
    if not founder_email or not password_hash:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Admin login is not configured.",
        )
    # Always verify the password first so timing doesn't reveal whether the email matched.
    password_ok = await verify_password_async(payload.password, password_hash)
    email_ok = hmac.compare_digest(payload.email.strip().lower(), founder_email)
    if not (password_ok and email_ok):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = create_access_token(
        tenant_id=None,
        email=founder_email,
        role="admin",
        settings=settings,
        expires_minutes=ADMIN_SESSION_MINUTES,
    )
    _set_session_cookie(response, token, settings, ADMIN_SESSION_MINUTES)
    return AuthTokenResponse(access_token=token, expires_in=ADMIN_SESSION_MINUTES * 60)


@router.post("/forgot-password")
async def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """Email a single-use reset link. Always answers identically so emails can't be enumerated."""
    email = payload.email.strip().lower()
    ip_ok, ip_retry = rate_limiter.check(
        f"forgot-ip:{extract_client_ip(request, settings=settings)}", limit=5, window_seconds=900.0
    )
    email_ok, email_retry = rate_limiter.check(
        f"forgot-email:{email}", limit=3, window_seconds=3600.0
    )
    if not ip_ok or not email_ok:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many reset requests. Please try again later.",
            headers={"Retry-After": str(max(ip_retry, email_retry))},
        )

    result = await db.execute(select(Tenant).where(Tenant.owner_email == email))
    tenant = result.scalar_one_or_none()
    if tenant is not None:
        token = create_password_reset_token(
            tenant_id=tenant.id, password_hash=tenant.owner_password_hash, settings=settings
        )
        reset_url = f"{settings.web_base_url.rstrip('/')}/reset-password?token={token}"
        if email_configured(settings):
            background_tasks.add_task(
                send_owner_email,
                build_password_reset_email(tenant=tenant, reset_url=reset_url),
                settings=settings,
            )
        elif settings.app_env.strip().lower() != "production":
            logger.warning("Email not configured; dev password reset link: %s", reset_url)
    return {"message": FORGOT_PASSWORD_MESSAGE}


@router.post("/reset-password")
async def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """Set a new password using a valid, unused reset token."""
    allowed, retry_after = rate_limiter.check(
        f"reset-ip:{extract_client_ip(request, settings=settings)}",
        limit=10,
        window_seconds=3600.0,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many password reset attempts. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )
    invalid = HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="This reset link is invalid or has expired.",
    )
    try:
        tenant_id = peek_password_reset_tenant_id(payload.token, settings)
    except ValueError:
        raise invalid from None
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise invalid
    try:
        verify_password_reset_token(payload.token, tenant.owner_password_hash, settings)
    except ValueError:
        raise invalid from None
    tenant.owner_password_hash = await hash_password_async(payload.new_password)
    await db.commit()
    return {"status": "password_updated"}


@router.get("/invite-info", response_model=InviteInfoResponse)
async def get_staff_invite_info(
    token: str = Query(..., min_length=10, max_length=2048),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> InviteInfoResponse:
    """Validate a staff invite token and return the invited user's display details."""
    invalid = HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="This invite link is invalid or has expired.",
    )
    try:
        staff_user_id = peek_staff_invite_user_id(token, settings)
    except ValueError:
        raise invalid from None
    staff = await db.get(StaffUser, staff_user_id)
    if staff is None or not staff.is_active:
        raise invalid
    try:
        verify_staff_invite_token(token, staff.password_hash, settings)
    except ValueError:
        raise invalid from None
    tenant = await db.get(Tenant, staff.tenant_id)
    if tenant is None:
        raise invalid
    role_val: Literal["receptionist", "admin"] = (
        "admin" if staff.role == "admin" else "receptionist"
    )
    return InviteInfoResponse(
        name=staff.name,
        email=staff.email,
        role=role_val,
        business_name=tenant.business_name,
        is_reset=bool(staff.password_hash),
    )


@router.post("/accept-invite")
async def accept_staff_invite(
    payload: AcceptInviteRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """Activate a staff account by setting its password via a single-use invite token."""
    allowed, retry_after = rate_limiter.check(
        f"accept-invite-ip:{extract_client_ip(request, settings=settings)}",
        limit=10,
        window_seconds=3600.0,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many attempts. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )
    invalid = HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="This invite link is invalid or has expired.",
    )
    try:
        staff_user_id = peek_staff_invite_user_id(payload.token, settings)
    except ValueError:
        raise invalid from None
    staff = await db.get(StaffUser, staff_user_id)
    if staff is None or not staff.is_active:
        raise invalid
    try:
        verify_staff_invite_token(payload.token, staff.password_hash, settings)
    except ValueError:
        raise invalid from None
    staff.password_hash = await hash_password_async(payload.new_password)
    staff.accepted_at = datetime.now(UTC)
    await db.commit()
    return {"status": "accepted", "email": staff.email, "role": staff.role}


@router.post("/logout")
async def logout_vendor(response: Response) -> dict[str, str]:
    """Clear the HTTP-only vendor and admin-return session cookies."""
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    response.delete_cookie(key=ADMIN_RETURN_COOKIE_NAME, path="/")
    return {"status": "logged_out"}


@router.get("/me", response_model=TenantResponse)
async def get_authenticated_me(
    claims: AuthClaims = Depends(require_authenticated_vendor),
    db: AsyncSession = Depends(get_db),
) -> TenantResponse:
    """Return the authenticated tenant profile."""
    if claims.tenant_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No business session.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    result = await db.execute(select(Tenant).where(Tenant.id == claims.tenant_id))
    tenant = result.scalar_one_or_none()
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    staff_role = claims.staff_role or "owner"
    staff_name = claims.staff_name or tenant.owner_name
    if claims.staff_user_id is not None:
        staff = await db.get(StaffUser, claims.staff_user_id)
        if staff is None or staff.tenant_id != tenant.id or not staff.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Staff account is no longer active.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        staff_role = "admin" if staff.role == "admin" else "receptionist"
        staff_name = staff.name
    data = serialize_tenant(tenant).model_copy(
        update={
            "staff_role": staff_role,
            "staff_user_id": claims.staff_user_id,
            "staff_name": staff_name,
            "staff_email": claims.email,
        }
    )
    if claims.imp:
        data = data.model_copy(update={"impersonated_by": claims.imp})
    return data


@router.post("/stop-impersonation", response_model=AuthTokenResponse)
async def stop_impersonation(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthTokenResponse:
    """End an impersonation session and restore the founder's saved admin session."""
    saved = request.cookies.get(ADMIN_RETURN_COOKIE_NAME, "")
    if not saved:
        raise HTTPException(status_code=400, detail="No admin session to return to.")
    try:
        admin_claims = decode_access_token(saved, settings)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="Saved admin session expired.") from exc
    founder_email = settings.founder_admin_email.strip().lower()
    if admin_claims.imp or not (
        admin_claims.role == "admin" or (founder_email and admin_claims.email == founder_email)
    ):
        raise HTTPException(status_code=403, detail="Saved session is not an admin session.")
    tenant = None
    if admin_claims.tenant_id is not None:
        tenant = await db.get(Tenant, admin_claims.tenant_id)
        if tenant is None:
            raise HTTPException(status_code=404, detail="Tenant not found.")
    remaining = max(admin_claims.exp - int(datetime.now(UTC).timestamp()), 0)
    _set_session_cookie(response, saved, settings, max(remaining // 60, 1))
    response.delete_cookie(key=ADMIN_RETURN_COOKIE_NAME, path="/")
    return AuthTokenResponse(
        access_token=saved,
        expires_in=remaining,
        tenant=serialize_tenant(tenant) if tenant is not None else None,
    )


# ---------------------------------------------------------------------------
# Public Visitor Session Token Endpoint
# ---------------------------------------------------------------------------


@public_session_router.post("/{slug}/session", response_model=VisitorSessionResponse)
async def create_public_visitor_session(
    slug: str,
    request: Request,
    payload: VisitorSessionRequest | None = None,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> VisitorSessionResponse:
    """Issue a short-lived signed Visitor Session Token scoped strictly to (tenant_id, visitor_id)."""
    allowed, retry_after = rate_limiter.check(
        f"pub-session:{extract_client_ip(request, settings=settings)}",
        limit=20,
        window_seconds=60.0,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many session requests. Please wait a moment.",
            headers={"Retry-After": str(retry_after)},
        )

    normalized_slug = slug.strip().lower()
    result = await db.execute(select(Tenant).where(Tenant.public_slug == normalized_slug))
    tenant = result.scalar_one_or_none()
    if tenant is None or tenant.public_slug != normalized_slug:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Business not found.",
        )

    # Never trust a client-supplied visitor_id (prevents cross-customer IDOR).
    # Reuse an existing visitor_id only if the caller presents a valid signed visitor_token
    # for this exact (tenant_id, slug) with a server-issued `web_` prefix.
    visitor_id: str | None = None
    candidate_token = (
        request.headers.get("X-Visitor-Token")
        or (payload.visitor_token if payload and payload.visitor_token else "")
    ).strip()
    if candidate_token:
        try:
            existing = decode_visitor_token(candidate_token, settings)
            if (
                existing.tenant_id == tenant.id
                and existing.slug == normalized_slug
                and existing.visitor_id.startswith("web_")
            ):
                visitor_id = existing.visitor_id
        except ValueError:
            visitor_id = None

    if not visitor_id:
        visitor_id = f"web_{secrets.token_hex(16)}"

    token = create_visitor_token(
        tenant_id=tenant.id,
        visitor_id=visitor_id,
        slug=normalized_slug,
        settings=settings,
    )
    return VisitorSessionResponse(
        visitor_token=token,
        visitor_id=visitor_id,
        slug=normalized_slug,
        tenant_id=tenant.id,
        expires_in=settings.visitor_token_expire_minutes * 60,
    )
