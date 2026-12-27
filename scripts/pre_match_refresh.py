"""Quota-aware refresh of the five major leagues before near-term kickoffs."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from ub200_intelligence.domain import Match
from ub200_intelligence.providers.football_data import FootballDataClient, ProviderError
from ub200_intelligence.storage import SQLiteStore
from ub200_intelligence.postgres_store import open_store
from ub200_intelligence.operations import tracked_job

TOP_FIVE = ("PL", "PD", "SA", "BL1", "FL1")
LOCAL_TZ = ZoneInfo("Africa/Porto-Novo")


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


@tracked_job("pre_match_refresh", max_attempts=2)
def main() -> int:
    now = datetime.now(timezone.utc)
    local_today = now.astimezone(LOCAL_TZ).date()
    date_from = local_today
    date_to = local_today + timedelta(days=3)
    cache_hours = max(0.25, float(os.getenv("UB200_PREMATCH_FIXTURE_CACHE_HOURS", "1.75")))
    store = open_store()
    client = FootballDataClient(min_interval_seconds=9.0)
    successes = 0
    failures = []

    print(
        f"UB200 PRE-MATCH REFRESH — collected_at={now.isoformat()} "
        f"local_window={date_from}..{date_to} competitions={','.join(TOP_FIVE)}"
    )
    for competition in TOP_FIVE:
        key = f"pre-match:{competition}:{date_from.isoformat()}:{date_to.isoformat()}"
        cached = store.get_provider_payload(
            "football-data.org", key, max_age_hours=cache_hours
        )
        try:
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
                print("PRE-MATCH STOP — provider quota limit reached; remaining leagues deferred.")
                break

    # Optional injury/odds enrichment. It is deliberately skipped without a configured key.
    if os.getenv("API_FOOTBALL_KEY", "").strip():
        try:
            from ub200_intelligence.providers.api_football import APIFootballClient
            from ub200_intelligence.providers.api_football_daily import sync_api_football_matchday

            api_client = APIFootballClient()
            report = sync_api_football_matchday(
                store, api_client, TOP_FIVE, now=now
            )
            print("API-FOOTBALL PRE-MATCH — " + json.dumps(report, ensure_ascii=False, sort_keys=True))
            from ub200_intelligence.providers.context_data import sync_api_football_context

            context_report = sync_api_football_context(store, api_client, now=now)
            print("CONTEXT ANALYST DATA — " + json.dumps(
                context_report, ensure_ascii=False, sort_keys=True
            ))
        except Exception as exc:
            print(f"API-FOOTBALL PRE-MATCH — enrichment unavailable: {type(exc).__name__}: {str(exc)[:180]}")
    else:
        print("API-FOOTBALL PRE-MATCH — skipped; API_FOOTBALL_KEY is not configured.")

    print(
        f"PRE-MATCH SUMMARY — competitions_ok={successes}/{len(TOP_FIVE)} "
        f"failed={','.join(failures) if failures else 'none'}"
    )
    return 1 if successes == 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
