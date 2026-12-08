# Plan: AI Onboarding, Staff Co-pilot & Agent Accuracy Upgrades

> **Design Principle:** Keep the existing 6-agent + deterministic Python state-machine architecture intact. Add zero new LLM hops to the live customer-chat hot path. Put new AI automation **offline** (onboarding extraction), **on-demand** (staff reply drafting), and into **retrieval/eval quality**.

---

## Pillar 1 — Smarter Onboarding Setup (Offline Auto-Extraction)

### Goal
When an owner uploads a menu photo, brochure PDF, rate card, or pastes a website URL in Onboarding Step 2, automatically extract structured **services (with durations & prices)**, **products**, **business hours**, **FAQs**, and **suggested pre-visit intake rules** into a reviewable preview card—so owners just click **"Apply Extracted Setup"** instead of filling forms manually.

### Backend Changes
1. **New service module: `backend/app/services/onboarding_extractor.py`**
   - Define strict Pydantic v2 output schema `ExtractedBusinessSetup`:
     - `services: list[ExtractedService]` (`name`, `duration_mins: int | None`, `price_text: str | None`, `currency: str | None`)
     - `business_hours: dict[str, str] | None` (e.g., `mon`–`sun` in 12-hour AM/PM or normalized `HH:MM-HH:MM`)
     - `address: str | None`
     - `faqs: list[ExtractedFaq]` (`question`, `answer`)
     - `suggested_intake_rules: list[ServiceIntakeRule]` (only when the document explicitly mentions prerequisites like fasting, patch test, ID required, etc.)
     - `confidence_notes: list[str]` (flags any ambiguous items for owner review)
   - Implement `extract_structured_setup(text: str, *, business_type: str, booking_enabled: bool, llm_client=None) -> ExtractedBusinessSetup` using `GEMINI_REASONING_MODEL` with strict zero-hallucination prompt rules (never invent prices, durations, or hours not present in the source text).
   - Record LLM token usage under `agent_name="onboarding_extractor"` via `usage_context(...)`.
2. **Onboarding API endpoints in `backend/app/api/onboarding.py`**
   - `POST /api/onboarding/tenants/{tenant_id}/knowledge/extract-setup`
     - Runs `extract_structured_setup` over the tenant's active `knowledge_chunks` (or a newly uploaded/scraped text payload) and returns `ExtractedBusinessSetup` **without** mutating tenant config yet (preview-first so owners stay in control).
   - `POST /api/onboarding/tenants/{tenant_id}/knowledge/apply-setup`
     - Accepts the owner-reviewed `ExtractedBusinessSetup` subset and atomically updates:
       - `tenant.service_catalog` (only when `booking_enabled=True`)
       - `tenant.business_hours` (if approved)
       - `tenant.address` (if approved and currently empty/overwritten)
       - `tenant.service_intake_rules` (if approved and `booking_enabled=True`)
       - Clean Q&A chunks in `knowledge_chunks` (optional, source_type `"manual"`, label `"Auto-extracted FAQ"`).
   - Enforce `require_tenant_owner` RBAC and existing knowledge/rate-limit guardrails.

### Frontend Changes
- **`web/src/lib/api.ts`**: Add `extractOnboardingSetup(tenantId)` and `applyOnboardingSetup(tenantId, payload)` + matching TypeScript interfaces.
- **`web/src/app/onboarding/page.tsx` (Step 2)**:
  - After a PDF/image upload or URL scrape finishes, show an **"Auto-fill business details from this file/site"** CTA (or auto-trigger preview with a loading state).
  - Render a compact **Review Extracted Details** card with checkboxes/editable rows for Services & Durations (hidden when `booking_enabled` is false), Business Hours, Address, and Intake Rules.
  - One-click **"Apply selected"** saves directly via `applyOnboardingSetup` and refreshes Step 2 state.

