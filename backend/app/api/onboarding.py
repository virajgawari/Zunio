"""Vendor Onboarding API endpoints (Task 4.1)."""

from __future__ import annotations

import base64
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.schemas import ServiceIntakeRule
from app.core.auth import (
    AuthClaims,
    create_gcal_oauth_state,
    ensure_unique_slug,
    get_optional_claims,
    require_tenant_owner,
    verify_gcal_oauth_state,
)
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import AutomationMode, KnowledgeChunk, PlanStatus, Tenant
from app.core.rate_limit import rate_limiter
from app.core.security import encrypt_token
from app.core.state_machine import BillingInactiveError, assert_billing_active
from app.services.billing import GCAL_PRO_MESSAGE, crawl_page_limit_for, knowledge_chunk_limit_for
from app.services.business_profile import (
    BUSINESS_TYPES,
    apply_type_defaults,
    normalize_business_type,
)
from app.services.geocode import geocode_address, geocode_structured_address
from app.services.gcal import DEFAULT_WORKING_HOURS, GOOGLE_TOKEN_URL, tenant_capacity
from app.services.ingestion import (
    EmbedFn,
    deactivate_tenant_chunks,
    ingest_media,
    ingest_text,
    ingest_url,
    update_chunk_content,
)
from app.services.safe_fetch import UnsafeUrlError, validate_public_url
from app.services.whatsapp_v4 import WhatsAppAPIError, WhatsAppCloudClient

router = APIRouter(prefix="/api/onboarding", tags=["onboarding"])

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar"

ALLOWED_UPLOAD_MIMES = frozenset(
    {"application/pdf", "image/png", "image/jpeg", "image/jpg", "image/webp"}
)
MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
UPLOAD_RATE_LIMIT_PER_HOUR = 10

GCalCodeExchangeFn = Callable[[str, Settings], Awaitable[dict[str, Any]]]
GeocodeFn = Callable[[str], Awaitable[tuple[float, float] | None]]


# ---------------------------------------------------------------------------
# Dependency Providers (overridable in tests)
# ---------------------------------------------------------------------------


def get_embed_fn() -> EmbedFn | None:
    return None


def get_whatsapp_client(settings: Settings = Depends(get_settings)) -> WhatsAppCloudClient:
    return WhatsAppCloudClient(settings=settings)


async def _default_exchange_gcal_code(code: str, settings: Settings) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": settings.google_redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        if resp.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Google OAuth token exchange failed ({resp.status_code}).",
            )
        return resp.json()


def get_gcal_code_exchange_fn() -> GCalCodeExchangeFn:
    return _default_exchange_gcal_code


def get_geocode_fn() -> GeocodeFn:
    return geocode_address


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class TenantCreateRequest(BaseModel):
    business_name: str = Field(min_length=2, max_length=160)
    business_category: str = Field(default="general", max_length=64)
    timezone: str = Field(default="Asia/Kolkata", max_length=64)
    owner_name: str = Field(min_length=2, max_length=120)
    owner_email: str = Field(min_length=5, max_length=255)
    owner_whatsapp_phone: str = Field(min_length=7, max_length=32)
    working_hours: dict[str, list[str]] = Field(
        default_factory=lambda: {k: list(v) for k, v in DEFAULT_WORKING_HOURS.items()}
    )
    service_intake_rules: list[ServiceIntakeRule] = Field(default_factory=list, max_length=25)
    plan_tier: str = Field(default="starter", max_length=32)
    business_type: str = Field(default="services", max_length=32)
    booking_enabled: bool | None = None


class TenantResponse(BaseModel):
    id: uuid.UUID
    business_name: str
    business_category: str
    timezone: str
    owner_name: str
    owner_email: str
    owner_whatsapp_phone: str
    public_slug: str | None = None
    role: str = "vendor"
    monthly_token_cap: int = 500000
    waba_id: str | None = None
    whatsapp_phone_id: str | None = None
    whatsapp_display_phone: str | None = None
    whatsapp_connected: bool
    gcal_calendar_id: str | None = None
    gcal_connected: bool
    working_hours: dict[str, Any]
    service_intake_rules: list[ServiceIntakeRule] = Field(default_factory=list)
    service_catalog: list["ServiceDuration"] = Field(default_factory=list)
    capacity: int = 1
    automation_mode: AutomationMode
    billing_provider: str | None = None
    plan_tier: str
    plan_status: PlanStatus
    trial_ends_at: datetime | None = None
    created_at: datetime | None = None
    impersonated_by: str | None = None
    business_type: str = "services"
    booking_enabled: bool = True
    products_enabled: bool = False
    location_enabled: bool = True
    website_url: str | None = None
    address: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    crawl_page_limit: int = 50
    escalation_contact_name: str | None = None
    escalation_contact_phone: str | None = None
    escalation_contact_email: str | None = None
    continue_chat_on_no_context: bool = True
    staff_role: str = "owner"
    staff_user_id: uuid.UUID | None = None
    staff_name: str | None = None
    staff_email: str | None = None


