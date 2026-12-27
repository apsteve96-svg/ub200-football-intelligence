"""Apply versioned PostgreSQL migrations with checksum drift protection."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path


MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "supabase" / "migrations"


def apply_migrations(database_url: str | None = None) -> list[str]:
    dsn = (database_url or os.getenv("UB200_DATABASE_URL", "")).strip()
    if not dsn:
        raise RuntimeError("UB200_DATABASE_URL is required")
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:
        raise RuntimeError("Install the postgres extra before applying migrations") from exc

    applied_now: list[str] = []
    with psycopg.connect(dsn, connect_timeout=15, application_name="ub200-migrations", row_factory=dict_row) as con:
        con.execute("CREATE SCHEMA IF NOT EXISTS ub200")
        con.execute(
            """CREATE TABLE IF NOT EXISTS ub200.schema_migrations (
                   version text PRIMARY KEY,
                   checksum_sha256 text NOT NULL,
                   applied_at timestamptz NOT NULL DEFAULT now()
               )"""
        )
        applied = {
            str(row["version"]): str(row["checksum_sha256"])
            for row in con.execute(
                "SELECT version,checksum_sha256 FROM ub200.schema_migrations"
            ).fetchall()
        }
        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            sql = path.read_text(encoding="utf-8")
            checksum = hashlib.sha256(sql.encode("utf-8")).hexdigest()
            previous = applied.get(path.name)
            if previous:
                if previous != checksum:
                    raise RuntimeError(
                        f"Applied migration was modified: {path.name}; create a new migration instead"
                    )
                continue
            with con.transaction():
                # No parameters are interpolated into migration source. prepare=False
                # keeps the migration as a single simple-query batch.
                con.execute(sql, prepare=False)
                con.execute(
                    "INSERT INTO ub200.schema_migrations(version,checksum_sha256) VALUES(%s,%s)",
                    (path.name, checksum),
                )
            applied_now.append(path.name)
    return applied_now


def main() -> int:
    applied = apply_migrations()
    for name in applied:
        print(f"APPLIED {name}")
    if not applied:
        print("MIGRATIONS UP TO DATE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