### Verification Gate
- New `backend/tests/test_onboarding_extractor.py`:
  - Extracts services/prices/hours from clinic rate card, salon menu, and chat-only retail catalog (verifying `booking_enabled=False` skips booking/intake fields).
  - Never invents missing durations/prices (leaves `None`).
  - Cross-tenant 403 check on `/extract-setup` and `/apply-setup`.
- `npm --prefix web run typecheck && npm --prefix web run build`.

---

## Pillar 2 — Staff Co-pilot in `/desk` & `/dashboard` (On-Demand "Draft Reply")

### Goal
Give owners and receptionists a **1-click "Draft Reply"** button on escalated (and active) customer threads so they can review, tweak, and send accurate, grounded responses in the customer's language in seconds.

### Backend Changes
1. **New helper module: `backend/app/services/staff_copilot.py`**
   - Define Pydantic v2 schemas:
     - `StaffDraftRequest`: optional `staff_hint: str | None = None` (e.g., *"offer 10% loyalty discount"* or *"tell them we're open till 8 PM"*) and `tone: Literal["warm", "concise", "apologetic"] = "warm"`.
     - `StaffDraftResponse`: `draft_reply: str`, `detected_language: LanguageCode`, `escalation_summary: str`, `cited_chunk_ids: list[str]`, `suggested_resolve_handback: bool`.
   - Load the lead's last 10 messages, tenant profile, `booking_enabled`, and top-5 relevant `knowledge_chunks` (strictly filtered by `tenant_id` and `is_active=True`).
   - Generate a ready-to-send reply in the customer's detected language (`en`/`hi`/`mr`/`hinglish`), respecting `staff_hint` if provided and grounding factual claims in `knowledge_chunks`.
   - Record usage under `agent_name="staff_copilot"`.
   - **Never auto-send**—always returns text for human review.
2. **API endpoint in `backend/app/api/dashboard.py`**
   - `POST /api/dashboard/{tenant_id}/leads/{lead_id}/suggest-reply` -> `StaffDraftResponse`.
   - Allow both **owner/admin** and **receptionist/staff** belonging to `tenant_id` (strict tenant isolation; cross-tenant returns 403).
   - Rate-limit per tenant to prevent abuse.

### Frontend Changes
- **`web/src/lib/api.ts`**: Add `suggestLeadReply(tenantId, leadId, body?)`.
- **`web/src/app/dashboard/page.tsx` (Inbox reply composer)**:
  - Add a **"✨ Draft Reply"** button (plus optional short hint input, e.g., *"e.g. offer 5% off or confirm tomorrow 4 PM"*) right above the reply textarea.
  - Clicking populates the textarea with the generated draft, displays the 1-line `escalation_summary` badge, and lets the owner/staff edit before clicking **Send**.
- **`web/src/app/desk/page.tsx`**:
  - Add an **Escalated Chats** tab/drawer (visible to receptionists & owners when escalated leads exist, with an unread count badge) reusing the same thread view + **"✨ Draft Reply"** + **Send / Hand Back to AI** flow so front-desk staff don't have to switch to `/dashboard`.

### Verification Gate
- New `backend/tests/test_staff_copilot.py`:
  - Generates grounded draft in customer's language (`en`, `hinglish`, `hi`, `mr`), respects `staff_hint`, strictly isolates `tenant_id`, allows tenant staff RBAC, blocks cross-tenant with 403, and does NOT write an `OUTBOUND` message to DB.
- `npm --prefix web run typecheck && npm --prefix web run build` + Playwright check of the Draft Reply button populating the composer.

---

## Pillar 3 — Sharpening Existing Agents (RAG, Prompts & Eval Suite)

### Goal
Improve real-world accuracy, retrieval precision, and safety across all business types without adding runtime latency or extra agents.

### 3A. RAG Chunking & Hybrid Retrieval (`backend/app/services/ingestion.py` & `backend/app/agents/rag_agent.py`)
1. **Structure-aware chunking (`chunk_text` in `ingestion.py`)**:
   - Preserve line/section boundaries for rate cards and menus (avoid splitting a service name from its price across chunk boundaries).
   - Prepend section headings (e.g., `[Hair Services]`, `[Clinic Hours]`) to child chunks so each chunk is self-contained.
