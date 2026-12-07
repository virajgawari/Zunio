# ZeroLeak Frontend UI/UX & Accessibility Gaps Audit

> **Audit Date:** 2026-12-07  
> **Scope:** All 19 Next.js 15 App Router routes (`web/src/app/**`), shared & feature components (`web/src/components/**`, `web/src/lib/**`), global layout/CSS, and the embeddable widget script (`web/public/widget.js`).  
> **Methodology:** Complete static source-code audit + live Chromium inspection via Playwright MCP across Desktop (`1440×900`), Mobile (`375×812`), and Embed (`380×620`) viewports with mocked same-origin `/api/*` contracts matching `web/src/lib/api.ts`.  
> **Scope Boundary:** Intentional v1 non-goals in `docs/SPEC.md` Section 4 and feature flags `WHATSAPP_COMING_SOON` / `GCAL_COMING_SOON` in `web/src/lib/features.ts` are **excluded** as non-bugs (except where UI copy or partial-flag logic contradicts them).

---

## 1. Executive Summary

| Area | P0 (Blocker) | P1 (High) | P2 (Medium) | P3 (Low) | Total |
| --- | :---: | :---: | :---: | :---: | :---: |
| Cross-Cutting (Chrome, A11y, Boundaries, Tokens) | 0 | 4 | 4 | 1 | **9** |
| Marketing & Legal (`/`, `/pricing`, `/privacy`, `/terms`) | 1 | 4 | 4 | 2 | **11** |
| Vendor Auth (`/login`, `/forgot-password`, `/reset-password`) | 0 | 1 | 3 | 1 | **5** |
| Authenticated Home & Onboarding (`/`, `/onboarding`) | 0 | 7 | 6 | 3 | **16** |
| Vendor Desk & Test Chat (`/dashboard`, `/chat`) | 0 | 4 | 6 | 2 | **12** |
| Public Booking, Embed & Widget (`/b/[slug]`, `/embed/[slug]`, `widget.js`) | 1 | 4 | 5 | 2 | **12** |
| Founder Admin Console (`/admin/*` — 7 pages) | 0 | 5 | 6 | 3 | **14** |
| **Total** | **2** | **29** | **34** | **14** | **79** |

### Top 5 Highest-Impact Gaps
1. **Unfilled Legal Placeholders & Broken Draft Gate (`P0` — Legal/Launch Blocker):** `web/src/lib/site.ts:6-14` defaults to bracketed placeholders, `privacy/page.tsx:73,79-80` and `terms/page.tsx:57-58,65` ship `[Owner: ...]` template instructions directly in JSX, and `isDraft` only checks `SITE.legalName.startsWith("[")`, hiding `<DraftNotice />` prematurely if only the business name env var is set.
2. **Embeddable `widget.js` Crashes in `<head>` & Clips Off Mobile Screens (`P0` — Customer Widget):** `web/public/widget.js:4,126` recommends `async` but calls `document.body.appendChild(container)` synchronously (verified live `TypeError: Cannot read properties of null (reading 'appendChild')` when placed in `<head>`). On mobile (`375×812`), `right: 20px` + `maxWidth: calc(100vw - 24px)` (`55-57`) pushes the panel to **`x = -13px`**, clipping 13px off the left edge of the viewport.
3. **Onboarding Plan/Tier Bugs Lock Out Paid Features & Mis-select Plans (`P1`):** `web/src/app/onboarding/page.tsx:1678` checks legacy `plan_tier === "pro"` instead of `normalizeTier(...) !== "starter"`, trapping Growth/Business users in an endless `"Upgrade to Growth"` loop when Google Calendar is enabled. Step 3 (`onboarding/page.tsx:196-197`) defaults `planTier` to `"starter"` without syncing `activeTenant.plan_tier`, causing Growth tenants to see **`STARTER ✓ Selected`** (verified live).
4. **Founder Admin Tenant Tier Select Missing `growth`/`business` & Negative Margin Format Bug (`P1`):** `web/src/app/admin/tenants/[id]/page.tsx:119-123` only has `<option>` values `"starter"` and `"pro"`, forcing Growth/Business tenants to display `"starter"` in the dropdown (verified live). `web/src/components/admin.tsx:5` formats negative USD as **`$-12.34`** instead of `-$12.34` (verified live on `/admin/tenants` and `/admin/tenants/t1`).
5. **Marketing Contradictions, Mobile Footer Overlap & Reduced-Motion `0` Bug (`P1`):** `/` Hero (`Hero.tsx:79`, `BookingCard.tsx:44`) advertises `"LIVE ON WHATSAPP"` and `"Start free setup →"` while `/pricing` (`pricing/page.tsx:15-16,64-68`) states `Coming soon: WhatsApp inbox and Google Calendar sync` and `₹1 trial for 7 days via UPI AutoPay`. On mobile (`375×812`), `StickyCta` overlaps `SiteFooter` (`footerTop: 755..812` vs `stickyTop: 753..801`), and `StatsBand.tsx:10-18` renders `0/7`, `0 min`, `0` permanently when `prefers-reduced-motion: reduce` is active.

---

## 2. Severity Rubric

| Severity | Definition |
| --- | --- |
| **P0 — Blocker** | Runtime crash, broken core flow with no workaround, or unshippable legal/compliance placeholder in production. |
| **P1 — High** | Major functional/state bug, severe layout breakage/clipping, misleading financial/plan data, or blocking keyboard/screen-reader accessibility failure. |
| **P2 — Medium** | Noticeable UX friction, missing error recovery/retry, mobile layout crowding or `<40px` touch targets, design-token inconsistency, or copy/jargon confusion. |
| **P3 — Low** | Minor visual polish, contrast tweaks on secondary text, or redundant helper copy. |

---

## 3. Cross-Cutting UI Gaps

### XC-01 · Unauthenticated `401` Console Noise & Duplicate Session Fetches
- **Severity:** `P1` · **Evidence:** Static (`web/src/lib/useSession.ts:16-43`, `web/src/components/TopNav.tsx:50`, `web/src/app/page.tsx:8`) + Playwright (`steps/71/output.txt`)
- **Finding:** Every route without `TopNav` hidden fires `GET /api/auth/me` via `TopNavBar` (`TopNav.tsx:50`), and `/` fires it **twice** (`TopNavBar` + `HomePage`). On unauthenticated routes (`/`, `/pricing`, `/privacy`, `/terms`, `/forgot-password`, `/reset-password`, 404), browsers log `Failed to load resource: 401 (Unauthorized)`. Furthermore, `useSession` re-runs on every `pathname` change, resetting `loading = true`, causing `TopNav` right-side auth buttons (`TopNav.tsx:126`) to disappear and pop back in on navigation, while non-401 (5xx/network) errors silently call `setTenant(null)`.
- **Fix:** Lift session state into a shared React context fetched once on app mount (or check cookie presence/SSR), avoid resetting `loading` on route transitions, and surface an error/retry state for non-401 failures.

### XC-02 · Missing App Router Special Boundaries (`not-found.tsx`, `error.tsx`, `loading.tsx`)
- **Severity:** `P1` · **Evidence:** Static (`web/src/app/` directory scan) + Playwright Desktop/Mobile (`route_404_desktop.png`)
- **Finding:** `web/src/app/` contains no `not-found.tsx`, `error.tsx`, `global-error.tsx`, or `loading.tsx`. Visiting an unknown path renders Next.js's default unstyled white `404 | This page could not be found.` sandwiched between the warm cream `TopNav` and `SiteFooter`. Runtime render errors have no branded recovery UI with `reset()`.
- **Fix:** Add branded `not-found.tsx`, `error.tsx`, `global-error.tsx`, and `loading.tsx` matching the `#F6F3EE` / `#1B4332` design system with links back to `/` and `/dashboard`.

