import math
import pytest

from ub200_intelligence.models.poisson import DixonColesModel


def test_probabilities_sum_to_one():
    result = DixonColesModel().predict(1.55, 1.05)
    assert math.isclose(result.home_win + result.draw + result.away_win, 1.0, abs_tol=1e-10)


def test_market_probabilities_are_bounded():
    result = DixonColesModel().predict(1.4, 0.9)
    for value in (result.home_win, result.draw, result.away_win, result.btts, result.over_15, result.over_25, result.over_35):
        assert 0 <= value <= 1


def test_symmetric_rates_have_symmetric_outcomes():
    result = DixonColesModel().predict(1.25, 1.25)
    assert math.isclose(result.home_win, result.away_win, abs_tol=1e-10)


@pytest.mark.parametrize("rate", [0, -1, 9, float("nan"), float("inf")])
def test_invalid_expected_goals_are_rejected(rate):
    with pytest.raises(ValueError):
        DixonColesModel().predict(rate, 1.0)


def test_matrix_is_normalized():
    matrix = DixonColesModel().score_matrix(1.8, 0.7)
    assert math.isclose(sum(map(sum, matrix)), 1.0, abs_tol=1e-12)
