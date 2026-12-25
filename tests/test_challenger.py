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

def test_rolling_predictions_are_invariant_to_same_kickoff_sibling_result():
    from ub200_intelligence.challenger import rolling_challenger_predictions

    rows = _rows()
    target = rows[120]
    sibling = AdvancedMatch(
        kickoff=target.kickoff,
        home_team_id=target.away_team_id,
        away_team_id=target.home_team_id,
        home_goals=12,
        away_goals=0,
        competition_id="league-a",
        home_xg=12.0,
        away_xg=0.0,
        home_shots=40,
        away_shots=0,
        home_shots_on_target=30,
        away_shots_on_target=0,
        home_big_chances=12,
        away_big_chances=0,
        home_corners=25,
        away_corners=0,
    )
    baseline = rolling_challenger_predictions(
        rows, competition_id="league-a",
    )
    with_sibling = rolling_challenger_predictions(
        rows + [sibling], competition_id="league-a",
    )
    key = (target.kickoff, target.home_team_id, target.away_team_id)
    baseline_prediction = next(
        row.prediction for row in baseline
        if (row.match.kickoff, row.match.home_team_id, row.match.away_team_id) == key
    )
    sibling_prediction = next(
        row.prediction for row in with_sibling
        if (row.match.kickoff, row.match.home_team_id, row.match.away_team_id) == key
    )
    assert baseline_prediction == sibling_prediction

def test_single_fit_ignores_same_kickoff_sibling_outcome():
    rows = _rows()
    target = rows[120]
    sibling = AdvancedMatch(
        kickoff=target.kickoff,
        home_team_id=target.away_team_id,
        away_team_id=target.home_team_id,
        home_goals=12,
        away_goals=0,
        competition_id="league-a",
        home_xg=12.0,
        away_xg=0.0,
        home_shots=40,
        away_shots=0,
        home_shots_on_target=30,
        away_shots_on_target=0,
        home_big_chances=12,
        away_big_chances=0,
        home_corners=25,
        away_corners=0,
    )
    cutoff = target.kickoff + timedelta(seconds=1)
    baseline = fit_multifactor_challenger(
        rows, home_team_id=target.home_team_id,
        away_team_id=target.away_team_id, before=cutoff,
        competition_id="league-a",
    )
    with_sibling = fit_multifactor_challenger(
        rows + [sibling], home_team_id=target.home_team_id,
        away_team_id=target.away_team_id, before=cutoff,
        competition_id="league-a",
    )
    assert baseline is not None
    assert baseline == with_sibling
