from datetime import datetime, timedelta, timezone

import pytest

from ub200_intelligence.advanced_features import (
    AdvancedMatch, head_to_head_profile, recent_team_profile,
)

NOW = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)


def row(days, home="A", away="B", hg=2, ag=1, **kwargs):
    return AdvancedMatch(NOW - timedelta(days=days), home, away, hg, ag, "PL", **kwargs)


def test_recent_profile_uses_latest_ten_and_excludes_future_or_same_kickoff():
    rows = [row(day, hg=day % 3, ag=1) for day in range(1, 15)]
    rows += [AdvancedMatch(NOW, "A", "C", 5, 0, "PL")]
    result = recent_team_profile(rows, team_id="A", before=NOW, limit=10)
    assert result.matches == 10
    assert result.goals_for == sum(day % 3 for day in range(1, 11))


def test_recent_profile_preserves_missing_advanced_stats():
    result = recent_team_profile(
        [row(1, home_xg=1.8, away_xg=0.7, home_corners=6, away_corners=2,
             home_goal_minutes=(12, 78), away_goal_minutes=(55,))],
        team_id="A", before=NOW,
    )
    assert result.xg_per_match == pytest.approx(1.8)
    assert result.xga_per_match == pytest.approx(0.7)
    assert result.corners_for_per_match == 6
    assert result.first_goal_minute_average == 12
    assert result.goals_before_15 == 1
    assert result.goals_after_60 == 1
    assert result.shots_per_match is None
    assert result.shots_coverage == 0
    assert result.corners_coverage == 1
    assert result.fouls_coverage == 0


def test_h2h_is_perspective_correct_and_venue_aware():
    rows = [row(1, "A", "B", 2, 0), row(5, "B", "A", 1, 1),
            row(10, "A", "C", 4, 0)]
    result = head_to_head_profile(rows, home_team_id="A", away_team_id="B", before=NOW)
    assert result.matches == 2
    assert (result.home_team_wins, result.draws, result.away_team_wins) == (1, 1, 0)
    assert (result.home_team_home_matches, result.away_team_home_matches) == (1, 1)
    assert result.average_total_goals == pytest.approx(2)


def test_h2h_excludes_same_time_fixture():
    result = head_to_head_profile(
        [AdvancedMatch(NOW, "A", "B", 3, 0, "PL")],
        home_team_id="A", away_team_id="B", before=NOW,
    )
    assert result.matches == 0
    assert result.average_total_goals is None


def test_invalid_goal_minute_rejected():
    with pytest.raises(ValueError):
        row(1, home_goal_minutes=(0,))

def test_xg_coverage_counts_only_matches_with_both_sides_observed():
    rows = [
        row(2, home_xg=1.2, away_xg=None),
        row(1, home_xg=None, away_xg=0.8),
    ]
    result = recent_team_profile(rows, team_id="A", before=NOW)
    assert result.xg_per_match == pytest.approx(1.2)
    assert result.xga_per_match == pytest.approx(0.8)
    assert result.xg_coverage == 0




def test_advanced_metric_coverage_is_counted_independently_without_zero_imputation():
    rows = [
        row(3, home_shots=12, away_shots=5, home_shots_on_target=4,
            away_shots_on_target=None, home_big_chances=3, away_big_chances=1,
            home_corners=7, away_corners=2, home_fouls=9, away_fouls=12),
        row(2, home_shots=10, away_shots=None, home_shots_on_target=None,
            away_shots_on_target=2, home_big_chances=None, away_big_chances=0,
            home_corners=5, away_corners=None, home_fouls=None, away_fouls=11),
    ]
    result = recent_team_profile(rows, team_id="A", before=NOW)
    assert result.shots_coverage == 2
    assert result.shots_per_match == pytest.approx(11.0)
    assert result.shots_on_target_coverage == 1
    assert result.shots_on_target_per_match == pytest.approx(4.0)
    assert result.big_chances_coverage == 1
    assert result.big_chances_per_match == pytest.approx(3.0)
    assert result.corners_coverage == 1
    assert result.corners_for_per_match == pytest.approx(6.0)
    assert result.corners_against_per_match == pytest.approx(2.0)
    assert result.fouls_coverage == 1
    assert result.fouls_per_match == pytest.approx(9.0)
    assert result.yellow_cards_coverage == 0
    assert result.red_cards_coverage == 0
    assert result.dangerous_attacks_coverage == 0
