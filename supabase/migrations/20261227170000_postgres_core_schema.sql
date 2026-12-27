-- UB200 canonical relational schema for PostgreSQL.

-- Mirrors the SQLite production data model; apply only after reviewing the Phase 4 migration plan.

-- All tables remain in public for compatibility with existing repository SQL.

CREATE TABLE IF NOT EXISTS matches (
    match_id TEXT PRIMARY KEY,
    competition_id TEXT NOT NULL,
    home_team_id TEXT NOT NULL,
    away_team_id TEXT NOT NULL,
    kickoff TEXT NOT NULL,
    status TEXT NOT NULL,
    home_score INTEGER,
    away_score INTEGER,
    updated_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP::text)
);

CREATE INDEX IF NOT EXISTS idx_matches_competition_kickoff ON matches(competition_id, kickoff);

CREATE INDEX IF NOT EXISTS idx_matches_home_kickoff ON matches(home_team_id, kickoff);

CREATE INDEX IF NOT EXISTS idx_matches_away_kickoff ON matches(away_team_id, kickoff);

CREATE TABLE IF NOT EXISTS teams (
    team_id TEXT PRIMARY KEY,
    team_name TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP::text)
);

CREATE TABLE IF NOT EXISTS team_identity_aliases (
    provider TEXT NOT NULL,
    external_team_id TEXT NOT NULL,
    canonical_team_id TEXT NOT NULL,
    external_name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP::text),
    PRIMARY KEY (provider, external_team_id)
);

CREATE INDEX IF NOT EXISTS idx_team_identity_canonical ON team_identity_aliases(canonical_team_id);

CREATE TABLE IF NOT EXISTS standings (
    competition_id TEXT NOT NULL,
    season INTEGER NOT NULL,
    team_id TEXT NOT NULL,
    team_name TEXT NOT NULL,
    position INTEGER NOT NULL,
    played INTEGER NOT NULL,
    won INTEGER NOT NULL,
    draw INTEGER NOT NULL,
    lost INTEGER NOT NULL,
    goals_for INTEGER NOT NULL,
    goals_against INTEGER NOT NULL,
    points INTEGER NOT NULL,
    retrieved_at TEXT NOT NULL,
    PRIMARY KEY (competition_id, season, team_id)
);

CREATE TABLE IF NOT EXISTS evidence (
    evidence_id TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    evidence_type TEXT NOT NULL,
    status TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_url TEXT,
    published_at TEXT,
    retrieved_at TEXT NOT NULL,
    valid_from TEXT,
    confidence DOUBLE PRECISION,
    details_json TEXT NOT NULL,
    PRIMARY KEY (evidence_id, subject_id)
);

CREATE INDEX IF NOT EXISTS idx_evidence_subject_type ON evidence(subject_id, evidence_type, published_at);

