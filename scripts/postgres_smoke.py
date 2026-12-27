"""Smoke-test the PostgreSQL schema, adapter and Android change-event outbox."""
from __future__ import annotations

import os
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from ub200_intelligence.postgres_store import PostgresStore
from ub200_intelligence.operations import record_provider_health, tracked_job
from ub200_intelligence.api.main import app


def main() -> int:
    dsn = os.getenv("UB200_DATABASE_URL", "").strip()
    if not dsn:
        raise RuntimeError("UB200_DATABASE_URL is required")
    os.environ["UB200_ENV"] = "production"
    os.environ["UB200_API_TOKEN"] = "phase4-smoke-token"
    store = PostgresStore(dsn)
    record_provider_health(store, "phase4-smoke-provider", ok=True, latency_ms=4, http_status=200)

    @tracked_job("phase4-smoke-job", max_attempts=1)
    def successful_job():
        return 0

    successful_job()

    @tracked_job("phase4-smoke-dead-letter", max_attempts=1)
    def failing_job():
        raise ValueError("intentional disposable CI dead-letter test")

    try:
        failing_job()
    except ValueError:
        pass
    else:
        raise AssertionError("failed job should be re-raised after dead-letter persistence")

    now = datetime.now(timezone.utc).isoformat()
    match_id = "phase4-smoke:fixture-001"
    with store.connect() as con:
        con.execute(
            """INSERT INTO teams(team_id,team_name)
               VALUES(?,?) ON CONFLICT(team_id) DO UPDATE SET team_name=EXCLUDED.team_name""",
            ("phase4-smoke:home", "Phase 4 Home"),
        )
        con.execute(
            """INSERT INTO teams(team_id,team_name)
               VALUES(?,?) ON CONFLICT(team_id) DO UPDATE SET team_name=EXCLUDED.team_name""",
            ("phase4-smoke:away", "Phase 4 Away"),
        )
        con.execute(
            """INSERT INTO matches
               (match_id,competition_id,home_team_id,away_team_id,kickoff,status,updated_at)
               VALUES(?,?,?,?,?,?,?)
               ON CONFLICT(match_id) DO UPDATE SET updated_at=EXCLUDED.updated_at""",
            (match_id, "TST", "phase4-smoke:home", "phase4-smoke:away",
             now, "scheduled", now),
        )
    with PostgresStore(dsn, read_only=True).connect() as con:
        row = con.execute(
            "SELECT match_id,status FROM matches WHERE match_id=?", (match_id,)
        ).fetchone()
        assert row is not None and row["match_id"] == match_id
        assert row[0] == match_id
        events = con.execute(
            """SELECT COUNT(*) AS count FROM ub200.sync_events
               WHERE entity_type='match' AND entity_id=?""",
            (f"{len(match_id)}:{match_id}",),
        ).fetchone()
        assert int(events["count"]) >= 1
        job = con.execute(
            """SELECT status FROM ub200.job_runs
               WHERE job_key='phase4-smoke-job' ORDER BY created_at DESC LIMIT 1"""
        ).fetchone()
        assert job is not None and job["status"] == "succeeded"
        dead_letter = con.execute(
            """SELECT COUNT(*) AS count FROM ub200.dead_letter_jobs
               WHERE job_key='phase4-smoke-dead-letter'"""
        ).fetchone()
        assert int(dead_letter["count"]) == 1
        provider = con.execute(
            """SELECT status,consecutive_failures FROM ub200.provider_health
               WHERE provider_key='phase4-smoke-provider'"""
        ).fetchone()
        assert provider is not None and provider["status"] == "healthy"
        assert int(provider["consecutive_failures"]) == 0
        tables = con.execute(
            """SELECT COUNT(*) AS count FROM information_schema.tables
               WHERE table_schema='public' AND table_name IN
               ('matches','market_probabilities','specialist_forecasts')"""
        ).fetchone()
        assert int(tables["count"]) == 3
    client = TestClient(app)
    headers = {"Authorization": "Bearer phase4-smoke-token"}
    assert client.get("/health/live").status_code == 200
    assert client.get("/health/ready").status_code == 200
    changes_response = client.get("/api/v1/sync/changes?cursor=0&limit=100", headers=headers)
    assert changes_response.status_code == 200, changes_response.text
    cursor = int(changes_response.json()["cursor"])
    ack_response = client.post(
        "/api/v1/sync/ack",
        headers=headers,
        json={"device_id": "android-phase4-smoke-01", "cursor": cursor, "app_version": "ci"},
    )
    assert ack_response.status_code == 200, ack_response.text
    assert int(ack_response.json()["acknowledged_cursor"]) == cursor
    provider_response = client.get("/api/v1/providers/status", headers=headers)
    assert provider_response.status_code == 200, provider_response.text
    print("POSTGRES_SMOKE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
