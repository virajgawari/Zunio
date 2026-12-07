"""Idempotently seed an unlimited founder test business account and save creds to .env.

Usage:
    python backend/scripts/seed_founder_test_account.py
"""

from __future__ import annotations

import json
import os
import re
import secrets
import sys
import uuid
from pathlib import Path

import psycopg
from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_PATH = REPO_ROOT / ".env"

sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.core.auth import hash_password  # noqa: E402
from app.services.billing import FOUNDER_UNLIMITED_SUBSCRIPTION_ID  # noqa: E402
from app.services.gcal import DEFAULT_WORKING_HOURS  # noqa: E402
from scripts.migrate import resolve_database_url  # noqa: E402


def _upsert(lines: list[str], key: str, value: str) -> list[str]:
    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
    new_line = f"{key}={value}"
    out, done = [], False
    for line in lines:
        if pattern.match(line):
            if not done:
                out.append(new_line)
                done = True
            continue
        out.append(line)
    if not done:
        out.append(new_line)
    return out


def main() -> int:
    if ENV_PATH.exists():
        load_dotenv(ENV_PATH, override=False)

    email = os.getenv("TEST_ACCOUNT_EMAIL", "").strip().lower() or "founder-test@zeroleak.in"
    password = os.getenv("TEST_ACCOUNT_PASSWORD", "").strip() or secrets.token_urlsafe(18)
    pw_hash = hash_password(password)
    slug = os.getenv("TEST_ACCOUNT_SLUG", "").strip() or "founder-test"
    db_url = resolve_database_url(ENV_PATH)

    working_hours_json = json.dumps(DEFAULT_WORKING_HOURS)

    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM tenants WHERE owner_email = %s", (email,))
            row = cur.fetchone()
            if row is not None:
                tenant_id = row[0]
                cur.execute(
                    """
                    UPDATE tenants
                    SET business_name = %s,
                        business_category = %s,
                        business_type = %s,
                        timezone = %s,
                        owner_name = %s,
                        owner_whatsapp_phone = %s,
                        public_slug = %s,
                        owner_password_hash = %s,
                        role = %s,
                        plan_tier = %s,
                        plan_status = 'active',
                        billing_subscription_id = %s,
                        monthly_token_cap = 0,
                        automation_mode = 'autopilot',
                        working_hours = %s::jsonb,
                        continue_chat_on_no_context = TRUE,
                        updated_at = NOW()
                    WHERE id = %s
                    """,
                    (
                        "Founder Test Business",
                        "clinic",
                        "services",
                        "Asia/Kolkata",
                        "Founder Test",
                        "+919999999999",
                        slug,
                        pw_hash,
                        "vendor",
                        "business",
                        FOUNDER_UNLIMITED_SUBSCRIPTION_ID,
                        working_hours_json,
                        tenant_id,
                    ),
                )
            else:
                tenant_id = uuid.uuid4()
                cur.execute(
                    """
                    INSERT INTO tenants (
                        id, business_name, business_category, business_type, timezone,
                        owner_name, owner_email, owner_whatsapp_phone, public_slug,
                        owner_password_hash, role, plan_tier, plan_status,
                        billing_subscription_id, monthly_token_cap, automation_mode,
                        working_hours, continue_chat_on_no_context
                    )
                    VALUES (
                        %s, %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s, %s, 'active',
                        %s, 0, 'autopilot',
                        %s::jsonb, TRUE
                    )
                    """,
                    (
                        tenant_id,
                        "Founder Test Business",
                        "clinic",
                        "services",
                        "Asia/Kolkata",
                        "Founder Test",
                        email,
                        "+919999999999",
                        slug,
                        pw_hash,
                        "vendor",
                        "business",
                        FOUNDER_UNLIMITED_SUBSCRIPTION_ID,
                        working_hours_json,
                    ),
                )
        conn.commit()

    lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    lines = _upsert(lines, "TEST_ACCOUNT_EMAIL", email)
    lines = _upsert(lines, "TEST_ACCOUNT_PASSWORD", password)
    lines = _upsert(lines, "TEST_ACCOUNT_TENANT_ID", str(tenant_id))
    lines = _upsert(lines, "TEST_ACCOUNT_SLUG", slug)
    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(
        f"Seeded unlimited founder test account: email={email} "
        f"slug={slug} tenant_id={tenant_id} (credentials saved to {ENV_PATH})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
