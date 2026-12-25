"""Manual/scheduled ingestion of keyless public football datasets."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from ub200_intelligence.providers.public_datasets import (
    DEFAULT_OPENMATCHDAY_LEAGUES,
    OpenFootballJSONCollector,
    OpenMatchdayCSVCollector,
    persist_public_matches,
)
from ub200_intelligence.storage import SQLiteStore


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--season", default=os.getenv("UB200_PUBLIC_SEASON", "2026-27"))
    parser.add_argument("--openmatchday-season", default=os.getenv("UB200_OPENMATCHDAY_SEASON", "2627"))
    parser.add_argument("--all-leagues", action="store_true", help="try every league in the publisher index")
    parser.add_argument("--skip-openfootball", action="store_true")
    parser.add_argument("--skip-openmatchday", action="store_true")
    parser.add_argument("--db", default=os.getenv("UB200_DB_PATH", "data/ub200_intelligence.db"))
    args = parser.parse_args()

    store = SQLiteStore(Path(args.db))
    totals = {"matches": 0, "advanced_stats": 0}
    errors: dict[str, str] = {}

    if not args.skip_openfootball:
        collector = OpenFootballJSONCollector()
        rows = collector.collect(args.season)
        result = persist_public_matches(store, rows)
        for key, value in result.items():
            totals[key] += value
        print(f"OPENFOOTBALL — {result}; season={args.season}")

    if not args.skip_openmatchday:
        collector = OpenMatchdayCSVCollector(season_code=args.openmatchday_season)
        rows, failures = collector.collect(all_leagues=args.all_leagues)
        result = persist_public_matches(store, rows)
        for key, value in result.items():
            totals[key] += value
        errors.update(failures)
        print(
            f"OPEN-MATCHDAY — {result}; leagues={'all' if args.all_leagues else len(DEFAULT_OPENMATCHDAY_LEAGUES)}; "
            f"season={args.openmatchday_season}; source_errors={len(failures)}"
        )

    print("TOTAL PUBLIC DATASETS — " + json.dumps(totals, ensure_ascii=False))
    if errors:
        print("SOURCE WARNINGS — " + json.dumps(errors, ensure_ascii=False, sort_keys=True))
    print("DATABASE — " + json.dumps(store.summary_counts(), ensure_ascii=False, sort_keys=True))
    return 0 if totals["matches"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
