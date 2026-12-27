"""Import 11footy historical match statistics into UB200 without duplicating score history.

11footy is licensed CC BY-NC 4.0. This importer is intended for private,
non-commercial research and keeps the source database outside the repository.
"""
from __future__ import annotations

import argparse
import os
import json
import sqlite3
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ub200_intelligence.identity import normalize_team_name
from ub200_intelligence.storage import SQLiteStore
from ub200_intelligence.postgres_store import open_store

SOURCE_COMPETITION_CODES = {"PL": "PL", "PD": "LL", "SA": "SA", "BL1": "BL", "FL1": "L1"}
CLUB_NAME_TOKENS = {
    "1", "04", "05", "07", "29", "63", "1846", "1899", "1907", "1909",
    "1910", "1913", "1901", "aj", "ogc", "es", "fc", "afc", "cf", "sc", "ac", "as", "ud",
    "cd", "rc", "rcd", "cfc", "bc", "osc", "sco", "sv", "vfb", "vfl",
    "tsg", "fsv", "ss", "ssc", "us", "acf", "calcio", "balompie",
    "futbol", "football", "club", "de",
}
TEAM_KEY_ALIASES = {
    "1fckoln": "cologne",
    "bayern munchen": "bayern munich",
    "koln": "cologne",
    "hamburger": "hamburg",
    "internazionale milano": "internazionale",
    "deportivo la coruna": "deportivo",
    "espanyol barcelona": "espanyol",
    "rayo vallecano madrid": "rayo vallecano",
    "real racing santander": "racing santander",
    "racing lens": "lens",
    "strasbourg alsace": "strasbourg",
    "olympique lyonnais": "lyon",
    "olympique marseille": "marseille",
    "stade reims": "reims",
    "stade brestois": "brest",
}


def _team_key(name: str) -> str:
    """Normalize only known club wrappers; collisions remain ambiguous and abstain."""
    tokens = [
        token for token in normalize_team_name(name).split()
        if token not in CLUB_NAME_TOKENS and not token.isdigit()
    ]
    key = " ".join(tokens)
    return TEAM_KEY_ALIASES.get(key, key)


def _tables(con: sqlite3.Connection) -> set[str]:
    return {
        str(row[0]) for row in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }


