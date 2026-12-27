"""License-aware, cached orchestration for free public football datasets."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ..domain import Match
from .archive_reconciliation import reconcile_openfootball_records
from .public_datasets import (
    OPENFOOTBALL_COMPETITIONS,
    OpenFootballJSONCollector,
    OpenFootballWorldTXTCollector,
    PublicMatch,
    persist_public_matches,
)

SOURCE_POLICY = {
    "openfootball-json": {
        "license": "CC0-1.0", "commercial_use": "allowed",
        "enabled_in_production": True,
        "url": "https://github.com/openfootball/football.json",
    },
    "openligadb": {
        "license": "ODbL-1.0", "commercial_use": "allowed_with_attribution_and_share_alike",
        "enabled_in_production": True,
        "url": "https://www.openligadb.de",
    },
    "openfootball-world": {
        "license": "CC0-1.0", "commercial_use": "allowed",
        "enabled_in_production": True,
        "url": "https://github.com/openfootball/world",
    },
    "open-matchday": {
        "license": "repository disclaimer / upstream terms",
        "commercial_use": "not_allowed_without_written_permission",
        "enabled_in_production": False,
        "url": "https://github.com/oladeeayo/open-matchday",
    },
    "openplay": {
        "license": "CC-BY-4.0", "commercial_use": "requires_upstream_rights_review",
        "enabled_in_production": False,
        "url": "https://github.com/lmmaster/openplay",
    },
    "statsbomb-open-data": {
        "license": "StatsBomb data-use terms",
        "commercial_use": "research_only_subject_to_terms",
        "enabled_in_production": False,
        "url": "https://github.com/statsbomb/open-data",
    },
    "11footy-dataset": {
        "license": "CC-BY-NC-4.0", "commercial_use": "not_allowed",
        "enabled_in_production": False,
        "url": "https://github.com/fm-devlab/11footy-dataset",
    },
}

DEFAULT_ARCHIVE_SEASONS = tuple(
    f"{year}-{(year + 1) % 100:02d}" for year in range(2015, 2027)
)


def _load_cached_rows(store: Any, match_ids: list[str], provider: str, season: str) -> list[PublicMatch]:
    """Rehydrate already collected public records from the local SQLite snapshot."""
    if not match_ids:
        return []
    output: list[PublicMatch] = []
    for offset in range(0, len(match_ids), 500):
        batch = match_ids[offset:offset + 500]
        placeholders = ",".join("?" for _ in batch)
        with store.connect() as con:
            rows = con.execute(
                f"""SELECT m.match_id,m.competition_id,m.home_team_id,m.away_team_id,
                           m.kickoff,m.status,m.home_score,m.away_score,
                           h.team_name AS home_name,a.team_name AS away_name
                    FROM matches m
                    LEFT JOIN teams h ON h.team_id=m.home_team_id
                    LEFT JOIN teams a ON a.team_id=m.away_team_id
                    WHERE m.match_id IN ({placeholders})""",
                batch,
            ).fetchall()
        for row in rows:
            match = Match(
                match_id=row["match_id"], competition_id=row["competition_id"],
                home_team_id=row["home_team_id"], away_team_id=row["away_team_id"],
                kickoff=datetime.fromisoformat(row["kickoff"]), status=row["status"],
                home_score=row["home_score"], away_score=row["away_score"],
                home_team_name=row["home_name"], away_team_name=row["away_name"],
            )
            source_code = row["competition_id"].partition(":")[2]
            source_file = OPENFOOTBALL_COMPETITIONS.get(source_code, source_code)
            source_url = (
                f"https://raw.githubusercontent.com/openfootball/football.json/master/"
                f"{season}/{source_file}"
            )
            output.append(PublicMatch(match, provider, source_url, raw=None))
    return output


def collect_open_datasets(
    store: Any,
    *,
    seasons: tuple[str, ...] = DEFAULT_ARCHIVE_SEASONS,
    include_openfootball_json: bool = True,
    include_openfootball_world: bool = True,
    cache_hours: float = 168.0,
) -> dict[str, Any]:
    """Collect, audit and reconcile eligible public archives without fuzzy identity merges."""
    if not seasons:
        raise ValueError("at least one season is required")
    if cache_hours < 0:
        raise ValueError("cache_hours cannot be negative")
    now = datetime.now(timezone.utc).isoformat()
    totals = {"matches": 0, "advanced_stats": 0, "canonical_archive_matches": 0}
    reports: list[dict[str, Any]] = []

    if include_openfootball_json:
        collector = OpenFootballJSONCollector()
        for season in seasons:
            resource_key = f"dataset-manifest:v2:{season}"
            try:
                cached = store.get_provider_payload(
                    "openfootball-json", resource_key, max_age_hours=cache_hours
                )
                if cached and isinstance(cached.get("match_ids"), list):
                    rows = _load_cached_rows(store, cached["match_ids"], "openfootball", season)
                    coverage = cached.get("coverage") or {}
                    source_state = "cache"
                else:
                    rows, coverage = collector.collect_with_coverage(
                        season, OPENFOOTBALL_COMPETITIONS
                    )
                    persisted = persist_public_matches(store, rows)
                    totals["matches"] += persisted["matches"]
                    totals["advanced_stats"] += persisted["advanced_stats"]
                    source_state = "download"
                    store.upsert_provider_payload(
                        "openfootball-json", resource_key,
                        {
                            **SOURCE_POLICY["openfootball-json"],
                            "season": season,
                            "coverage": coverage,
                            "match_ids": [row.match.match_id for row in rows],
                        }, now,
                    )
                reconciliation = reconcile_openfootball_records(store, rows, season=season)
                totals["canonical_archive_matches"] += reconciliation.get(
                    "canonical_rows_written", 0
                )
                reports.append({
                    "source": "openfootball-json",
                    "status": "updated" if rows else "empty",
                    "season": season,
                    "state": source_state,
                    "received": len(rows),
                    "coverage": coverage,
                    "reconciliation": reconciliation,
                })
            except Exception as exc:
                reports.append({
                    "source": "openfootball-json",
                    "status": "failed",
                    "season": season,
                    "error": f"{type(exc).__name__}: {exc}",
                })

    if include_openfootball_world:
        resource_key = "dataset-manifest:africa"
        try:
            cached = store.get_provider_payload(
                "openfootball-world", resource_key, max_age_hours=cache_hours
            )
            if cached and isinstance(cached.get("match_ids"), list):
                rows = _load_cached_rows(
                    store, cached["match_ids"], "openfootball-world", "africa"
                )
                failures = cached.get("failed_files") or {}
                source_state = "cache"
            else:
                rows, failures = OpenFootballWorldTXTCollector().collect()
                persisted = persist_public_matches(store, rows)
                totals["matches"] += persisted["matches"]
                totals["advanced_stats"] += persisted["advanced_stats"]
                source_state = "download"
                store.upsert_provider_payload(
                    "openfootball-world", resource_key,
                    {
                        **SOURCE_POLICY["openfootball-world"],
                        "received": len(rows),
                        "failed_files": failures,
                        "match_ids": [row.match.match_id for row in rows],
                    }, now,
                )
            reports.append({
                "source": "openfootball-world",
                "status": "updated" if rows and not failures else "partial" if rows else "empty",
                "state": source_state,
                "received": len(rows),
                "failed_files": failures,
            })
        except Exception as exc:
            reports.append({
                "source": "openfootball-world",
                "status": "failed",
                "error": f"{type(exc).__name__}: {exc}",
            })

    for source in ("open-matchday", "openplay", "statsbomb-open-data", "11footy-dataset"):
        reports.append({
            "source": source,
            "status": "research_lane_available_not_yet_imported",
            "policy": SOURCE_POLICY[source],
            "next_step": "run isolated non-commercial research importer/backtest; do not mix into live production fixtures",
        })

    return {
        "totals": totals,
        "sources": reports,
        "production_enabled_sources": [
            source for source, policy in SOURCE_POLICY.items()
            if policy["enabled_in_production"]
        ],
    }
