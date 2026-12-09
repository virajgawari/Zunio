"""SQLAlchemy 2.0 ORM models mirroring docs/SCHEMA.sql exactly."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base


class LeadState(StrEnum):
    NEW = "NEW"
    QUALIFYING = "QUALIFYING"
    SLOT_PROPOSED = "SLOT_PROPOSED"
    BOOKED = "BOOKED"
    COLD = "COLD"
    ESCALATED = "ESCALATED"


class PlanStatus(StrEnum):
    TRIAL = "trial"
    ACTIVE = "active"
    PAST_DUE = "past_due"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class AutomationMode(StrEnum):
    DRAFT = "draft"
    AUTOPILOT = "autopilot"


class MessageDirection(StrEnum):
    INBOUND = "inbound"
    OUTBOUND = "outbound"
    DRAFT = "draft"


class AppointmentStatus(StrEnum):
    PENDING_APPROVAL = "pending_approval"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    RESCHEDULED = "rescheduled"


class QueueTokenStatus(StrEnum):
    PENDING_APPROVAL = "pending_approval"
    WAITING = "waiting"
    CALLED = "called"
    SERVED = "served"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    business_name: Mapped[str] = mapped_column(Text, nullable=False)
    business_category: Mapped[str] = mapped_column(Text, nullable=False, default="general")
    timezone: Mapped[str] = mapped_column(Text, nullable=False, default="Asia/Kolkata")
    owner_name: Mapped[str] = mapped_column(Text, nullable=False)
    owner_email: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    owner_whatsapp_phone: Mapped[str] = mapped_column(Text, nullable=False)

    # Meta WhatsApp Cloud API (Embedded Signup v4)
    waba_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    whatsapp_phone_id: Mapped[str | None] = mapped_column(Text, nullable=True, unique=True)
    whatsapp_display_phone: Mapped[str | None] = mapped_column(Text, nullable=True)
    whatsapp_access_token: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Google Calendar OAuth 2.0
    gcal_calendar_id: Mapped[str | None] = mapped_column(Text, nullable=True, default="primary")
    gcal_access_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    gcal_refresh_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    gcal_token_expiry: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Auth, Public Booking Slug & Guardrails (Phase 5)
    public_slug: Mapped[str | None] = mapped_column(Text, nullable=True, unique=True)
    owner_password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    role: Mapped[str] = mapped_column(Text, nullable=False, default="vendor")
    service_intake_rules: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    monthly_token_cap: Mapped[int] = mapped_column(Integer, nullable=False, default=500000)

    # Per-service duration & parallel capacity (Task 7.5)
    service_catalog: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    capacity: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")

    # Off-topic gate: consecutive chit-chat strikes before the AI goes silent (0 = gate off)
    offtopic_limit: Mapped[int] = mapped_column(
        Integer, nullable=False, default=3, server_default="3"
    )

    # Business profile: type drives defaults for booking / product cards / map pin.
    business_type: Mapped[str] = mapped_column(
        Text, nullable=False, default="services", server_default="services"
    )
    booking_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    products_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    location_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    website_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Fallback contact person & non-stopping chat when AI lacks context
    escalation_contact_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    escalation_contact_phone: Mapped[str | None] = mapped_column(Text, nullable=True)
    escalation_contact_email: Mapped[str | None] = mapped_column(Text, nullable=True)
    continue_chat_on_no_context: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )

    # Business Configuration
    working_hours: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    automation_mode: Mapped[AutomationMode] = mapped_column(
        SAEnum(
            AutomationMode,
            name="automation_mode",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=AutomationMode.DRAFT,
    )

    # Unified Clinic Booking: Token Queue & Approval Settings
    booking_mode: Mapped[str] = mapped_column(
        Text, nullable=False, default="time_slots", server_default="time_slots"
    )
    require_booking_approval: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    queue_sessions: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    avg_token_minutes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=10, server_default="10"
    )
    queue_notify_ahead: Mapped[list[int]] = mapped_column(
        JSONB, nullable=False, default=lambda: [3, 1], server_default="[3, 1]"
    )
    queue_paused: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )

    # Billing
    billing_provider: Mapped[str | None] = mapped_column(Text, nullable=True)
    billing_customer_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    billing_subscription_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    plan_tier: Mapped[str] = mapped_column(Text, nullable=False, default="starter")
    # Extra AI replies bought for one month (addon_month = "YYYY-MM"); expires at month end.
    addon_replies: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    addon_month: Mapped[str | None] = mapped_column(Text, nullable=True)
    plan_status: Mapped[PlanStatus] = mapped_column(
        SAEnum(
            PlanStatus,
            name="plan_status",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=PlanStatus.TRIAL,
    )
    trial_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Founder admin suspension: inbound is stored, but no AI reply is sent.
    is_suspended: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    suspended_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Owner report dedupe (local dates): cron runs every 15 min, each report goes out once.
    last_digest_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_roi_report_on: Mapped[date | None] = mapped_column(Date, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    knowledge_chunks: Mapped[list[KnowledgeChunk]] = relationship(
        back_populates="tenant", cascade="all, delete-orphan"
    )
    leads: Mapped[list[Lead]] = relationship(
        back_populates="tenant", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint(
            "billing_provider IN ('razorpay', 'dodo')", name="ck_tenants_billing_provider"
        ),
        CheckConstraint("role IN ('vendor', 'admin')", name="ck_tenants_role"),
        CheckConstraint(
            "booking_mode IN ('time_slots', 'token_queue')", name="ck_tenants_booking_mode"
        ),
        CheckConstraint(
            "business_type IN ('services', 'ecommerce', 'restaurant', 'retail', 'other')",
            name="ck_tenants_business_type",
        ),
        CheckConstraint(
            "(latitude IS NULL AND longitude IS NULL) OR "
            "(latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180)",
            name="ck_tenants_geo_pin",
        ),
        Index("idx_tenants_whatsapp_phone_id", "whatsapp_phone_id"),
        Index("idx_tenants_plan_status", "plan_status"),
        Index("idx_tenants_public_slug", "public_slug", unique=True),
    )


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    source_label: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict
    )
    embedding: Mapped[list[float]] = mapped_column(Vector(768), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    tenant: Mapped[Tenant] = relationship(back_populates="knowledge_chunks")

    __table_args__ = (
        CheckConstraint(
            "source_type IN ('url', 'pdf', 'image', 'manual', 'owner_command')",
            name="ck_knowledge_chunks_source_type",
        ),
        Index("idx_knowledge_chunks_tenant_active", "tenant_id", "is_active"),
    )


class Lead(Base):
    __tablename__ = "leads"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    customer_phone: Mapped[str] = mapped_column(Text, nullable=False)
    customer_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    contact_phone: Mapped[str | None] = mapped_column(Text, nullable=True)
    preferred_language: Mapped[str] = mapped_column(Text, nullable=False, default="en")
    state: Mapped[LeadState] = mapped_column(
        SAEnum(
            LeadState,
            name="lead_state",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=LeadState.NEW,
    )
    interested_service: Mapped[str | None] = mapped_column(Text, nullable=True)
    proposed_slots: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    chaser_step: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    last_customer_msg_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_outbound_msg_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_chaser_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    escalation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    offtopic_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    is_test: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    tenant: Mapped[Tenant] = relationship(back_populates="leads")
    messages: Mapped[list[Message]] = relationship(
        back_populates="lead", cascade="all, delete-orphan"
    )
    appointments: Mapped[list[Appointment]] = relationship(
        back_populates="lead", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "customer_phone", name="uq_leads_tenant_customer_phone"),
        CheckConstraint(
            "preferred_language IN ('en', 'hi', 'mr', 'hinglish')",
            name="ck_leads_preferred_language",
        ),
        CheckConstraint("chaser_step BETWEEN 0 AND 3", name="ck_leads_chaser_step"),
        Index("idx_leads_tenant_state", "tenant_id", "state"),
        Index("idx_leads_chaser_scan", "state", "chaser_step", "last_outbound_msg_at"),
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id", ondelete="CASCADE"), nullable=False
    )
    direction: Mapped[MessageDirection] = mapped_column(
        SAEnum(
            MessageDirection,
            name="message_direction",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    agent_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    whatsapp_msg_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    cited_chunk_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), nullable=False, default=list
    )
    critic_verdict: Mapped[str | None] = mapped_column(Text, nullable=True)
    token_usage: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    # Product / link / location cards shown under the message (built from DB rows only).
    attachments: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    # clock_timestamp() (real wall time per row), not now() (transaction start): the customer
    # message and the AI reply are saved in one transaction and must keep their order.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=func.clock_timestamp(),
        server_default=func.now(),
    )

    lead: Mapped[Lead] = relationship(back_populates="messages")

    __table_args__ = (
        UniqueConstraint("tenant_id", "whatsapp_msg_id", name="uq_messages_tenant_whatsapp_id"),
        CheckConstraint(
            "critic_verdict IN ('approved', 'rejected', 'skipped')",
            name="ck_messages_critic_verdict",
        ),
        Index("idx_messages_tenant_lead_created", "tenant_id", "lead_id", "created_at"),
    )


class Appointment(Base):
    __tablename__ = "appointments"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    # NULL for owner-entered walk-ins and blocked time (Task 7.3).
    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id", ondelete="CASCADE"), nullable=True
    )
    gcal_event_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 'booking' | 'block'
    kind: Mapped[str] = mapped_column(
        Text, nullable=False, default="booking", server_default="booking"
    )
    # 'ai' (booked by the bot) | 'manual' (entered by the owner)
    source: Mapped[str] = mapped_column(Text, nullable=False, default="ai", server_default="ai")
    customer_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    customer_phone: Mapped[str | None] = mapped_column(Text, nullable=True)
    service_name: Mapped[str] = mapped_column(Text, nullable=False)
    quoted_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    currency: Mapped[str] = mapped_column(Text, nullable=False, default="INR")
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[AppointmentStatus] = mapped_column(
        SAEnum(
            AppointmentStatus,
            name="appointment_status",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=AppointmentStatus.CONFIRMED,
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Reminder bookkeeping (Task 7.6): set once the reminder has gone out.
    reminder_day_before_sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    reminder_2h_sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    website_connection_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("website_connections.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    lead: Mapped[Lead | None] = relationship(back_populates="appointments")

    __table_args__ = (
        CheckConstraint("end_time > start_time", name="chk_appointments_time_order"),
        CheckConstraint("kind IN ('booking', 'block')", name="chk_appointments_kind"),
        CheckConstraint("source IN ('ai', 'manual')", name="chk_appointments_source"),
        Index("idx_appointments_tenant_start", "tenant_id", "start_time"),
        Index("idx_appointments_tenant_lead", "tenant_id", "lead_id"),
    )


class UsageEvent(Base):
    """One paid/external call (LLM, embedding, ingestion, WhatsApp send, email)."""

    __tablename__ = "usage_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True
    )
    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id", ondelete="SET NULL"), nullable=True
    )
    agent_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 'llm' | 'embedding' | 'ingestion' | 'whatsapp_send' | 'email'
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str | None] = mapped_column(Text, nullable=True)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    units: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False, default=0)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "kind IN ('llm', 'embedding', 'ingestion', 'whatsapp_send', 'email')",
            name="usage_events_kind_check",
        ),
        Index("idx_usage_events_tenant_created", "tenant_id", "created_at"),
        Index("idx_usage_events_kind_created", "kind", "created_at"),
    )


class AdminAuditLog(Base):
    """Every admin action and every admin view of customer chats."""

    __tablename__ = "admin_audit_log"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    admin_email: Mapped[str] = mapped_column(Text, nullable=False)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True
    )
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (Index("idx_admin_audit_created", "created_at"),)


class Product(Base):
    """A product/menu item found by the website crawl or uploaded via CSV."""

    __tablename__ = "products"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    dedup_key: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    currency: Mapped[str] = mapped_column(Text, nullable=False, default="INR", server_default="INR")
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    sku: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 'crawl' | 'csv' | 'manual'
    source: Mapped[str] = mapped_column(Text, nullable=False, default="manual", server_default="manual")
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    embedding: Mapped[list[float]] = mapped_column(Vector(768), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "dedup_key", name="uq_products_tenant_dedup"),
        CheckConstraint("source IN ('crawl', 'csv', 'manual')", name="ck_products_source"),
        Index("idx_products_tenant_active", "tenant_id", "is_active"),
    )


class CrawlJob(Base):
    """One website scan. Pages live in crawl_pages and are processed by a queue worker."""

    __tablename__ = "crawl_jobs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    root_url: Mapped[str] = mapped_column(Text, nullable=False)
    # 'running' | 'done' | 'failed' | 'cancelled'
    status: Mapped[str] = mapped_column(Text, nullable=False, default="running", server_default="running")
    page_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=10, server_default="10")
    pages_found: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    pages_done: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    pages_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    sitemap_checked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    products_available: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    products_planned: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    pages_available: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'done', 'failed', 'cancelled')", name="ck_crawl_jobs_status"
        ),
        Index("idx_crawl_jobs_tenant_started", "tenant_id", "started_at"),
        Index("idx_crawl_jobs_status", "status"),
    )


class CrawlPage(Base):
    """One URL of a tenant's site. The row survives re-crawls so exclusions stick."""

    __tablename__ = "crawl_pages"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("crawl_jobs.id", ondelete="CASCADE"), nullable=False
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    depth: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    # 'queued' | 'fetching' | 'done' | 'failed' | 'skipped' | 'excluded'
    status: Mapped[str] = mapped_column(Text, nullable=False, default="queued", server_default="queued")
    content_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    chunks_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    products_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "url", name="uq_crawl_pages_tenant_url"),
        CheckConstraint(
            "status IN ('queued', 'fetching', 'done', 'failed', 'skipped', 'excluded')",
            name="ck_crawl_pages_status",
        ),
        Index("idx_crawl_pages_job_status", "job_id", "status"),
        Index("idx_crawl_pages_tenant", "tenant_id"),
    )


