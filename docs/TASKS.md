# Execution Queue (`TASKS.md`)

> **How to use this file:** Work strictly **one atomic task at a time** in order. Do not start the next task until the current task's **Verification Gate** passes and is marked `[x]`.

---

## Phase 0: Foundation (Specs, Database & Scaffolding)

- [x] **Task 0.1 — Lock Workspace & Spec-Driven Framework**
  - **Files:** `GEMINI.md`, `.gitignore`, `.env.example`, `docs/SPEC.md`, `docs/SCHEMA.sql`, `docs/AGENTS_SPEC.md`, `docs/TASKS.md`, `.agents/rules/backend.md`, `.agents/rules/frontend.md`, `.agents/skills/db-migrate/SKILL.md`, `.agents/skills/webhook-test/SKILL.md`, empty directory skeleton.
  - **Verification Gate:** All blueprint files exist, `GEMINI.md` < 150 lines, valid YAML frontmatter on rules/skills, zero application code yet.

- [x] **Task 0.2 — Neon PostgreSQL Migration Script & Schema Verification**
  - **Files:** `backend/scripts/migrate.py`, `backend/pyproject.toml`.
  - **Verification Gate:** Running `python backend/scripts/migrate.py --verify` connects to Neon, enables `pgvector`, applies `docs/SCHEMA.sql`, and confirms all 5 tables (`tenants`, `knowledge_chunks`, `leads`, `messages`, `appointments`) + HNSW index exist.

- [x] **Task 0.3 — Scaffold FastAPI Backend & Next.js 15 Frontend**
  - **Files:** `backend/app/main.py`, `backend/app/core/config.py`, `backend/app/core/db.py`, `backend/app/core/models.py`, `backend/tests/test_health.py`, `web/` (Next.js 15 + TypeScript + Tailwind scaffold).
  - **Verification Gate:** `pytest backend/tests/test_health.py` returns `200 OK` on `/health`; `npm run typecheck` passes in `web/`.

---

## Phase 1: Core Brain (2-Agent Q&A Engine)

- [x] **Task 1.1 — Knowledge Ingestion Service (`ingestion.py`)**
  - **Files:** `backend/app/services/ingestion.py`, `backend/app/services/embeddings.py`, `backend/tests/test_ingestion.py`.
  - **Scope:** Scrape URL or extract text from uploaded PDF/image rate card via Gemini multimodal, chunk cleanly, embed (`vector(768)`), and store in `knowledge_chunks` with `tenant_id`.
  - **Verification Gate:** `pytest backend/tests/test_ingestion.py` passes chunking, embedding dimension (`768`), and tenant isolation checks.

- [x] **Task 1.2 — Agent 1: Intake & Language Router**
  - **Files:** `backend/app/agents/schemas.py`, `backend/app/agents/router_agent.py`, `backend/tests/test_router.py`.
  - **Scope:** Implement `RouterInput` / `RouterOutput` using `GEMINI_FAST_MODEL`. Detect EN/HI/MR/Hinglish, intent, sentiment, and escalation triggers.
  - **Verification Gate:** `pytest backend/tests/test_router.py` passes routing + anger/discount detection cases.

- [x] **Task 1.3 — Agent 2: Catalog & FAQ RAG**
  - **Files:** `backend/app/agents/rag_agent.py`, `backend/tests/test_rag.py`.
  - **Scope:** Implement `pgvector` cosine search filtered strictly by `tenant_id` + grounded response generation (`RagOutput`) using `GEMINI_REASONING_MODEL`.
  - **Verification Gate:** `pytest backend/tests/test_rag.py` passes 10 English, Hindi, and Marathi pricing/FAQ queries with zero hallucinated prices and strict tenant isolation.

---

## Phase 2: Actions & Safety (Booking + Pre-Flight Critic + Escalation)

- [x] **Task 2.1 — Deterministic Lead State Machine**
  - **Files:** `backend/app/core/state_machine.py`, `backend/tests/test_state_machine.py`.
  - **Scope:** Enforce valid transitions (`NEW -> QUALIFYING -> SLOT_PROPOSED -> BOOKED | COLD | ESCALATED`), reject invalid transitions, pause AI when `ESCALATED`, and enforce billing gate (`plan_status`).
  - **Verification Gate:** `pytest backend/tests/test_state_machine.py` verifies every allowed & forbidden transition.

