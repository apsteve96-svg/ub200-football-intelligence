-- Preserve composite primary keys in the Android sync outbox.
-- A single match_id/team_id is not unique for markets, seasons or analyst forecasts.
CREATE OR REPLACE FUNCTION ub200.capture_sync_event()
RETURNS trigger
LANGUAGE plpgsql
AS $ub200$
DECLARE
    row_data jsonb;
    record_id text := '';
    column_value text;
    entity_name text;
    operation_name text;
    i integer;
BEGIN
    IF TG_OP = 'DELETE' THEN
        row_data := to_jsonb(OLD);
        operation_name := 'delete';
    ELSE
        row_data := to_jsonb(NEW);
        operation_name := 'upsert';
    END IF;
    entity_name := TG_ARGV[0];
    IF TG_NARGS < 2 THEN
        RAISE EXCEPTION 'sync event key columns missing for %.%', TG_TABLE_SCHEMA, TG_TABLE_NAME;
    END IF;
    FOR i IN 1..(TG_NARGS - 1) LOOP
        column_value := row_data ->> TG_ARGV[i];
        IF column_value IS NULL THEN
            RAISE EXCEPTION 'sync event key column % is null for %.%', TG_ARGV[i], TG_TABLE_SCHEMA, TG_TABLE_NAME;
        END IF;
        IF i > 1 THEN
            record_id := record_id || '|';
        END IF;
        record_id := record_id || length(column_value)::text || ':' || column_value;
    END LOOP;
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

DROP TRIGGER IF EXISTS ub200_sync_team_identity_aliases ON public.team_identity_aliases;
CREATE TRIGGER ub200_sync_team_identity_aliases AFTER INSERT OR UPDATE OR DELETE ON public.team_identity_aliases
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('team_identity_alias', 'provider', 'external_team_id');

DROP TRIGGER IF EXISTS ub200_sync_standings ON public.standings;
CREATE TRIGGER ub200_sync_standings AFTER INSERT OR UPDATE OR DELETE ON public.standings
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('standing', 'competition_id', 'season', 'team_id');

DROP TRIGGER IF EXISTS ub200_sync_evidence ON public.evidence;
CREATE TRIGGER ub200_sync_evidence AFTER INSERT OR UPDATE OR DELETE ON public.evidence
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('evidence', 'evidence_id', 'subject_id');

DROP TRIGGER IF EXISTS ub200_sync_market_snapshots ON public.market_snapshots;
CREATE TRIGGER ub200_sync_market_snapshots AFTER INSERT OR UPDATE OR DELETE ON public.market_snapshots
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('market_snapshot', 'match_id', 'captured_at', 'market', 'selection', 'line');

DROP TRIGGER IF EXISTS ub200_sync_market_quotes ON public.market_quote_snapshots;
CREATE TRIGGER ub200_sync_market_quotes AFTER INSERT OR UPDATE OR DELETE ON public.market_quote_snapshots
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('market_quote', 'match_id', 'captured_at', 'bookmaker', 'market', 'selection', 'line');

DROP TRIGGER IF EXISTS ub200_sync_advanced_stats ON public.advanced_stats;
CREATE TRIGGER ub200_sync_advanced_stats AFTER INSERT OR UPDATE OR DELETE ON public.advanced_stats
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('advanced_stats', 'match_id', 'provider');

DROP TRIGGER IF EXISTS ub200_sync_team_stat_snapshots ON public.team_stat_snapshots;
CREATE TRIGGER ub200_sync_team_stat_snapshots AFTER INSERT OR UPDATE OR DELETE ON public.team_stat_snapshots
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('team_stat_snapshot', 'team_id', 'as_of_utc', 'window_matches');

DROP TRIGGER IF EXISTS ub200_sync_model_predictions ON public.model_predictions;
CREATE TRIGGER ub200_sync_model_predictions AFTER INSERT OR UPDATE OR DELETE ON public.model_predictions
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('model_prediction', 'match_id', 'model_version');

DROP TRIGGER IF EXISTS ub200_sync_specialist_forecasts ON public.specialist_forecasts;
CREATE TRIGGER ub200_sync_specialist_forecasts AFTER INSERT OR UPDATE OR DELETE ON public.specialist_forecasts
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('specialist_forecast', 'match_id', 'model_version', 'analyst');

DROP TRIGGER IF EXISTS ub200_sync_market_probabilities ON public.market_probabilities;
CREATE TRIGGER ub200_sync_market_probabilities AFTER INSERT OR UPDATE OR DELETE ON public.market_probabilities
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('market_probability', 'match_id', 'model_version', 'market', 'selection');

DROP TRIGGER IF EXISTS ub200_sync_daily_selections ON public.daily_selections;
CREATE TRIGGER ub200_sync_daily_selections AFTER INSERT OR UPDATE OR DELETE ON public.daily_selections
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('daily_selection', 'selection_date', 'match_id', 'model_version', 'market', 'selection');

DROP TRIGGER IF EXISTS ub200_sync_selection_settlements ON public.selection_settlements;
CREATE TRIGGER ub200_sync_selection_settlements AFTER INSERT OR UPDATE OR DELETE ON public.selection_settlements
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('selection_settlement', 'selection_date', 'match_id', 'model_version', 'market', 'selection');

DROP TRIGGER IF EXISTS ub200_sync_news_articles ON public.news_articles;
CREATE TRIGGER ub200_sync_news_articles AFTER INSERT OR UPDATE OR DELETE ON public.news_articles
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('news_article', 'article_id');

DROP TRIGGER IF EXISTS ub200_sync_provider_payloads ON public.provider_payloads;
CREATE TRIGGER ub200_sync_provider_payloads AFTER INSERT OR UPDATE OR DELETE ON public.provider_payloads
FOR EACH ROW EXECUTE FUNCTION ub200.capture_sync_event('provider_payload', 'provider', 'resource_key');
