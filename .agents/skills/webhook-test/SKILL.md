---
name: webhook-test
description: >-
  Use this skill to simulate Meta WhatsApp Cloud API, Razorpay Subscriptions, and
  Dodo Payments webhook payloads locally against the FastAPI server or via pytest.
---

# Webhook Local Testing Runbook (`webhook-test`)

## 1. Run Automated Webhook Test Suite (Preferred)
```powershell
pytest backend/tests/test_whatsapp_webhook.py backend/tests/test_billing.py -v
```

## 2. Simulate Meta WhatsApp Verification Challenge (`GET`)
```powershell
curl.exe "http://localhost:8000/api/webhooks/whatsapp?hub.mode=subscribe&hub.verify_token=your-webhook-verify-token&hub.challenge=123456"
```
Expected response: HTTP `200` with body `123456`.

## 3. Simulate Inbound WhatsApp Text Message (`POST`)
Generate a valid `X-Hub-Signature-256` HMAC-SHA256 header using `WHATSAPP_APP_SECRET` and POST a standard Meta `whatsapp_business_account` payload to `POST http://localhost:8000/api/webhooks/whatsapp`.

Verify:
- Duplicate `whatsapp_msg_id` returns `200 OK` without creating a second message row.
- Tenant with `plan_status = 'expired'` is ignored cleanly without calling Gemini.
- Customer asking for `"50% discount"` transitions lead to `ESCALATED` in PostgreSQL.