def _utc(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _int(value: Any) -> int | None:
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if parsed >= 0 else None


def _source_team_names(con: sqlite3.Connection) -> dict[str, str]:
    return {
        str(row["team_id"]): str(row["name"])
        for row in con.execute("SELECT team_id,name FROM teams")
        if row["name"]
    }


def _target_team_map(store: SQLiteStore) -> dict[str, str]:
    grouped: dict[str, set[str]] = {}
    for team_id, name in store.list_teams().items():
        normalized = _team_key(name)
        if normalized:
            grouped.setdefault(normalized, set()).add(str(team_id))
    # Ambiguous names are deliberately excluded; never fuzzy-merge clubs.
    return {
        name: next(iter(team_ids))
        for name, team_ids in grouped.items()
        if len(team_ids) == 1
    }


def _match_stats(
    source: sqlite3.Connection,
    source_match_id: int,
    home_source_id: str,
    away_source_id: str,
    home_target_id: str,
    away_target_id: str,
    tables: set[str],
) -> dict[str, Any]:
    result: dict[str, Any] = {}
    if "match_team_statistics" in tables:
        rows = source.execute(
            """SELECT team_id,layer,shots,shots_on_target,corners,fouls,
                      yellow_cards,red_cards
               FROM match_team_statistics WHERE match_id=?""",
            (source_match_id,),
        ).fetchall()
        by_team: dict[str, list[sqlite3.Row]] = {}
        for row in rows:
            by_team.setdefault(str(row["team_id"]), []).append(row)
        for source_id, target_side in (
            (home_source_id, "home"), (away_source_id, "away")
        ):
            choices = by_team.get(source_id, [])
            chosen = next((r for r in choices if r["layer"] == "report"), None)
            if chosen is None:
                chosen = next((r for r in choices if r["layer"] == "feed"), None)
            if chosen is None:
                continue
            for source_key, target_key in (
                ("shots", "shots"), ("shots_on_target", "shots_on_target"),
                ("corners", "corners"), ("fouls", "fouls"),
                ("yellow_cards", "yellow_cards"), ("red_cards", "red_cards"),
            ):
                value = _int(chosen[source_key])
                if value is not None:
                    result[f"{target_side}_{target_key}"] = value
        # A feed row with both sides at zero for fouls and corners is a stub,
        # not evidence that both teams recorded zero.
        feed_rows = [
            row for row in rows
            if row["layer"] == "feed" and str(row["team_id"]) in {
                home_source_id, away_source_id
            }
        ]
        has_report_for_both = all(
            any(row["layer"] == "report" for row in by_team.get(team_id, []))
            for team_id in (home_source_id, away_source_id)
        )
        if len(feed_rows) == 2 and not has_report_for_both:
            if all((_int(row["corners"]) or 0) == 0 and (_int(row["fouls"]) or 0) == 0
                   for row in feed_rows):
                for side in ("home", "away"):
                    result.pop(f"{side}_corners", None)
                    result.pop(f"{side}_fouls", None)

    if "shots" in tables:
        rows = source.execute(
            """SELECT team_id,SUM(xg) AS total_xg,COUNT(xg) AS xg_count
               FROM shots WHERE match_id=? AND xg IS NOT NULL GROUP BY team_id""",
            (source_match_id,),
        ).fetchall()
        for row in rows:
            team_id = str(row["team_id"])
            side = "home" if team_id == home_source_id else "away" if team_id == away_source_id else None
            if side and row["xg_count"]:
                result[f"{side}_xg"] = float(row["total_xg"])

    if "player_match_event_counts" in tables:
        rows = source.execute(
            """SELECT team_id,SUM(big_chances) AS total
               FROM player_match_event_counts
               WHERE match_id=? AND big_chances IS NOT NULL GROUP BY team_id""",
            (source_match_id,),
        ).fetchall()
        for row in rows:
            team_id = str(row["team_id"])
            side = "home" if team_id == home_source_id else "away" if team_id == away_source_id else None
            if side and row["total"] is not None:
                result[f"{side}_big_chances"] = int(row["total"])

    if "match_events" in tables:
        events = source.execute(
            """SELECT team_id,related_team_id,minute,added_minute,kind,layer,period
               FROM match_events
               WHERE match_id=? AND kind IN ('goal','penalty_goal','own_goal')
                 AND period IN (1,2)""",
            (source_match_id,),
        ).fetchall()
        priority = ("correction", "summary", "play_by_play")
        selected_layer = next(
            (layer for layer in priority if any(row["layer"] == layer for row in events)),
            None,
        )
        if selected_layer:
            home_minutes: list[int] = []
            away_minutes: list[int] = []
            for event in events:
                if event["layer"] != selected_layer:
                    continue
                source_team = (
                    str(event["related_team_id"])
                    if event["kind"] == "own_goal" and event["related_team_id"] is not None
                    else str(event["team_id"])
                )
                minute = _int(event["minute"])
                added = _int(event["added_minute"]) or 0
                if minute is None:
                    continue
                actual_minute = min(130, minute + added)
                if source_team == home_source_id:
                    home_minutes.append(actual_minute)
                elif source_team == away_source_id:
                    away_minutes.append(actual_minute)
            if home_minutes:
                result["home_goal_minutes"] = sorted(home_minutes)
            if away_minutes:
                result["away_goal_minutes"] = sorted(away_minutes)

    return result


def _find_existing_match(
    target: sqlite3.Connection,
    competition: str,
    home_id: str,
    away_id: str,
    kickoff: datetime,
    kickoff_precision: str = "minute",
) -> str | None:
    rows = target.execute(
        """SELECT match_id,kickoff FROM matches
           WHERE competition_id=? AND home_team_id=? AND away_team_id=?""",
        (competition, home_id, away_id),
    ).fetchall()
    matches = []
    for row in rows:
        existing = _utc(row["kickoff"])
        if not existing:
            continue
        if kickoff_precision == "date" and existing.date() == kickoff.date():
            matches.append(str(row["match_id"]))
        elif abs((existing - kickoff).total_seconds()) <= 12 * 3600:
            matches.append(str(row["match_id"]))
    return matches[0] if len(matches) == 1 else None

def _target_match_index(target: sqlite3.Connection, competition: str) -> dict[tuple[str, str], list[tuple[datetime, str]]]:
    """Load the target competition's fixture identities once, avoiding per-row scans."""
    index: dict[tuple[str, str], list[tuple[datetime, str]]] = {}
    rows = target.execute(
        """SELECT match_id,home_team_id,away_team_id,kickoff
           FROM matches WHERE competition_id=?""",
        (competition,),
    ).fetchall()
    for row in rows:
        kickoff = _utc(row["kickoff"])
        if kickoff is None:
            continue
        key = (str(row["home_team_id"]), str(row["away_team_id"]))
        index.setdefault(key, []).append((kickoff, str(row["match_id"])))
    return index


def _find_indexed_match(
    index: dict[tuple[str, str], list[tuple[datetime, str]]],
    home_id: str,
    away_id: str,
    kickoff: datetime,
    kickoff_precision: str,
) -> str | None:
    candidates = index.get((home_id, away_id), [])
    matches = [
        match_id for existing, match_id in candidates
        if (
            existing.date() == kickoff.date()
            if kickoff_precision == "date"
            else abs((existing - kickoff).total_seconds()) <= 12 * 3600
        )
    ]
    return matches[0] if len(matches) == 1 else None


def import_11footy(
    source_path: str | Path,
    target_path: str | Path,
    *,
    competition_code: str,
    release_tag: str,
    source_competition_code: str | None = None,
) -> dict[str, Any]:
    source_path = Path(source_path)
    if not source_path.is_file():
        raise FileNotFoundError(source_path)
    store = open_store() if os.getenv('UB200_DATABASE_URL', '').strip() else SQLiteStore(target_path)
    # The upstream archives are temporary workflow inputs. Add local lookup indexes
    # to the decompressed copy so per-match statistics queries do not rescan large
    # event/shot tables thousands of times. The original .xz release remains untouched.
    source = sqlite3.connect(source_path)
    source.row_factory = sqlite3.Row
    try:
        tables = _tables(source)
        for table in (
            "match_team_statistics", "shots",
            "player_match_event_counts", "match_events",
        ):
            if table in tables:
                source.execute(
                    f"CREATE INDEX IF NOT EXISTS ub200_{table}_match_id_idx "
                    f"ON {table}(match_id)"
                )
        source.commit()
        required = {"format_version", "matches", "teams", "match_team_statistics"}
        missing = sorted(required - tables)
        if missing:
            raise ValueError(f"11footy database missing tables: {missing}")
        metadata = source.execute("SELECT * FROM format_version LIMIT 1").fetchone()
        if metadata is None or str(metadata["dataset"]).casefold() != "11footy":
            raise ValueError("source database is not an 11footy release")
        license_value = str(metadata["licence"] or "")
        if "CC BY-NC 4.0" not in license_value.upper():
            raise ValueError(f"unexpected 11footy licence: {license_value!r}")

        source_names = _source_team_names(source)
        target_names = _target_team_map(store)
        unmapped_teams: set[str] = set()
        counts: Counter[str] = Counter()
        field_coverage: Counter[str] = Counter()
        now = datetime.now(timezone.utc).isoformat()
        source_code = source_competition_code or SOURCE_COMPETITION_CODES[competition_code]
        matches = source.execute(
            """SELECT match_id,competition_code,kickoff_utc,kickoff_precision,status,
                      home_team_id,away_team_id,home_goals,away_goals
               FROM matches
               WHERE competition_code=? AND lower(status)='played'
                 AND home_goals IS NOT NULL AND away_goals IS NOT NULL
               ORDER BY kickoff_utc,match_id""",
            (source_code,),
        ).fetchall()

        stats_items: list[dict[str, Any]] = []
        with store.connect() as target:
            match_index = _target_match_index(target, competition_code)
            for row_number, row in enumerate(matches, start=1):
                if row_number == 1 or row_number % 500 == 0 or row_number == len(matches):
                    print(
                        f"11footy {competition_code}: {row_number}/{len(matches)} matches scanned",
                        file=sys.stderr,
                        flush=True,
                    )
                source_home = str(row["home_team_id"])
                source_away = str(row["away_team_id"])
                home_name = source_names.get(source_home)
                away_name = source_names.get(source_away)
                if not home_name or not away_name:
                    counts["missing_source_team_name"] += 1
                    continue
                home_target = target_names.get(_team_key(home_name))
                away_target = target_names.get(_team_key(away_name))
                if not home_target:
                    unmapped_teams.add(home_name)
                if not away_target:
                    unmapped_teams.add(away_name)
                if not home_target or not away_target:
                    counts["unmapped_team_match"] += 1
                    continue
                kickoff = _utc(row["kickoff_utc"])
                if kickoff is None:
                    counts["invalid_kickoff"] += 1
                    continue

                kickoff_precision = str(row["kickoff_precision"] or "minute")
                existing_id = _find_indexed_match(
                    match_index, home_target, away_target, kickoff, kickoff_precision,
                )
                match_id = existing_id or f"11footy:{competition_code}:{row['match_id']}"
                if existing_id is None:
                    target.execute(
                        """INSERT OR IGNORE INTO matches
                           (match_id,competition_id,home_team_id,away_team_id,kickoff,
                            status,home_score,away_score)
                           VALUES (?,?,?,?,?,'finished',?,?)""",
                        (
                            match_id, f"11footy:{competition_code}", home_target,
                            away_target, kickoff.isoformat(), int(row["home_goals"]),
                            int(row["away_goals"]),
                        ),
                    )
                    counts["advanced_only_match_rows"] += 1
                    match_index.setdefault((home_target, away_target), []).append(
                        (kickoff, match_id)
                    )

                stats = _match_stats(
                    source, int(row["match_id"]), source_home, source_away,
                    home_target, away_target, tables,
                )
                if not stats:
                    counts["matches_without_advanced_stats"] += 1
                    continue

                # Merge previous provider payloads so a newer 11footy import does not
                # erase fields collected from Sportmonks or another source.
                previous = target.execute(
                    """SELECT stats_json FROM advanced_stats
                       WHERE match_id=? ORDER BY retrieved_at ASC,provider ASC""",
                    (match_id,),
                ).fetchall()
                merged: dict[str, Any] = {}
                for previous_row in previous:
                    try:
                        old = json.loads(previous_row["stats_json"] or "{}")
                    except (TypeError, ValueError, json.JSONDecodeError):
                        continue
                    if isinstance(old, dict):
                        merged.update(old)
                merged.update(stats)
                for key, value in stats.items():
                    if value is not None:
                        field_coverage[key] += 1
                stats_items.append({
                    "match_id": match_id,
                    "provider": "11footy",
                    "provider_fixture_id": str(row["match_id"]),
                    "competition_id": competition_code,
                    "kickoff": kickoff.isoformat(),
                    "retrieved_at": now,
                    "stats": merged,
                    "raw_json": json.dumps({
                        "dataset": "11footy",
                        "release": release_tag,
                        "license": license_value,
                        "source_match_id": int(row["match_id"]),
                    }, ensure_ascii=False, sort_keys=True),
                })
                counts["advanced_matches_imported"] += 1

        store.upsert_advanced_stats(stats_items)
        return {
            "source": "11footy",
            "release": release_tag,
            "competition": competition_code,
            "source_competition_code": source_code,
            "source_matches": len(matches),
            "counts": dict(counts),
            "field_coverage": dict(field_coverage),
            "unmapped_team_names": sorted(unmapped_teams),
            "license": license_value,
        }
    finally:
        source.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="Decompressed 11footy SQLite database")
    parser.add_argument("--db", default="data/backtest/pronos_imported.db")
    parser.add_argument("--competition-code", required=True, choices=("PL", "PD", "SA", "BL1", "FL1"))
    parser.add_argument("--source-competition-code", help="11footy code; defaults from UB200 competition")
    parser.add_argument("--release-tag", default="11footy-2026-11-10")
    args = parser.parse_args()
    result = import_11footy(
        args.input, args.db, competition_code=args.competition_code,
        release_tag=args.release_tag,
        source_competition_code=args.source_competition_code,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