class StructuredAddress(BaseModel):
    building_or_unit: str = Field(default="", max_length=100)
    street: str = Field(default="", max_length=120)
    landmark: str = Field(default="", max_length=100)
    city: str = Field(default="", max_length=80)
    state: str = Field(default="", max_length=80)
    postal_code: str = Field(default="", max_length=20)
    country: str = Field(default="", max_length=60)

    def format_address(self) -> str | None:
        parts = [
            " ".join(p.split())
            for p in (
                self.building_or_unit,
                self.street,
                self.landmark,
                self.city,
                self.state,
                self.postal_code,
                self.country,
            )
        ]
        joined = ", ".join(p for p in parts if p)
        if not joined:
            return None
        return joined[:300]

    def has_any(self) -> bool:
        return any(
            p.strip()
            for p in (
                self.building_or_unit,
                self.street,
                self.landmark,
                self.city,
                self.state,
                self.postal_code,
                self.country,
            )
        )


class ProfileUpdateRequest(BaseModel):
    business_name: str | None = Field(default=None, min_length=2, max_length=160)
    business_category: str | None = Field(default=None, min_length=1, max_length=64)
    business_type: str | None = Field(default=None, max_length=32)
    booking_enabled: bool | None = None
    products_enabled: bool | None = None
    location_enabled: bool | None = None
    website_url: str | None = Field(default=None, max_length=500)
    address: str | None = Field(default=None, max_length=300)
    address_parts: StructuredAddress | None = None
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    escalation_contact_name: str | None = Field(default=None, max_length=120)
    escalation_contact_phone: str | None = Field(default=None, max_length=32)
    escalation_contact_email: str | None = Field(default=None, max_length=255)
    continue_chat_on_no_context: bool | None = None


class ProfileUpdateResponse(BaseModel):
    tenant: TenantResponse
    geocode_status: str  # ok | not_found | skipped | pin


class GeocodePreviewRequest(BaseModel):
    address: str | None = Field(default=None, max_length=300)
    address_parts: StructuredAddress | None = None


class GeocodePreviewResponse(BaseModel):
    found: bool
    latitude: float | None = None
    longitude: float | None = None
    formatted_address: str | None = None


class ServiceIntakeRulesUpdateRequest(BaseModel):
    rules: list[ServiceIntakeRule] = Field(default_factory=list, max_length=25)


class ServiceIntakeRulesResponse(BaseModel):
    tenant_id: uuid.UUID
    rules: list[ServiceIntakeRule] = Field(default_factory=list)


class ServiceDuration(BaseModel):
    service_keyword: str = Field(min_length=1, max_length=120)
    duration_minutes: int = Field(ge=5, le=720)


class ServicesUpdateRequest(BaseModel):
    services: list[ServiceDuration] = Field(default_factory=list, max_length=50)
    capacity: int = Field(default=1, ge=1, le=50)


class ServicesResponse(BaseModel):
    tenant_id: uuid.UUID
    services: list[ServiceDuration] = Field(default_factory=list)
    capacity: int = 1


TenantResponse.model_rebuild()


class KnowledgeTextRequest(BaseModel):
    source_label: str = Field(default="Manual Rate Card", min_length=1, max_length=160)
    content: str = Field(min_length=5, max_length=50_000)


class KnowledgeChunkUpdateRequest(BaseModel):
    content: str = Field(min_length=5, max_length=4_000)
    source_label: str | None = Field(default=None, max_length=160)


class KnowledgeReplaceResponse(BaseModel):
    tenant_id: uuid.UUID
    chunks_deactivated: int
    chunks_created: int
    chunk_ids: list[uuid.UUID]


class KnowledgeUrlRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2048)
    source_label: str | None = Field(default=None, max_length=160)


class KnowledgeUploadRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    mime_type: str
    content_base64: str = Field(min_length=4, max_length=7_000_000)


class KnowledgeIngestResponse(BaseModel):
    tenant_id: uuid.UUID
    source_type: str
    source_label: str
    chunks_created: int
    chunk_ids: list[uuid.UUID]


class KnowledgeChunkSummary(BaseModel):
    id: uuid.UUID
    source_type: str
    source_label: str
    content: str
    created_at: datetime | None = None


class GCalStartResponse(BaseModel):
    tenant_id: uuid.UUID
    auth_url: str
    state: str
    configured: bool


class GCalCallbackResponse(BaseModel):
    status: str
    tenant_id: uuid.UUID
    gcal_calendar_id: str
    gcal_connected: bool


