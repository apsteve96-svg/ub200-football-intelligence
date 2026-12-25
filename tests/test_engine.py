from datetime import datetime, timedelta, timezone

from ub200_intelligence.domain import Match
from ub200_intelligence.engine import FootballAnalysisEngine
from ub200_intelligence.features import HistoricalMatch


KICKOFF = datetime(2026, 11, 23, 20, tzinfo=timezone.utc)


def fixture():
    return Match("fd:next", "PL", "A", "B", KICKOFF)


def history():
    rows = []
    for days in range(10, 130, 10):
        rows.append(HistoricalMatch(KICKOFF - timedelta(days=days), "A", f"C{days}", 2, 1, "PL"))
        rows.append(HistoricalMatch(KICKOFF - timedelta(days=days + 1), f"D{days}", "B", 1, 2, "PL"))
    return rows


def test_engine_produces_probabilities_when_history_is_sufficient():
    result = FootballAnalysisEngine().analyze(
        fixture(), history(), league_home_goals=1.5, league_away_goals=1.1
    )
    assert result.ready is True
    assert result.probabilities is not None
    assert result.expected_goals_home > 0
    assert result.expected_goals_away > 0


def test_engine_abstains_when_history_is_insufficient():
    result = FootballAnalysisEngine().analyze(
        fixture(), history()[:2], league_home_goals=1.5, league_away_goals=1.1
    )
    assert result.ready is False
    assert result.probabilities is None
    assert result.reasons



def test_engine_blends_fresh_api_football_venue_statistics():
    engine = FootballAnalysisEngine()
    baseline = engine.analyze(
        fixture(), history(), league_home_goals=1.5, league_away_goals=1.1
    )
    enriched = engine.analyze(
        fixture(), history(), league_home_goals=1.5, league_away_goals=1.1,
        external_team_stats={
            "A": {"home_goals_for": 2.8, "home_goals_against": 0.4},
            "B": {"away_goals_for": 0.4, "away_goals_against": 2.5},
        },
    )
    assert enriched.ready is True
    assert enriched.expected_goals_home != baseline.expected_goals_home
    assert enriched.expected_goals_away != baseline.expected_goals_away


def test_engine_uses_advanced_xg_only_with_minimum_coverage():
    from datetime import datetime, timedelta, timezone
    from ub200_intelligence.advanced_features import AdvancedMatch

    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    advanced = [
        AdvancedMatch(
            kickoff=base + timedelta(days=i),
            home_team_id="A" if i % 2 == 0 else "C",
            away_team_id="B" if i % 2 == 0 else "A",
            home_goals=2, away_goals=0, competition_id="test",
            home_xg=2.8 if i % 2 == 0 else 2.6,
            away_xg=0.4 if i % 2 == 0 else 0.5,
        )
        for i in range(10)
    ]
    baseline = FootballAnalysisEngine().analyze(
        fixture(), history(), league_home_goals=1.5, league_away_goals=1.1
    )
    enriched = FootballAnalysisEngine().analyze(
        fixture(), history(), league_home_goals=1.5, league_away_goals=1.1,
        advanced_matches=advanced,
    )
    assert enriched.ready is True
    assert enriched.expected_goals_home != baseline.expected_goals_home