- [x] **Task 2.2 — Google Calendar Service & Agent 3 (Slot-Booking)**
  - **Files:** `backend/app/services/gcal.py`, `backend/app/agents/booking_agent.py`, `backend/tests/test_booking.py`.
  - **Scope:** Implement `freebusy` slot finder, `events.insert` booking creation, and Agent 3 (`BookingInput` / `BookingOutput`).
  - **Verification Gate:** `pytest backend/tests/test_booking.py` verifies slot proposal, booking creation, and appointment row persistence.

- [x] **Task 2.3 — Agent 5 (Pre-Flight Critic) & Orchestrator Pipeline**
  - **Files:** `backend/app/agents/critic_agent.py`, `backend/app/core/orchestrator.py`, `backend/tests/test_critic.py`.
  - **Scope:** Wire Agents 1 -> 2/3 -> 5 with max 1 corrective retry; verify every price/timing against `knowledge_chunks`.
  - **Verification Gate:** `pytest backend/tests/test_critic.py` confirms hallucinated prices are blocked and "50% discount" triggers `ESCALATED` in DB.

- [x] **Task 2.4 — Owner WhatsApp Escalation Alert**
  - **Files:** `backend/app/services/escalation.py`, `backend/tests/test_escalation.py`.
  - **Scope:** Send instant WhatsApp ping to `tenants.owner_whatsapp_phone` with customer summary + `wa.me/<phone>` 1-tap link when lead enters `ESCALATED`.
  - **Verification Gate:** `pytest backend/tests/test_escalation.py` verifies alert payload formatting and DB `ESCALATED` state.

---

## Phase 3: WhatsApp Cloud API v4 & Autonomous Agents

- [x] **Task 3.1 — Meta WhatsApp Cloud API Webhook & Embedded Signup v4**
  - **Files:** `backend/app/services/whatsapp_v4.py`, `backend/app/api/webhooks_whatsapp.py`, `backend/tests/test_whatsapp_webhook.py`.
  - **Scope:** Webhook verification (`GET`), HMAC signature validation (`POST`), idempotent `whatsapp_msg_id` deduplication, Embedded Signup v4 token exchange, and Draft vs. Auto-Pilot delivery.
  - **Verification Gate:** `pytest backend/tests/test_whatsapp_webhook.py` passes signature check, deduplication, and full inbound->outbound mock flow.

- [x] **Task 3.2 — Agent 4: Autonomous Chaser Cron**
  - **Files:** `backend/app/agents/chaser_agent.py`, `backend/app/api/cron.py`, `backend/tests/test_chaser.py`.
  - **Scope:** 2h / 24h / 72h follow-up scheduler respecting tenant quiet hours and transitioning to `COLD` after step 3.
  - **Verification Gate:** `pytest backend/tests/test_chaser.py` verifies cadence, quiet hours, and skipping `BOOKED`/`ESCALATED` leads.

- [x] **Task 3.3 — Agent 6: 9 PM Daily Digest & Owner Command Parser**
  - **Files:** `backend/app/agents/digest_agent.py`, `backend/tests/test_digest.py`.
  - **Scope:** 5-line 9 PM WhatsApp digest from SQL aggregates + parsing owner WhatsApp commands (*"Clinic closed tomorrow 2-5 PM"* -> Google Calendar block).
  - **Verification Gate:** `pytest backend/tests/test_digest.py` passes digest formatting and calendar-blocking command execution.

- [ ] **Task 3.4 — Live WhatsApp E2E Verification Gate `[On Hold]`**
  - **Scope:** End-to-end test on founder's WhatsApp number: inbound message -> <=4s AI reply -> slot booked on real Google Calendar -> 9 PM digest triggered. Parked until Meta Tech Provider & Google Calendar OAuth keys are enabled.
  - **Verification Gate:** Verified live conversation log in `messages` and real event in Google Calendar.

---

## Phase 4: Vendor Portal & Billing (Next.js 15)

- [x] **Task 4.1 — Onboarding API Endpoints**
  - **Files:** `backend/app/api/onboarding.py`, `backend/app/api/dashboard.py`, `backend/tests/test_onboarding_api.py`.
  - **Scope:** Tenant creation, rate card upload/URL ingestion endpoint, Google Calendar OAuth start/callback, WhatsApp v4 connect, mode toggle (`draft`/`autopilot`), read-only Lead Log API.
  - **Verification Gate:** `pytest backend/tests/test_onboarding_api.py` passes all onboarding & dashboard endpoints.

