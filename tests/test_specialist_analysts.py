from datetime import datetime, timedelta, timezone

from ub200_intelligence.advanced_features import AdvancedMatch
from ub200_intelligence.features import HistoricalMatch
from ub200_intelligence.specialist_analysts import build_specialist_panel


KICKOFF = datetime(2025, 6, 1, tzinfo=timezone.utc)


def test_specialist_panel_uses_only_available_domains_and_reports_evidence():
    history = []
    advanced = []
    for i in range(10):
        day = KICKOFF - timedelta(days=i + 1)
        history.extend([
            HistoricalMatch(day, "HOME", f"OPP-H-{i}", 2, 0, "PL"),
            HistoricalMatch(day, f"OPP-A-{i}", "AWAY", 0, 1, "PL"),
        ])
        advanced.extend([
            AdvancedMatch(
                day, "HOME", f"OPP-H-{i}", 2, 0, "PL",
                home_xg=2.1, away_xg=0.4,
                home_shots=15, away_shots=5,
            ),
            AdvancedMatch(
                day, f"OPP-A-{i}", "AWAY", 0, 1, "PL",
                home_xg=0.6, away_xg=1.5,
                home_shots=6, away_shots=11,
            ),
        ])
    # Five direct meetings allow the deliberately conservative H2H specialist.
    for i in range(5):
        day = KICKOFF - timedelta(days=30 + i)
        advanced.append(AdvancedMatch(
            day, "HOME", "AWAY", 2, 0, "PL",
            home_xg=1.8, away_xg=0.5,
        ))

    panel = build_specialist_panel(
        home_team_id="HOME", away_team_id="AWAY", kickoff=KICKOFF,
        history=history, advanced_matches=advanced,
        league_home_goals=1.5, league_away_goals=1.1,
    )
    names = {item.analyst for item in panel}
    assert {"form", "attack_xg", "defence", "venue", "head_to_head"} <= names
    for item in panel:
        assert abs(sum(item.probabilities) - 1.0) < 1e-9
        assert item.evidence_matches >= 5
        assert 0.0 <= item.evidence_coverage <= 1.0
        assert item.explanation


def test_specialist_panel_disables_xg_and_h2h_without_coverage():
    kickoff = KICKOFF
    history = [
        HistoricalMatch(
            kickoff - timedelta(days=i + 1),
            "HOME" if i % 2 == 0 else f"X{i}",
            f"X{i}" if i % 2 == 0 else "AWAY",
            2, 0, "PL",
        )
        for i in range(12)
    ]
    panel = build_specialist_panel(
        home_team_id="HOME", away_team_id="AWAY", kickoff=kickoff,
        history=history, advanced_matches=[],
        league_home_goals=1.5, league_away_goals=1.1,
    )
    names = {item.analyst for item in panel}
    assert "attack_xg" not in names
    assert "head_to_head" not in names
    assert "form" not in names
    assert "venue" in names
