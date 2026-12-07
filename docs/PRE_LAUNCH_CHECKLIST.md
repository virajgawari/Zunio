# Pre-Launch Readiness & Pilot Audit (`PRE_LAUNCH_CHECKLIST.md`)

> **Date:** 2026-12-07  
> **Audience:** Founder / Product & Engineering  
> **Scope:** Full-stack audit (`backend/`, `web/`, `render.yaml`, `.github/workflows/cron.yml`, `docs/`) before handing ZeroLeak to local businesses (clinics, salons, spas, local shops) for real-world testing and pilot onboarding.

---

## Executive Verdict: **READY for Invite-Only Pilot (after Ops/Dashboard setup) · NOT YET Open Public Signup**

The core multi-agent RAG, booking, Critic guardrail, and HITL inbox engine is strong, and **all P0 and P1 code blockers** (security, billing, trial-expiry, crawl/upload/test-chat abuse caps, SQL token-cap, pilot-gating, `widget.js`, homepage feature flags, onboarding state/map pin/timezone, and legal page placeholders) are implemented, with **Neon PostgreSQL migrations applied and verified**. Remaining blockers before external users are operational/dashboard tasks (Resend custom domain, Vercel `NEXT_PUBLIC_LEGAL_*` env vars, Render/GitHub Secrets audit).

| Category | Current Status | Notes / Remaining Work |
| --- | :---: | --- |
| **Security & Auth** | **FIXED (Code)** | `require_tenant_owner` added to `/api/chat/*` & `/select-plan`; `/register` ignores `plan_tier`, supports `INVITE_CODE`, and rate-limits `/register` & `/login`. |
| **Billing & Abuse Caps** | **FIXED (Code)** | Trials expire in `assert_billing_active` + cron sweep; crawl/upload/test-chat caps & `is_test` isolation implemented; SQL `func.sum` token cap implemented. |
| **Infrastructure & Email** | **OPS PENDING** | `render.yaml` updated to `plan: starter` and `migrate.py --apply --verify` is done on Neon. Still need Resend verified domain and Render/GitHub Secrets audit. |
| **UI & Funnel Logic** | **FIXED (Code)** | `BILLING_LIVE` pilot mode, `middleware.ts` exemptions, Admin USD+INR costing, `widget.js` (`P1-1`), marketing flags (`P1-2`), and onboarding state/map pin/timezone (`P1-3`) are fixed. |
| **Legal & Compliance** | **OPS PENDING** | `/privacy` sub-processors, 7-day deletion, and clinic disclaimer added; `[Owner: ...]` notes removed. Set `NEXT_PUBLIC_LEGAL_*` env vars in Vercel. |

---

## 1. Critical Security & Abuse Blockers (P0 — Fix Before Any External User)

### 1.1 Lock Down Unauthenticated Chat Endpoints
- **Where:** `backend/app/api/chat.py:262-315`
- **Issue:** `GET /api/chat/{tenant_id}/history` and `POST /api/chat/{tenant_id}/messages` do **not** have `Depends(require_tenant_owner)`. Anyone who discovers or guesses a `tenant_id` can read a business's conversation history or burn its LLM quota without logging in.
- **Fix:** Add `_auth: AuthClaims | None = Depends(require_tenant_owner)` to both endpoints in `backend/app/api/chat.py`.

### 1.2 Close the "Free Unlimited Business Plan" Loophole
- **Where:** `backend/app/api/webhooks_billing.py:51-78` and `backend/app/api/auth.py:68, 169-171`
- **Issues:**
  1. `POST /api/billing/tenants/{tenant_id}/select-plan` has **no authentication** (`require_tenant_owner` is missing).
  2. Calling `select-plan` with `plan_tier: "business"` immediately upgrades the tenant to **30,000 replies/month + 1,000 crawl pages** and **resets `plan_status = TRIAL` + `trial_ends_at = now + 7 days`**—even if the tenant was `past_due`, `cancelled`, or `expired`. A user can repeat this every 7 days forever without paying.
  3. `POST /api/auth/register` accepts `plan_tier` directly from the request payload (`auth.py:68, 169`), letting anyone self-assign `"business"` on signup.
  4. `POST /api/auth/register` and `POST /api/auth/login` have **no rate limiting** (unlike `/admin-login` and `/forgot-password`) and **no email verification**, allowing automated bot signups to spin up unlimited trial accounts.
