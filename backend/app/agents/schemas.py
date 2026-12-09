"""Strict Pydantic v2 I/O contracts for all 6 agents (mirrors docs/AGENTS_SPEC.md)."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field

LanguageCode = Literal["en", "hi", "mr", "hinglish"]
LeadStateLiteral = Literal[
    "NEW", "QUALIFYING", "SLOT_PROPOSED", "BOOKED", "COLD", "ESCALATED"
]


class ChatTurn(BaseModel):
    role: Literal["customer", "assistant"]
    content: str


# -----------------------------------------------------------------------------
# Agent 1: Intake & Language Router
# -----------------------------------------------------------------------------

RouterIntent = Literal[
    "faq_pricing",
    "booking_request",
    "slot_confirmation",
    "reschedule_cancel",
    "greeting",
    "discount_request",
    "complaint_anger",
    "human_request",
    "out_of_scope",
]
Sentiment = Literal["positive", "neutral", "frustrated", "angry"]
TargetAgent = Literal["2_rag", "3_booking", "escalate"]
EngagementQuality = Literal["genuine", "chitchat", "spam"]


class RouterInput(BaseModel):
    tenant_id: uuid.UUID
    lead_id: uuid.UUID
    current_state: LeadStateLiteral
    business_name: str
    message_text: str
    recent_history: list[ChatTurn] = Field(default_factory=list)
    booking_enabled: bool = True
    business_type: str = "services"


class RouterOutput(BaseModel):
    detected_language: LanguageCode
    intent: RouterIntent
    sentiment: Sentiment
    requires_escalation: bool = False
    escalation_reason: str | None = None
    extracted_service: str | None = None
    extracted_date_time_text: str | None = None
    target_agent: TargetAgent
    engagement_quality: EngagementQuality = "genuine"
    asks_location: bool = False
    asks_product: bool = False


# -----------------------------------------------------------------------------
# Agent 2: Catalog & FAQ RAG
# -----------------------------------------------------------------------------


class RetrievedChunk(BaseModel):
    chunk_id: uuid.UUID
    source_label: str
    content: str
    similarity: float
    url: str | None = None
    kind: Literal["chunk", "product", "profile"] = "chunk"


class ChatAttachment(BaseModel):
    """A card shown under an assistant reply. Built from database rows only, never model text."""

    type: Literal["product", "link", "location", "token"]
    title: str = ""
    url: str | None = None
    image_url: str | None = None
    description: str | None = None
    price: float | None = None
    currency: str | None = None
    address: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    token_number: int | None = None
    token_status: str | None = None
    session_label: str | None = None
    queue_date: str | None = None
    people_ahead: int | None = None
    est_wait_minutes: int | None = None
    customer_name: str | None = None
    appointment_info: str | None = None


class QuotedPrice(BaseModel):
    service: str
    amount: float
    currency: str = "INR"


class RagInput(BaseModel):
    tenant_id: uuid.UUID
    lead_id: uuid.UUID
    detected_language: LanguageCode
    query_text: str
    retrieved_chunks: list[RetrievedChunk] = Field(default_factory=list)
    recent_history: list[ChatTurn] = Field(default_factory=list)
    booking_enabled: bool = True
    business_type: str = "services"


class RagOutput(BaseModel):
    draft_reply: str
    cited_chunk_ids: list[uuid.UUID] = Field(default_factory=list)
    quoted_prices: list[QuotedPrice] = Field(default_factory=list)
    has_sufficient_context: bool = True
    suggested_next_state: Literal["QUALIFYING", "ESCALATED"] = "QUALIFYING"
    should_offer_booking: bool = False


# -----------------------------------------------------------------------------
# Agent 3: Qualifier & Slot-Booking
# -----------------------------------------------------------------------------


class TimeSlot(BaseModel):
    start_iso: str
    end_iso: str


class GroundingChunk(BaseModel):
    chunk_id: uuid.UUID
    content: str


class ServiceIntakeRule(BaseModel):
    service_keyword: str = Field(min_length=1, max_length=120)
    question: str = Field(min_length=3, max_length=300)
    required: bool = True


class ActiveAppointmentSummary(BaseModel):
    id: uuid.UUID
    service_name: str
    start_iso: str
    end_iso: str
    status: str
    display_time: str | None = None


class BookingInput(BaseModel):
    tenant_id: uuid.UUID
    lead_id: uuid.UUID
    detected_language: LanguageCode
    timezone: str = "Asia/Kolkata"
    current_state: Literal["NEW", "QUALIFYING", "SLOT_PROPOSED", "BOOKED"]
    customer_name: str | None = None
    customer_contact_phone: str | None = None
    require_contact: bool = False
    interested_service: str | None = None
    active_appointment: ActiveAppointmentSummary | None = None
    proposed_slots: list[TimeSlot] = Field(default_factory=list)
    available_slots: list[TimeSlot] = Field(default_factory=list)
    service_chunks: list[GroundingChunk] = Field(default_factory=list)
    service_intake_rules: list[ServiceIntakeRule] = Field(default_factory=list)
    recent_history: list[ChatTurn] = Field(default_factory=list)
    message_text: str


class BookingOutput(BaseModel):
    action: Literal["ask_details", "propose_slots", "confirm_booking", "cancel_booking", "escalate"]
    draft_reply: str
    selected_slot: TimeSlot | None = None
    newly_proposed_slots: list[TimeSlot] = Field(default_factory=list)
    service_name: str | None = None
    quoted_price: float | None = None
    customer_name: str | None = None
    intake_complete: bool = True
    intake_notes: str | None = None
    needs_contact: bool = False
    cited_chunk_ids: list[uuid.UUID] = Field(default_factory=list)
    next_state: Literal["QUALIFYING", "SLOT_PROPOSED", "BOOKED", "ESCALATED"]


# -----------------------------------------------------------------------------
# Agent 4: Autonomous Chaser
# -----------------------------------------------------------------------------


class ChaserInput(BaseModel):
    tenant_id: uuid.UUID
    lead_id: uuid.UUID
    business_name: str
    detected_language: LanguageCode
    chaser_step: int = Field(ge=1, le=3)
    interested_service: str | None = None
    last_assistant_message: str
    booking_enabled: bool = True


class ChaserOutput(BaseModel):
    followup_message: str
    next_state: Literal["QUALIFYING", "SLOT_PROPOSED", "COLD"]


# -----------------------------------------------------------------------------
# Agent 5: Pre-Flight Critic
# -----------------------------------------------------------------------------

ViolationType = Literal[
    "none",
    "unverified_price",
    "unauthorized_discount",
    "unverified_timing",
    "invented_slot",
    "tone_or_anger",
    "medical_legal_advice",
]


class CriticInput(BaseModel):
    tenant_id: uuid.UUID
    customer_message: str
    draft_reply: str
    source_agent: Literal["2_rag", "3_booking"]
    grounding_chunks: list[GroundingChunk] = Field(default_factory=list)
    available_slots: list[TimeSlot] = Field(default_factory=list)


class CriticOutput(BaseModel):
    approved: bool
    violation_type: ViolationType = "none"
    reason: str
    should_escalate: bool = False
    correction_instruction: str | None = None


# -----------------------------------------------------------------------------
# Agent 6: Daily Digest & Owner Command Parser
# -----------------------------------------------------------------------------


class OwnerCommandOutput(BaseModel):
    command_type: Literal["block_calendar", "update_note", "resume_lead", "unknown"]
    start_iso: str | None = None
    end_iso: str | None = None
    note_content: str | None = None
    target_customer_phone: str | None = None
    owner_confirmation_reply: str
