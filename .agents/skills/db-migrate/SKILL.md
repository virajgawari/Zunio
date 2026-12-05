---
name: db-migrate
description: >-
  Use this skill to apply docs/SCHEMA.sql to Neon PostgreSQL, enable the pgvector
  extension, and verify that all 5 core tables and indexes exist.
---

# Database Migration Runbook (`db-migrate`)

## Prerequisites
- `.env` exists at repository root with `DATABASE_MIGRATION_URL` pointing to your Neon PostgreSQL database (`postgresql://...?sslmode=require`).
- Python environment has `psycopg[binary]` (or `asyncpg`) installed.

## Steps

1. **Inspect Schema First:**
   Confirm `docs/SCHEMA.sql` is the exact single source of truth before running migrations.
2. **Apply Migration via Python Runner:**
   ```powershell
   python backend/scripts/migrate.py --apply
   ```
3. **Verify Extensions, Tables & Indexes:**
   ```powershell
   python backend/scripts/migrate.py --verify
   ```
   Confirm the verification output reports:
   - Extensions: `vector`, `pgcrypto`
   - Tables (5): `tenants`, `knowledge_chunks`, `leads`, `messages`, `appointments`
   - HNSW Index: `idx_knowledge_chunks_embedding_hnsw`

## Fallback (If `psql` is installed)
```powershell
psql $env:DATABASE_MIGRATION_URL -f docs/SCHEMA.sql
```
