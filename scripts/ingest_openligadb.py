"""Refresh OpenLigaDB's public match archive into persistent UB200 storage.

OpenLigaDB is supplemental, attribution-required ODbL data. It is never treated
as a replacement for the primary provider and is isolated by provider IDs.
"""
from __future__ import annotations

import json
import os

from ub200_intelligence.postgres_store import open_store
from ub200_intelligence.providers.openligadb import collect_openligadb


def main() -> int:
    if not os.getenv("UB200_DATABASE_URL", "").strip():
        raise SystemExit("UB200_DATABASE_URL is required for production ingestion")
    store = open_store()
    report = collect_openligadb(store, leagues=("bl1", "bl2", "bl3"), cache_hours=20.0)
    print("OPENLIGADB — " + json.dumps(report, ensure_ascii=False, sort_keys=True))
    failed = [row for row in report["sources"] if row.get("status") == "failed"]
    successful = [row for row in report["sources"] if row.get("status") in {"updated", "unchanged", "empty"}]
    if not successful:
        print("OPENLIGADB — no successful league response; primary provider data remains untouched")
        return 1
    if failed:
        print(f"OPENLIGADB — partial failure: {len(failed)} league(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