### XC-03 · Mobile Touch Targets Below 40–44px Minimum Across All App Surfaces
- **Severity:** `P1` · **Evidence:** Playwright Mobile (`375×812`) DOM audits across Pass 1, Pass 2, and Pass 3
- **Finding:** Systematic touch-target violations (`<40px` height or width) observed live at `375×812`:
  - **Global `TopNav` (`TopNav.tsx:81-163`):** `ZeroLeak` brand link `32h`, `Log in` `30h`, `Log out` `30h`, `+ Add Business` `28h`, mobile nav pills (`Home`, `Inbox`, `Test Chat`, `Setup`) `28h`.
  - **Global `SiteFooter` (`SiteFooter.tsx:25-29`):** `Pricing`, `Privacy`, `Terms` links `16h` (`34-41×16px`).
  - **Marketing (`PricingPreview.tsx:17-24`, `/pricing`):** `INR`/`USD` buttons `24h`; `Compare all features →` `20h`; `Start your trial →` `36h`.
  - **Onboarding & Dashboard:** `India (INR)`/`Global (USD)` `24h`; `Draft Mode`/`Auto-Pilot` `28h`; `Share Link & QR` `28h`; business `<select>` `27h`; inline `AppointmentsPanel` reschedule `Save`/`Back` buttons.
  - **Public / Embed Chat (`PublicChatView.tsx`):** `Close chat` `28×28`, `Your name`/`Mobile number` inputs `30h`, slot buttons `30h`, `Verified from Rate Card` toggle `23h`, `View`/`Directions` buttons `20h`.
  - **Admin (`/admin/*`):** Tab links `28h`, `Log out` `30h`, `Impersonate`/`Suspend` `30h`, Audit log tenant ID links `9×15px` / `12×15px`.
- **Fix:** Enforce `min-h-11` (`44px`) tap padding on mobile interactive buttons, links, inputs, and table action links (matching the pattern already applied to Dashboard draft Approve/Edit buttons in `dashboard/page.tsx:809,819`).

### XC-04 · Two Conflicting Visual Design Systems (Warm Cream vs. Cool Slate/Gray)
- **Severity:** `P2` · **Evidence:** Static + Playwright Screenshots (`chat_desktop.png`, `public_chat_desktop.png`, `admin_overview_desktop.png`, `widget_mobile.png`)
- **Finding:** `globals.css:10-18` establishes the warm palette (`#F6F3EE` canvas, `#EFEAE2` rail, `#E6DFD5` warm border, `#1F1C18` ink, `#1B4332` forest green, `#C25934` terracotta). However, multiple components regress to cool Tailwind gray/navy (`#111827`, `#E5E7EB`, `#F9FAFB`, `slate-900`, `#EFF6FF`, `#FEF2F2`/`#B91C1C`):
  - `AttachmentCards.tsx:20-95` (`View` & `Directions` buttons are `bg-slate-900`).
  - `PublicChatView.tsx:214,226-235,445,498` (loading/error cards, slot buttons).
  - `chat/page.tsx:28-41,270,277-291,331-351,514-595` (empty state, badges, right rail).
  - `widget.js:62,86-94` (`#111827` / `#10B981` launcher).
  - `admin.tsx:12-36,63-74` and `admin/layout.tsx` (mixing `#ECE6DC`/`#E2D9CE` warm tabs with `#E5E7EB`/`#111827` cool cards/tables).
  - Button radii vary between `rounded-full`, `rounded-xl`, `rounded-lg`, and `rounded-md`.
- **Fix:** Consolidate all surfaces onto the CSS variables in `globals.css` (`--surface-canvas`, `--border-warm`, `--brand-forest`, `--brand-clay`) and standardize button radii (`rounded-full` for pill actions, `rounded-xl` for form/rectangular controls).

### XC-05 · Unlabeled Form Controls & Missing Keyboard/ARIA Semantics
- **Severity:** `P1` · **Evidence:** Playwright (`unlabeledControls` across Passes 1–2) + Static
- **Finding:** Live DOM checks caught unlabeled controls across multiple routes:
  - `/b/[slug]` & `/embed/[slug]` (`PublicChatView.tsx:540-547`): Message composer `<input>` has only `placeholder`, no `aria-label` or `<label>`.
  - `/dashboard` (`dashboard/page.tsx:796-801,909-916`): Draft edit `<textarea>` and owner reply `<textarea>` lack `aria-label`.
  - `/onboarding` (`onboarding/page.tsx:891-903`, `WebsiteCrawlPanel.tsx:131-137,212-218`): Working-hours `<input type="time">` fields, crawl URL input, and page search input lack `<label>` / `aria-label`.
  - Multiple `focus:outline-none` inputs (`login/page.tsx:10`, `admin/login/page.tsx:10`, `onboarding`, `dashboard`) omit `focus-visible:ring-*`, making keyboard focus invisible.
- **Fix:** Add explicit `<label>` or `aria-label` on every input/textarea and add `focus-visible:ring-2 focus-visible:ring-[#1B4332]/30` globally.

### XC-06 · Timezone & Locale Inconsistencies
- **Severity:** `P2` · **Evidence:** Static (`chatUtils.ts:3-36`, `UpgradeBanner.tsx:9-13`, `admin.tsx:6-7`, `AppointmentsPanel.tsx:8-47`)
- **Finding:** `chatUtils.ts` formats slot times and message timestamps using the *browser's* local timezone (`undefined`), whereas `AppointmentsPanel.tsx` formats in `tenant.timezone` (`Asia/Kolkata`). Visitors on VPNs or traveling see shifted appointment slots on `/b/[slug]`, `/embed/[slug]`, and `/chat`. Meanwhile, `admin.tsx:6-7` mixes `en-IN` (`4,60,000` lakh grouping) with USD (`$14.3400`) and raw `toLocaleString()` timestamps, and `UpgradeBanner.tsx:9-13` hardcodes UTC month rollover + `en-IN` + `ADDON.inr`.
- **Fix:** Pass `business.timezone` into `formatSlotLabel` and `formatClock`; align number/currency locales (`en-US` for USD in admin, tenant currency/locale in `UpgradeBanner`).

### XC-07 · Low Contrast Micro-Copy & Placeholders
- **Severity:** `P3` · **Evidence:** Static (`globals.css`, `TrustPage.tsx:16`, `TenantLauncher.tsx:248`, `login/page.tsx:10`, `chat/page.tsx:380,385`, `PublicChatView.tsx:370,556`, `onboarding/page.tsx:1274`)
- **Finding:** Secondary/placeholder colors `#9CA3AF` (`~2.1:1` on `#FBF9F6`), `#9A9186` (`~3.0:1` on `#FCFBF9`), `#7A7268` (`~4.28:1` on `#F6F3EE`), and `text-[var(--ink-secondary)]/70` (`10px` on `#EFE9DF`) fall below WCAG AA `4.5:1` for normal/small text.
- **Fix:** Standardize muted text on `#6B645C` (`~5.2:1` on `#F6F3EE`) or `#5C554D`.

### XC-08 · Silent Error Swallowing & Missing Retry Actions
- **Severity:** `P2` · **Evidence:** Static (`useSession.ts:30-36`, `TenantLauncher.tsx:40`, `onboarding/page.tsx:229-243`, `WebsiteCrawlPanel.tsx:42-44`, `dashboard/page.tsx:190-193,406-413`, `PublicChatView.tsx:107-115`, `admin/*`)
- **Finding:** Network/5xx errors are repeatedly swallowed into empty states (`[]`) or dead-end error boxes without a `Retry` button (`TenantLauncher`, `dashboard`, `PublicChatView`, and all 6 authenticated `/admin/*` views).
- **Fix:** Differentiate loading, empty, and error states everywhere, and include an inline `Retry` button on recoverable fetch failures.

### XC-09 · `TopNav` Logged-Out Navigation & Missing Business Context on Mobile
- **Severity:** `P2` · **Evidence:** Static (`TopNav.tsx:24-29,113,126`) + Playwright Mobile (`home_mobile.png`, `dashboard_inbox_mobile.png`)
- **Finding:** Logged-out visitors see `Customer Inbox` (`/dashboard`) and `Test Chat` (`/chat`) in `TopNav` (both redirect to `/login`), while `/pricing` is missing from `TopNav`. On `<sm` viewports, `tenant.business_name` (`TopNav.tsx:113`) is `hidden`, leaving logged-in multi-business owners with no active business indicator in the header.
- **Fix:** Replace `/dashboard` & `/chat` with `/pricing` & feature anchors for logged-out visitors, and display a truncated active-business badge on mobile when authenticated.

---

## 4. Route-by-Route Findings

### 4.1 Marketing & Legal (`/`, `/pricing`, `/privacy`, `/terms`)

