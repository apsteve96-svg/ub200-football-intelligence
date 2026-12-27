from datetime import datetime, timedelta, timezone

from ub200_intelligence.advanced_features import AdvancedMatch
from ub200_intelligence.challenger import fit_multifactor_challenger


def _rows(count=160):
    start = datetime(2024, 1, 1, tzinfo=timezone.utc)
    teams = [f"team-{index}" for index in range(10)]
    rows = []
    for index in range(count):
        home = teams[index % len(teams)]
        away = teams[(index * 3 + 1) % len(teams)]
        if home == away:
            away = teams[(index * 3 + 2) % len(teams)]
        rows.append(AdvancedMatch(
            kickoff=start + timedelta(days=index),
            home_team_id=home,
            away_team_id=away,
            home_goals=(index * 7 + index // 3) % 4,
            away_goals=(index * 5 + index // 7) % 3,
            competition_id="league-a",
            home_xg=1.0 + (index % 5) * 0.2,
            away_xg=0.7 + (index % 4) * 0.2,
            home_shots=10 + index % 8,
            away_shots=7 + index % 6,
            home_shots_on_target=3 + index % 4,
            away_shots_on_target=2 + index % 3,
            home_big_chances=1 + index % 3,
            away_big_chances=index % 2,
            home_corners=4 + index % 5,
            away_corners=3 + index % 4,
            home_fouls=10 + index % 5,
            away_fouls=8 + index % 6,
            home_yellow_cards=index % 3,
            away_yellow_cards=(index + 1) % 3,
            home_dangerous_attacks=30 + index % 20,
            away_dangerous_attacks=25 + index % 18,
        ))
    return rows


def test_challenger_fits_only_prior_rows_and_returns_bounded_rates():
    rows = _rows()
    cutoff = rows[-1].kickoff + timedelta(days=1)
    result = fit_multifactor_challenger(
        rows, home_team_id="team-0", away_team_id="team-1",
        before=cutoff, competition_id="league-a",
    )
    assert result is not None
    assert result.training_rows >= 30
    assert 0.15 <= result.expected_goals_home <= 4.5
    assert 0.15 <= result.expected_goals_away <= 4.5


def test_challenger_excludes_other_competitions_and_future_rows():
    rows = _rows()
    cutoff = rows[-1].kickoff
    other_league = [
        AdvancedMatch(
            kickoff=row.kickoff, home_team_id=row.home_team_id,
            away_team_id=row.away_team_id, home_goals=9, away_goals=0,
            competition_id="other-league",
            home_xg=9.0, away_xg=0.1, home_shots=30, away_shots=1,
            home_shots_on_target=20, away_shots_on_target=0,
            home_big_chances=10, away_big_chances=0,
            home_corners=20, away_corners=0,
        )
        for row in rows
    ]
    baseline = fit_multifactor_challenger(
        rows, home_team_id="team-0", away_team_id="team-1",
        before=cutoff, competition_id="league-a",
    )
    mixed = fit_multifactor_challenger(
        rows + other_league, home_team_id="team-0", away_team_id="team-1",
        before=cutoff, competition_id="league-a",
    )
    future = AdvancedMatch(
        kickoff=cutoff + timedelta(days=30), home_team_id="team-0",
        away_team_id="team-1", home_goals=12, away_goals=0,
        competition_id="league-a", home_xg=12.0, away_xg=0.0,
        home_shots=40, away_shots=0, home_shots_on_target=30,
        away_shots_on_target=0, home_big_chances=12, away_big_chances=0,
        home_corners=25, away_corners=0,
    )
    future_injected = fit_multifactor_challenger(
        rows + [future], home_team_id="team-0", away_team_id="team-1",
        before=cutoff, competition_id="league-a",
    )
    assert baseline == mixed == future_injected


def test_challenger_accepts_isolated_11footy_competition_namespace():
    rows = _rows()
    namespaced = [
        AdvancedMatch(
            kickoff=row.kickoff, home_team_id=row.home_team_id,
            away_team_id=row.away_team_id, home_goals=row.home_goals,
            away_goals=row.away_goals, competition_id="11footy:league-a",
            home_xg=row.home_xg, away_xg=row.away_xg,
            home_shots=row.home_shots, away_shots=row.away_shots,
            home_shots_on_target=row.home_shots_on_target,
            away_shots_on_target=row.away_shots_on_target,
            home_big_chances=row.home_big_chances,
            away_big_chances=row.away_big_chances,
            home_corners=row.home_corners, away_corners=row.away_corners,
        )
        for row in rows
    ]
    cutoff = rows[-1].kickoff + timedelta(days=1)
    result = fit_multifactor_challenger(
        namespaced, home_team_id="team-0", away_team_id="team-1",
        before=cutoff, competition_id="league-a",
    )
    assert result is not None
    assert result.training_rows >= 30


def test_challenger_abstains_when_advanced_features_are_missing():
    rows = _rows()
    incomplete = [
        AdvancedMatch(
            kickoff=row.kickoff, home_team_id=row.home_team_id,
            away_team_id=row.away_team_id, home_goals=row.home_goals,
            away_goals=row.away_goals, competition_id=row.competition_id,
        )
        for row in rows
    ]
    result = fit_multifactor_challenger(
        incomplete, home_team_id="team-0", away_team_id="team-1",
        before=rows[-1].kickoff + timedelta(days=1), competition_id="league-a",
    )
    assert result is None

def test_rolling_challenger_backtest_compares_same_fixture_cohort():
    from ub200_intelligence.challenger_backtest import rolling_goal_rate_backtest
    from ub200_intelligence.features import HistoricalMatch

    advanced = _rows()
    historical = [
        HistoricalMatch(
            kickoff=row.kickoff,
            home_team_id=row.home_team_id,
            away_team_id=row.away_team_id,
            home_goals=row.home_goals,
            away_goals=row.away_goals,
            competition_id="league-a",
        )
        for row in advanced
    ]
    report = rolling_goal_rate_backtest(
        historical, advanced, competition_id="league-a",
    )
    assert report.challenger_predictions > 0
    assert report.compared_fixtures > 0
    assert report.compared_fixtures <= report.challenger_predictions
    assert report.baseline_mae is not None
    assert report.challenger_mae is not None
    assert report.baseline_poisson_nll is not None
    assert report.challenger_poisson_nll is not None


def test_rolling_challenger_backtest_accepts_11footy_namespace():
    from ub200_intelligence.challenger_backtest import rolling_goal_rate_backtest
    from ub200_intelligence.features import HistoricalMatch

    advanced = [
        AdvancedMatch(
            kickoff=row.kickoff,
            home_team_id=row.home_team_id,
            away_team_id=row.away_team_id,
            home_goals=row.home_goals,
            away_goals=row.away_goals,
            competition_id="11footy:league-a",
            home_xg=row.home_xg,
            away_xg=row.away_xg,
            home_shots=row.home_shots,
            away_shots=row.away_shots,
            home_shots_on_target=row.home_shots_on_target,
            away_shots_on_target=row.away_shots_on_target,
            home_big_chances=row.home_big_chances,
            away_big_chances=row.away_big_chances,
            home_corners=row.home_corners,
            away_corners=row.away_corners,
        )
        for row in _rows()
    ]
    historical = [
        HistoricalMatch(
            kickoff=row.kickoff,
            home_team_id=row.home_team_id,
            away_team_id=row.away_team_id,
            home_goals=row.home_goals,
            away_goals=row.away_goals,
            competition_id="league-a",
        )
        for row in advanced
    ]
    report = rolling_goal_rate_backtest(
        historical, advanced, competition_id="league-a",
    )
    assert report.challenger_predictions > 0
    assert report.compared_fixtures > 0


def _same_kickoff_leakage_fixture_set():
    from dataclasses import replace

    rows = _rows()
    first = rows[100]
    sibling = AdvancedMatch(
        kickoff=first.kickoff,
        home_team_id=first.away_team_id,
        away_team_id=first.home_team_id,
        home_goals=2,
        away_goals=1,
        competition_id="league-a",
        home_xg=1.4,
        away_xg=0.9,
        home_shots=14,
        away_shots=9,
        home_shots_on_target=5,
        away_shots_on_target=3,
        home_big_chances=2,
        away_big_chances=1,
        home_corners=6,
        away_corners=4,
    )
    target = AdvancedMatch(
        kickoff=first.kickoff + timedelta(minutes=1),
        home_team_id="team-8",
        away_team_id="team-9",
        home_goals=1,
        away_goals=0,
        competition_id="league-a",
        home_xg=1.2,
        away_xg=0.8,
        home_shots=12,
        away_shots=8,
        home_shots_on_target=4,
        away_shots_on_target=3,
        home_big_chances=2,
        away_big_chances=1,
        home_corners=5,
        away_corners=3,
    )
    changed_first = replace(
        first,
        home_xg=8.0,
        away_xg=0.1,
        home_shots=40,
        away_shots=1,
        home_shots_on_target=30,
        away_shots_on_target=0,
        home_big_chances=12,
        away_big_chances=0,
        home_corners=25,
        away_corners=0,
    )
    changed_rows = list(rows)
    changed_rows[100] = changed_first
    return rows + [sibling, target], changed_rows + [sibling, target], target


def test_single_fit_training_features_exclude_same_kickoff_sibling():
    baseline_rows, changed_rows, target = _same_kickoff_leakage_fixture_set()
    baseline = fit_multifactor_challenger(
        baseline_rows,
        home_team_id=target.home_team_id,
        away_team_id=target.away_team_id,
        before=target.kickoff,
        competition_id="league-a",
    )
    changed = fit_multifactor_challenger(
        changed_rows,
        home_team_id=target.home_team_id,
        away_team_id=target.away_team_id,
        before=target.kickoff,
        competition_id="league-a",
    )
    assert baseline is not None
    assert baseline == changed


def test_rolling_training_features_exclude_same_kickoff_sibling():
    from ub200_intelligence.challenger import rolling_challenger_predictions

    baseline_rows, changed_rows, target = _same_kickoff_leakage_fixture_set()
    baseline = rolling_challenger_predictions(
        baseline_rows, competition_id="league-a",
    )
    changed = rolling_challenger_predictions(
        changed_rows, competition_id="league-a",
    )
    key = (target.kickoff, target.home_team_id, target.away_team_id)
    baseline_prediction = next(
        row.prediction for row in baseline
        if (row.match.kickoff, row.match.home_team_id, row.match.away_team_id) == key
    )
    changed_prediction = next(
        row.prediction for row in changed
        if (row.match.kickoff, row.match.home_team_id, row.match.away_team_id) == key
    )
    assert baseline_prediction == changed_prediction


def test_backtest_excludes_advanced_rows_with_conflicting_scorelines():
    from dataclasses import replace

    from ub200_intelligence.challenger_backtest import rolling_goal_rate_backtest
    from ub200_intelligence.features import HistoricalMatch

    advanced = _rows()
    historical = [
        HistoricalMatch(
            kickoff=row.kickoff,
            home_team_id=row.home_team_id,
            away_team_id=row.away_team_id,
            home_goals=row.home_goals,
            away_goals=row.away_goals,
            competition_id="league-a",
        )
        for row in advanced
    ]
    index = 100
    conflicting = list(advanced)
    conflicting[index] = replace(
        advanced[index],
        home_goals=advanced[index].home_goals + 1,
    )

    clean_report = rolling_goal_rate_backtest(
        historical, advanced, competition_id="league-a",
    )
    guarded_report = rolling_goal_rate_backtest(
        historical, conflicting, competition_id="league-a",
    )

    assert clean_report.advanced_score_mismatches == 0
    assert guarded_report.advanced_score_mismatches == 1
    assert guarded_report.challenger_predictions < clean_report.challenger_predictions



def test_backtest_excludes_duplicate_fixture_identities():
    from ub200_intelligence.challenger_backtest import rolling_goal_rate_backtest
    from ub200_intelligence.features import HistoricalMatch

    advanced = _rows()
    historical = [
        HistoricalMatch(
            kickoff=row.kickoff,
            home_team_id=row.home_team_id,
            away_team_id=row.away_team_id,
            home_goals=row.home_goals,
            away_goals=row.away_goals,
            competition_id="league-a",
        )
        for row in advanced
    ]
    clean = rolling_goal_rate_backtest(
        historical, advanced, competition_id="league-a",
    )
    duplicated_baseline = rolling_goal_rate_backtest(
        historical + [historical[100]], advanced, competition_id="league-a",
    )
    duplicated_advanced = rolling_goal_rate_backtest(
        historical, advanced + [advanced[100]], competition_id="league-a",
    )

    assert clean.baseline_duplicate_fixtures == 0
    assert clean.advanced_duplicate_fixtures == 0
    assert duplicated_baseline.baseline_duplicate_fixtures == 1
    assert duplicated_baseline.challenger_predictions < clean.challenger_predictions
    assert duplicated_advanced.advanced_duplicate_fixtures == 1
    assert duplicated_advanced.challenger_predictions < clean.challenger_predictions



def test_challenger_backtest_reports_seasons_without_resetting_prior_training():
    from dataclasses import replace

    from ub200_intelligence.challenger_backtest import rolling_goal_rate_backtest
    from ub200_intelligence.features import HistoricalMatch

    source = _rows(160)
    advanced = []
    for index, row in enumerate(source):
        if index < 80:
            kickoff = datetime(2023, 8, 1, tzinfo=timezone.utc) + timedelta(days=index)
        else:
            kickoff = datetime(2024, 8, 1, tzinfo=timezone.utc) + timedelta(days=index - 80)
        advanced.append(replace(row, kickoff=kickoff))
    historical = [
        HistoricalMatch(
            kickoff=row.kickoff,
            home_team_id=row.home_team_id,
            away_team_id=row.away_team_id,
            home_goals=row.home_goals,
            away_goals=row.away_goals,
            competition_id="league-a",
        )
        for row in advanced
    ]

    second_season = rolling_goal_rate_backtest(
        historical,
        advanced,
        competition_id="league-a",
        target_season="2024/25",
    )
    first_season = rolling_goal_rate_backtest(
        historical,
        advanced,
        competition_id="league-a",
        target_season="2023/24",
    )

    assert second_season.season == "2024/25"
    assert second_season.challenger_predictions > 0
    assert second_season.compared_fixtures > 0
    # The second season is trainable from the first season's strictly prior data.
    assert first_season.season == "2023/24"
    assert first_season.challenger_predictions > 0


def test_each_advanced_factor_can_be_evaluated_independently():
    rows = _rows()
    cutoff = rows[-1].kickoff + timedelta(days=1)
    for factor in (
        "xg", "shots", "shots_on_target", "big_chances",
        "corners", "fouls", "cards", "dangerous_attacks",
    ):
        result = fit_multifactor_challenger(
            rows, home_team_id="team-0", away_team_id="team-1",
            before=cutoff, competition_id="league-a", factor=factor,
        )
        assert result is not None, factor
        assert result.training_rows >= 30, factor
        assert result.home_feature_coverage >= 5, factor
        assert result.away_feature_coverage >= 5, factor


def test_challenger_rejects_unknown_factor():
    import pytest

    rows = _rows()
    with pytest.raises(ValueError, match="unknown challenger factor"):
        fit_multifactor_challenger(
            rows, home_team_id="team-0", away_team_id="team-1",
            before=rows[-1].kickoff + timedelta(days=1),
            competition_id="league-a", factor="referee_mood",
        )
