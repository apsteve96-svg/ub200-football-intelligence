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
from ub200_intelligence.markets import derive_markets, model_shortlist
from ub200_intelligence.providers.football_data import FootballDataClient, ProviderError
from ub200_intelligence.providers.rss_news import RSSNewsCollector
from ub200_intelligence.storage import SQLiteStore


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
    evidence = collector.to_evidence(articles, team_names=store.list_teams())
    evidence_count = store.upsert_evidence(evidence)
    print(f"RSS — {len(articles)} articles collectés, {evidence_count} éléments associés à des équipes")
    corrected_dates = store.normalize_daily_selection_dates("Africa/Porto-Novo")
    if corrected_dates:
        print(f"HISTORIQUE — {corrected_dates} dates de sélections réalignées sur les coups d'envoi locaux")

    now = datetime.now(timezone.utc)
    engine = FootballAnalysisEngine(min_history=5, min_venue_history=3)
    ready = abstained = 0
    daily_candidates: list[tuple[str, str, object]] = []
    for competition in COMPETITIONS:
        fixture = store.next_fixture(competition, after=now)
        if fixture is None:
            continue
        history = store.load_history(competition, before=fixture.kickoff)
        try:
            league_home, league_away = store.league_goal_averages(history)
        except ValueError:
            abstained += 1
            print(f"ABSTENTION — {competition}: historique terminé insuffisant")
            continue
        result = engine.analyze(
            fixture, history,
            league_home_goals=league_home,
            league_away_goals=league_away,
        )
        if result.ready:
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
            shortlist = model_shortlist(market_rows)
            if shortlist:
                match_date = fixture.kickoff.astimezone(ZoneInfo("Africa/Porto-Novo")).date().isoformat()
                daily_candidates.append((match_date, fixture.match_id, shortlist[0]))
            print(
                f"ANALYSE PRÊTE — {competition}: {fixture.home_team_name} - "
                f"{fixture.away_team_name}; 1X2={p.home_win:.3f}/{p.draw:.3f}/{p.away_win:.3f}; "
                f"{stored_markets} probabilités multi-marchés sauvegardées"
            )
        else:
            abstained += 1
            print(f"ABSTENTION — {competition}: {','.join(result.reasons)}")

    for selection_date, match_id, selection in daily_candidates[:5]:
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
            f"cote juste théorique={selection.fair_odds:.2f}; cote bookmaker indisponible"
        )

    counts = store.summary_counts()
    print("BILAN BASE : " + " | ".join(f"{k}={v}" for k, v in counts.items()))
    print(f"ANALYSES : {ready} prêtes ; {abstained} abstentions")
    print(f"SHORTLIST : {min(len(daily_candidates), 5)} candidats statistiques sur les prochains matchs ; objectif 3 à 5 si les seuils le permettent")
    print("MARCHÉS : probabilités et cotes théoriques sauvegardées ; aucune cote bookmaker n'est supposée.")
    print("PUBLICATION : désactivée tant que le Bot API Telegram n'est pas authentifié et autorisé.")
    if not succeeded:
        if rate_limited and store.count_matches() > 0 and ready > 0:
            print(
                "MODE DÉGRADÉ — collecte bloquée par la limite fournisseur ; "
                "analyses calculées sur le dernier historique conservé. "
                "Aucune donnée n'est présentée comme fraîche."
            )
        else:
            print("ÉCHEC — aucun championnat n'a pu être collecté et aucune base exploitable n'est disponible.", file=sys.stderr)
            return 1
    if failed:
        print("AVERTISSEMENT — compétitions non accessibles : " + ", ".join(failed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