- **G-01 · Unfilled Legal Placeholders & Incomplete `isDraft` Check (`P0`)**
  - **Where:** `web/src/lib/site.ts:6-14`, `web/src/app/privacy/page.tsx:21,73,79-80`, `web/src/app/terms/page.tsx:20,57-58,65`
  - **Evidence:** Static
  - **Issue:** `SITE` defaults to bracketed placeholders (`[Your registered business name]`, `[Your registered business address]`, `[Name of grievance officer]`, `[City, State], India`, `[support email — to be added]`). `privacy/page.tsx` and `terms/page.tsx` also contain hardcoded `[Owner: ...]` instructions in JSX. Worse, `isDraft` only checks `SITE.legalName.startsWith("[")`, so configuring `NEXT_PUBLIC_LEGAL_NAME` hides `<DraftNotice />` even when `[Owner: ...]` and `[support email — to be added]` remain live. Support contact (`privacy/page.tsx:96`, `terms/page.tsx:79`) is plain text instead of a `mailto:` link.
  - **Fix:** Populate all legal copy and required env vars before launch; remove `[Owner: ...]`; check all `SITE` fields in `isDraft`; render `mailto:` when `SITE.supportEmail` is set.

- **G-02 · Marketing Claims Contradict `COMING_SOON` Flags & Trial Pricing (`P1`)**
  - **Where:** `web/src/components/home/marketing/Hero.tsx:79,101`, `BookingCard.tsx:44,79`, `FeatureGrid.tsx:10`, `FinalCta.tsx:21`, `StickyCta.tsx:26` vs. `web/src/app/pricing/page.tsx:15-16,64-68,77` and `web/src/lib/plans.ts:44`
  - **Evidence:** Static + Playwright Desktop (`home_desktop.png`, `pricing_desktop.png`)
  - **Issue:** Hero displays `"WHATSAPP FRONT DESK, ALWAYS ON"` and `BookingCard` displays a pulsing green `"● LIVE ON WHATSAPP"` badge, and `FeatureGrid` promises `"A daily WhatsApp summary..."`, while `/pricing` explicitly states `"Coming soon: WhatsApp inbox and Google Calendar sync."` Meanwhile, Home CTAs advertise `"Start free setup →"`, whereas `/pricing` states `"India: start with a ₹1 trial for 7 days via UPI AutoPay"`. `BookingCard` also displays `"Replied in 4 sec"` in the footer even during step 1 before any AI reply appears (`home_desktop.png`).
  - **Fix:** Align Hero/BookingCard/FeatureGrid copy with the active `WHATSAPP_COMING_SOON` / `GCAL_COMING_SOON` flags and standardize trial copy (`"Start 7-day trial →"` or clarify free setup vs. ₹1 mandate).

- **G-03 · `StatsBand` Permanently Shows `0/7`, `0 min`, `0` Under `prefers-reduced-motion` (`P1`)**
  - **Where:** `web/src/components/home/marketing/StatsBand.tsx:10-18`
  - **Evidence:** Static + Playwright Desktop (`home_desktop.png` — shows `0/7`, `0 min`, `0`, `0` before intersection)
  - **Issue:** `useReducedMotion()` returns `null` on SSR and `true` after hydration; `useState(reduce ? to : 0)` initializes `n = 0`, and the `useEffect` guard `if (!inView || reduce) return;` exits without ever setting `n` to `to`. Additionally, `HowItWorks.tsx:29-33` and `FeatureGrid.tsx:20-23` initialize cards at `opacity: 0` until scrolled into view, leaving large blank whitespace below the fold on initial paint (`home_desktop.png`).
  - **Fix:** Render `{reduce ? to : n}` directly in `StatsBand.tsx:18`; avoid hiding whole sections at `opacity: 0` before scroll or trigger reveal immediately when near viewport.

- **G-04 · Mobile `StickyCta` Overlaps `SiteFooter` & Duplicates `FinalCta` (`P1`)**
  - **Where:** `web/src/components/home/marketing/StickyCta.tsx:19-28`, `FinalCta.tsx:9-23`, `SiteFooter.tsx:19-20`
  - **Evidence:** Playwright Mobile (`home_mobile.png` + `steps/71/output.txt`: `footerTop: 755..812`, `stickyTop: 753..801`, `overlaps: true`)
  - **Issue:** On `375×812`, `StickyCta` stays pinned over `SiteFooter` (covering copyright and `Pricing / Privacy / Terms` links) and sits directly on top of `FinalCta`'s identical `"Start free setup →"` button (`home_mobile.png`). `StickyCta` also ignores `useReducedMotion()`.
  - **Fix:** Hide `StickyCta` via `IntersectionObserver` whenever `FinalCta` or `SiteFooter` is visible in the viewport, and honor `useReducedMotion()`.

- **G-05 · Auto-Looping `BookingCard` & Rotating `Hero` H1 Harm Screen Readers and Cause CLS (`P1`)**
  - **Where:** `web/src/components/home/marketing/BookingCard.tsx:20-32,41,53,99-103`, `Hero.tsx:17,81-98`
  - **Evidence:** Static + Playwright (`steps/71/output.txt`: H1 textContent reads `"YourAIreceptionistforyourclinic"`)
  - **Issue:** `BookingCard` wraps an infinite 1.3s/3.8s loop in `aria-live="polite"` (`53`) with no Pause/Stop control (WCAG 2.2.2) and `animate-ping` (`41`) without `motion-reduce:animate-none`. `Hero.tsx` swaps `<h1>` words (`"coaching class"` wraps to 2 lines, shifting layout), strips spaces in DOM `textContent` across inline spans, and delays above-the-fold primary CTAs by `0.9s` (`98`).
  - **Fix:** Remove `aria-live="polite"` on `BookingCard` (or add a pause toggle + interactive scenario dots), reserve fixed line height / use `aria-hidden` on the animated word with a clean `sr-only` heading, add spaces around spans, and remove the `0.9s` delay on Hero CTAs.

- **G-06 · `/pricing` Layout Squeeze, Missing Currency Toggle & Missing Per-Card CTAs (`P2`)**
  - **Where:** `web/src/app/pricing/page.tsx:11-78`, `web/src/components/TrustPage.tsx:14-18`, `web/src/components/home/marketing/PricingPreview.tsx:15-48`, `web/src/lib/plans.ts:25-62`
  - **Evidence:** Static + Playwright Desktop/Mobile (`pricing_desktop.png`, `pricing_mobile.png`)
  - **Issue:** `/pricing` wraps a 3-column plan grid inside `TrustPage`'s `max-w-3xl` (`768px`) container, squeezing cards and crowding `"Most popular"` next to `GROWTH`, and displays `"Last updated: 6 December 2026"` like a legal doc. Unlike `PricingPreview` on `/`, `/pricing` has no `INR / USD` toggle, no per-card CTA buttons (only one `"Start your trial →"` button below the add-on), and uses `rounded-xl`/`rounded-md` instead of `rounded-2xl`/`rounded-full`. Conversely, `PricingPreview` slices `p.points.slice(0, 4)`, hiding Website sync on Starter and Priority support on Growth, and omits the `"Most popular"` badge.
  - **Fix:** Give `/pricing` a `max-w-5xl` container without `Last updated`, add the `INR / USD` toggle and per-card `"Start trial →"` pill CTAs, and unify card bullets/badges with `PricingPreview`.

- **G-07 · `FaqAccordion` Missing ARIA Bindings & `FeatureGrid` Mobile Carousel Affordance (`P2`)**
  - **Where:** `web/src/components/home/marketing/FaqAccordion.tsx:21-40`, `FeatureGrid.tsx:47`
  - **Evidence:** Static + Playwright
  - **Issue:** FAQ buttons omit `type="button"` and `aria-controls`, answer panels omit matching `id`s, `+` lacks `aria-hidden="true"`, and motion animations ignore `useReducedMotion()`. On mobile, `FeatureGrid` renders a horizontal `snap-x` carousel with no scroll cue or pagination dots.
  - **Fix:** Wire `type="button"`, `aria-controls`/`id`, `aria-hidden="true"` on `+`, reduced-motion check, and mobile scroll dots or stacked cards.

- **G-08 · Undefined `trust-prose` Class, Inconsistent `MarketingHome` Widths & Missing Section Anchors (`P3`)**
  - **Where:** `web/src/components/TrustPage.tsx:18`, `MarketingHome.tsx`, `Hero.tsx`/`StatsBand.tsx`/`HowItWorks.tsx`/`FeatureGrid.tsx`/`PricingPreview.tsx`/`FaqAccordion.tsx`/`FinalCta.tsx`
  - **Evidence:** Static
  - **Issue:** `TrustPage.tsx:18` applies `trust-prose` (unused/undefined in `globals.css`). `MarketingHome` uses 5 different `max-w-*` container widths across sections and lacks `#features`, `#pricing`, `#faq` anchors.

---

### 4.2 Vendor Auth (`/login`, `/forgot-password`, `/reset-password`)

