"""Scheduled production ingestion for the leagues available to football-data.org.

Collects the authenticated competition catalogue, rolling fixtures/results, RSS evidence,
structured provider enrichment, real bookmaker snapshots and conservative selections;
publication is attempted only after complete fixture ingestion and channel permission checks.
"""
from __future__ import annotations

import os
import sys
import hashlib
import html
import json
from dataclasses import asdict, replace
from datetime import date, timedelta, datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

from ub200_intelligence.backfill import backfill_walk_forward_predictions
from ub200_intelligence.engine import FootballAnalysisEngine
from ub200_intelligence.calibration import fit_temperature, temperature_scale
from ub200_intelligence.identity import audit_team_identities, normalize_team_name
from ub200_intelligence.markets import (
    calibrate_market_selections, derive_markets, enforce_market_readiness,
    model_shortlist, screen_value,
)
from ub200_intelligence.providers.football_data import (
    FREE_TIER_COMPETITIONS, FootballDataClient, ProviderError, StandingRow,
    free_tier_competition_codes,
)
from ub200_intelligence.domain import Match
from ub200_intelligence.providers.odds_api import TheOddsAPIClient
from ub200_intelligence.providers.free_sources import (
    ExternalProviderError, FootballDataIOClient, SportmonksClient,
)
from ub200_intelligence.providers.sportmonks_sync import sync_sportmonks
from ub200_intelligence.providers.context_data import sync_api_football_context
from ub200_intelligence.providers.rss_news import RSSNewsCollector
from ub200_intelligence.providers.public_collection import (
    DEFAULT_ARCHIVE_SEASONS, collect_open_datasets,
)
from ub200_intelligence.storage import SQLiteStore
from ub200_intelligence.postgres_store import open_store
from ub200_intelligence.operations import (
    provider_circuit_open, record_provider_health, tracked_job,
)
from ub200_intelligence.settlement import report_by_market, settle_pending
from ub200_intelligence.publishing.telegram import TelegramPublisher


COMPETITIONS = tuple(
    item.strip().upper()
    for item in os.getenv("UB200_COMPETITIONS", ",".join(FREE_TIER_COMPETITIONS)).split(",")
    if item.strip()
)



def can_analyze_available_fixtures(succeeded_competitions: int) -> bool:
    """Allow analysis from successful live or cache-backed fixture collections."""
    return succeeded_competitions > 0


def is_fixture_collection_complete(
    failed_competitions: list[str], succeeded_competitions: int, total_competitions: int,
) -> bool:
    """Assess fixture completeness independently of optional catalogue discovery."""
    return not failed_competitions and succeeded_competitions == total_competitions


def publication_is_disabled() -> bool:
    """Honor an explicit dry-run guard across every configured publisher."""
    return os.getenv("UB200_DISABLE_PUBLICATION", "false").strip().lower() in {
        "1", "true", "yes", "on",
    }


def publish_daily_selection(
    store: SQLiteStore,
    selection_date: str,
    candidates: list[tuple[str, object]],
    match_labels: dict[str, str],
) -> None:
    if publication_is_disabled():
        print("PUBLICATION — bloquée par UB200_DISABLE_PUBLICATION.")
        return
    if not candidates:
        print(f"PUBLICATION — aucune sélection qualifiée pour {selection_date}")
        return
    config = json.loads(Path("config/ub200.json").read_text(encoding="utf-8"))
    publishing = config.get("publishing") or {}
    if not publishing.get("enabled") or int(publishing.get("max_posts_per_day", 0)) < 1:
        print("PUBLICATION — désactivée par la configuration")
        return
    channel_id = str(config["telegram"]["channel_id"])
    picks = sorted(
        candidates,
        key=lambda pair: (
            pair[1].expected_value is not None,
            pair[1].expected_value or 0.0,
            pair[1].probability,
        ),
        reverse=True,
    )[:5]
    lines = [f"<b>UB200 NATION — SÉLECTIONS DU {html.escape(selection_date)}</b>", ""]
    for index, (match_id, selection) in enumerate(picks, start=1):
        fixture = html.escape(match_labels.get(match_id, match_id))
        lines.extend([
            f"<b>{index}. {fixture}</b>",
            f"Marché : {html.escape(selection.market)}",
            f"Choix : <b>{html.escape(selection.selection)}</b>",
            f"Probabilité du modèle : {selection.probability:.1%}",
            f"Cote juste théorique : {selection.fair_odds:.2f}",
            (
                f"Cote bookmaker observée : {selection.offered_odds:.2f} | "
                f"EV modèle : {selection.expected_value:+.1%}"
                if selection.offered_odds is not None and selection.expected_value is not None
                else "Cote bookmaker : non disponible — sélection modèle uniquement"
            ),
            "",
        ])
    lines.append("<i>Estimations statistiques, sans garantie de résultat. Jouez de façon responsable.</i>")
    affiliate_url = str((config.get("affiliate") or {}).get("registration_url") or "").strip()
    if affiliate_url:
        lines.extend(["", f'<a href="{html.escape(affiliate_url, quote=True)}">Offre partenaire UB200</a>'])
    message = "\n".join(lines)
    content_hash = hashlib.sha256(message.encode("utf-8")).hexdigest()
    publication_id = f"telegram:{selection_date}:{content_hash[:24]}"
    if not store.begin_publication(publication_id, channel_id, selection_date, content_hash):
        print(f"PUBLICATION — déjà envoyée ou en cours pour {selection_date}; aucun doublon")
        return
    result = TelegramPublisher().publish(channel_id, message)
    if result.status == "sent":
        store.finish_publication(
            publication_id, status="sent", message_id=result.message_id, error=None,
        )
        print(
            f"PUBLICATION — Telegram confirmée pour {selection_date}; "
            f"message_id={result.message_id}; secret={result.credential_name}"
        )
        return
    if result.status == "failed":
        store.finish_publication(
            publication_id, status="failed", message_id=None, error=result.error,
        )
        print(
            f"PUBLICATION — Telegram refusé : {result.error}; "
            "aucun relais externe n'est configuré."
        )
        return
    # An ambiguous Telegram timeout is never replayed through another network:
    # the original message may already have been accepted.
    store.finish_publication(
        publication_id, status="unknown", message_id=None, error=result.error,
    )
    print(
        "PUBLICATION — résultat Telegram incertain; aucune seconde tentative "
        "automatique afin d’éviter une double publication."
    )


