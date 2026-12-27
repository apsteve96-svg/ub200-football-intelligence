"""Coverage audit helpers for UB200's five priority domestic leagues."""
from __future__ import annotations

from datetime import datetime

from .storage import SQLiteStore

TOP_FIVE = ("PL", "PD", "SA", "BL1", "FL1")
UEFA_CHAMPIONS_LEAGUE = "CL"


def audit(
    store: SQLiteStore, min_seasons: int = 5, min_matches: int = 1500, *,
    include_ucl: bool = False, ucl_min_seasons: int = 5, ucl_min_matches: int = 300,
) -> dict:
    if min_seasons < 1 or min_matches < 1 or ucl_min_seasons < 1 or ucl_min_matches < 1:
        raise ValueError("coverage thresholds must be positive")
    output = {}
    with store.connect() as con:
        competitions = (*TOP_FIVE, *((UEFA_CHAMPIONS_LEAGUE,) if include_ucl else ()))
        for competition in competitions:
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
            required_seasons = ucl_min_seasons if competition == UEFA_CHAMPIONS_LEAGUE else min_seasons
            required_matches = ucl_min_matches if competition == UEFA_CHAMPIONS_LEAGUE else min_matches
            output[competition] = {
                "finished_matches": len(rows),
                "seasons": ordered,
                "season_count": len(ordered),
                "clubs": len(teams),
                "required_seasons": required_seasons,
                "required_finished_matches": required_matches,
                "meets_minimum": len(rows) >= required_matches and len(ordered) >= required_seasons,
            }
    return {
        "target": {
            "minimum_seasons": min_seasons, "minimum_finished_matches": min_matches,
            "include_ucl": include_ucl, "ucl_minimum_seasons": ucl_min_seasons,
            "ucl_minimum_finished_matches": ucl_min_matches,
        },
        "competitions": output,
        "all_meet_minimum": all(item["meets_minimum"] for item in output.values()),
    }
