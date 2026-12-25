"""Import the sanitized historical match archive exported from pronos.db.

The archive contains finished scorelines only. It intentionally excludes API logs,
tokens, caches, odds snapshots, picks, predictions, news and derived feature rows.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime
from pathlib import Path

from ub200_intelligence.domain import Match
from ub200_intelligence.storage import SQLiteStore

ALLOWED_COMPETITIONS = {"PL", "PD", "SA", "BL1", "FL1"}
REQUIRED_COLUMNS = {
    "source_match_id", "competition_id", "kickoff", "status",
    "home_team_id", "home_team_name", "away_team_id", "away_team_name",
    "home_score", "away_score",
}


def load_archive(path: Path) -> list[Match]:
    matches: list[Match] = []
    seen: set[str] = set()
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or not REQUIRED_COLUMNS.issubset(reader.fieldnames):
            raise ValueError("Archive CSV is missing required columns")
        for line, row in enumerate(reader, start=2):
            competition = row["competition_id"].strip().upper()
            if competition not in ALLOWED_COMPETITIONS:
                raise ValueError(f"Unsupported competition at line {line}: {competition}")
            match_id = row["source_match_id"].strip()
            if not match_id or match_id in seen:
                raise ValueError(f"Missing or duplicate match ID at line {line}")
            seen.add(match_id)
            if row["status"].strip().lower() != "finished":
                raise ValueError(f"Non-finished match in archive at line {line}")
            kickoff = datetime.fromisoformat(row["kickoff"].replace("Z", "+00:00"))
            matches.append(Match(
                match_id=f"archive:{match_id}",
                competition_id=competition,
                home_team_id=f"football-data:{row['home_team_id'].strip()}",
                away_team_id=f"football-data:{row['away_team_id'].strip()}",
                kickoff=kickoff,
                status="finished",
                home_score=int(row["home_score"]),
                away_score=int(row["away_score"]),
                home_team_name=row["home_team_name"].strip(),
                away_team_name=row["away_team_name"].strip(),
            ))
    return matches


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=Path("data/import/pronos_historical_matches.csv"))
    parser.add_argument("--db", type=Path, default=Path("data/ub200_intelligence.db"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not args.csv.is_file():
        parser.error(f"Archive not found: {args.csv}")
    matches = load_archive(args.csv)
    if args.dry_run:
        print(f"VALIDATION OK: {len(matches)} finished matches; no database changed.")
        return 0
    store = SQLiteStore(args.db)
    imported = store.upsert_matches(matches)
    print(f"IMPORT OK: {imported} finished matches written to {args.db}")
    for competition in sorted(ALLOWED_COMPETITIONS):
        count = sum(match.competition_id == competition for match in matches)
        print(f"{competition}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
