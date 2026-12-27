import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from validate_11footy_backtest import validate_reports  # noqa: E402


def _write_inputs(root, baseline_rows):
    import_dir = root / "imports"
    import_dir.mkdir()
    for competition in ("PL", "PD", "SA", "BL1", "FL1"):
        (import_dir / f"import-{competition}.json").write_text(json.dumps({
            "source": "11footy",
            "counts": {"advanced_matches_imported": 100},
            "field_coverage": {"home_xg": 100, "away_xg": 100},
        }))
    backtest = root / "backtest.json"
    backtest.write_text(json.dumps({
        "reports": baseline_rows,
        "factor_holdout_reports": baseline_rows,
    }))
    challenger = root / "challenger.json"
    challenger.write_text(json.dumps({
        "reports": [{"competition_id": "PL"}],
        "total_challenger_predictions": 100,
        "total_compared_fixtures": 80,
        "weighted_summary": {
            "baseline_mae": 1.1, "challenger_mae": 1.0,
            "baseline_rmse": 1.4, "challenger_rmse": 1.3,
            "baseline_poisson_nll": 1.5, "challenger_poisson_nll": 1.4,
        },
    }))
    return import_dir, backtest, challenger


def test_xg_not_promoted_when_oos_metrics_do_not_improve(tmp_path):
    rows = [
        {
            "competition_id": code, "evaluated": 100,
            "advanced_coverage_predictions": 70,
            "advanced_brier_improvement": -0.001,
            "advanced_log_loss_improvement": 0.002,
        }
        for code in ("PL", "PD", "SA")
    ]
    imports, backtest, challenger = _write_inputs(tmp_path, rows)
    result = validate_reports(imports, backtest, challenger)
    assert result["factor_promotion"]["xg"]["status"] == "not_promoted"
    assert result["factor_promotion"]["xg"]["production_enabled"] is False


def test_xg_initial_gate_requires_both_metrics_and_multiple_leagues(tmp_path):
    rows = [
        {
            "competition_id": code, "evaluated": 100,
            "advanced_coverage_predictions": 70,
            "advanced_brier_improvement": 0.002,
            "advanced_log_loss_improvement": 0.003,
        }
        for code in ("PL", "PD", "SA")
    ]
    imports, backtest, challenger = _write_inputs(tmp_path, rows)
    result = validate_reports(imports, backtest, challenger)
    decision = result["factor_promotion"]["xg"]
    assert decision["status"] == "rolling_and_latest_season_holdout_passed_ready_for_review"
    assert decision["production_enabled"] is False


def test_missing_combined_challenger_data_does_not_hide_xg_ablation(tmp_path):
    rows = [
        {
            "competition_id": code, "evaluated": 100,
            "advanced_coverage_predictions": 70,
            "advanced_brier_improvement": 0.002,
            "advanced_log_loss_improvement": 0.003,
        }
        for code in ("PL", "PD", "SA")
    ]
    imports, backtest, challenger = _write_inputs(tmp_path, rows)
    challenger.write_text(json.dumps({
        "reports": [], "total_challenger_predictions": 0,
        "total_compared_fixtures": 0, "weighted_summary": {},
    }))
    result = validate_reports(imports, backtest, challenger)
    assert result["combined_challenger"]["status"] == "not_evaluated_no_paired_real_data"
    assert result["factor_promotion"]["xg"]["status"] == "rolling_and_latest_season_holdout_passed_ready_for_review"


def test_positive_rolling_result_does_not_override_failed_latest_season_holdout(tmp_path):
    rows = [
        {
            "competition_id": code, "evaluated": 100,
            "advanced_coverage_predictions": 70,
            "advanced_brier_improvement": 0.002,
            "advanced_log_loss_improvement": 0.003,
        }
        for code in ("PL", "PD", "SA")
    ]
    imports, backtest, challenger = _write_inputs(tmp_path, rows)
    payload = json.loads(backtest.read_text())
    payload["factor_holdout_reports"] = [
        {
            **row,
            "advanced_brier_improvement": -0.001,
        }
        for row in rows
    ]
    backtest.write_text(json.dumps(payload))
    result = validate_reports(imports, backtest, challenger)
    decision = result["factor_promotion"]["xg"]
    assert decision["rolling_origin"]["passed"] is True
    assert decision["latest_season_holdout"]["passed"] is False
    assert decision["status"] == "not_promoted"
    assert decision["production_enabled"] is False
