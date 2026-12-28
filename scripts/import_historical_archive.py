"""Import the sanitized historical archive without duplicating canonical fixtures."""
from __future__ import annotations

import argparse
import os
import csv
from datetime import datetime, timezone
from pathlib import Path

from ub200_intelligence.domain import Match
from ub200_intelligence.storage import SQLiteStore
from ub200_intelligence.postgres_store import open_store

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
            if kickoff.tzinfo is None or kickoff.utcoffset() is None:
                raise ValueError(f"Naive kickoff timestamp at line {line}")
            matches.append(Match(
                match_id=f"archive:{match_id}",
                competition_id=competition,
                home_team_id=row["home_team_id"].strip(),
                away_team_id=row["away_team_id"].strip(),
                kickoff=kickoff,
                status="finished",
                home_score=int(row["home_score"]),
                away_score=int(row["away_score"]),
                home_team_name=row["home_team_name"].strip(),
                away_team_name=row["away_team_name"].strip(),
            ))
    return matches


def reconcile_archive(store: SQLiteStore, archive_matches: list[Match]) -> tuple[list[Match], dict[str, int]]:
    """Keep canonical fixtures authoritative and audit duplicates/conflicts before import.

    Read the relevant canonical fixtures through one database connection, then reconcile
    the archive in memory. This avoids opening one PostgreSQL connection per archive row.
    """
    to_write: list[Match] = []
    counts = {"new_archive_rows": 0, "matched_existing": 0, "filled_missing_scores": 0,
              "score_conflicts": 0, "ambiguous_matches": 0}
    audit_rows = []
    existing_by_key: dict[tuple[str, str, str, str], list[object]] = {}

    placeholders = ",".join("?" for _ in ALLOWED_COMPETITIONS)
    query = f"""SELECT match_id,kickoff,home_score,away_score,status,
                       competition_id,home_team_id,away_team_id
                FROM matches
                WHERE competition_id IN ({placeholders})"""
    with store.connect() as con:
        existing_rows = con.execute(query, tuple(sorted(ALLOWED_COMPETITIONS))).fetchall()

    for row in existing_rows:
        kickoff = datetime.fromisoformat(str(row["kickoff"]))
        if kickoff.tzinfo is None or kickoff.utcoffset() is None:
            kickoff = kickoff.replace(tzinfo=timezone.utc)
        day = kickoff.astimezone(timezone.utc).date().isoformat()
        key = (
            str(row["competition_id"]), str(row["home_team_id"]),
            str(row["away_team_id"]), day,
        )
        existing_by_key.setdefault(key, []).append(row)

    for item in archive_matches:
        day = item.kickoff.astimezone(timezone.utc).date().isoformat()
        key = (item.competition_id, item.home_team_id, item.away_team_id, day)
        candidates = existing_by_key.get(key, [])

        decision = "new_archive_row"
        matched_id = None
        if len(candidates) > 1:
            decision = "ambiguous_existing_fixtures"
            counts["ambiguous_matches"] += 1
        elif len(candidates) == 1:
            existing = candidates[0]
            matched_id = str(existing["match_id"])
            old_home, old_away = existing["home_score"], existing["away_score"]
            if old_home is not None and old_away is not None:
                if (int(old_home), int(old_away)) == (item.home_score, item.away_score):
                    decision = "matched_existing_same_score"
                    counts["matched_existing"] += 1
                else:
                    decision = "score_conflict_existing_preserved"
                    counts["score_conflicts"] += 1
            else:
                decision = "filled_existing_missing_score"
                counts["filled_missing_scores"] += 1
                to_write.append(Match(
                    match_id=matched_id, competition_id=item.competition_id,
                    home_team_id=item.home_team_id, away_team_id=item.away_team_id,
                    kickoff=datetime.fromisoformat(str(existing["kickoff"])),
                    status="finished", home_score=item.home_score, away_score=item.away_score,
                    home_team_name=item.home_team_name, away_team_name=item.away_team_name,
                ))
        else:
            counts["new_archive_rows"] += 1
            to_write.append(item)

        audit_rows.append({
            "dataset": "pronos-historical-archive-reconciliation",
            "record_id": item.match_id,
            "source_key": "data/import/pronos_historical_matches.csv",
            "payload": {
                "competition_id": item.competition_id,
                "kickoff": item.kickoff.isoformat(),
                "home_team_id": item.home_team_id,
                "away_team_id": item.away_team_id,
                "home_score": item.home_score,
                "away_score": item.away_score,
                "decision": decision,
                "matched_existing_id": matched_id,
            },
        })
    if audit_rows:
        store.upsert_legacy_archive_records(audit_rows)
    return to_write, counts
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
    store = open_store() if os.getenv('UB200_DATABASE_URL', '').strip() else SQLiteStore(args.db)
    to_write, report = reconcile_archive(store, matches)
    written = store.upsert_matches(to_write)
    print(
        f"HISTORICAL ARCHIVE — source_rows={len(matches)} rows_written={written} "
        f"reconciliation={report}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
