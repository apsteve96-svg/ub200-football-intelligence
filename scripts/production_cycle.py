"""Scheduled production ingestion for the leagues available to football-data.org.

Collects a rolling results/fixtures window and RSS evidence into a persistent SQLite
database. Prediction readiness is reported conservatively; this job never publishes.
"""
from __future__ import annotations

import os
import sys
from dataclasses import asdict
from datetime import date, timedelta, datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

from ub200_intelligence.engine import FootballAnalysisEngine
from ub200_intelligence.markets import derive_markets, model_shortlist, screen_value
from ub200_intelligence.providers.football_data import FootballDataClient, ProviderError
from ub200_intelligence.providers.odds_api import TheOddsAPIClient
from ub200_intelligence.providers.api_football import APIFootballClient, APIFootballError
from ub200_intelligence.providers.api_football_sync import sync_competition
from ub200_intelligence.providers.rss_news import RSSNewsCollector
from ub200_intelligence.storage import SQLiteStore
from ub200_intelligence.settlement import report_by_market, settle_pending


COMPETITIONS = tuple(
    item.strip().upper()
    for item in os.getenv("UB200_COMPETITIONS", "PL,PD,SA,BL1,FL1").split(",")
    if item.strip()
)


def main() -> int:
    db_path = Path(os.getenv("UB200_DB_PATH", "data/ub200_intelligence.db"))
    history_days = max(30, min(int(os.getenv("UB200_HISTORY_DAYS", "365")), 730))
    future_days = max(1, min(int(os.getenv("UB200_FUTURE_DAYS", "14")), 60))
    today = datetime.now(ZoneInfo("Africa/Porto-Novo")).date()
    date_from = today - timedelta(days=history_days)
    date_to = today + timedelta(days=future_days)
    store = SQLiteStore(db_path)
    client = FootballDataClient()
    succeeded = 0
    failed: list[str] = []
    rate_limited = False

    print(f"UB200 production ingestion — {datetime.now(timezone.utc).isoformat()}")
    print(f"Base : {db_path}")
    print(f"Fenêtre : {date_from} → {date_to}")

    for competition in COMPETITIONS:
        try:
            matches = client.get_matches(competition, date_from=date_from, date_to=date_to)
            stored = store.upsert_matches(matches)
            succeeded += 1
            print(f"OK — {competition}: {len(matches)} matchs reçus, {stored} enregistrés")
        except (ProviderError, ValueError) as exc:
            failed.append(competition)
            print(f"ÉCHEC — {competition}: {exc}")
            if "rate limit reached" in str(exc).lower():
                rate_limited = True
                print("PAUSE COLLECTE — limite fournisseur atteinte ; arrêt des appels pour protéger le quota.")
                break

    collector = RSSNewsCollector()
    articles = collector.collect()
    news_saved = store.upsert_news_articles(articles)
    evidence = collector.to_evidence(articles, team_names=store.list_teams())
    evidence_count = store.upsert_evidence(evidence)
    print(f"RSS — {len(articles)} articles collectés, {news_saved} archivés, {evidence_count} éléments associés à des équipes")

    api_team_stats: dict[str, dict[str, dict[str, float | None]]] = {}
    if os.getenv("API_FOOTBALL_KEY", "").strip():
        try:
            api_client = APIFootballClient()
            for competition in COMPETITIONS:
                try:
                    synced = sync_competition(
                        store, api_client, competition,
                        today=today, date_to=date_to,
                    )
                    api_team_stats[competition] = synced["external_team_stats"]
                    print(
                        f"API-FOOTBALL — {competition}: "
                        f"{synced['injuries']} indisponibilités enregistrées ; "
                        f"{synced['standings_saved']} lignes de classement ; "
                        f"{synced['team_stats_saved']} instantanés statistiques ; "
                        f"fixtures={synced['fixtures']} ; cache={synced['cache']} ; "
                        f"erreurs_stats={synced['team_stats_errors']}"
                    )
                except APIFootballError as exc:
                    print(f"API-FOOTBALL — {competition}: données non actualisées ({exc})")
        except APIFootballError as exc:
            print(f"API-FOOTBALL — clé présente mais fournisseur indisponible ({exc})")
    else:
        print("API-FOOTBALL — API_FOOTBALL_KEY absente ; enrichissement structuré ignoré.")
    corrected_dates = store.normalize_daily_selection_dates("Africa/Porto-Novo")
    if corrected_dates:
        print(f"HISTORIQUE — {corrected_dates} dates de sélections réalignées sur les coups d'envoi locaux")

    collection_complete = not failed and succeeded == len(COMPETITIONS)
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
    
        now = datetime.now(timezone.utc)
        engine = FootballAnalysisEngine(min_history=5, min_venue_history=3)
        ready = abstained = 0
        daily_candidates: dict[str, list[tuple[str, object]]] = {}
        odds_enabled = os.getenv("UB200_ENABLE_ODDS_COLLECTION", "false").strip().lower() in {"1", "true", "yes", "on"}
        odds_client = None
        if odds_enabled:
            try:
                odds_client = TheOddsAPIClient()
                print("COTES — collecte activée explicitement ; les appels peuvent consommer le quota du fournisseur.")
            except ProviderError as exc:
                print(f"COTES — collecte demandée mais indisponible : {exc}")
    
        for competition in COMPETITIONS:
            fixtures = store.upcoming_fixtures(competition, after=now, limit=100)
            print(f"FENÊTRE — {competition}: {len(fixtures)} rencontres à analyser")
            odds_by_match: dict[str, dict[tuple[str, str], float]] = {}
            if odds_client is not None and fixtures:
                try:
                    snapshots = odds_client.get_snapshots(competition, fixtures, now.isoformat())
                    saved = store.upsert_market_snapshots(snapshots)
                    for quote in snapshots:
                        if quote.get("best_odds") is not None:
                            odds_by_match.setdefault(str(quote["match_id"]), {})[
                                (str(quote["market"]), str(quote["selection"]))
                            ] = float(quote["best_odds"])
                    print(f"COTES RÉELLES — {competition}: {saved} lignes bookmaker enregistrées")
                    if odds_client.quota_remaining is not None:
                        print(f"QUOTA ODDS API — restant={odds_client.quota_remaining}; utilisé={odds_client.quota_used}; dernier coût={odds_client.quota_last_cost}")
                except ProviderError as exc:
                    print(f"COTES — {competition}: fournisseur indisponible ({exc})")
            for fixture in fixtures:
                history = store.load_history(competition, before=fixture.kickoff)
                try:
                    league_home, league_away = store.league_goal_averages(history)
                except ValueError:
                    abstained += 1
                    print(f"ABSTENTION — {competition} / {fixture.match_id}: historique terminé insuffisant")
                    continue
                result = engine.analyze(
                    fixture, history,
                    league_home_goals=league_home,
                    league_away_goals=league_away,
                    external_team_stats=api_team_stats.get(competition, {}),
                )
                if not result.ready:
                    abstained += 1
                    print(f"ABSTENTION — {competition} / {fixture.match_id}: {','.join(result.reasons)}")
                    continue
    
                ready += 1
                p = result.probabilities
                generated_at = now.isoformat()
                store.upsert_model_prediction(
                    fixture.match_id,
                    "dixon-coles-multimarket-v1",
                    generated_at,
                    result.expected_goals_home,
                    result.expected_goals_away,
                    asdict(p),
                )
                market_rows = derive_markets(
                    engine.poisson.score_matrix(result.expected_goals_home, result.expected_goals_away)
                )
                stored_markets = store.upsert_market_probabilities(
                    fixture.match_id,
                    "dixon-coles-multimarket-v1",
                    generated_at,
                    market_rows,
                )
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
                    "dixon-coles-multimarket-v1",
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
            "SÉCURITÉ — collecte incomplète ; règlement, nouvelles analyses et "
            "nouvelles sélections suspendus pour ne pas exploiter des calendriers/résultats périmés."
        )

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
    print("MARCHÉS : probabilités et cotes théoriques sauvegardées ; aucune cote bookmaker n'est supposée.")
    print("PUBLICATION : désactivée tant que le Bot API Telegram n'est pas authentifié et autorisé.")
    if not succeeded:
        if rate_limited and store.count_matches() > 0:
            print(
                "MODE DÉGRADÉ — collecte bloquée par la limite fournisseur ; "
                "base conservée, mais analyses, règlement et nouvelles sélections suspendus."
            )
        else:
            print("ÉCHEC — aucun championnat n'a pu être collecté et aucune base exploitable n'est disponible.", file=sys.stderr)
            return 1
    if failed:
        print("AVERTISSEMENT — compétitions non accessibles : " + ", ".join(failed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