class QueueToken(Base):
    """One daily OPD / service token in a clinic's live queue."""

    __tablename__ = "queue_tokens"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id", ondelete="SET NULL"), nullable=True
    )
    queue_date: Mapped[date] = mapped_column(Date, nullable=False)
    session_key: Mapped[str] = mapped_column(Text, nullable=False, default="default", server_default="default")
    token_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default=QueueTokenStatus.PENDING_APPROVAL.value, server_default="pending_approval"
    )
    source: Mapped[str] = mapped_column(Text, nullable=False, default="web", server_default="web")
    customer_name: Mapped[str] = mapped_column(Text, nullable=False)
    customer_phone: Mapped[str] = mapped_column(Text, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notified_approaching_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    notified_next_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    website_connection_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("website_connections.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending_approval', 'waiting', 'called', 'served', 'skipped', 'cancelled')",
            name="ck_queue_tokens_status",
        ),
        CheckConstraint(
            "source IN ('whatsapp', 'web', 'walkin')",
            name="ck_queue_tokens_source",
        ),
        Index(
            "idx_queue_tokens_tenant_date_session",
            "tenant_id",
            "queue_date",
            "session_key",
            "status",
        ),
    )


class StaffUser(Base):
    """Tenant-scoped staff account (receptionist or admin) invited by email."""

    __tablename__ = "staff_users"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    email: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    invited_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        CheckConstraint("role IN ('receptionist', 'admin')", name="ck_staff_users_role"),
        Index("idx_staff_users_tenant_role", "tenant_id", "role"),
    )