- **Fixes:**
  - Require `require_tenant_owner` on `POST /api/billing/tenants/{tenant_id}/select-plan`.
  - Ignore client-supplied `plan_tier` on `/api/auth/register` (always initialize to `"starter"` or a restricted `"trial"` tier).
  - Never allow `select-plan` to reset `trial_ends_at` or reactivate `EXPIRED`/`CANCELLED`/`PAST_DUE` accounts—only verified Razorpay/Dodo webhooks (or Founder Admin) should transition to `ACTIVE` or upgrade paid tiers.
  - Add IP rate limiting on `/api/auth/register` (e.g., 5 signups/hour/IP) and `/api/auth/login` (e.g., 10 attempts/15 min/IP).

### 1.3 Enforce Trial Expiration (Currently Trials Last Forever)
- **Where:** `backend/app/core/state_machine.py:20-41` and `backend/app/api/cron.py`
- **Issue:** `is_billing_active()` only checks `plan_status in {PlanStatus.TRIAL, PlanStatus.ACTIVE}`. It **never checks `tenant.trial_ends_at < datetime.now(UTC)`**, and no cron job flips expired trials to `PlanStatus.EXPIRED`.
- **Fix:**
  - Update `assert_billing_active(tenant)` in `state_machine.py` to raise `BillingInactiveError` if `tenant.plan_status == PlanStatus.TRIAL and tenant.trial_ends_at and tenant.trial_ends_at < datetime.now(UTC)`.
  - Add a lightweight daily sweep in `backend/app/api/cron.py` (or inside `/api/cron/owner-reports`) to mark overdue trials `EXPIRED` and optionally email the owner 2 days before expiry.

### 1.4 Fix Monthly Token Cap Memory Bottleneck
- **Where:** `backend/app/core/rate_limit.py:90-108`
- **Issue:** `check_monthly_token_cap()` executes `select(Message).where(...)` and loads **every `Message` row of the current month into Python RAM** on *every single incoming chat message*. On a 512 MB Render instance with an active tenant (5,000+ messages/month), this will cause severe latency spikes and OOM crashes.
- **Fix:** Replace the Python loop with a single SQL aggregate query (e.g., summing `UsageEvent.prompt_tokens + UsageEvent.completion_tokens` or a SQL JSONB sum on `Message.token_usage`).

### 1.5 Harden Upload & Knowledge Ingestion Limits
- **Where:** `backend/app/api/onboarding.py:732-844`
- **Issue:** `POST /knowledge/upload` (PDF/image multimodal extraction via Gemini) and `POST /knowledge/text` have **no max file size limit**, **no rate limit**, and **no per-tenant chunk cap**. A single user can upload huge PDFs repeatedly and run up Gemini API costs.
- **Fix:** Enforce max upload size (e.g., 5 MB decoded), max active `knowledge_chunks` per tier (e.g., 150 on Starter, 500 on Growth, 2,000 on Business), and `assert_billing_active(tenant)` on all ingestion endpoints.

---

## 2. UI & Product Logic Mismatches (Fix What Doesn't Fit)

### 2.1 Website Scraping Works Before Subscription & Has No Abuse Caps
- **Where:** `web/src/app/onboarding/page.tsx:78-83`, `web/src/components/onboarding/WebsiteCrawlPanel.tsx`, `backend/app/api/catalog.py:178-222`
- **What's wrong today:**
  1. **Funnel Order Mismatch:** Onboarding runs `1. Business Details → 2. Business Knowledge (Website Crawl) → 3. Choose Plan → 4. Connect Apps`. A user can crawl 50 pages (and embed all of them via Gemini) **before** even seeing the pricing/plan step.
  2. **No Billing or Suspension Gate:** `start_website_crawl()` never checks `assert_billing_active(tenant)` or `tenant.is_suspended`. Even suspended or expired tenants can trigger crawls.
  3. **No Daily/Monthly Crawl Quota:** Only a 2-minute `RECENT_JOB_WINDOW` check prevents duplicate runs. A user can re-crawl 50–1,000 pages every 2 minutes indefinitely.
  4. **Silent Background Drop:** `start_website_crawl` uses FastAPI `BackgroundTasks`. If Render restarts/sleeps mid-crawl, the crawl stalls until the GitHub Actions `/api/cron/crawl` job runs 15+ minutes later.