class WhatsAppConnectRequest(BaseModel):
    code: str | None = None
    waba_id: str | None = None
    phone_number_id: str | None = None
    display_phone: str | None = None
    access_token: str | None = None


class WhatsAppConnectResponse(BaseModel):
    status: str
    tenant_id: uuid.UUID
    waba_id: str | None = None
    whatsapp_phone_id: str | None = None
    whatsapp_display_phone: str | None = None
    subscribed_webhook: bool


def _sanitize_intake_rules(raw_rules: list[ServiceIntakeRule] | list[dict[str, Any]] | None) -> list[ServiceIntakeRule]:
    cleaned: list[ServiceIntakeRule] = []
    for item in raw_rules or []:
        try:
            rule = (
                item
                if isinstance(item, ServiceIntakeRule)
                else ServiceIntakeRule.model_validate(item)
            )
        except Exception:
            continue
        kw = rule.service_keyword.strip()
        q = rule.question.strip()
        if kw and len(q) >= 3:
            cleaned.append(
                ServiceIntakeRule(service_keyword=kw, question=q, required=bool(rule.required))
            )
    return cleaned[:25]


def _sanitize_service_catalog(
    raw: list[ServiceDuration] | list[dict[str, Any]] | None,
) -> list[ServiceDuration]:
    cleaned: list[ServiceDuration] = []
    seen: set[str] = set()
    for item in raw or []:
        try:
            svc = item if isinstance(item, ServiceDuration) else ServiceDuration.model_validate(item)
        except Exception:
            continue
        kw = svc.service_keyword.strip()
        if not kw or kw.lower() in seen:
            continue
        seen.add(kw.lower())
        cleaned.append(ServiceDuration(service_keyword=kw, duration_minutes=svc.duration_minutes))
    return cleaned[:50]


def serialize_tenant(tenant: Tenant) -> TenantResponse:
    return TenantResponse(
        id=tenant.id,
        business_name=tenant.business_name,
        business_category=tenant.business_category,
        timezone=tenant.timezone,
        owner_name=tenant.owner_name,
        owner_email=tenant.owner_email,
        owner_whatsapp_phone=tenant.owner_whatsapp_phone,
        public_slug=tenant.public_slug,
        role=tenant.role or "vendor",
        monthly_token_cap=(
            500000 if tenant.monthly_token_cap is None else int(tenant.monthly_token_cap)
        ),
        waba_id=tenant.waba_id,
        whatsapp_phone_id=tenant.whatsapp_phone_id,
        whatsapp_display_phone=tenant.whatsapp_display_phone,
        whatsapp_connected=bool(tenant.whatsapp_access_token and tenant.whatsapp_phone_id),
        gcal_calendar_id=tenant.gcal_calendar_id,
        gcal_connected=bool(tenant.gcal_access_token or tenant.gcal_refresh_token),
        working_hours=tenant.working_hours or {},
        service_intake_rules=_sanitize_intake_rules(tenant.service_intake_rules),
        service_catalog=_sanitize_service_catalog(tenant.service_catalog),
        capacity=tenant_capacity(tenant),
        automation_mode=tenant.automation_mode,
        billing_provider=tenant.billing_provider,
        plan_tier=tenant.plan_tier,
        plan_status=tenant.plan_status,
        trial_ends_at=tenant.trial_ends_at,
        created_at=tenant.created_at,
        business_type=normalize_business_type(getattr(tenant, "business_type", None)),
        booking_enabled=getattr(tenant, "booking_enabled", None) is not False,
        products_enabled=getattr(tenant, "products_enabled", None) is True,
        location_enabled=getattr(tenant, "location_enabled", None) is not False,
        website_url=getattr(tenant, "website_url", None),
        address=getattr(tenant, "address", None),
        latitude=getattr(tenant, "latitude", None),
        longitude=getattr(tenant, "longitude", None),
        crawl_page_limit=crawl_page_limit_for(tenant),
        escalation_contact_name=getattr(tenant, "escalation_contact_name", None),
        escalation_contact_phone=getattr(tenant, "escalation_contact_phone", None),
        escalation_contact_email=getattr(tenant, "escalation_contact_email", None),
        continue_chat_on_no_context=getattr(tenant, "continue_chat_on_no_context", None) is not False,
    )