- **G-09 · `TopNav` Renders on `/forgot-password` & `/reset-password` Despite Standalone Layout (`P1`)**
  - **Where:** `web/src/components/TopNav.tsx:34-43`, `web/src/app/forgot-password/page.tsx:34-39`, `web/src/app/reset-password/page.tsx:42-47`, `SiteFooter.tsx:16`
  - **Evidence:** Static + Playwright Mobile (`steps/71/output.txt`: duplicate `ZeroLeak` link on `/forgot-password` and `/reset-password`)
  - **Issue:** `TopNav` hides on `/login` (`TopNav.tsx:39-40`), but stays visible on `/forgot-password` and `/reset-password`, which share `/login`'s centered `min-h-screen` auth-card shell with its own `ZeroLeak` header. Additionally, `SiteFooter` renders below `min-h-screen`, pushing the footer below `100vh` on desktop auth pages (`login_desktop.png`).
  - **Fix:** Hide `TopNav` on `/forgot-password` and `/reset-password`, and use `min-h-full` inside `layout.tsx`'s `flex-1` container so the footer sits cleanly without extra scroll.

- **G-10 · Interactive `<Link>` Nested Inside `<label>` on Login (`P2`)**
  - **Where:** `web/src/app/login/page.tsx:82-100`
  - **Evidence:** Static
  - **Issue:** `<Link href="/forgot-password">` is nested inside `<label>` alongside the password `<input>`, violating HTML interactive-content rules and confusing screen readers.
  - **Fix:** Separate `<label htmlFor="login-password">` and the `Forgot password?` link into a flex header row above `<input id="login-password">`.

- **G-11 · Auth Error Recovery & State-Clear Gaps (`P2`)**
  - **Where:** `web/src/app/login/page.tsx:27-44`, `forgot-password/page.tsx:20-65`, `reset-password/page.tsx:21-39,81-91`
  - **Evidence:** Static
  - **Issue:** (1) `forgot-password` hides the form after `sent = true` with no `"Try another email"` or `"Resend"` button. (2) `reset-password` appends `"Request a new link"` (`87-90`) even when the error is client-side `"The two passwords don't match."` (`24`). (3) Typing into inputs never clears prior `error` banners, and `/login` does not redirect already-authenticated users.
  - **Fix:** Add `"Resend / use another email"` on `forgot-password`, distinguish validation errors from token errors on `reset-password`, clear errors on input edit, and redirect authenticated users away from `/login`.

- **G-12 · Missing Password Visibility Toggle & Inline Mismatch Feedback (`P2`)**
  - **Where:** `web/src/app/login/page.tsx:92-99`, `web/src/app/reset-password/page.tsx:97-118`
  - **Evidence:** Static
  - **Issue:** Password fields have no Show/Hide toggle; `reset-password` lacks live `aria-invalid`/`aria-describedby` mismatch feedback.

- **G-13 · Blank `Suspense fallback={null}` on Auth Pages (`P3`)**
  - **Where:** `web/src/app/login/page.tsx:123`, `web/src/app/reset-password/page.tsx:136`
  - **Evidence:** Static

---

### 4.3 Authenticated Home & Onboarding (`/`, `/onboarding`)

- **G-14 · Step 4 Google Calendar Checks Legacy `"pro"` Instead of `"growth"` / `"business"` (`P1`)**
  - **Where:** `web/src/app/onboarding/page.tsx:1678,1702-1720` vs. `web/src/lib/plans.ts:65-69`
  - **Evidence:** Static
  - **Issue:** `onboarding/page.tsx:1678` checks `activeTenant.plan_tier === "pro"`. When `GCAL_COMING_SOON` is `false`, Growth and Business owners still see the locked card (`"Calendar sync is included in Growth and above"`), and clicking `"Upgrade to Growth"` (`1711-1718`) loops them back to Step 3 endlessly.
  - **Fix:** Use `normalizeTier(activeTenant.plan_tier) !== "starter"`.

- **G-15 · Step 3 Ignores Existing `plan_tier` & Hides Checkout Hint on Save (`P1`)**
  - **Where:** `web/src/app/onboarding/page.tsx:196-197,207,246-252,665,1481-1500`
  - **Evidence:** Static + Playwright Desktop (`onboarding_step4_desktop.png`)
  - **Issue:** `planTier` defaults to `"starter"` (`197`) and `billingRegion` to `"razorpay"` (`196`) without syncing from `activeTenant`. On a live `plan_tier: "growth"` tenant (`onboarding_step4_desktop.png`), Step 3 renders **`STARTER ✓ Selected`**, risking accidental downgrades. Additionally, clicking `"Save plan & continue →"` (`1497-1499`) calls `setStep(4)` immediately, hiding `planMessage` (`checkout_hint`) before the user can read it.
  - **Fix:** Sync `planTier` (via `normalizeTier`) and `billingRegion` whenever `activeTenant` changes, and surface `checkout_hint` on Step 4 via `setNotice(...)`.

- **G-16 · Step 1 Remains Unlocked for Logged-In Users & Flashes on Load (`P1`)**
  - **Where:** `web/src/app/onboarding/page.tsx:143,201-222,715-722,765-916`
  - **Evidence:** Static + Playwright Desktop (`onboarding_step2_desktop.png`)
  - **Issue:** On mount, `step` starts at `1` while `api.me()` is in flight, causing a flash of Step 1 before jumping to Step 2. Worse, `isLocked = s.id > 1 && !activeTenant` (`716`) leaves Step 1 clickable for logged-in owners. Clicking `"1 Business Details"` renders a blank registration form (`api.register`, `"Already set up? Log in"`, empty password fields, placeholder text) instead of the active business's details (`onboarding_step2_desktop.png`).
  - **Fix:** Gate initial render on `authChecking`; when `activeTenant` exists (and not explicitly adding a new business), show editable business summary/hours in Step 1 rather than signup.

- **G-17 · Switching Tenants Leaks Stale State Across `BusinessProfileCard` & `WebsiteCrawlPanel` (`P1`)**
  - **Where:** `web/src/app/onboarding/page.tsx:695-707,932,958`, `BusinessProfileForm.tsx:97-108`, `WebsiteCrawlPanel.tsx:34-68`
  - **Evidence:** Static
  - **Issue:** `BusinessProfileCard` and `WebsiteCrawlPanel` initialize `useState` from props without `key={activeTenant.id}` or prop-sync effects. Switching businesses via `"Edit existing"` preserves the previous tenant's profile/website fields and can overwrite the newly selected tenant on save.
  - **Fix:** Pass `key={activeTenant.id}` to `BusinessProfileCard`, `WebsiteCrawlPanel`, and `ProductsPanel`.

- **G-18 · `"Save profile"` Discards Manual Map Pin & `LocationPicker` Omits Pin After Geocoding (`P1`)**
  - **Where:** `web/src/components/onboarding/BusinessProfileForm.tsx:117-134,211-229`, `web/src/components/onboarding/LocationPicker.tsx:56,73-78`
  - **Evidence:** Static
  - **Issue:** `BusinessProfileForm` only sends `latitude`/`longitude` when `!opts.geocode` (`130-133`), so adjusting the pin and clicking the primary `"Save profile"` button (`{ geocode: true }`) discards the pin. Meanwhile, `"Save pin"` (`{ geocode: false }`) also saves un-submitted form edits. Separately, `LocationPicker` only creates `markerRef` on mount (`56`); if a business starts with `null` coords and geocodes an address, `[latitude, longitude]` pans the map (`76`) without creating a visible marker (`77`).
  - **Fix:** Persist `latitude`/`longitude` whenever `pinTouched` is true (or separate `"Find address"` from `"Save profile"`), and lazily instantiate `markerRef` in `LocationPicker`'s update effect.

- **G-19 · `LocationPicker` Leaflet Map Overlaps Sticky `TopNav` (`P1`)**
  - **Where:** `web/src/components/onboarding/LocationPicker.tsx:80` vs. `TopNav.tsx:64`
  - **Evidence:** Static + Playwright (`steps/38/output.txt`: `navZ: "30"`, Leaflet panes/controls use `z-index: 400..800`)
  - **Issue:** Leaflet's map panes and zoom controls lack stacking isolation and float over the sticky `TopNav` (`z-30`) when scrolling Step 2.
  - **Fix:** Add `relative z-0 isolate` to `LocationPicker`'s container `div`.

