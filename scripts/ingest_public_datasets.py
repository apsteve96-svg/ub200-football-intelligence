"""Manual/scheduled ingestion of keyless public football datasets.

Each collector is isolated: one source failing never prevents the others from
being attempted. Sources are additive and retain provider namespaces.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from ub200_intelligence.providers.public_datasets import (
    DEFAULT_OPENMATCHDAY_LEAGUES,
    OpenFootballJSONCollector,
    OpenFootballWorldTXTCollector,
    OpenMatchdayCSVCollector,
    persist_public_matches,
)
from ub200_intelligence.storage import SQLiteStore


def _persist(store: SQLiteStore, rows: list, totals: dict[str, int]) -> None:
    result = persist_public_matches(store, rows)
    for key, value in result.items():
        totals[key] += value


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--season", default=os.getenv("UB200_PUBLIC_SEASON", "2026-27"))
    parser.add_argument("--openmatchday-season", default=os.getenv("UB200_OPENMATCHDAY_SEASON", "2627"))
    parser.add_argument("--all-leagues", action="store_true", help="try every league in the publisher index")
    parser.add_argument("--skip-openfootball", action="store_true")
    parser.add_argument("--skip-openfootball-world", action="store_true")
    parser.add_argument("--skip-openmatchday", action="store_true")
    parser.add_argument("--db", default=os.getenv("UB200_DB_PATH", "data/ub200_intelligence.db"))
    args = parser.parse_args()

    store = SQLiteStore(Path(args.db))
    totals = {"matches": 0, "advanced_stats": 0}
    errors: dict[str, str] = {}

    if not args.skip_openfootball:
        try:
            rows = OpenFootballJSONCollector().collect(args.season)
            _persist(store, rows, totals)
            print(f"OPENFOOTBALL JSON — {len(rows)} lignes reçues; season={args.season}")
        except Exception as exc:
            errors["openfootball-json"] = f"{type(exc).__name__}: {exc}"

    if not args.skip_openfootball_world:
        try:
            rows, failures = OpenFootballWorldTXTCollector().collect()
            _persist(store, rows, totals)
            errors.update({f"openfootball-world:{key}": value for key, value in failures.items()})
            print(f"OPENFOOTBALL WORLD — {len(rows)} lignes reçues; fichiers en échec={len(failures)}")
        except Exception as exc:
            errors["openfootball-world"] = f"{type(exc).__name__}: {exc}"

    if not args.skip_openmatchday:
        try:
            collector = OpenMatchdayCSVCollector(season_code=args.openmatchday_season)
            rows, failures = collector.collect(all_leagues=args.all_leagues)
            _persist(store, rows, totals)
            errors.update({f"openmatchday:{key}": value for key, value in failures.items()})
            league_count = "all" if args.all_leagues else len(DEFAULT_OPENMATCHDAY_LEAGUES)
            print(
                f"OPEN-MATCHDAY — {len(rows)} lignes reçues; leagues={league_count}; "
                f"season={args.openmatchday_season}; source_errors={len(failures)}"
            )
        except Exception as exc:
            errors["openmatchday"] = f"{type(exc).__name__}: {exc}"

    print("TOTAL PUBLIC DATASETS — " + json.dumps(totals, ensure_ascii=False))
    if errors:
        print("SOURCE WARNINGS — " + json.dumps(errors, ensure_ascii=False, sort_keys=True))
    print("DATABASE — " + json.dumps(store.summary_counts(), ensure_ascii=False, sort_keys=True))
    return 0 if totals["matches"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