async def _get_tenant_or_404(db: AsyncSession, tenant_id: uuid.UUID) -> Tenant:
    result = await db.execute(select(Tenant).where(Tenant.id == tenant_id))
    tenant = result.scalar_one_or_none()
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    return tenant


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.post("/tenants", response_model=TenantResponse, status_code=status.HTTP_201_CREATED)
async def create_tenant(
    payload: TenantCreateRequest,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TenantResponse:
    # Password-less tenant creation is a dev/test convenience only. In production,
    # vendors must sign up via /api/auth/register so every tenant has credentials.
    if settings.is_auth_enforced:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Use /api/auth/register to create an account.",
        )
    normalized_email = payload.owner_email.strip().lower()
    existing = await db.execute(select(Tenant).where(Tenant.owner_email == normalized_email))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A tenant with this owner_email already exists.",
        )

    slug = await ensure_unique_slug(db, payload.business_name)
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
        role="vendor",
        service_intake_rules=[
            r.model_dump(mode="json") for r in _sanitize_intake_rules(payload.service_intake_rules)
        ],
        monthly_token_cap=500000,
        working_hours=payload.working_hours,
        automation_mode=AutomationMode.DRAFT,
        plan_tier=payload.plan_tier.strip() or "starter",
        plan_status=PlanStatus.TRIAL,
        trial_ends_at=now + timedelta(days=7),
        created_at=now,
        updated_at=now,
    )
    apply_type_defaults(tenant, payload.business_type)
    if payload.booking_enabled is not None:
        tenant.booking_enabled = payload.booking_enabled
    db.add(tenant)
    await db.commit()
    await db.refresh(tenant)
    return serialize_tenant(tenant)


@router.get("/tenants", response_model=list[TenantResponse])
async def list_tenants(
    db: AsyncSession = Depends(get_db),
    claims: AuthClaims | None = Depends(get_optional_claims),
) -> list[TenantResponse]:
    # Never list tenants to anonymous callers, even in dev: the list exposes
    # every business and leads to their patient/customer data.
    if claims is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if claims.role != "admin":
        result = await db.execute(select(Tenant).where(Tenant.id == claims.tenant_id))
        return [serialize_tenant(t) for t in result.scalars().all()]
    result = await db.execute(select(Tenant).order_by(Tenant.created_at.desc()))
    return [serialize_tenant(t) for t in result.scalars().all()]


@router.patch("/tenants/{tenant_id}/profile", response_model=ProfileUpdateResponse)
async def update_tenant_profile(
    tenant_id: uuid.UUID,
    payload: ProfileUpdateRequest,
    db: AsyncSession = Depends(get_db),
    geocode_fn: GeocodeFn = Depends(get_geocode_fn),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> ProfileUpdateResponse:
    """Apply only the fields that were sent. Geocoding happens here, never on the reply path."""
    tenant = await _get_tenant_or_404(db, tenant_id)
    sent = payload.model_fields_set

    if ("latitude" in sent) != ("longitude" in sent) or (
        "latitude" in sent and (payload.latitude is None) != (payload.longitude is None)
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="latitude and longitude must be sent together.",
        )

    if "business_name" in sent and payload.business_name is not None:
        tenant.business_name = payload.business_name.strip()
    if "business_category" in sent and payload.business_category is not None:
        category = payload.business_category.strip()
        if not category:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="business_category cannot be empty.",
            )
        tenant.business_category = category

    toggles_sent = {"booking_enabled", "products_enabled", "location_enabled"} & sent
    if "business_type" in sent and payload.business_type is not None:
        bt = payload.business_type.strip().lower()
        if bt not in BUSINESS_TYPES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"business_type must be one of: {', '.join(BUSINESS_TYPES)}.",
            )
        if bt != tenant.business_type and not toggles_sent:
            apply_type_defaults(tenant, bt)
        else:
            tenant.business_type = bt
    for field in ("booking_enabled", "products_enabled", "location_enabled", "continue_chat_on_no_context"):
        value = getattr(payload, field)
        if field in sent and value is not None:
            setattr(tenant, field, value)

    for contact_field in (
        "escalation_contact_name",
        "escalation_contact_phone",
        "escalation_contact_email",
    ):
        if contact_field in sent:
            raw_val = getattr(payload, contact_field)
            cleaned = (raw_val or "").strip() or None
            setattr(tenant, contact_field, cleaned)

    if "website_url" in sent:
        raw = (payload.website_url or "").strip()
        if raw:
            try:
                tenant.website_url = await validate_public_url(raw)
            except UnsafeUrlError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
                ) from exc
        else:
            tenant.website_url = None

    parts = payload.address_parts if "address_parts" in sent else None
    has_address_input = "address" in sent or ("address_parts" in sent and parts is not None)
    resolved_address = (
        parts.format_address()
        if parts is not None
        else ((payload.address or "").strip() or None)
    )

    geocode_status = "skipped"
    if "latitude" in sent and payload.latitude is not None:
        tenant.latitude = payload.latitude
        tenant.longitude = payload.longitude
        geocode_status = "pin"
        if has_address_input:
            tenant.address = resolved_address
    elif "latitude" in sent:
        tenant.latitude = None
        tenant.longitude = None
        if has_address_input:
            tenant.address = resolved_address
    elif has_address_input:
        if resolved_address != tenant.address:
            tenant.address = resolved_address
            if resolved_address is None:
                tenant.latitude = None
                tenant.longitude = None
            else:
                if parts is not None and geocode_fn is geocode_address:
                    point = await geocode_structured_address(
                        street=parts.street,
                        city=parts.city,
                        state=parts.state,
                        postal_code=parts.postal_code,
                        country=parts.country,
                        fallback_query=resolved_address,
                    )
                else:
                    point = await geocode_fn(resolved_address)
                if point is not None:
                    tenant.latitude, tenant.longitude = point
                    geocode_status = "ok"
                else:
                    tenant.latitude = None
                    tenant.longitude = None
                    geocode_status = "not_found"

    tenant.updated_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(tenant)
    return ProfileUpdateResponse(tenant=serialize_tenant(tenant), geocode_status=geocode_status)