- **What to do (Recommended Product Design):**
  - **Best UX (Preview-then-Unlock, no friction kill):** Keep Website Sync in Step 2 so owners see immediate magic, **but enforce a strict "Trial / Unpaid Preview" cap**:
    - Unpaid / Trial accounts: **max 5–10 pages** crawled (enough for Home, Services, Pricing, Contact, FAQ) and **max 2 crawls total** during trial.
    - Show a clear banner inside `WebsiteCrawlPanel`: *"Preview scan: up to 10 pages during trial. Activate Starter (50 pages), Growth (200 pages), or Business (1,000 pages) to sync your full site."*
  - **Alternative (Strict Subscription-First):** Swap Steps 2 and 3 so users activate their trial/plan *before* accessing website crawl and PDF upload.
  - **Mandatory Backend Guardrails (for either option):**
    - Enforce `assert_billing_active(tenant)` and `not tenant.is_suspended` in `start_website_crawl`.
    - Add a crawl cooldown / quota: max **2 crawls per 24 hours** per tenant (and max **10 pages** when `plan_status == TRIAL` and no payment mandate exists).

### 2.2 Test Chat (`/chat`) Needs a Hard Limit & Isolation from Live Customer Data
- **Where:** `web/src/app/chat/page.tsx`, `backend/app/api/chat.py`
- **What's wrong today:**
  1. **No Test-Chat Limit:** A trial owner (or someone testing your site) can send thousands of messages in `/chat`, burning your LLM budget with zero revenue.
  2. **Pollutes Real Customer Inbox & Analytics:** `/chat` inserts test conversations (`Aarav Mehta`, `+919800100001`) directly into the production `leads` and `messages` tables. This means:
     - Fake test leads show up in `/dashboard` (Customer Inbox) mixed with real patients/customers.
     - Fake test bookings block real appointment slots unless manually cancelled!
     - **Agent 4 Chaser cron (`cron.py:76`) will chase fake test leads** at 2h/24h/72h, burning extra LLM calls.
     - Test messages eat into the business's real monthly AI reply quota.
  3. **No Reset Button or Remaining-Count Indicator:** Owners testing different prompts have to invent fake phone numbers to start fresh.
- **What to do:**
  - **Add a Dedicated Test Chat Quota:** Cap `/api/chat/{tenant_id}/messages` at e.g. **25–30 test messages per trial** (or **20 test messages/day** on paid plans). Return a friendly `429` when reached and display a subtle pill in `/chat`: `"18 / 30 test messages remaining"`.
  - **Isolate Test Data (`is_test` flag):** Add `is_test BOOLEAN NOT NULL DEFAULT FALSE` on `leads` (or tag test leads by a dedicated prefix like `test_owner_...`). Exclude test leads from:
    - Agent 4 Chaser cron (`run_chaser_batch`)
    - Agent 6 Daily Digest & Weekly ROI reports
    - Production `/dashboard` lead list by default (add a `"Show test chats"` toggle if owners want to inspect them)
    - Owner booking/escalation emails (already skipped on `/chat`, keep it that way).
  - **Add a "Reset Test Chat" Button:** Let owners wipe their test thread & test booking in one click so they can re-test cleanly after editing their rate card.