- **G-20 · Step 2 Primary CTA (`"More Options →"`) Buried Mid-Page & Silent Unsaved Edits (`P1`)**
  - **Where:** `web/src/app/onboarding/page.tsx:1036-1408`
  - **Evidence:** Static + Playwright Desktop (`onboarding_step1_desktop.png`)
  - **Issue:** `"More Options →"` (`1043-1049`) is a muted link-style button positioned **above** 5 collapsible sections (Services, Products, Intake Rules, Saved Price List, and QR Code — even though Step 2's stepper label promises `"Rate card & QR code"`). Users scrolling through accordions have no bottom-of-page `"Continue to Choose Plan →"` CTA. Furthermore, adding/removing services or intake rules mutates local state only and is silently lost if the user navigates without clicking `"Save Service Times"` / `"Save Intake Rules"`.
  - **Fix:** Place a clear bottom footer (`Try Test Chat` + `Continue to Choose Plan →`) on Step 2, un-collapse or highlight the QR kit after saving prices, and warn/auto-save on service/intake edits.

- **G-21 · Plan Card CSS Override & `"Most popular"` Badge Collision; Partial `COMING_SOON` Gate (`P2`)**
  - **Where:** `web/src/app/onboarding/page.tsx:1444-1463,1522-1542`
  - **Evidence:** Static + Playwright Desktop (`onboarding_step4_desktop.png`)
  - **Issue:** `.card-elevated` sets `#ffffff` + `#e6dfd5` border, conflicting with selected border/tint classes; `"Most popular"` (`absolute right-4 top-4`) risks colliding with `GROWTH ✓ Selected` at narrow 3-col widths (`sm:grid-cols-3`). On Step 4, `WHATSAPP_COMING_SOON && GCAL_COMING_SOON` (`1522`) couples both flags—enabling one integration exposes the live form of the other even if still flagged.

- **G-22 · Nested Card-Within-Card for QR Kit, 5-Col Business Type Squeeze & Table Overflow (`P2`)**
  - **Where:** `web/src/app/onboarding/page.tsx:108,1397-1407`, `QrReceptionKit.tsx:197,291-334`, `BusinessProfileForm.tsx:50`, `ProductsPanel.tsx:150-191`, `WebsiteCrawlPanel.tsx:228-255`
  - **Evidence:** Static
  - **Issue:** `QrReceptionKit` renders a `card-elevated rounded-3xl` inside Step 2's `Collapsible` box; `BusinessTypeFields` uses `sm:grid-cols-5` (cramped at `640px`); `ProductsPanel` lacks `whitespace-nowrap` on prices and overflows into horizontal scroll on mobile; `WebsiteCrawlPanel` rows squeeze URLs at `<400px`; `QrReceptionKit` copy inputs lack `min-w-0`.

- **G-23 · Form Validation, Capacity Input, Progress & Popup Edge Cases (`P2`)**
  - **Where:** `onboarding/page.tsx:254-294,619,828-905,1001-1034,1129`, `BusinessProfileForm.tsx:178-184`, `ProductsPanel.tsx:34-47,69-98`, `WebsiteCrawlPanel.tsx:87-96,152-157`, `QrReceptionKit.tsx:68-121`
  - **Evidence:** Static
  - **Issue:** Working hours don't verify `openTime < closeTime`; phone lacks `type="tel"` and accepts `"+91"`; timezone dropdown only lists 4 zones despite USD/Global plans; `BusinessProfileForm`'s `<input type="url">` is outside a `<form>` so URL validation never runs; capacity input (`|| 1`) blocks clearing `"1"` to type `"2"`; `ProductsPanel` flashes `"No products yet."` during initial load and revokes download `ObjectURL` synchronously; `QrReceptionKit` flashes `https://yourapp.com` before `useEffect`, swallows blocked `window.open` popups, and assumes `execCommand("copy")` succeeded.

- **G-24 · Stepper/Switch/Progress Accessibility & Step Transition Scroll (`P2`)**
  - **Where:** `onboarding/page.tsx:719-743,891-903,1105,1243`, `BusinessProfileForm.tsx:48-67`, `WebsiteCrawlPanel.tsx:131-154,212-254`, `ProductsPanel.tsx:179`, `QrReceptionKit.tsx:305,332`
  - **Evidence:** Static + Playwright (`unlabeledControls`: 2 `<input type="time">` on Step 1)
  - **Issue:** Active step lacks `aria-current="step"`; time inputs, crawl URL, and search lack labels; progress bar lacks `role="progressbar"` / `aria-valuenow`; crawl switches and Delete/Remove buttons lack item context in `aria-label`; copy confirmations and inline errors lack `aria-live` / `role="alert"`; changing steps preserves old scroll position and stale error/notice banners.

- **G-25 · Authenticated `TenantLauncher` Gaps (`/`) (`P2`)**
  - **Where:** `web/src/components/home/TenantLauncher.tsx:36-42,140-146,150-179,183-315`
  - **Evidence:** Static + Playwright Desktop (`vendor_home_desktop.png`)
  - **Issue:** Checklist step 1 links to `/onboarding` without `?tenant=${primaryTenant.id}`, and checklist items show no completion state; secondary business cards (`GlowSkin Spa` in `vendor_home_desktop.png`) omit their public booking link, automation mode badge, and use vague `"Test"` instead of `"Test Chat"`; empty/error fallback shows a `"Log in"` button to already-logged-in users; `target="_blank"` link omits `rel="noopener noreferrer"`; bottom 3 cards duplicate marketing copy.

- **G-26 · Internal Jargon & Non-Booking Copy Mismatch (`P3`)**
  - **Where:** `onboarding/page.tsx:342,686,924-929,1295-1297,1735-1740`, `WebsiteCrawlPanel.tsx:144,157,180,236`, `BusinessProfileForm.tsx:173`, `QrReceptionKit.tsx:314-316`, `ProductsPanel.tsx:20,100-195`
  - **Evidence:** Static + Playwright (`onboarding_step1_desktop.png`, `onboarding_connect_desktop.png`)
  - **Issue:** Exposes `"knowledge chunk(s)"`, `"chunks"`, raw `source_type` badges (`text`, `url`), `"Reading pages… 0 of 0"`, and `"Add the rest from the Products tab"` (it's a collapsible section, not a tab). E-commerce/retail tenants still see `"Add your services, prices & timings"` and dental placeholders. `ProductsPanel` styles `"manual"` products and shows a limit (`500`) with no manual add/edit UI. Step 4 ends with `"Open Website Chat →"` with no link to `/dashboard` (Customer Inbox).

---

### 4.4 Vendor Desk & Test Chat (`/dashboard`, `/chat`)

- **G-27 · Non-Interactive `<li onClick>` for Lead Selection & Unlabeled Composers (`P1`)**
  - **Where:** `web/src/app/dashboard/page.tsx:346-371,560-599,632-638,796-801,909-916`
  - **Evidence:** Static + Playwright (`unlabeledControls`: textarea on `/dashboard`)
  - **Issue:** Conversation rows use `<li onClick={() => setSelectedLead(lead)}>` with no `<button>`, `tabIndex`, or keyboard handler—keyboard and screen-reader users cannot switch conversations. Draft-edit and owner-reply `<textarea>`s have no `aria-label`. Mode toggles and filter pills omit `aria-pressed`; `role="tablist"` (`560`) omits `aria-controls` / `role="tabpanel"` and arrow-key navigation.
  - **Fix:** Wrap each lead row in `<button type="button" aria-current={...}>`, label both textareas, and add full `aria-pressed` / `tabpanel` attributes.

- **G-28 · `/chat` Initial `scrollIntoView` Scrolls Page Header Under Sticky `TopNav` (`P1`)**
  - **Where:** `web/src/app/chat/page.tsx:145-147,215`
  - **Evidence:** Static + Playwright Desktop (`chat_desktop.png`)
  - **Issue:** `bottomRef.current?.scrollIntoView({ behavior: "smooth" })` scrolls the outer viewport on load so `<h1>Test Chat</h1>` and `"Preview how your AI receptionist replies to customers"` get clipped directly underneath the sticky `TopNav` (`chat_desktop.png`). Additionally, `h-[calc(100vh-4rem)]` (`215`) + `overflow-hidden` (`295`) overflows on mobile (`TopNav` adds a second row + `SiteFooter` renders below) and squeezes the thread against the right sidebar on `<lg`.
  - **Fix:** Scroll `scrollTop = scrollHeight` on the inner messages container only (never `scrollIntoView` on `bottomRef`), use `min-h-[calc(100dvh-7rem)] lg:h-[calc(100dvh-4rem)]`, and avoid `overflow-hidden` below `lg`.

- **G-29 · Un-Debounced `loadHistory` Fires Per Keystroke on `/chat` Phone Edit (`P1`)**
  - **Where:** `web/src/app/chat/page.tsx:121-143,174,538-544`
  - **Evidence:** Static
  - **Issue:** `useEffect` triggers `api.getChatHistory` on every `customerPhone` state change without debounce or `AbortController` and swallows errors (`134-136`), risking out-of-order stale message overwrites while typing. Also, `Open Customer Link ↗` (`226-234`) is `hidden sm:inline-block`, vanishing completely on mobile.
  - **Fix:** Debounce or load on blur/Enter with cancellation, validate phone before sending, and keep the customer link accessible on mobile.

- **G-30 · Mobile Stacked Inbox Strands Users Above Thread & Caps Thread Height (`P1`)**
  - **Where:** `web/src/app/dashboard/page.tsx:610-612,740`
  - **Evidence:** Static + Playwright Mobile (`dashboard_inbox_mobile.png`)
  - **Issue:** At `375×812` (`dashboard_inbox_mobile.png`), the full Conversations list pushes the selected thread completely below the fold with no auto-scroll or mobile list/thread view switcher, and `max-h-[420px]` (`740`) lacks auto-scroll to newest messages.
  - **Fix:** On `<lg`, switch between Conversations list and Thread detail with a `"← All conversations"` back button (or scroll thread into view on selection), and auto-scroll thread to newest messages.

- **G-31 · Dashboard Polling Leaves `selectedLead` / `overview` Stale & Swallows Thread Errors (`P2`)**
  - **Where:** `web/src/app/dashboard/page.tsx:149-215,619-622,735-738`
  - **Evidence:** Static
  - **Issue:** `listLeadMessages(...).catch(() => setMessages([]))` displays `"No messages yet."` on API failure. Polling updates `leads` and `messages` but does not refresh `selectedLead` (leaving the header badge & `Reply & Hand Back to AI` button stale if state changes) or `overview.stats`. Changing state filters sets `loading=true`, blanking the entire lead list, while switching leads shows the previous lead's messages until the fetch resolves. Top-level error banner (`406-413`) has no Retry button.

- **G-32 · Dashboard Header Duplication, Dropped `?tenant=` & Missing `rel` (`P2`)**
  - **Where:** `web/src/app/dashboard/page.tsx:318-333,387-393,601-606,908-937`
  - **Evidence:** Static + Playwright Desktop (`dashboard_inbox_desktop.png`)
  - **Issue:** Header renders `<h1>SmileCare Dental Clinic</h1>` immediately next to `<select>` showing `SmileCare Dental Clinic` (`dashboard_inbox_desktop.png`). `+ Edit Prices & Hours` (`602`) omits `?tenant=${overview.tenant.id}` (unlike `Test Chat`); `Booking Page ↗` (`389`) omits `rel="noopener noreferrer"`; owner reply composer has no Ctrl/Cmd+Enter submit.

- **G-33 · `AppointmentsPanel` Native `window.confirm()`, Unvalidated Inputs & No Polling (`P2`)**
  - **Where:** `web/src/components/AppointmentsPanel.tsx:8-47,88-90,126,155-156,211-235,298-340,372-376`
  - **Evidence:** Static + Playwright Desktop (`dashboard_appointments_desktop.png`)
  - **Issue:** Uses blocking `window.confirm()` (`126`); `datetime-local` lacks `min` and timezone clarity next to inputs; `customer_phone` lacks `isValidMobile` check; invalid ISO strings throw `RangeError` in `Intl.DateTimeFormat`; no polling for new AI bookings; cancelled rows remain mixed in with no toggle; inline reschedule buttons are `<40px` on mobile; error box (`372`) uses `bg-[#FBEAEA]` instead of `#FDF2EE`.

- **G-34 · `UpgradeBanner` A11y & Currency/Timezone Hardcoding (`P2`)**
  - **Where:** `web/src/components/UpgradeBanner.tsx:9-13,63,65-71,81-98`
  - **Evidence:** Static + Playwright (`dashboard_inbox_desktop.png`)
  - **Issue:** `role="progressbar"` lacks `aria-label`; hardcodes `ADDON.inr` (`₹299`), `en-IN`, and UTC month rollover regardless of tenant currency/timezone; uses `rounded-lg` vs `rounded-full`.

- **G-35 · `/chat` Slot Format Divergence & Copy/Motion Polish (`P2`)**
  - **Where:** `web/src/app/chat/page.tsx:146,219,283,454,609` vs `PublicChatView.tsx:496`
  - **Evidence:** Static
  - **Issue:** Test Chat sends `"Please book the ... slot"` while PublicChatView sends `"Please book option X: ..."`; `scrollIntoView` ignores `prefers-reduced-motion`; copy mixes `"Test Chat"` and `"Website Chat"`.

- **G-36 · Raw `escalation_reason` in Lead List & Omitted in Thread Header (`P3`)**
  - **Where:** `web/src/app/dashboard/page.tsx:666-675,696-727`
  - **Evidence:** Static

---

### 4.5 Public Booking Page, Embed & Widget (`/b/[slug]`, `/embed/[slug]`, `widget.js`)

- **G-37 · `widget.js` Crashes in `<head>` & Clips 13px Off Left Edge on Mobile (`P0`)**
  - **Where:** `web/public/widget.js:4,8-9,51-65,73,126`
  - **Evidence:** Static + Playwright Mobile (`widget_mobile.png`, `panelRect: { x: -13, w: 353 }`, `headErrors: TypeError: Cannot read properties of null (reading 'appendChild')`)
  - **Issue:** (1) JSDoc recommends `async`, yet line `126` executes `document.body.appendChild(container)` immediately without checking `document.body` / `DOMContentLoaded`, throwing a `TypeError` when placed in `<head>`. (2) On `375×812` mobile (`360px` innerWidth with scrollbar), `right: 20px` + `maxWidth: calc(100vw - 24px)` (`351px`) places the iframe panel at `x = -13px`, visibly clipping the left side of the widget (`widget_mobile.png`). (3) `window.__ZEROLEAK_WIDGET_LOADED__` blocks SPA re-mounts, and `iframe.src` (`101`) loads with no loading indicator (blank white box).
  - **Fix:** Defer DOM append until `DOMContentLoaded` if `!document.body`; on `<440px` viewports, constrain `left: 12px; right: 12px; width: auto; maxWidth: none` (or `calc(100vw - 40px)`); show a spinner/placeholder behind the iframe until `onload`.

- **G-38 · `PublicChatView` `fixed inset-0 z-50` Covers `SiteFooter` & `h-screen` Clips on Mobile (`P1`)**
  - **Where:** `web/src/components/PublicChatView.tsx:215,227,244-245`, `web/src/components/SiteFooter.tsx:16`
  - **Evidence:** Static + Playwright Desktop/Mobile (`public_chat_desktop.png`, `public_chat_mobile.png`)
  - **Issue:** On `/b/[slug]`, `PublicChatView` uses `fixed inset-0 z-50`, covering `SiteFooter` so visitors cannot reach `Pricing / Privacy / Terms`. Using `h-screen` (`100vh`) also clips behind mobile browser URL bars and virtual keyboards.
  - **Fix:** Hide `SiteFooter` on `/b/` (or render `PublicChatView` cleanly above `SiteFooter`) and use `h-dvh` (`100dvh`).

- **G-39 · `widget.js` Accessibility & Focus Management Failures (`P1`)**
  - **Where:** `web/public/widget.js:51-122`
  - **Evidence:** Static
  - **Issue:** Launcher button lacks initial `aria-expanded="false"`, `aria-controls`, and visible `:focus-visible` style, and keeps `"Chat & Book"` text while open; `frameWrap` lacks `role="dialog"` / `aria-label`; no `Escape` key handler closes the widget; opening doesn't move focus into the dialog and closing via `zeroleak:close` (`119-121`) does not restore focus to the launcher button.

- **G-40 · `PublicChatView` Composer Missing Label, Missing `role="alert"` & Disabled Slot Hint Gap (`P1`)**
  - **Where:** `web/src/components/PublicChatView.tsx:223-238,481-494,525-529,540-547`
  - **Evidence:** Static + Playwright (`unlabeledControls` on `/b/[slug]` & `/embed/[slug]`; `/b/does-not-exist` `h1Count: 0`)
  - **Issue:** Chat input (`540`) has no `aria-label`; error strip (`525`) lacks `role="alert"`; `/b/does-not-exist` error view has no `<h1>` and no Retry button; disabled slot buttons (`494`) show `"Enter a valid mobile number."` (`482`) for phone errors, but give **no inline message** when only the name field is empty.

- **G-41 · Narrow Viewport Crowding, OSM Map Attribution Overlap & Off-Screen Citation Drawer (`P1`)**
  - **Where:** `web/src/components/PublicChatView.tsx:256-296,400-505`, `web/src/components/chat/AttachmentCards.tsx:73-97`
  - **Evidence:** Playwright Mobile & Embed (`public_chat_mobile.png`, `embed_380x620.png`)
  - **Issue:** At `380×620` (`embed_380x620.png`) and `375×812` (`public_chat_mobile.png`): (1) Header subtitle `● Dental Clinic · Instant prices & booking` wraps awkwardly across two lines inside the 3-child `justify-between` flex row. (2) OpenStreetMap's embedded attribution text (`"Report a problem | © OpenStreetMap contributors ♥ Make a Donation..."`) covers almost the entire `h-36` map card. (3) Contact inputs + 3 slot buttons + composer consume >50% of the `620px` embed height. (4) Clicking `Verified from Rate Card (1)` opens `GROUNDED RATE-CARD PROOF` below the scroll fold without scrolling it into view (`embed_380x620.png`).

- **G-42 · `AttachmentCards`, `TypingIndicator`, `usePolling` & `Linkify` Defects (`P2`)**
  - **Where:** `web/src/components/chat/AttachmentCards.tsx:23-29,43,78,92`, `TypingIndicator.tsx:3,8`, `chatUtils.ts:4-27,31-35`, `usePolling.ts:13-21`, `Linkify.tsx:18`
  - **Evidence:** Static + Playwright
  - **Issue:** `"View"`, `title="Map"`, and `"Directions"` lack item/address context for screen readers; product `<img>` has no `onError` fallback; `TypingIndicator` `animate-bounce` lacks `motion-reduce:animate-none` and `aria-live="polite"`; `chatUtils.ts` emits `"Invalid Date"` on malformed ISO strings and `""` initials on punctuation; `usePolling` has no failure backoff; `Linkify` uses `break-all` instead of `break-words`.

- **G-43 · Polling Sync Gap & B2B Jargon in Customer Chat (`P2`)**
  - **Where:** `web/src/components/PublicChatView.tsx:123-140,400,410,557`
  - **Evidence:** Static + Playwright (`public_chat_mobile.png`, `embed_380x620.png`)
  - **Issue:** Polling omits `ownerNotified` and `contactPhone`; UI shows internal B2B jargon (`"Verified from Rate Card"`, `"GROUNDED RATE-CARD PROOF"`, `"Verified Rate-Card Assistant"`) to end customers instead of `"Verified from price list"`.

---

### 4.6 Founder Admin Console (`/admin/*` — 7 pages)

- **G-44 · Negative Currency Formatting Bug (`$-12.34`) & Locale Mixing (`P1`)**
  - **Where:** `web/src/components/admin.tsx:5-7` (used in `admin/page.tsx:40`, `tenants/page.tsx:54`, `tenants/[id]/page.tsx:103`)
  - **Evidence:** Static + Playwright Desktop/Mobile (`admin_tenant_detail_desktop.png`, `steps/42/output.txt`: `hasNegativeDollar: true`)
  - **Issue:** `usd(n)` returns `` `$${n.toFixed(digits)}` ``, rendering negative margins as **`$-12.34`** instead of `-$12.34` and omitting thousands separators, while `num()` formats counts in `en-IN` (`4,60,000`) right next to USD figures.
  - **Fix:** Use `Intl.NumberFormat("en-US", { style: "currency", currency: "USD", minimumFractionDigits: digits, maximumFractionDigits: digits })`.

- **G-45 · Tenant Detail Tier `<select>` Missing `growth` & `business` Options (`P1`)**
  - **Where:** `web/src/app/admin/tenants/[id]/page.tsx:119-123`
  - **Evidence:** Static + Playwright (`admin_tenant_detail_desktop.png`, `steps/42/output.txt`: `{"tag":"select","text":"starterpro","w":82,"h":34}`)
  - **Issue:** The tier dropdown hardcodes only `starter` and `pro`, missing `growth` and `business`. Viewing a `growth` tenant displays **`starter`** in the select box (`admin_tenant_detail_desktop.png`), and saving Plan & token cap without touching the dropdown silently downgrades the tenant to `starter`. Also lacks `trial_ends_at` editing despite `AdminPlanPatch` supporting it, lacks integer validation on `cap`, and lacks any success toast/banner.
  - **Fix:** Populate `<select>` from `PLANS` (`starter`, `growth`, `business`, plus legacy `pro` mapped cleanly) and add inline success/error feedback near the form.

- **G-46 · `BarChart` Unreadable Without Axes, Labels, Scale, or Keyboard/Touch Support (`P1`)**
  - **Where:** `web/src/components/admin.tsx:44-59`, `admin/page.tsx:45`, `admin/costs/page.tsx:37`
  - **Evidence:** Static + Playwright Desktop (`admin_overview_desktop.png`, `admin_costs_desktop.png`)
  - **Issue:** `BarChart` renders solid green rectangles (`preserveAspectRatio="none"` distorts `rx={0.4}`) with **zero X-axis dates, zero Y-axis values, zero gridlines, and `<title>` hover-only tooltips** (`admin_overview_desktop.png`). Touch users and screen-reader/keyboard users cannot read any data points on `/admin` Overview, and all-zero datasets render an empty `140px` box.
  - **Fix:** Add Y-axis min/max labels, X-axis start/end labels, interactive tap/focus tooltips, and an `sr-only` data table.

- **G-47 · `admin/layout.tsx` Redundant Health Fetches & Unrecoverable Forbidden/Error Shell (`P1`)**
  - **Where:** `web/src/app/admin/layout.tsx:25-35,51-83`
  - **Evidence:** Static + Playwright (`steps/42/output.txt`: `healthFetchesDuring3TabClicks: 5`)
  - **Issue:** Putting `pathname` in `useEffect` dependencies re-fetches `api.adminHealth()` on every tab navigation (and double-fetches on `/admin` and `/admin/health`). While `state` is `"checking"`, `"forbidden"`, or `"error"`, the interactive tab nav still renders, and `"forbidden"`/`"error"` provide no `Retry`, `Log in as admin`, or `Back to dashboard` links.
  - **Fix:** Probe admin session once on mount, hide tabs until `state === "ok"`, and add recovery actions on error/forbidden.

- **G-48 · `admin/health` Headline Stat Miscounts Providers as Failures & Overview Alert Math Omits Escalations (`P1`)**
  - **Where:** `web/src/app/admin/health/page.tsx:42-47`, `web/src/app/admin/page.tsx:30-31,52-59`
  - **Evidence:** Static + Playwright Desktop (`admin_overview_desktop.png`, `admin_health_desktop.png`)
  - **Issue:** On `/admin/health`, `"Failures by provider"` displays `Object.keys(h.failures_by_provider).length` (`2`) as the headline metric while `google: 5, openrouter: 2` totals `7` (`admin_health_desktop.png`), and `escalated_leads` is not formatted with `num()`. On `/admin` Overview, `alerts` (`30-31`) omits `health.escalated_leads` even though `"escalated leads"` is listed inside `"Needs attention (${alerts})"` (`58`), so the UI can display `Needs attention (0)` above `3 escalated leads` (`admin_overview_desktop.png` shows `10` = `7+1+1+1`, ignoring the `3` escalated leads listed right below).

- **G-49 · Tenant Detail Native `window.prompt`/`window.confirm`, Silent Validation Failure & Chat Viewer UX (`P2`)**
  - **Where:** `web/src/app/admin/tenants/[id]/page.tsx:47-69,71-75,80-87,97,144-171`
  - **Evidence:** Static
  - **Issue:** Initial load failure renders `<ErrorBox>` before `← All businesses` (`71-75`), stranding users; `suspend()` (`61-64`) uses `window.prompt` and silently aborts if `reason.trim().length < 3`; `impersonate()` (`66-69`) uses `window.confirm` and navigates without explaining how to exit; `View` chat button lacks `disabled`/`loading`, doesn't highlight the selected lead row, and opens the transcript below the entire leads table without scrolling into view; outbound bubbles lack `w-fit whitespace-pre-wrap break-words`, `draft` direction looks identical to `outbound`, and `Close` lacks `aria-label`; errors render out of viewport at line `97`.

- **G-50 · `/admin/costs` Stale Error, Race Condition & Unlabeled Period (`P2`)**
  - **Where:** `web/src/app/admin/costs/page.tsx:15-43`
  - **Evidence:** Static + Playwright Desktop (`admin_costs_desktop.png`)
  - **Issue:** Switching `group` never clears `error` and lacks cancellation; pill container (`23`) lacks `flex-wrap`; first column header uses lowercase raw `group` (`day`); `"No usage in this period."` never states what period is queried; `group === "tenant"` rows aren't linked to `/admin/tenants/[id]`.

- **G-51 · `/admin/login` Redirect Leak (`safeNext`) & Missing Owner Escape (`P2`)**
  - **Where:** `web/src/app/admin/login/page.tsx:13-18,58,78,103,110`
  - **Evidence:** Static
  - **Issue:** `safeNext` allows `?next=/dashboard` or `/onboarding` (sending a `tenant: null` founder admin into the vendor portal); no link to `/login` for misplaced business owners; `<Suspense fallback={null}>` flashes blank; password lacks visibility toggle.

- **G-52 · `/admin/tenants` & `/admin/audit` Missing Filters, Pagination & Mobile Table Overflow (`P2`)**
  - **Where:** `web/src/app/admin/tenants/page.tsx:28-59`, `web/src/app/admin/audit/page.tsx:16-36`, `web/src/lib/api.ts:823`
  - **Evidence:** Static + Playwright Mobile (`admin_tenants_mobile.png`, `admin_audit_mobile.png`)
  - **Issue:** `/admin/tenants` caps silently at 500 rows, lacks status/suspended filters, sorting, and clear-search, and forces horizontal table truncation on `375px` (`admin_tenants_mobile.png`). `/admin/audit` lacks filters/pagination, shows raw `r.action`, 8-char UUIDs instead of business names, and raw `JSON.stringify(r.details)` (`admin_audit_mobile.png`).

- **G-53 · Admin Accessibility & HTML Semantics (`P2`)**
  - **Where:** `web/src/components/admin.tsx:11-16,36,68`, `admin/layout.tsx:52-82`, `admin/tenants/[id]/page.tsx:139`, `admin/costs/page.tsx:25-32`
  - **Evidence:** Static
  - **Issue:** `Stat` (`admin.tsx:11-16`) places `<p>` directly inside `<div>` within `<dl>` (HTML5 invalid `<dl>` child); `Table` `<th>` lacks `scope="col"` and `tenants/[id]` passes `""` for the action header; nav links lack `aria-current="page"`; `"Checking access…"` lacks `role="status"`; `/admin/tenants`, `/admin/costs`, `/admin/audit` lack `<h2>` headings; cost group buttons lack `aria-pressed`; `Badge` lacks `whitespace-nowrap`.

- **G-54 · Raw Enums, Trailing Colon & Minor Admin Polish (`P3`)**
  - **Where:** `admin/tenants/page.tsx:48`, `admin/tenants/[id]/page.tsx:81,85,106-107,127,146`, `admin/page.tsx:38,40,66-70`, `admin/health/page.tsx:18-21,52`
  - **Evidence:** Static + Playwright (`admin_overview_desktop.png`, `admin_tenant_detail_desktop.png`)
  - **Issue:** Exposes raw `past_due`, `SLOT_PROPOSED`, `QUALIFYING`; `Suspended ...: {reason}` leaves trailing `": "` when reason is empty; `Costliest businesses` & `Health` list rows lack `truncate` + `gap-3` and empty state on `Costliest businesses`; `Last activity` `<span className="text-sm">` inside `text-2xl <dd>` misaligns baseline; Overview `"MRR (est.)"` / `"Margin"` omit period context; `admin/login/page.tsx:78` has missing `placeholder`.

---

## 5. Intentional v1 Scope Exclusions (Not Bugs)

Per `docs/SPEC.md` Section 4 and `web/src/lib/features.ts`, the following behaviors are **intentional v1 scope boundaries** and should NOT be treated as defects:
- **WhatsApp & Google Calendar `"Coming soon"` cards on Onboarding Step 4 & `/pricing`** when `NEXT_PUBLIC_WHATSAPP_ENABLED !== "1"` and `NEXT_PUBLIC_GCAL_ENABLED !== "1"` (`web/src/lib/features.ts:1-3`). *(Note: marketing copy contradicting these flags IS logged in `G-02`, and coupled flag gating IS logged in `G-21`.)*
- **Single Google Calendar per business** (no multi-staff / multi-doctor shift roster builder).
- **No Kanban CRM / drag-and-drop workflow builder / bulk broadcast campaigns** in `/dashboard`.
- **No native mobile app or WhatsApp voice/audio note UI**.
- **Read-only Founder Admin Console** (with plan/cap patching, suspend/reactivate, and impersonation support only—no full SaaS billing/CMS suite).

---

## 6. Prioritized Action Checklist

### Stream A — Immediate Launch Blockers (`P0`)
- [x] **G-01:** Populate `web/src/lib/site.ts` / env vars, remove `[Owner: ...]` JSX blocks in `/privacy` & `/terms`, fix `isDraft` check, and link `mailto:`.
- [x] **G-37:** Guard `document.body` in `web/public/widget.js` with `DOMContentLoaded`, fix mobile `frameWrap` horizontal bounds (`left: 12px; right: 12px; width: auto`), add iframe loader, and allow SPA re-mount.

### Stream B — High-Impact Functional, Copy & Mobile Fixes (`P1`)
- [x] **G-14, G-15, G-16, G-17, G-18, G-19, G-20:** Fix Onboarding `normalizeTier` GCal check, sync `planTier`/`billingRegion` on Step 3, adapt/lock Step 1 when authenticated + eliminate Step 1 flash, add `key={activeTenant.id}` to Step 2 panels, preserve `pinTouched` on `"Save profile"` + lazily create `LocationPicker` marker + add `isolate z-0`, and move `"Continue to Choose Plan →"` to Step 2 footer.
- [x] **G-02, G-03, G-04, G-05:** Align Hero/BookingCard/FeatureGrid copy with `COMING_SOON` flags & trial terms; fix `StatsBand` `prefers-reduced-motion` zero bug; hide mobile `StickyCta` near `FinalCta`/`SiteFooter`; fix `BookingCard` `aria-live` & `Hero` H1 spacing/delay.
- [x] **G-27, G-28, G-29, G-30:** Make Dashboard lead rows real `<button>`s + label textareas; replace `scrollIntoView` in `/chat` with inner container scroll + fix `100dvh` mobile height; debounce `loadHistory`; add mobile list/thread navigation on `/dashboard`.
- [x] **G-38, G-39, G-40, G-41:** Fix `PublicChatView` `fixed inset-0` footer coverage & `h-dvh`; add `widget.js` dialog/Escape/focus-return a11y; label public chat composer & add `role="alert"` + empty-name slot hint; clean up narrow embed header, OSM attribution crowding, and citation scroll-into-view.
- [x] **G-44, G-45, G-46, G-47, G-48:** Fix `usd()` negative formatting (`-$12.34`), add `growth`/`business` options to Admin Tenant Tier `<select>`, add axes/labels/a11y to `BarChart`, move Admin auth probe out of `[pathname]` effect with recovery actions, and fix `Failures by provider` count & Overview alert sum.
- [x] **XC-01, XC-02, XC-03, XC-05, G-09:** Lift `useSession` into shared context (stop `401` noise/flicker), add `not-found.tsx`/`error.tsx`/`loading.tsx`, raise mobile touch targets to `>=44px`, label remaining inputs, and hide `TopNav` on `/forgot-password` & `/reset-password`.

### Stream C — Pre-Pilot Polish & Consistency (`P2`–`P3`)
- [x] **XC-04, XC-06, XC-07, XC-08, XC-09:** Unify warm `#F6F3EE` / `#1B4332` / `#C25934` tokens across chat/widget/admin, format public & test chat slots in business timezone, fix WCAG AA contrast on muted copy, add `Retry` buttons on all fetch errors, and surface `/pricing` & mobile active business name in `TopNav`.
- [x] **G-06, G-07, G-10–G-13, G-21–G-26, G-31–G-36, G-42–G-43, G-49–G-54:** Address remaining `/pricing` width/toggle/CTA parity, auth form UX, onboarding validation/jargon, dashboard polling/appointments UX, `AttachmentCards` + `TypingIndicator` polish, and admin table filters/semantics.
