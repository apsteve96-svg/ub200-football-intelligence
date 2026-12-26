"""OpenLigaDB public match-data adapter.

OpenLigaDB is an independent, no-key source for fixtures/results in selected
competitions. Its user-maintained data is supplemental and must be reconciled
against other sources before it can influence a production prediction.
"""
from __future__ import annotations

import hashlib
import os
import time
from datetime import datetime, timezone
from typing import Any

import requests

from ..identity import build_unique_team_name_index, normalize_team_name
from ..domain import Match

BASE_URL = "https://api.openligadb.de"
DEFAULT_LEAGUES = ("bl1", "bl2", "bl3")
SOURCE_URL = "https://www.openligadb.de"
LICENSE = "ODbL-1.0"


class OpenLigaDBError(RuntimeError):
    pass


def _parse_datetime(item: dict[str, Any]) -> datetime:
    raw = item.get("matchDateTimeUTC") or item.get("matchDateTime")
    if not raw:
        raise OpenLigaDBError("match has no kickoff timestamp")
    try:
        parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError as exc:
        raise OpenLigaDBError("match has invalid kickoff timestamp") from exc
    if parsed.tzinfo is None:
        raise OpenLigaDBError("match kickoff timestamp has no timezone")
    return parsed.astimezone(timezone.utc)


def _final_score(item: dict[str, Any]) -> tuple[int | None, int | None]:
    if not item.get("matchIsFinished"):
        return None, None
    results = item.get("matchResults") or []
    final = [
        row for row in results
        if isinstance(row, dict) and (
            row.get("resultTypeID") == 2
            or str(row.get("resultName") or "").casefold() in {"endergebnis", "final result"}
        )
    ]
    if not final:
        return None, None
    chosen = final[-1]
    try:
        home, away = int(chosen["pointsTeam1"]), int(chosen["pointsTeam2"])
    except (KeyError, TypeError, ValueError):
        return None, None
    return (home, away) if min(home, away) >= 0 else (None, None)


class OpenLigaDBClient:
    def __init__(self, *, session: Any = None, timeout: float = 15.0):
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self.timeout = timeout
        self.session = session or requests.Session()

    def get_matches(self, league: str, season: int) -> list[dict[str, Any]]:
        league = str(league).strip().lower()
        if not league or not 1900 <= int(season) <= 2200:
            raise ValueError("valid league shortcut and season are required")
        url = f"{BASE_URL}/getmatchdata/{league}/{int(season)}"
        last_error = None
        for attempt in range(3):
            try:
                response = self.session.get(
                    url,
                    headers={"User-Agent": "UB200-Football-Intelligence/1.0 (+https://github.com/apsteve96-svg/ub200-football-intelligence)",
                             "Accept": "application/json"},
                    timeout=self.timeout,
                )
                if response.status_code == 429 or response.status_code >= 500:
                    last_error = f"HTTP {response.status_code}"
                    if attempt < 2:
                        time.sleep(2 ** attempt)
                        continue
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, list):
                    raise OpenLigaDBError("OpenLigaDB response must be a JSON array")
                return [row for row in payload if isinstance(row, dict)]
            except requests.RequestException as exc:
                last_error = type(exc).__name__
                if attempt < 2:
                    time.sleep(2 ** attempt)
            except ValueError as exc:
                raise OpenLigaDBError("OpenLigaDB returned invalid JSON") from exc
        raise OpenLigaDBError(f"OpenLigaDB request failed ({last_error})")


def collect_openligadb(
    store: Any,
    *,
    client: OpenLigaDBClient | None = None,
    leagues: tuple[str, ...] = DEFAULT_LEAGUES,
    season: int | None = None,
    cache_hours: float = 24.0,
) -> dict[str, Any]:
    """Fetch independent match results, cache per league, and isolate failures."""
    if not leagues or cache_hours < 0:
        raise ValueError("leagues must be non-empty and cache_hours non-negative")
    now = datetime.now(timezone.utc)
    season = int(season if season is not None else (now.year if now.month >= 7 else now.year - 1))
    client = client or OpenLigaDBClient()
    team_index = build_unique_team_name_index(store.list_teams().items())
    reports: list[dict[str, Any]] = []
    totals = {"received": 0, "saved": 0, "aliases": 0}
    for league in leagues:
        league = league.strip().lower()
        if not league:
            continue
        cache_key = f"matches:{league}:{season}"
        try:
            cached = store.get_provider_payload(
                "openligadb", cache_key, max_age_hours=cache_hours
            )
            if cached and cached.get("status") == "success":
                reports.append({
                    "source": "openligadb", "league": league, "season": season,
                    "status": "unchanged", "received": cached.get("received", 0),
                    "saved": 0, "cache": True,
                })
                continue
            payload = client.get_matches(league, season)
            matches: list[Match] = []
            aliases = 0
            for item in payload:
                match_id = item.get("matchID")
                team1, team2 = item.get("team1") or {}, item.get("team2") or {}
                home_name = str(team1.get("teamName") or "").strip()
                away_name = str(team2.get("teamName") or "").strip()
                home_external_id = team1.get("teamInfoId")
                away_external_id = team2.get("teamInfoId")
                if not match_id or not home_name or not away_name:
                    continue
                try:
                    kickoff = _parse_datetime(item)
                except OpenLigaDBError:
                    continue
                home_id = team_index.get(normalize_team_name(home_name))
                away_id = team_index.get(normalize_team_name(away_name))
                if not home_id:
                    home_id = f"openligadb-team:{home_external_id or hashlib.sha256(home_name.encode()).hexdigest()[:16]}"
                if not away_id:
                    away_id = f"openligadb-team:{away_external_id or hashlib.sha256(away_name.encode()).hexdigest()[:16]}"
                if home_id == away_id:
                    continue
                home_score, away_score = _final_score(item)
                matches.append(Match(
                    match_id=f"openligadb:{match_id}",
                    competition_id=f"openligadb:{str(item.get('leagueShortcut') or league).upper()}",
                    home_team_id=home_id, away_team_id=away_id, kickoff=kickoff,
                    status="finished" if item.get("matchIsFinished") else "scheduled",
                    home_score=home_score, away_score=away_score,
                    home_team_name=home_name, away_team_name=away_name,
                ))
                if home_external_id is not None and home_id in team_index.values():
                    aliases += int(store.upsert_team_identity_alias(
                        "openligadb", str(home_external_id), home_id, home_name
                    ))
                if away_external_id is not None and away_id in team_index.values():
                    aliases += int(store.upsert_team_identity_alias(
                        "openligadb", str(away_external_id), away_id, away_name
                    ))
            saved = store.upsert_matches(matches)
            store.upsert_provider_payload(
                "openligadb", cache_key,
                {"status": "success", "received": len(matches), "saved": saved,
                 "license": LICENSE, "source_url": SOURCE_URL},
                now.isoformat(),
            )
            totals["received"] += len(matches)
            totals["saved"] += saved
            totals["aliases"] += aliases
            reports.append({
                "source": "openligadb", "league": league, "season": season,
                "status": "updated" if matches else "empty",
                "received": len(matches), "saved": saved, "aliases": aliases,
                "cache": False, "license": LICENSE, "source_url": SOURCE_URL,
            })
        except Exception as exc:
            reports.append({
                "source": "openligadb", "league": league, "season": season,
                "status": "failed", "error": f"{type(exc).__name__}: {str(exc)[:180]}",
            })
    return {"totals": totals, "sources": reports, "attribution": "Data from OpenLigaDB (www.openligadb.de), licensed under ODbL 1.0"}
