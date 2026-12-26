"""Date-wide API-Football odds and injury ingestion for the next local matchday."""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from statistics import mean
from typing import Any
from zoneinfo import ZoneInfo

from ..storage import SQLiteStore
from .api_football import APIFootballClient, APIFootballError, APIFootballPayload
from .api_football_sync import _injuries, _norm


TZ = ZoneInfo("Africa/Porto-Novo")
FIXTURES_CACHE_HOURS = float(__import__('os').getenv('UB200_API_FOOTBALL_FIXTURES_CACHE_HOURS', '23.5'))
ODDS_CACHE_HOURS = float(__import__('os').getenv('UB200_API_FOOTBALL_ODDS_CACHE_HOURS', '1.75'))
INJURIES_CACHE_HOURS = float(__import__('os').getenv('UB200_API_FOOTBALL_INJURIES_CACHE_HOURS', '1.75'))
MAX_ODDS_PAGES = 18


def _cached_page_data(
    store: SQLiteStore,
    key: str,
    fetch,
    *,
    ttl_hours: float,
    force_retry_errors: bool = False,
) -> tuple[list[dict[str, Any]], bool, str, dict[str, Any]]:
    suspended = store.get_provider_payload("api-football", key, max_age_hours=24.0)
    if suspended is not None and suspended.get("status") == "suspended" and not force_retry_errors:
        return (
            suspended.get("data") or [], True,
            str(suspended.get("source_retrieved_at") or datetime.now(timezone.utc).isoformat()),
            suspended,
        )
    cached = store.get_provider_payload("api-football", key, max_age_hours=ttl_hours)
    if cached is not None and isinstance(cached.get("data"), list):
        if not (force_retry_errors and cached.get("status") in {"suspended", "error"}):
            return (
                cached["data"], True,
                str(cached.get("source_retrieved_at") or datetime.now(timezone.utc).isoformat()),
                cached,
            )
    try:
        payload: APIFootballPayload = fetch()
    except APIFootballError as exc:
        retrieved = datetime.now(timezone.utc).isoformat()
        status = "suspended" if "suspend" in str(exc).lower() else "error"
        failed = {
            "status": status, "data": [], "error": str(exc)[:240],
            "source_retrieved_at": retrieved,
        }
        store.upsert_provider_payload("api-football", key, failed, retrieved)
        return [], False, retrieved, failed
    value = {
        "status": "success",
        "data": payload.data,
        "paging": payload.paging or {},
        "source_retrieved_at": payload.retrieved_at,
        "requests_remaining": payload.requests_remaining,
    }
    store.upsert_provider_payload(
        "api-football", key, value, payload.retrieved_at
    )
    return payload.data, False, payload.retrieved_at, value


def _target_date(now: datetime) -> date:
    return now.astimezone(TZ).date() + timedelta(days=1)


def _local_fixtures(
    store: SQLiteStore,
    competitions: tuple[str, ...] | list[str],
    *,
    now: datetime,
) -> list[Any]:
    fixtures = []
    cutoff = now - timedelta(hours=1)
    end = now + timedelta(hours=40)
    for competition in competitions:
        for match in store.upcoming_fixtures(competition, after=cutoff, limit=100):
            if cutoff <= match.kickoff <= end:
                fixtures.append(match)
    return fixtures


def _match_lookup(fixtures: list[Any]) -> list[tuple[Any, str, str]]:
    return [
        (match, _norm(match.home_team_name or ""), _norm(match.away_team_name or ""))
        for match in fixtures
    ]


def _match_for_odds_event(
    event: dict[str, Any],
    candidates: list[tuple[Any, str, str]],
):
    fixture = event.get("fixture") or {}
    teams = event.get("teams") or {}
    home = _norm(str((teams.get("home") or {}).get("name") or ""))
    away = _norm(str((teams.get("away") or {}).get("name") or ""))
    try:
        kickoff = datetime.fromisoformat(
            str(fixture.get("date") or "").replace("Z", "+00:00")
        )
    except (TypeError, ValueError):
        return None
    if kickoff.tzinfo is None:
        kickoff = kickoff.replace(tzinfo=timezone.utc)
    kickoff = kickoff.astimezone(timezone.utc)

    exact = [
        match for match, local_home, local_away in candidates
        if home and away and local_home == home and local_away == away
        and abs((match.kickoff.astimezone(timezone.utc) - kickoff).total_seconds()) <= 6 * 3600
    ]
    if len(exact) == 1:
        return exact[0]
    if exact:
        return None

    ranked = []
    for match, local_home, local_away in candidates:
        if abs((match.kickoff.astimezone(timezone.utc) - kickoff).total_seconds()) > 6 * 3600:
            continue
        home_score = SequenceMatcher(None, home, local_home).ratio() if home and local_home else 0.0
        away_score = SequenceMatcher(None, away, local_away).ratio() if away and local_away else 0.0
        if min(home_score, away_score) >= 0.88:
            ranked.append(((home_score + away_score) / 2, match))
    ranked.sort(key=lambda item: item[0], reverse=True)
    if not ranked or ranked[0][0] < 0.90:
        return None
    if len(ranked) > 1 and ranked[0][0] - ranked[1][0] < 0.04:
        return None
    return ranked[0][1]