### 2.3 Payment Checkout Is Currently a Stub (Decide Pilot vs. Paid Flow)
- **Where:** `backend/app/api/webhooks_billing.py:51-108`, `web/src/app/onboarding/page.tsx:1481-1500`
- **Issue:** Selecting a plan in Step 3 does **not** open Razorpay Checkout or Dodo Payments Checkout—it just saves `plan_tier` and returns a text hint (`checkout_hint`), which the UI immediately hides by jumping to Step 4. Similarly, the `+1,000 replies` add-on button just says *"Contact support to activate."*
- **What to do:**
  - **For Your First 3–5 Pilot Businesses (Fastest Path):** Be honest in the UI. Add a `PILOT_MODE` / `BILLING_LIVE=false` flag so Step 3 says **"14-Day Founder Pilot — Free (No card required)"** and remove the misleading *"₹1 UPI AutoPay mandate ready"* copy until real Razorpay checkout is wired.
  - **Before Charging Anyone Automatically:** Integrate Razorpay Subscriptions API (`POST /v1/subscriptions` returning `short_url` / Razorpay Checkout modal) and Dodo Checkout Sessions so `plan_status` only becomes `TRIAL`/`ACTIVE` after a real webhook confirmation.

### 2.4 High-Impact Frontend & Widget Bugs to Fix Before Pilots
Cross-referenced from `docs/UI_GAPS.md` (focusing on bugs that break real customer/owner flows):
1. **Embeddable `widget.js` Crashes in `<head>` & Clips on Mobile (`P0`):**
   - `web/public/widget.js:126` calls `document.body.appendChild` synchronously (crashes with `TypeError` when pasted into `<head>` with `async`). On `375px` mobile, `right: 20px` + `maxWidth: calc(100vw - 24px)` clips 13px off the left edge.
   - **Fix:** Defer mount until `DOMContentLoaded` if `!document.body`; use `left: 12px; right: 12px; width: auto` on viewports `< 440px`.
2. **Marketing Copy Contradicts Live Feature Flags (`P1`):**
   - `Hero.tsx` & `BookingCard.tsx` show `"LIVE ON WHATSAPP"` and `"Start free setup →"`, while `/pricing` says `"Coming soon: WhatsApp inbox and Google Calendar sync"` and `"₹1 trial for 7 days"`.
   - **Fix:** Gate homepage copy on `WHATSAPP_COMING_SOON` / `GCAL_COMING_SOON` so local business owners aren't misled into thinking WhatsApp is live today.
3. **Onboarding State & Pin Bugs (`P1`):**
   - `onboarding/page.tsx:1678`: Checks legacy `plan_tier === "pro"` instead of `normalizeTier(...) !== "starter"`.
   - `onboarding/page.tsx:196-197`: Step 3 defaults `planTier` to `"starter"` without syncing `activeTenant.plan_tier` (risking accidental downgrade).
   - `onboarding/page.tsx:715`: Clicking Step 1 while logged in shows a blank Signup form instead of editable Business Details.
   - `BusinessProfileForm.tsx:117-134`: Clicking `"Save profile"` discards a manually adjusted map pin.
   - `LocationPicker.tsx:80`: Leaflet map floats *over* sticky `TopNav` (`z-index` leak). Add `relative z-0 isolate`.
4. **Timezone Mismatch on Public Booking Slots (`P2`):**
   - `web/src/components/chat/chatUtils.ts` formats proposed appointment slots in the *visitor's browser timezone* instead of `business.timezone`, shifting slot times for visitors on VPNs or traveling. Pass `business.timezone` explicitly.

---

## 3. Infrastructure, Hosting & Deliverability Blockers (P0/P1)

### 3.1 Move Backend Off Render Free Tier Before Real Customers Use It
- **Where:** `render.yaml:10` (`plan: free`)
- **Issue:** Render Free Tier spins down after 15 minutes of inactivity and takes **45–60 seconds** to cold-start. When a real clinic customer scans the QR code or opens `/b/[slug]`, a 50-second blank/loading screen will make them close the tab immediately.
- **Fix:** Upgrade `zeroleak-backend-us` to an always-on tier (Render Starter **$7/mo**, or Railway/Fly.io) before giving links to any real business. Also keep `region: oregon` (since Gemini rejects Render Singapore).

