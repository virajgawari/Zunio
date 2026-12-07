"""Tenant-scoped staff management endpoints (Receptionist & Admin accounts)."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import (
    AuthClaims,
    create_staff_invite_token,
    require_tenant_owner,
)
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import StaffUser, Tenant
from app.services.notify import (
    build_staff_invite_email,
    build_staff_password_reset_email,
    email_configured,
    send_owner_email,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/staff", tags=["staff"])


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class StaffMemberResponse(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    name: str
    email: str
    role: Literal["receptionist", "admin"]
    is_active: bool
    status: Literal["pending", "active"]
    invited_at: datetime
    accepted_at: datetime | None = None


class StaffInviteRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=255)
    role: Literal["receptionist", "admin"] = "receptionist"


class StaffInviteResponse(BaseModel):
    staff: StaffMemberResponse
    invite_url: str
    email_sent: bool


class StaffResendResponse(BaseModel):
    invite_url: str
    email_sent: bool


class StaffUpdateRequest(BaseModel):
    role: Literal["receptionist", "admin"] | None = None
    is_active: bool | None = None


def _serialize_staff(row: StaffUser) -> StaffMemberResponse:
    role_val: Literal["receptionist", "admin"] = (
        "admin" if row.role == "admin" else "receptionist"
    )
    return StaffMemberResponse(
        id=row.id,
        tenant_id=row.tenant_id,
        name=row.name,
        email=row.email,
        role=role_val,
        is_active=bool(row.is_active),
        status="active" if row.password_hash else "pending",
        invited_at=row.invited_at,
        accepted_at=row.accepted_at,
    )


def build_invite_url(staff: StaffUser, settings: Settings) -> str:
    token = create_staff_invite_token(
        staff_user_id=staff.id,
        password_hash=staff.password_hash,
        settings=settings,
    )
    return f"{settings.web_base_url.rstrip('/')}/accept-invite?token={token}"


async def deliver_staff_invite_email(
    *,
    tenant: Tenant,
    staff: StaffUser,
    invite_url: str,
    settings: Settings,
    is_reset: bool = False,
) -> bool:
    if email_configured(settings):
        email_msg = (
            build_staff_password_reset_email(
                tenant=tenant,
                staff_name=staff.name,
                staff_email=staff.email,
                staff_role=staff.role,
                reset_url=invite_url,
            )
            if is_reset
            else build_staff_invite_email(
                tenant=tenant,
                staff_name=staff.name,
                staff_email=staff.email,
                staff_role=staff.role,
                invite_url=invite_url,
            )
        )
        return await send_owner_email(email_msg, settings=settings)
    if settings.app_env.strip().lower() != "production":
        kind_label = "staff password reset" if is_reset else "staff invite"
        logger.warning("Email not configured; dev %s link for %s: %s", kind_label, staff.email, invite_url)
    return False


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get("/{tenant_id}", response_model=list[StaffMemberResponse])
async def list_staff_members(
    tenant_id: uuid.UUID,
    _auth: AuthClaims | None = Depends(require_tenant_owner),
    db: AsyncSession = Depends(get_db),
) -> list[StaffMemberResponse]:
    """List all staff accounts belonging to this tenant."""
    result = await db.execute(
        select(StaffUser)
        .where(StaffUser.tenant_id == tenant_id)
        .order_by(StaffUser.created_at.asc())
    )
    return [_serialize_staff(r) for r in result.scalars().all()]


@router.post(
    "/{tenant_id}",
    response_model=StaffInviteResponse,
    status_code=status.HTTP_201_CREATED,
)
async def invite_staff_member(
    tenant_id: uuid.UUID,
    payload: StaffInviteRequest,
    _auth: AuthClaims | None = Depends(require_tenant_owner),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StaffInviteResponse:
    """Invite a new receptionist or admin by email with a single-use setup link."""
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")

    normalized_email = payload.email.strip().lower()
    if "@" not in normalized_email or "." not in normalized_email.split("@")[-1]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Please enter a valid email address.",
        )

    existing_owner = await db.execute(
        select(Tenant.id).where(Tenant.owner_email == normalized_email)
    )
    if existing_owner.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This email is already registered as a business owner account.",
        )

    existing_staff = await db.execute(
        select(StaffUser.id).where(StaffUser.email == normalized_email)
    )
    if existing_staff.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A staff account with this email already exists.",
        )

    staff = StaffUser(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        name=payload.name.strip(),
        email=normalized_email,
        password_hash=None,
        role=payload.role,
        is_active=True,
    )
    db.add(staff)
    await db.commit()
    await db.refresh(staff)

    invite_url = build_invite_url(staff, settings)
    email_sent = await deliver_staff_invite_email(
        tenant=tenant,
        staff=staff,
        invite_url=invite_url,
        settings=settings,
    )
    return StaffInviteResponse(
        staff=_serialize_staff(staff),
        invite_url=invite_url,
        email_sent=email_sent,
    )


@router.post("/{tenant_id}/{staff_id}/resend-invite", response_model=StaffResendResponse)
async def resend_staff_invite(
    tenant_id: uuid.UUID,
    staff_id: uuid.UUID,
    _auth: AuthClaims | None = Depends(require_tenant_owner),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StaffResendResponse:
    """Regenerate and send an invite or admin-approved password reset link for an active staff member."""
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    result = await db.execute(
        select(StaffUser).where(StaffUser.id == staff_id, StaffUser.tenant_id == tenant_id)
    )
    staff = result.scalar_one_or_none()
    if staff is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found.")
    if not staff.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reactivate this staff account before resending an invite.",
        )

    invite_url = build_invite_url(staff, settings)
    email_sent = await deliver_staff_invite_email(
        tenant=tenant,
        staff=staff,
        invite_url=invite_url,
        settings=settings,
        is_reset=bool(staff.password_hash),
    )
    return StaffResendResponse(invite_url=invite_url, email_sent=email_sent)


@router.patch("/{tenant_id}/{staff_id}", response_model=StaffMemberResponse)
async def update_staff_member(
    tenant_id: uuid.UUID,
    staff_id: uuid.UUID,
    payload: StaffUpdateRequest,
    _auth: AuthClaims | None = Depends(require_tenant_owner),
    db: AsyncSession = Depends(get_db),
) -> StaffMemberResponse:
    """Update a staff member's role or active status."""
    result = await db.execute(
        select(StaffUser).where(StaffUser.id == staff_id, StaffUser.tenant_id == tenant_id)
    )
    staff = result.scalar_one_or_none()
    if staff is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found.")
    if payload.role is not None:
        staff.role = payload.role
    if payload.is_active is not None:
        staff.is_active = payload.is_active
    await db.commit()
    await db.refresh(staff)
    return _serialize_staff(staff)


@router.delete(
    "/{tenant_id}/{staff_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_staff_member(
    tenant_id: uuid.UUID,
    staff_id: uuid.UUID,
    _auth: AuthClaims | None = Depends(require_tenant_owner),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Remove a staff member from this tenant."""
    result = await db.execute(
        select(StaffUser).where(StaffUser.id == staff_id, StaffUser.tenant_id == tenant_id)
    )
    staff = result.scalar_one_or_none()
    if staff is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found.")
    await db.delete(staff)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
