"""Manual/scheduled ingestion of keyless public football datasets.

Each collector is isolated: one source failing never prevents the others from
being attempted. Sources are additive and retain provider namespaces.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from ub200_intelligence.providers.public_collection import (
    DEFAULT_ARCHIVE_SEASONS, collect_open_datasets,
)
from ub200_intelligence.storage import SQLiteStore
from ub200_intelligence.postgres_store import open_store


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--seasons",
        default=os.getenv("UB200_PUBLIC_SEASONS", ",".join(DEFAULT_ARCHIVE_SEASONS)),
        help="comma-separated seasons, e.g. 2019-20,2020-21,2021-22",
    )
    parser.add_argument("--skip-openfootball-json", action="store_true")
    parser.add_argument("--skip-openfootball-world", action="store_true")
    parser.add_argument("--db", default=os.getenv("UB200_DB_PATH", "data/ub200_intelligence.db"))
    args = parser.parse_args()
    seasons = tuple(item.strip() for item in args.seasons.split(",") if item.strip())
    if not seasons:
        parser.error("--seasons must contain at least one season")

    store = open_store() if os.getenv('UB200_DATABASE_URL', '').strip() else SQLiteStore(Path(args.db))
    report = collect_open_datasets(
        store,
        seasons=seasons,
        include_openfootball_json=not args.skip_openfootball_json,
        include_openfootball_world=not args.skip_openfootball_world,
    )
    print("PUBLIC DATASET COLLECTION — " + json.dumps(report, ensure_ascii=False, sort_keys=True))
    print("DATABASE — " + json.dumps(store.summary_counts(), ensure_ascii=False, sort_keys=True))
    collected = any(int(source.get("received", 0) or 0) > 0 for source in report["sources"])
    return 0 if collected else 1

if __name__ == "__main__":
    raise SystemExit(main())