@router.post("/tenants/{tenant_id}/geocode", response_model=GeocodePreviewResponse)
async def preview_tenant_geocode(
    tenant_id: uuid.UUID,
    payload: GeocodePreviewRequest,
    db: AsyncSession = Depends(get_db),
    geocode_fn: GeocodeFn = Depends(get_geocode_fn),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> GeocodePreviewResponse:
    """Resolve coordinates for a draft address without saving the tenant profile."""
    await _get_tenant_or_404(db, tenant_id)
    parts = payload.address_parts
    if parts is not None and parts.has_any():
        formatted = parts.format_address()
        if formatted is None:
            return GeocodePreviewResponse(found=False)
        if geocode_fn is geocode_address:
            point = await geocode_structured_address(
                street=parts.street,
                city=parts.city,
                state=parts.state,
                postal_code=parts.postal_code,
                country=parts.country,
                fallback_query=formatted,
            )
        else:
            point = await geocode_fn(formatted)
    else:
        formatted = (payload.address or "").strip() or None
        if formatted is None:
            return GeocodePreviewResponse(found=False)
        point = await geocode_fn(formatted)

    if point is None:
        return GeocodePreviewResponse(found=False, formatted_address=formatted)
    return GeocodePreviewResponse(
        found=True,
        latitude=point[0],
        longitude=point[1],
        formatted_address=formatted,
    )


@router.get("/tenants/{tenant_id}", response_model=TenantResponse)
async def get_tenant(
    tenant_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> TenantResponse:
    tenant = await _get_tenant_or_404(db, tenant_id)
    return serialize_tenant(tenant)


@router.get(
    "/tenants/{tenant_id}/intake-rules",
    response_model=ServiceIntakeRulesResponse,
)
async def get_tenant_intake_rules(
    tenant_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> ServiceIntakeRulesResponse:
    tenant = await _get_tenant_or_404(db, tenant_id)
    return ServiceIntakeRulesResponse(
        tenant_id=tenant.id,
        rules=_sanitize_intake_rules(tenant.service_intake_rules),
    )


@router.put(
    "/tenants/{tenant_id}/intake-rules",
    response_model=ServiceIntakeRulesResponse,
)
async def update_tenant_intake_rules(
    tenant_id: uuid.UUID,
    payload: ServiceIntakeRulesUpdateRequest,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> ServiceIntakeRulesResponse:
    tenant = await _get_tenant_or_404(db, tenant_id)
    sanitized = _sanitize_intake_rules(payload.rules)
    tenant.service_intake_rules = [r.model_dump(mode="json") for r in sanitized]
    tenant.updated_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(tenant)
    return ServiceIntakeRulesResponse(
        tenant_id=tenant.id,
        rules=sanitized,
    )


@router.get("/tenants/{tenant_id}/services", response_model=ServicesResponse)
async def get_tenant_services(
    tenant_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> ServicesResponse:
    tenant = await _get_tenant_or_404(db, tenant_id)
    return ServicesResponse(
        tenant_id=tenant.id,
        services=_sanitize_service_catalog(tenant.service_catalog),
        capacity=tenant_capacity(tenant),
    )


@router.put("/tenants/{tenant_id}/services", response_model=ServicesResponse)
async def update_tenant_services(
    tenant_id: uuid.UUID,
    payload: ServicesUpdateRequest,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> ServicesResponse:
    tenant = await _get_tenant_or_404(db, tenant_id)
    sanitized = _sanitize_service_catalog(payload.services)
    tenant.service_catalog = [s.model_dump(mode="json") for s in sanitized]
    tenant.capacity = payload.capacity
    tenant.updated_at = datetime.now(UTC)
    await db.commit()
    return ServicesResponse(tenant_id=tenant.id, services=sanitized, capacity=tenant_capacity(tenant))


async def _enforce_knowledge_guardrails(
    db: AsyncSession,
    tenant: Tenant,
    *,
    check_chunk_cap: bool = True,
) -> None:
    if tenant.is_suspended:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is suspended; knowledge ingestion is disabled.",
        )
    try:
        assert_billing_active(tenant)
    except BillingInactiveError as exc:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=str(exc),
        ) from exc

    if not check_chunk_cap:
        return

    active_chunks = int(
        (
            await db.execute(
                select(func.count())
                .select_from(KnowledgeChunk)
                .where(
                    KnowledgeChunk.tenant_id == tenant.id,
                    KnowledgeChunk.is_active.is_(True),
                )
            )
        ).scalar_one()
        or 0
    )
    chunk_limit = knowledge_chunk_limit_for(tenant)
    if active_chunks >= chunk_limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Knowledge limit reached ({active_chunks}/{chunk_limit} entries for your plan). "
                "Delete unused entries or upgrade your plan."
            ),
        )


def _enforce_tenant_action_rate(tenant_id: uuid.UUID, action: str, *, limit: int) -> None:
    allowed, retry_after = rate_limiter.check(
        f"{action}:{tenant_id}", limit=limit, window_seconds=3600.0
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded for this action. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )


@router.post("/tenants/{tenant_id}/knowledge/text", response_model=KnowledgeIngestResponse)
async def ingest_tenant_text(
    tenant_id: uuid.UUID,
    payload: KnowledgeTextRequest,
    db: AsyncSession = Depends(get_db),
    embed_fn: EmbedFn | None = Depends(get_embed_fn),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> KnowledgeIngestResponse:
    tenant = await _get_tenant_or_404(db, tenant_id)
    _enforce_tenant_action_rate(tenant.id, "kb-text", limit=30)
    await _enforce_knowledge_guardrails(db, tenant)
    rows = await ingest_text(
        db,
        tenant_id=tenant_id,
        text=payload.content,
        source_type="manual",
        source_label=payload.source_label.strip(),
        embed_fn=embed_fn,
    )
    return KnowledgeIngestResponse(
        tenant_id=tenant_id,
        source_type="manual",
        source_label=payload.source_label.strip(),
        chunks_created=len(rows),
        chunk_ids=[r.id for r in rows],
    )


@router.post("/tenants/{tenant_id}/knowledge/url", response_model=KnowledgeIngestResponse)
async def ingest_tenant_url(
    tenant_id: uuid.UUID,
    payload: KnowledgeUrlRequest,
    db: AsyncSession = Depends(get_db),
    embed_fn: EmbedFn | None = Depends(get_embed_fn),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> KnowledgeIngestResponse:
    tenant = await _get_tenant_or_404(db, tenant_id)
    _enforce_tenant_action_rate(tenant.id, "kb-url", limit=30)
    await _enforce_knowledge_guardrails(db, tenant)
    if not payload.url.startswith(("http://", "https://")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="URL must start with http:// or https://.",
        )
    try:
        await validate_public_url(payload.url)
        rows = await ingest_url(
            db,
            tenant_id=tenant_id,
            url=payload.url,
            source_label=payload.source_label,
            embed_fn=embed_fn,
        )
    except UnsafeUrlError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to fetch URL: {exc}",
        ) from exc

    label = payload.source_label or payload.url
    return KnowledgeIngestResponse(
        tenant_id=tenant_id,
        source_type="url",
        source_label=label,
        chunks_created=len(rows),
        chunk_ids=[r.id for r in rows],
    )


@router.post("/tenants/{tenant_id}/knowledge/upload", response_model=KnowledgeIngestResponse)
async def upload_tenant_rate_card(
    tenant_id: uuid.UUID,
    payload: KnowledgeUploadRequest,
    db: AsyncSession = Depends(get_db),
    embed_fn: EmbedFn | None = Depends(get_embed_fn),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> KnowledgeIngestResponse:
    tenant = await _get_tenant_or_404(db, tenant_id)
    await _enforce_knowledge_guardrails(db, tenant)
    allowed, retry_after = rate_limiter.check(
        f"upload-tenant:{tenant_id}", limit=UPLOAD_RATE_LIMIT_PER_HOUR, window_seconds=3600.0
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many file uploads. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )
    mime = payload.mime_type.strip().lower()
    if mime not in ALLOWED_UPLOAD_MIMES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported mime_type '{mime}'. Allowed: PDF, PNG, JPEG, WEBP.",
        )
    if len(payload.content_base64) > (MAX_UPLOAD_BYTES * 4 // 3) + 1024:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="File too large. Maximum upload size is 5 MB.",
        )
    try:
        raw_bytes = base64.b64decode(payload.content_base64, validate=True)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid base64 payload.",
        ) from exc
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="File too large. Maximum upload size is 5 MB.",
        )

    try:
        rows = await ingest_media(
            db,
            tenant_id=tenant_id,
            data=raw_bytes,
            mime_type=mime,
            source_label=payload.filename.strip(),
            embed_fn=embed_fn,
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Could not read the file: {exc}",
        ) from exc
    source_type = "pdf" if mime == "application/pdf" else "image"
    return KnowledgeIngestResponse(
        tenant_id=tenant_id,
        source_type=source_type,
        source_label=payload.filename.strip(),
        chunks_created=len(rows),
        chunk_ids=[r.id for r in rows],
    )


@router.get("/tenants/{tenant_id}/knowledge", response_model=list[KnowledgeChunkSummary])
async def list_tenant_knowledge(
    tenant_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> list[KnowledgeChunkSummary]:
    await _get_tenant_or_404(db, tenant_id)
    result = await db.execute(
        select(KnowledgeChunk)
        .where(
            KnowledgeChunk.tenant_id == tenant_id,
            KnowledgeChunk.is_active.is_(True),
        )
        .order_by(KnowledgeChunk.created_at.desc())
    )
    chunks = result.scalars().all()
    return [
        KnowledgeChunkSummary(
            id=c.id,
            source_type=c.source_type,
            source_label=c.source_label,
            content=c.content,
            created_at=c.created_at,
        )
        for c in chunks
    ]


async def _get_active_chunk_or_404(
    db: AsyncSession, tenant_id: uuid.UUID, chunk_id: uuid.UUID
) -> KnowledgeChunk:
    result = await db.execute(
        select(KnowledgeChunk).where(
            KnowledgeChunk.id == chunk_id,
            KnowledgeChunk.tenant_id == tenant_id,
            KnowledgeChunk.is_active.is_(True),
        )
    )
    chunk = result.scalar_one_or_none()
    if chunk is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Price entry not found.")
    return chunk


@router.patch(
    "/tenants/{tenant_id}/knowledge/{chunk_id}", response_model=KnowledgeChunkSummary
)
async def update_tenant_knowledge(
    tenant_id: uuid.UUID,
    chunk_id: uuid.UUID,
    payload: KnowledgeChunkUpdateRequest,
    db: AsyncSession = Depends(get_db),
    embed_fn: EmbedFn | None = Depends(get_embed_fn),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> KnowledgeChunkSummary:
    tenant = await _get_tenant_or_404(db, tenant_id)
    _enforce_tenant_action_rate(tenant.id, "kb-patch", limit=60)
    await _enforce_knowledge_guardrails(db, tenant, check_chunk_cap=False)
    chunk = await _get_active_chunk_or_404(db, tenant_id, chunk_id)
    label = (payload.source_label or "").strip() or None
    chunk = await update_chunk_content(
        db, chunk, content=payload.content.strip(), source_label=label, embed_fn=embed_fn
    )
    return KnowledgeChunkSummary(
        id=chunk.id,
        source_type=chunk.source_type,
        source_label=chunk.source_label,
        content=chunk.content,
        created_at=chunk.created_at,
    )


@router.delete(
    "/tenants/{tenant_id}/knowledge/{chunk_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_tenant_knowledge(
    tenant_id: uuid.UUID,
    chunk_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> Response:
    tenant = await _get_tenant_or_404(db, tenant_id)
    _enforce_tenant_action_rate(tenant.id, "kb-patch", limit=60)
    await _enforce_knowledge_guardrails(db, tenant, check_chunk_cap=False)
    chunk = await _get_active_chunk_or_404(db, tenant_id, chunk_id)
    chunk.is_active = False
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/tenants/{tenant_id}/knowledge/replace", response_model=KnowledgeReplaceResponse)
async def replace_tenant_knowledge(
    tenant_id: uuid.UUID,
    payload: KnowledgeTextRequest,
    db: AsyncSession = Depends(get_db),
    embed_fn: EmbedFn | None = Depends(get_embed_fn),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> KnowledgeReplaceResponse:
    """Replace the rate card (website chunks are kept) in a single commit."""
    tenant = await _get_tenant_or_404(db, tenant_id)
    _enforce_tenant_action_rate(tenant.id, "kb-replace", limit=20)
    await _enforce_knowledge_guardrails(db, tenant, check_chunk_cap=False)
    deactivated = await deactivate_tenant_chunks(db, tenant_id, keep_source_types=("url",))
    await _enforce_knowledge_guardrails(db, tenant, check_chunk_cap=True)
    try:
        rows = await ingest_text(
            db,
            tenant_id=tenant_id,
            text=payload.content,
            source_type="manual",
            source_label=payload.source_label.strip(),
            embed_fn=embed_fn,
        )
    except Exception:
        await db.rollback()
        raise
    if not rows:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The new rate card is empty.",
        )
    return KnowledgeReplaceResponse(
        tenant_id=tenant_id,
        chunks_deactivated=deactivated,
        chunks_created=len(rows),
        chunk_ids=[r.id for r in rows],
    )


def _require_gcal_enabled(settings: Settings) -> None:
    if not settings.gcal_enabled:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=GCAL_PRO_MESSAGE)


@router.get("/gcal/start", response_model=GCalStartResponse)
async def start_gcal_oauth(
    tenant_id: uuid.UUID = Query(...),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> GCalStartResponse:
    _require_gcal_enabled(settings)
    await _get_tenant_or_404(db, tenant_id)
    state = create_gcal_oauth_state(tenant_id, settings)
    params = {
        "client_id": settings.google_client_id or "CONFIGURE_GOOGLE_CLIENT_ID",
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": GOOGLE_CALENDAR_SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    auth_url = f"{GOOGLE_AUTH_URL}?{urlencode(params)}"
    configured = bool(
        settings.google_client_id
        and settings.google_client_secret
        and not settings.google_client_id.startswith("your-")
    )
    return GCalStartResponse(
        tenant_id=tenant_id,
        auth_url=auth_url,
        state=state,
        configured=configured,
    )


@router.get("/gcal/callback", response_model=GCalCallbackResponse)
async def gcal_oauth_callback(
    code: str = Query(..., min_length=1),
    state: str = Query(..., min_length=1),
    calendar_id: str = Query(default="primary"),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    exchange_fn: GCalCodeExchangeFn = Depends(get_gcal_code_exchange_fn),
) -> GCalCallbackResponse:
    _require_gcal_enabled(settings)
    try:
        tenant_id = verify_gcal_oauth_state(state, settings)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired OAuth state.",
        ) from exc

    tenant = await _get_tenant_or_404(db, tenant_id)
    token_data = await exchange_fn(code, settings)
    access_token = str(token_data.get("access_token") or "").strip()
    refresh_token = str(token_data.get("refresh_token") or "").strip()
    if not access_token:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Google OAuth response did not include an access_token.",
        )

    expires_in = int(token_data.get("expires_in", 3600))
    tenant.gcal_calendar_id = calendar_id.strip() or "primary"
    tenant.gcal_access_token = encrypt_token(access_token, settings)
    if refresh_token:
        tenant.gcal_refresh_token = encrypt_token(refresh_token, settings)
    tenant.gcal_token_expiry = datetime.now(UTC) + timedelta(seconds=expires_in)

    await db.commit()
    return GCalCallbackResponse(
        status="connected",
        tenant_id=tenant.id,
        gcal_calendar_id=tenant.gcal_calendar_id or "primary",
        gcal_connected=True,
    )


@router.post("/tenants/{tenant_id}/whatsapp/connect", response_model=WhatsAppConnectResponse)
async def connect_whatsapp_v4(
    tenant_id: uuid.UUID,
    payload: WhatsAppConnectRequest,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    wa_client: WhatsAppCloudClient = Depends(get_whatsapp_client),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> WhatsAppConnectResponse:
    if not settings.whatsapp_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="WhatsApp connection is coming soon."
        )
    tenant = await _get_tenant_or_404(db, tenant_id)

    subscribed = False
    raw_token: str | None = None
    waba_id = payload.waba_id
    phone_number_id = payload.phone_number_id

    if payload.code:
        try:
            signup = await wa_client.exchange_embedded_signup_code(
                code=payload.code,
                waba_id=payload.waba_id,
                phone_number_id=payload.phone_number_id,
            )
        except WhatsAppAPIError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Meta Embedded Signup v4 failed: {exc}",
            ) from exc
        raw_token = signup.access_token
        waba_id = signup.waba_id or waba_id
        phone_number_id = signup.phone_number_id or phone_number_id
        subscribed = signup.subscribed_webhook
    elif payload.access_token:
        raw_token = payload.access_token.strip()
        if waba_id and waba_id.strip():
            # Manual path: subscribe our app to the WABA so inbound messages reach the webhook.
            # Best effort: bad/limited tokens still save so the owner can fix it in Meta later.
            try:
                subscribed = await wa_client.subscribe_waba(
                    waba_id=waba_id.strip(), access_token=raw_token
                )
            except WhatsAppAPIError:
                subscribed = False
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide either Embedded Signup v4 'code' or a direct 'access_token'.",
        )

    if not phone_number_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="phone_number_id is required to bind WhatsApp Business number.",
        )

    tenant.waba_id = waba_id
    tenant.whatsapp_phone_id = phone_number_id.strip()
    if payload.display_phone:
        tenant.whatsapp_display_phone = payload.display_phone.strip()
    tenant.whatsapp_access_token = encrypt_token(raw_token, settings)

    await db.commit()
    return WhatsAppConnectResponse(
        status="connected",
        tenant_id=tenant.id,
        waba_id=tenant.waba_id,
        whatsapp_phone_id=tenant.whatsapp_phone_id,
        whatsapp_display_phone=tenant.whatsapp_display_phone,
        subscribed_webhook=subscribed,
    )
