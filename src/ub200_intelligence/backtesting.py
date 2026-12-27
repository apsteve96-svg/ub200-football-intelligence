"""Leakage-safe rolling-origin backtest for the Dixon-Coles 1X2 and goals model.

Every prediction is generated strictly before its target kickoff. This evaluates
historical forecasting quality; it does not estimate bookmaker ROI without archived
pre-kickoff odds.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import timezone
from math import log
from typing import Iterable

from .advanced_features import AdvancedMatch, recent_team_profile
from .calibration import fit_binary_temperature as _fit_binary_temperature
from .calibration import fit_temperature as _fit_temperature
from .calibration import binary_temperature_scale as _binary_temperature_scale
from .calibration import temperature_scale as _temperature_scale
from .domain import Match
from .engine import FootballAnalysisEngine
from .features import HistoricalMatch


@dataclass(frozen=True, slots=True)
class BacktestReport:
    competition_id: str
    evaluated: int
    abstained: int
    accuracy_1x2: float | None
    brier_1x2: float | None
    log_loss_1x2: float | None
    brier_over_25: float | None
    log_loss_over_25: float | None
    brier_btts_yes: float | None
    log_loss_btts_yes: float | None
    brier_home_minus_1_5: float | None
    log_loss_home_minus_1_5: float | None
    brier_away_minus_1_5: float | None
    log_loss_away_minus_1_5: float | None
    baseline_brier_over_25: float | None
    baseline_log_loss_over_25: float | None
    over_25_log_loss_improvement_vs_baseline: float | None
    over_25_brier_improvement_vs_baseline: float | None
    baseline_brier_btts_yes: float | None
    baseline_log_loss_btts_yes: float | None
    btts_log_loss_improvement_vs_baseline: float | None
    btts_brier_improvement_vs_baseline: float | None
    baseline_brier_home_minus_1_5: float | None
    baseline_log_loss_home_minus_1_5: float | None
    home_minus_1_5_log_loss_improvement_vs_baseline: float | None
    home_minus_1_5_brier_improvement_vs_baseline: float | None
    baseline_brier_away_minus_1_5: float | None
    baseline_log_loss_away_minus_1_5: float | None
    away_minus_1_5_log_loss_improvement_vs_baseline: float | None
    away_minus_1_5_brier_improvement_vs_baseline: float | None
    mean_predicted_confidence: float | None
    baseline_accuracy_1x2: float | None
    baseline_brier_1x2: float | None
    baseline_log_loss_1x2: float | None
    log_loss_improvement_vs_baseline: float | None
    brier_improvement_vs_baseline: float | None
    base_model_brier_1x2: float | None
    base_model_log_loss_1x2: float | None
    advanced_log_loss_improvement: float | None
    advanced_brier_improvement: float | None
    advanced_coverage_predictions: int
    advanced_coverage_rate: float | None
    shots_coverage_predictions: int
    shots_on_target_coverage_predictions: int
    big_chances_coverage_predictions: int
    corners_coverage_predictions: int
    fouls_coverage_predictions: int
    cards_coverage_predictions: int
    expected_calibration_error_1x2: float | None
    calibrated_brier_1x2: float | None
    calibrated_log_loss_1x2: float | None
    calibrated_expected_calibration_error_1x2: float | None
    temperature_applied_predictions: int
    mean_calibration_temperature: float | None
    classwise_ece_1x2: float | None
    calibrated_classwise_ece_1x2: float | None
    max_class_calibration_error_1x2: float | None
    calibrated_max_class_calibration_error_1x2: float | None
    reliability_bins_1x2: dict[str, list[dict[str, float | int]]]
    binary_market_calibration: dict[str, dict[str, object]]

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def weighted_backtest_summary(reports: Iterable[BacktestReport]) -> dict[str, object]:
    """Return evaluated-match-weighted market metrics across league reports."""
    rows = [report for report in reports if report.evaluated > 0]
    total = sum(report.evaluated for report in rows)
    if not total:
        return {"evaluated": 0, "markets": {}}

    markets = {
        "1x2": {
            "model_brier": "brier_1x2",
            "model_log_loss": "log_loss_1x2",
            "baseline_brier": "baseline_brier_1x2",
            "baseline_log_loss": "baseline_log_loss_1x2",
            "brier_improvement": "brier_improvement_vs_baseline",
            "log_loss_improvement": "log_loss_improvement_vs_baseline",
        },
        "over_2_5": {
            "model_brier": "brier_over_25",
            "model_log_loss": "log_loss_over_25",
            "baseline_brier": "baseline_brier_over_25",
            "baseline_log_loss": "baseline_log_loss_over_25",
            "brier_improvement": "over_25_brier_improvement_vs_baseline",
            "log_loss_improvement": "over_25_log_loss_improvement_vs_baseline",
        },
        "btts_yes": {
            "model_brier": "brier_btts_yes",
            "model_log_loss": "log_loss_btts_yes",
            "baseline_brier": "baseline_brier_btts_yes",
            "baseline_log_loss": "baseline_log_loss_btts_yes",
            "brier_improvement": "btts_brier_improvement_vs_baseline",
            "log_loss_improvement": "btts_log_loss_improvement_vs_baseline",
        },
        "home_minus_1_5": {
            "model_brier": "brier_home_minus_1_5",
            "model_log_loss": "log_loss_home_minus_1_5",
            "baseline_brier": "baseline_brier_home_minus_1_5",
            "baseline_log_loss": "baseline_log_loss_home_minus_1_5",
            "brier_improvement": "home_minus_1_5_brier_improvement_vs_baseline",
            "log_loss_improvement": "home_minus_1_5_log_loss_improvement_vs_baseline",
        },
        "away_minus_1_5": {
            "model_brier": "brier_away_minus_1_5",
            "model_log_loss": "log_loss_away_minus_1_5",
            "baseline_brier": "baseline_brier_away_minus_1_5",
            "baseline_log_loss": "baseline_log_loss_away_minus_1_5",
            "brier_improvement": "away_minus_1_5_brier_improvement_vs_baseline",
            "log_loss_improvement": "away_minus_1_5_log_loss_improvement_vs_baseline",
        },
    }

    summary: dict[str, object] = {}
    for market, fields in markets.items():
        values: dict[str, float | None] = {}
        for output_name, field_name in fields.items():
            if field_name is None:
                values[output_name] = None
                continue
            available = [
                (float(getattr(report, field_name)), report.evaluated)
                for report in rows
                if getattr(report, field_name) is not None
            ]
            weight = sum(count for _, count in available)
            values[output_name] = (
                sum(value * count for value, count in available) / weight
                if weight else None
            )
        summary[market] = values
    calibration_markets = {}
    calibration_names = (
        "over_2_5", "under_2_5", "btts_yes", "btts_no",
        "home_minus_1_5", "home_plus_1_5",
        "away_minus_1_5", "away_plus_1_5",
    )
    calibration_fields = (
        "raw_brier", "raw_log_loss", "raw_ece",
        "calibrated_brier", "calibrated_log_loss", "temperature_scaled_ece",
    )
    for market_name in calibration_names:
        market_summary = {}
        for field in calibration_fields:
            available = [
                (
                    float(report.binary_market_calibration[market_name][field]),
                    report.evaluated,
                )
                for report in rows
                if market_name in report.binary_market_calibration
                and report.binary_market_calibration[market_name].get(field) is not None
            ]
            weight = sum(count for _, count in available)
            market_summary[field] = (
                sum(value * count for value, count in available) / weight
                if weight else None
            )
        calibration_markets[market_name] = market_summary

    # ECE values are calculated within each competition. Expose their
    # evaluated-match-weighted mean separately from tiny per-competition
    # reports, so a league with only a handful of fixtures is not mistaken
    # for the system-wide calibration result.
    calibration_fields = {
        "top_label_ece_raw": "expected_calibration_error_1x2",
        "top_label_ece_temperature_scaled": (
            "calibrated_expected_calibration_error_1x2"
        ),
        "classwise_ece_raw": "classwise_ece_1x2",
        "classwise_ece_temperature_scaled": "calibrated_classwise_ece_1x2",
        "max_class_error_raw": "max_class_calibration_error_1x2",
        "max_class_error_temperature_scaled": (
            "calibrated_max_class_calibration_error_1x2"
        ),
    }
    calibration_summary = {}
    for output_name, field_name in calibration_fields.items():
        available = [
            (float(getattr(report, field_name)), report.evaluated)
            for report in rows
            if getattr(report, field_name) is not None
        ]
        weight = sum(count for _, count in available)
        calibration_summary[output_name] = (
            sum(value * count for value, count in available) / weight
            if weight else None
        )
    calibration_summary["evaluated_matches"] = total
    calibration_summary["low_sample_competitions"] = [
        {
            "competition_id": report.competition_id,
            "evaluated": report.evaluated,
        }
        for report in rows if report.evaluated < 100
    ]
    return {
        "evaluated": total,
        "markets": summary,
        "binary_calibration": calibration_markets,
        "calibration": calibration_summary,
    }


def rolling_backtest(
    matches: Iterable[HistoricalMatch],
    *,
    competition_id: str,
    min_training_matches: int = 30,
    min_history: int = 10,
    min_venue_history: int = 5,
    advanced_matches: Iterable[AdvancedMatch] = (),
    target_season: str | None = None,
) -> BacktestReport:
    """Evaluate each finished match using only earlier finished matches."""
    if min_training_matches < 1:
        raise ValueError("min_training_matches must be positive")
    rows = sorted(
        (m for m in matches if m.competition_id == competition_id),
        key=lambda m: m.kickoff,
    )

    def season_label(kickoff) -> str:
        utc_kickoff = kickoff.astimezone(timezone.utc)
        year = utc_kickoff.year if utc_kickoff.month >= 8 else utc_kickoff.year - 1
        return f"{year}/{str(year + 1)[-2:]}"

    evaluated = abstained = correct = 0
    brier_1x2 = logloss_1x2 = brier_over = logloss_over = confidence = 0.0
    brier_btts = logloss_btts = 0.0
    brier_home_ah = logloss_home_ah = 0.0
    brier_away_ah = logloss_away_ah = 0.0
    baseline_brier_over = baseline_logloss_over = 0.0
    baseline_brier_btts = baseline_logloss_btts = 0.0
    baseline_brier_home_ah = baseline_logloss_home_ah = 0.0
    baseline_brier_away_ah = baseline_logloss_away_ah = 0.0
    baseline_brier = baseline_logloss = 0.0
    base_model_brier = base_model_logloss = 0.0
    advanced_coverage_predictions = 0
    shots_coverage_predictions = 0
    shots_on_target_coverage_predictions = 0
    big_chances_coverage_predictions = 0
    corners_coverage_predictions = 0
    fouls_coverage_predictions = 0
    cards_coverage_predictions = 0
    calibration_count = [0] * 10
    calibration_confidence = [0.0] * 10
    calibration_correct = [0] * 10
    calibrated_brier = calibrated_logloss = 0.0
    calibrated_calibration_count = [0] * 10
    calibrated_calibration_confidence = [0.0] * 10
    calibrated_calibration_correct = [0] * 10
    class_bin_count = [[0] * 10 for _ in range(3)]
    class_bin_probability = [[0.0] * 10 for _ in range(3)]
    class_bin_outcome = [[0] * 10 for _ in range(3)]
    calibrated_class_bin_count = [[0] * 10 for _ in range(3)]
    calibrated_class_bin_probability = [[0.0] * 10 for _ in range(3)]
    calibrated_class_bin_outcome = [[0] * 10 for _ in range(3)]
    binary_market_states = {
        name: {
            "history": [],
            "temperature": 1.0,
            "temperature_sum": 0.0,
            "temperature_applied": 0,
            "raw_brier": 0.0,
            "raw_log_loss": 0.0,
            "calibrated_brier": 0.0,
            "calibrated_log_loss": 0.0,
            "raw_bins": [[0, 0.0, 0.0] for _ in range(10)],
            "calibrated_bins": [[0, 0.0, 0.0] for _ in range(10)],
        }
        for name in (
            "over_2_5", "under_2_5", "btts_yes", "btts_no",
            "home_minus_1_5", "home_plus_1_5",
            "away_minus_1_5", "away_plus_1_5",
        )
    }
    calibration_history: list[tuple[tuple[float, float, float], int]] = []
    calibration_temperature = 1.0
    calibration_temperature_sum = 0.0
    temperature_applied_predictions = 0
    baseline_correct = 0
    engine = FootballAnalysisEngine(
        min_history=min_history, min_venue_history=min_venue_history
    )
    # Candidate path is enabled only for the paired walk-forward ablation.
    # The default engine remains the production baseline.
    candidate_engine = FootballAnalysisEngine(
        min_history=min_history, min_venue_history=min_venue_history,
        enable_experimental_xg=True,
    )
    train: list[HistoricalMatch] = []
    advanced_rows = sorted(advanced_matches, key=lambda item: item.kickoff)
    advanced_cursor = 0
    advanced_recent_by_team: dict[str, list[AdvancedMatch]] = {}
    cursor = 0
    for target in rows:
        while cursor < len(rows) and rows[cursor].kickoff < target.kickoff:
            train.append(rows[cursor])
            cursor += 1
        while (
            advanced_cursor < len(advanced_rows)
            and advanced_rows[advanced_cursor].kickoff < target.kickoff
        ):
            advanced_match = advanced_rows[advanced_cursor]
            for team_id in (advanced_match.home_team_id, advanced_match.away_team_id):
                team_rows = advanced_recent_by_team.setdefault(team_id, [])
                team_rows.append(advanced_match)
                if len(team_rows) > 10:
                    del team_rows[:-10]
            advanced_cursor += 1
        # In holdout mode, earlier seasons remain available to training, but
        # only the requested later season contributes to evaluation metrics.
        if target_season is not None and season_label(target.kickoff) != target_season:
            continue
        if len(train) < min_training_matches:
            abstained += 1
            continue
        advanced_for_fixture = {
            id(item): item
            for team_id in (target.home_team_id, target.away_team_id)
            for item in advanced_recent_by_team.get(team_id, [])
        }
        fixture_advanced_rows = list(advanced_for_fixture.values())
        league_home = sum(m.home_goals for m in train) / len(train)
        league_away = sum(m.away_goals for m in train) / len(train)
        fixture = Match(
            match_id=f"backtest:{competition_id}:{target.kickoff.isoformat()}:{target.home_team_id}:{target.away_team_id}",
            competition_id=competition_id,
            home_team_id=target.home_team_id,
            away_team_id=target.away_team_id,
            kickoff=target.kickoff,
            # Simulate the information available before kickoff. The actual
            # result remains in the target row and is used only for scoring.
            status="scheduled",
        )
        home_advanced_profile = recent_team_profile(
            fixture_advanced_rows, team_id=fixture.home_team_id, before=fixture.kickoff,
            limit=10,
        )
        away_advanced_profile = recent_team_profile(
            fixture_advanced_rows, team_id=fixture.away_team_id, before=fixture.kickoff,
            limit=10,
        )
        has_advanced_xg_coverage = (
            home_advanced_profile.xg_coverage >= 5
            and away_advanced_profile.xg_coverage >= 5
        )
        base_result = engine.analyze(
            fixture, train,
            league_home_goals=league_home,
            league_away_goals=league_away,
        )
        result = candidate_engine.analyze(
            fixture, train,
            league_home_goals=league_home,
            league_away_goals=league_away,
            advanced_matches=fixture_advanced_rows,
        )
        if (
            not base_result.ready or base_result.probabilities is None
            or not result.ready or result.probabilities is None
        ):
            abstained += 1
            continue
        base_p = base_result.probabilities
        base_probs = (base_p.home_win, base_p.draw, base_p.away_win)
        p = result.probabilities
        probs = (p.home_win, p.draw, p.away_win)
        actual_index = 0 if target.home_goals > target.away_goals else 1 if target.home_goals == target.away_goals else 2
        actual = tuple(1.0 if i == actual_index else 0.0 for i in range(3))
        # Fit only on earlier predictions, refresh every 25 evaluated fixtures,
        # and retain a bounded recent window to limit calibration drift.
        if len(calibration_history) >= 100 and evaluated % 25 == 0:
            calibration_temperature = _fit_temperature(calibration_history)
        if len(calibration_history) >= 100:
            temperature_applied_predictions += 1
        calibrated_probs = _temperature_scale(probs, calibration_temperature)
        calibration_temperature_sum += calibration_temperature
        calibrated_brier += sum(
            (prob - outcome) ** 2 for prob, outcome in zip(calibrated_probs, actual)
        )
        calibrated_logloss -= log(max(1e-15, calibrated_probs[actual_index]))
        calibrated_predicted_index = max(range(3), key=lambda i: calibrated_probs[i])
        calibrated_prediction_correct = int(calibrated_predicted_index == actual_index)
        calibrated_confidence_bin = min(
            9, int(calibrated_probs[calibrated_predicted_index] * 10)
        )
        calibrated_calibration_count[calibrated_confidence_bin] += 1
        calibrated_calibration_confidence[calibrated_confidence_bin] += (
            calibrated_probs[calibrated_predicted_index]
        )
        calibrated_calibration_correct[calibrated_confidence_bin] += (
            calibrated_prediction_correct
        )
        brier_1x2 += sum((prob - outcome) ** 2 for prob, outcome in zip(probs, actual))
        base_model_brier += sum(
            (prob - outcome) ** 2 for prob, outcome in zip(base_probs, actual)
        )
        base_model_logloss -= log(max(1e-15, base_probs[actual_index]))
        # Laplace-smoothed league outcome frequencies form a simple, honest baseline.
        counts = [
            sum(m.home_goals > m.away_goals for m in train),
            sum(m.home_goals == m.away_goals for m in train),
            sum(m.home_goals < m.away_goals for m in train),
        ]
        baseline_total = sum(counts) + 3
        baseline_probs = tuple((count + 1) / baseline_total for count in counts)
        baseline_brier += sum((prob - outcome) ** 2 for prob, outcome in zip(baseline_probs, actual))
        baseline_logloss -= log(max(1e-15, baseline_probs[actual_index]))
        baseline_correct += int(max(range(3), key=lambda i: baseline_probs[i]) == actual_index)
        logloss_1x2 -= log(max(1e-15, probs[actual_index]))
        predicted_index = max(range(3), key=lambda i: probs[i])
        prediction_correct = int(predicted_index == actual_index)
        correct += prediction_correct
        confidence += probs[predicted_index]
        # Top-label expected calibration error: compare confidence with
        # observed accuracy in fixed 10-point bins on genuinely evaluated rows.
        confidence_bin = min(9, int(probs[predicted_index] * 10))
        calibration_count[confidence_bin] += 1
        calibration_confidence[confidence_bin] += probs[predicted_index]
        calibration_correct[confidence_bin] += prediction_correct
        for class_index in range(3):
            raw_bin = min(9, int(probs[class_index] * 10))
            class_bin_count[class_index][raw_bin] += 1
            class_bin_probability[class_index][raw_bin] += probs[class_index]
            class_bin_outcome[class_index][raw_bin] += actual[class_index]
            calibrated_bin = min(9, int(calibrated_probs[class_index] * 10))
            calibrated_class_bin_count[class_index][calibrated_bin] += 1
            calibrated_class_bin_probability[class_index][calibrated_bin] += (
                calibrated_probs[class_index]
            )
            calibrated_class_bin_outcome[class_index][calibrated_bin] += (
                actual[class_index]
            )

        matrix = engine.poisson.score_matrix(
            result.expected_goals_home, result.expected_goals_away
        )
        over_probability = sum(
            probability
            for home, row in enumerate(matrix)
            for away, probability in enumerate(row)
            if home + away >= 3
        )
        over_actual = float(target.home_goals + target.away_goals >= 3)
        btts_actual = float(target.home_goals > 0 and target.away_goals > 0)
        home_minus_1_5_actual = float(target.home_goals - target.away_goals >= 2)
        away_minus_1_5_actual = float(target.away_goals - target.home_goals >= 2)

        # Market baselines use only completed matches in the training prefix.
        # Laplace smoothing prevents zero/one probabilities and infinite loss.
        baseline_total = len(train) + 2
        prior_over = (sum(m.home_goals + m.away_goals >= 3 for m in train) + 1) / baseline_total
        prior_btts = (
            sum(m.home_goals > 0 and m.away_goals > 0 for m in train) + 1
        ) / baseline_total
        prior_home_ah = (
            sum(m.home_goals - m.away_goals >= 2 for m in train) + 1
        ) / baseline_total
        prior_away_ah = (
            sum(m.away_goals - m.home_goals >= 2 for m in train) + 1
        ) / baseline_total

        baseline_brier_over += (prior_over - over_actual) ** 2
        baseline_logloss_over -= log(max(
            1e-15, prior_over if over_actual else 1.0 - prior_over,
        ))
        baseline_brier_btts += (prior_btts - btts_actual) ** 2
        baseline_logloss_btts -= log(max(
            1e-15, prior_btts if btts_actual else 1.0 - prior_btts,
        ))
        baseline_brier_home_ah += (prior_home_ah - home_minus_1_5_actual) ** 2
        baseline_logloss_home_ah -= log(max(
            1e-15, prior_home_ah if home_minus_1_5_actual else 1.0 - prior_home_ah,
        ))
        baseline_brier_away_ah += (prior_away_ah - away_minus_1_5_actual) ** 2
        baseline_logloss_away_ah -= log(max(
            1e-15, prior_away_ah if away_minus_1_5_actual else 1.0 - prior_away_ah,
        ))

        brier_over += (over_probability - over_actual) ** 2
        logloss_over -= log(max(
            1e-15,
            over_probability if over_actual else 1.0 - over_probability,
        ))

        # Additional binary markets are evaluated on the same strictly
        # pre-kickoff score matrix and the same fixture cohort.
        btts_probability = sum(
            probability
            for home, row in enumerate(matrix)
            for away, probability in enumerate(row)
            if home > 0 and away > 0
        )
        brier_btts += (btts_probability - btts_actual) ** 2
        logloss_btts -= log(max(
            1e-15,
            btts_probability if btts_actual else 1.0 - btts_probability,
        ))

        home_minus_1_5_probability = sum(
            probability
            for home, row in enumerate(matrix)
            for away, probability in enumerate(row)
            if home - 1.5 > away
        )
        brier_home_ah += (home_minus_1_5_probability - home_minus_1_5_actual) ** 2
        logloss_home_ah -= log(max(
            1e-15,
            home_minus_1_5_probability
            if home_minus_1_5_actual else 1.0 - home_minus_1_5_probability,
        ))

        away_minus_1_5_probability = sum(
            probability
            for home, row in enumerate(matrix)
            for away, probability in enumerate(row)
            if away - 1.5 > home
        )
        brier_away_ah += (away_minus_1_5_probability - away_minus_1_5_actual) ** 2
        logloss_away_ah -= log(max(
            1e-15,
            away_minus_1_5_probability
            if away_minus_1_5_actual else 1.0 - away_minus_1_5_probability,
        ))
        binary_market_predictions = {
            "over_2_5": (over_probability, int(over_actual)),
            "under_2_5": (1.0 - over_probability, int(not over_actual)),
            "btts_yes": (btts_probability, int(btts_actual)),
            "btts_no": (1.0 - btts_probability, int(not btts_actual)),
            "home_minus_1_5": (
                home_minus_1_5_probability, int(home_minus_1_5_actual)
            ),
            "home_plus_1_5": (
                1.0 - away_minus_1_5_probability,
                int(not away_minus_1_5_actual),
            ),
            "away_minus_1_5": (
                away_minus_1_5_probability, int(away_minus_1_5_actual)
            ),
            "away_plus_1_5": (
                1.0 - home_minus_1_5_probability,
                int(not home_minus_1_5_actual),
            ),
        }
        for market_name, (market_probability, market_actual) in (
            binary_market_predictions.items()
        ):
            state = binary_market_states[market_name]
            history = state["history"]
            if len(history) >= 100 and len(history) % 25 == 0:
                state["temperature"] = _fit_binary_temperature(history)
            if len(history) >= 100:
                state["temperature_applied"] += 1
            temperature = state["temperature"]
            calibrated_probability = _binary_temperature_scale(
                market_probability, temperature
            )
            state["temperature_sum"] += temperature
            state["raw_brier"] += (market_probability - market_actual) ** 2
            state["raw_log_loss"] -= log(max(
                1e-15,
                market_probability if market_actual else 1.0 - market_probability,
            ))
            state["calibrated_brier"] += (
                calibrated_probability - market_actual
            ) ** 2
            state["calibrated_log_loss"] -= log(max(
                1e-15,
                calibrated_probability if market_actual else 1.0 - calibrated_probability,
            ))
            for bins_name, probability in (
                ("raw_bins", market_probability),
                ("calibrated_bins", calibrated_probability),
            ):
                bin_index = min(9, int(probability * 10))
                bucket = state[bins_name][bin_index]
                bucket[0] += 1
                bucket[1] += probability
                bucket[2] += market_actual
            history.append((market_probability, market_actual))
            if len(history) > 250:
                del history[:-250]

        evaluated += 1
        calibration_history.append((probs, actual_index))
        if len(calibration_history) > 250:
            del calibration_history[:-250]
        if has_advanced_xg_coverage:
            advanced_coverage_predictions += 1
        coverage_pairs = (
            (home_advanced_profile.shots_coverage, away_advanced_profile.shots_coverage),
            (home_advanced_profile.shots_on_target_coverage,
             away_advanced_profile.shots_on_target_coverage),
            (home_advanced_profile.big_chances_coverage,
             away_advanced_profile.big_chances_coverage),
            (home_advanced_profile.corners_coverage, away_advanced_profile.corners_coverage),
            (home_advanced_profile.fouls_coverage, away_advanced_profile.fouls_coverage),
            (home_advanced_profile.yellow_cards_coverage,
             away_advanced_profile.yellow_cards_coverage),
        )
        if coverage_pairs[0][0] >= 5 and coverage_pairs[0][1] >= 5:
            shots_coverage_predictions += 1
        if coverage_pairs[1][0] >= 5 and coverage_pairs[1][1] >= 5:
            shots_on_target_coverage_predictions += 1
        if coverage_pairs[2][0] >= 5 and coverage_pairs[2][1] >= 5:
            big_chances_coverage_predictions += 1
        if coverage_pairs[3][0] >= 5 and coverage_pairs[3][1] >= 5:
            corners_coverage_predictions += 1
        if coverage_pairs[4][0] >= 5 and coverage_pairs[4][1] >= 5:
            fouls_coverage_predictions += 1
        if coverage_pairs[5][0] >= 5 and coverage_pairs[5][1] >= 5:
            cards_coverage_predictions += 1

    if not evaluated:
        return BacktestReport(
            competition_id=competition_id,
            evaluated=0,
            abstained=abstained,
            accuracy_1x2=None,
            brier_1x2=None,
            log_loss_1x2=None,
            brier_over_25=None,
            log_loss_over_25=None,
            brier_btts_yes=None,
            log_loss_btts_yes=None,
            brier_home_minus_1_5=None,
            log_loss_home_minus_1_5=None,
            brier_away_minus_1_5=None,
            log_loss_away_minus_1_5=None,
            baseline_brier_over_25=None,
            baseline_log_loss_over_25=None,
            over_25_log_loss_improvement_vs_baseline=None,
            over_25_brier_improvement_vs_baseline=None,
            baseline_brier_btts_yes=None,
            baseline_log_loss_btts_yes=None,
            btts_log_loss_improvement_vs_baseline=None,
            btts_brier_improvement_vs_baseline=None,
            baseline_brier_home_minus_1_5=None,
            baseline_log_loss_home_minus_1_5=None,
            home_minus_1_5_log_loss_improvement_vs_baseline=None,
            home_minus_1_5_brier_improvement_vs_baseline=None,
            baseline_brier_away_minus_1_5=None,
            baseline_log_loss_away_minus_1_5=None,
            away_minus_1_5_log_loss_improvement_vs_baseline=None,
            away_minus_1_5_brier_improvement_vs_baseline=None,
            mean_predicted_confidence=None,
            baseline_accuracy_1x2=None,
            baseline_brier_1x2=None,
            baseline_log_loss_1x2=None,
            log_loss_improvement_vs_baseline=None,
            brier_improvement_vs_baseline=None,
            base_model_brier_1x2=None,
            base_model_log_loss_1x2=None,
            advanced_log_loss_improvement=None,
            advanced_brier_improvement=None,
            advanced_coverage_predictions=0,
            advanced_coverage_rate=None,
            shots_coverage_predictions=0,
            shots_on_target_coverage_predictions=0,
            big_chances_coverage_predictions=0,
            corners_coverage_predictions=0,
            fouls_coverage_predictions=0,
            cards_coverage_predictions=0,
            expected_calibration_error_1x2=None,
            calibrated_brier_1x2=None,
            calibrated_log_loss_1x2=None,
            calibrated_expected_calibration_error_1x2=None,
            temperature_applied_predictions=0,
            mean_calibration_temperature=None,
            classwise_ece_1x2=None,
            calibrated_classwise_ece_1x2=None,
            max_class_calibration_error_1x2=None,
            calibrated_max_class_calibration_error_1x2=None,
            reliability_bins_1x2={"raw": [], "temperature_scaled": []},
            binary_market_calibration={},
        )
    if advanced_coverage_predictions > evaluated:
        raise AssertionError("advanced coverage cannot exceed evaluated predictions")
    ece = sum(
        (calibration_count[index] / evaluated)
        * abs(
            calibration_confidence[index] / calibration_count[index]
            - calibration_correct[index] / calibration_count[index]
        )
        for index in range(10) if calibration_count[index]
    )
    calibrated_ece = sum(
        (calibrated_calibration_count[index] / evaluated)
        * abs(
            calibrated_calibration_confidence[index]
            / calibrated_calibration_count[index]
            - calibrated_calibration_correct[index]
            / calibrated_calibration_count[index]
        )
        for index in range(10) if calibrated_calibration_count[index]
    )
    def class_calibration(counts, probability_sums, outcome_sums):
        class_errors = []
        reliability = {}
        labels = ("home_win", "draw", "away_win")
        for class_index, label in enumerate(labels):
            bins = []
            error = 0.0
            for bin_index, count in enumerate(counts[class_index]):
                if not count:
                    continue
                mean_probability = probability_sums[class_index][bin_index] / count
                observed_frequency = outcome_sums[class_index][bin_index] / count
                error += (count / evaluated) * abs(
                    mean_probability - observed_frequency
                )
                bins.append({
                    "lower": bin_index / 10,
                    "upper": (bin_index + 1) / 10,
                    "count": count,
                    "mean_predicted_probability": mean_probability,
                    "observed_frequency": observed_frequency,
                })
            class_errors.append(error)
            reliability[label] = bins
        return class_errors, reliability

    raw_class_errors, raw_reliability = class_calibration(
        class_bin_count, class_bin_probability, class_bin_outcome
    )
    calibrated_class_errors, calibrated_reliability = class_calibration(
        calibrated_class_bin_count,
        calibrated_class_bin_probability,
        calibrated_class_bin_outcome,
    )
    binary_market_calibration = {}
    for market_name, state in binary_market_states.items():
        market_output = {}
        for output_name, bins_name in (
            ("raw", "raw_bins"),
            ("temperature_scaled", "calibrated_bins"),
        ):
            bins = []
            ece_value = 0.0
            for bin_index, (count, probability_sum, outcome_sum) in enumerate(
                state[bins_name]
            ):
                if not count:
                    continue
                mean_probability = probability_sum / count
                observed_frequency = outcome_sum / count
                ece_value += (count / evaluated) * abs(
                    mean_probability - observed_frequency
                )
                bins.append({
                    "lower": bin_index / 10,
                    "upper": (bin_index + 1) / 10,
                    "count": count,
                    "mean_predicted_probability": mean_probability,
                    "observed_frequency": observed_frequency,
                })
            market_output[output_name] = bins
            market_output[f"{output_name}_ece"] = ece_value
        market_output.update({
            "raw_brier": state["raw_brier"] / evaluated,
            "raw_log_loss": state["raw_log_loss"] / evaluated,
            "calibrated_brier": state["calibrated_brier"] / evaluated,
            "calibrated_log_loss": state["calibrated_log_loss"] / evaluated,
            "temperature_applied_predictions": state["temperature_applied"],
            "mean_temperature": state["temperature_sum"] / evaluated,
        })
        binary_market_calibration[market_name] = market_output
    return BacktestReport(
        competition_id=competition_id,
        evaluated=evaluated,
        abstained=abstained,
        accuracy_1x2=correct / evaluated,
        brier_1x2=brier_1x2 / evaluated,
        log_loss_1x2=logloss_1x2 / evaluated,
        brier_over_25=brier_over / evaluated,
        log_loss_over_25=logloss_over / evaluated,
        brier_btts_yes=brier_btts / evaluated,
        log_loss_btts_yes=logloss_btts / evaluated,
        brier_home_minus_1_5=brier_home_ah / evaluated,
        log_loss_home_minus_1_5=logloss_home_ah / evaluated,
        brier_away_minus_1_5=brier_away_ah / evaluated,
        log_loss_away_minus_1_5=logloss_away_ah / evaluated,
        baseline_brier_over_25=baseline_brier_over / evaluated,
        baseline_log_loss_over_25=baseline_logloss_over / evaluated,
        over_25_log_loss_improvement_vs_baseline=(
            baseline_logloss_over - logloss_over
        ) / evaluated,
        over_25_brier_improvement_vs_baseline=(
            baseline_brier_over - brier_over
        ) / evaluated,
        baseline_brier_btts_yes=baseline_brier_btts / evaluated,
        baseline_log_loss_btts_yes=baseline_logloss_btts / evaluated,
        btts_log_loss_improvement_vs_baseline=(
            baseline_logloss_btts - logloss_btts
        ) / evaluated,
        btts_brier_improvement_vs_baseline=(
            baseline_brier_btts - brier_btts
        ) / evaluated,
        baseline_brier_home_minus_1_5=baseline_brier_home_ah / evaluated,
        baseline_log_loss_home_minus_1_5=baseline_logloss_home_ah / evaluated,
        home_minus_1_5_log_loss_improvement_vs_baseline=(
            baseline_logloss_home_ah - logloss_home_ah
        ) / evaluated,
        home_minus_1_5_brier_improvement_vs_baseline=(
            baseline_brier_home_ah - brier_home_ah
        ) / evaluated,
        baseline_brier_away_minus_1_5=baseline_brier_away_ah / evaluated,
        baseline_log_loss_away_minus_1_5=baseline_logloss_away_ah / evaluated,
        away_minus_1_5_log_loss_improvement_vs_baseline=(
            baseline_logloss_away_ah - logloss_away_ah
        ) / evaluated,
        away_minus_1_5_brier_improvement_vs_baseline=(
            baseline_brier_away_ah - brier_away_ah
        ) / evaluated,
        mean_predicted_confidence=confidence / evaluated,
        baseline_accuracy_1x2=baseline_correct / evaluated,
        baseline_brier_1x2=baseline_brier / evaluated,
        baseline_log_loss_1x2=baseline_logloss / evaluated,
        log_loss_improvement_vs_baseline=(baseline_logloss - logloss_1x2) / evaluated,
        brier_improvement_vs_baseline=(baseline_brier - brier_1x2) / evaluated,
        base_model_brier_1x2=base_model_brier / evaluated,
        base_model_log_loss_1x2=base_model_logloss / evaluated,
        advanced_log_loss_improvement=(base_model_logloss - logloss_1x2) / evaluated,
        advanced_brier_improvement=(base_model_brier - brier_1x2) / evaluated,
        advanced_coverage_predictions=advanced_coverage_predictions,
        advanced_coverage_rate=advanced_coverage_predictions / evaluated,
        shots_coverage_predictions=shots_coverage_predictions,
        shots_on_target_coverage_predictions=shots_on_target_coverage_predictions,
        big_chances_coverage_predictions=big_chances_coverage_predictions,
        corners_coverage_predictions=corners_coverage_predictions,
        fouls_coverage_predictions=fouls_coverage_predictions,
        cards_coverage_predictions=cards_coverage_predictions,
        expected_calibration_error_1x2=ece,
        calibrated_brier_1x2=calibrated_brier / evaluated,
        calibrated_log_loss_1x2=calibrated_logloss / evaluated,
        calibrated_expected_calibration_error_1x2=calibrated_ece,
        temperature_applied_predictions=temperature_applied_predictions,
        mean_calibration_temperature=calibration_temperature_sum / evaluated,
        classwise_ece_1x2=sum(raw_class_errors) / 3,
        calibrated_classwise_ece_1x2=sum(calibrated_class_errors) / 3,
        max_class_calibration_error_1x2=max(raw_class_errors),
        calibrated_max_class_calibration_error_1x2=max(calibrated_class_errors),
        reliability_bins_1x2={
            "raw": raw_reliability,
            "temperature_scaled": calibrated_reliability,
        },
        binary_market_calibration=binary_market_calibration,
    )
