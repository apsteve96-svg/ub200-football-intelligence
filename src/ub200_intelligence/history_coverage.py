"""Coverage audit helpers for UB200's five priority domestic leagues."""
from __future__ import annotations

from datetime import datetime

from .storage import SQLiteStore

TOP_FIVE = ("PL", "PD", "SA", "BL1", "FL1")


def audit(store: SQLiteStore, min_seasons: int = 5, min_matches: int = 1500) -> dict:
    if min_seasons < 1 or min_matches < 1:
        raise ValueError("coverage thresholds must be positive")
    output = {}
    with store.connect() as con:
        for competition in TOP_FIVE:
            rows = con.execute(
                """SELECT kickoff,home_team_id,away_team_id
                   FROM matches
                   WHERE competition_id=? AND lower(status) IN ('finished','ft','aet','pen')
                     AND home_score IS NOT NULL AND away_score IS NOT NULL""",
                (competition,),
            ).fetchall()
            seasons: dict[str, int] = {}
            teams: set[str] = set()
            for row in rows:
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