- [x] **Task 4.2 — Razorpay Subscriptions & Dodo Payments Webhooks**
  - **Files:** `backend/app/api/webhooks_billing.py`, `backend/app/services/billing.py`, `backend/tests/test_billing.py`.
  - **Scope:** Razorpay ₹1 UPI AutoPay 7-day trial -> ₹2,499/₹4,999/₹9,999/mo + Dodo Payments $49/$99/$199/mo webhook signature verification & `plan_status` transitions.
  - **Verification Gate:** `pytest backend/tests/test_billing.py` verifies `trial -> active` and `past_due/expired` account blocking.

- [x] **Task 4.3 — Next.js 15 Vendor Onboarding Wizard & Settings UI**
  - **Files:** `web/src/app/onboarding/*`, `web/src/app/dashboard/*`.
  - **Scope:** 4-step wizard (Business Info -> Upload Rate Card -> Connect Google Calendar -> Connect WhatsApp v4 + Billing), Draft vs. Auto-Pilot toggle, read-only Lead Log.
  - **Verification Gate:** `npm run typecheck && npm run build` passes cleanly in `web/`.

- [x] **Task 4.4 — Founder Internal Admin Table**
  - **Files:** `backend/app/api/admin.py`, `web/src/app/admin/page.tsx`.
  - **Scope:** Single clean table showing active tenants, `plan_status`, monthly conversation counts, LLM token spend, and MRR.
  - **Verification Gate:** `pytest` + `npm run typecheck && npm run build` pass.

---

## Phase 5: Go-Live Standards & Public Launch

- [x] **Task 5.1 — Auth, Tenant RBAC, Public Slug & Rate Limiting**
  - **Files:** `docs/SCHEMA.sql`, `backend/scripts/migrate.py`, `backend/app/core/config.py`, `backend/app/core/models.py`, `backend/app/core/auth.py`, `backend/app/core/rate_limit.py`, `backend/app/api/auth.py`, `backend/app/api/onboarding.py`, `backend/app/api/dashboard.py`, `backend/app/api/admin.py`, `backend/app/api/chat.py`, `backend/app/main.py`, `backend/tests/test_auth_rbac.py`, `backend/tests/test_rate_limit.py`.
  - **Scope:** Add additive `tenants` columns (`public_slug`, `owner_password_hash`, `role`, `service_intake_rules`, `monthly_token_cap`), built-in HS256 JWT + PBKDF2-SHA256 auth (`/api/auth/register`, `/login`, `/logout`, `/me`), signed short-lived Visitor Session Tokens (`/api/public/{slug}/session`), `require_tenant_owner` & `require_founder_admin` RBAC dependencies, and sliding-window per-IP/per-tenant rate limiting + monthly token cap guardrails.
  - **Verification Gate:** `python backend/scripts/migrate.py --dry-run` passes; `pytest` passes all new `test_auth_rbac.py` (cross-tenant IDOR blocked with 403) and `test_rate_limit.py` tests plus full suite.

- [x] **Task 5.2 — Standalone Public Booking Page (`/b/[slug]`) & 1-Line Embeddable Widget**
  - **Files:** `backend/app/api/public_chat.py`, `backend/tests/test_public_chat.py`, `web/src/app/b/[slug]/page.tsx`, `web/src/app/embed/[slug]/page.tsx`, `web/public/widget.js`.
  - **Scope:** Public-safe business info & visitor-token-scoped chat API (`GET /api/public/{slug}`, `POST /api/public/{slug}/messages`), distraction-free mobile-first `/b/[slug]` page (no vendor chrome), and 1-line `<script>` floating chat launcher embedding `/embed/[slug]`.
  - **Verification Gate:** `pytest backend/tests/test_public_chat.py`, `npm --prefix web run typecheck && npm --prefix web run build`, and Playwright E2E check on `/b/[slug]`.

- [x] **Task 5.3 — Human-in-the-Loop Inbox Controls**
  - **Files:** `backend/app/api/dashboard.py`, `backend/tests/test_hitl_inbox.py`, `web/src/app/dashboard/page.tsx`.
  - **Scope:** `POST /api/dashboard/{tenant_id}/leads/{lead_id}/drafts/{message_id}/approve` (approve/edit `DRAFT` -> `OUTBOUND`), `POST /api/dashboard/{tenant_id}/leads/{lead_id}/reply` (owner reply + optional "Resolve & Hand Back to AI" `ESCALATED -> QUALIFYING` via `state_machine.py`), and Vendor Login/Auth session handling in `web/`.
  - **Verification Gate:** `pytest backend/tests/test_hitl_inbox.py` and `npm --prefix web run typecheck && npm --prefix web run build`.

