"""Smoke-test the PostgreSQL schema, adapter and Android change-event outbox."""
from __future__ import annotations

import os
from datetime import datetime, timezone

from ub200_intelligence.postgres_store import PostgresStore


def main() -> int:
    dsn = os.getenv("UB200_DATABASE_URL", "").strip()
    if not dsn:
        raise RuntimeError("UB200_DATABASE_URL is required")
    store = PostgresStore(dsn)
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
            (match_id,),
        ).fetchone()
        assert int(events["count"]) >= 1
        tables = con.execute(
            """SELECT COUNT(*) AS count FROM information_schema.tables
               WHERE table_schema='public' AND table_name IN
               ('matches','market_probabilities','specialist_forecasts')"""
        ).fetchone()
        assert int(tables["count"]) == 3
    print("POSTGRES_SMOKE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
