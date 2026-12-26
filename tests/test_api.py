from fastapi.testclient import TestClient
from ub200_intelligence.api.main import app

def test_health_is_public():
    response=TestClient(app).get("/health")
    assert response.status_code==200
    assert response.json()["version"]=="1.0.0"

def test_production_refuses_missing_token(monkeypatch):
    monkeypatch.setenv("UB200_ENV","production")
    monkeypatch.delenv("UB200_API_TOKEN",raising=False)
    assert TestClient(app).get("/api/v1/summary").status_code==503
