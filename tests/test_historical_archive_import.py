import csv
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from ub200_intelligence.domain import Match
from ub200_intelligence.storage import SQLiteStore


def _write_archive(path: Path, *, home_score: int, away_score: int) -> None:
    fields = [
        "source_match_id", "competition_id", "kickoff", "status",
        "home_team_id", "home_team_name", "away_team_id", "away_team_name",
        "home_score", "away_score",
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerow({
            "source_match_id": "source-1", "competition_id": "PL",
            "kickoff": "2026-08-15T16:30:00+00:00", "status": "finished",
            "home_team_id": "fd:1", "home_team_name": "Arsenal",
            "away_team_id": "fd:2", "away_team_name": "Chelsea",
            "home_score": home_score, "away_score": away_score,
        })


def _run_import(csv_path: Path, db_path: Path) -> None:
    subprocess.run(
        [
            sys.executable, "scripts/import_historical_archive.py",
            "--csv", str(csv_path), "--db", str(db_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def test_historical_archive_does_not_duplicate_existing_canonical_fixture(tmp_path):
    db = tmp_path / "history.db"
    csv_path = tmp_path / "archive.csv"
    store = SQLiteStore(db)
    store.upsert_matches([Match(
        match_id="fd:fixture-1", competition_id="PL",
        home_team_id="fd:1", away_team_id="fd:2",
        kickoff=datetime(2026, 8, 15, 16, 30, tzinfo=timezone.utc),
        status="finished", home_score=2, away_score=0,
        home_team_name="Arsenal", away_team_name="Chelsea",
    )])
    _write_archive(csv_path, home_score=2, away_score=0)
    _run_import(csv_path, db)
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT COUNT(*) FROM matches WHERE competition_id='PL'").fetchone()[0] == 1
        decision = con.execute(
            "SELECT payload_json FROM legacy_archive_records WHERE dataset='pronos-historical-archive-reconciliation'"
        ).fetchone()[0]
    assert "matched_existing_same_score" in decision


def test_historical_archive_never_overwrites_conflicting_canonical_score(tmp_path):
    db = tmp_path / "history-conflict.db"
    csv_path = tmp_path / "archive-conflict.csv"
    store = SQLiteStore(db)
    store.upsert_matches([Match(
        match_id="fd:fixture-2", competition_id="PL",
        home_team_id="fd:1", away_team_id="fd:2",
        kickoff=datetime(2026, 8, 15, 16, 30, tzinfo=timezone.utc),
        status="finished", home_score=2, away_score=0,
        home_team_name="Arsenal", away_team_name="Chelsea",
    )])
    _write_archive(csv_path, home_score=1, away_score=0)
    _run_import(csv_path, db)
    with sqlite3.connect(db) as con:
        score = con.execute(
            "SELECT home_score,away_score FROM matches WHERE match_id='fd:fixture-2'"
        ).fetchone()
        decision = con.execute(
            "SELECT payload_json FROM legacy_archive_records WHERE dataset='pronos-historical-archive-reconciliation'"
        ).fetchone()[0]
    assert score == (2, 0)
    assert "score_conflict_existing_preserved" in decision