class WebsiteConnection(Base):
    """External website connected to a tenant via OAuth 2.1 or manual key."""

    __tablename__ = "website_connections"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    site_name: Mapped[str] = mapped_column(Text, nullable=False)
    origin: Mapped[str] = mapped_column(Text, nullable=False)
    publishable_key_prefix: Mapped[str] = mapped_column(Text, nullable=False)
    publishable_key_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        Index("idx_website_connections_tenant_active", "tenant_id", "is_active"),
        Index("idx_website_connections_tenant_origin", "tenant_id", "origin"),
    )


class OAuthAuthCode(Base):
    """Short-lived single-use OAuth 2.1 + PKCE authorization code."""

    __tablename__ = "oauth_auth_codes"

    code_hash: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    site_name: Mapped[str] = mapped_column(Text, nullable=False)
    origin: Mapped[str] = mapped_column(Text, nullable=False)
    redirect_uri: Mapped[str] = mapped_column(Text, nullable=False)
    code_challenge: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("idx_oauth_auth_codes_tenant_exp", "tenant_id", "expires_at"),
    )


class SemanticAnswerCache(Base):
    """Tenant-scoped L2 pgvector cache for approved FAQ/pricing RAG responses."""

    __tablename__ = "semantic_answer_cache"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    language: Mapped[str] = mapped_column(Text, nullable=False)
    variant: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    chunk_fingerprint: Mapped[str] = mapped_column(Text, nullable=False)
    extracted_service: Mapped[str | None] = mapped_column(Text, nullable=True)
    normalized_query: Mapped[str] = mapped_column(Text, nullable=False)
    query_embedding: Mapped[list[float]] = mapped_column(Vector(768), nullable=False)
    response_json: Mapped[str] = mapped_column(Text, nullable=False)
    hit_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_hit_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        Index(
            "idx_semantic_cache_lookup",
            "tenant_id",
            "language",
            "variant",
            "chunk_fingerprint",
        ),
    )
