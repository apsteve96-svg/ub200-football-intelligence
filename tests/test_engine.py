from datetime import datetime, timedelta, timezone

from ub200_intelligence.domain import Match
from ub200_intelligence.engine import FootballAnalysisEngine
from ub200_intelligence.features import HistoricalMatch


KICKOFF = datetime(2026, 11, 23, 20, tzinfo=timezone.utc)


def fixture():
    return Match("fd:next", "PL", "A", "B", KICKOFF)


def history():
    rows = []
    for days in range(10, 80, 10):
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
