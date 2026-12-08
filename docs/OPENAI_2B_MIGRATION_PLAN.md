# OpenAI 2B Migration & ₹300 Testing Budget Plan

> **Status:** Planning & Runbook Document (No codebase changes applied yet)  
> **Target Stack:** OpenAI 2B (`gpt-5-nano` + `gpt-5-mini` + `text-embedding-3-small`) on a single `OPENAI_API_KEY`  
> **FX Reference:** 1 USD ≈ ₹92.50

---

## 1. Target Model Stack (OpenAI 2B — Single API Key)

| Tier / Role | Agents Covered | Model | Reasoning Effort | Input / 1M | Output / 1M |
| :--- | :--- | :--- | :---: | :---: | :---: |
| **Fast Tier** | Agent 1 (Router), Agent 4 (Chaser), Agent 5 (Critic) | `gpt-5-nano` | `minimal` | $0.05 (₹4.63) | $0.40 (₹37.00) |
| **Reasoning Tier** | Agent 2 (RAG), Agent 3 (Booking), Agent 6 (Digest) | `gpt-5-mini` | `low` | $0.25 (₹23.13) | $2.00 (₹185.00) |
| **Embeddings** | Knowledge base & RAG query vectors | `text-embedding-3-small` | — (`dimensions=768`) | $0.02 (₹1.85) | — |

- **Schema Compatibility:** `text-embedding-3-small` supports `dimensions=768`, matching the existing `vector(768)` column in `docs/SCHEMA.sql` with zero DDL changes.
- **Expected Unit Cost:**
  - **Base turn cost:** **~$0.00128 / message** (**~₹0.12 / message**)
  - **Buffered cost** (including occasional Agent 5 retries, 2h/24h/72h chasers, daily digests, and card forex/GST): **~₹0.14–₹0.15 / message**

---

## 2. Starting with a ₹300 Testing & Beta Budget

- **Important OpenAI Billing Rule:** OpenAI API uses prepaid credits with a **$5 USD minimum top-up** (~₹463 + ~2–3% bank forex markup ≈ **₹475**). During checkout, the signup UI defaults to **$10** — manually lower it to **$5** and **disable Auto-Reload** immediately.
- **How to Strictly Cap Spend at ₹300 (~$3.25):**
  1. In OpenAI Platform **Billing / Limits**, set the **Monthly Budget Hard Limit** to **$3.25** (~₹300).
  2. Set the **Email Soft Notification** at **$2.00** (~₹185).
  3. The remaining **~$1.75** stays safely untouched in your prepaid credit balance (valid for 1 year).
- **Message Runway:**
  - **Within ₹300 ($3.25) hard cap:** **~2,100–2,500 customer messages** (enough for ~300 internal QA messages + **10–15 beta testers / pilot businesses** at 150–200 messages each).
  - **Full $5 (~₹463) balance:** **~3,200–3,900 customer messages**.

---

## 3. Step-by-Step Account & Billing Setup (Zero-Code Phase)

1. Sign up or log in at **`platform.openai.com`** *(API billing is separate from ChatGPT Plus/Pro subscriptions)*.
2. Enable **international online / e-commerce transactions** on your Indian debit or credit card.
3. Go to **Settings → Billing → Add to credit balance**:
   - Change the default `$10` amount to **`$5`** (minimum).
   - **Uncheck / disable Auto-Reload** so your card is never charged automatically.
4. Go to **Settings → Limits**:
   - Set **Hard Limit** = **`$3.25`** (₹300 cap).
   - Set **Soft Limit / Email Alert** = **`$2.00`** (₹185 warning).
5. Go to **API Keys → Create new secret key** (project-scoped) and store `OPENAI_API_KEY` only in local `.env` or your hosting provider's secret manager (never commit it to git).

---

## 4. Planned Backend Changes (Reference for Implementation Phase)

> *Note: None of these edits have been made yet. This is the exact change list when you are ready to implement.*

1. **`backend/app/core/config.py`**
   - Add `openai_api_key`, `openai_base_url` (`https://api.openai.com/v1`), `openai_fast_model` (`gpt-5-nano`), `openai_reasoning_model` (`gpt-5-mini`), `openai_fast_reasoning_effort` (`minimal`), `openai_reasoning_effort` (`low`), `openai_embedding_model` (`text-embedding-3-small`), `openai_embedding_dim` (`768`), and `embedding_provider` (`openai`).
   - Put `openai` first in `llm_fallback_order` (e.g., `"openai,gemini,groq,openrouter"` or `"openai"` alone for single-provider mode).
2. **`backend/app/services/llm_client.py`**
   - Add an `"openai"` provider branch reusing the existing pooled `httpx.AsyncClient` (`POST /v1/chat/completions`) with strict structured JSON output (`response_format` JSON schema) and `reasoning_effort` passed per tier.
3. **`backend/app/services/embeddings.py`**
   - Add an OpenAI embeddings branch (`POST /v1/embeddings` with `dimensions=768`, L2-normalized) gated by `embedding_provider`.
4. **`backend/app/services/pricing.py`**
   - Add token pricing for `gpt-5-nano`, `gpt-5-mini`, and `text-embedding-3-small` so `usage_events` and the `/admin` cost dashboard report accurate USD/INR spend.
5. **One-Time Re-Embedding Step**
   - Re-embed all existing rows in `knowledge_chunks` after switching `embedding_provider` to `openai`. **Never mix** `gemini-embedding-001` and `text-embedding-3-small` vectors in the same `pgvector` index.

---

## 5. Beta Guardrails to Protect the ₹300 Budget

- **Per-Beta-Tenant Message Cap:** Limit each test/pilot business to **150–200 messages** during beta so one heavy tester cannot exhaust the entire ₹300 runway.
- **IP & Tenant Rate Limiting:** Keep `rate_limit_ip_per_minute` and `rate_limit_tenant_per_minute` active in `backend/app/core/config.py`.
- **Reasoning Effort Lock:** Keep `reasoning_effort="minimal"` on `gpt-5-nano` and `"low"` on `gpt-5-mini` to prevent latency spikes (>4s) and 3x–4x thinking-token cost inflation.
- **Optional Critic Upgrade:** Only point Agent 5 (Critic) to `gpt-5-mini` if Hinglish/Marathi edge-case testing reveals missed discount or price catches (~₹0.04/msg extra).
- **Daily Spend Check:** Review `/admin` (`usage_events`) and the OpenAI Usage Dashboard daily during beta testing.

---

## 6. Verification Checklist (After Implementation)

- [ ] Run `pytest` in `backend/` and confirm all unit/integration tests pass.
- [ ] Re-embed existing `knowledge_chunks` with `text-embedding-3-small` (`dimensions=768`).
- [ ] Smoke-test **English, Hindi, Marathi, and Hinglish** flows:
  - [ ] FAQ & pricing lookup (grounded in `knowledge_chunks`, zero hallucinated numbers).
  - [ ] Google Calendar slot proposal & booking confirmation.
  - [ ] Discount request & angry customer → immediate `ESCALATED` transition.
  - [ ] Agent 5 Critic rejection + 1 corrective regeneration path.
- [ ] Confirm P95 webhook-to-reply latency `<= 4 seconds` and verify per-message cost in `usage_events`.