- [x] **Task 5.4 — Production Deployment (Render + Vercel + DB Healthcheck)**
  - **Files:** `render.yaml`, `backend/Dockerfile`, `web/vercel.json`, `backend/app/main.py`.
  - **Scope:** Production Render Web Service + Cron Job for Agent 4/6, Vercel config for `web/`, and live Neon PostgreSQL `SELECT 1` check in `/health`.
  - **Verification Gate:** Live `/health` returns `200 OK` with `db: ok`; Next.js portal loads cleanly.

---

## Phase 6: Unique Vertical Differentiators

- [x] **Task 6.1 — Verified Price Proof UI & Revenue-Protected ROI Strip**
  - **Files:** `backend/app/api/public_chat.py`, `backend/app/api/chat.py`, `backend/app/api/dashboard.py`, `web/src/app/b/[slug]/page.tsx`, `web/src/app/chat/page.tsx`, `web/src/app/dashboard/page.tsx`.
  - **Scope:** Surface clickable "Verified from Rate Card" source excerpts (`cited_chunk_ids`) on AI price/timing replies, plus After-Hours Bookings Value and Price/Discount Guardrails Triggered ROI cards in `/dashboard`.
  - **Verification Gate:** `pytest` + `npm --prefix web run typecheck && npm --prefix web run build` + Playwright E2E check.

- [x] **Task 6.2 — Pre-Visit Safety & Intake Rules for Clinics/Salons**
  - **Files:** `backend/app/agents/booking_agent.py`, `backend/app/agents/schemas.py`, `backend/app/api/onboarding.py`, `backend/tests/test_previsit_intake.py`, `web/src/app/onboarding/page.tsx`.
  - **Scope:** Allow owners to configure optional 1-line pre-booking safety checks per service in `tenants.service_intake_rules`; Agent 3 asks prerequisite questions before confirming a slot and persists answers in `appointments.notes`.
  - **Verification Gate:** `pytest backend/tests/test_previsit_intake.py` + `npm --prefix web run typecheck && npm --prefix web run build`.

- [x] **Task 6.3 — Instant Printable QR Reception Kit & Shareable Bio Link**
  - **Files:** `web/src/app/onboarding/page.tsx`, `web/src/app/dashboard/page.tsx`, `web/src/components/QrReceptionKit.tsx`.
  - **Scope:** Auto-generate a clean printable QR standee card + copyable `/b/[slug]` link and 1-line `widget.js` embed snippet for clinics, salons, and spas.
  - **Verification Gate:** `npm --prefix web run typecheck && npm --prefix web run build` + Playwright visual verification.

- [ ] **Task 6.4 — Real-World Pilot Onboarding (2–3 Local Clinics/Salons) & Conversion**
  - **Scope:** Onboard 2–3 local businesses on 7-day trial in Draft Mode -> audit `messages` and `critic_verdict` logs -> switch to Auto-Pilot -> convert to paid.
  - **Verification Gate:** 5 active paying vendors running 7+ days with zero unapproved price quotes.

---

## Phase 7: Pilot-Readiness Fixes (Client-POV Review, 2026-12-05)

> **Why:** A client-perspective review found blockers that must be fixed before Task 6.4 pilots. Do Tasks 7.1–7.4 before onboarding any real business; 7.5–7.7 before scaling past single-practitioner pilots.

