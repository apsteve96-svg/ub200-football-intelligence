from datetime import datetime, timedelta, timezone

import pytest

from ub200_intelligence.features import HistoricalMatch, team_rates


NOW = datetime(2026, 11, 23, 12, tzinfo=timezone.utc)


def match(days_ago, home="A", away="B", hg=2, ag=1):
    return HistoricalMatch(NOW - timedelta(days=days_ago), home, away, hg, ag, "league")


def test_future_and_same_time_matches_are_excluded():
    rows = [match(10), HistoricalMatch(NOW, "A", "C", 4, 0, "league"), match(-1, "A", "D", 5, 0)]
    result = team_rates(rows, team_id="A", before=NOW, shrinkage_matches=0)
    assert result.matches == 1
    assert result.weighted_goals_for == 2


def test_away_team_rates_are_perspective_correct():
    result = team_rates([match(10, hg=3, ag=1)], team_id="B", before=NOW, shrinkage_matches=0)
    assert result.weighted_goals_for == 1
    assert result.weighted_goals_against == pytest.approx(3)


def test_venue_filter():
    rows = [match(10, "A", "B", 2, 0), match(20, "C", "A", 1, 3)]
    result = team_rates(rows, team_id="A", before=NOW, venue="home", shrinkage_matches=0)
    assert result.matches == 1
    assert result.weighted_goals_for == 2


def test_no_history_returns_prior():
    result = team_rates([], team_id="A", before=NOW, prior_for=1.4, prior_against=1.2)
    assert result.matches == 0
    assert result.goals_for_per_match == 1.4
    assert result.goals_against_per_match == 1.2


def test_naive_datetime_is_rejected():
    with pytest.raises(ValueError):
        team_rates([], team_id="A", before=datetime(2026, 11, 23))
