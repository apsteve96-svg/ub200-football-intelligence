"""Daily Sportmonks enrichment for covered Premier League and Bundesliga fixtures."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from ..domain import Evidence, EvidenceStatus, EvidenceType
from ..storage import SQLiteStore
from .free_sources import ProviderPayload, SportmonksClient


LEAGUE_MAP = {8: "PL", 82: "BL1"}
SPORTMONKS_DOCS = "https://docs.sportmonks.com/v3"


def _norm(value: str) -> str:
    from ..identity import normalize_team_name
    return normalize_team_name(value)

def _dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def _cached(
    store: SQLiteStore,
    resource_key: str,
    ttl_hours: float,
    fetch: Callable[[], ProviderPayload],
) -> tuple[Any, bool, str]:
    cached = store.get_provider_payload("sportmonks", resource_key, max_age_hours=ttl_hours)
    if cached is not None and "data" in cached:
        return cached["data"], True, str(
            cached.get("source_retrieved_at") or datetime.now(timezone.utc).isoformat()
        )
    result = fetch()
    store.upsert_provider_payload(
        "sportmonks", resource_key,
        {"data": result.data, "source_retrieved_at": result.retrieved_at},
        result.retrieved_at,
    )
    return result.data, False, result.retrieved_at


def _local_matches(store: SQLiteStore, start: datetime, end: datetime):
    with store.connect() as con:
        rows = con.execute(
            """SELECT m.match_id,m.competition_id,m.home_team_id,m.away_team_id,m.kickoff,
                      h.team_name AS home_name,a.team_name AS away_name
               FROM matches m
               JOIN teams h ON h.team_id=m.home_team_id
               JOIN teams a ON a.team_id=m.away_team_id
               WHERE m.competition_id IN ('PL','BL1')
                 AND m.kickoff>=? AND m.kickoff<=?""",
            (start.isoformat(), end.isoformat()),
        ).fetchall()
    return [dict(row) for row in rows]


def _match_for_fixture(fixture: dict[str, Any], local_matches: list[dict[str, Any]]):
    league_id = int(fixture.get("league_id") or 0)
    competition = LEAGUE_MAP.get(league_id)
    if not competition:
        return None
    participants = fixture.get("participants") or []
    home = next(
        (p for p in participants if (p.get("meta") or {}).get("location") == "home"),
        None,
    )
    away = next(
        (p for p in participants if (p.get("meta") or {}).get("location") == "away"),
        None,
    )
    if not home or not away:
        return None
    home_name = _norm(str(home.get("name") or ""))
    away_name = _norm(str(away.get("name") or ""))
    kickoff = _dt(fixture.get("starting_at"))
    if kickoff is None:
        return None
    candidates = [
        row for row in local_matches
        if row["competition_id"] == competition
        and _norm(row["home_name"]) == home_name
        and _norm(row["away_name"]) == away_name
    ]
    for row in candidates:
        local_kickoff = _dt(row["kickoff"])
        if local_kickoff and abs((local_kickoff - kickoff).total_seconds()) <= 12 * 3600:
            return row
    return None


def _participant_team_map(fixture: dict[str, Any], local_teams: dict[str, str]) -> dict[int, str]:
    from ..identity import build_canonical_team_name_index
    local_by_name = build_canonical_team_name_index(local_teams.items())
    mapping = {}
    for participant in fixture.get("participants") or []:
        team_id = local_by_name.get(_norm(str(participant.get("name") or "")))
        if team_id and participant.get("id") is not None:
            mapping[int(participant["id"])] = team_id
    return mapping


def _sidelined_evidence(
    fixture: dict[str, Any],
    participant_map: dict[int, str],
    *,
    retrieved_at: str,
) -> list[Evidence]:
    output = []
    fixture_id = fixture.get("id")
    competition = LEAGUE_MAP.get(int(fixture.get("league_id") or 0), "unknown")
    for item in fixture.get("sidelined") or []:
        participant_id = item.get("participant_id")
        subject_id = participant_map.get(int(participant_id)) if participant_id is not None else None
        if not subject_id:
            continue
        sideline = item.get("sideline") or {}
        player = item.get("player") or {}
        absence_type = item.get("type") or {}
        completed = sideline.get("completed", item.get("completed"))
        if completed is True:
            continue
        end_date = sideline.get("end_date") or item.get("end_date")
        if end_date and str(end_date)[:10] < retrieved_at[:10]:
            continue
        category = str(sideline.get("category") or item.get("category") or "").lower()
        type_name = str(absence_type.get("name") or "").strip()
        normalized_type = type_name.lower()
        if "suspend" in category or "suspend" in normalized_type:
            evidence_type = EvidenceType.SUSPENSION
        elif "injur" in category or any(
            marker in normalized_type
            for marker in (
                "injur", "illness", "surgery", "strain", "fracture",
                "muscle", "ligament", "knee", "ankle", "hamstring",
            )
        ):
            evidence_type = EvidenceType.INJURY
        else:
            evidence_type = EvidenceType.TEAM_NEWS
        sideline_id = item.get("sideline_id") or sideline.get("id") or item.get("id")
        player_id = item.get("player_id") or player.get("id") or "unknown"
        evidence_id = f"sportmonks:sidelined:{sideline_id}:{player_id}"
        start_date = sideline.get("start_date") or item.get("start_date")
        output.append(Evidence(
            evidence_id=evidence_id,
            subject_id=subject_id,
            evidence_type=evidence_type,
            status=EvidenceStatus.REPORTED,
            source_name="Sportmonks v3",
            source_url=f"{SPORTMONKS_DOCS}/endpoints-and-entities/entities/fixture",
            published_at=None,
            retrieved_at=datetime.fromisoformat(retrieved_at),
            valid_from=_dt(start_date),
            confidence=0.95,
            details={
                "provider": "sportmonks",
                "fixture_id": fixture_id,
                "competition": competition,
                "player_id": player_id,
                "player_name": player.get("display_name") or player.get("name"),
                "type_id": item.get("type_id"),
                "type_name": type_name or None,
                "category": category or None,
                "start_date": start_date,
                "end_date": end_date,
                "completed": completed,
                "confirmation_state": "reported_not_officially_confirmed",
                "source_authority": "third_party_structured_provider",
                "provider_record_id": str(sideline_id),
            },
        ))
    return output


def sync_sportmonks(
    store: SQLiteStore,
    client: SportmonksClient,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)
    start = now - timedelta(days=7)
    end = now + timedelta(days=14)
    start_date, end_date = start.date().isoformat(), end.date().isoformat()

    raw, cached, retrieved_at = _cached(
        store,
        f"fixtures-window:PL8-BL1:{start_date}:{end_date}",
        6.0,
        lambda: client.fixtures_between(
            start_date, end_date, league_ids=[8, 82],
            include="participants;sidelined;statistics",
        ),
    )
    fixtures = (raw or {}).get("data") or []
    local_teams = store.list_teams()
    local_matches = _local_matches(store, start, end)
    fixture_matches: dict[int, dict[str, Any]] = {}
    advanced_rows = []
    for fixture in fixtures:
        local_match = _match_for_fixture(fixture, local_matches)
        if local_match:
            fixture_matches[int(fixture["id"])] = local_match
            stats = fixture.get("statistics") or []
            if stats:
                advanced_rows.append({
                    "match_id": local_match["match_id"],
                    "provider": "sportmonks",
                    "provider_fixture_id": str(fixture["id"]),
                    "competition_id": local_match["competition_id"],
                    "kickoff": local_match["kickoff"],
                    "retrieved_at": retrieved_at,
                    "stats": {
                        "statistics": stats,
                        "statistics_type_ids": sorted({
                            int(item.get("type_id")) for item in stats if item.get("type_id") is not None
                        }),
                    },
                    "raw_json": json.dumps(fixture, ensure_ascii=False, sort_keys=True),
                })

    details_fetched = 0
    evidence_items: list[Evidence] = []
    detail_errors: list[str] = []
    future_with_absences = []
    for fixture in fixtures:
        kickoff = _dt(fixture.get("starting_at"))
        if kickoff is None or kickoff < now or kickoff > now + timedelta(days=14):
            continue
        if not fixture.get("sidelined"):
            continue
        future_with_absences.append((kickoff, fixture))
    future_with_absences.sort(key=lambda item: item[0])
    # Detail lookups are cached for six hours and bounded to the first ten upcoming fixtures.
    for _, fixture in future_with_absences[:10]:
        fixture_id = int(fixture["id"])
        try:
            detail_raw, detail_cached, detail_retrieved_at = _cached(
                store,
                f"fixture-detail:{fixture_id}",
                6.0,
                lambda fid=fixture_id: client.fixture(
                    fid,
                    include="participants;sidelined.player;sidelined.type;sidelined.sideline;statistics.type",
                ),
            )
        except Exception as exc:
            detail_errors.append(f"fixture {fixture_id}: {type(exc).__name__}")
            continue
        detail = (detail_raw or {}).get("data") or {}
        if not detail:
            continue
        if not detail_cached:
            details_fetched += 1
        participant_map = _participant_team_map(detail, local_teams)
        from ..identity import build_canonical_team_name_index
        local_identity_index = build_canonical_team_name_index(local_teams.items())
        for participant in detail.get("participants") or []:
            external_id = participant.get("id")
            external_name = str(participant.get("name") or "")
            canonical_id = local_identity_index.get(_norm(external_name))
            if external_id is not None and canonical_id:
                store.upsert_team_identity_alias(
                    "sportmonks", str(external_id), canonical_id, external_name
                )
        evidence_items.extend(
            _sidelined_evidence(detail, participant_map, retrieved_at=detail_retrieved_at)
        )
        local_match = fixture_matches.get(fixture_id)
        detail_stats = detail.get("statistics") or []
        if local_match and detail_stats:
            advanced_rows.append({
                "match_id": local_match["match_id"],
                "provider": "sportmonks",
                "provider_fixture_id": str(fixture_id),
                "competition_id": local_match["competition_id"],
                "kickoff": local_match["kickoff"],
                "retrieved_at": detail_retrieved_at,
                "stats": {
                    "statistics": detail_stats,
                    "statistics_type_ids": sorted({
                        int(item.get("type_id")) for item in detail_stats if item.get("type_id") is not None
                    }),
                    "types": {
                        str(item.get("type_id")): (item.get("type") or {}).get("name")
                        for item in detail_stats if item.get("type_id") is not None
                    },
                },
                "raw_json": json.dumps(detail, ensure_ascii=False, sort_keys=True),
            })

    evidence_saved = store.upsert_evidence(evidence_items)
    advanced_by_match = {row["match_id"]: row for row in advanced_rows}
    stats_saved = store.upsert_advanced_stats(advanced_by_match.values())
    return {
        "fixtures_received": len(fixtures),
        "fixtures_matched": len(fixture_matches),
        "sidelined_evidence": len(evidence_items),
        "evidence_saved": evidence_saved,
        "advanced_stats_saved": stats_saved,
        "details_fetched": details_fetched,
        "detail_errors": detail_errors,
        "cache_hit": cached,
        "retrieved_at": retrieved_at,
    }
