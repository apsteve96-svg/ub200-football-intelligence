from dataclasses import replace

from ub200_intelligence.analyst_scoring import compare_teams, score_team_analysts
from ub200_intelligence.advanced_features import TeamProfile


def profile(**changes):
    base = TeamProfile(
        matches=10, wins=6, draws=2, losses=2, goals_for=20, goals_against=10,
        goals_for_per_match=2.0, goals_against_per_match=1.0, clean_sheets=4,
        btts_matches=5, over_25_matches=6, xg_per_match=1.8, xga_per_match=0.9,
        xg_coverage=9, shots_coverage=10, shots_on_target_coverage=10,
        big_chances_coverage=8, corners_coverage=10, fouls_coverage=10,
        yellow_cards_coverage=10, red_cards_coverage=10, dangerous_attacks_coverage=0,
        shots_per_match=14.0, shots_on_target_per_match=5.5,
        big_chances_per_match=2.0, corners_for_per_match=6.0,
        corners_against_per_match=4.0, fouls_per_match=12.0,
        yellow_cards_per_match=1.8, red_cards_per_match=0.1,
        dangerous_attacks_per_match=None, first_goal_minute_average=32.0,
        first_goal_coverage=8, goals_before_15=3, goals_before_30=5,
        goals_before_45=8, goals_after_60=7, goal_timing_coverage=8,
    )
    return replace(base, **changes)


def test_specialist_scores_are_bounded_and_weighted():
    result = score_team_analysts(profile(), team_id="team-a")
    assert result.overall_score is not None
    assert 0 <= result.overall_score <= 100
    assert set(result.analysts) == {
        "form", "attack", "defence", "chance_creation", "discipline", "reliability"
    }
    assert result.analysts["attack"].score > 50


def test_missing_metrics_are_not_treated_as_zero():
    item = profile(xg_per_match=None, shots_on_target_per_match=None)
    result = score_team_analysts(item, team_id="team-a")
    attack = result.analysts["attack"]
    assert "xg_per_match" not in attack.components
    assert "shots_on_target_per_match" not in attack.components
    assert attack.available_weight < 1


def test_insufficient_history_abstains():
    result = score_team_analysts(profile(matches=4), team_id="team-a")
    assert result.overall_score is None
    assert "insufficient_history" in result.analysts


def test_comparison_reports_home_perspective():
    home = score_team_analysts(profile(), team_id="home")
    away = score_team_analysts(profile(goals_for_per_match=0.8, goals_against_per_match=1.8,
                                       wins=2, draws=2, losses=6, goals_for=8,
                                       goals_against=18), team_id="away")
    delta = compare_teams(home, away)
    assert delta["overall"] > 0
