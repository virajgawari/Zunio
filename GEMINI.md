# Project: Zero-Leakage Multi-Agent Lead & Booking SaaS

## North Star
Build a multi-tenant WhatsApp lead qualification, FAQ/pricing RAG, Google Calendar booking, autonomous follow-up, and owner escalation SaaS for local service businesses (clinics, salons, spas, consultants).
Always consult `@docs/SPEC.md` for scope boundaries and `@docs/TASKS.md` for the current atomic task.

## Core Architecture & Stack
- **Backend (`backend/`):** Python >=3.12, FastAPI, SQLAlchemy 2.0 (async), Pydantic v2, PostgreSQL (`pgvector` on Neon), `google-genai` SDK.
- **Frontend (`web/`):** Next.js 15 (App Router), TypeScript (strict), Tailwind CSS.
- **LLMs (env-configurable):** Google Gemini (`gemini-3.5-flash-lite` for Agent 1 Router, Agent 4 Chaser, Agent 5 Critic; `gemini-3.8-flash` for Agent 2 RAG, Agent 3 Booking, Agent 6 Digest; `gemini-embedding-001` / 768-dim vectors).
- **Orchestration:** Deterministic Python state machine (`backend/app/core/state_machine.py`) coordinates the 6 agents; Agent 5 acts as the pre-flight referee. Do NOT add a 7th LLM supervisor.
- **Integrations:** Meta WhatsApp Cloud API (Embedded Signup v4), Google Calendar API, Razorpay Subscriptions (India), Dodo Payments (Global).

## Repository Layout
```text
├── GEMINI.md                     # Always-on constitution (keep <150 lines)
├── docs/
│   ├── SPEC.md                   # North Star, user flows & v1 non-goals
│   ├── SCHEMA.sql                # Single source of truth Neon PostgreSQL + pgvector DDL
│   ├── AGENTS_SPEC.md            # Strict Pydantic v2 I/O contracts for all 6 agents
│   ├── TASKS.md                  # Atomic execution checklist (Phase 0 -> Phase 5)
│   └── HANDOFF.md                # Compact cross-session state & next-session prompt
├── .agents/
│   ├── rules/                    # Scoped rules: backend.md, frontend.md
│   └── skills/                   # Runbooks: db-migrate, webhook-test, playwright-test, session-handoff
├── backend/                      # FastAPI app + pytest suite
└── web/                          # Next.js 15 vendor portal & admin table
```

## Strict Engineering Rules
1. **State Machine First:** Every lead must move strictly through `NEW -> QUALIFYING -> SLOT_PROPOSED -> BOOKED | COLD | ESCALATED` in PostgreSQL. Never rely on LLM memory alone for state.
2. **Tenant Isolation:** Every SQL query on `knowledge_chunks`, `leads`, `messages`, and `appointments` MUST filter by `tenant_id`.
3. **Zero Unverified Claims:** Agent 2 and Agent 5 must never output a price, discount, or timing not grounded in `knowledge_chunks`. Any ungrounded price, discount request, or customer anger triggers `ESCALATED`.
4. **No Scope Creep:** Follow `@docs/SPEC.md` and `@docs/TASKS.md` strictly. Do not add unrequested features, libraries, or UI pages.
5. **Deterministic Contracts:** All 6 agents exchange typed Pydantic v2 schemas defined in `@docs/AGENTS_SPEC.md`—never unstructured free-form handoffs.
6. **Verification Gate:** After writing or editing code, always run `pytest` (for `backend/`) or `npm run typecheck` (for `web/`) before marking any task complete in `@docs/TASKS.md`.

## Anti-Drift Execution Protocol
1. At session start, read `@docs/HANDOFF.md` (if resuming) and `@docs/TASKS.md` to confirm the exact active task.
2. Execute **one atomic task** from `@docs/TASKS.md` at a time.
3. Re-read `@docs/SPEC.md`, `@docs/SCHEMA.sql`, or `@docs/AGENTS_SPEC.md` before modifying related code.
4. Only touch files listed for the active task unless a spec update is approved.
5. Run the task's verification gate and update `@docs/TASKS.md` (`[x]`) only after it passes.
6. When context gets large (~110k-120k tokens) or the user asks for a handoff, run the `session-handoff` skill to refresh `@docs/HANDOFF.md` and emit a copy-paste prompt for a fresh session.

## QA & Browser Automation
- Always use the Playwright MCP server (`@playwright/mcp` / `@playwright/test`) for browser navigation, UI inspection, and E2E testing.
- Place new Playwright E2E test specs in `tests/` and run them via `npx playwright test`.
