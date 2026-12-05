---
name: playwright-test
description: >-
  Use this skill after any UI change or when asked to test the app in the browser.
  Opens the local Next.js portal via the Playwright MCP server, checks for console
  and page errors, verifies core user flows, and runs Playwright E2E specs.
---

# Playwright Browser Verification Runbook (`playwright-test`)

## Prerequisites
- Ensure the **Playwright MCP server** (`@playwright/mcp@latest`) is connected in Antigravity MCP settings.
- Ensure both local servers are running:
  - Backend FastAPI: `http://127.0.0.1:8000/health`
  - Frontend Next.js 15: `http://localhost:3000`

## Procedure
1. **Navigate via Playwright MCP:**
   - Open `http://localhost:3000` using the Playwright MCP browser tools (do not use legacy/conflicting browser agents).
   - Inspect `/`, `/onboarding`, `/dashboard`, and `/admin`.
2. **Verify Zero Runtime Errors:**
   - Check browser console messages and uncaught page errors across all visited routes.
   - Verify all API requests to `http://127.0.0.1:8000` return expected `2xx` responses.
3. **Exercise Core Flows:**
   - **Onboarding (`/onboarding`):** Create or resume a tenant, index a rate card chunk into `pgvector`, check Google Calendar OAuth start, bind WhatsApp v4, and select a billing plan.
   - **Vendor Desk (`/dashboard`):** Toggle `Draft Mode` ↔ `Auto-Pilot`, confirm persistence across reload, filter leads by state, and inspect a lead's transcript & Agent 5 Critic verdict.
   - **Founder Admin (`/admin`):** Verify tenant list, `plan_status`, monthly conversation counts, token spend, and MRR render cleanly.
4. **Run Automated Specs (when `tests/` specs exist):**
   ```powershell
   npx playwright test
   ```
5. **Report:** Summarize passed flows, any console/network errors found, and screenshots or failures before marking UI tasks complete.
