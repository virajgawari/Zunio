---
trigger: glob
globs:
  - "web/**"
description: Strict frontend engineering rules for the Next.js 15 vendor onboarding portal and admin view.
---

# Frontend Rules (`web/**`)

1. **Stack:** Next.js 15 (App Router), TypeScript (`strict: true`), Tailwind CSS.
2. **Scope Fence:** Only build the screens defined in `@docs/SPEC.md`:
   - 4-step Vendor Onboarding Wizard (`/onboarding`)
   - Minimal Vendor Settings (Draft vs. Auto-Pilot toggle + Read-Only Lead Log) (`/dashboard`)
   - Founder Internal Admin Table (`/admin`)
   Do NOT build a full CRM, Kanban board, or unrequested analytics dashboards.
3. **API Boundaries:** All backend communication goes through the typed fetch helpers in `web/src/lib/api.ts`, which call same-origin `/api/*`. `web/next.config.ts` rewrites `/api/*` to `BACKEND_URL` (default `http://localhost:8000`), so the httpOnly `zeroleak_session` cookie stays first-party. On Vercel set `BACKEND_URL=https://<render-api-host>` and leave `NEXT_PUBLIC_API_BASE_URL` unset (it only overrides the proxy for special cases). Never access PostgreSQL directly from the Next.js frontend.
4. **WhatsApp Embedded Signup v4:** Use Meta Embedded Signup v4 exclusively (v2/v3 are deprecated).
5. **Verification Gate:** Before finishing any frontend task, run `npm run typecheck` (and `npm run build` for UI milestones) inside `web/` and confirm zero errors.
