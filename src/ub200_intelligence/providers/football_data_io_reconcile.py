"""Conservative cross-provider reconciliation for FootballData.io upcoming fixtures.

Only exact normalized home/away names and the local match date are accepted.
This module reports corroboration and discrepancies; it never overwrites canonical
fixtures, results, odds, or model features.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
from typing import Any

from ..domain import Match
from ..identity import normalize_team_name

LOCAL_TZ = ZoneInfo("Africa/Porto-Novo")
FINISHED_STATUSES = {"finished", "complete", "completed", "ft", "full_time"}


def _records(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        rows = payload
    elif isinstance(payload, dict):
        rows = payload.get("data", payload.get("fixtures", payload.get("matches", [])))
        if isinstance(rows, dict):
            rows = rows.get("matches", rows.get("fixtures", rows.get("data", [])))
    else:
        rows = []
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _team_name(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("team_name") or value.get("name") or value.get("display_name") or "").strip()
    return str(value or "").strip()


def _provider_local_date(row: dict[str, Any]) -> date | None:
    raw = row.get("match_date") or row.get("utcDate") or row.get("starting_at") or row.get("kickoff")
    if raw:
        value = str(raw).strip()
        try:
            if len(value) == 10:
                return date.fromisoformat(value)
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(LOCAL_TZ).date()
        except ValueError:
            pass
    unix = row.get("date_unix")
    if isinstance(unix, (int, float)) and unix > 0:
        return datetime.fromtimestamp(unix, timezone.utc).astimezone(LOCAL_TZ).date()
    return None


def _score(row: dict[str, Any]) -> tuple[int | None, int | None]:
    value = row.get("score") or row.get("scores") or {}
    if not isinstance(value, dict):
        return None, None
    home = value.get("home", value.get("home_score"))
    away = value.get("away", value.get("away_score"))
    if isinstance(home, dict):
        home = home.get("score")
    if isinstance(away, dict):
        away = away.get("score")
    if isinstance(home, int) and isinstance(away, int) and home >= 0 and away >= 0:
        return home, away
    return None, None


def reconcile_football_data_io_fixtures(
    payload: Any,
    canonical_matches: list[Match],
) -> dict[str, Any]:
    """Link provider rows to canonical fixtures only when one exact candidate exists."""
    indexed: dict[tuple[str, str, date], list[Match]] = {}
    for match in canonical_matches:
        if not match.home_team_name or not match.away_team_name:
            continue
        local_day = match.kickoff.astimezone(LOCAL_TZ).date()
        key = (
            normalize_team_name(match.home_team_name),
            normalize_team_name(match.away_team_name),
            local_day,
        )
        indexed.setdefault(key, []).append(match)

    rows = _records(payload)
    links: list[dict[str, Any]] = []
    unmatched = ambiguous = score_conflicts = 0
    for row in rows:
        home = _team_name(row.get("home_team"))
        away = _team_name(row.get("away_team"))
        match_day = _provider_local_date(row)
        provider_id = row.get("match_id", row.get("fixture_id", row.get("id")))
        if not home or not away or match_day is None:
            unmatched += 1
            continue
        key = (normalize_team_name(home), normalize_team_name(away), match_day)
        candidates = indexed.get(key, [])
        if len(candidates) != 1:
            if len(candidates) > 1:
                ambiguous += 1
            else:
                unmatched += 1
            continue
        canonical = candidates[0]
        provider_home, provider_away = _score(row)
        score_conflict = False
        status = str(row.get("status") or "").strip().lower()
        if (
            status in FINISHED_STATUSES
            and provider_home is not None and provider_away is not None
            and canonical.home_score is not None and canonical.away_score is not None
            and (provider_home, provider_away) != (canonical.home_score, canonical.away_score)
        ):
            score_conflicts += 1
            score_conflict = True
        links.append({
            "provider_match_id": str(provider_id) if provider_id is not None else None,
            "canonical_match_id": canonical.match_id,
            "competition_id": canonical.competition_id,
            "home_team": home,
            "away_team": away,
            "match_date": match_day.isoformat(),
            "provider_status": status or None,
            "provider_score": [provider_home, provider_away] if provider_home is not None else None,
            "canonical_score": [canonical.home_score, canonical.away_score]
            if canonical.home_score is not None and canonical.away_score is not None else None,
            "score_conflict": score_conflict,
            "action": "corroboration_only",
        })
    return {
        "provider": "footballdata.io",
        "records_received": len(rows),
        "matches_linked": len(links),
        "unmatched": unmatched,
        "ambiguous": ambiguous,
        "score_conflicts": score_conflicts,
        "links": links,
        "policy": "read_only_corroboration; canonical fixtures and predictions unchanged",
    }
