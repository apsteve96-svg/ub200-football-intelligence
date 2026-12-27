"""Collect Open-Matchday CSV snapshots into source-namespaced UB200 storage.

The source is non-commercial; this collector is opt-in and never feeds production
predictions directly. Upstream source attribution is preserved per row.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from ub200_intelligence.postgres_store import open_store
from ub200_intelligence.providers.public_datasets import (
    DEFAULT_OPENMATCHDAY_LEAGUES,
    OpenMatchdayCSVCollector,
    PublicFileDownloader,
    persist_public_matches,
)
from ub200_intelligence.storage import SQLiteStore


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--season-code", default=os.getenv("UB200_OPENMATCHDAY_SEASON", "2627"))
    parser.add_argument("--all-leagues", action="store_true")
    parser.add_argument("--db", default=os.getenv("UB200_DB_PATH", "data/ub200_intelligence.db"))
    parser.add_argument("--max-workers", type=int, default=4)
    args = parser.parse_args()
    if os.getenv("UB200_DATABASE_URL", "").strip():
        store = open_store()
    else:
        store = SQLiteStore(Path(args.db))
    collector = OpenMatchdayCSVCollector(
        downloader=PublicFileDownloader(timeout=25, max_bytes=30_000_000),
        season_code=args.season_code,
    )
    records, failures = collector.collect(
        all_leagues=args.all_leagues,
        leagues=DEFAULT_OPENMATCHDAY_LEAGUES,
        max_workers=max(1, min(args.max_workers, 6)),
    )
    persisted = persist_public_matches(store, records) if records else {"matches": 0, "advanced_stats": 0}
    report = {
        "source": "open-matchday",
        "license": "non-commercial; upstream source terms also apply",
        "season_code": args.season_code,
        "requested_all_leagues": args.all_leagues,
        "records_received": len(records),
        "persisted": persisted,
        "failures": failures,
    }
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0 if records else 1


if __name__ == "__main__":
    raise SystemExit(main())
