"""Run the isolated multifactor challenger against the baseline on matched fixtures."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ub200_intelligence.challenger_backtest import rolling_goal_rate_backtest
from ub200_intelligence.providers.football_data import FREE_TIER_COMPETITIONS
from ub200_intelligence.storage import SQLiteStore


_METRICS = (
    "mae", "rmse", "poisson_nll",
)


def _weighted_summary(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """Weight each league/season by paired fixtures; never average means equally."""
    total = sum(int(row["compared_fixtures"]) for row in reports)
    result: dict[str, Any] = {"compared_fixtures": total}
    for metric in _METRICS:
        for model in ("baseline", "challenger"):
            key = f"{model}_{metric}"
            eligible = [
                row for row in reports
                if row.get(key) is not None and int(row["compared_fixtures"]) > 0
            ]
            denominator = sum(int(row["compared_fixtures"]) for row in eligible)
            result[key] = (
                sum(float(row[key]) * int(row["compared_fixtures"]) for row in eligible)
                / denominator
                if denominator else None
            )
        base = result[f"baseline_{metric}"]
        challenger = result[f"challenger_{metric}"]
        result[f"{metric}_improvement"] = (
            base - challenger if base is not None and challenger is not None else None
        )
    return result


def main() -> int:
    database = Path(os.getenv("UB200_DB_PATH", "data/ub200_intelligence.db"))
    if not database.exists():
        print(f"BASE ABSENTE — {database}")
        return 2

    store = SQLiteStore(database)
    as_of = datetime.now(timezone.utc)
    reports: list[dict[str, Any]] = []
    for competition in FREE_TIER_COMPETITIONS:
        history = store.load_history(competition, before=as_of)
        if not history:
            continue
        team_ids = sorted({
            team_id
            for match in history
            for team_id in (match.home_team_id, match.away_team_id)
        })
        advanced_history = store.load_advanced_history(team_ids, before=as_of)
        # The archive has kickoff timestamps but no trusted season field in the
        # UB200 match schema. Derive the European season boundary consistently.
        seasons = sorted({
            f"{(row.kickoff.year if row.kickoff.month >= 8 else row.kickoff.year - 1)}/"
            f"{str((row.kickoff.year if row.kickoff.month >= 8 else row.kickoff.year - 1) + 1)[-2:]}"
            for row in history
        })
        for season in seasons:
            report = rolling_goal_rate_backtest(
                history,
                advanced_history,
                competition_id=competition,
                min_training_matches=int(os.getenv("UB200_BACKTEST_MIN_TRAIN", "30")),
                target_season=season,
            )
            reports.append(report.to_dict())

    total_predictions = sum(int(row["challenger_predictions"]) for row in reports)
    total_compared = sum(int(row["compared_fixtures"]) for row in reports)
    output = {
        "database": str(database),
        "as_of_utc": as_of.isoformat(),
        "method": "strict_rolling_origin_same_fixture_goal_rate_ablation_by_european_season",
        "season_convention": "1 August to 31 July; target seasons are evaluated separately while all strictly earlier seasons remain eligible for training.",
        "reports": reports,
        "by_competition_and_season": reports,
        "weighted_summary": _weighted_summary(reports),
        "season_summaries": {
            season: _weighted_summary([
                row for row in reports if row.get("season") == season
            ])
            for season in sorted({str(row["season"]) for row in reports if row.get("season")})
        },
        "total_challenger_predictions": total_predictions,
        "total_compared_fixtures": total_compared,
        "total_baseline_abstentions": sum(
            int(row["baseline_abstentions_on_challenger_cohort"]) for row in reports
        ),
        "total_advanced_score_mismatches": sum(
            int(row["advanced_score_mismatches"]) for row in reports
        ),
        "total_baseline_duplicate_fixtures": sum(
            int(row["baseline_duplicate_fixtures"]) for row in reports
        ),
        "total_advanced_duplicate_fixtures": sum(
            int(row["advanced_duplicate_fixtures"]) for row in reports
        ),
        "roi": None,
        "roi_note": (
            "Non calculé : aucune cote historique horodatée pré-match "
            "n'est utilisée dans cette évaluation."
        ),
        "promotion_rule": (
            "Ne pas intégrer le challenger en production sur la seule base de ce rapport. "
            "Exiger une amélioration cohérente sur MAE, RMSE et Poisson NLL, une couverture "
            "suffisante par compétition, puis confirmer sur un holdout chronologique ultérieur."
        ),
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
