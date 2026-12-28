from datetime import datetime, timezone

from ub200_intelligence.domain import Match
from ub200_intelligence.providers.football_data_io_reconcile import (
    reconcile_football_data_io_fixtures,
)


def test_football_data_io_exactly_links_fixture_by_teams_and_local_date():
    canonical = Match(
        "fd:123", "PL", "fd:arsenal", "fd:chelsea",
        datetime(2026, 12, 29, 19, 0, tzinfo=timezone.utc),
        status="timed", home_team_name="Arsenal FC", away_team_name="Chelsea",
    )
    payload = {
        "success": True,
        "data": [{
            "match_id": 9876,
            "match_date": "2026-12-29",
            "status": "scheduled",
            "home_team": {"team_id": 1, "team_name": "Arsenal"},
            "away_team": {"team_id": 2, "team_name": "Chelsea"},
            "score": {"home": None, "away": None},
        }],
    }
    report = reconcile_football_data_io_fixtures(payload, [canonical])
    assert report["records_received"] == 1
    assert report["matches_linked"] == 1
    assert report["links"][0]["canonical_match_id"] == "fd:123"
    assert report["links"][0]["action"] == "corroboration_only"


def test_football_data_io_refuses_ambiguous_or_nonmatching_fixtures():
    kickoff = datetime(2026, 12, 29, 19, 0, tzinfo=timezone.utc)
    canonical = [
        Match("fd:1", "PL", "h1", "a1", kickoff, status="timed",
              home_team_name="Arsenal", away_team_name="Chelsea"),
        Match("fd:2", "CL", "h2", "a2", kickoff, status="timed",
              home_team_name="Arsenal", away_team_name="Chelsea"),
    ]
    payload = {"data": [
        {"match_id": 1, "match_date": "2026-12-29",
         "home_team": {"team_name": "Arsenal"}, "away_team": {"team_name": "Chelsea"}},
        {"match_id": 2, "match_date": "2026-12-29",
         "home_team": {"team_name": "Liverpool"}, "away_team": {"team_name": "Chelsea"}},
    ]}
    report = reconcile_football_data_io_fixtures(payload, canonical)
    assert report["matches_linked"] == 0
    assert report["ambiguous"] == 1
    assert report["unmatched"] == 1


def test_football_data_io_reports_finished_score_conflicts_without_overwriting():
    canonical = Match(
        "fd:123", "PL", "fd:arsenal", "fd:chelsea",
        datetime(2026, 12, 29, 19, 0, tzinfo=timezone.utc),
        status="finished", home_score=2, away_score=1,
        home_team_name="Arsenal", away_team_name="Chelsea",
    )
    payload = {"data": [{
        "match_id": 9876,
        "match_date": "2026-12-29",
        "status": "complete",
        "home_team": {"team_name": "Arsenal"},
        "away_team": {"team_name": "Chelsea"},
        "score": {"home": 1, "away": 1},
    }]}
    report = reconcile_football_data_io_fixtures(payload, [canonical])
    assert report["score_conflicts"] == 1
    assert report["links"][0]["score_conflict"] is True
    assert canonical.home_score == 2
    assert canonical.away_score == 1
