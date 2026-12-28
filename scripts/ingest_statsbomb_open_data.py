"""Import StatsBomb Open Data into a namespaced, non-commercial research lane.

StatsBomb's repository describes the data as intended for research and asks users
to credit StatsBomb and use its logo when publishing derived research. Raw records
remain separate from canonical production fixtures and predictions.
"""
from __future__ import annotations

import argparse
from dataclasses import replace
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ub200_intelligence.postgres_store import open_store
from ub200_intelligence.providers.public_datasets import (
    PublicFileDownloader, PublicMatch, _make_match, persist_public_matches,
)
from ub200_intelligence.storage import SQLiteStore

BASE = "https://raw.githubusercontent.com/hudl/open-data/master/data"


def _utc_kickoff(day: str, clock: str | None) -> datetime:
    value = f"{day}T{clock or '12:00:00'}"
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _event_stats(events: list[dict[str, Any]], home: str, away: str) -> dict[str, Any]:
    values: dict[str, dict[str, float]] = {
        home: {"shots": 0, "shots_on_target": 0, "xg": 0.0, "yellow_cards": 0, "red_cards": 0, "corners": 0, "fouls": 0},
        away: {"shots": 0, "shots_on_target": 0, "xg": 0.0, "yellow_cards": 0, "red_cards": 0, "corners": 0, "fouls": 0},
    }
    for event in events:
        team = (event.get("team") or {}).get("name")
        if team not in values:
            continue
        kind = (event.get("type") or {}).get("name", "")
        detail = event.get(kind.lower().replace(" ", "_")) or {}
        if kind == "Shot":
            values[team]["shots"] += 1
            values[team]["xg"] += float(detail.get("statsbomb_xg") or 0)
            outcome = (detail.get("outcome") or {}).get("name", "")
            if outcome in {"Goal", "Saved", "Saved To Post"}:
                values[team]["shots_on_target"] += 1
        elif kind == "Pass" and (detail.get("type") or {}).get("name") == "Corner":
            values[team]["corners"] += 1
        elif kind == "Foul Committed":
            values[team]["fouls"] += 1
        elif kind == "Foul Won":
            pass
        elif kind == "Bad Behaviour":
            card = (detail.get("card") or {}).get("name", "")
            if "Yellow" in card:
                values[team]["yellow_cards"] += 1
            if "Red" in card:
                values[team]["red_cards"] += 1
    output: dict[str, Any] = {}
    for side, team in (("home", home), ("away", away)):
        for field, number in values[team].items():
            output[f"{side}_{field}"] = round(number, 4) if field == "xg" else int(number)
    output["events_count"] = len(events)
    return output