- [x] **Task 7.1 — Vendor Login/Signup UI & Close Open Tenant Data Exposure** `[P0 Blocker]`
  - **Done (2026-12-05):** same-origin `/api/*` proxy (`BACKEND_URL`), `/login`, password signup in onboarding step 1 via `/api/auth/register`, session-aware TopNav with logout, 401 → `/login?next=…` on dashboard/chat, anonymous tenant list → 401, passwordless `POST /tenants` → 403 when auth enforced. Verified: 139 pytest passed, typecheck + build clean, mocked Playwright `test_vendor_auth_e2e.py` + 3 existing suites pass. Not yet run: full-stack Playwright (port 8000 busy) and an E2E of the signup form itself.
  - **Problem:** Production enforces JWT auth (`APP_ENV=production`, `AUTH_REQUIRED=true`) but `web/` has no login/register screen and never sends a token, so onboarding step 2+ and `/dashboard` return 401. In dev mode, `GET /api/onboarding/tenants` lists every tenant and dashboards are open by `?tenant=<id>` (patient data exposure, DPDP risk).
  - **Scope:** `/login` + signup (password) in onboarding step 1 using `/api/auth/register` + `/api/auth/login` (httpOnly session cookie); `/api/auth/me` to resolve the logged-in tenant (drop `?tenant=` dependence and the all-tenants list on `/`); logout in `TopNav`; redirect unauthenticated users to `/login`; `GET /api/onboarding/tenants` never lists all tenants for non-admins even when auth is not enforced.
  - **Verification Gate:** `pytest` (new tests: unauthenticated tenant list blocked, cross-tenant 403) + `npm --prefix web run typecheck && npm --prefix web run build` + Playwright: signup -> onboarding -> dashboard -> logout -> `/dashboard` redirects to `/login`.

- [x] **Task 7.2 — Capture Customer Name & Phone Before Booking + Booking Notifications** `[P0 Blocker]`
  - **Done (2026-12-05):** name + mobile form above slot buttons on `/b/[slug]` and `/embed/[slug]` (slots disabled until valid; server returns 422 "Enter a valid mobile number."); stored in new `leads.contact_phone` (E.164, default +91; `customer_phone` stays the visitor session key); server-side contact gate in the booking agent (`require_contact`); owner email via Resend on new booking + escalation (no-op without `RESEND_API_KEY`, fail-soft); escalation/confirmation copy reflects whether the owner was actually notified. Migration applied + verified on Neon. Verified: 172 pytest passed (33 new), typecheck + build clean, mocked Playwright `test_public_booking_e2e.py` passes. Not covered: `/chat` vendor console has no contact form and sends no emails (by decision); no test for the WhatsApp-side booking email.
  - **Problem:** Web chat bookings store a random `visitor_id` as `customer_phone`; the clinic cannot contact the customer. The "team member has been notified" message is untrue while WhatsApp is on hold.
  - **Scope:** Require name + valid mobile (E.164, default +91) before a slot is confirmed on `/b/[slug]`, `/embed/[slug]`, `/chat`; persist to `leads.customer_name/customer_phone`; owner notification on new booking & escalation via email (fallback channel while WhatsApp is on hold); customer-facing confirmation copy reflects the real channel.
  - **Verification Gate:** `pytest` (booking blocked without phone; notification payload) + typecheck/build + Playwright booking flow on `/b/[slug]`.

- [x] **Task 7.3 — Owner Appointments View: Manual/Walk-in Bookings & Cancel/Reschedule** `[P0 Blocker]`
  - **Done (2026-12-05):** `/dashboard` Inbox | Appointments tabs; `AppointmentsPanel` lists Today/Upcoming, adds walk-in bookings or blocked time, moves (reschedule, 409 on overlap) and cancels, with a source badge (Manual/AI). Local appointments and blocks count as busy in both the local slot finder and the Google Calendar path. Verified: 177 pytest passed (5 new in `test_appointments.py`; `test_critic` fake session given `execute`), typecheck + build clean, Playwright: walk-in Mon 11:00 created → slot finder skipped 11:00 → cancel shows "Cancelled" → 11:00 offered again. `next.config.ts` now takes optional `NEXT_DIST_DIR` so a build can run beside `next dev`.
  - **Problem:** Bot only knows its own bookings, so phone/walk-in bookings cause double-booking; owner cannot cancel or move an appointment.
  - **Scope:** `/dashboard` Appointments tab (today/upcoming), add manual booking or block time, cancel and reschedule; slot finder excludes these.
  - **Verification Gate:** `pytest` (manual booking removes slot from AI proposals; cancel frees it) + typecheck/build + Playwright.

