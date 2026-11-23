"""Safe migration of historical football data from the two legacy project databases.

Only fixtures/results/team names and standings are imported. Telegram users,
tokens, API caches, predictions, odds caches and operational logs are excluded.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .domain import Match
from .providers.football_data import StandingRow
from .storage import SQLiteStore


def _tables(connection: sqlite3.Connection) -> set[str]:
    return {
        row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }


def _date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _provider_id(value: object, source: str = "fd") -> str:
    text = str(value)
    return text if ":" in text else f"{source}:{text}"


def import_lassiprono(database_path: str | Path, store: SQLiteStore) -> dict[str, int]:
    """Import matches and standings from LassiProno's app/database.py schema."""
    path = Path(database_path).expanduser()
    if not path.is_file():
        raise FileNotFoundError(path)
    with sqlite3.connect(path) as con:
        con.row_factory = sqlite3.Row
        tables = _tables(con)
        matches = []
        standings = []
        if "matches" in tables:
            for row in con.execute("SELECT * FROM matches"):
                kickoff = _date(row["utc_date"])
                if kickoff is None or row["home_id"] is None or row["away_id"] is None:
                    continue
                hg, ag = row["home_score"], row["away_score"]
                if hg is None or ag is None:
                    hg = ag = None
                matches.append(Match(
                    match_id=_provider_id(row["id"]),
                    competition_id=str(row["competition_code"] or "unknown"),
                    home_team_id=_provider_id(row["home_id"]),
                    away_team_id=_provider_id(row["away_id"]),
                    kickoff=kickoff,
                    status=str(row["status"] or "unknown").lower(),
                    home_score=hg,
                    away_score=ag,
                    home_team_name=row["home_name"],
                    away_team_name=row["away_name"],
                ))
        if "standings" in tables:
            for row in con.execute("SELECT * FROM standings"):
                if row["team_id"] is None or row["position"] is None:
                    continue
                standings.append(StandingRow(
                    competition_id=str(row["competition_code"] or "unknown"),
                    season=row["season_id"],
                    position=int(row["position"]),
                    team_id=_provider_id(row["team_id"]),
                    team_name=str(row["team_name"] or ""),
                    played=int(row["played"] or 0),
                    won=int(row["won"] or 0),
                    draw=int(row["drawn"] or 0),
                    lost=int(row["lost"] or 0),
                    goals_for=int(row["goals_for"] or 0),
                    goals_against=int(row["goals_against"] or 0),
                    points=int(row["points"] or 0),
                ))
    return {
        "matches": store.upsert_matches(matches),
        "standings": store.upsert_standings(standings),
    }


def import_pronos_engine(database_path: str | Path, store: SQLiteStore) -> dict[str, int]:
    """Import fixtures/results from Pronos Engine's common.py matches schema."""
    path = Path(database_path).expanduser()
    if not path.is_file():
        raise FileNotFoundError(path)
    with sqlite3.connect(path) as con:
        con.row_factory = sqlite3.Row
        if "matches" not in _tables(con):
            raise ValueError("Pronos Engine database has no matches table")
        columns = {row["name"] for row in con.execute("PRAGMA table_info(matches)")}
        required = {"match_id", "league", "utc_date", "status", "home_id", "home", "away_id", "away"}
        if not required.issubset(columns):
            raise ValueError("Unrecognized Pronos Engine matches schema")
        matches = []
        for row in con.execute("SELECT * FROM matches"):
            kickoff = _date(row["utc_date"])
            if kickoff is None or row["home_id"] is None or row["away_id"] is None:
                continue
            source = str(row["source"] or "fd") if "source" in columns else "fd"
            hg = row["hg"] if "hg" in columns else None
            ag = row["ag"] if "ag" in columns else None
            if hg is None or ag is None:
                hg = ag = None
            matches.append(Match(
                match_id=_provider_id(row["match_id"], source),
                competition_id=str(row["league"] or "unknown"),
                home_team_id=_provider_id(row["home_id"], source),
                away_team_id=_provider_id(row["away_id"], source),
                kickoff=kickoff,
                status=str(row["status"] or "unknown").lower(),
                home_score=hg,
                away_score=ag,
                home_team_name=row["home"],
                away_team_name=row["away"],
            ))
    return {"matches": store.upsert_matches(matches), "standings": 0}
