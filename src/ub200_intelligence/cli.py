"""Command-line ingestion entry points."""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

from .providers.football_data import FootballDataClient
from .providers.rss_news import RSSNewsCollector
from .engine import FootballAnalysisEngine
from .migration import import_lassiprono, import_pronos_engine
from .storage import SQLiteStore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ub200", description="UB200 Football Intelligence")
    sub = parser.add_subparsers(dest="command", required=True)
    collect = sub.add_parser("collect", help="Collect fixtures/results from football-data.org")
    collect.add_argument("--competition", default="PL", help="Competition code, e.g. PL, PD, SA, BL1, FL1")
    collect.add_argument("--from", dest="date_from", type=date.fromisoformat, default=date.today() - timedelta(days=30))
    collect.add_argument("--to", dest="date_to", type=date.fromisoformat, default=date.today() + timedelta(days=14))
    collect.add_argument("--db", default="data/ub200_intelligence.db")
    standings = sub.add_parser("standings", help="Collect current competition standings")
    standings.add_argument("--competition", default="PL")
    standings.add_argument("--season", type=int, default=None)
    standings.add_argument("--db", default="data/ub200_intelligence.db")
    news = sub.add_parser("news", help="Collect RSS football news and store reported evidence")
    news.add_argument("--db", default="data/ub200_intelligence.db")
    analyze = sub.add_parser("analyze", help="Analyze the next fixture using local pre-match history")
    analyze.add_argument("--competition", default="PL")
    analyze.add_argument("--db", default="data/ub200_intelligence.db")
    analyze.add_argument("--min-history", type=int, default=10)
    migrate = sub.add_parser("migrate", help="Import legacy LassiProno and/or Pronos Engine football data")
    migrate.add_argument("--lassiprono-db", default=None)
    migrate.add_argument("--pronos-engine-db", default=None)
    migrate.add_argument("--db", default="data/ub200_intelligence.db")
    status = sub.add_parser("status", help="Show local dataset coverage without network calls")
    status.add_argument("--db", default="data/ub200_intelligence.db")
    return parser


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = build_parser().parse_args(argv)
    database_path = Path(args.db)
    if args.command == "status" and not database_path.is_file():
        print(f"Base absente : {database_path}")
        return 2
    store = SQLiteStore(database_path)
    if args.command == "status":
        counts = store.summary_counts()
        print(f"Base locale : {store.path}")
        for dataset, count in counts.items():
            print(f"{dataset:20s} {count:>8d}")
        return 0
    if args.command == "collect":
        client = FootballDataClient()
        matches = client.get_matches(args.competition, date_from=args.date_from, date_to=args.date_to)
        count = store.upsert_matches(matches)
        print("Fournisseur : football-data.org")
        print(f"Compétition : {args.competition}")
        print(f"Période UTC : {args.date_from} -> {args.date_to}")
        print(f"Matchs normalisés : {len(matches)}")
        print(f"Matchs insérés/mis à jour : {count}")
        print(f"Total local pour cette compétition : {store.count_matches(args.competition)}")
        return 0
    if args.command == "standings":
        client = FootballDataClient()
        rows = client.get_standings(args.competition, season=args.season)
        count = store.upsert_standings(rows)
        print(f"Classement : {args.competition} — {count} équipes enregistrées")
        return 0
    if args.command == "migrate":
        if not args.lassiprono_db and not args.pronos_engine_db:
            print("Indique au moins --lassiprono-db ou --pronos-engine-db.")
            return 2
        totals = {
            "matches": 0,
            "standings": 0,
            "market_snapshots": 0,
            "news_evidence": 0,
            "advanced_stats": 0,
            "team_stat_snapshots": 0,
            "legacy_archive_records": 0,
        }
        for label, path, importer in (
            ("LassiProno", args.lassiprono_db, import_lassiprono),
            ("Pronos Engine", args.pronos_engine_db, import_pronos_engine),
        ):
            if not path:
                continue
            result = importer(path, store)
            print(f"{label} :")
            for key in totals:
                totals[key] += result.get(key, 0)
                print(f"  {key} : {result.get(key, 0)}")
        print("TOTAL :")
        for key, value in totals.items():
            print(f"  {key} : {value}")
        print("Aucune donnée Telegram, clé API, prédiction historique ou cache n’a été importée.")
        print("Les bases sources n’ont pas été modifiées.")
        return 0
    if args.command == "analyze":
        now = datetime.now(timezone.utc)
        fixture = store.next_fixture(args.competition, after=now)
        if fixture is None:
            print("Aucun match à venir en base pour cette compétition. Lance d’abord la collecte.")
            return 2
        history = store.load_history(args.competition, before=fixture.kickoff)
        try:
            league_home, league_away = store.league_goal_averages(history)
        except ValueError:
            print("Abstention : aucun historique terminé disponible pour calculer les moyennes de ligue.")
            return 2
        result = FootballAnalysisEngine(min_history=args.min_history).analyze(
            fixture, history, league_home_goals=league_home, league_away_goals=league_away
        )
        print(f"Match : {fixture.home_team_name or fixture.home_team_id} - {fixture.away_team_name or fixture.away_team_id}")
        print(f"Coup d’envoi : {fixture.kickoff.isoformat()}")
        print(f"Historique : domicile {result.home_history} (à domicile {result.home_venue_history}) ; extérieur {result.away_history} (à l’extérieur {result.away_venue_history})")
        if not result.ready:
            print("ABSTENTION : " + ", ".join(result.reasons))
            return 2
        probabilities = result.probabilities
        print(f"Buts attendus : {result.expected_goals_home:.2f} - {result.expected_goals_away:.2f}")
        print(f"1X2 : domicile {probabilities.home_win:.1%} | nul {probabilities.draw:.1%} | extérieur {probabilities.away_win:.1%}")
        print(f"BTTS : {probabilities.btts:.1%} | Over 2.5 : {probabilities.over_25:.1%}")
        print(f"Score modal : {probabilities.most_likely_score[0]}-{probabilities.most_likely_score[1]}")
        print("Modèle : Dixon-Coles ; pas de cote ni d’avantage de marché inclus dans cette estimation.")
        return 0
    articles = RSSNewsCollector().collect()
    evidence = RSSNewsCollector.to_evidence(articles, team_names=store.list_teams())
    count = store.upsert_evidence(evidence)
    print(f"Articles RSS collectés : {len(articles)}")
    print(f"Faits rapportés associés à une équipe connue : {count}")
    print("Important : les articles RSS restent des informations rapportées, jamais des blessures confirmées.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
