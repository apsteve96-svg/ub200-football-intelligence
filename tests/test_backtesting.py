from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from ub200_intelligence.backtesting import rolling_backtest, weighted_backtest_summary
from ub200_intelligence.features import HistoricalMatch


def _history(count=120):
    start = datetime(2024, 1, 1, tzinfo=timezone.utc)
    teams = [f"team-{i}" for i in range(10)]
    rows = []
    for i in range(count):
        home = teams[i % len(teams)]
        away = teams[(i * 3 + 1) % len(teams)]
        if home == away:
            away = teams[(i * 3 + 2) % len(teams)]
        # A deterministic but varied historical score sequence.
        hg = (i * 7 + i // 3) % 4
        ag = (i * 5 + i // 7) % 3
        rows.append(HistoricalMatch(
            kickoff=start + timedelta(days=i),
            home_team_id=home,
            away_team_id=away,
            home_goals=hg,
            away_goals=ag,
            competition_id="league-a",
        ))
    return rows


def test_rolling_backtest_returns_metrics_and_counts_abstentions():
    report = rolling_backtest(
        _history(), competition_id="league-a", min_training_matches=30
    )
    assert report.evaluated > 0
    assert report.abstained > 0
    assert 0 <= report.accuracy_1x2 <= 1
    assert report.brier_1x2 >= 0
    assert report.log_loss_1x2 >= 0
    assert report.brier_over_25 >= 0
    assert report.log_loss_over_25 >= 0
    assert report.brier_btts_yes >= 0
    assert report.log_loss_btts_yes >= 0
    assert report.brier_home_minus_1_5 >= 0
    assert report.log_loss_home_minus_1_5 >= 0
    assert report.brier_away_minus_1_5 >= 0
    assert report.log_loss_away_minus_1_5 >= 0
    assert report.baseline_brier_over_25 >= 0
    assert report.baseline_log_loss_over_25 >= 0
    assert report.over_25_log_loss_improvement_vs_baseline is not None
    assert report.over_25_brier_improvement_vs_baseline is not None
    assert report.baseline_brier_btts_yes >= 0
    assert report.baseline_log_loss_btts_yes >= 0
    assert report.btts_log_loss_improvement_vs_baseline is not None
    assert report.btts_brier_improvement_vs_baseline is not None
    assert report.baseline_brier_home_minus_1_5 >= 0
    assert report.baseline_log_loss_home_minus_1_5 >= 0
    assert report.home_minus_1_5_log_loss_improvement_vs_baseline is not None
    assert report.home_minus_1_5_brier_improvement_vs_baseline is not None
    assert report.baseline_brier_away_minus_1_5 >= 0
    assert report.baseline_log_loss_away_minus_1_5 >= 0
    assert report.away_minus_1_5_log_loss_improvement_vs_baseline is not None
    assert report.away_minus_1_5_brier_improvement_vs_baseline is not None
    assert report.baseline_log_loss_1x2 >= 0
    assert report.log_loss_improvement_vs_baseline is not None
    assert report.brier_improvement_vs_baseline is not None


def test_rolling_backtest_never_uses_other_competitions():
    rows = _history(40)
    report = rolling_backtest(
        rows, competition_id="missing", min_training_matches=1
    )
    assert report.evaluated == 0
    assert report.abstained == 0
    assert report.accuracy_1x2 is None


def test_rolling_backtest_accepts_advanced_history_without_future_leakage():
    from ub200_intelligence.advanced_features import AdvancedMatch

    history = _history(60)
    advanced = [
        AdvancedMatch(
            kickoff=row.kickoff, home_team_id=row.home_team_id,
            away_team_id=row.away_team_id, home_goals=row.home_goals,
            away_goals=row.away_goals, competition_id=row.competition_id,
            home_xg=2.2, away_xg=0.6,
        )
        for row in history
    ]
    report = rolling_backtest(
        history, competition_id="league-a", min_training_matches=30,
        advanced_matches=advanced,
    )
    assert report.evaluated > 0
    assert report.log_loss_1x2 is not None


def test_rolling_backtest_reports_direct_advanced_vs_base_model_comparison():
    from ub200_intelligence.advanced_features import AdvancedMatch

    history = _history(60)
    advanced = [
        AdvancedMatch(
            kickoff=row.kickoff, home_team_id=row.home_team_id,
            away_team_id=row.away_team_id, home_goals=row.home_goals,
            away_goals=row.away_goals, competition_id=row.competition_id,
            home_xg=2.4, away_xg=0.5,
            home_shots=13, away_shots=8,
            home_shots_on_target=5, away_shots_on_target=3,
            home_big_chances=3, away_big_chances=1,
            home_corners=6, away_corners=4,
            home_fouls=9, away_fouls=12,
            home_yellow_cards=1, away_yellow_cards=2,
        )
        for row in history
    ]
    report = rolling_backtest(
        history, competition_id="league-a", min_training_matches=30,
        advanced_matches=advanced,
    )
    assert report.base_model_brier_1x2 is not None
    assert report.base_model_log_loss_1x2 is not None
    assert report.advanced_log_loss_improvement is not None
    assert report.advanced_brier_improvement is not None
    assert report.advanced_coverage_predictions > 0
    assert report.shots_coverage_predictions > 0
    assert report.shots_on_target_coverage_predictions > 0
    assert report.big_chances_coverage_predictions > 0
    assert report.corners_coverage_predictions > 0
    assert report.fouls_coverage_predictions > 0
    assert report.cards_coverage_predictions > 0
    assert report.advanced_coverage_rate is not None
    assert 0 <= report.advanced_coverage_predictions <= report.evaluated
    assert 0.0 <= report.advanced_coverage_rate <= 1.0
    assert report.expected_calibration_error_1x2 is not None
    assert 0.0 <= report.expected_calibration_error_1x2 <= 1.0
    assert report.calibrated_brier_1x2 is not None
    assert report.calibrated_log_loss_1x2 is not None
    assert report.calibrated_expected_calibration_error_1x2 is not None
    assert report.temperature_applied_predictions <= report.evaluated
    assert report.mean_calibration_temperature is not None


def test_temperature_scaling_preserves_probability_simplex_and_calibrates_overconfidence():
    from ub200_intelligence.backtesting import _fit_temperature, _temperature_scale

    history = []
    for index in range(100):
        actual = 0 if index < 50 else 1 if index < 75 else 2
        history.append(((0.8, 0.1, 0.1), actual))
    temperature = _fit_temperature(history)
    scaled = _temperature_scale((0.8, 0.1, 0.1), temperature)
    assert temperature > 1.0
    assert sum(scaled) == pytest.approx(1.0)
    assert max(scaled) < 0.8



def test_weighted_backtest_summary_weights_each_league_by_evaluated_matches():
    first = rolling_backtest(
        _history(80), competition_id="league-a", min_training_matches=30
    )
    second = replace(
        first,
        competition_id="league-b",
        evaluated=first.evaluated * 3,
        brier_over_25=first.brier_over_25 + 0.12,
        log_loss_over_25=first.log_loss_over_25 + 0.24,
    )
    summary = weighted_backtest_summary([first, second])
    over = summary["markets"]["over_2_5"]
    assert summary["evaluated"] == first.evaluated * 4
    assert over["model_brier"] == pytest.approx(first.brier_over_25 + 0.09)
    assert over["model_log_loss"] == pytest.approx(first.log_loss_over_25 + 0.18)
    assert over["brier_improvement"] is not None
    assert over["log_loss_improvement"] is not None
    one_x_two = summary["markets"]["1x2"]
    assert one_x_two["brier_improvement"] is not None
    assert one_x_two["log_loss_improvement"] is not None

    # Calibration quality is exposed as a match-weighted aggregate, while
    # tiny competition samples remain explicitly visible rather than being
    # mistaken for the global result.
    first = replace(
        first,
        evaluated=120,
        expected_calibration_error_1x2=0.30,
        calibrated_expected_calibration_error_1x2=0.25,
        classwise_ece_1x2=0.27,
        calibrated_classwise_ece_1x2=0.22,
        max_class_calibration_error_1x2=0.40,
        calibrated_max_class_calibration_error_1x2=0.35,
    )
    second = replace(
        first,
        competition_id="league-b",
        evaluated=360,
        expected_calibration_error_1x2=0.10,
        calibrated_expected_calibration_error_1x2=0.15,
        classwise_ece_1x2=0.12,
        calibrated_classwise_ece_1x2=0.18,
        max_class_calibration_error_1x2=0.20,
        calibrated_max_class_calibration_error_1x2=0.25,
    )
    calibration = weighted_backtest_summary([first, second])["calibration"]
    assert calibration["top_label_ece_raw"] == pytest.approx(0.15)
    assert calibration["top_label_ece_temperature_scaled"] == pytest.approx(0.175)
    assert calibration["classwise_ece_raw"] == pytest.approx(0.1575)
    assert calibration["classwise_ece_temperature_scaled"] == pytest.approx(0.19)
    assert calibration["max_class_error_raw"] == pytest.approx(0.25)
    assert calibration["max_class_error_temperature_scaled"] == pytest.approx(0.275)
    assert calibration["evaluated_matches"] == 480
    assert calibration["low_sample_competitions"] == []
    low_sample = weighted_backtest_summary([
        replace(first, evaluated=3)
    ])["calibration"]["low_sample_competitions"]
    assert low_sample == [{"competition_id": "league-a", "evaluated": 3}]



def test_1x2_calibration_reports_classwise_reliability_bins():
    report = rolling_backtest(
        _history(180), competition_id="league-a", min_training_matches=30
    )
    assert report.evaluated > 100
    assert report.classwise_ece_1x2 is not None
    assert report.calibrated_classwise_ece_1x2 is not None
    assert report.max_class_calibration_error_1x2 is not None
    assert report.calibrated_max_class_calibration_error_1x2 is not None
    for mode in ("raw", "temperature_scaled"):
        classes = report.reliability_bins_1x2[mode]
        assert set(classes) == {"home_win", "draw", "away_win"}
        for bins in classes.values():
            assert sum(item["count"] for item in bins) == report.evaluated
            assert all(
                0.0 <= item["mean_predicted_probability"] <= 1.0
                and 0.0 <= item["observed_frequency"] <= 1.0
                for item in bins
            )
    assert report.temperature_applied_predictions > 0


def test_binary_market_calibration_covers_totals_btts_and_handicaps():
    report = rolling_backtest(
        _history(190), competition_id="league-a", min_training_matches=30
    )
    expected_markets = {
        "over_2_5", "under_2_5", "btts_yes", "btts_no",
        "home_minus_1_5", "home_plus_1_5",
        "away_minus_1_5", "away_plus_1_5",
    }
    assert set(report.binary_market_calibration) == expected_markets
    for market, metrics in report.binary_market_calibration.items():
        assert 0.0 <= metrics["raw_ece"] <= 1.0
        assert 0.0 <= metrics["temperature_scaled_ece"] <= 1.0
        assert metrics["raw_brier"] >= 0
        assert metrics["raw_log_loss"] >= 0
        assert metrics["calibrated_brier"] >= 0
        assert metrics["calibrated_log_loss"] >= 0
        assert metrics["temperature_applied_predictions"] > 0
        for mode in ("raw", "temperature_scaled"):
            bins = metrics[mode]
            assert sum(item["count"] for item in bins) == report.evaluated
            assert all(
                0.0 <= item["mean_predicted_probability"] <= 1.0
                and 0.0 <= item["observed_frequency"] <= 1.0
                for item in bins
            )
    over = report.binary_market_calibration["over_2_5"]
    under = report.binary_market_calibration["under_2_5"]
    assert under["raw_brier"] == pytest.approx(over["raw_brier"])
    assert under["raw_log_loss"] == pytest.approx(over["raw_log_loss"])
    assert under["raw_ece"] == pytest.approx(over["raw_ece"])
    assert under["calibrated_brier"] == pytest.approx(over["calibrated_brier"])
    assert under["calibrated_log_loss"] == pytest.approx(over["calibrated_log_loss"])
    btts_yes = report.binary_market_calibration["btts_yes"]
    btts_no = report.binary_market_calibration["btts_no"]
    assert btts_no["raw_brier"] == pytest.approx(btts_yes["raw_brier"])
    assert btts_no["raw_log_loss"] == pytest.approx(btts_yes["raw_log_loss"])
    assert btts_no["raw_ece"] == pytest.approx(btts_yes["raw_ece"])
    home_minus = report.binary_market_calibration["home_minus_1_5"]
    away_plus = report.binary_market_calibration["away_plus_1_5"]
    assert away_plus["raw_brier"] == pytest.approx(home_minus["raw_brier"])
    assert away_plus["raw_log_loss"] == pytest.approx(home_minus["raw_log_loss"])


def test_binary_temperature_scaling_is_valid_and_symmetric():
    from ub200_intelligence.calibration import (
        binary_temperature_scale,
        fit_binary_temperature,
    )

    history = [(0.85, 0) for _ in range(70)] + [(0.85, 1) for _ in range(30)]
    temperature = fit_binary_temperature(history)
    assert temperature > 1.0
    scaled = binary_temperature_scale(0.85, temperature)
    assert 0.5 < scaled < 0.85
    assert binary_temperature_scale(0.15, temperature) == pytest.approx(1 - scaled)
