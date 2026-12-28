"""Quota-aware pre-match refresh using the authenticated football-data.org catalogue."""
from __future__ import annotations

import os
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ub200_intelligence.domain import Match
from ub200_intelligence.providers.football_data import (
    FREE_TIER_COMPETITIONS, FootballDataClient, ProviderError, StandingRow,
    free_tier_competition_codes,
)
from ub200_intelligence.postgres_store import open_store
from ub200_intelligence.operations import tracked_job

LOCAL_TZ = ZoneInfo("Africa/Porto-Novo")
CATALOGUE_CACHE_HOURS = 20.0
STANDINGS_CACHE_HOURS = 20.0


def _restore_matches(rows: list[dict]) -> list[Match]:
    return [
        Match(
            match_id=row["match_id"], competition_id=row["competition_id"],
            home_team_id=row["home_team_id"], away_team_id=row["away_team_id"],
            kickoff=datetime.fromisoformat(row["kickoff"]), status=row["status"],
            home_score=row.get("home_score"), away_score=row.get("away_score"),
            home_team_name=row.get("home_team_name"), away_team_name=row.get("away_team_name"),
        )
        for row in rows
    ]


def _discover_competitions(store, client: FootballDataClient) -> tuple[list[dict], str]:
    cached = store.get_provider_payload(
        "football-data.org", "account-competitions", max_age_hours=CATALOGUE_CACHE_HOURS
    )
    if cached and isinstance(cached.get("data"), list) and cached["data"]:
        return cached["data"], "cache"
    catalogue = client.get_competitions()
    if not catalogue:
        raise ProviderError("football-data.org account returned no accessible competitions")
    retrieved = datetime.now(timezone.utc).isoformat()
    store.upsert_provider_payload(
        "football-data.org", "account-competitions", {"data": catalogue}, retrieved
    )
    return catalogue, "API"


