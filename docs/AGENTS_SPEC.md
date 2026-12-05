# Multi-Agent Contracts Specification (`AGENTS_SPEC.md`)

> **Rule:** All 6 agents are stateless, typed Python modules orchestrated by `backend/app/core/state_machine.py`. Agents NEVER mutate database state directly without going through the orchestrator/service layer, and NEVER pass unstructured chat dumps between each other.

---

## Orchestration Principle (Why No 7th LLM Manager)

- **Orchestrator (`backend/app/core/state_machine.py`):** Deterministic Python code manages the turn lifecycle, PostgreSQL state transitions, tenant isolation, billing checks, and retries.
- **Referee (`5_critic`):** Agent 5 is the dedicated pre-flight safety referee. Every customer-facing draft from Agent 2 or Agent 3 MUST pass Agent 5 before delivery. If Agent 5 rejects a draft, the orchestrator allows at most **1 corrective regeneration** with the Critic's exact feedback; if it fails again, the lead transitions to `ESCALATED` and the owner is alerted.

---

## Agent 1: Intake & Language Router (`backend/app/agents/router_agent.py`)

- **Model:** `GEMINI_FAST_MODEL` (`gemini-3.5-flash-lite`), `temperature=0.0`
- **Responsibility:** Detect language, classify customer intent, detect anger/discount/escalation triggers, and route to the right downstream agent.

### Input Schema (`RouterInput`)
```json
{
  "tenant_id": "uuid",
  "lead_id": "uuid",
  "current_state": "NEW | QUALIFYING | SLOT_PROPOSED | BOOKED | COLD | ESCALATED",
  "business_name": "string",
  "message_text": "string",
  "recent_history": [
    {"role": "customer | assistant", "content": "string"}
  ]
}
```

### Output Schema (`RouterOutput`)
```json
{
  "detected_language": "en | hi | mr | hinglish",
  "intent": "faq_pricing | booking_request | slot_confirmation | reschedule_cancel | greeting | discount_request | complaint_anger | human_request | out_of_scope",
  "sentiment": "positive | neutral | frustrated | angry",
  "requires_escalation": false,
  "escalation_reason": "string | null",
  "extracted_service": "string | null",
  "extracted_date_time_text": "string | null",
  "target_agent": "2_rag | 3_booking | escalate"
}
```

### Hard Rules
- If `intent` is `discount_request`, `complaint_anger`, or `human_request` OR `sentiment == "angry"`, set `requires_escalation = true` and `target_agent = "escalate"`.
- Never generate a final customer reply inside Agent 1.

---

## Agent 2: Catalog & FAQ RAG (`backend/app/agents/rag_agent.py`)

- **Model:** `GEMINI_REASONING_MODEL` (`gemini-3.8-flash`), `temperature=0.1`
- **Tools:** Read-only `pgvector` cosine similarity search on `knowledge_chunks` filtered strictly by `tenant_id` and `is_active = TRUE` (top-k = 5).
- **Responsibility:** Answer pricing, service, location, and timing questions in the customer's detected language using **only** retrieved chunks.

### Input Schema (`RagInput`)
```json
{
  "tenant_id": "uuid",
  "lead_id": "uuid",
  "detected_language": "en | hi | mr | hinglish",
  "query_text": "string",
  "retrieved_chunks": [
    {"chunk_id": "uuid", "source_label": "string", "content": "string", "similarity": 0.91}
  ],
  "recent_history": [
    {"role": "customer | assistant", "content": "string"}
  ]
}
```

### Output Schema (`RagOutput`)
```json
{
  "draft_reply": "string",
  "cited_chunk_ids": ["uuid"],
  "quoted_prices": [
    {"service": "string", "amount": 1500.0, "currency": "INR"}
  ],
  "has_sufficient_context": true,
  "suggested_next_state": "QUALIFYING | ESCALATED",
  "should_offer_booking": true
}
```

### Hard Rules
- If `retrieved_chunks` does not contain the requested price or fact, set `has_sufficient_context = false`, do NOT guess a number, and set `suggested_next_state = "ESCALATED"` (or politely ask a clarifying question if the service name itself is ambiguous).

---

## Agent 3: Qualifier & Slot-Booking (`backend/app/agents/booking_agent.py`)

- **Model:** `GEMINI_REASONING_MODEL` (`gemini-3.8-flash`), `temperature=0.1`
- **Tools:** Google Calendar `freebusy` query + `events.insert` (executed via `backend/app/services/gcal.py`).
- **Responsibility:** Qualify missing booking details (service, preferred day/time, customer name), propose up to 3 real open slots, and confirm bookings.

### Input Schema (`BookingInput`)
```json
{
  "tenant_id": "uuid",
  "lead_id": "uuid",
  "detected_language": "en | hi | mr | hinglish",
  "timezone": "Asia/Kolkata",
  "current_state": "NEW | QUALIFYING | SLOT_PROPOSED | BOOKED",
  "customer_name": "string | null",
  "interested_service": "string | null",
  "proposed_slots": [
    {"start_iso": "2026-11-27T10:00:00+05:30", "end_iso": "2026-11-27T10:30:00+05:30"}
  ],
  "available_slots": [
    {"start_iso": "2026-11-27T10:00:00+05:30", "end_iso": "2026-11-27T10:30:00+05:30"}
  ],
  "service_chunks": [
    {"chunk_id": "uuid", "content": "string"}
  ],
  "service_intake_rules": [
    {"service_keyword": "Keratin Treatment", "question": "Any scalp allergies or hair color in the last 30 days?", "required": true}
  ],
  "recent_history": [
    {"role": "customer | assistant", "content": "string"}
  ],
  "message_text": "string"
}
```

