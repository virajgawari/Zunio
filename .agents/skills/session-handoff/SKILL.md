---
name: session-handoff
description: >-
  Use this skill when the user asks to create a handoff, wrap up a session, or
  when the conversation context is getting large (~100k-120k tokens / after
  completing 1-2 atomic tasks). Writes docs/HANDOFF.md and outputs a copy-paste
  continuation prompt for starting a fresh, low-token session.
---

# Session Handoff Runbook (`session-handoff`)

## When to Trigger
- The user says "handoff", "create handoff", or "wrap up session".
- After completing a major phase or 2-3 atomic tasks when context has grown large.

## Steps

1. **Sync `docs/TASKS.md`:**
   - Ensure every verified task is marked `[x]` and any in-progress task is clearly noted.
2. **Write / Overwrite `docs/HANDOFF.md`** with these exact concise sections (keep under 120 lines so the next session loads it cheaply):
   - **Last Updated & Session Summary:** 2-3 bullets on what was completed and verified.
   - **Current Task Pointer:** Exact next task ID from `docs/TASKS.md` (e.g., `Task 0.2`).
   - **Key Decisions Locked:** Any architectural decisions made in this session that are not obvious from code alone.
   - **Verification Status:** Exact commands run (`pytest`, `npm run typecheck`, migrations) and their pass/fail status.
   - **Known Blockers / Pending User Inputs:** E.g., missing API keys, Neon DB URL, Meta app credentials.
   - **Next Session Copy-Paste Prompt:** A short, self-contained prompt block the user can paste into a brand-new chat session.
3. **Output the Copy-Paste Prompt in Chat:**
   - Present the exact fenced prompt block directly in the final response so the user can clear/start a new session immediately.

## Rules
- Never dump raw file contents or long logs into `docs/HANDOFF.md` — link to files instead.
- Never include secrets, API keys, or `.env` values in `docs/HANDOFF.md`.