def _market_and_selection(bet_name: str, value: str):
    name = re.sub(r"[^a-z0-9]+", " ", (bet_name or "").lower()).strip()
    raw = (value or "").strip()
    lowered = raw.lower()
    if name in {"match winner", "1x2", "fulltime result", "full time result"}:
        selection = {"home": "1", "1": "1", "draw": "N", "x": "N", "away": "2", "2": "2"}.get(lowered)
        return ("1X2", selection, 0.0) if selection else None
    if name in {"goals over under", "total goals", "over under"}:
        match = re.search(r"(over|under)\s*(\d+(?:\.\d+)?)", lowered)
        if not match:
            return None
        side = "Over" if match.group(1) == "over" else "Under"
        line = float(match.group(2))
        return "total_goals", f"{side} {line:g}", line
    if name in {"both teams score", "btts"}:
        selection = {"yes": "Oui", "oui": "Oui", "no": "Non", "non": "Non"}.get(lowered)
        return ("BTTS", selection, 0.0) if selection else None
    if name == "double chance":
        selection = {
            "home/draw": "1X", "1x": "1X",
            "draw/away": "X2", "x2": "X2",
            "home/away": "12", "12": "12",
        }.get(lowered)
        return ("double_chance", selection, 0.0) if selection else None
    return None


def _odds_snapshots(
    rows: list[dict[str, Any]],
    candidates: list[tuple[Any, str, str]],
    *,
    captured_at: str,
) -> list[dict[str, Any]]:
    prices: dict[tuple[str, str, str, float], dict[str, float]] = defaultdict(dict)
    event_ids: dict[str, str] = {}
    for event in rows:
        match = _match_for_odds_event(event, candidates)
        fixture_id = (event.get("fixture") or {}).get("id")
        if match is None or fixture_id is None:
            continue
        match_id = str(match.match_id)
        event_ids[match_id] = f"apifootball:{fixture_id}"
        for bookmaker in event.get("bookmakers") or []:
            bookmaker_name = str(bookmaker.get("name") or bookmaker.get("id") or "unknown")
            for bet in bookmaker.get("bets") or []:
                for value in bet.get("values") or []:
                    mapped = _market_and_selection(
                        str(bet.get("name") or ""), str(value.get("value") or "")
                    )
                    if mapped is None:
                        continue
                    market, selection, line = mapped
                    try:
                        odd = float(value.get("odd"))
                    except (TypeError, ValueError):
                        continue
                    if not 1.0 < odd < 1000.0:
                        continue
                    key = (match_id, market, selection, line)
                    prices[key][bookmaker_name] = max(
                        prices[key].get(bookmaker_name, 0.0), odd
                    )
    snapshots = []
    for (match_id, market, selection, line), bookmaker_prices in prices.items():
        values = list(bookmaker_prices.values())
        snapshots.append({
            "match_id": match_id,
            "provider_event_id": event_ids[match_id],
            "captured_at": captured_at,
            "market": market,
            "selection": selection,
            "line": line,
            "best_odds": max(values),
            "average_odds": mean(values),
            "fair_probability": None,
            "bookmaker_count": len(values),
        })
    return snapshots


