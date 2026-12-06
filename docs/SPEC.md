# Product Specification (North Star) — Zero-Leakage Multi-Agent Lead & Booking SaaS

> **Purpose:** This file is the permanent product anchor. Whenever you are unsure what to build, whether a feature belongs in v1, or how a flow should behave, refer here.

---

## 1. Mission & North Star

Local service businesses (clinics, salons, spas, consultants) lose 30–50% of inbound WhatsApp leads due to slow replies, after-hours inquiries, and forgotten follow-ups.

**Goal:** Build a zero-leakage, multi-tenant AI lead & booking SaaS that:
1. Answers customer WhatsApp messages in **English, Hindi, or Marathi** within **3–4 seconds** using only the business's verified rate card / FAQ.
2. Qualifies the lead, checks live **Google Calendar** availability, and books appointments automatically.
3. Follows up with silent leads at **2h, 24h, and 72h** without human effort.
4. Immediately escalates discount requests, anger, or unverified questions to the business owner's personal WhatsApp.
5. Sends a 5-line **9:00 PM Daily Digest** to the owner on WhatsApp and accepts owner WhatsApp commands (e.g., *"Clinic closed tomorrow 2-5 PM"*).

---

## 2. Core User Interfaces & Flows (v1)

### 2.1 Vendor Onboarding Portal (`web/` — Done Once in 10 Minutes)
1. Business owner signs up and enters basic business profile (name, timezone, owner personal WhatsApp number, working hours).
2. Uploads rate card (PDF or image) and/or pastes website / Google Maps URL -> ingested into `knowledge_chunks` (`vector(768)`).
3. Clicks **"Connect Google Calendar"** (OAuth 2.0) -> encrypted refresh/access tokens stored on `tenants`.
4. Clicks **"Connect WhatsApp"** (Meta Embedded Signup v4) -> WABA ID, Phone Number ID, and token stored on `tenants`.
5. Selects billing plan:
   - **India (Razorpay Subscriptions):** ₹1 UPI AutoPay 7-day trial -> ₹2,499 (Starter) / ₹4,999 (Growth) / ₹9,999 (Business) per month, with 5,000 / 12,000 / 30,000 replies and unlimited follow-ups.
   - **Global (Dodo Payments MoR):** $49 (Starter) / $99 (Growth) / $199 (Business) per month.
6. Minimal Vendor Settings View:
   - Toggle **Draft Mode** (AI drafts replies for approval / logs without auto-sending) vs. **Auto-Pilot Mode** (AI sends directly after Critic approval).
   - Read-only **Lead Log** table showing recent leads, current state, and message count.

### 2.2 End-Customer Experience (WhatsApp)
1. Customer messages the business's regular WhatsApp number at any hour in English, Hindi, Marathi, or Hinglish.
2. Deterministic orchestrator loads `(tenant, lead)` from PostgreSQL and routes through Agents 1 -> 2/3 -> 5.
3. Customer receives a grounded reply in their language within 3–4 seconds.
4. When ready to book, Agent 3 proposes real available Google Calendar slots, confirms the booking, inserts the calendar event, and transitions the lead to `BOOKED`.
5. If the customer stops replying mid-conversation (`QUALIFYING` or `SLOT_PROPOSED`), Agent 4 sends polite follow-ups at 2h, 24h, and 72h, then marks the lead `COLD`.

### 2.3 Business Owner Experience (Zero Daily Dashboard Logins)
1. Confirmed appointments automatically appear on their existing Google Calendar.
2. High-risk events (discount request, complaint/anger, Critic rejection, medical/legal advice) immediately transition the lead to `ESCALATED` and ping the owner's personal WhatsApp with customer summary + 1-tap `wa.me/<phone>` reply link.
3. At 9:00 PM local tenant time, Agent 6 sends a 5-line WhatsApp summary: total leads, booked count, escalated count, estimated revenue saved.
4. Owner can text operational commands from their personal WhatsApp (e.g., *"Clinic closed tomorrow 2-5 PM"*) -> Agent 6 parses and blocks the slot on Google Calendar.

### 2.4 Founder Admin View (`web/admin`)
One internal read-only table displaying:
- Active tenants & `plan_status` (`trial`, `active`, `past_due`, `cancelled`)
- Monthly conversation counts per tenant
- LLM token spend per tenant
- MRR collected via Razorpay and Dodo Payments

---

## 3. Strict Lead State Machine

Every lead in PostgreSQL (`leads.state`) must follow only these valid transitions:

| Current State | Allowed Next States | Trigger |
| --- | --- | --- |
| `NEW` | `QUALIFYING`, `BOOKED`, `ESCALATED` | First inbound message classified |
| `QUALIFYING` | `SLOT_PROPOSED`, `BOOKED`, `COLD`, `ESCALATED` | Service/timing discussed or 72h chaser timeout |
| `SLOT_PROPOSED` | `BOOKED`, `QUALIFYING`, `COLD`, `ESCALATED` | Customer confirms slot, asks new Q, or times out |
| `BOOKED` | `QUALIFYING`, `ESCALATED` | Customer asks to reschedule or raises issue |
| `COLD` | `QUALIFYING`, `ESCALATED` | Customer re-engages later |
| `ESCALATED` | `QUALIFYING`, `BOOKED` | Only after owner explicitly hands back / resolves |

**Rule:** While a lead is in `ESCALATED` state, automated AI replies and Agent 4 chasers are **paused** for that lead so the AI never talks over the business owner.

---

## 4. Non-Goals / Scope Fence (Explicitly OUT of Scope for v1)

Do NOT build any of the following in v1:
- Custom native mobile app (iOS/Android) for vendors or customers.
- Multi-staff / multi-doctor shift roster builder (v1 binds 1 Google Calendar per tenant).
- Full CRM pipeline editor, Kanban board, or drag-and-drop workflow builder.
- Voice call handling or WhatsApp audio note transcription (unless explicitly added in v2).
- Meta Embedded Signup v2/v3 (deprecated Oct 15, 2026 — build exclusively on v4).
- A 7th LLM "supervisor/manager" agent (orchestration is deterministic Python in `state_machine.py`; quality refereeing is Agent 5 Critic).
- Bulk outbound marketing / broadcast campaigns.

---

## 5. Non-Functional Requirements & Guardrails

1. **Tenant Isolation:** Every query on tenant-owned tables MUST filter by `tenant_id`. Cross-tenant data leakage is a P0 defect.
2. **Zero Hallucinated Prices:** Every numeric price, fee, discount, or clinic timing in an outbound message must be verified by Agent 5 against `knowledge_chunks`.
3. **Billing Gate:** Tenants with `plan_status` in (`past_due`, `cancelled`, `expired`) must not execute LLM pipelines on inbound messages.
4. **Idempotency:** Duplicate Meta webhook deliveries (same `whatsapp_msg_id`) must be safely ignored.
5. **Latency Target:** P95 webhook-to-WhatsApp-send latency <= 4 seconds.
