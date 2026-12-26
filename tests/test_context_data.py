from datetime import datetime, timezone

from ub200_intelligence.providers.context_data import (
    _lineup_evidence, _match_for_provider_fixture, _player_evidence, _season_for,
)


def test_season_uses_july_to_june_convention():
    assert _season_for(datetime(2026, 12, 1, tzinfo=timezone.utc)) == 2026
    assert _season_for(datetime(2027, 2, 1, tzinfo=timezone.utc)) == 2026


def test_provider_fixture_requires_exact_team_identity_and_kickoff():
    local = [{
        "match_id": "fd:1", "competition_id": "PL",
        "home_team_id": "arsenal", "away_team_id": "chelsea",
        "kickoff": "2026-12-27T15:00:00+00:00",
        "home_name": "Arsenal", "away_name": "Chelsea",
    }]
    provider = {
        "fixture": {"id": 22, "date": "2026-12-27T15:00:00+00:00"},
        "teams": {"home": {"name": "Arsenal"}, "away": {"name": "Chelsea"}},
    }
    assert _match_for_provider_fixture(provider, local)["match_id"] == "fd:1"
    provider["teams"]["away"]["name"] = "Tottenham"
    assert _match_for_provider_fixture(provider, local) is None

def test_lineup_evidence_requires_exact_team_mapping_and_keeps_provenance():
    match = {
        "match_id": "fd:1", "home_team_id": "arsenal", "away_team_id": "chelsea",
        "home_name": "Arsenal", "away_name": "Chelsea",
        "kickoff": "2026-12-27T15:00:00+00:00",
        "competition_id": "PL", "provider_fixture": {"id": 77},
    }
    rows = [
        {"team": {"id": 1, "name": "Arsenal"}, "formation": "4-3-3",
         "startXI": [{"player": {"id": 10, "name": "Player"}}], "substitutes": []},
        {"team": {"id": 3, "name": "Unknown FC"}, "startXI": [{"player": {"id": 11}}],
         "substitutes": []},
    ]
    result = _lineup_evidence(rows, match, datetime.now(timezone.utc).isoformat())
    assert len(result) == 1
    assert result[0].subject_id == "arsenal"
    assert result[0].status.value == "confirmed"
    assert result[0].source_name == "API-Football v3"
    assert result[0].details["provider_fixture_id"] == "77"


def test_player_stats_are_stored_as_provider_observations():
    match = {
        "match_id": "fd:2", "competition_id": "PL",
        "kickoff": "2026-12-27T15:00:00+00:00",
    }
    result = _player_evidence(
        [{"player": {"id": 10, "name": "Player"}, "statistics": [{"games": {"appearances": 12}}]}],
        match, "arsenal", 42, datetime.now(timezone.utc).isoformat(),
    )
    assert len(result) == 1
    assert result[0].evidence_type.value == "statistic"
    assert result[0].details["player_id"] == 10
    assert result[0].details["provider_team_id"] == 42