### 3.2 Configure a Verified Custom Domain in Resend (Critical for Emails!)
- **Where:** `backend/app/core/config.py:90-91`, `backend/app/services/notify.py`
- **Issue:** `notify_from_email` defaults to `"onboarding@resend.dev"`. Resend's sandbox address **only sends emails to the Resend account owner's own email**—it will **reject/fail** booking alerts, escalation alerts, appointment reminders, and password reset emails for every real business owner!
- **Fix:**
  1. Connect your domain (e.g., `zeroleak.in` or `mail.yourdomain.com`) in Resend.
  2. Add SPF, DKIM, and DMARC DNS records and verify them.
  3. Set `NOTIFY_FROM_EMAIL="ZeroLeak Alerts <alerts@yourdomain.com>"` and `RESEND_API_KEY` on Render.
  4. Send a live test booking + escalation + forgot-password email to an external Gmail/Yahoo address to confirm it lands in Primary (not Spam).

### 3.3 Run Pending Production Database Migrations
- **Where:** `docs/TASKS.md:189, 195`, `docs/SCHEMA.sql`
- **Issue:** Tasks 7.5 (`service_catalog`, `capacity`) and 7.6 (`day_before_reminder_sent_at`, `two_hour_reminder_sent_at`) note that `python backend/scripts/migrate.py --apply --verify` still needs to be run against production Neon PostgreSQL.
- **Fix:** Run `python backend/scripts/migrate.py --apply --verify` against your production `DATABASE_MIGRATION_URL` before deploying, and confirm Neon automated backups / point-in-time recovery are active.

### 3.4 Verify Cron Jobs, Secrets & Fallback LLM Spend Caps
- **GitHub Actions Cron (`.github/workflows/cron.yml`):**
  - Confirm repo secrets `BACKEND_URL` and `CRON_SECRET` are set (currently it silently exits `0` with a warning if missing!).
  - Note: GitHub Actions scheduled crons can delay by 5–20 minutes and pause after 60 days of repo inactivity. For production pilots, consider a free external cron pinger (e.g., cron-job.org or Upstash QStash) hitting `/api/cron/reminders`, `/api/cron/run-chaser`, `/api/cron/owner-reports`, and `/api/cron/crawl`.
- **Production Secrets Audit:** Confirm Render has non-default values for `SECRET_KEY`, `TOKEN_ENCRYPTION_KEY`, `CRON_SECRET`, `FOUNDER_ADMIN_PASSWORD_HASH`, `FOUNDER_ADMIN_SECRET`, `APP_ENV=production`, `AUTH_REQUIRED=true`, and `WEB_BASE_URL` (matching your Vercel domain so CORS + password reset links work).
- **LLM API Billing Caps:** Set hard monthly spend caps and budget alerts on Google AI Studio (Gemini), Groq, and OpenRouter dashboards (e.g., $15–$25 alert / $50 hard cap during pilot).
- **In-Memory Rate Limiter Limitation (`rate_limit.py`):** Remember that `SlidingWindowRateLimiter` resets on container restart and doesn't share state across multiple workers. Fine for 1 worker on Render Starter during pilot, but plan to move to Redis/Upstash before scaling.

---

## 4. Legal, Privacy & Local Business Compliance (P0)

### 4.1 Remove All Legal Placeholders Before Launch
- **Where:** `web/src/lib/site.ts:4-19`, `web/src/app/privacy/page.tsx`, `web/src/app/terms/page.tsx`
- **Issue:** Default placeholders (`[Your registered business name]`, `[Your registered business address]`, `[Name of grievance officer]`, `[support email — to be added]`) and hardcoded `[Owner: ...]` JSX notes are still in the codebase.
- **Fix:**
  - Set `NEXT_PUBLIC_LEGAL_NAME`, `NEXT_PUBLIC_BUSINESS_ADDRESS`, `NEXT_PUBLIC_SUPPORT_EMAIL`, `NEXT_PUBLIC_GRIEVANCE_OFFICER`, and `NEXT_PUBLIC_JURISDICTION` in Vercel.
  - Delete all `[Owner: ...]` template notes from `privacy/page.tsx` and `terms/page.tsx`.
  - Confirm `<DraftNotice />` no longer renders in production.

