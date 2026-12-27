"""Idempotently import and reconcile the legacy SQLite archive into PostgreSQL."""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path
from typing import Any

TABLES = (
    "teams",
    "matches",
    "team_identity_aliases",
    "standings",
    "evidence",
    "source_observations",
    "news_articles",
    "market_snapshots",
    "market_quote_snapshots",
    "advanced_stats",
    "team_stat_snapshots",
    "provider_payloads",
    "model_predictions",
    "specialist_forecasts",
    "specialist_consensus_runs",
    "market_probabilities",
    "daily_selections",
    "selection_settlements",
    "publication_log",
    "legacy_archive_records",
)


def _normal(value: Any) -> Any:
    if isinstance(value, memoryview):
        return bytes(value).hex()
    return value


def import_archive(sqlite_path: Path, database_url: str, *, dry_run: bool = False) -> dict:
    if not sqlite_path.is_file():
        raise FileNotFoundError(sqlite_path)
    source = sqlite3.connect(f"{sqlite_path.resolve().as_uri()}?mode=ro", uri=True)
    source.row_factory = sqlite3.Row
    try:
        present = {
            str(row["name"])
            for row in source.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        report = {"source": str(sqlite_path), "tables": {}, "dry_run": dry_run}
        for table in TABLES:
            if table not in present:
                continue
            count = int(source.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            report["tables"][table] = {"source_rows": count}
        if dry_run:
            return report
        if not report["tables"]:
            raise RuntimeError("SQLite archive contains none of the UB200 core tables")

        try:
            import psycopg
            from psycopg import sql
            from psycopg.rows import dict_row
        except ImportError as exc:
            raise RuntimeError("Install the postgres extra before importing data") from exc

        with psycopg.connect(database_url, row_factory=dict_row, connect_timeout=15,
                             application_name="ub200-sqlite-import") as target:
            for table, stats in report["tables"].items():
                columns = [
                    str(row["name"])
                    for row in source.execute(f"PRAGMA table_info({table})").fetchall()
                ]
                primary_key = [
                    str(row["name"])
                    for row in sorted(
                        source.execute(f"PRAGMA table_info({table})").fetchall(),
                        key=lambda item: int(item["pk"]) if int(item["pk"]) else 999,
                    )
                    if int(row["pk"]) > 0
                ]
                if not primary_key:
                    raise RuntimeError(f"source table {table} has no primary key")
                source_rows = source.execute(
                    f"SELECT {','.join(columns)} FROM {table}"
                ).fetchall()
                identifiers = [sql.Identifier(column) for column in columns]
                insert = sql.SQL("INSERT INTO public.{} ({}) VALUES ({}) ON CONFLICT DO NOTHING").format(
                    sql.Identifier(table),
                    sql.SQL(",").join(identifiers),
                    sql.SQL(",").join(sql.Placeholder() for _ in columns),
                )
                imported = 0
                with target.transaction():
                    with target.cursor() as cursor:
                        cursor.executemany(
                            insert,
                            [tuple(row[column] for column in columns) for row in source_rows],
                        )
                        imported = max(0, cursor.rowcount)
                        key_filter = sql.SQL(" AND ").join(
                            sql.SQL("{} = {}").format(sql.Identifier(key), sql.Placeholder())
                            for key in primary_key
                        )
                        select = sql.SQL("SELECT {} FROM public.{} WHERE ").format(
                            sql.SQL(",").join(identifiers), sql.Identifier(table)
                        ) + key_filter
                        for source_row in source_rows:
                            key_values = tuple(source_row[key] for key in primary_key)
                            cursor.execute(select, key_values)
                            target_row = cursor.fetchone()
                            if target_row is None:
                                raise RuntimeError(
                                    f"import verification missing {table} key={key_values!r}"
                                )
                            expected = {column: _normal(source_row[column]) for column in columns}
                            actual = {column: _normal(target_row[column]) for column in columns}
                            if expected != actual:
                                raise RuntimeError(
                                    f"import verification mismatch in {table} key={key_values!r}"
                                )
                        target_count = int(
                            cursor.execute(
                                sql.SQL("SELECT COUNT(*) AS count FROM public.{}").format(
                                    sql.Identifier(table)
                                )
                            ).fetchone()["count"]
                        )
                stats.update({
                    "inserted_rows_reported": imported,
                    "verified_source_rows": len(source_rows),
                    "target_total_rows": target_count,
                    "status": "verified",
                })
        return report
    finally:
        source.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sqlite", required=True, type=Path, help="Legacy SQLite database file")
    parser.add_argument("--dry-run", action="store_true", help="Count source rows without importing")
    args = parser.parse_args()
    import os
    database_url = os.getenv("UB200_DATABASE_URL", "").strip()
    if not args.dry_run and not database_url:
        raise RuntimeError("UB200_DATABASE_URL is required for a real import")
    report = import_archive(args.sqlite, database_url, dry_run=args.dry_run)
    print(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