@tracked_job("pre_match_refresh", max_attempts=2)
def main() -> int:
    now = datetime.now(timezone.utc)
    local_today = now.astimezone(LOCAL_TZ).date()
    date_from = local_today
    date_to = local_today + timedelta(days=max(3, min(
        int(os.getenv("UB200_PREMATCH_LOOKAHEAD_DAYS", "7")), 14
    )))
    cache_hours = max(0.25, float(os.getenv("UB200_PREMATCH_FIXTURE_CACHE_HOURS", "1.75")))
    store = open_store()
    # Free plan permits 10 requests/minute; 6.2s spacing leaves a safety margin.
    client = FootballDataClient(min_interval_seconds=14.0)

    try:
        catalogue, catalogue_source = _discover_competitions(store, client)
    except ProviderError as exc:
        print(f"PRE-MATCH ERROR — catalogue football-data.org: {exc}")
        print("PRONOSTICS — arrêt sûr : aucune compétition du compte n'a pu être vérifiée.")
        return 1

    # Only request competitions included in the documented free tier.
    # The authenticated catalogue may expose extra paid competitions; do not
    # spend the user's free quota on those.
    competitions = list(free_tier_competition_codes(catalogue))
    if not competitions:
        print("PRE-MATCH ERROR — aucune compétition exploitable dans le catalogue du compte.")
        return 1

    free_visible = free_tier_competition_codes(catalogue)
    excluded_catalogue = sorted({
        str(item.get("code") or "").strip().upper()
        for item in catalogue
        if str(item.get("code") or "").strip().upper()
        and str(item.get("code") or "").strip().upper() not in FREE_TIER_COMPETITIONS
    })
    print(
        f"UB200 PRE-MATCH REFRESH — source=football-data.org "
        f"catalogue={catalogue_source} competitions={len(competitions)}/{len(FREE_TIER_COMPETITIONS)} "
        f"free_catalogue_visible={len(free_visible)}/12 "
        f"local_window={date_from}..{date_to}"
    )
    if excluded_catalogue:
        print(
            "COMPÉTITIONS HORS PÉRIMÈTRE GRATUIT — exclues : "
            + ",".join(excluded_catalogue)
        )
    if len(free_visible) < len(FREE_TIER_COMPETITIONS):
        missing = sorted(set(FREE_TIER_COMPETITIONS) - set(free_visible))
        print(f"COMPÉTITIONS GRATUITES NON EXPOSÉES PAR CE COMPTE — {','.join(missing)}")

    successes = 0
    failures: list[str] = []
    standings_saved = 0
    standings_unavailable: list[str] = []

    for index, competition in enumerate(competitions):
        key = f"pre-match:{competition}:{date_from.isoformat()}:{date_to.isoformat()}"
        try:
            cached = store.get_provider_payload(
                "football-data.org", key, max_age_hours=cache_hours
            )
            if cached is not None and isinstance(cached.get("data"), list):
                matches = _restore_matches(cached["data"])
                source = "cache"
                collected_at = str(cached.get("collected_at") or "unknown")
            else:
                matches = client.get_matches(
                    competition, date_from=date_from, date_to=date_to
                )
                collected_at = datetime.now(timezone.utc).isoformat()
                rows = [
                    {
                        "match_id": item.match_id, "competition_id": item.competition_id,
                        "home_team_id": item.home_team_id, "away_team_id": item.away_team_id,
                        "kickoff": item.kickoff.isoformat(), "status": item.status,
                        "home_score": item.home_score, "away_score": item.away_score,
                        "home_team_name": item.home_team_name, "away_team_name": item.away_team_name,
                    }
                    for item in matches
                ]
                store.upsert_provider_payload(
                    "football-data.org", key,
                    {"data": rows, "collected_at": collected_at,
                     "window": [date_from.isoformat(), date_to.isoformat()]},
                    collected_at,
                )
                source = "API"
            saved = store.upsert_matches(matches)
            successes += 1
            near = sum(
                1 for item in matches
                if now <= item.kickoff.astimezone(timezone.utc) <= now + timedelta(hours=48)
                and item.status not in {"finished", "cancelled", "postponed"}
            )
            print(
                f"PRE-MATCH — {competition}: received={len(matches)} saved={saved} "
                f"within_48h={near} source={source} collected_at={collected_at}"
            )
        except (ProviderError, ValueError) as exc:
            failures.append(competition)
            print(f"PRE-MATCH ERROR — {competition}: {exc}")
            if "rate limit reached" in str(exc).lower():
                deferred = competitions[index + 1:]
                if deferred:
                    print("PRE-MATCH DEFERRED — " + ",".join(deferred))
                print("PRE-MATCH STOP — quota football-data.org atteinte; les compétitions restantes seront reprises au prochain cycle.")
                break

    # Standings are included in the free plan. Cache them to respect the 10 calls/minute limit.
    for competition in competitions:
        standings_key = f"standings:{competition}"
        cached = store.get_provider_payload(
            "football-data.org", standings_key, max_age_hours=STANDINGS_CACHE_HOURS
        )
        try:
            if cached is not None and isinstance(cached.get("data"), list):
                rows = [StandingRow(**row) for row in cached["data"]]
                source = "cache"
            else:
                rows = client.get_standings(competition)
                retrieved = datetime.now(timezone.utc).isoformat()
                store.upsert_provider_payload(
                    "football-data.org", standings_key,
                    {"data": [asdict(row) for row in rows]}, retrieved,
                )
                source = "API"
            saved = store.upsert_standings(rows)
            standings_saved += saved
            print(
                f"PRE-MATCH STANDINGS — {competition}: rows={len(rows)} "
                f"saved={saved} source={source}"
            )
        except (ProviderError, ValueError, TypeError) as exc:
            standings_unavailable.append(competition)
            print(f"PRE-MATCH STANDINGS — {competition}: unavailable ({exc})")
            if "rate limit reached" in str(exc).lower():
                print("PRE-MATCH STOP — quota atteinte pendant les classements.")
                break

    print(
        f"PRE-MATCH SUMMARY — competitions_ok={successes}/{len(competitions)} "
        f"failed={','.join(failures) if failures else 'none'} "
        f"standings_saved={standings_saved} "
        f"standings_unavailable={','.join(standings_unavailable) if standings_unavailable else 'none'} "
        f"provider=football-data.org"
    )
    return 0 if successes == len(competitions) else 1


if __name__ == "__main__":
    raise SystemExit(main())
