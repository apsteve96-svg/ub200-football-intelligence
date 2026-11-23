"""SQLite persistence for normalized core records."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Iterable

from .domain import Match


SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS matches (
    match_id TEXT PRIMARY KEY,
    competition_id TEXT NOT NULL,
    home_team_id TEXT NOT NULL,
    away_team_id TEXT NOT NULL,
    kickoff TEXT NOT NULL,
    status TEXT NOT NULL,
    home_score INTEGER,
    away_score INTEGER,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_matches_competition_kickoff ON matches(competition_id, kickoff);
CREATE INDEX IF NOT EXISTS idx_matches_home_kickoff ON matches(home_team_id, kickoff);
CREATE INDEX IF NOT EXISTS idx_matches_away_kickoff ON matches(away_team_id, kickoff);
CREATE TABLE IF NOT EXISTS standings (
    competition_id TEXT NOT NULL,
    season INTEGER,
    team_id TEXT NOT NULL,
    team_name TEXT NOT NULL,
    position INTEGER NOT NULL,
    played INTEGER NOT NULL,
    won INTEGER NOT NULL,
    draw INTEGER NOT NULL,
    lost INTEGER NOT NULL,
    goals_for INTEGER NOT NULL,
    goals_against INTEGER NOT NULL,
    points INTEGER NOT NULL,
    retrieved_at TEXT NOT NULL,
    PRIMARY KEY (competition_id, season, team_id)
);
CREATE TABLE IF NOT EXISTS provider_payloads (
    provider TEXT NOT NULL,
    resource_key TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY(provider, resource_key)
);
"""


class SQLiteStore:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as con:
            con.executescript(SCHEMA)

    def connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path)
        con.row_factory = sqlite3.Row
        return con

    def upsert_matches(self, matches: Iterable[Match]) -> int:
        rows = [
            (m.match_id, m.competition_id, m.home_team_id, m.away_team_id,
             m.kickoff.astimezone().isoformat(), m.status, m.home_score, m.away_score)
            for m in matches
        ]
        if not rows:
            return 0
        with self.connect() as con:
            con.executemany(
                """INSERT INTO matches
                (match_id, competition_id, home_team_id, away_team_id, kickoff, status, home_score, away_score)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(match_id) DO UPDATE SET
                  competition_id=excluded.competition_id,
                  home_team_id=excluded.home_team_id,
                  away_team_id=excluded.away_team_id,
                  kickoff=excluded.kickoff, status=excluded.status,
                  home_score=excluded.home_score, away_score=excluded.away_score,
                  updated_at=CURRENT_TIMESTAMP""",
                rows,
            )
        return len(rows)

    def count_matches(self, competition_id: str | None = None) -> int:
        with self.connect() as con:
            if competition_id is None:
                return int(con.execute("SELECT COUNT(*) FROM matches").fetchone()[0])
            return int(con.execute("SELECT COUNT(*) FROM matches WHERE competition_id=?", (competition_id,)).fetchone()[0])
