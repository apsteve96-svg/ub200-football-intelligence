"""License-aware orchestration for keyless public football datasets."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .public_datasets import (
    OPENFOOTBALL_COMPETITIONS,
    OpenFootballJSONCollector,
    OpenFootballWorldTXTCollector,
    persist_public_matches,
)

SOURCE_POLICY = {
    "openfootball-json": {
        "license": "CC0-1.0", "commercial_use": "allowed",
        "enabled_in_production": True,
        "url": "https://github.com/openfootball/football.json",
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


def collect_open_datasets(
    store: Any,
    *,
    seasons: tuple[str, ...] = ("2026-27",),
    include_openfootball_json: bool = True,
    include_openfootball_world: bool = True,
) -> dict[str, Any]:
    """Collect eligible datasets independently; never merge provider namespaces."""
    if not seasons:
        raise ValueError("at least one season is required")
    now = datetime.now(timezone.utc).isoformat()
    totals = {"matches": 0, "advanced_stats": 0}
    reports: list[dict[str, Any]] = []

    def persist(source: str, rows: list[Any]) -> dict[str, int]:
        saved = persist_public_matches(store, rows)
        totals["matches"] += saved["matches"]
        totals["advanced_stats"] += saved["advanced_stats"]
        return saved

    if include_openfootball_json:
        collector = OpenFootballJSONCollector()
        for season in seasons:
            try:
                rows = collector.collect(season, OPENFOOTBALL_COMPETITIONS)
                saved = persist("openfootball-json", rows)
                reports.append({
                    "source": "openfootball-json",
                    "status": "updated" if rows else "empty",
                    "season": season, "received": len(rows), **saved,
                })
                store.upsert_provider_payload(
                    "openfootball-json", f"dataset-manifest:{season}",
                    {
                        **SOURCE_POLICY["openfootball-json"],
                        "season": season, "received": len(rows),
                        "match_ids": [row.match.match_id for row in rows],
                    }, now,
                )
            except Exception as exc:
                reports.append({
                    "source": "openfootball-json", "status": "failed",
                    "season": season, "error": f"{type(exc).__name__}: {exc}",
                })

    if include_openfootball_world:
        try:
            rows, failures = OpenFootballWorldTXTCollector().collect()
            saved = persist("openfootball-world", rows)
            reports.append({
                "source": "openfootball-world",
                "status": "updated" if rows and not failures else "partial" if rows else "empty",
                "received": len(rows), "failed_files": failures, **saved,
            })
            store.upsert_provider_payload(
                "openfootball-world", "dataset-manifest:africa",
                {
                    **SOURCE_POLICY["openfootball-world"],
                    "received": len(rows), "failed_files": failures,
                    "match_ids": [row.match.match_id for row in rows],
                }, now,
            )
        except Exception as exc:
            reports.append({
                "source": "openfootball-world", "status": "failed",
                "error": f"{type(exc).__name__}: {exc}",
            })

    for source in ("open-matchday", "openplay", "statsbomb-open-data", "11footy-dataset"):
        reports.append({
            "source": source, "status": "blocked_by_license_policy",
            "policy": SOURCE_POLICY[source],
        })

    return {
        "totals": totals,
        "sources": reports,
        "production_enabled_sources": [
            source for source, policy in SOURCE_POLICY.items()
            if policy["enabled_in_production"]
        ],
    }
