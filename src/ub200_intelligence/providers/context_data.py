"""Quota-aware pre-match collection for lineup and individual player evidence.

API-Football is optional and plan-limited. Team schedule/rest and H2H context
are derived locally from canonical fixtures. Missing venue coordinates are
not fabricated into travel-distance estimates.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from ..domain import Evidence, EvidenceStatus, EvidenceType
from ..identity import normalize_team_name
from ..storage import SQLiteStore

SOURCE = "API-Football v3"
DOCS = "https://www.api-football.com/documentation-v3"
TOP_FIVE = ("PL", "PD", "SA", "BL1", "FL1")


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _season_for(kickoff: datetime) -> int:
    return kickoff.year if kickoff.month >= 7 else kickoff.year - 1


def _cached(store: SQLiteStore, key: str, ttl_hours: float, fetch):
    cached = store.get_provider_payload("api-football", key, max_age_hours=ttl_hours)
    if cached is not None and isinstance(cached.get("data"), list):
        return cached["data"], True, str(cached.get("source_retrieved_at") or cached.get("retrieved_at"))
    payload = fetch()
    store.upsert_provider_payload(
        "api-football", key,
        {"data": payload.data, "source_retrieved_at": payload.retrieved_at,
         "endpoint": payload.endpoint, "requests_remaining": payload.requests_remaining},
        payload.retrieved_at,
    )
    return payload.data, False, payload.retrieved_at


def _local_fixture_map(store: SQLiteStore, start: datetime, end: datetime):
    with store.connect() as con:
        rows = con.execute(
            """SELECT m.match_id,m.competition_id,m.home_team_id,m.away_team_id,m.kickoff,
                      h.team_name home_name,a.team_name away_name
               FROM matches m JOIN teams h ON h.team_id=m.home_team_id
               JOIN teams a ON a.team_id=m.away_team_id
               WHERE m.competition_id IN ('PL','PD','SA','BL1','FL1','CL')
                 AND lower(m.status) IN ('timed','scheduled')
                 AND m.kickoff>=? AND m.kickoff<=?""",
            (start.isoformat(), end.isoformat()),
        ).fetchall()
    return [dict(row) for row in rows]


def _match_for_provider_fixture(row: dict[str, Any], local_rows: list[dict[str, Any]]):
    fixture = row.get("fixture") or {}
    teams = row.get("teams") or {}
    home = normalize_team_name(str((teams.get("home") or {}).get("name") or ""))
    away = normalize_team_name(str((teams.get("away") or {}).get("name") or ""))
    kickoff = _parse_dt(fixture.get("date"))
    if not home or not away or kickoff is None:
        return None
    candidates = []
    for local in local_rows:
        if (normalize_team_name(local["home_name"]) != home
                or normalize_team_name(local["away_name"]) != away):
            continue
        local_kickoff = _parse_dt(local["kickoff"])
        if local_kickoff and abs((local_kickoff - kickoff).total_seconds()) <= 6 * 3600:
            candidates.append(local)
    return candidates[0] if len(candidates) == 1 else None


def _lineup_evidence(rows: list[dict[str, Any]], match: dict[str, Any],
                     retrieved_at: str) -> list[Evidence]:
    output = []
    for item in rows:
        team = item.get("team") or {}
        team_id = str(team.get("id") or "")
        team_name = str(team.get("name") or "")
        starters = item.get("startXI") or []
        substitutes = item.get("substitutes") or []
        if not team_id or not starters:
            continue
        normalized_team = normalize_team_name(team_name)
        if normalized_team == normalize_team_name(match["home_name"]):
            canonical_team_id = str(match["home_team_id"])
        elif normalized_team == normalize_team_name(match["away_name"]):
            canonical_team_id = str(match["away_team_id"])
        else:
            continue
        output.append(Evidence(
            evidence_id=f"api-football:lineup:{match['match_id']}:{team_id}",
            subject_id=canonical_team_id,
            evidence_type=EvidenceType.LINEUP,
            status=EvidenceStatus.CONFIRMED,
            source_name=SOURCE,
            source_url=f"{DOCS}#tag/Fixtures/operation/get-fixtures-lineups",
            published_at=None,
            retrieved_at=datetime.fromisoformat(retrieved_at),
            valid_from=_parse_dt(retrieved_at),
            confidence=0.98,
            details={
                "provider": "api-football", "match_id": match["match_id"],
                "provider_fixture_id": str((match.get("provider_fixture") or {}).get("id")),
                "provider_team_id": team_id, "team_name": team_name,
                "formation": item.get("formation"),
                "start_xi": starters, "substitutes": substitutes,
                "lineup_status": "provider_published_starting_xi",
            },
        ))
    return output


def _player_evidence(rows: list[dict[str, Any]], match: dict[str, Any],
                     team_id: str, provider_team_id: int, retrieved_at: str) -> list[Evidence]:
    output = []
    for item in rows:
        player = item.get("player") or {}
        player_id = player.get("id")
        if player_id is None:
            continue
        stats = item.get("statistics") or []
        if not stats:
            continue
        output.append(Evidence(
            evidence_id=f"api-football:player-stats:{match['competition_id']}:{_season_for(_parse_dt(match['kickoff']))}:{player_id}",
            subject_id=team_id,
            evidence_type=EvidenceType.STATISTIC,
            status=EvidenceStatus.CONFIRMED,
            source_name=SOURCE,
            source_url=f"{DOCS}#tag/Players/operation/get-players",
            published_at=None,
            retrieved_at=datetime.fromisoformat(retrieved_at),
            valid_from=_parse_dt(retrieved_at),
            confidence=0.95,
            details={
                "provider": "api-football", "scope": "season_to_date_player_statistics",
                "match_id_context": match["match_id"], "competition": match["competition_id"],
                "provider_team_id": provider_team_id, "player_id": player_id,
                "player_name": player.get("name"), "nationality": player.get("nationality"),
                "age": player.get("age"), "statistics": stats,
            },
        ))
    return output


def _local_schedule_context(store: SQLiteStore, fixture: dict[str, Any], cutoff: datetime):
    kickoff = _parse_dt(fixture["kickoff"])
    if kickoff is None:
        return {}
    team_ids = (fixture["home_team_id"], fixture["away_team_id"])
    result = {}
    with store.connect() as con:
        for side, team_id in zip(("home", "away"), team_ids):
            rows = con.execute(
                """SELECT kickoff FROM matches
                   WHERE (home_team_id=? OR away_team_id=?)
                     AND lower(status) IN ('finished','ft','aet','pen')
                     AND kickoff<? ORDER BY kickoff DESC LIMIT 20""",
                (team_id, team_id, cutoff.isoformat()),
            ).fetchall()
            previous = [_parse_dt(row["kickoff"]) for row in rows]
            previous = [value for value in previous if value is not None]
            result[f"{side}_rest_days"] = (
                round((kickoff - previous[0]).total_seconds() / 86400, 2) if previous else None
            )
            result[f"{side}_matches_7d"] = sum(
                value >= kickoff - timedelta(days=7) for value in previous
            )
            result[f"{side}_matches_14d"] = sum(
                value >= kickoff - timedelta(days=14) for value in previous
            )
        h2h = con.execute(
            """SELECT kickoff,home_score,away_score FROM matches
               WHERE ((home_team_id=? AND away_team_id=?) OR
                      (home_team_id=? AND away_team_id=?))
                 AND lower(status) IN ('finished','ft','aet','pen')
                 AND kickoff<? AND home_score IS NOT NULL
               ORDER BY kickoff DESC LIMIT 5""",
            (team_ids[0], team_ids[1], team_ids[1], team_ids[0], cutoff.isoformat()),
        ).fetchall()
    result["h2h_sample"] = len(h2h)
    result["h2h_results"] = [
        {"kickoff": row["kickoff"], "home_score": row["home_score"],
         "away_score": row["away_score"]} for row in h2h
    ]
    return result


def _persist_context_snapshot(store: SQLiteStore, fixture: dict[str, Any],
                              collected_at: datetime, schedule: dict[str, Any],
                              evidence_provenance: list[dict[str, Any]]) -> None:
    with store.connect() as con:
        con.execute(
            """CREATE TABLE IF NOT EXISTS context_analyst_snapshots (
                match_id TEXT NOT NULL,
                cutoff_at TEXT NOT NULL,
                collected_at TEXT NOT NULL,
                competition_id TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                evidence_ids_json TEXT NOT NULL,
                PRIMARY KEY(match_id, cutoff_at)
            )"""
        )
        payload = {
            "schedule_fatigue": schedule,
            "travel_distance": None,
            "travel_distance_reason": "No reliable stadium coordinates configured",
            "evidence_provenance": evidence_provenance,
        }
        con.execute(
            """INSERT INTO context_analyst_snapshots
               (match_id,cutoff_at,collected_at,competition_id,payload_json,evidence_ids_json)
               VALUES(?,?,?,?,?,?)
               ON CONFLICT(match_id,cutoff_at) DO UPDATE SET
                 collected_at=excluded.collected_at,payload_json=excluded.payload_json,
                 evidence_ids_json=excluded.evidence_ids_json""",
            (fixture["match_id"], collected_at.isoformat(),
             collected_at.isoformat(), fixture["competition_id"],
             json.dumps(payload, ensure_ascii=False, sort_keys=True),
             json.dumps(sorted({item["evidence_id"] for item in evidence_provenance}))),
        )


def sync_api_football_context(store: SQLiteStore, client, *,
                              now: datetime | None = None) -> dict[str, Any]:
    """Collect lineup/player context with explicit opt-ins to protect API quotas."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    start, end = now, now + timedelta(days=3)
    local_rows = _local_fixture_map(store, start, end)
    if not local_rows:
        return {"fixtures": 0, "lineups": 0, "player_records": 0, "snapshots": 0}
    date_keys = sorted({_parse_dt(row["kickoff"]).date().isoformat() for row in local_rows})
    provider_fixtures = []
    for date_key in date_keys:
        cache_key = f"context-fixtures:{date_key}"
        data, _, _ = _cached(
            store, cache_key, 2.0,
            lambda d=date_key: client.fixtures_by_date(datetime.fromisoformat(d).date()),
        )
        provider_fixtures.extend(data)

    matched = []
    for row in provider_fixtures:
        local = _match_for_provider_fixture(row, local_rows)
        if local:
            enriched = dict(local)
            enriched["provider_fixture"] = row.get("fixture") or {}
            enriched["provider_teams"] = row.get("teams") or {}
            matched.append(enriched)

    evidence: list[Evidence] = []
    lineups_count = player_count = 0
    lineup_limit = max(1, min(int(os.getenv("UB200_CONTEXT_LINEUP_FIXTURE_LIMIT", "5")), 12))
    player_team_limit = max(1, min(int(os.getenv("UB200_CONTEXT_PLAYER_TEAM_LIMIT", "10")), 20))
    if os.getenv("UB200_ENABLE_LINEUPS", "false").lower() in {"1", "true", "yes"}:
        lineup_candidates = [
            match for match in matched
            if (kickoff := _parse_dt(match["kickoff"])) is not None
            and timedelta(0) <= kickoff - now <= timedelta(hours=3)
        ][:lineup_limit]
        for match in lineup_candidates:
            kickoff = _parse_dt(match["kickoff"])
            if kickoff is None or kickoff - now > timedelta(hours=24) or kickoff < now:
                continue
            fixture_id = (match.get("provider_fixture") or {}).get("id")
            if not fixture_id:
                continue
            key = f"context-lineups:{fixture_id}"
            rows, _, retrieved = _cached(
                store, key, 3.0, lambda fid=int(fixture_id): client.fixture_lineups(fid)
            )
            items = _lineup_evidence(rows, match, retrieved)
            evidence.extend(items)
            lineups_count += len(items)

    if os.getenv("UB200_ENABLE_PLAYER_STATS", "false").lower() in {"1", "true", "yes"}:
        seen = set()
        for match in matched:
            # API-Football league identifiers are not our canonical competition codes;
            # until a verified CL mapping is configured, do not request CL player stats.
            if match["competition_id"] not in TOP_FIVE:
                continue
            season = _season_for(_parse_dt(match["kickoff"]))
            teams = match.get("provider_teams") or {}
            for side in ("home", "away"):
                team = teams.get(side) or {}
                provider_team_id = team.get("id")
                if provider_team_id is None:
                    continue
                identity = (match["competition_id"], season, int(provider_team_id))
                if identity in seen:
                    continue
                if len(seen) >= player_team_limit:
                    continue
                seen.add(identity)
                key = f"context-player-stats:{identity[0]}:{season}:{provider_team_id}"
                rows, _, retrieved = _cached(
                    store, key, 24.0,
                    lambda c=match["competition_id"], s=season, t=int(provider_team_id):
                        client.player_statistics(c, season=s, team_id=t),
                )
                canonical_team = match["home_team_id"] if side == "home" else match["away_team_id"]
                items = _player_evidence(rows, match, canonical_team, int(provider_team_id), retrieved)
                evidence.extend(items)
                player_count += len(items)

    saved = store.upsert_evidence(evidence)
    snapshots = 0
    for fixture in local_rows:
        kickoff = _parse_dt(fixture["kickoff"])
        if kickoff is None or kickoff <= now:
            continue
        relevant = []
        with store.connect() as con:
            rows = con.execute(
                """SELECT evidence_id,evidence_type,status,source_name,source_url,
                          published_at,retrieved_at,valid_from,confidence
                   FROM evidence
                   WHERE subject_id IN (?,?) AND retrieved_at<=?
                     AND (valid_from IS NULL OR valid_from<=?)
                     AND status NOT IN ('retracted','disputed')
                   ORDER BY retrieved_at DESC""",
                (fixture["home_team_id"], fixture["away_team_id"],
                 now.isoformat(), kickoff.isoformat()),
            ).fetchall()
        relevant = [dict(row) for row in rows]
        _persist_context_snapshot(
            store, fixture, now, _local_schedule_context(store, fixture, now), relevant
        )
        snapshots += 1
    return {
        "fixtures": len(matched), "lineup_records": lineups_count,
        "player_records": player_count, "evidence_saved": saved,
        "schedule_snapshots": snapshots,
        "lineups_enabled": os.getenv("UB200_ENABLE_LINEUPS", "false").lower() in {"1", "true", "yes"},
        "player_stats_enabled": os.getenv("UB200_ENABLE_PLAYER_STATS", "false").lower() in {"1", "true", "yes"},
        "lineup_fixture_limit": lineup_limit,
        "player_team_limit": player_team_limit,
        "source": SOURCE,
    }