CREATE TABLE IF NOT EXISTS source_observations (
    observation_id TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_url TEXT,
    published_at TEXT,
    retrieved_at TEXT NOT NULL,
    evidence_status TEXT,
    payload_sha256 TEXT NOT NULL,
    details_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_source_observations_entity
    ON source_observations(entity_type, entity_id, retrieved_at);

CREATE INDEX IF NOT EXISTS idx_source_observations_source
    ON source_observations(source_name, retrieved_at);

CREATE TABLE IF NOT EXISTS news_articles (
    article_id TEXT PRIMARY KEY,
    source_name TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT,
    source_url TEXT,
    published_at TEXT,
    retrieved_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_news_articles_published ON news_articles(published_at);

CREATE TABLE IF NOT EXISTS market_snapshots (
    match_id TEXT NOT NULL,
    provider_event_id TEXT,
    captured_at TEXT NOT NULL,
    market TEXT NOT NULL,
    selection TEXT NOT NULL,
    line DOUBLE PRECISION NOT NULL DEFAULT 0,
    best_odds DOUBLE PRECISION,
    average_odds DOUBLE PRECISION,
    fair_probability DOUBLE PRECISION,
    bookmaker_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (match_id, captured_at, market, selection, line)
);

CREATE INDEX IF NOT EXISTS idx_market_match_time ON market_snapshots(match_id, captured_at);

CREATE TABLE IF NOT EXISTS market_quote_snapshots (
    match_id TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    bookmaker TEXT NOT NULL,
    market TEXT NOT NULL,
    selection TEXT NOT NULL,
    line DOUBLE PRECISION NOT NULL DEFAULT 0,
    odds DOUBLE PRECISION NOT NULL,
    provider TEXT NOT NULL,
    PRIMARY KEY (match_id, captured_at, bookmaker, market, selection, line)
);

CREATE INDEX IF NOT EXISTS idx_market_quotes_match_time
    ON market_quote_snapshots(match_id, captured_at, market);

CREATE TABLE IF NOT EXISTS advanced_stats (
    match_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    provider_fixture_id TEXT,
    competition_id TEXT,
    kickoff TEXT,
    retrieved_at TEXT NOT NULL,
    stats_json TEXT NOT NULL,
    raw_json TEXT,
    PRIMARY KEY (match_id, provider)
);

CREATE TABLE IF NOT EXISTS team_stat_snapshots (
    team_id TEXT NOT NULL,
    team_name TEXT NOT NULL,
    competition_id TEXT NOT NULL,
    as_of_utc TEXT NOT NULL,
    window_matches INTEGER NOT NULL,
    stats_json TEXT NOT NULL,
    PRIMARY KEY (team_id, as_of_utc, window_matches)
);

CREATE INDEX IF NOT EXISTS idx_team_stat_time ON team_stat_snapshots(competition_id, as_of_utc);

CREATE TABLE IF NOT EXISTS provider_payloads (
    provider TEXT NOT NULL,
    resource_key TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY(provider, resource_key)
);

CREATE TABLE IF NOT EXISTS model_predictions (
    match_id TEXT NOT NULL,
    model_version TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    expected_home_goals DOUBLE PRECISION NOT NULL,
    expected_away_goals DOUBLE PRECISION NOT NULL,
    probabilities_json TEXT NOT NULL,
    PRIMARY KEY (match_id, model_version)
);

CREATE TABLE IF NOT EXISTS specialist_forecasts (
    match_id TEXT NOT NULL,
    model_version TEXT NOT NULL,
    analyst TEXT NOT NULL,
    issued_at TEXT NOT NULL,
    kickoff TEXT NOT NULL,
    home_probability DOUBLE PRECISION NOT NULL,
    draw_probability DOUBLE PRECISION NOT NULL,
    away_probability DOUBLE PRECISION NOT NULL,
    expected_home_goals DOUBLE PRECISION NOT NULL,
    expected_away_goals DOUBLE PRECISION NOT NULL,
    evidence_matches INTEGER NOT NULL,
    evidence_coverage DOUBLE PRECISION NOT NULL,
    explanation TEXT NOT NULL,
    outcome TEXT,
    settled_at TEXT,
    PRIMARY KEY (match_id, model_version, analyst)
);

CREATE INDEX IF NOT EXISTS idx_specialist_forecasts_kickoff
    ON specialist_forecasts(kickoff, outcome, analyst);

CREATE TABLE IF NOT EXISTS specialist_consensus_runs (
    run_id TEXT PRIMARY KEY,
    model_version TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    status TEXT NOT NULL,
    training_fixtures INTEGER NOT NULL,
    validation_fixtures INTEGER NOT NULL,
    weights_json TEXT NOT NULL,
    metrics_json TEXT NOT NULL,
    confidence DOUBLE PRECISION NOT NULL,
    activation_status TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_specialist_consensus_latest
    ON specialist_consensus_runs(model_version, generated_at);

CREATE TABLE IF NOT EXISTS market_probabilities (
    match_id TEXT NOT NULL,
    model_version TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    market TEXT NOT NULL,
    selection TEXT NOT NULL,
    probability DOUBLE PRECISION NOT NULL,
    fair_odds DOUBLE PRECISION,
    offered_odds DOUBLE PRECISION,
    expected_value DOUBLE PRECISION,
    PRIMARY KEY (match_id, model_version, market, selection)
);

CREATE INDEX IF NOT EXISTS idx_market_probabilities_match ON market_probabilities(match_id, generated_at);

CREATE TABLE IF NOT EXISTS daily_selections (
    selection_date TEXT NOT NULL,
    match_id TEXT NOT NULL,
    model_version TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    market TEXT NOT NULL,
    selection TEXT NOT NULL,
    probability DOUBLE PRECISION NOT NULL,
    fair_odds DOUBLE PRECISION,
    offered_odds DOUBLE PRECISION,
    expected_value DOUBLE PRECISION,
    status TEXT NOT NULL,
    PRIMARY KEY (selection_date, match_id, model_version, market, selection)
);

CREATE TABLE IF NOT EXISTS selection_settlements (
    selection_date TEXT NOT NULL,
    match_id TEXT NOT NULL,
    model_version TEXT NOT NULL,
    market TEXT NOT NULL,
    selection TEXT NOT NULL,
    outcome TEXT NOT NULL,
    home_score INTEGER NOT NULL,
    away_score INTEGER NOT NULL,
    settled_at TEXT NOT NULL,
    offered_odds DOUBLE PRECISION,
    profit_units DOUBLE PRECISION,
    PRIMARY KEY (selection_date, match_id, model_version, market, selection)
);

CREATE TABLE IF NOT EXISTS publication_log (
    publication_id TEXT PRIMARY KEY,
    channel_id TEXT NOT NULL,
    publication_date TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    message_id TEXT,
    published_at TEXT,
    last_error TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE(channel_id, publication_date, content_hash)
);

CREATE TABLE IF NOT EXISTS legacy_archive_records (
    dataset TEXT NOT NULL,
    record_id TEXT NOT NULL,
    source_key TEXT,
    payload_json TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    PRIMARY KEY(dataset, record_id)
);

-- Emit durable change events for the Android incremental-sync feed.
CREATE OR REPLACE FUNCTION ub200.capture_sync_event()
RETURNS trigger
LANGUAGE plpgsql
AS $ub200$
DECLARE
    row_data jsonb;
    record_id text;
    entity_name text;
    operation_name text;
BEGIN
    IF TG_OP = 'DELETE' THEN
        row_data := to_jsonb(OLD);
        operation_name := 'delete';
    ELSE
        row_data := to_jsonb(NEW);
        operation_name := 'upsert';
    END IF;
    entity_name := TG_ARGV[0];
    record_id := row_data ->> TG_ARGV[1];
    IF record_id IS NULL OR record_id = '' THEN
        RAISE EXCEPTION 'sync event primary key missing for %.%', TG_TABLE_SCHEMA, TG_TABLE_NAME;
    END IF;
    INSERT INTO ub200.sync_events(entity_type, entity_id, operation, payload)
    VALUES (
        entity_name,
        record_id,
        operation_name,
        CASE WHEN operation_name = 'delete' THEN NULL ELSE row_data END
    );
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$ub200$;

DROP TRIGGER IF EXISTS ub200_sync_matches ON public.matches;
CREATE TRIGGER ub200_sync_matches AFTER INSERT OR UPDATE OR DELETE ON public.matches
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('match', 'match_id');

DROP TRIGGER IF EXISTS ub200_sync_teams ON public.teams;
CREATE TRIGGER ub200_sync_teams AFTER INSERT OR UPDATE OR DELETE ON public.teams
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('team', 'team_id');

DROP TRIGGER IF EXISTS ub200_sync_standings ON public.standings;
CREATE TRIGGER ub200_sync_standings AFTER INSERT OR UPDATE OR DELETE ON public.standings
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('standing', 'team_id');

DROP TRIGGER IF EXISTS ub200_sync_market_probabilities ON public.market_probabilities;
CREATE TRIGGER ub200_sync_market_probabilities AFTER INSERT OR UPDATE OR DELETE ON public.market_probabilities
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('market_probability', 'match_id');

DROP TRIGGER IF EXISTS ub200_sync_daily_selections ON public.daily_selections;
CREATE TRIGGER ub200_sync_daily_selections AFTER INSERT OR UPDATE OR DELETE ON public.daily_selections
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('daily_selection', 'match_id');

DROP TRIGGER IF EXISTS ub200_sync_specialist_forecasts ON public.specialist_forecasts;
CREATE TRIGGER ub200_sync_specialist_forecasts AFTER INSERT OR UPDATE OR DELETE ON public.specialist_forecasts
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('specialist_forecast', 'match_id');


DROP TRIGGER IF EXISTS ub200_sync_market_snapshots ON public.market_snapshots;
CREATE TRIGGER ub200_sync_market_snapshots AFTER INSERT OR UPDATE OR DELETE ON public.market_snapshots
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('market_snapshot', 'match_id');

DROP TRIGGER IF EXISTS ub200_sync_market_quotes ON public.market_quote_snapshots;
CREATE TRIGGER ub200_sync_market_quotes AFTER INSERT OR UPDATE OR DELETE ON public.market_quote_snapshots
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('market_quote', 'match_id');

DROP TRIGGER IF EXISTS ub200_sync_advanced_stats ON public.advanced_stats;
CREATE TRIGGER ub200_sync_advanced_stats AFTER INSERT OR UPDATE OR DELETE ON public.advanced_stats
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('advanced_stats', 'match_id');

DROP TRIGGER IF EXISTS ub200_sync_model_predictions ON public.model_predictions;
CREATE TRIGGER ub200_sync_model_predictions AFTER INSERT OR UPDATE OR DELETE ON public.model_predictions
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('model_prediction', 'match_id');

DROP TRIGGER IF EXISTS ub200_sync_news_articles ON public.news_articles;
CREATE TRIGGER ub200_sync_news_articles AFTER INSERT OR UPDATE OR DELETE ON public.news_articles
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('news_article', 'article_id');

DROP TRIGGER IF EXISTS ub200_sync_evidence ON public.evidence;
CREATE TRIGGER ub200_sync_evidence AFTER INSERT OR UPDATE OR DELETE ON public.evidence
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('evidence', 'evidence_id');

-- Grant runtime table access only when the Supabase service role exists.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO service_role';
        EXECUTE 'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO service_role';
    END IF;
END;
$$;
