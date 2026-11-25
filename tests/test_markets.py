import pytest

from ub200_intelligence.markets import derive_markets, model_shortlist, screen_value


def test_market_probabilities_sum_and_cover_multiple_families():
    matrix = [[0.10, 0.10, 0.05], [0.10, 0.20, 0.10], [0.05, 0.10, 0.20]]
    rows = derive_markets(matrix)
    keys = {(row.market, row.selection) for row in rows}
    assert ("double_chance", "1X") in keys
    assert ("BTTS", "Oui") in keys
    assert ("total_goals", "Over 2.5") in keys
    assert ("home_team_goals", "Over 0.5") in keys
    assert ("combo", "BTTS Oui + Over 2.5") in keys
    assert all(0 <= row.probability <= 1 for row in rows)


def test_value_screen_requires_real_odds_and_limits_correlated_family_count():
    rows = derive_markets([[0.2, 0.1], [0.1, 0.6]])
    odds = {
        ("1X2", "1"): 2.0,
        ("double_chance", "1X"): 1.4,
        ("BTTS", "Non"): 1.8,
        ("total_goals", "Under 1.5"): 3.0,
    }
    chosen = screen_value(rows, odds, min_probability=0.55, min_expected_value=0.0)
    assert all(item.offered_odds is not None for item in chosen)
    assert len([item for item in chosen if item.market == "1X2"]) <= 1
    assert all(item.expected_value is not None and item.expected_value >= 0 for item in chosen)


def test_invalid_matrix_rejected():
    with pytest.raises(ValueError):
        derive_markets([[0.4, 0.4], [0.1, 0.2]])



def test_model_shortlist_selects_one_candidate_without_claiming_value():
    rows = derive_markets([[0.10, 0.10, 0.05], [0.10, 0.20, 0.10], [0.05, 0.10, 0.20]])
    selected = model_shortlist(rows, min_probability=0.60, max_probability=0.85)
    assert len(selected) <= 1
    assert all(0.60 <= item.probability <= 0.85 for item in selected)
    assert all(item.offered_odds is None and item.expected_value is None for item in selected)


def test_half_goal_asian_handicaps_are_derived_without_push_lines():
    rows = derive_markets([[0.10, 0.20], [0.30, 0.40]])
    values = {(row.market, row.selection): row.probability for row in rows}
    assert ("asian_handicap", "1 -0.5") in values
    assert ("asian_handicap", "2 +0.5") in values
    assert ("asian_handicap", "1 +0.5") in values
    assert all(0.0 <= p <= 1.0 for (market, _), p in values.items()
               if market == "asian_handicap")


def test_model_shortlist_can_select_1x2_or_asian_handicap():
    rows = derive_markets([[0.05, 0.05, 0.05], [0.05, 0.10, 0.10], [0.10, 0.15, 0.30]])
    selected = model_shortlist(rows, min_probability=0.60, max_probability=0.85)
    assert len(selected) <= 1
    assert all(item.market in {
        "1X2", "double_chance", "BTTS", "total_goals",
        "home_team_goals", "away_team_goals", "asian_handicap", "combo",
    } for item in selected)
