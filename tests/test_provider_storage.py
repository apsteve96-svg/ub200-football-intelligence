from datetime import date, datetime, timezone

import pytest

from ub200_intelligence.domain import Match
from ub200_intelligence.providers.football_data import FootballDataClient, ProviderError
from ub200_intelligence.storage import SQLiteStore


class Response:
    status_code = 200
    def __init__(self, payload):
        self.payload = payload
    def json(self):
        return self.payload


class Session:
    def __init__(self, payload, status=200):
        self.payload, self.status = payload, status
        self.calls = []
    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        response = Response(self.payload)
        response.status_code = self.status
        return response


def test_provider_normalizes_fixture_and_scores():
    session = Session({"matches": [{
        "id": 77, "utcDate": "2026-11-24T19:00:00Z", "status": "FINISHED",
        "homeTeam": {"id": 1}, "awayTeam": {"id": 2},
        "score": {"fullTime": {"home": 2, "away": 1}},
    }]})
    client = FootballDataClient("secret", session=session)
    matches = client.get_matches("PL", date_from=date(2026, 11, 24), date_to=date(2026, 11, 25))
    assert len(matches) == 1
    assert matches[0].match_id == "fd:77"
    assert matches[0].home_score == 2
    assert session.calls[0][1]["headers"]["X-Auth-Token"] == "secret"


def test_provider_rejects_missing_key():
    with pytest.raises(ProviderError):
        FootballDataClient("")


def test_provider_reports_rate_limit_without_leaking_key():
    client = FootballDataClient("do-not-print", session=Session({}, status=429))
    with pytest.raises(ProviderError) as exc:
        client.get_standings("PL")
    assert "429" in str(exc.value)
    assert "do-not-print" not in str(exc.value)


def test_sqlite_upsert_is_idempotent(tmp_path):
    store = SQLiteStore(tmp_path / "test.db")
    match = Match("fd:1", "PL", "fd:10", "fd:20", datetime(2026, 11, 24, tzinfo=timezone.utc))
    assert store.upsert_matches([match]) == 1
    assert store.upsert_matches([match]) == 1
    assert store.count_matches("PL") == 1
