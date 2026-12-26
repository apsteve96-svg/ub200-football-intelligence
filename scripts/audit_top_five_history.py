"""Audit historical coverage for the five major European domestic leagues.

Seasons use the July-to-June football calendar. This report measures finished
scorelines only; it does not imply that xG, lineups or injury history exists.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from ub200_intelligence.storage import SQLiteStore

TOP_FIVE = ("PL", "PD", "SA", "BL1", "FL1")


def audit(store: SQLiteStore, min_seasons: int, min_matches: int) -> dict:
    output = {}
    with store.connect() as con:
        for competition in TOP_FIVE:
            rows = con.execute(
                """SELECT kickoff,home_team_id,away_team_id
                   FROM matches
                   WHERE competition_id=? AND lower(status)='finished'
                     AND home_score IS NOT NULL AND away_score IS NOT NULL""",
                (competition,),
            ).fetchall()
            seasons: dict[str, int] = {}
            teams: set[str] = set()
            for row in rows:
                from datetime import datetime

                kickoff = datetime.fromisoformat(str(row["kickoff"]))
                season_start = kickoff.year if kickoff.month >= 7 else kickoff.year - 1
                season = f"{season_start}-{(season_start + 1) % 100:02d}"
                seasons[season] = seasons.get(season, 0) + 1
                teams.update((str(row["home_team_id"]), str(row["away_team_id"])))
            ordered = dict(sorted(seasons.items()))
            output[competition] = {
                "finished_matches": len(rows),
                "seasons": ordered,
                "season_count": len(ordered),
                "clubs": len(teams),
                "meets_minimum": len(rows) >= min_matches and len(ordered) >= min_seasons,
            }
    return {
        "target": {"minimum_seasons": min_seasons, "minimum_finished_matches": min_matches},
        "competitions": output,
        "all_meet_minimum": all(item["meets_minimum"] for item in output.values()),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/ub200_intelligence.db"))
    parser.add_argument("--min-seasons", type=int, default=5)
    parser.add_argument("--min-matches", type=int, default=1500)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    if args.min_seasons < 1 or args.min_matches < 1:
        parser.error("coverage thresholds must be positive")
    report = audit(SQLiteStore(args.db), args.min_seasons, args.min_matches)
    print("TOP-FIVE HISTORICAL COVERAGE — " + json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 1 if args.strict and not report["all_meet_minimum"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