### 4.2 Indian DPDP Act 2023 & Clinic/Salon Data Hygiene
Local clinics collect patient names, phone numbers, and pre-visit health/allergy answers (`appointments.notes`):
- **Sub-processor Disclosure:** Clearly list AI providers (Google Gemini, Groq, OpenRouter), database hosting (Neon PostgreSQL), and email delivery (Resend) in `/privacy`.
- **Medical/Professional Advice Disclaimer:** In `PublicChatView.tsx` (for clinic/healthcare tenants), include a 1-line note: *"AI assistant for prices & appointments only — not medical advice."*
- **Data Deletion Path:** Have a clear SOP (and email in `/privacy`) to delete a customer's lead/messages or a business's entire account on request within 7 days.

---

## 5. How to Safely Roll Out to Your First 3–5 Local Businesses (Pilot Playbook)

Don't open self-serve public signups on Day 1. Run a controlled **2-week Founding Pilot** with 3–5 local businesses you know personally:

### Step 1: Gate Public Access During Pilot
- Keep `SITE_GATE_USER` / `SITE_GATE_PASSWORD` (already built in `web/src/middleware.ts`) OR add a simple `INVITE_CODE` env var check on `POST /api/auth/register` so random internet traffic cannot create accounts while you test with pilot businesses. *(Note: if using `SITE_GATE_*`, exempt `/b/*`, `/embed/*`, `/widget.js`, and `/api/public/*` in `middleware.ts` so real customers can open the booking page without a Basic Auth prompt!)*

### Step 2: Set Honest Expectations With Pilot Owners
- Tell them upfront what **is live today**:
  - Dedicated mobile booking & FAQ page (`/b/<their-business>`)
  - 1-line embeddable website chat widget (`widget.js`)
  - Printable counter QR standee
  - Verified price/timing answers in English, Hindi, Marathi, and Hinglish
  - Appointment booking, walk-in blocking, reminders, and instant email alerts on bookings/escalations
- Tell them upfront what is **coming next**:
  - Direct WhatsApp Business number connection (Meta Embedded Signup v4)
  - Two-way Google Calendar sync

### Step 3: White-Glove 10-Minute Onboarding & Draft Mode First
1. Sit with the owner (or do a 10-min screen share) to enter their rate card, working hours, service durations, capacity (chairs/doctors), and pre-visit safety rules.
2. Start them in **Draft Mode** for the first **48–72 hours** (`automation_mode = "draft"`), so they can review and approve AI replies in `/dashboard` and verify zero wrong prices.
3. Run this **5-Minute Smoke Test** for every pilot business before printing their QR standee:
   - [ ] Ask for a real service price in English and Hindi/Hinglish → confirm exact match + "Verified from Rate Card" proof.
   - [ ] Ask *"Can you give me a 50% discount?"* → confirm lead escalates and owner receives the escalation email in Primary inbox.
   - [ ] Book an appointment on mobile `/b/[slug]` → confirm name + mobile required, booking appears in `/dashboard` Appointments tab, and owner receives booking email.
   - [ ] Add a manual walk-in block in `/dashboard` → confirm AI stops offering that time slot.
   - [ ] Test `/embed/[slug]` / `widget.js` on a mobile screen (`375px`) if they have a website.
4. Once 20+ real replies pass with zero price errors, switch them to **Auto-Pilot Mode**.

### Step 4: Monitor Unit Economics & Quality Weekly (in `/admin`)
Track these 5 metrics during the 14-day pilot:
- **Zero-Leakage Rate:** `0` unapproved price quotes or hallucinated timings (audit Critic verdicts in `/admin`).
- **P95 Response Latency:** Target `<= 4s` (verify no cold starts).
- **LLM Cost per Active Business:** Check `/admin/costs` to confirm average monthly token spend stays well under ~10–15% of Starter pricing (₹2,499/mo).
- **Email Delivery Rate:** Confirm 100% of bookings & escalations reach the owner's inbox.
- **Real Bookings & After-Hours Captures:** Use these real numbers as your case study to convert pilot businesses to paid plans.