def sync_api_football_matchday(
    store: SQLiteStore,
    client: APIFootballClient,
    competitions: tuple[str, ...] | list[str],
    *,
    now: datetime | None = None,
    force_retry_errors: bool = False,
) -> dict[str, Any]:
    """Refresh tomorrow's odds and injuries every six-hour production cycle within free quota."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)
    match_date = _target_date(now)
    date_key = match_date.isoformat()

    fixtures = _local_fixtures(store, competitions, now=now)
    candidates = _match_lookup(fixtures)

    fixtures_key = f"daily-fixtures:{date_key}"
    fixture_rows, fixtures_cached, _fixtures_retrieved_at, fixtures_cache = _cached_page_data(
        store, fixtures_key,
        lambda: client.fixtures_by_date(match_date),
        ttl_hours=FIXTURES_CACHE_HOURS,
        force_retry_errors=force_retry_errors,
    )
    fixture_map = {
        str((item.get("fixture") or {}).get("id")): item
        for item in fixture_rows
        if (item.get("fixture") or {}).get("id") is not None
    }
    local_fixture_by_api_id = {}
    for api_fixture_id, fixture_row in fixture_map.items():
        matched = _match_for_odds_event(fixture_row, candidates)
        if matched is not None:
            local_fixture_by_api_id[api_fixture_id] = matched
    competition_by_fixture = {
        api_fixture_id: match.competition_id
        for api_fixture_id, match in local_fixture_by_api_id.items()
    }

    odds_key = f"daily-odds:{date_key}"
    odds_rows, odds_cached, odds_retrieved_at, odds_cache = _cached_page_data(
        store, odds_key,
        lambda: client.odds_by_date(match_date, page=1),
        ttl_hours=ODDS_CACHE_HOURS,
        force_retry_errors=force_retry_errors,
    )
    odds_pages = int((odds_cache.get("paging") or {}).get("total") or 1)
    odds_pages = max(1, min(odds_pages, MAX_ODDS_PAGES))
    if odds_pages > 1:
        for page in range(2, odds_pages + 1):
            page_rows, _, page_retrieved_at, _ = _cached_page_data(
                store, f"{odds_key}:page:{page}",
                lambda page=page: client.odds_by_date(match_date, page=page),
                ttl_hours=ODDS_CACHE_HOURS,
                force_retry_errors=force_retry_errors,
            )
            odds_rows.extend(page_rows)
            if page_retrieved_at > odds_retrieved_at:
                odds_retrieved_at = page_retrieved_at

    enriched_odds_rows = []
    for odds_event in odds_rows:
        fixture_id = str((odds_event.get("fixture") or {}).get("id") or "")
        fixture_row = fixture_map.get(fixture_id)
        if fixture_row is None:
            continue
        enriched = dict(odds_event)
        enriched["teams"] = fixture_row.get("teams") or {}
        enriched_odds_rows.append(enriched)
    odds_snapshots = _odds_snapshots(
        enriched_odds_rows, candidates, captured_at=odds_retrieved_at
    )
    odds_saved = store.upsert_market_snapshots(odds_snapshots)

    injury_key = f"daily-injuries:{date_key}"
    injury_rows, injuries_cached, injury_retrieved_at, injury_cache = _cached_page_data(
        store, injury_key,
        lambda: client.injuries_by_date(match_date),
        ttl_hours=INJURIES_CACHE_HOURS,
        force_retry_errors=force_retry_errors,
    )
    local_teams = store.list_teams()
    retrieved = datetime.fromisoformat(injury_retrieved_at)
    if retrieved.tzinfo is None:
        retrieved = retrieved.replace(tzinfo=timezone.utc)
    local_injury_rows = [
        item for item in injury_rows
        if str((item.get("fixture") or {}).get("id") or "")
        in local_fixture_by_api_id
    ]
    evidence = _injuries(
        local_injury_rows,
        competition=f"all-competitions:{date_key}",
        local_teams=local_teams,
        retrieved_at=retrieved,
        competition_by_fixture=competition_by_fixture,
    )
    evidence_saved = 0 if injuries_cached else store.upsert_evidence(evidence)

    return {
        "date": date_key,
        "fixtures_local_window": len({match.match_id for match, _, _ in candidates}),
        "fixtures_api_matched": len(local_fixture_by_api_id),
        "fixtures_api": len(fixture_rows),
        "fixtures_cached": fixtures_cached,
        "fixtures_error": fixtures_cache.get("error"),
        "odds_events": len(odds_rows),
        "odds_pages": odds_pages,
        "odds_events_with_fixture_info": len(enriched_odds_rows),
        "odds_matches_local": len({row["match_id"] for row in odds_snapshots}),
        "odds_cached": odds_cached,
        "odds_snapshots": len(odds_snapshots),
        "odds_saved": odds_saved,
        "odds_error": odds_cache.get("error"),
        "injury_reports": len(injury_rows),
        "injury_reports_matched": len(local_injury_rows),
        "injury_cached": injuries_cached,
        "injury_evidence": len(evidence),
        "injury_saved": evidence_saved,
        "injury_error": injury_cache.get("error"),
        "requests_remaining": (
            getattr(client, "requests_remaining", None)
            or injury_cache.get("requests_remaining")
            or odds_cache.get("requests_remaining")
        ),
    }
