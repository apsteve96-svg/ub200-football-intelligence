"""Print the current historical coverage report for UB200's five priority leagues."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from ub200_intelligence.history_coverage import audit
from ub200_intelligence.storage import SQLiteStore
from ub200_intelligence.postgres_store import open_store


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/ub200_intelligence.db"))
    parser.add_argument("--min-seasons", type=int, default=5)
    parser.add_argument("--min-matches", type=int, default=1500)
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--include-ucl", action="store_true", help="also audit UEFA Champions League (football-data.org code CL)")
    parser.add_argument("--ucl-min-seasons", type=int, default=5)
    parser.add_argument("--ucl-min-matches", type=int, default=300)
    args = parser.parse_args()
    if args.min_seasons < 1 or args.min_matches < 1:
        parser.error("coverage thresholds must be positive")
    store = open_store() if os.getenv("UB200_DATABASE_URL", "").strip() else SQLiteStore(args.db)
    report = audit(
        store, args.min_seasons, args.min_matches, include_ucl=args.include_ucl,
        ucl_min_seasons=args.ucl_min_seasons, ucl_min_matches=args.ucl_min_matches,
    )
    print("HISTORICAL COMPETITION COVERAGE — " + json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 1 if args.strict and not report["all_meet_minimum"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
