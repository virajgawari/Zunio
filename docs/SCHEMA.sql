-- =============================================================================
-- Zero-Leakage Multi-Agent Lead & Booking SaaS
-- Single Source of Truth Schema (Neon PostgreSQL + pgvector)
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS vector;

-- -----------------------------------------------------------------------------
-- 1. ENUM Types
-- -----------------------------------------------------------------------------

DO $$ BEGIN
    CREATE TYPE lead_state AS ENUM (
        'NEW',
        'QUALIFYING',
        'SLOT_PROPOSED',
        'BOOKED',
        'COLD',
        'ESCALATED'
    );
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE plan_status AS ENUM (
        'trial',
        'active',
        'past_due',
        'cancelled',
        'expired'
    );
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE automation_mode AS ENUM (
        'draft',
        'autopilot'
    );
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE message_direction AS ENUM (
        'inbound',
        'outbound',
        'draft'
    );
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE appointment_status AS ENUM (
        'confirmed',
        'cancelled',
        'rescheduled'
    );
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

-- -----------------------------------------------------------------------------
-- 2. Table: tenants
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS tenants (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_name           TEXT NOT NULL,
    business_category       TEXT NOT NULL DEFAULT 'clinic',
    timezone                TEXT NOT NULL DEFAULT 'Asia/Kolkata',
    owner_name              TEXT NOT NULL,
    owner_email             TEXT NOT NULL UNIQUE,
    owner_whatsapp_phone    TEXT NOT NULL,

    -- Meta WhatsApp Cloud API (Embedded Signup v4)
    waba_id                 TEXT,
    whatsapp_phone_id       TEXT UNIQUE,
    whatsapp_display_phone  TEXT,
    whatsapp_access_token   TEXT, -- Encrypted at rest

    -- Google Calendar OAuth 2.0
    gcal_calendar_id        TEXT DEFAULT 'primary',
    gcal_access_token       TEXT, -- Encrypted at rest
    gcal_refresh_token      TEXT, -- Encrypted at rest
    gcal_token_expiry       TIMESTAMPTZ,

    -- Auth, Public Booking Slug & Guardrails (Phase 5)
    public_slug             TEXT UNIQUE,
    owner_password_hash     TEXT,
    role                    TEXT NOT NULL DEFAULT 'vendor' CHECK (role IN ('vendor', 'admin')),
    service_intake_rules    JSONB NOT NULL DEFAULT '[]'::jsonb,
    monthly_token_cap       INTEGER NOT NULL DEFAULT 500000,

    -- Per-service duration & parallel capacity (Task 7.5)
    -- service_catalog items: {"service_keyword": "Keratin", "duration_minutes": 180}
    service_catalog         JSONB NOT NULL DEFAULT '[]'::jsonb,
    capacity                INTEGER NOT NULL DEFAULT 1 CHECK (capacity BETWEEN 1 AND 50),

    -- Business Configuration
    working_hours           JSONB NOT NULL DEFAULT '{}'::jsonb,
    automation_mode         automation_mode NOT NULL DEFAULT 'draft',

    -- Billing (Razorpay India / Dodo Payments Global)
    billing_provider        TEXT CHECK (billing_provider IN ('razorpay', 'dodo')),
    billing_customer_id     TEXT,
    billing_subscription_id TEXT,
    plan_tier               TEXT NOT NULL DEFAULT 'starter',
    plan_status             plan_status NOT NULL DEFAULT 'trial',
    trial_ends_at           TIMESTAMPTZ,

    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Idempotent additive migrations for existing Neon databases (Phase 5)
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS public_slug TEXT UNIQUE;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS owner_password_hash TEXT;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS role TEXT NOT NULL DEFAULT 'vendor';
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS service_intake_rules JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS monthly_token_cap INTEGER NOT NULL DEFAULT 500000;
-- Task 7.5
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS service_catalog JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS capacity INTEGER NOT NULL DEFAULT 1;
-- Off-topic gate: consecutive chit-chat strikes before the AI goes silent (0 = gate off)
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS offtopic_limit INTEGER NOT NULL DEFAULT 3;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS addon_replies INTEGER NOT NULL DEFAULT 0;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS addon_month TEXT;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chk_tenants_capacity') THEN
        ALTER TABLE tenants
            ADD CONSTRAINT chk_tenants_capacity CHECK (capacity BETWEEN 1 AND 50);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_tenants_whatsapp_phone_id ON tenants (whatsapp_phone_id);
CREATE INDEX IF NOT EXISTS idx_tenants_plan_status ON tenants (plan_status);
CREATE UNIQUE INDEX IF NOT EXISTS idx_tenants_public_slug ON tenants (public_slug);

-- -----------------------------------------------------------------------------
-- 3. Table: knowledge_chunks (pgvector 768-dim)
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS knowledge_chunks (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    source_type     TEXT NOT NULL CHECK (source_type IN ('url', 'pdf', 'image', 'manual', 'owner_command')),
    source_label    TEXT NOT NULL,
    content         TEXT NOT NULL,
    metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,
    embedding       vector(768) NOT NULL,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_knowledge_chunks_tenant_active
    ON knowledge_chunks (tenant_id, is_active);

CREATE INDEX IF NOT EXISTS idx_knowledge_chunks_embedding_hnsw
    ON knowledge_chunks USING hnsw (embedding vector_cosine_ops);

-- -----------------------------------------------------------------------------
-- 4. Table: leads
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS leads (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id               UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    customer_phone          TEXT NOT NULL,
    customer_name           TEXT,
    preferred_language      TEXT NOT NULL DEFAULT 'en' CHECK (preferred_language IN ('en', 'hi', 'mr', 'hinglish')),
    state                   lead_state NOT NULL DEFAULT 'NEW',
    interested_service      TEXT,
    proposed_slots          JSONB NOT NULL DEFAULT '[]'::jsonb,
    chaser_step             SMALLINT NOT NULL DEFAULT 0 CHECK (chaser_step BETWEEN 0 AND 3),
    last_customer_msg_at    TIMESTAMPTZ,
    last_outbound_msg_at    TIMESTAMPTZ,
    last_chaser_at          TIMESTAMPTZ,
    escalation_reason       TEXT,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_leads_tenant_customer_phone UNIQUE (tenant_id, customer_phone)
);

-- Task 7.2: real customer mobile captured before booking (web-chat leads are keyed by visitor id)
ALTER TABLE leads ADD COLUMN IF NOT EXISTS contact_phone TEXT;
-- Off-topic gate: consecutive non-genuine (chit-chat/spam) messages
ALTER TABLE leads ADD COLUMN IF NOT EXISTS offtopic_count INTEGER NOT NULL DEFAULT 0;
-- Test Chat isolation: /chat owner preview leads are excluded from Inbox/Chaser/ROI
ALTER TABLE leads ADD COLUMN IF NOT EXISTS is_test BOOLEAN NOT NULL DEFAULT FALSE;

CREATE INDEX IF NOT EXISTS idx_leads_tenant_state ON leads (tenant_id, state);
CREATE INDEX IF NOT EXISTS idx_leads_chaser_scan ON leads (state, chaser_step, last_outbound_msg_at);

-- -----------------------------------------------------------------------------
-- 5. Table: messages
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS messages (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    lead_id             UUID NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    direction           message_direction NOT NULL,
    content             TEXT NOT NULL,
    agent_name          TEXT,
    whatsapp_msg_id     TEXT,
    cited_chunk_ids     UUID[] NOT NULL DEFAULT '{}',
    critic_verdict      TEXT CHECK (critic_verdict IN ('approved', 'rejected', 'skipped')),
    token_usage         JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_messages_tenant_whatsapp_id UNIQUE (tenant_id, whatsapp_msg_id)
);

CREATE INDEX IF NOT EXISTS idx_messages_tenant_lead_created
    ON messages (tenant_id, lead_id, created_at DESC);

-- -----------------------------------------------------------------------------
-- 6. Table: appointments
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS appointments (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    lead_id             UUID NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    gcal_event_id       TEXT,
    service_name        TEXT NOT NULL,
    quoted_price        NUMERIC(10, 2),
    currency            TEXT NOT NULL DEFAULT 'INR',
    start_time          TIMESTAMPTZ NOT NULL,
    end_time            TIMESTAMPTZ NOT NULL,
    status              appointment_status NOT NULL DEFAULT 'confirmed',
    notes               TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_appointments_time_order CHECK (end_time > start_time)
);

CREATE INDEX IF NOT EXISTS idx_appointments_tenant_start
    ON appointments (tenant_id, start_time DESC);
CREATE INDEX IF NOT EXISTS idx_appointments_tenant_lead
    ON appointments (tenant_id, lead_id);

-- Task 7.3: owner-entered walk-in bookings and blocked time live in the same table
-- so the slot finder excludes them. Such rows have no lead.
ALTER TABLE appointments ALTER COLUMN lead_id DROP NOT NULL;
ALTER TABLE appointments ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'booking';
ALTER TABLE appointments ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'ai';
ALTER TABLE appointments ADD COLUMN IF NOT EXISTS customer_name TEXT;
ALTER TABLE appointments ADD COLUMN IF NOT EXISTS customer_phone TEXT;

DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chk_appointments_kind') THEN
        ALTER TABLE appointments
            ADD CONSTRAINT chk_appointments_kind CHECK (kind IN ('booking', 'block'));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chk_appointments_source') THEN
        ALTER TABLE appointments
            ADD CONSTRAINT chk_appointments_source CHECK (source IN ('ai', 'manual'));
    END IF;
END $$;

-- Task 7.6: appointment reminders (day-before and 2h); stamped once sent.
ALTER TABLE appointments ADD COLUMN IF NOT EXISTS reminder_day_before_sent_at TIMESTAMPTZ;
ALTER TABLE appointments ADD COLUMN IF NOT EXISTS reminder_2h_sent_at TIMESTAMPTZ;
CREATE INDEX IF NOT EXISTS idx_appointments_reminder_scan
    ON appointments (status, start_time);

-- -----------------------------------------------------------------------------
-- 7. Admin console: usage log, audit log, suspension (Founder Admin Console)
-- -----------------------------------------------------------------------------

-- One row per paid / external call (LLM, embedding, ingestion, WhatsApp send, email).
CREATE TABLE IF NOT EXISTS usage_events (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID REFERENCES tenants(id) ON DELETE SET NULL,
    lead_id             UUID REFERENCES leads(id) ON DELETE SET NULL,
    agent_name          TEXT,
    kind                TEXT NOT NULL
                        CHECK (kind IN ('llm', 'embedding', 'ingestion', 'whatsapp_send', 'email')),
    provider            TEXT NOT NULL,
    model               TEXT,
    prompt_tokens       INTEGER NOT NULL DEFAULT 0,
    completion_tokens   INTEGER NOT NULL DEFAULT 0,
    units               INTEGER NOT NULL DEFAULT 1,
    cost_usd            NUMERIC(12, 6) NOT NULL DEFAULT 0,
    success             BOOLEAN NOT NULL DEFAULT TRUE,
    error               TEXT,
    latency_ms          INTEGER,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_usage_events_tenant_created
    ON usage_events (tenant_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_usage_events_kind_created
    ON usage_events (kind, created_at DESC);

-- Every admin action and every admin view of customer chats.
CREATE TABLE IF NOT EXISTS admin_audit_log (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    admin_email         TEXT NOT NULL,
    action              TEXT NOT NULL,
    tenant_id           UUID REFERENCES tenants(id) ON DELETE SET NULL,
    details             JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_admin_audit_created
    ON admin_audit_log (created_at DESC);

-- Suspension: stored inbound messages still arrive, but the AI does not reply.
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS is_suspended BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS suspended_reason TEXT;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS suspended_at TIMESTAMPTZ;

-- Owner reports: dedupe markers for the daily digest (9 PM local) and weekly ROI report (Mon 9 AM local).
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS last_digest_on DATE;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS last_roi_report_on DATE;

-- -----------------------------------------------------------------------------
-- 8. Business types, location, product cards, website crawl
-- -----------------------------------------------------------------------------

ALTER TABLE tenants ADD COLUMN IF NOT EXISTS business_type TEXT NOT NULL DEFAULT 'services';
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS booking_enabled BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS products_enabled BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS location_enabled BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS website_url TEXT;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS address TEXT;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS latitude DOUBLE PRECISION;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS longitude DOUBLE PRECISION;

DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_tenants_business_type') THEN
        ALTER TABLE tenants
            ADD CONSTRAINT ck_tenants_business_type
            CHECK (business_type IN ('services', 'ecommerce', 'restaurant', 'retail', 'other'));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_tenants_geo_pin') THEN
        ALTER TABLE tenants
            ADD CONSTRAINT ck_tenants_geo_pin CHECK (
                (latitude IS NULL AND longitude IS NULL)
                OR (latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180)
            );
    END IF;
END $$;

-- Cards (product / link / location) attached to a chat message.
ALTER TABLE messages ADD COLUMN IF NOT EXISTS attachments JSONB NOT NULL DEFAULT '[]'::jsonb;

-- Per-URL lookups when a crawled page is re-scanned or excluded.
CREATE INDEX IF NOT EXISTS idx_knowledge_chunks_tenant_url
    ON knowledge_chunks (tenant_id, (metadata->>'url')) WHERE is_active;

CREATE TABLE IF NOT EXISTS products (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    dedup_key       TEXT NOT NULL,
    name            TEXT NOT NULL,
    description     TEXT,
    price           NUMERIC(12, 2),
    currency        TEXT NOT NULL DEFAULT 'INR',
    url             TEXT,
    image_url       TEXT,
    sku             TEXT,
    source          TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('crawl', 'csv', 'manual')),
    source_url      TEXT,
    embedding       vector(768) NOT NULL,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_products_tenant_dedup UNIQUE (tenant_id, dedup_key)
);

CREATE INDEX IF NOT EXISTS idx_products_tenant_active ON products (tenant_id, is_active);
CREATE INDEX IF NOT EXISTS idx_products_embedding_hnsw
    ON products USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS crawl_jobs (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    root_url        TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'running'
                    CHECK (status IN ('running', 'done', 'failed', 'cancelled')),
    page_limit      INTEGER NOT NULL DEFAULT 10,
    pages_found     INTEGER NOT NULL DEFAULT 0,
    pages_done      INTEGER NOT NULL DEFAULT 0,
    pages_failed    INTEGER NOT NULL DEFAULT 0,
    sitemap_checked BOOLEAN NOT NULL DEFAULT FALSE,
    error           TEXT,
    started_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at     TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE crawl_jobs ADD COLUMN IF NOT EXISTS products_available INTEGER NOT NULL DEFAULT 0;
ALTER TABLE crawl_jobs ADD COLUMN IF NOT EXISTS products_planned INTEGER NOT NULL DEFAULT 0;
ALTER TABLE crawl_jobs ADD COLUMN IF NOT EXISTS pages_available INTEGER NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS idx_crawl_jobs_tenant_started ON crawl_jobs (tenant_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_crawl_jobs_status ON crawl_jobs (status);

CREATE TABLE IF NOT EXISTS crawl_pages (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    job_id          UUID NOT NULL REFERENCES crawl_jobs(id) ON DELETE CASCADE,
    url             TEXT NOT NULL,
    title           TEXT,
    depth           INTEGER NOT NULL DEFAULT 0,
    priority        INTEGER NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'queued'
                    CHECK (status IN ('queued', 'fetching', 'done', 'failed', 'skipped', 'excluded')),
    content_hash    TEXT,
    chunks_count    INTEGER NOT NULL DEFAULT 0,
    products_count  INTEGER NOT NULL DEFAULT 0,
    error           TEXT,
    claimed_at      TIMESTAMPTZ,
    fetched_at      TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_crawl_pages_tenant_url UNIQUE (tenant_id, url)
);

CREATE INDEX IF NOT EXISTS idx_crawl_pages_job_status ON crawl_pages (job_id, status);
CREATE INDEX IF NOT EXISTS idx_crawl_pages_tenant ON crawl_pages (tenant_id);

-- Fallback contact person & non-stopping chat when AI lacks context
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS escalation_contact_name TEXT;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS escalation_contact_phone TEXT;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS escalation_contact_email TEXT;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS continue_chat_on_no_context BOOLEAN NOT NULL DEFAULT TRUE;

-- -----------------------------------------------------------------------------
-- 9. Unified Clinic Booking: Token Queue Mode & Day Calendar Approvals
-- -----------------------------------------------------------------------------

DO $$ BEGIN
    ALTER TYPE appointment_status ADD VALUE IF NOT EXISTS 'pending_approval';
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

ALTER TABLE tenants ADD COLUMN IF NOT EXISTS booking_mode TEXT NOT NULL DEFAULT 'time_slots';
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS require_booking_approval BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS queue_sessions JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS avg_token_minutes INTEGER NOT NULL DEFAULT 10;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS queue_notify_ahead JSONB NOT NULL DEFAULT '[3, 1]'::jsonb;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS queue_paused BOOLEAN NOT NULL DEFAULT FALSE;

DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_tenants_booking_mode') THEN
        ALTER TABLE tenants
            ADD CONSTRAINT ck_tenants_booking_mode
            CHECK (booking_mode IN ('time_slots', 'token_queue'));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS queue_tokens (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id               UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    lead_id                 UUID REFERENCES leads(id) ON DELETE SET NULL,
    queue_date              DATE NOT NULL,
    session_key             TEXT NOT NULL DEFAULT 'default',
    token_number            INTEGER,
    status                  TEXT NOT NULL DEFAULT 'pending_approval'
                            CHECK (status IN ('pending_approval', 'waiting', 'called', 'served', 'skipped', 'cancelled')),
    source                  TEXT NOT NULL DEFAULT 'web'
                            CHECK (source IN ('whatsapp', 'web', 'walkin')),
    customer_name           TEXT NOT NULL,
    customer_phone          TEXT NOT NULL,
    notes                   TEXT,
    notified_approaching_at TIMESTAMPTZ,
    notified_next_at        TIMESTAMPTZ,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_queue_tokens_tenant_date_session
    ON queue_tokens (tenant_id, queue_date, session_key, status);

CREATE UNIQUE INDEX IF NOT EXISTS uq_queue_tokens_number
    ON queue_tokens (tenant_id, queue_date, session_key, token_number)
    WHERE token_number IS NOT NULL;

-- -----------------------------------------------------------------------------
-- 9. Staff Accounts (Receptionist / Admin)
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS staff_users (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    name            TEXT NOT NULL,
    email           TEXT NOT NULL UNIQUE,
    password_hash   TEXT,
    role            TEXT NOT NULL CHECK (role IN ('receptionist', 'admin')),
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    invited_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    accepted_at     TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_staff_users_tenant_role
    ON staff_users (tenant_id, role);

-- -----------------------------------------------------------------------------
-- 10. External Website Connections (OAuth 2.1 + PKCE & Booking Widget)
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS website_connections (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id               UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    site_name               TEXT NOT NULL,
    origin                  TEXT NOT NULL,
    publishable_key_prefix  TEXT NOT NULL,
    publishable_key_hash    TEXT NOT NULL UNIQUE,
    is_active               BOOLEAN NOT NULL DEFAULT TRUE,
    last_used_at            TIMESTAMPTZ,
    revoked_at              TIMESTAMPTZ,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_website_connections_tenant_active
    ON website_connections (tenant_id, is_active);

CREATE INDEX IF NOT EXISTS idx_website_connections_tenant_origin
    ON website_connections (tenant_id, origin);

CREATE TABLE IF NOT EXISTS oauth_auth_codes (
    code_hash       TEXT PRIMARY KEY,
    tenant_id       UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    site_name       TEXT NOT NULL,
    origin          TEXT NOT NULL,
    redirect_uri    TEXT NOT NULL,
    code_challenge  TEXT NOT NULL,
    expires_at      TIMESTAMPTZ NOT NULL,
    used_at         TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_oauth_auth_codes_tenant_exp
    ON oauth_auth_codes (tenant_id, expires_at);

ALTER TABLE appointments
    ADD COLUMN IF NOT EXISTS website_connection_id UUID REFERENCES website_connections(id) ON DELETE SET NULL;

ALTER TABLE queue_tokens
    ADD COLUMN IF NOT EXISTS website_connection_id UUID REFERENCES website_connections(id) ON DELETE SET NULL;
ALTER TABLE queue_tokens
    ADD COLUMN IF NOT EXISTS duration_minutes INTEGER;

-- -----------------------------------------------------------------------------
-- 11. Semantic Answer Cache (Tenant-Scoped pgvector L2 Cache)
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS semantic_answer_cache (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    language            TEXT NOT NULL,
    variant             TEXT NOT NULL DEFAULT '',
    chunk_fingerprint   TEXT NOT NULL,
    extracted_service   TEXT,
    normalized_query    TEXT NOT NULL,
    query_embedding     vector(768) NOT NULL,
    response_json       TEXT NOT NULL,
    hit_count           INTEGER NOT NULL DEFAULT 0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_hit_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at          TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_semantic_cache_lookup
    ON semantic_answer_cache (tenant_id, language, variant, chunk_fingerprint);

CREATE INDEX IF NOT EXISTS idx_semantic_cache_embedding_hnsw
    ON semantic_answer_cache
    USING hnsw (query_embedding vector_cosine_ops);
