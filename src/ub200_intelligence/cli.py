"""Command-line ingestion entry points."""
from __future__ import annotations

import argparse
from datetime import date, timedelta
from pathlib import Path

from dotenv import load_dotenv

from .providers.football_data import FootballDataClient
from .providers.rss_news import RSSNewsCollector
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
    return parser


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = build_parser().parse_args(argv)
    store = SQLiteStore(Path(args.db))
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
    articles = RSSNewsCollector().collect()
    evidence = RSSNewsCollector.to_evidence(articles, team_names=store.list_teams())
    count = store.upsert_evidence(evidence)
    print(f"Articles RSS collectés : {len(articles)}")
    print(f"Faits rapportés associés à une équipe connue : {count}")
    print("Important : les articles RSS restent des informations rapportées, jamais des blessures confirmées.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
