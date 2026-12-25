"""Run the isolated multifactor challenger against the baseline on matched fixtures."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from ub200_intelligence.challenger_backtest import rolling_goal_rate_backtest
from ub200_intelligence.providers.football_data import FREE_TIER_COMPETITIONS
from ub200_intelligence.storage import SQLiteStore


def main() -> int:
    database = Path(os.getenv("UB200_DB_PATH", "data/ub200_intelligence.db"))
    if not database.exists():
        print(f"BASE ABSENTE — {database}")
        return 2

    store = SQLiteStore(database)
    as_of = datetime.now(timezone.utc)
    reports = []
    for competition in FREE_TIER_COMPETITIONS:
        history = store.load_history(competition, before=as_of)
        if not history:
            continue
        team_ids = sorted({
            team_id
            for match in history
            for team_id in (match.home_team_id, match.away_team_id)
        })
        advanced_history = store.load_advanced_history(
            team_ids, before=as_of,
        )
        report = rolling_goal_rate_backtest(
            history,
            advanced_history,
            competition_id=competition,
            min_training_matches=int(os.getenv("UB200_BACKTEST_MIN_TRAIN", "30")),
        )
        reports.append(report.to_dict())

    output = {
        "database": str(database),
        "method": "strict_rolling_origin_same_fixture_goal_rate_ablation",
        "reports": reports,
        "total_challenger_predictions": sum(
            int(row["challenger_predictions"]) for row in reports
        ),
        "total_compared_fixtures": sum(
            int(row["compared_fixtures"]) for row in reports
        ),
        "roi": None,
        "roi_note": (
            "Non calculé : aucune cote historique horodatée pré-match "
            "n'est utilisée dans cette évaluation."
        ),
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
