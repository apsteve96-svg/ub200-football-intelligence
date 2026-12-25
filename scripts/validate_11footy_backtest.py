"""Validate advanced-data coverage and report evidence-based factor promotion decisions."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def validate_reports(
    import_dir: str | Path,
    backtest_path: str | Path,
    challenger_path: str | Path | None = None,
) -> dict[str, object]:
    import_root = Path(import_dir)
    total_imported = 0
    total_xg_values = 0
    for competition in ("PL", "PD", "SA", "BL1", "FL1"):
        path = import_root / f"import-{competition}.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("source") != "11footy":
            raise ValueError(f"{competition}: unexpected source")
        counts = payload.get("counts") or {}
        coverage = payload.get("field_coverage") or {}
        imported = int(counts.get("advanced_matches_imported", 0))
        home_xg = int(coverage.get("home_xg", 0))
        away_xg = int(coverage.get("away_xg", 0))
        if imported <= 0 or home_xg <= 0 or away_xg <= 0:
            raise ValueError(
                f"{competition}: incomplete paired match-level xG coverage "
                f"(home={home_xg}, away={away_xg})"
            )
        total_imported += imported
        total_xg_values += home_xg + away_xg

    baseline = json.loads(Path(backtest_path).read_text(encoding="utf-8"))
    baseline_rows = baseline.get("reports") or []
    baseline_covered = sum(
        int(row.get("advanced_coverage_predictions", 0)) for row in baseline_rows
    )
    if not baseline_rows or baseline_covered <= 0:
        raise ValueError(
            "11footy import completed, but no evaluated prediction met the "
            "paired-xG history gate (at least five prior matches for both teams)"
        )

    # A broad rolling-origin result is necessary but not sufficient. Require
    # the latest complete European season as a separate chronological holdout.
    def summarize_xg(rows):
        coverage_total = sum(
            int(row.get("advanced_coverage_predictions", 0)) for row in rows
        )
        brier_pairs = [
            (float(row["advanced_brier_improvement"]), int(row.get("evaluated", 0)))
            for row in rows
            if row.get("advanced_brier_improvement") is not None
            and int(row.get("evaluated", 0)) > 0
        ]
        log_loss_pairs = [
            (float(row["advanced_log_loss_improvement"]), int(row.get("evaluated", 0)))
            for row in rows
            if row.get("advanced_log_loss_improvement") is not None
            and int(row.get("evaluated", 0)) > 0
        ]
        brier_weight = sum(weight for _, weight in brier_pairs)
        log_loss_weight = sum(weight for _, weight in log_loss_pairs)
        brier = (
            sum(value * weight for value, weight in brier_pairs) / brier_weight
            if brier_weight else None
        )
        log_loss = (
            sum(value * weight for value, weight in log_loss_pairs) / log_loss_weight
            if log_loss_weight else None
        )
        covered_leagues = [
            row for row in rows
            if int(row.get("advanced_coverage_predictions", 0)) >= 50
        ]
        no_regression = bool(covered_leagues) and all(
            row.get("advanced_brier_improvement") is not None
            and row.get("advanced_log_loss_improvement") is not None
            and float(row["advanced_brier_improvement"]) >= 0.0
            and float(row["advanced_log_loss_improvement"]) >= 0.0
            for row in covered_leagues
        )
        passed = (
            coverage_total >= 200
            and brier is not None and brier > 0
            and log_loss is not None and log_loss > 0
            and len(covered_leagues) >= 3
            and no_regression
        )
        return {
            "passed": passed,
            "coverage_predictions": coverage_total,
            "weighted_brier_improvement": brier,
            "weighted_log_loss_improvement": log_loss,
            "competitions_with_50_plus_covered_predictions": len(covered_leagues),
            "no_regression_in_covered_competitions": no_regression,
        }

    rolling_xg = summarize_xg(baseline_rows)
    holdout_rows = baseline.get("factor_holdout_reports") or []
    holdout_xg = summarize_xg(holdout_rows)
    xg_initial_gate = bool(rolling_xg["passed"] and holdout_xg["passed"])
    result = {
        "advanced_matches_imported": total_imported,
        "xg_field_values_imported": total_xg_values,
        "baseline_predictions_with_paired_xg_history": baseline_covered,
        "predictions_with_paired_xg_history": baseline_covered,
        "factor_promotion": {
            "xg": {
                "status": (
                    "rolling_and_latest_season_holdout_passed_ready_for_review"
                    if xg_initial_gate else "not_promoted"
                ),
                "rolling_origin": rolling_xg,
                "latest_season_holdout": holdout_xg,
                "production_enabled": False,
                "reason": (
                    "Both evaluations must pass; a reviewer must inspect the report before "
                    "changing the production flag. This workflow never enables factors automatically."
                ),
            },
            "shots_shots_on_target_big_chances_corners_fouls_cards": {
                "status": "not_individually_ablation_tested",
                "production_enabled": False,
            },
        },
    }
    if challenger_path is not None:
        challenger = json.loads(Path(challenger_path).read_text(encoding="utf-8"))
        challenger_rows = challenger.get("reports") or []
        predictions = int(challenger.get("total_challenger_predictions", 0))
        compared = int(challenger.get("total_compared_fixtures", 0))
        summary = challenger.get("weighted_summary") or {}
        challenger_valid = bool(challenger_rows) and predictions > 0 and compared > 0
        if challenger_valid:
            challenger_valid = all(
                summary.get(f"baseline_{metric}") is not None
                and summary.get(f"challenger_{metric}") is not None
                for metric in ("mae", "rmse", "poisson_nll")
            )
        result["combined_challenger"] = {
            "status": "evaluated_but_not_promoted" if challenger_valid else "not_evaluated_no_paired_real_data",
            "predictions": predictions,
            "compared_fixtures": compared,
            "production_enabled": False,
        }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import-dir", default="reports")
    parser.add_argument("--backtest", default="reports/11footy-historical-backtest.json")
    parser.add_argument(
        "--challenger-backtest",
        default="reports/11footy-challenger-backtest.json",
    )
    args = parser.parse_args()
    result = validate_reports(args.import_dir, args.backtest, args.challenger_backtest)
    print("11FOOTY CHALLENGER COVERAGE VALIDATED: " + json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
