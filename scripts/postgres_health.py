"""Read-only production checks for the persistent PostgreSQL database."""
from __future__ import annotations

import json
import os

from ub200_intelligence.postgres_store import PostgresStore


REQUIRED_TABLES = {
    "matches",
    "teams",
    "market_probabilities",
    "specialist_forecasts",
    "specialist_consensus_runs",
}


def main() -> int:
    dsn = os.getenv("UB200_DATABASE_URL", "").strip()
    if not dsn:
        raise RuntimeError("UB200_DATABASE_URL is required")
    store = PostgresStore(dsn, read_only=True)
    with store.connect() as con:
        migrations = con.execute(
            "SELECT version FROM ub200.schema_migrations ORDER BY version"
        ).fetchall()
        table_rows = con.execute(
            """SELECT table_name FROM information_schema.tables
               WHERE table_schema='public'"""
        ).fetchall()
        present = {row["table_name"] for row in table_rows}
        missing = REQUIRED_TABLES - present
        if missing:
            raise RuntimeError(f"required production tables missing: {sorted(missing)}")
        counts = {}
        for table in sorted(REQUIRED_TABLES):
            counts[table] = int(con.execute(f"SELECT COUNT(*) AS count FROM public.{table}").fetchone()["count"])
        sync_events = int(con.execute(
            "SELECT COUNT(*) AS count FROM ub200.sync_events"
        ).fetchone()["count"])
        devices = int(con.execute(
            "SELECT COUNT(*) AS count FROM ub200.sync_devices"
        ).fetchone()["count"])
    report = {
        "status": "ready",
        "applied_migrations": [row["version"] for row in migrations],
        "table_counts": counts,
        "sync_events": sync_events,
        "registered_devices": devices,
    }
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
