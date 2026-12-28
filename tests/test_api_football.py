from datetime import date

import pytest

from ub200_intelligence.providers.api_football import (
    APIFootballClient, APIFootballError, LEAGUE_IDS,
)


class Response:
    status_code = 200
    headers = {"x-ratelimit-requests-remaining": "87"}
    def __init__(self, payload):
        self.payload = payload
    def json(self):
        return self.payload


class Session:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status = status
        self.calls = []
    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        response = Response(self.payload)
        response.status_code = self.status
        return response


def test_api_football_maps_all_12_ub200_competitions():
    assert LEAGUE_IDS == {
        "PL": 39, "ELC": 40, "BL1": 78, "SA": 135, "PD": 140,
        "FL1": 61, "DED": 88, "PPL": 94, "BSA": 71,
        "CL": 2, "WC": 1, "EC": 4,
    }


def test_api_football_uses_expected_auth_header_and_league_mapping():
    session = Session({"response": [{"fixture": {"id": 123}}], "errors": []})
    client = APIFootballClient("hidden-key", session=session, min_interval_seconds=0)
    result = client.fixtures(
        "PL", season=2026, date_from=date(2026, 11, 24), date_to=date(2026, 12, 1)
    )
    assert result.data == [{"fixture": {"id": 123}}]
    assert session.calls[0][1]["headers"]["x-apisports-key"] == "hidden-key"
    assert session.calls[0][1]["params"]["league"] == LEAGUE_IDS["PL"]
    assert result.requests_remaining == "87"


def test_api_football_injuries_and_standings_use_league_season():
    session = Session({"response": [], "errors": []})
    client = APIFootballClient("key", session=session, min_interval_seconds=0)
    client.injuries("PD", season=2026)
    client.standings("SA", season=2026)
    assert session.calls[0][1]["params"] == {"league": 140, "season": 2026}
    assert session.calls[1][1]["params"] == {"league": 135, "season": 2026}


def test_api_football_rejects_auth_errors_without_leaking_key():
    client = APIFootballClient("secret-key", session=Session({}, status=401), min_interval_seconds=0)
    with pytest.raises(APIFootballError) as exc:
        client.check_account()
    assert "401" in str(exc.value)
    assert "secret-key" not in str(exc.value)


def test_api_football_rejects_provider_validation_errors():
    client = APIFootballClient("key", session=Session({"response": [], "errors": {"token": "bad"}}), min_interval_seconds=0)
    with pytest.raises(APIFootballError):
        client.check_account()



def test_league_info_endpoint_uses_competition_id():
    session = Session({"response": [{"seasons": [{"year": 2026, "current": True}]}], "errors": []})
    client = APIFootballClient("key", session=session)
    result = client.league_info("PL")
    assert result.data[0]["seasons"][0]["year"] == 2026
    assert session.calls[0][1]["params"] == {"id": 39}
    assert set(session.calls[0][1]["headers"]) == {"x-apisports-key"}



def test_free_plan_error_learns_accessible_season_range():
    message = "Free plans do not have access to this season, try from 2022 to 2024."
    client = APIFootballClient(
        "key",
        session=Session({"response": [], "errors": {"plan": message}}),
        min_interval_seconds=0,
    )
    with pytest.raises(APIFootballError):
        client.fixtures(
            "PL", season=2026,
            date_from=date(2026, 11, 24), date_to=date(2026, 11, 30),
        )
    assert client.season_allowed(2024) is True
    assert client.season_allowed(2026) is False



def test_api_football_date_wide_odds_query_does_not_require_season():
    session = Session({"response": [{"fixture": {"id": 456}, "bookmakers": []}], "errors": []})
    client = APIFootballClient("hidden-key", session=session, min_interval_seconds=0)
    result = client.odds_by_date(date(2026, 11, 27), page=2)
    assert result.data[0]["fixture"]["id"] == 456
    assert session.calls[0][0].endswith("/odds")
    assert session.calls[0][1]["params"] == {"date": "2026-11-27", "page": 2}



def test_api_football_date_wide_injuries_use_date_without_season():
    session = Session({
        "response": [{"player": {"id": 9, "name": "Player"}, "team": {"id": 1, "name": "Team"}}],
        "paging": {"current": 1, "total": 1},
        "errors": [],
    })
    client = APIFootballClient("hidden-key", session=session, min_interval_seconds=0)
    result = client.injuries_by_date(date(2026, 11, 25))
    assert len(result.data) == 1
    assert result.paging == {"current": 1, "total": 1}
    assert session.calls[0][0].endswith("/injuries")
    assert session.calls[0][1]["params"] == {
        "date": "2026-11-25", "timezone": "Africa/Porto-Novo"
    }



def test_api_football_date_wide_fixtures_include_timezone_without_season():
    session = Session({
        "response": [{"fixture": {"id": 456}, "teams": {"home": {"name": "Home"}}}],
        "paging": {"current": 1, "total": 1},
        "errors": [],
    })
    client = APIFootballClient("hidden-key", session=session, min_interval_seconds=0)
    result = client.fixtures_by_date(date(2026, 11, 25))
    assert result.data[0]["fixture"]["id"] == 456
    assert session.calls[0][0].endswith("/fixtures")
    assert session.calls[0][1]["params"] == {
        "date": "2026-11-25", "timezone": "Africa/Porto-Novo"
    }

def test_api_football_lineups_and_player_statistics_endpoints():
    session = Session({"response": [{"team": {"id": 39}, "startXI": []}], "errors": []})
    client = APIFootballClient("key", session=session, min_interval_seconds=0)
    client.fixture_lineups(12345)
    client.player_statistics("FL1", season=2026, team_id=61, page=2)
    assert session.calls[0][0].endswith("/fixtures/lineups")
    assert session.calls[0][1]["params"] == {"fixture": 12345}
    assert session.calls[1][0].endswith("/players")
    assert session.calls[1][1]["params"] == {
        "league": 61, "season": 2026, "team": 61, "page": 2
    }


def test_api_football_rejects_invalid_lineup_or_player_ids():
    client = APIFootballClient("key", session=Session({"response": [], "errors": []}), min_interval_seconds=0)
    with pytest.raises(ValueError):
        client.fixture_lineups(0)
    with pytest.raises(ValueError):
        client.player_statistics("PL", season=2026, team_id=0)
