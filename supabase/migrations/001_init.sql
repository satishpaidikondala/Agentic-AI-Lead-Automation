-- Supabase / PostgreSQL schema for Prewise Agentic Lead Automation

CREATE TABLE IF NOT EXISTS leads (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    sources_seen JSONB NOT NULL DEFAULT '[]'::jsonb,
    email TEXT,
    phone TEXT,
    instagram_handle TEXT,
    external_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    contact JSONB NOT NULL,
    extracted_fields JSONB NOT NULL DEFAULT '{}'::jsonb,
    score JSONB,
    status TEXT NOT NULL,
    owner TEXT NOT NULL DEFAULT 'ai_agent',
    automated_messages_sent INTEGER NOT NULL DEFAULT 0,
    opted_out BOOLEAN NOT NULL DEFAULT FALSE,
    handover_reason TEXT,
    human_feedback_label TEXT,
    human_feedback_notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_contacted_at TIMESTAMPTZ,
    activity_history JSONB NOT NULL DEFAULT '[]'::jsonb
);

CREATE INDEX IF NOT EXISTS idx_leads_email ON leads (email) WHERE email IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_leads_phone ON leads (phone) WHERE phone IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_leads_ig_handle ON leads (instagram_handle) WHERE instagram_handle IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_leads_status ON leads (status);

CREATE TABLE IF NOT EXISTS processed_events (
    idempotency_key TEXT PRIMARY KEY,
    lead_id TEXT NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    result_summary JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id TEXT PRIMARY KEY,
    lead_id TEXT REFERENCES leads(id) ON DELETE SET NULL,
    idempotency_key TEXT NOT NULL,
    masked_input JSONB NOT NULL,
    model_name TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    model_output JSONB,
    decision TEXT NOT NULL,
    action_taken TEXT NOT NULL,
    latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    estimated_cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    guardrail_flags JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS error_queue (
    id TEXT PRIMARY KEY,
    stage TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    lead_id TEXT,
    error_type TEXT NOT NULL,
    error_message TEXT NOT NULL,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    attempts INTEGER NOT NULL DEFAULT 1,
    resolved BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
