from ub200_intelligence.providers.free_sources import (
    FootballDataIOClient, SportmonksClient, TheOddsAPIClient,
)
from ub200_intelligence.ai_writer import MatchTextGenerator
from ub200_intelligence.ai_provider_router import AIProviderError


class Response:
    status_code = 200
    headers = {"x-requests-remaining": "42"}
    def __init__(self, data): self.data = data
    def json(self): return self.data


class Session:
    def __init__(self, data=None, status=200):
        self.data, self.status, self.calls = data or [], status, []
    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        r = Response(self.data)
        r.status_code = self.status
        return r


def test_footballdata_io_bearer_and_path():
    s = Session({"data": {"matches": []}})
    result = FootballDataIOClient("secret", session=s).fixtures_today(league_id=39)
    assert result.provider == "footballdata.io"
    assert s.calls[0][0].endswith("/fixtures/today")
    assert s.calls[0][1]["headers"]["Authorization"] == "Bearer secret"
    assert s.calls[0][1]["params"]["league_id"] == 39


def test_sportmonks_v3_auth_and_pagination():
    s = Session({"data": []})
    SportmonksClient("secret", session=s).fixtures(page=2)
    assert s.calls[0][0].endswith("/fixtures")
    assert s.calls[0][1]["params"]["api_token"] == "secret"
    assert s.calls[0][1]["params"]["page"] == 2


def test_odds_api_decimal_odds_and_quota():
    s = Session([])
    result = TheOddsAPIClient("secret", session=s).soccer_odds("soccer_epl")
    assert s.calls[0][1]["params"]["oddsFormat"] == "decimal"
    assert result.quota_remaining == "42"


def test_unknown_or_paid_openai_key_is_not_an_automatic_fallback(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("FREEAI_API", raising=False)
    monkeypatch.delenv("OPEN_ROUTER_API", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("NVIDIA_API", raising=False)
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.delenv("GROK_API", raising=False)
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "configured")
    import pytest
    with pytest.raises(AIProviderError, match="No eligible AI provider"):
        MatchTextGenerator().generate("analyse")


def test_free_provider_clients_reject_empty_keys():
    import pytest
    from ub200_intelligence.providers.free_sources import ExternalProviderError
    with pytest.raises(ExternalProviderError):
        FootballDataIOClient("")


def test_sportmonks_league_search_and_sidelined_fixture_include():
    s = Session({"data": [{"id": 8, "name": "Premier League", "currentSeason": {"id": 2026}}]})
    client = SportmonksClient("secret", session=s)
    league = client.league_search("Premier League")
    assert league.data["data"][0]["name"] == "Premier League"
    assert s.calls[0][0].endswith("/leagues/search/Premier%20League")
    assert s.calls[0][1]["params"]["include"] == "currentSeason"
    client.fixture(123, include="participants;sidelined.player;sidelined.type;statistics.type")
    assert s.calls[1][0].endswith("/fixtures/123")
    assert s.calls[1][1]["params"]["include"] == "participants;sidelined.player;sidelined.type;statistics.type"


def test_sportmonks_fixture_window_filters_supported_leagues_and_includes_absences():
    s = Session({"data": []})
    SportmonksClient("secret", session=s).fixtures_between(
        "2026-11-24", "2026-12-08", league_ids=[8, 82]
    )
    assert s.calls[0][0].endswith("/fixtures/between/2026-11-24/2026-12-08")
    assert s.calls[0][1]["params"]["filters"] == "fixtureLeagues:8,82"
    assert s.calls[0][1]["params"]["include"] == "participants;sidelined;statistics"
