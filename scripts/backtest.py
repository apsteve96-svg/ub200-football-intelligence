"""Run leakage-safe rolling backtests against the production SQLite archive."""
from __future__ import annotations

import json
import os
from pathlib import Path

from ub200_intelligence.backtesting import rolling_backtest, weighted_backtest_summary
from ub200_intelligence.providers.football_data import FREE_TIER_COMPETITIONS
from ub200_intelligence.storage import SQLiteStore


def weighted_backtest_summary_from_dicts(reports: list[dict[str, object]]) -> dict[str, object]:
    """Rehydrate report rows to compute the exact weighted summary."""
    from ub200_intelligence.backtesting import BacktestReport

    return weighted_backtest_summary(
        BacktestReport(**report) for report in reports
    )


def main() -> int:
    database = Path(os.getenv("UB200_DB_PATH", "data/ub200_intelligence.db"))
    if not database.exists():
        print(f"BASE ABSENTE — {database}")
        return 2
    store = SQLiteStore(database)
    reports = []
    for competition in FREE_TIER_COMPETITIONS:
        history = store.load_history(
            competition,
            before=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
        )
        if not history:
            continue
        team_ids = sorted({
            team_id for match in history
            for team_id in (match.home_team_id, match.away_team_id)
        })
        advanced_history = store.load_advanced_history(
            team_ids,
            before=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
        )
        report = rolling_backtest(
            history,
            competition_id=competition,
            min_training_matches=int(os.getenv("UB200_BACKTEST_MIN_TRAIN", "30")),
            advanced_matches=advanced_history,
        )
        reports.append(report.to_dict())
    output = {
        "database": str(database),
        "method": "rolling_origin_strictly_before_kickoff",
        "reports": reports,
        "weighted_summary": weighted_backtest_summary_from_dicts(reports),
        "total_evaluated": sum(int(item["evaluated"]) for item in reports),
        "total_abstained": sum(int(item["abstained"]) for item in reports),
        "roi": None,
        "roi_note": "Non calculé : ce backtest ne prétend pas disposer de cotes historiques horodatées.",
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
