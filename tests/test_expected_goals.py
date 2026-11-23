import pytest

from ub200_intelligence.features import TeamRates
from ub200_intelligence.models.expected_goals import ExpectedGoalsModel


def rates(gf, ga):
    return TeamRates(10, gf, ga, gf, ga)


def test_league_average_teams_return_league_baselines():
    result = ExpectedGoalsModel().predict(
        home_at_home=rates(1.5, 1.1),
        away_away=rates(1.1, 1.5),
        league_home_goals=1.5,
        league_away_goals=1.1,
    )
    assert result.home == pytest.approx(1.5)
    assert result.away == pytest.approx(1.1)


def test_stronger_attack_and_weaker_defence_raise_expected_goals():
    result = ExpectedGoalsModel().predict(
        home_at_home=rates(2.4, 1.1),
        away_away=rates(1.0, 2.0),
        league_home_goals=1.5,
        league_away_goals=1.1,
    )
    assert result.home > 1.5


def test_invalid_league_baseline_rejected():
    with pytest.raises(ValueError):
        ExpectedGoalsModel().predict(
            home_at_home=rates(1.5, 1.2),
            away_away=rates(1.1, 1.5),
            league_home_goals=0,
            league_away_goals=1.1,
        )
