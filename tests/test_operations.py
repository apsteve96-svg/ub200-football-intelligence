from ub200_intelligence.operations import (
    provider_circuit_open,
    record_provider_health,
    tracked_job,
)


def test_tracked_job_keeps_local_sqlite_development_unchanged(monkeypatch, tmp_path):
    monkeypatch.delenv("UB200_DATABASE_URL", raising=False)
    monkeypatch.setenv("UB200_ENV", "development")
    monkeypatch.setenv("UB200_DB_PATH", str(tmp_path / "local.db"))

    calls = []

    @tracked_job("local-test", max_attempts=2)
    def run():
        calls.append("called")
        return 0

    assert run() == 0
    assert calls == ["called"]


def test_provider_health_helpers_are_noops_for_local_sqlite(monkeypatch, tmp_path):
    monkeypatch.delenv("UB200_DATABASE_URL", raising=False)
    monkeypatch.setenv("UB200_ENV", "development")
    monkeypatch.setenv("UB200_DB_PATH", str(tmp_path / "local.db"))
    from ub200_intelligence.postgres_store import open_store

    store = open_store()
    assert provider_circuit_open(store, "football-data.org") is False
    record_provider_health(store, "football-data.org", ok=False, error_code="test")
