from datetime import datetime, timezone

from ub200_intelligence.providers.context_data import (
    _match_for_provider_fixture, _season_for,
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