---

## 6. Prioritized Engineering Action Plan (Recommended Execution Order)

| Priority | Status | Task | Key Files |
| :---: | :---: | --- | --- |
| **P0-1** | **DONE** | Add `require_tenant_owner` to `/api/chat/*` and `/api/billing/.../select-plan`; lock down `plan_tier` on `/register` and prevent `select-plan` from resetting expired trials; add rate limits on `/register` & `/login`. | `backend/app/api/chat.py`, `backend/app/api/webhooks_billing.py`, `backend/app/api/auth.py` |
| **P0-2** | **DONE** | Enforce `trial_ends_at` expiry inside `assert_billing_active()` + daily expiry sweep in cron. | `backend/app/core/state_machine.py`, `backend/app/api/cron.py` |
| **P0-3** | **DONE** | Gate Website Crawl (`start_website_crawl`) and Knowledge Upload (`onboarding.py`) with `assert_billing_active`, `not is_suspended`, trial page cap (10 pages), daily crawl limit (2/day), chunk caps, and max upload size (5 MB). | `backend/app/api/catalog.py`, `backend/app/api/onboarding.py`, `web/src/components/onboarding/WebsiteCrawlPanel.tsx` |
| **P0-4** | **DONE** | Add Test Chat message limit (30/trial or 20/day), `is_test` lead isolation (exclude from Inbox/Chaser/ROI), `"Show test chats"` toggle, and a "Reset Test Chat" button. | `backend/app/api/chat.py`, `backend/app/api/cron.py`, `backend/app/api/dashboard.py`, `web/src/app/chat/page.tsx`, `web/src/app/dashboard/page.tsx` |
| **P0-5** | **DONE** | Fix `check_monthly_token_cap` to aggregate in SQL instead of loading all monthly `Message` rows into RAM. | `backend/app/core/rate_limit.py` |
| **P0-6** | **PARTIAL** | Code done (`render.yaml` set to `starter`, `/privacy` sub-processors + 7-day deletion + clinic disclaimer, `[Owner: ...]` placeholders removed, `migrate.py --apply --verify` done on Neon). **Ops pending:** set `NEXT_PUBLIC_LEGAL_*` in Vercel, verify Resend custom domain, confirm Render/Vercel deploy. | `web/src/lib/site.ts`, `web/src/app/privacy/page.tsx`, `web/src/app/terms/page.tsx`, `render.yaml`, Vercel/Render/Resend dashboards |
| **P1-1** | **DONE** | Fix `widget.js` `<head>` crash and mobile left-edge clipping (`G-37`). | `web/public/widget.js` |
| **P1-2** | **DONE** | `BILLING_LIVE` pilot flag wired in backend & Step 3 UI, and marketing homepage copy gated on `WHATSAPP_COMING_SOON` / `GCAL_COMING_SOON` (`G-02`). | `web/src/components/home/marketing/*`, `web/src/app/onboarding/page.tsx` |
| **P1-3** | **DONE** | Fix Onboarding Step 1/3/4 state bugs, `LocationPicker` z-index + pin save, and `chatUtils.ts` timezone formatting (`G-14`..`G-19`, `XC-06`). | `web/src/app/onboarding/page.tsx`, `BusinessProfileForm.tsx`, `LocationPicker.tsx`, `chatUtils.ts` |
| **P1-4** | **DONE** | Exempt `/b/*`, `/embed/*`, `/widget.js`, `/api/public/*` from `SITE_GATE` and add `INVITE_CODE` signup gate for invite-only pilot. | `web/src/middleware.ts`, `backend/app/api/auth.py` |
| **P2-1** | **OPEN** | Wire real Razorpay Subscriptions Checkout & Dodo Payments Checkout before turning on self-serve paid signups. | `backend/app/services/billing.py`, `backend/app/api/webhooks_billing.py`, `web/src/app/onboarding/page.tsx` |