def database_label() -> str:
    """Describe the configured store without ever printing a database URL or secret."""
    if os.getenv("UB200_DATABASE_URL", "").strip():
        return "PostgreSQL (connexion configurée)"
    return os.getenv("UB200_DB_PATH", "data/ub200_intelligence.db")


@tracked_job("production_cycle", max_attempts=2)
def main() -> int:
    global COMPETITIONS
    history_days = max(30, min(int(os.getenv("UB200_HISTORY_DAYS", "365")), 730))
    future_days = max(1, min(int(os.getenv("UB200_FUTURE_DAYS", "14")), 60))
    today = datetime.now(ZoneInfo("Africa/Porto-Novo")).date()
    date_from = today - timedelta(days=history_days)
    date_to = today + timedelta(days=future_days)
    store = open_store()
    client = None
    if provider_circuit_open(store, "football-data.org"):
        print("PROVIDER CIRCUIT OPEN — football-data.org suspendu ; autres sources conservées.")
    elif os.getenv("FOOTBALL_DATA_API_KEY", "").strip():
        try:
            client = FootballDataClient(min_interval_seconds=9.0)
        except ProviderError as exc:
            print(f"FOOTBALL-DATA.ORG — client indisponible : {exc}")
    else:
        print("FOOTBALL-DATA.ORG — clé absente ; utilisation du cache et des sources complémentaires.")
    succeeded = 0
    collected_competitions: list[str] = []
    failed: list[str] = []
    rate_limited = False
    catalogue_ok = True
    cached_catalogue = store.get_provider_payload("football-data.org", "account-competitions", max_age_hours=20.0)
    try:
        if client is None:
            raise ProviderError("client indisponible ou circuit ouvert")
        if cached_catalogue and isinstance(cached_catalogue.get("data"), list):
            catalogue = cached_catalogue["data"]
            catalogue_source = "cache"
        else:
            catalogue = client.get_competitions()
            store.upsert_provider_payload(
                "football-data.org", "account-competitions", {"data": catalogue},
                datetime.now(timezone.utc).isoformat(),
            )
            catalogue_source = "API"
        discovered = free_tier_competition_codes(catalogue)
        if not discovered:
            raise ProviderError(
                "aucune des douze compétitions du forfait gratuit n'est visible dans le catalogue authentifié"
            )
        COMPETITIONS = discovered
        catalogue_labels = [
            f"{item.get('code')} ({item.get('name') or 'nom non fourni'})"
            for item in catalogue
            if str(item.get("code") or "").strip().upper() in set(FREE_TIER_COMPETITIONS)
        ]
        extra_codes = sorted({
            str(item.get("code") or "").strip().upper()
            for item in catalogue
            if str(item.get("code") or "").strip().upper()
            and str(item.get("code") or "").strip().upper() not in set(FREE_TIER_COMPETITIONS)
        })
        missing_codes = [
            code for code in FREE_TIER_COMPETITIONS if code not in set(COMPETITIONS)
        ]
        print(
            f"COMPÉTITIONS — {len(COMPETITIONS)}/12 du forfait gratuit réellement visibles "
            f"via football-data.org ({catalogue_source}) : {', '.join(catalogue_labels)}"
        )
        if missing_codes:
            print(f"COMPÉTITIONS NON EXPOSÉES PAR LE COMPTE — {', '.join(missing_codes)}")
        if extra_codes:
            print(f"COMPÉTITIONS HORS FORFAIT GRATUIT IGNORÉES — {', '.join(extra_codes)}")
    except ProviderError as exc:
        catalogue_ok = False
        # Catalogue discovery is optional; do not mark fixture ingestion failed.
        print(f"ÉCHEC — découverte des compétitions football-data.org : {exc}")
        print(
            "MODE MULTI-SOURCES — catalogue indisponible ; conservation des compétitions "
            f"configurées ({', '.join(COMPETITIONS)}) et poursuite des autres collecteurs."
        )

    print(f"UB200 production ingestion — {datetime.now(timezone.utc).isoformat()}")
    print(f"Base : {database_label()}")
    print(f"Fenêtre : {date_from} → {date_to}")

    for competition in COMPETITIONS:
        match_cache_key = f"matches:{competition}:{date_from.isoformat()}:{date_to.isoformat()}"
        cached_matches = store.get_provider_payload(
            "football-data.org", match_cache_key, max_age_hours=5.5
        )
        try:
            if cached_matches and isinstance(cached_matches.get("data"), list):
                matches = [
                    Match(
                        match_id=row["match_id"],
                        competition_id=row["competition_id"],
                        home_team_id=row["home_team_id"],
                        away_team_id=row["away_team_id"],
                        kickoff=datetime.fromisoformat(row["kickoff"]),
                        status=row["status"],
                        home_score=row.get("home_score"),
                        away_score=row.get("away_score"),
                        home_team_name=row.get("home_team_name"),
                        away_team_name=row.get("away_team_name"),
                    )
                    for row in cached_matches["data"]
                ]
                source = "cache"
            else:
                if client is None:
                    raise ProviderError("source primaire indisponible et aucun cache récent pour cette compétition")
                matches = client.get_matches(
                    competition, date_from=date_from, date_to=date_to
                )
                store.upsert_provider_payload(
                    "football-data.org", match_cache_key,
                    {"data": [
                        {
                            "match_id": item.match_id,
                            "competition_id": item.competition_id,
                            "home_team_id": item.home_team_id,
                            "away_team_id": item.away_team_id,
                            "kickoff": item.kickoff.isoformat(),
                            "status": item.status,
                            "home_score": item.home_score,
                            "away_score": item.away_score,
                            "home_team_name": item.home_team_name,
                            "away_team_name": item.away_team_name,
                        }
                        for item in matches
                    ]},
                    datetime.now(timezone.utc).isoformat(),
                )
                source = "API"
            stored = store.upsert_matches(matches)
            succeeded += 1
            collected_competitions.append(competition)
            print(
                f"OK — {competition}: {len(matches)} matchs reçus, "
                f"{stored} enregistrés (source={source})"
            )
        except (ProviderError, ValueError) as exc:
            failed.append(competition)
            print(f"ÉCHEC — {competition}: {exc}")
            if "rate limit reached" in str(exc).lower():
                rate_limited = True
                print("PAUSE COLLECTE — limite fournisseur atteinte ; arrêt des appels pour protéger le quota.")
                break

    standings_total = 0
    for competition in COMPETITIONS:
        standings_key = f"standings:{competition}"
        cached_standings = store.get_provider_payload(
            "football-data.org", standings_key, max_age_hours=20.0
        )
        if cached_standings is not None:
            standing_rows = [
                StandingRow(**row) for row in (cached_standings.get("data") or [])
            ]
            source = "cache"
        else:
            try:
                if client is None:
                    raise ProviderError("source primaire indisponible et aucun classement récent en cache")
                standing_rows = client.get_standings(competition)
                store.upsert_provider_payload(
                    "football-data.org", standings_key,
                    {"data": [asdict(row) for row in standing_rows]},
                    datetime.now(timezone.utc).isoformat(),
                )
                source = "API"
            except ProviderError as exc:
                standing_rows = []
                store.upsert_provider_payload(
                    "football-data.org", standings_key,
                    {"status": "unavailable", "data": []},
                    datetime.now(timezone.utc).isoformat(),
                )
                source = "indisponible"
                print(f"CLASSEMENT — {competition}: non disponible ({exc})")
        saved_standings = store.upsert_standings(standing_rows)
        standings_total += saved_standings
        print(
            f"CLASSEMENT — {competition}: {len(standing_rows)} lignes "
            f"({saved_standings} enregistrées; source={source})"
        )
    print(f"CLASSEMENTS — {standings_total} lignes au total")

    if os.getenv("UB200_ENABLE_PUBLIC_DATASETS", "true").strip().lower() in {"1", "true", "yes", "on"}:
        seasons = tuple(
            item.strip() for item in os.getenv(
                "UB200_PUBLIC_SEASONS",
                os.getenv("UB200_PUBLIC_SEASON", ",".join(DEFAULT_ARCHIVE_SEASONS)),
            ).split(",") if item.strip()
        )
        try:
            report = collect_open_datasets(store, seasons=seasons)
            print("COLLECTEURS PUBLICS — " + json.dumps(report, ensure_ascii=False, sort_keys=True))
        except Exception as exc:
            print(f"COLLECTEURS PUBLICS — orchestration indisponible: {type(exc).__name__}: {exc}")
    else:
        print("COLLECTEURS PUBLICS — désactivés par UB200_ENABLE_PUBLIC_DATASETS")

    # Independent, no-key score source. It has a narrow German-league scope;
    # each league is cached daily and failures never block canonical ingestion.
    if os.getenv("UB200_ENABLE_OPENLIGADB", "true").strip().lower() in {"1", "true", "yes", "on"}:
        try:
            from ub200_intelligence.providers.openligadb import collect_openligadb
            league_codes = tuple(
                value.strip().lower() for value in
                os.getenv("UB200_OPENLIGADB_LEAGUES", "bl1,bl2,bl3").split(",")
                if value.strip()
            )
            openligadb = collect_openligadb(store, leagues=league_codes, cache_hours=24.0)
            print("OPENLIGADB — " + json.dumps(openligadb, ensure_ascii=False, sort_keys=True))
        except Exception as exc:
            print(f"OPENLIGADB — source complémentaire indisponible : {type(exc).__name__}: {str(exc)[:180]}")
    else:
        print("OPENLIGADB — désactivé par UB200_ENABLE_OPENLIGADB")

    collector = RSSNewsCollector(store=store, cache_hours=72.0)
    articles, feed_health = collector.collect_with_report()
    news_saved = store.upsert_news_articles(articles)
    feed_ok = sum(item["status"] in {"updated", "unchanged"} for item in feed_health)
    feed_failed = sum(item["status"] == "failed" for item in feed_health)
    feed_empty = sum(item["status"] == "empty" for item in feed_health)
    print(
        f"RSS SANTÉ — flux={len(feed_health)} ; OK/inchangés={feed_ok} ; "
        f"vides={feed_empty} ; échecs={feed_failed}"
    )
    for item in feed_health:
        if item["status"] == "failed":
            print(
                f"RSS FLUX — {item['source']}: ÉCHEC "
                f"(HTTP={item['http_status']}, erreur={item['error']})"
            )
    team_name_map = store.list_teams()
    identity_collisions = audit_team_identities(team_name_map.items())
    ambiguous_team_names = {item.normalized_name for item in identity_collisions}
    if identity_collisions:
        print(
            "IDENTITÉS — collisions d'identifiants détectées : "
            + "; ".join(
                f"{item.normalized_name} => {','.join(item.team_ids)}"
                for item in identity_collisions
            )
        )
    evidence = collector.to_evidence(articles, team_names=team_name_map)
    evidence_count = store.upsert_evidence(evidence)
    print(f"RSS — {len(articles)} articles collectés, {news_saved} archivés, {evidence_count} éléments associés à des équipes")

    # football-data.io is an independent optional corroboration feed. Its payload is
    # archived with provenance; it never replaces canonical IDs or blocks other sources.
    if os.getenv("FOOTBALLDATA_IO_API", "").strip():
        try:
            football_data_io = FootballDataIOClient()
            supplemental = football_data_io.fixtures_upcoming(
                date_from=today.isoformat(), date_to=date_to.isoformat(), limit=100,
            )
            store.upsert_provider_payload(
                "footballdata.io",
                f"fixtures-upcoming:{today.isoformat()}:{date_to.isoformat()}",
                {"data": supplemental.data, "endpoint": supplemental.endpoint,
                 "quota_remaining": supplemental.quota_remaining},
                supplemental.retrieved_at,
            )
            payload = supplemental.data
            rows = payload.get("data", payload.get("fixtures", [])) if isinstance(payload, dict) else payload
            count = len(rows) if isinstance(rows, list) else 0
            print(
                f"FOOTBALLDATA.IO — {count} rencontres complémentaires archivées "
                f"(corroboration uniquement; quota restant={supplemental.quota_remaining or 'non communiqué'})."
            )
        except ExternalProviderError as exc:
            print(f"FOOTBALLDATA.IO — source complémentaire indisponible : {exc}")
        except Exception as exc:
            print(f"FOOTBALLDATA.IO — erreur isolée : {type(exc).__name__}")
    else:
        print("FOOTBALLDATA.IO — clé absente; autres sources inchangées.")

    # Existing paid/free-tier providers remain optional complementary enrichers.
    # No API key is required for the OpenFootball/RSS collectors above.
    if os.getenv("API_FOOTBALL_KEY", "").strip():
        try:
            from ub200_intelligence.providers.api_football import APIFootballClient
            from ub200_intelligence.providers.api_football_daily import sync_api_football_matchday

            api_football = sync_api_football_matchday(
                store, APIFootballClient(), COMPETITIONS,
                now=datetime.now(timezone.utc),
            )
            print(
                f"API-FOOTBALL — fixtures API={api_football['fixtures_api']} ; "
                f"rapprochées={api_football['fixtures_api_matched']} ; "
                f"cotes sauvegardées={api_football['odds_saved']} ; "
                f"indisponibilités sauvegardées={api_football['injury_saved']} ; "
                f"cache fixtures/cotes/blessures="
                f"{api_football['fixtures_cached']}/{api_football['odds_cached']}/"
                f"{api_football['injury_cached']} ; quota restant={api_football['requests_remaining']}"
            )
            for key in ("fixtures_error", "odds_error", "injury_error"):
                if api_football.get(key):
                    print(f"API-FOOTBALL — {key}: {api_football[key]}")
            if os.getenv("UB200_ENABLE_CONTEXT_DATA", "true").strip().lower() in {"1", "true", "yes", "on"}:
                try:
                    context = sync_api_football_context(
                        store, APIFootballClient(), now=datetime.now(timezone.utc)
                    )
                    print(
                        f"CONTEXTE PRÉ-MATCH — fixtures rapprochées={context['fixtures']} ; "
                        f"preuves indisponibilités/compositions={context['evidence_saved']} ; "
                        f"compositions confirmées={context['lineup_records']} ; "
                        f"statistiques joueurs={context['player_records']} ; "
                        f"snapshots calendrier/H2H={context['schedule_snapshots']} ; "
                        f"lineups activées={context['lineups_enabled']} ; "
                        f"stats joueurs activées={context['player_stats_enabled']}"
                    )
                except Exception as exc:
                    print(
                        "CONTEXTE PRÉ-MATCH — enrichissement isolé indisponible : "
                        f"{type(exc).__name__}: {str(exc)[:180]}"
                    )
        except Exception as exc:
            # A secondary provider must never stop the canonical fixture cycle.
            print(f"API-FOOTBALL — enrichissement complémentaire indisponible : {type(exc).__name__}: {str(exc)[:200]}")
    else:
        print("API-FOOTBALL — clé absente ; collecteur complémentaire conservé, aucune requête.")

    if os.getenv("SPORTMONKS_API_KEY", "").strip():
        try:
            sportmonks = sync_sportmonks(
                store, SportmonksClient(), now=datetime.now(timezone.utc)
            )
            print(
                f"SPORTMONKS — fixtures={sportmonks['fixtures_received']} reçues ; "
                f"{sportmonks['fixtures_matched']} rapprochées ; "
                f"{sportmonks['evidence_saved']} indisponibilités enregistrées ; "
                f"{sportmonks['advanced_stats_saved']} statistiques de match enregistrées ; "
                f"détails={sportmonks['details_fetched']} ; "
                f"erreurs={sportmonks['detail_errors']} ; cache={sportmonks['cache_hit']}"
            )
        except ExternalProviderError as exc:
            print(f"SPORTMONKS — fournisseur indisponible : {exc}")
    else:
        print("SPORTMONKS — SPORTMONKS_API_KEY absente ; enrichissement ignoré.")
    corrected_dates = store.normalize_daily_selection_dates("Africa/Porto-Novo")
    if corrected_dates:
        print(f"HISTORIQUE — {corrected_dates} dates de sélections réalignées sur les coups d'envoi locaux")

    collection_complete = is_fixture_collection_complete(
        failed, succeeded, len(COMPETITIONS)
    )
    match_labels: dict[str, str] = {}
    # The catalogue is a discovery convenience, not a single point of failure.
    # Configured competition codes and cached fixtures remain usable when its API is down.
    analysis_available = can_analyze_available_fixtures(succeeded)
    if analysis_available:
        if collection_complete:
            settlement = settle_pending(store)
            print(
                f"RÈGLEMENT — {settlement['newly_settled']} nouveaux résultats ; "
                f"total={settlement['total_settled']} ; taux de réussite={settlement['hit_rate']:.1%} ; "
                f"sélections avec cote réelle={settlement['priced_selections']} ; "
                f"ROI calculable={settlement['roi_percent']:.1f}%"
            )
            if settlement["priced_selections"] == 0:
                print("ROI — non calculable : aucune cote bookmaker réelle n'est enregistrée.")
            for market_report in report_by_market(store):
                print(
                    f"PERFORMANCE MARCHÉ — {market_report['market']}: "
                    f"{market_report['settled']} réglées ; "
                    f"réussite={market_report['hit_rate']:.1%} ; "
                    f"cotes réelles={market_report['priced']} ; "
                    f"profit={market_report['profit_units']:.2f} unités"
                )
        
        else:
            print("RÈGLEMENT — différé : collecte partielle ; aucun match n'est réglé sur une base incomplète.")

        now = datetime.now(timezone.utc)
        model_version = "dixon-coles-multimarket-v2-goals-only"
        backfilled_predictions = backfill_walk_forward_predictions(
            store, collected_competitions,
            model_version=model_version, before=now,
        )
        print(
            f"BACKFILL WALK-FORWARD — {backfilled_predictions} prévisions historiques "
            "reconstruites sans fuite temporelle pour la calibration."
        )
        calibration_by_competition: dict[str, float] = {}
        for calibration_competition in collected_competitions:
            calibration_history = store.load_calibration_history(
                model_version, before=now, limit=250,
                competition_id=calibration_competition,
            )
            calibration_by_competition[calibration_competition] = fit_temperature(
                calibration_history
            )
            print(
                f"CALIBRATION 1X2 — {calibration_competition}: "
                f"{len(calibration_history)} résultats antérieurs admissibles; "
                f"température={calibration_by_competition[calibration_competition]:.2f}"
            )
        engine = FootballAnalysisEngine(min_history=10, min_venue_history=5)
        market_calibration_by_competition = {
            competition: store.load_market_calibration_evidence(
                model_version, competition_id=competition, before=now,
                limit=500, calibration_training_minimum=100,
            )
            for competition in collected_competitions
        }
        for calibration_competition, reports in market_calibration_by_competition.items():
            ready_reports = sum(
                1 for report in reports.values()
                if int(report.get("sample_size", 0)) >= engine.min_market_calibration_matches
            )
            print(
                f"CALIBRATION MULTI-MARCHÉS — {calibration_competition}: "
                f"{ready_reports}/{len(reports)} sélections disposent d'un rapport OOS exploitable."
            )
        print(
            "FACTEURS PRODUCTION — historique de buts, forme pondérée et avantage du terrain; "
            "xG, statistiques avancées et agrégats externes désactivés tant que leur gain "
            "hors échantillon n'est pas confirmé."
        )
        ready = abstained = 0
        daily_candidates: dict[str, list[tuple[str, object]]] = {}
        odds_enabled = os.getenv("UB200_ENABLE_ODDS_COLLECTION", "true").strip().lower() in {"1", "true", "yes", "on"}
        odds_client = None
        if odds_enabled:
            try:
                odds_client = TheOddsAPIClient()
                print("COTES — collecte activée explicitement ; les appels peuvent consommer le quota du fournisseur.")
            except ProviderError as exc:
                print(f"COTES — collecte demandée mais indisponible : {exc}")
    
        for competition in collected_competitions:
            calibration_temperature = calibration_by_competition.get(competition, 1.0)
            fixtures = store.upcoming_fixtures(competition, after=now, limit=100)
            print(f"FENÊTRE — {competition}: {len(fixtures)} rencontres à analyser")
            for fixture in fixtures:
                match_labels[fixture.match_id] = f"{fixture.home_team_name or fixture.home_team_id} - {fixture.away_team_name or fixture.away_team_id}"
            odds_by_match = store.latest_market_odds(
                [fixture.match_id for fixture in fixtures],
                since=(now - timedelta(hours=26)).isoformat(),
            )
            if odds_client is not None and fixtures:
                from ub200_intelligence.providers.odds_api import SPORT_KEYS
                if competition not in SPORT_KEYS:
                    print(f"COTES — {competition}: aucun sport-key mappé; aucune cote inventée.")
                else:
                    check_key = f"daily-odds-check-v3:{competition}"
                    checked = store.get_provider_payload(
                        "the-odds-api", check_key, max_age_hours=24.0
                    )
                    if checked is None:
                        # Quota-safe default; broader markets can be enabled per account plan.
                        markets = os.getenv("UB200_ODDS_MARKETS", "h2h,totals").strip() or "h2h"
                        estimated_cost = len(markets.split(","))
                        remaining = (
                            int(odds_client.quota_remaining)
                            if odds_client.quota_remaining and str(odds_client.quota_remaining).isdigit()
                            else None
                        )
                        if remaining is not None and remaining < estimated_cost:
                            store.upsert_provider_payload(
                                "the-odds-api", check_key,
                                {"status": "skipped_quota", "markets": markets},
                                now.isoformat(),
                            )
                            print(
                                f"COTES — {competition}: différée, quota restant {remaining}, "
                                f"coût estimé {estimated_cost}."
                            )
                        else:
                            try:
                                snapshots = odds_client.get_snapshots(
                                    competition, fixtures, now.isoformat(), markets=markets
                                )
                                saved = store.upsert_market_snapshots(snapshots)
                                print(
                                    f"COTES API — {competition}: événements reçus={odds_client.events_received} ; "
                                    f"appariés={odds_client.events_matched} ; "
                                    f"lignes de cotes={saved} ; région={odds_client.regions}"
                                )
                                store.upsert_provider_payload(
                                    "the-odds-api", check_key,
                                    {"status": "success", "markets": markets, "snapshots": saved,
                                     "events_received": odds_client.events_received,
                                     "events_matched": odds_client.events_matched,
                                     "quota_remaining": odds_client.quota_remaining},
                                    now.isoformat(),
                                )
                                odds_by_match = store.latest_market_odds(
                                    [fixture.match_id for fixture in fixtures],
                                    since=(now - timedelta(hours=26)).isoformat(),
                                )
                                print(
                                    f"COTES RÉELLES — {competition}: {saved} lignes bookmaker "
                                    f"enregistrées; marchés={markets}"
                                )
                                if odds_client.quota_remaining is not None:
                                    print(
                                        f"QUOTA ODDS API — restant={odds_client.quota_remaining}; "
                                        f"utilisé={odds_client.quota_used}; dernier coût={odds_client.quota_last_cost}"
                                    )
                            except ProviderError as exc:
                                store.upsert_provider_payload(
                                    "the-odds-api", check_key,
                                    {"status": "provider_error", "error": str(exc)[:180]},
                                    now.isoformat(),
                                )
                                print(f"COTES — {competition}: fournisseur indisponible ({exc})")
                    else:
                        print(
                            f"COTES — {competition}: collecte quotidienne déjà effectuée "
                            f"({checked.get('status', 'cache')}); "
                            f"événements={checked.get('events_received', '?')} ; "
                            f"appariés={checked.get('events_matched', '?')} ; "
                            f"lignes={checked.get('snapshots', '?')} ; prix récents réutilisés."
                        )
            quote_rows = sum(len(markets) for markets in odds_by_match.values())
            if fixtures:
                print(
                    f"COTES DISPONIBLES — {competition}: {quote_rows} prix/marchés réels "
                    f"sur {len(odds_by_match)} matchs avec prix / {len(fixtures)} matchs à venir; "
                    f"fraîcheur maximale=26h"
                )
            for fixture in fixtures:
                home_name = fixture.home_team_name or team_name_map.get(fixture.home_team_id, "")
                away_name = fixture.away_team_name or team_name_map.get(fixture.away_team_id, "")
                ambiguous = [
                    name for name in (home_name, away_name)
                    if normalize_team_name(name) in ambiguous_team_names
                ]
                if ambiguous:
                    abstained += 1
                    print(
                        f"ABSTENTION — {competition} / {fixture.match_id}: "
                        "identité d'équipe ambiguë dans la base ("
                        + ", ".join(sorted(set(ambiguous)))
                        + "); rapprochement manuel requis."
                    )
                    continue
                competition_history = store.load_history(
                    competition, before=fixture.kickoff
                )
                try:
                    league_home, league_away = store.league_goal_averages(
                        competition_history
                    )
                except ValueError:
                    abstained += 1
                    print(
                        f"ABSTENTION — {competition} / {fixture.match_id}: "
                        "historique de compétition terminé insuffisant"
                    )
                    continue
                team_history = store.load_team_history(
                    [fixture.home_team_id, fixture.away_team_id],
                    before=fixture.kickoff,
                )
                combined_history = {
                    (
                        item.competition_id, item.kickoff,
                        item.home_team_id, item.away_team_id,
                    ): item
                    for item in [*competition_history, *team_history]
                }
                history = list(combined_history.values())
                # Advanced statistics remain available for research/backtests,
                # but no unproven factor is passed into the production predictor.
                fixture_calibration_evidence = market_calibration_by_competition.get(
                    competition, {}
                )
                result = engine.analyze(
                    fixture, history,
                    league_home_goals=league_home,
                    league_away_goals=league_away,
                    calibration_evidence=fixture_calibration_evidence,
                )
                if not result.ready:
                    abstained += 1
                    print(f"ABSTENTION — {competition} / {fixture.match_id}: {','.join(result.reasons)}")
                    continue
    
                raw_p = result.probabilities
                raw_probabilities = (raw_p.home_win, raw_p.draw, raw_p.away_win)
                calibrated_probabilities = temperature_scale(
                    raw_probabilities, calibration_temperature
                )
                p = replace(
                    raw_p,
                    home_win=calibrated_probabilities[0],
                    draw=calibrated_probabilities[1],
                    away_win=calibrated_probabilities[2],
                )
                generated_at = now.isoformat()
                probability_payload = asdict(p)
                probability_payload.update({
                    "raw_home_win": raw_probabilities[0],
                    "raw_draw": raw_probabilities[1],
                    "raw_away_win": raw_probabilities[2],
                    "calibration_temperature": calibration_temperature,
                })
                store.upsert_model_prediction(
                    fixture.match_id,
                    model_version,
                    generated_at,
                    result.expected_goals_home,
                    result.expected_goals_away,
                    probability_payload,
                )
                market_rows = derive_markets(
                    engine.poisson.score_matrix(result.expected_goals_home, result.expected_goals_away),
                    one_x_two_probabilities=calibrated_probabilities,
                )
                market_rows = calibrate_market_selections(
                    market_rows, fixture_calibration_evidence
                )
                market_rows = enforce_market_readiness(
                    market_rows, result.market_ready
                )
                if not market_rows:
                    blocked = "; ".join(
                        f"{market}: {','.join(reasons) or 'calibration insuffisante'}"
                        for market, reasons in (result.market_reasons or {}).items()
                    )
                    abstained += 1
                    print(
                        f"ABSTENTION — {competition} / {fixture.match_id}: "
                        f"aucun marché autorisé; {blocked}"
                    )
                    continue
                ready += 1
                stored_markets = store.upsert_market_probabilities(
                    fixture.match_id,
                    model_version,
                    generated_at,
                    market_rows,
                )
                risk_evidence = store.recent_team_risk_evidence(
                    [fixture.home_team_id, fixture.away_team_id],
                    since=(datetime.now(timezone.utc) - timedelta(days=7)).isoformat(),
                )
                if risk_evidence:
                    affected = ", ".join(
                        sorted(
                            team_name_map.get(team_id, team_id)
                            for team_id in risk_evidence
                        )
                    )
                    abstained += 1
                    print(
                        f"ABSTENTION — {fixture.match_id}: indisponibilité/blessure "
                        f"signalée récemment par RSS ({affected}); sélection suspendue "
                        "jusqu'à corroboration."
                    )
                    continue
                offered = odds_by_match.get(fixture.match_id, {})
                priced_shortlist = screen_value(
                    market_rows, offered,
                    min_probability=0.55,
                    min_expected_value=0.03,
                    max_selections=5,
                ) if offered else []
                shortlist = priced_shortlist if offered else model_shortlist(market_rows)
                if shortlist:
                    local_date = fixture.kickoff.astimezone(ZoneInfo("Africa/Porto-Novo")).date().isoformat()
                    daily_candidates.setdefault(local_date, []).extend(
                        (fixture.match_id, selection) for selection in shortlist
                    )
                print(
                    f"ANALYSE PRÊTE — {competition}: {fixture.home_team_name} - "
                    f"{fixture.away_team_name}; 1X2={p.home_win:.3f}/{p.draw:.3f}/{p.away_win:.3f}; "
                    f"{stored_markets} probabilités multi-marchés sauvegardées"
                )
    
        for selection_date, candidates in sorted(daily_candidates.items()):
            candidates.sort(key=lambda pair: (pair[1].expected_value is not None, pair[1].expected_value or 0.0, pair[1].probability), reverse=True)
            for match_id, selection in candidates[:5]:
                store.upsert_daily_selections(
                    selection_date,
                    match_id,
                    model_version,
                    now.isoformat(),
                    [selection],
                )
                print(
                    f"SELECTION STATISTIQUE — {selection_date} — {match_id}: {selection.market} / "
                    f"{selection.selection}; p={selection.probability:.1%}; "
                    f"cote juste théorique={selection.fair_odds:.2f}; "
                    f"cote bookmaker={selection.offered_odds if selection.offered_odds is not None else 'indisponible'}; "
                    f"EV={selection.expected_value if selection.expected_value is not None else 'non calculée'}"
                )
    else:
        settlement = {
            "newly_settled": 0, "total_settled": 0, "hit_rate": 0.0,
            "priced_selections": 0, "profit_units": 0.0, "roi_percent": 0.0,
        }
        ready = abstained = 0
        daily_candidates = {}
        print(
            "SÉCURITÉ — aucune compétition fraîchement collectée ; analyses et nouvelles sélections suspendues."
        )

    if publication_is_disabled():
        print(
            "PUBLICATION — dry-run explicite : aucun message Telegram ou social ne sera envoyé."
        )
    elif collection_complete:
        eligible_dates = [
            day for day, items in daily_candidates.items()
            if items and today.isoformat() <= day <= (today + timedelta(days=1)).isoformat()
        ]
        if eligible_dates:
            target_date = min(eligible_dates)
            publish_daily_selection(
                store, target_date, daily_candidates[target_date], match_labels
            )
        else:
            print("PUBLICATION — aucune sélection qualifiée aujourd'hui ou demain")
    else:
        print("PUBLICATION — suspendue : collecte incomplète")

    for row in report_by_market(store):
        print(
            f"PERFORMANCE MARCHÉ — {row['market']}: {row['wins']}/{row['settled']} "
            f"({row['hit_rate']:.1%}) ; cotes réelles={row['priced']} ; "
            f"profit={row['profit_units']:.2f} unités"
        )

    counts = store.summary_counts()
    print("BILAN BASE : " + " | ".join(f"{k}={v}" for k, v in counts.items()))
    print(f"ANALYSES : {ready} prêtes ; {abstained} abstentions")
    print(f"SHORTLIST : {sum(min(len(items), 5) for items in daily_candidates.values())} candidats statistiques au maximum par date locale ; abstention si les seuils ne sont pas atteints")
    print(
        "MARCHÉS : 1X2, double chance, BTTS, totaux, buts par équipe, "
        "handicaps asiatiques demi-buts et combinaisons ; cotes fournisseur "
        "configurables via UB200_ODDS_MARKETS. Corners, cartons, joueurs et "
        "mi-temps restent désactivés sans modèle/données dédiés."
    )
    record_provider_health(
        store,
        "football-data.org",
        ok=succeeded > 0,
        degraded=bool(failed) or rate_limited or not catalogue_ok,
        error_code=(
            "rate_limited" if rate_limited
            else "partial_competition_failure" if failed
            else "catalogue_unavailable" if not catalogue_ok
            else None
        ),
        error_message=", ".join(failed)[:2000] if failed else None,
    )
    if not succeeded:
        if store.count_matches() > 0:
            print(
                "MODE DÉGRADÉ — aucun nouveau flux canonique disponible ; "
                "base historique conservée, sources complémentaires exécutées, "
                "nouveaux pronostics suspendus faute de rencontres fraîches vérifiées."
            )
        else:
            print(
                "ÉCHEC — aucun fournisseur n'a livré de rencontre et la base est vide ; "
                "aucun pronostic ne sera produit.",
                file=sys.stderr,
            )
            return 1
    if failed:
        print("AVERTISSEMENT — compétitions non accessibles : " + ", ".join(failed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