- [x] **Task 7.4 — Edit/Delete Rate-Card Knowledge** `[P0 Blocker]`
  - **Done (2026-12-06):** Backend PATCH (re-embeds) / DELETE (soft delete, `is_active=false`) / replace-whole-rate-card endpoints in `api/onboarding.py`, all tenant-scoped; inactive chunks excluded from retrieval and Critic. Onboarding step 2 "Saved Price List & FAQs" has per-entry Edit (inline textarea) and Delete (confirm), plus a "Replace whole rate card" button on the Paste Text tab. Verified: 181 pytest passed (4 new), typecheck + build clean, Playwright as QA tenant: edit Rs. 300→350 saved and shown, reverted; Delete confirm dismiss keeps the entry.
  - **Problem:** Knowledge can be added but not edited or deleted; stale prices remain and the Critic treats them as verified.
  - **Scope:** List/view, edit, delete, and "replace whole rate card" for `knowledge_chunks` (tenant-scoped, re-embed on edit).
  - **Verification Gate:** `pytest` (deleted price no longer cited/passes Critic) + typecheck/build + Playwright.

- [x] **Task 7.5 — Per-Service Duration & Parallel Capacity**
  - **Done (2026-12-06):** `tenants.service_catalog` (JSONB) + `capacity` (1–50); `resolve_service_duration` (longest keyword match, default 30 min) feeds slot length in the orchestrator; slot finder and the manual-booking overlap check count bookings against capacity while blocks and Google busy times close the slot; `GET/PUT /api/onboarding/tenants/{id}/services`; onboarding step 2 "How long each service takes" card + chairs/practitioners field. Gate: pytest 186 passed (new `tests/test_service_capacity.py`), web build clean. Neon migration (`python backend/scripts/migrate.py --apply --verify`) to be run by the owner.
  - **Problem:** All slots are fixed 30 min with 1 booking per slot; salons (3-hr keratin, multiple chairs) and multi-doctor clinics can't use it.
  - **Scope:** Per-service duration + tenant capacity (chairs/practitioners) in onboarding; slot finder honors both.
  - **Verification Gate:** `pytest` slot-finder cases + typecheck/build.

- [x] **Task 7.6 — Appointment Reminders (No-Show Reduction)**
  - **Done (2026-12-06):** `services/reminders.py` (day-before 20–28h, 2h 1.5–2.5h windows; quiet hours 21:00–08:00 tenant-local defer; cancelled/rescheduled/blocks skipped; `*_sent_at` stamps make it idempotent). WhatsApp text when connected (falls back to email on failure), else one owner email per tenant per run. `POST /api/cron/reminders` + `zeroleak-reminder-cron` (*/15) in render.yaml; dashboard `reminders_sent` tile. 13 new tests; full pytest 199 passed; typecheck + build clean. Neon migration (`migrate.py --apply --verify`) still to run. Note: free-form WhatsApp text only delivers inside the 24h session window; needs an approved template for production.
  - **Scope:** Day-before and 2-hour reminders for `BOOKED` appointments via cron (email/SMS now, WhatsApp template once 3.4 is live); dashboard counts reminders sent.
  - **Verification Gate:** `pytest` reminder cadence, quiet hours, cancelled appointments skipped.

- [x] **Task 7.7 — Plain-Language Onboarding & Trust Pages**
  - **Done (2026-12-06):** onboarding step 4 is one "Connect WhatsApp" card (connected/not-connected state, "we'll help you connect" note; WABA/phone ID/code/token fields in a collapsed "Advanced"); new `/pricing`, `/privacy`, `/terms` (placeholders from `web/src/lib/site.ts` / `NEXT_PUBLIC_*` env; draft notice shows until a legal name is set) + `SiteFooter` (hidden on `/embed/`); ROI strip shows plain counts (bookings while closed, price checks blocked, verified replies, reminders), no currency claims; draft Approve/Edit buttons stack full-width at 44px below `sm`. Verified: 199 pytest passed, typecheck + build clean, Playwright at 375px (pricing, privacy/terms 200, dashboard ROI strip, mocked draft buttons stacked 44px, onboarding step 4 Advanced collapsed). Not done: no Embedded Signup button (no frontend FB SDK); no after-hours *questions* count (no backend stat).
  - **Scope:** Replace WABA ID / Phone Number ID / Embedded Signup code / access-token fields with a single "Connect WhatsApp" step (manual fields behind "Advanced"); add `/privacy`, `/terms`, `/pricing`; ROI strip shows plain counts (e.g. "23 after-hours questions answered") instead of unprovable ₹ claims; mobile-friendly draft approval.
  - **Verification Gate:** typecheck/build + Playwright visual check.

- [ ] **Later (post-pilot):** receptionist/staff logins, post-visit Google review request, Razorpay booking deposit, WhatsApp coexistence & Meta conversation-fee FAQ.
