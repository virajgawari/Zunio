---
trigger: glob
globs:
  - "backend/**"
description: Strict backend engineering rules for FastAPI, SQLAlchemy async, Neon pgvector, and Gemini agents.
---

# Backend Rules (`backend/**`)

1. **Framework & Typing:** Use Python >=3.12, FastAPI async endpoints, SQLAlchemy 2.0 async sessions, and Pydantic v2 models (`BaseModel`, `model_validate`, `model_dump`).
2. **Mandatory Tenant Isolation:** Every database query touching `knowledge_chunks`, `leads`, `messages`, or `appointments` MUST explicitly filter by `tenant_id == current_tenant_id`. Never write unscoped queries on tenant tables.
3. **Google GenAI SDK Only:** Always use the official `google-genai` Python SDK (`from google import genai`). Never use the deprecated `google-generativeai` library. Read model IDs from `backend/app/core/config.py` (`GEMINI_FAST_MODEL`, `GEMINI_REASONING_MODEL`, `GEMINI_EMBEDDING_MODEL`).
4. **Agent Contracts:** Every agent under `backend/app/agents/` must accept and return the exact Pydantic v2 schemas defined in `@docs/AGENTS_SPEC.md` using structured JSON output.
5. **State Machine Integrity:** Lead state transitions MUST go through `backend/app/core/state_machine.py`. Never assign `lead.state = ...` ad-hoc in API routes or agents.
6. **Secrets & Tokens:** Encrypt `whatsapp_access_token`, `gcal_access_token`, and `gcal_refresh_token` at rest before persisting to `tenants`. Never log raw tokens or customer PII in plain text.
7. **Verification Gate:** Before finishing any backend task, run `pytest` inside `backend/` and verify all tests pass.
