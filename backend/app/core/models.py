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
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    RESCHEDULED = "rescheduled"


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    business_name: Mapped[str] = mapped_column(Text, nullable=False)
    business_category: Mapped[str] = mapped_column(Text, nullable=False, default="clinic")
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
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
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
