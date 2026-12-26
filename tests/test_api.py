from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from ub200_intelligence.api import main as api
from ub200_intelligence.domain import Match
from ub200_intelligence.storage import SQLiteStore


def test_health_is_public():
    response = TestClient(api.app).get("/health")
    assert response.status_code == 200
    assert response.json()["version"] == "1.0.0"


def test_production_refuses_missing_token(monkeypatch):
    monkeypatch.setenv("UB200_ENV", "production")
    monkeypatch.delenv("UB200_API_TOKEN", raising=False)
    response = TestClient(api.app).get("/api/v1/summary")
    assert response.status_code == 503


def test_summary_and_match_list_read_persisted_database(tmp_path, monkeypatch):
    database = tmp_path / "ub200.db"
    store = SQLiteStore(database)
    fixture = Match(
        match_id="test:fixture:1",
        competition_id="PL",
        home_team_id="fd:home",
        away_team_id="fd:away",
        kickoff=datetime.now(timezone.utc) + timedelta(days=1),
        home_team_name="Home FC",
        away_team_name="Away FC",
    )
    store.upsert_matches([fixture])
    monkeypatch.setattr(api, "_path", lambda: database)
    monkeypatch.delenv("UB200_API_TOKEN", raising=False)
    monkeypatch.setenv("UB200_ENV", "development")

    client = TestClient(api.app)
    summary = client.get("/api/v1/summary")
    matches = client.get("/api/v1/matches?competition=PL&upcoming_only=true")

    assert summary.status_code == 200
    assert summary.json()["matches"] == 1
    assert summary.json()["upcoming"] == 1
    assert matches.status_code == 200
    assert matches.json()["items"][0]["home_team"] == "Home FC"
    assert matches.json()["items"][0]["away_team"] == "Away FC"
    assert matches.json()["upcoming_only"] is True
    with api._store().connect() as connection:
        assert connection.execute("PRAGMA query_only").fetchone()[0] == 1