def _compact_lineups(lineups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep source-backed squad identities and positions without guessing availability."""
    return [
        {
            "team_id": team.get("team_id"),
            "team_name": team.get("team_name"),
            "players": [
                {
                    "player_id": player.get("player_id"),
                    "player_name": player.get("player_name"),
                    "player_nickname": player.get("player_nickname"),
                    "jersey_number": player.get("jersey_number"),
                    "country": player.get("country"),
                    "cards": player.get("cards", []),
                    "positions": [
                        {
                            "position_id": position.get("position_id"),
                            "position": position.get("position"),
                            "from": position.get("from"),
                            "to": position.get("to"),
                        }
                        for position in player.get("positions", [])
                    ],
                }
                for player in team.get("lineup", [])
            ],
        }
        for team in lineups
    ]


def _fetch_json(downloader: PublicFileDownloader, url: str) -> Any:
    return json.loads(downloader.text(url))


def _competition_targets(competitions: list[dict[str, Any]]) -> list[tuple[Any, Any, str, str]]:
    """Accept both legacy nested seasons and the current flat StatsBomb manifest."""
    targets: list[tuple[Any, Any, str, str]] = []
    for comp in competitions:
        comp_id = comp.get("competition_id")
        comp_name = comp.get("competition_name", "Unknown")
        seasons = comp.get("seasons")
        if isinstance(seasons, list):
            for season in seasons:
                season_id = season.get("season_id")
                if comp_id is not None and season_id is not None:
                    targets.append((
                        comp_id, season_id, comp_name,
                        season.get("season_name", "Unknown"),
                    ))
        elif comp_id is not None and comp.get("season_id") is not None:
            targets.append((
                comp_id, comp["season_id"], comp_name,
                comp.get("season_name", "Unknown"),
            ))
    return targets


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=os.getenv("UB200_DB_PATH", "data/ub200_intelligence.db"))
    parser.add_argument("--max-matches", type=int, default=0, help="0 imports all available matches")
    parser.add_argument("--offset", type=int, default=0, help="Skip this many matches in the stable sorted archive")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    store = open_store() if os.getenv("UB200_DATABASE_URL", "").strip() else SQLiteStore(Path(args.db))
    downloader = PublicFileDownloader(timeout=30, max_bytes=40_000_000)
    competitions = _fetch_json(downloader, f"{BASE}/competitions.json")
    if not isinstance(competitions, list) or not competitions:
        raise RuntimeError("StatsBomb competitions manifest is empty or has an invalid schema")
    targets = _competition_targets(competitions)
    if not targets:
        raise RuntimeError("StatsBomb competitions manifest contains no usable competition/season IDs")
    collected: list[PublicMatch] = []
    failures: dict[str, str] = {}
    def load_competition(target):
        comp_id, season_id, comp_name, season_name = target
        url = f"{BASE}/matches/{comp_id}/{season_id}.json"
        return target, url, _fetch_json(downloader, url)
    targets_match = []
    with ThreadPoolExecutor(max_workers=max(1, min(args.workers, 6))) as pool:
        futures = {pool.submit(load_competition, target): target for target in targets}
        for future in as_completed(futures):
            target = futures[future]
            try:
                _target, url, matches = future.result()
                comp_id, season_id, comp_name, season_name = target
                for item in matches:
                    targets_match.append((item, comp_id, season_id, comp_name, season_name, url))
            except Exception as exc:
                comp_id, season_id, comp_name, season_name = target
                failures[f"competition:{comp_id}:season:{season_id}:{comp_name}:{season_name}"] = (
                    f"{type(exc).__name__}: {exc}"
                )
    # Keep a stable bounded set for workflow smoke runs; default is the complete archive.
    match_rows = targets_match
    match_rows.sort(key=lambda row: (row[1], row[2], row[0].get("match_date", "")))
    if args.offset < 0 or args.max_matches < 0:
        parser.error("--offset and --max-matches must be non-negative")
    total_matches_discovered = len(match_rows)
    match_rows = match_rows[args.offset:]
    if args.max_matches > 0:
        match_rows = match_rows[:args.max_matches]

    def enrich(row):
        item, comp_id, season_id, comp_name, season_name, matches_url = row
        match_id = item.get("match_id")
        home = (item.get("home_team") or {}).get("home_team_name")
        away = (item.get("away_team") or {}).get("away_team_name")
        day = item.get("match_date")
        if not match_id or not home or not away or not day:
            raise ValueError("match metadata lacks ID, date or both team names")
        kickoff = _utc_kickoff(day, item.get("kick_off"))
        competition = f"statsbomb:{comp_id}:{season_id}"
        match = _make_match(
            provider="statsbomb", competition=competition, kickoff=kickoff,
            home=home, away=away, status="finished",
            home_score=item.get("home_score"), away_score=item.get("away_score"),
        )
        match = replace(match, match_id=f"statsbomb:{match_id}")
        events_url = f"{BASE}/events/{match_id}.json"
        events = _fetch_json(downloader, events_url)
        stats = _event_stats(events, home, away)
        lineups_url = f"{BASE}/lineups/{match_id}.json"
        try:
            lineups = _fetch_json(downloader, lineups_url)
            # Compact, auditable snapshot; never infer injury or availability.
            stats["lineups"] = _compact_lineups(lineups)
            stats["lineups_status"] = "available"
        except Exception as exc:
            stats["lineups_status"] = "unavailable"
            stats["lineups_error"] = f"{type(exc).__name__}: {exc}"
        stats.update({
            "statsbomb_match_id": match_id, "competition_name": comp_name,
            "season_name": season_name, "statsbomb_competition_id": comp_id,
            "statsbomb_season_id": season_id, "lineups_source_url": lineups_url,
        })
        return PublicMatch(match, "statsbomb-open-data", events_url, stats=stats, raw=item)

    with ThreadPoolExecutor(max_workers=max(1, min(args.workers, 6))) as pool:
        futures = {pool.submit(enrich, row): row[0].get("match_id") for row in match_rows}
        for future in as_completed(futures):
            try:
                collected.append(future.result())
            except Exception as exc:
                failures[str(futures[future])] = f"{type(exc).__name__}: {exc}"
    persisted = persist_public_matches(store, collected) if collected else {"matches": 0, "advanced_stats": 0}
    report = {
        "source": "statsbomb-open-data", "license": "StatsBomb research data terms",
        "matches_discovered": total_matches_discovered, "offset": args.offset,
        "batch_matches_selected": len(match_rows), "records_imported": len(collected),
        "persisted": persisted, "failures": failures,
        "attribution_required": "StatsBomb (and StatsBomb logo for published research)",
        "production_prediction_feed": False,
    }
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0 if collected else 1


if __name__ == "__main__":
    raise SystemExit(main())
