"""Idempotent Neon PostgreSQL migration & schema verification runner.

Applies docs/SCHEMA.sql and verifies that required extensions, enum types,
tables, and the pgvector HNSW index exist.

Usage:
    python backend/scripts/migrate.py --apply
    python backend/scripts/migrate.py --verify
    python backend/scripts/migrate.py --apply --verify
    python backend/scripts/migrate.py --dry-run
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SCHEMA_PATH = REPO_ROOT / "docs" / "SCHEMA.sql"
DEFAULT_ENV_PATH = REPO_ROOT / ".env"

EXPECTED_EXTENSIONS: tuple[str, ...] = ("pgcrypto", "vector")
EXPECTED_ENUMS: tuple[str, ...] = (
    "lead_state",
    "plan_status",
    "automation_mode",
    "message_direction",
    "appointment_status",
)
EXPECTED_TABLES: tuple[str, ...] = (
    "tenants",
    "knowledge_chunks",
    "leads",
    "messages",
    "appointments",
    "products",
    "crawl_jobs",
    "crawl_pages",
    "staff_users",
)
EXPECTED_INDEXES: tuple[str, ...] = (
    "idx_knowledge_chunks_embedding_hnsw",
    "idx_knowledge_chunks_tenant_active",
    "idx_tenants_whatsapp_phone_id",
    "idx_tenants_plan_status",
    "idx_tenants_public_slug",
    "idx_leads_tenant_state",
    "idx_leads_chaser_scan",
    "idx_messages_tenant_lead_created",
    "idx_appointments_tenant_start",
    "idx_appointments_tenant_lead",
    "idx_knowledge_chunks_tenant_url",
    "idx_products_embedding_hnsw",
    "idx_crawl_pages_job_status",
)
# (table, column) pairs added after the initial schema.
EXPECTED_COLUMNS: tuple[tuple[str, str], ...] = (
    ("leads", "contact_phone"),
    ("leads", "offtopic_count"),
    ("leads", "is_test"),
    ("tenants", "offtopic_limit"),
    ("tenants", "addon_replies"),
    ("tenants", "addon_month"),
    ("appointments", "kind"),
    ("appointments", "source"),
    ("appointments", "customer_name"),
    ("appointments", "customer_phone"),
    ("tenants", "business_type"),
    ("tenants", "booking_enabled"),
    ("tenants", "products_enabled"),
    ("tenants", "location_enabled"),
    ("tenants", "website_url"),
    ("tenants", "address"),
    ("tenants", "latitude"),
    ("tenants", "longitude"),
    ("messages", "attachments"),
    ("crawl_jobs", "products_available"),
    ("crawl_jobs", "products_planned"),
    ("crawl_jobs", "pages_available"),
    ("tenants", "escalation_contact_name"),
    ("tenants", "escalation_contact_phone"),
    ("tenants", "escalation_contact_email"),
    ("tenants", "continue_chat_on_no_context"),
)


def _is_placeholder(url: str) -> bool:
    return not url or "ep-example.neon.tech" in url or "user:password@" in url


def resolve_database_url(env_path: Path = DEFAULT_ENV_PATH) -> str:
    """Load .env and return a psycopg-compatible PostgreSQL connection URL."""
    if env_path.exists():
        load_dotenv(env_path, override=False)

    url = os.getenv("DATABASE_MIGRATION_URL", "").strip()
    if _is_placeholder(url):
        raw_async_url = os.getenv("DATABASE_URL", "").strip()
        if not _is_placeholder(raw_async_url):
            url = raw_async_url.replace("postgresql+asyncpg://", "postgresql://", 1)
            url = url.replace("?ssl=require", "?sslmode=require")
            url = url.replace("&ssl=require", "&sslmode=require")

    if _is_placeholder(url):
        raise RuntimeError(
            "Neither DATABASE_MIGRATION_URL nor DATABASE_URL contains real Neon PostgreSQL "
            f"credentials. Update {env_path} with your Neon connection string."
        )

    return url


def load_schema_sql(schema_path: Path = DEFAULT_SCHEMA_PATH) -> str:
    """Read the canonical SQL schema file."""
    if not schema_path.exists():
        raise FileNotFoundError(f"Schema file not found: {schema_path}")
    sql = schema_path.read_text(encoding="utf-8").strip()
    if not sql:
        raise ValueError(f"Schema file is empty: {schema_path}")
    return sql


def apply_schema(database_url: str, schema_sql: str) -> None:
    """Execute docs/SCHEMA.sql against Neon PostgreSQL."""
    import psycopg

    print("[migrate] Connecting to PostgreSQL to apply schema...")
    with psycopg.connect(database_url, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(schema_sql)
    print("[migrate] Schema applied successfully.")


def verify_schema(database_url: str) -> bool:
    """Verify required extensions, enums, tables, and indexes exist."""
    import psycopg

    print("[verify] Connecting to PostgreSQL to verify schema...")
    with psycopg.connect(database_url, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT extname FROM pg_extension WHERE extname = ANY(%s);",
                (list(EXPECTED_EXTENSIONS),),
            )
            found_extensions = {row[0] for row in cur.fetchall()}

            cur.execute(
                """
                SELECT typname FROM pg_type
                WHERE typnamespace = 'public'::regnamespace
                  AND typname = ANY(%s);
                """,
                (list(EXPECTED_ENUMS),),
            )
            found_enums = {row[0] for row in cur.fetchall()}

            cur.execute(
                """
                SELECT tablename FROM pg_tables
                WHERE schemaname = 'public'
                  AND tablename = ANY(%s);
                """,
                (list(EXPECTED_TABLES),),
            )
            found_tables = {row[0] for row in cur.fetchall()}

            cur.execute(
                """
                SELECT indexname FROM pg_indexes
                WHERE schemaname = 'public'
                  AND indexname = ANY(%s);
                """,
                (list(EXPECTED_INDEXES),),
            )
            found_indexes = {row[0] for row in cur.fetchall()}

            cur.execute(
                """
                SELECT table_name, column_name FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = ANY(%s);
                """,
                (list({t for t, _ in EXPECTED_COLUMNS}),),
            )
            found_columns = {(row[0], row[1]) for row in cur.fetchall()}

    missing_columns = sorted(set(EXPECTED_COLUMNS) - found_columns)
    missing_extensions = sorted(set(EXPECTED_EXTENSIONS) - found_extensions)
    missing_enums = sorted(set(EXPECTED_ENUMS) - found_enums)
    missing_tables = sorted(set(EXPECTED_TABLES) - found_tables)
    missing_indexes = sorted(set(EXPECTED_INDEXES) - found_indexes)

    print(f"[verify] Extensions ({len(found_extensions)}/{len(EXPECTED_EXTENSIONS)}): {sorted(found_extensions)}")
    print(f"[verify] Enums      ({len(found_enums)}/{len(EXPECTED_ENUMS)}): {sorted(found_enums)}")
    print(f"[verify] Tables     ({len(found_tables)}/{len(EXPECTED_TABLES)}): {sorted(found_tables)}")
    print(f"[verify] Indexes    ({len(found_indexes)}/{len(EXPECTED_INDEXES)}): {sorted(found_indexes)}")

    ok = True
    if missing_extensions:
        print(f"[verify] MISSING extensions: {missing_extensions}", file=sys.stderr)
        ok = False
    if missing_enums:
        print(f"[verify] MISSING enums: {missing_enums}", file=sys.stderr)
        ok = False
    if missing_tables:
        print(f"[verify] MISSING tables: {missing_tables}", file=sys.stderr)
        ok = False
    if missing_indexes:
        print(f"[verify] MISSING indexes: {missing_indexes}", file=sys.stderr)
        ok = False
    if missing_columns:
        print(f"[verify] MISSING columns: {missing_columns}", file=sys.stderr)
        ok = False

    if ok:
        print("[verify] PASS: All extensions, enums, all expected tables, and HNSW index verified.")
    else:
        print("[verify] FAIL: Schema verification failed. Run with --apply --verify.", file=sys.stderr)
    return ok


def dry_run(schema_path: Path = DEFAULT_SCHEMA_PATH) -> bool:
    """Validate that docs/SCHEMA.sql contains all expected DDL objects without connecting."""
    sql = load_schema_sql(schema_path)
    missing: list[str] = []

    for ext in EXPECTED_EXTENSIONS:
        if f"CREATE EXTENSION IF NOT EXISTS {ext}" not in sql:
            missing.append(f"extension:{ext}")
    for enum_name in EXPECTED_ENUMS:
        if f"CREATE TYPE {enum_name} AS ENUM" not in sql:
            missing.append(f"enum:{enum_name}")
    for table in EXPECTED_TABLES:
        if f"CREATE TABLE IF NOT EXISTS {table}" not in sql:
            missing.append(f"table:{table}")
    for index in EXPECTED_INDEXES:
        if index not in sql:
            missing.append(f"index:{index}")
    for table, column in EXPECTED_COLUMNS:
        if column not in sql:
            missing.append(f"column:{table}.{column}")

    if missing:
        print(f"[dry-run] FAIL: Missing expected DDL objects in {schema_path}: {missing}", file=sys.stderr)
        return False

    print(
        f"[dry-run] PASS: {schema_path.name} validated "
        f"({len(EXPECTED_EXTENSIONS)} extensions, {len(EXPECTED_ENUMS)} enums, "
        f"{len(EXPECTED_TABLES)} tables, {len(EXPECTED_INDEXES)} indexes)."
    )
    return True


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Apply and verify docs/SCHEMA.sql against Neon PostgreSQL."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply docs/SCHEMA.sql to the target PostgreSQL database.",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify extensions, enums, tables, and indexes exist in PostgreSQL.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate docs/SCHEMA.sql locally without connecting to PostgreSQL.",
    )
    parser.add_argument(
        "--schema",
        type=Path,
        default=DEFAULT_SCHEMA_PATH,
        help="Path to SQL schema file (default: docs/SCHEMA.sql).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if args.dry_run:
        return 0 if dry_run(args.schema) else 1

    # Default to apply + verify if neither flag is explicitly set
    do_apply = args.apply or not args.verify
    do_verify = args.verify or not args.apply

    try:
        database_url = resolve_database_url()
        if do_apply:
            schema_sql = load_schema_sql(args.schema)
            apply_schema(database_url, schema_sql)
        if do_verify:
            if not verify_schema(database_url):
                return 1
    except Exception as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
