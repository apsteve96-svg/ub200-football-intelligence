"""Daily API-Football enrichment: injuries, standings and team statistics."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Callable

from ..domain import Evidence, EvidenceStatus, EvidenceType
from ..storage import SQLiteStore
from .api_football import APIFootballClient, APIFootballError, APIFootballPayload


@dataclass(frozen=True, slots=True)
class APIFootballStandingRow:
    competition_id: str
    season: int
    position: int
    team_id: str
    team_name: str
    played: int
    won: int
    draw: int
    lost: int
    goals_for: int
    goals_against: int
    points: int


def _norm(value: str) -> str:
    from ..identity import normalize_team_name
    return normalize_team_name(value)

def _cached(
    store: SQLiteStore,
    resource_key: str,
    ttl_hours: float,
    fetch: Callable[[], APIFootballPayload],
) -> tuple[list[dict[str, Any]], bool, str]:
    cached = store.get_provider_payload("api-football", resource_key, max_age_hours=ttl_hours)
    if cached is not None and isinstance(cached.get("data"), list):
        fetched_at = str(cached.get("source_retrieved_at") or datetime.now(timezone.utc).isoformat())
        return cached["data"], True, fetched_at
    result = fetch()
    store.upsert_provider_payload(
        "api-football", resource_key,
        {"data": result.data, "source_retrieved_at": result.retrieved_at},
        result.retrieved_at,
    )
    return result.data, False, result.retrieved_at


def _standings(rows: list[dict[str, Any]], competition: str, season: int):
    output = []
    for item in rows:
        league = item.get("league") or {}
        tables = league.get("standings") or []
        for table in tables:
            for row in table:
                team = row.get("team") or {}
                all_stats = row.get("all") or {}
                goals = row.get("goals") or {}
                if not team.get("id") or not team.get("name"):
                    continue
                output.append(APIFootballStandingRow(
                    competition_id=competition,
                    season=season,
                    position=int(row.get("rank") or 0),
                    team_id=f"apifootball:{team['id']}",
                    team_name=str(team["name"]),
                    played=int(all_stats.get("played") or 0),
                    won=int(all_stats.get("win") or 0),
                    draw=int(all_stats.get("draw") or 0),
                    lost=int(all_stats.get("lose") or 0),
                    goals_for=int(goals.get("for") or 0),
                    goals_against=int(goals.get("against") or 0),
                    points=int(row.get("points") or 0),
                ))
    return output


def _injuries(
    rows: list[dict[str, Any]],
    *,
    competition: str,
    local_teams: dict[str, str],
    retrieved_at: datetime,
    competition_by_fixture: dict[str, str] | None = None,
) -> list[Evidence]:
    from ..identity import build_canonical_team_name_index
    local_by_name = build_canonical_team_name_index(local_teams.items())
    output = []
    for item in rows:
        player = item.get("player") or {}
        team = item.get("team") or {}
        fixture = item.get("fixture") or {}
        if not player.get("id") or not team.get("id") or not player.get("name"):
            continue
        team_name = str(team.get("name") or "")
        subject = local_by_name.get(_norm(team_name), f"apifootball:team:{team['id']}")
        reason = str(player.get("reason") or player.get("type") or "Indisponibilité signalée")
        player_type = str(player.get("type") or "").lower()
        kind = EvidenceType.SUSPENSION if any(
            word in reason.lower() for word in ("suspend", "ban", "card")
        ) else EvidenceType.INJURY
        fixture_id = str(fixture.get("id") or "unknown")
        competition_for_fixture = (competition_by_fixture or {}).get(
            fixture_id, competition
        )
        evidence_id = (
            f"apifootball:{competition_for_fixture}:{fixture_id}:"
            f"{player['id']}:{_norm(reason)}"
        )
        output.append(Evidence(
            evidence_id=evidence_id,
            subject_id=subject,
            evidence_type=kind,
            status=EvidenceStatus.REPORTED,
            source_name="API-Football (API-Sports)",
            source_url="https://www.api-football.com/documentation-v3",
            published_at=None,
            retrieved_at=retrieved_at,
            valid_from=None,
            confidence=0.6 if "questionable" in player_type else 0.9,
            details={
                "player_id": player["id"],
                "player_name": player["name"],
                "team": team_name,
                "reason": reason,
                "availability_type": player.get("type"),
                "fixture_id": fixture.get("id"),
                "competition": competition_for_fixture,
                "classification": (
                    "questionable_provider_report"
                    if "questionable" in player_type
                    else "structured_provider_report"
                ),
                "confirmation_state": "reported_not_officially_confirmed",
                "source_authority": "third_party_structured_provider",
                "provider_record_id": f"{fixture_id}:{player['id']}",
            },
        ))
    return output


def _goal_average(statistics: dict[str, Any], scored: str, venue: str) -> float | None:
    goals = statistics.get("goals") or {}
    bucket = goals.get(scored) or {}
    average = bucket.get("average") or {}
    value = average.get(venue)
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if 0.0 <= parsed <= 6.0 else None


def sync_competition(
    store: SQLiteStore,
    client: APIFootballClient,
    competition: str,
    *,
    today: date,
    date_to: date,
) -> dict[str, Any]:
    """Refresh daily structured data and return fresh season stats keyed by local team ID."""
    cached_plan = store.get_provider_payload(
        "api-football", "plan-season-range", max_age_hours=168.0
    )
    if cached_plan is not None:
        try:
            client.allowed_season_min = int(cached_plan["min"])
            client.allowed_season_max = int(cached_plan["max"])
        except (KeyError, TypeError, ValueError):
            pass
    if not client.season_allowed(today.year):
        return {
            "fixtures": 0, "injuries": 0, "evidence_saved": 0,
            "standings_saved": 0, "team_stats_saved": 0,
            "team_stats_errors": [
                f"current season {today.year} outside API-Football plan range "
                f"{client.allowed_season_min}-{client.allowed_season_max}"
            ],
            "provider_errors": [], "external_team_stats": {},
            "season": today.year, "current_season_available": False,
            "cache": {},
        }
    league_rows, league_cached, league_retrieved_at = _cached(
        store, f"league-info:{competition}",
        20.0,
        lambda: client.league_info(competition),
    )
    if not league_rows:
        return {
            "fixtures": 0, "injuries": 0, "evidence_saved": 0,
            "standings_saved": 0, "team_stats_saved": 0,
            "team_stats_errors": ["league metadata unavailable"],
            "provider_errors": [],
            "external_team_stats": {}, "season": None,
            "current_season_available": False,
            "cache": {"league_info": league_cached},
        }
    season_rows = league_rows[0].get("seasons") or []
    current_row = next(
        (item for item in season_rows if item.get("current") is True),
        None,
    )
    year_row = next(
        (item for item in season_rows if int(item.get("year") or 0) == today.year),
        None,
    )
    selected_season = current_row or year_row
    if selected_season is None:
        latest = max(
            (int(item.get("year") or 0) for item in season_rows),
            default=0,
        )
        return {
            "fixtures": 0, "injuries": 0, "evidence_saved": 0,
            "standings_saved": 0, "team_stats_saved": 0,
            "team_stats_errors": [f"current season {today.year} not covered; latest available={latest or 'unknown'}"],
            "provider_errors": [],
            "external_team_stats": {}, "season": latest or None,
            "current_season_available": False,
            "cache": {"league_info": league_cached},
        }
    season = int(selected_season.get("year") or today.year)
    if season != today.year:
        return {
            "fixtures": 0, "injuries": 0, "evidence_saved": 0,
            "standings_saved": 0, "team_stats_saved": 0,
            "team_stats_errors": [f"API-Football current season is {season}, expected {today.year}; stale season not used"],
            "provider_errors": [],
            "external_team_stats": {}, "season": season,
            "current_season_available": False,
            "cache": {"league_info": league_cached},
        }
    coverage = selected_season.get("coverage") or {}
    provider_errors: list[str] = []
    try:
        fixtures, fixtures_cached, fixtures_retrieved_at = _cached(
            store, f"fixtures:{competition}:{season}:{today.isoformat()}",
            20.0,
            lambda: client.fixtures(
                competition, season=season, date_from=today, date_to=date_to
            ),
        )
    except APIFootballError as exc:
        fixtures, fixtures_cached, fixtures_retrieved_at = [], False, datetime.now(timezone.utc).isoformat()
        provider_errors.append(f"fixtures: {exc}")
        if client.allowed_season_min is not None and client.allowed_season_max is not None:
            store.upsert_provider_payload(
                "api-football", "plan-season-range",
                {
                    "min": client.allowed_season_min,
                    "max": client.allowed_season_max,
                    "reason": str(exc)[:180],
                },
                datetime.now(timezone.utc).isoformat(),
            )

    if not client.season_allowed(season):
        injuries, injuries_cached, injuries_retrieved_at = [], False, fixtures_retrieved_at
        provider_errors.append(
            f"current season {season} blocked by API-Football plan "
            f"({client.allowed_season_min}-{client.allowed_season_max})"
        )
    elif coverage.get("injuries") is False:
        injuries, injuries_cached, injuries_retrieved_at = [], True, league_retrieved_at
    else:
        try:
            injuries, injuries_cached, injuries_retrieved_at = _cached(
                store, f"injuries:{competition}:{season}:{today.isoformat()}",
                20.0,
                lambda: client.injuries(competition, season=season),
            )
        except APIFootballError as exc:
            injuries, injuries_cached, injuries_retrieved_at = [], False, datetime.now(timezone.utc).isoformat()
            provider_errors.append(f"injuries: {exc}")

    if not client.season_allowed(season):
        standings, standings_cached, _standings_retrieved_at = [], False, fixtures_retrieved_at
    elif coverage.get("standings") is False:
        standings, standings_cached, standings_retrieved_at = [], True, league_retrieved_at
    else:
        try:
            standings, standings_cached, standings_retrieved_at = _cached(
                store, f"standings:{competition}:{season}",
                20.0,
                lambda: client.standings(competition, season=season),
            )
        except APIFootballError as exc:
            standings, standings_cached, _standings_retrieved_at = [], False, datetime.now(timezone.utc).isoformat()
            provider_errors.append(f"standings: {exc}")

    injury_retrieved_at = datetime.fromisoformat(injuries_retrieved_at)
    if injury_retrieved_at.tzinfo is None:
        injury_retrieved_at = injury_retrieved_at.replace(tzinfo=timezone.utc)
    local_teams = store.list_teams()
    upcoming_injuries = []
    upcoming_fixture_ids = {
        str((item.get("fixture") or {}).get("id"))
        for item in fixtures
        if (item.get("fixture") or {}).get("id") is not None
    }
    for item in injuries:
        fixture_id = str((item.get("fixture") or {}).get("id"))
        if fixture_id in upcoming_fixture_ids:
            upcoming_injuries.append(item)
    evidence = _injuries(
        upcoming_injuries, competition=competition,
        local_teams=local_teams, retrieved_at=injury_retrieved_at,
    )

    # Link external provider IDs only when the normalized name identifies one
    # unambiguous canonical team already present in UB200.
    from ..identity import build_canonical_team_name_index
    local_identity_index = build_canonical_team_name_index(local_teams.items())
    for item in upcoming_injuries:
        team = item.get("team") or {}
        external_id, external_name = team.get("id"), str(team.get("name") or "")
        canonical_id = local_identity_index.get(_norm(external_name))
        if external_id is not None and canonical_id:
            store.upsert_team_identity_alias(
                "api-football", str(external_id), canonical_id, external_name
            )
    evidence_saved = 0 if injuries_cached else store.upsert_evidence(evidence)

    standing_rows = _standings(standings, competition, season)
    standings_saved = store.upsert_standings(standing_rows) if standing_rows and not standings_cached else 0

    # Enrich only the next upcoming fixture (two teams per competition/day).
    # Across 12 competitions this caps the expected API-Football daily workload
    # near 72 calls: 4 league-level requests + 2 team-stat requests per league.
    # This preserves quota headroom and can be expanded only after quota telemetry.
    local_fixtures = store.upcoming_fixtures(
        competition, after=datetime(today.year, today.month, today.day, tzinfo=timezone.utc), limit=1
    )
    from ..identity import build_canonical_team_name_index
    local_by_name = build_canonical_team_name_index(local_teams.items())
    teams_to_enrich: dict[int, tuple[str, str]] = {}
    for local_fixture in local_fixtures:
        local_home = _norm(local_fixture.home_team_name or "")
        local_away = _norm(local_fixture.away_team_name or "")
        for item in fixtures:
            api_fixture = item.get("fixture") or {}
            api_teams = item.get("teams") or {}
            home = api_teams.get("home") or {}
            away = api_teams.get("away") or {}
            if _norm(str(home.get("name") or "")) != local_home:
                continue
            if _norm(str(away.get("name") or "")) != local_away:
                continue
            try:
                api_kickoff = datetime.fromisoformat(
                    str(api_fixture.get("date") or "").replace("Z", "+00:00")
                )
                if abs((api_kickoff - local_fixture.kickoff).total_seconds()) > 12 * 3600:
                    continue
            except (TypeError, ValueError):
                continue
            for side in ("home", "away"):
                team = api_teams.get(side) or {}
                api_team_id = team.get("id")
                team_name = str(team.get("name") or "")
                local_team_id = local_by_name.get(_norm(team_name))
                if api_team_id and local_team_id:
                    store.upsert_team_identity_alias(
                        "api-football", str(api_team_id), local_team_id, team_name
                    )
                    teams_to_enrich[int(api_team_id)] = (local_team_id, team_name)
            break

    external_team_stats: dict[str, dict[str, float | None]] = {}
    stats_saved = 0
    team_stats_errors: list[str] = []
    for api_team_id, (local_team_id, team_name) in teams_to_enrich.items():
        resource_key = f"team-stats:{competition}:{season}:{api_team_id}"
        try:
            team_payload, cached, team_retrieved_at = _cached(
                store, resource_key, 20.0,
                lambda team_id=api_team_id: client.team_statistics(
                    competition, season=season, team_id=team_id
                ),
            )
        except APIFootballError as exc:
            team_stats_errors.append(f"{team_name}: {type(exc).__name__}")
            continue
        if not team_payload:
            continue
        root = team_payload[0]
        statistics = root.get("statistics") or {}
        played = (statistics.get("fixtures") or {}).get("played") or {}
        window_matches = int(played.get("total") or 0)
        if not cached:
            stats_saved += store.upsert_team_stat_snapshots([{
                "team_id": local_team_id,
                "team_name": team_name,
                "competition_id": competition,
                "as_of_utc": team_retrieved_at,
                "retrieved_at": team_retrieved_at,
                "provider": "API-Football",
                "window_matches": window_matches,
                "stats": statistics,
            }])
        external_team_stats[local_team_id] = {
            "home_goals_for": _goal_average(statistics, "for", "home"),
            "home_goals_against": _goal_average(statistics, "against", "home"),
            "away_goals_for": _goal_average(statistics, "for", "away"),
            "away_goals_against": _goal_average(statistics, "against", "away"),
        }

    return {
        "fixtures": len(fixtures),
        "season": season,
        "current_season_available": client.season_allowed(season),
        "injuries": len(evidence),
        "evidence_saved": evidence_saved,
        "standings_saved": standings_saved,
        "team_stats_saved": stats_saved,
        "team_stats_errors": team_stats_errors,
        "provider_errors": provider_errors,
        "external_team_stats": external_team_stats,
        "cache": {
            "league_info": league_cached,
            "fixtures": fixtures_cached,
            "injuries": injuries_cached,
            "standings": standings_cached,
        },
    }
