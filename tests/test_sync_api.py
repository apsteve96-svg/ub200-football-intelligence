from fastapi.testclient import TestClient

from ub200_intelligence.api.main import app


def test_sync_feed_fails_closed_when_postgres_is_not_configured(monkeypatch):
    monkeypatch.delenv("UB200_DATABASE_URL", raising=False)
    monkeypatch.setenv("UB200_ENV", "development")
    monkeypatch.delenv("UB200_API_TOKEN", raising=False)
    response = TestClient(app).get("/api/v1/sync/changes")
    assert response.status_code == 503
    assert response.json()["detail"] == "postgres_sync_not_configured"


def test_sync_ack_fails_closed_when_postgres_is_not_configured(monkeypatch):
    monkeypatch.delenv("UB200_DATABASE_URL", raising=False)
    monkeypatch.setenv("UB200_ENV", "development")
    monkeypatch.delenv("UB200_API_TOKEN", raising=False)
    response = TestClient(app).post(
        "/api/v1/sync/ack",
        json={"device_id": "android-test-device-001", "cursor": 0},
    )
    assert response.status_code == 503
    assert response.json()["detail"] == "postgres_sync_not_configured"