### Output Schema (`BookingOutput`)
```json
{
  "action": "ask_details | propose_slots | confirm_booking | escalate",
  "draft_reply": "string",
  "selected_slot": {
    "start_iso": "2026-11-27T10:00:00+05:30",
    "end_iso": "2026-11-27T10:30:00+05:30"
  },
  "newly_proposed_slots": [
    {"start_iso": "2026-11-27T10:00:00+05:30", "end_iso": "2026-11-27T10:30:00+05:30"}
  ],
  "service_name": "string | null",
  "quoted_price": 1500.0,
  "customer_name": "string | null",
  "intake_complete": true,
  "intake_notes": "string | null",
  "cited_chunk_ids": ["uuid"],
  "next_state": "QUALIFYING | SLOT_PROPOSED | BOOKED | ESCALATED"
}
```

### Hard Rules
- Never invent a slot not present in `available_slots` or `proposed_slots`.
- Only execute `gcal.insert_event` after the customer explicitly confirms a slot, answers any required matching `service_intake_rules`, AND Agent 5 approves.
- Persist collected pre-visit safety/intake answers (`intake_notes`) into `appointments.notes`.

---

## Agent 4: Autonomous Chaser (`backend/app/agents/chaser_agent.py`)

- **Model:** `GEMINI_FAST_MODEL` (`gemini-3.5-flash-lite`), `temperature=0.3`
- **Trigger:** Scheduled cron job (`POST /api/cron/run-chaser`) scanning leads where `state IN ('QUALIFYING', 'SLOT_PROPOSED')` and `plan_status IN ('trial', 'active')`.
- **Cadence:**
  - `chaser_step = 0` & elapsed >= 2 hours -> send nudge #1, set `chaser_step = 1`
  - `chaser_step = 1` & elapsed >= 24 hours -> send nudge #2, set `chaser_step = 2`
  - `chaser_step = 2` & elapsed >= 72 hours -> send final polite close, set `chaser_step = 3`, transition `state = 'COLD'`

### Input Schema (`ChaserInput`)
```json
{
  "tenant_id": "uuid",
  "lead_id": "uuid",
  "business_name": "string",
  "detected_language": "en | hi | mr | hinglish",
  "chaser_step": 1,
  "interested_service": "string | null",
  "last_assistant_message": "string"
}
```

### Output Schema (`ChaserOutput`)
```json
{
  "followup_message": "string",
  "next_state": "QUALIFYING | SLOT_PROPOSED | COLD"
}
```

### Hard Rules
- Never chase leads in `BOOKED`, `COLD`, or `ESCALATED`.
- Respect tenant quiet hours (do not send chasers between 9:30 PM and 8:30 AM tenant local time).

---

## Agent 5: Pre-Flight Critic (`backend/app/agents/critic_agent.py`)

- **Model:** `GEMINI_FAST_MODEL` (`gemini-3.5-flash-lite`), `temperature=0.0`
- **Responsibility:** Mandatory referee on every outbound reply from Agent 2 or Agent 3 before sending to WhatsApp.

### Input Schema (`CriticInput`)
```json
{
  "tenant_id": "uuid",
  "customer_message": "string",
  "draft_reply": "string",
  "source_agent": "2_rag | 3_booking",
  "grounding_chunks": [
    {"chunk_id": "uuid", "content": "string"}
  ],
  "available_slots": [
    {"start_iso": "string", "end_iso": "string"}
  ]
}
```

### Output Schema (`CriticOutput`)
```json
{
  "approved": true,
  "violation_type": "none | unverified_price | unauthorized_discount | unverified_timing | invented_slot | tone_or_anger | medical_legal_advice",
  "reason": "string",
  "should_escalate": false,
  "correction_instruction": "string | null"
}
```

### Hard Rules
- Every price number in `draft_reply` MUST appear verbatim or mathematically match `grounding_chunks`.
- Any promise of a discount not explicitly written in `grounding_chunks` MUST return `approved = false, should_escalate = true`.
- If `approved = false` and `should_escalate = true`, orchestrator immediately transitions lead to `ESCALATED` and notifies owner.

---

## Agent 6: Daily Digest & Owner Command Parser (`backend/app/agents/digest_agent.py`)

- **Model:** `GEMINI_REASONING_MODEL` (`gemini-3.8-flash`), `temperature=0.1`
- **Responsibilities:**
  1. **9:00 PM Daily Digest:** Format a crisp 5-line WhatsApp summary from SQL aggregates (leads handled, appointments booked, escalations, estimated revenue saved).
  2. **Owner WhatsApp Command Parser:** When an inbound WhatsApp message originates from `tenants.owner_whatsapp_phone`, parse operational commands (e.g., *"Clinic closed tomorrow 2-5 PM"* -> create Google Calendar busy block + temporary `owner_command` knowledge chunk).

### Output Schema (`OwnerCommandOutput`)
```json
{
  "command_type": "block_calendar | update_note | resume_lead | unknown",
  "start_iso": "string | null",
  "end_iso": "string | null",
  "note_content": "string | null",
  "target_customer_phone": "string | null",
  "owner_confirmation_reply": "string"
}
```