2. **Hybrid Vector + Keyword Boost in `search_knowledge_chunks`**:
   - Combine `pgvector` cosine similarity with a lightweight lexical/trigram boost (exact service/product name & numeric/code matches) and a slight priority boost for own-source chunks (`manual`, `pdf`, `image`, `owner_command`) over `url` chunks when scores are close.
   - Fetch `top_k=8` candidates, apply deterministic rerank/dedup, and pass the top `5` highest-signal chunks to Agent 2 & Agent 5.
3. **Chunk-quality diagnostics**:
   - Log retrieval top similarity score and source types in structured metadata so low-confidence queries are easy to spot during pilot audits.

### 3B. Prompt Tightening (Agents 1–5)
- **Agent 1 (`router_agent.py`)**: Add few-shot edge cases for Hinglish/Marathi mixed phrasing, ambiguous follow-ups (*"kitna lagega?"* after a service was named 2 turns ago), and `booking_enabled=False` businesses.
- **Agent 2 (`rag_agent.py`)**: Tighten multi-item pricing answers (bulleted, scannable for WhatsApp mobile screens, max 3–4 lines unless asked for full menu) and clarify when to cite product cards vs rate-card chunks.
- **Agent 3 (`booking_agent.py`)**: Tighten date/time ambiguity handling (*"this Sunday"* vs *"next Sunday"*, AM/PM confirmation) and ensure neutral terminology across non-medical verticals.
- **Agent 4 (`chaser_agent.py`)**: Ensure step-1/2/3 nudges reference the exact service/product the customer asked about instead of generic copy.
- **Agent 5 (`critic_agent.py`)**: Expand deterministic pre-checks alongside LLM audit (catch unit/duration mismatches and ungrounded percentage/rupee discounts even when written in words like *"fifty percent off"* or *"free consultation"*).

### 3C. Automated Multi-Business Eval Suite
- **New `backend/tests/test_agent_evals.py`** (fast deterministic/mocked suite for CI + optional `--live-eval` flag for real Gemini runs against golden fixtures in `backend/tests/fixtures/agent_evals.json`):
  - **40+ golden scenarios** across 4 business types:
    1. Medical/Dental Clinic (`booking_enabled=True`, intake rules active)
    2. Salon/Spa (`booking_enabled=True`, multi-duration services)
    3. Retail / Bakery / E-commerce (`booking_enabled=False`, product catalog)
    4. Local Consultant / Repair Shop (`booking_enabled=True`, Hinglish/Marathi)
  - Covers: exact price citation, own-rate-card vs website price conflict, ungrounded price → `ESCALATED`, discount demand → `ESCALATED`, angry customer → `ESCALATED`, medical/legal advice refusal, invented slot blocked by Critic, `booking_enabled=False` never offering slots.
  - Reports pass rate per agent (Agents 1–5) and fails CI on any safety/hallucination regression.

### Verification Gate
- `pytest backend/tests/test_ingestion.py backend/tests/test_rag.py backend/tests/test_critic.py backend/tests/test_agent_evals.py` + full `pytest` suite green.
- Zero regression on latency or token budget per turn.

---

## Recommended Execution Order
1. **Pillar 3C + 3A (Eval baseline + RAG retrieval upgrade)** — Establish golden evals first so we can measure accuracy gains objectively.
2. **Pillar 2 (Staff Co-pilot "Draft Reply")** — Fast, high-visibility win for owners and receptionists on `/dashboard` and `/desk`.
3. **Pillar 1 (Smarter Onboarding Auto-Extraction)** — Removes manual setup friction right before onboarding pilot businesses (Task 6.4).
4. **Pillar 3B (Prompt tightening)** — Iterate against the Pillar 3C eval suite until all 40+ scenarios pass cleanly.
