"""Safe migration of football data from the two legacy project databases.

Imports fixtures/results, team names, standings, aggregated market snapshots,
advanced match statistics and reported news. Telegram users, tokens, API caches,
operational logs and old predictions are deliberately excluded.
"""
from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .domain import Evidence, EvidenceStatus, EvidenceType, Match
from .providers.football_data import StandingRow
from .storage import SQLiteStore


def _tables(connection: sqlite3.Connection) -> set[str]:
    return {
        row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }


def _date(value: str | float | int | None) -> datetime | None:
    if value is None:
        return None
    try:
        if isinstance(value, (float, int)):
            return datetime.fromtimestamp(float(value), timezone.utc)
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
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
        "market_snapshots": 0,
        "news_evidence": 0,
        "advanced_stats": 0,
        "team_stat_snapshots": 0,
        "legacy_archive_records": 0,
    }


def import_pronos_engine(database_path: str | Path, store: SQLiteStore) -> dict[str, int]:
    """Import sports data from Pronos Engine's common.py and optional module schemas."""
    path = Path(database_path).expanduser()
    if not path.is_file():
        raise FileNotFoundError(path)
    with sqlite3.connect(path) as con:
        con.row_factory = sqlite3.Row
        tables = _tables(con)
        if "matches" not in tables:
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

        market_snapshots = []
        if {"odds_events", "odds_snapshots"}.issubset(tables):
            query = """SELECT e.event_id, e.match_id, s.ts, s.market, s.outcome,
                              s.point, s.best, s.avg, s.fair, s.n
                       FROM odds_snapshots s
                       JOIN odds_events e ON e.event_id=s.event_id
                       WHERE e.match_id IS NOT NULL"""
            for row in con.execute(query):
                captured = _date(row["ts"])
                if captured is None:
                    continue
                market_snapshots.append({
                    "match_id": _provider_id(row["match_id"]),
                    "provider_event_id": row["event_id"],
                    "captured_at": captured.isoformat(),
                    "market": str(row["market"]),
                    "selection": str(row["outcome"]),
                    "line": row["point"] or 0,
                    "best_odds": row["best"],
                    "average_odds": row["avg"],
                    "fair_probability": row["fair"],
                    "bookmaker_count": row["n"] or 0,
                })

        news_evidence = []
        # Support both the legacy `news` table and the newer `online_news`
        # table. Legacy classifications are preserved as reported metadata only:
        # they are not promoted to confirmed injuries/suspensions.
        for news_table in ("news", "online_news"):
            if news_table not in tables:
                continue
            news_columns = {
                row["name"] for row in con.execute(f'PRAGMA table_info("{news_table}")')
            }
            for row in con.execute(f'SELECT * FROM "{news_table}"'):
                team_id = next(
                    (row[key] for key in ("mentioned_team_id", "query_team_id", "team_id")
                     if key in news_columns and row[key] is not None),
                    None,
                )
                team_name = next(
                    (row[key] for key in ("mentioned_team", "query_team", "team")
                     if key in news_columns and row[key]),
                    None,
                )
                if team_id is None:
                    continue
                title = str(row["title"] or "") if "title" in news_columns else ""
                link = row["link"] if "link" in news_columns else None
                published = _date(row["published"] if "published" in news_columns else None)
                retrieved = _date(
                    row["collected_ts"] if "collected_ts" in news_columns
                    else (row["seen"] if "seen" in news_columns else None)
                )
                retrieved = retrieved or datetime.now(timezone.utc)
                source_name = str(row["source"] or "Pronos Engine") if "source" in news_columns else "Pronos Engine"
                legacy_id = str(row["id"]) if "id" in news_columns and row["id"] is not None else ""
                identity = legacy_id or str(link or hashlib.sha256(
                    f"{news_table}|{source_name}|{title}|{retrieved.isoformat()}".encode()
                ).hexdigest())
                details = {
                    "title": title,
                    "team_name": team_name,
                    "legacy_table": news_table,
                }
                for key in ("player", "status", "severity", "method", "relevance"):
                    if key in news_columns and row[key] is not None:
                        details[f"legacy_{key}"] = row[key]
                news_evidence.append(Evidence(
                    evidence_id=f"pronos-news:{news_table}:{identity}",
                    subject_id=_provider_id(team_id),
                    evidence_type=EvidenceType.TEAM_NEWS,
                    status=EvidenceStatus.REPORTED,
                    source_name=source_name,
                    source_url=link,
                    published_at=published,
                    retrieved_at=retrieved,
                    details=details,
                ))

        team_stat_snapshots = []
        if "team_stats_daily" in tables:
            team_stat_columns = {row["name"] for row in con.execute("PRAGMA table_info(team_stats_daily)")}
            required_stats = {"team_id", "team_name", "league", "as_of_utc", "window_matches"}
            if required_stats.issubset(team_stat_columns):
                excluded = required_stats
                for row in con.execute("SELECT * FROM team_stats_daily"):
                    if row["team_id"] is None or not row["as_of_utc"]:
                        continue
                    team_stat_snapshots.append({
                        "team_id": _provider_id(row["team_id"]),
                        "team_name": str(row["team_name"] or ""),
                        "competition_id": str(row["league"] or "unknown"),
                        "as_of_utc": str(row["as_of_utc"]),
                        "window_matches": int(row["window_matches"]),
                        "stats": {key: row[key] for key in team_stat_columns - excluded},
                    })

        advanced_stats = []
        if "advanced_match_stats" in tables:
            stat_columns = {row["name"] for row in con.execute("PRAGMA table_info(advanced_match_stats)")}
            for row in con.execute("SELECT * FROM advanced_match_stats"):
                if not row["match_id"] or not row["provider"]:
                    continue
                excluded = {"match_id", "provider", "provider_fixture_id", "league", "utc_date", "collected_ts", "raw_json"}
                stats = {key: row[key] for key in stat_columns - excluded}
                retrieved = _date(row["collected_ts"] if "collected_ts" in stat_columns else None)
                advanced_stats.append({
                    "match_id": _provider_id(row["match_id"]),
                    "provider": str(row["provider"]),
                    "provider_fixture_id": row["provider_fixture_id"] if "provider_fixture_id" in stat_columns else None,
                    "competition_id": row["league"] if "league" in stat_columns else None,
                    "kickoff": row["utc_date"] if "utc_date" in stat_columns else None,
                    "retrieved_at": (retrieved or datetime.now(timezone.utc)).isoformat(),
                    "stats": stats,
                    "raw_json": row["raw_json"] if "raw_json" in stat_columns else None,
                })

    # Read audit-only legacy rows through a fresh connection: the source
    # connection above has already been closed at this point.
    legacy_archive_records = []
    with sqlite3.connect(path) as audit_con:
        audit_con.row_factory = sqlite3.Row
        audit_tables = _tables(audit_con)
        for dataset in ("match_features", "predictions", "picks", "evals", "tips"):
            if dataset not in audit_tables:
                continue
            for row in audit_con.execute(f'SELECT * FROM "{dataset}"'):
                payload = {key: row[key] for key in row.keys()}
                canonical = hashlib.sha256(
                    str(sorted(payload.items())).encode("utf-8")
                ).hexdigest()
                source_key = next(
                    (str(payload[key]) for key in ("match_id", "id")
                     if payload.get(key) is not None),
                    None,
                )
                legacy_archive_records.append({
                    "dataset": dataset,
                    "record_id": canonical,
                    "source_key": source_key,
                    "payload": payload,
                })

    return {
        "matches": store.upsert_matches(matches),
        "standings": 0,
        "market_snapshots": store.upsert_market_snapshots(market_snapshots),
        "news_evidence": store.upsert_evidence(news_evidence),
        "advanced_stats": store.upsert_advanced_stats(advanced_stats),
        "team_stat_snapshots": store.upsert_team_stat_snapshots(team_stat_snapshots),
        "legacy_archive_records": store.upsert_legacy_archive_records(legacy_archive_records),
    }
