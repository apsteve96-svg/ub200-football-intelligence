-- UB200 Phase 4: durable cloud operations metadata.
-- All objects live in a dedicated schema; application data migrations follow separately.
CREATE SCHEMA IF NOT EXISTS ub200;

REVOKE ALL ON SCHEMA ub200 FROM PUBLIC;
DO $
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        EXECUTE 'REVOKE ALL ON SCHEMA ub200 FROM anon';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        EXECUTE 'REVOKE ALL ON SCHEMA ub200 FROM authenticated';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        EXECUTE 'GRANT USAGE ON SCHEMA ub200 TO service_role';
    END IF;
END;
$;

CREATE TABLE IF NOT EXISTS ub200.provider_health (
    provider_key text PRIMARY KEY,
    status text NOT NULL CHECK (status IN ('healthy','degraded','down','unknown')),
    last_checked_at timestamptz NOT NULL DEFAULT now(),
    last_success_at timestamptz,
    latency_ms integer CHECK (latency_ms IS NULL OR latency_ms >= 0),
    http_status integer CHECK (http_status IS NULL OR http_status BETWEEN 100 AND 599),
    error_code text,
    error_message text,
    consecutive_failures integer NOT NULL DEFAULT 0 CHECK (consecutive_failures >= 0),
    circuit_open_until timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ub200.job_runs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_key text NOT NULL,
    run_key text NOT NULL,
    status text NOT NULL CHECK (status IN ('queued','running','succeeded','failed','retrying','dead_letter')),
    attempt integer NOT NULL DEFAULT 0 CHECK (attempt >= 0),
    started_at timestamptz,
    finished_at timestamptz,
    heartbeat_at timestamptz,
    rows_read integer NOT NULL DEFAULT 0 CHECK (rows_read >= 0),
    rows_written integer NOT NULL DEFAULT 0 CHECK (rows_written >= 0),
    error_code text,
    error_message text,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (job_key, run_key)
);
CREATE INDEX IF NOT EXISTS job_runs_status_created_idx ON ub200.job_runs(status, created_at DESC);
CREATE INDEX IF NOT EXISTS job_runs_job_created_idx ON ub200.job_runs(job_key, created_at DESC);

CREATE TABLE IF NOT EXISTS ub200.dead_letter_jobs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_key text NOT NULL,
    run_key text NOT NULL,
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_code text,
    error_message text,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    first_failed_at timestamptz NOT NULL DEFAULT now(),
    last_failed_at timestamptz NOT NULL DEFAULT now(),
    resolved_at timestamptz,
    resolution_note text,
    UNIQUE (job_key, run_key)
);
CREATE INDEX IF NOT EXISTS dead_letter_unresolved_idx ON ub200.dead_letter_jobs(last_failed_at DESC) WHERE resolved_at IS NULL;

CREATE TABLE IF NOT EXISTS ub200.sync_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    entity_type text NOT NULL,
    entity_id text NOT NULL,
    operation text NOT NULL CHECK (operation IN ('upsert','delete')),
    payload jsonb,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (entity_type, entity_id, occurred_at)
);
CREATE INDEX IF NOT EXISTS sync_events_cursor_idx ON ub200.sync_events(occurred_at, id);
CREATE INDEX IF NOT EXISTS sync_events_entity_idx ON ub200.sync_events(entity_type, entity_id);


CREATE TABLE IF NOT EXISTS ub200.sync_devices (
    device_id text PRIMARY KEY,
    last_ack_event_id bigint NOT NULL DEFAULT 0 CHECK (last_ack_event_id >= 0),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    app_version text,
    platform text NOT NULL DEFAULT 'android',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS sync_devices_seen_idx ON ub200.sync_devices(last_seen_at DESC);

CREATE TABLE IF NOT EXISTS ub200.backup_runs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    backup_key text NOT NULL UNIQUE,
    status text NOT NULL CHECK (status IN ('started','succeeded','failed','restore_tested')),
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    artifact_uri text,
    checksum_sha256 text,
    size_bytes bigint CHECK (size_bytes IS NULL OR size_bytes >= 0),
    restore_verified_at timestamptz,
    error_message text
);
CREATE INDEX IF NOT EXISTS backup_runs_created_idx ON ub200.backup_runs(started_at DESC);

ALTER TABLE ub200.provider_health ENABLE ROW LEVEL SECURITY;
ALTER TABLE ub200.job_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE ub200.dead_letter_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE ub200.sync_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE ub200.backup_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE ub200.sync_devices ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON ALL TABLES IN SCHEMA ub200 FROM PUBLIC;
DO $
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        EXECUTE 'REVOKE ALL ON ALL TABLES IN SCHEMA ub200 FROM anon';
        EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA ub200 REVOKE ALL ON TABLES FROM anon';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        EXECUTE 'REVOKE ALL ON ALL TABLES IN SCHEMA ub200 FROM authenticated';
        EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA ub200 REVOKE ALL ON TABLES FROM authenticated';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA ub200 TO service_role';
        EXECUTE 'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA ub200 TO service_role';
        EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA ub200 GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO service_role';
        EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA ub200 GRANT USAGE, SELECT ON SEQUENCES TO service_role';
    END IF;
END;
$;
