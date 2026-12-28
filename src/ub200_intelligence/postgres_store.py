"""PostgreSQL compatibility adapter for the existing UB200 storage contract.

The adapter intentionally preserves the SQLiteStore method surface so the
calculation and ingestion code can be migrated incrementally. It does not
create tables: PostgreSQL migrations must be applied before startup.
"""
from __future__ import annotations

import os
import re
from typing import Any

from .storage import SQLiteStore


class HybridRow(tuple):
    """Tuple-compatible row that also supports SQLite-style named access."""

    def __new__(cls, values: tuple[Any, ...], names: tuple[str, ...]):
        instance = super().__new__(cls, values)
        instance._names = names
        instance._positions = {name: index for index, name in enumerate(names)}
        return instance

    def __getitem__(self, key):
        if isinstance(key, str):
            try:
                key = self._positions[key]
            except KeyError as exc:
                raise KeyError(key) from exc
        return super().__getitem__(key)

    def keys(self):
        return self._names

    def items(self):
        return ((name, self[index]) for index, name in enumerate(self._names))


def _hybrid_row(cursor):
    # Psycopg invokes the row factory for statements without a result set too.
    if cursor.description is None:
        return tuple
    names = tuple(column.name for column in cursor.description)

    def build(values):
        return HybridRow(values, names)

    return build


_QMARK = re.compile(r"(?<!\?)\?(?!\?)")
_JULIANDAY = re.compile(r"julianday\(([^()]*)\)", re.IGNORECASE)

def _translate_placeholders(sql: str) -> str:
    """Replace positional placeholders without altering quoted SQL literals."""
    output = []
    quote = None
    index = 0
    while index < len(sql):
        char = sql[index]
        if quote:
            # psycopg treats percent signs as parameter-format markers even
            # inside SQL string literals whenever query parameters are supplied.
            output.append("%%" if char == "%" else char)
            if char == quote:
                if index + 1 < len(sql) and sql[index + 1] == quote:
                    output.append(sql[index + 1])
                    index += 2
                    continue
                quote = None
            index += 1
            continue
        if char in ("'", '"'):
            quote = char
            output.append(char)
        elif char == "?":
            output.append("%s")
        else:
            output.append(char)
        index += 1
    return "".join(output)


def translate_sql(statement: str) -> str:
    """Translate the limited SQLite SQL dialect used by UB200 into PostgreSQL."""
    sql = statement.strip()
    ignore_insert = bool(re.match(r"INSERT\s+OR\s+IGNORE\s+INTO", sql, re.IGNORECASE))
    if ignore_insert:
        sql = re.sub(
            r"^INSERT\s+OR\s+IGNORE\s+INTO",
            "INSERT INTO",
            sql,
            count=1,
            flags=re.IGNORECASE,
        )
        sql = sql.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
    sql = _JULIANDAY.sub(
        lambda match: f"(EXTRACT(EPOCH FROM ({match.group(1)}::timestamptz)) / 86400.0)",
        sql,
    )
    return _translate_placeholders(sql)


class PostgresConnection:
    """Small DB-API facade translating legacy SQL at the connection boundary."""

    def __init__(self, connection):
        self._connection = connection

    def __enter__(self):
        self._connection.__enter__()
        return self

    def __exit__(self, exc_type, exc, traceback):
        return self._connection.__exit__(exc_type, exc, traceback)

    def execute(self, statement: str, params=()):
        return self._connection.execute(translate_sql(statement), params)

    def executemany(self, statement: str, params):
        # psycopg 3 exposes executemany on Cursor, not Connection.
        cursor = self._connection.cursor()
        cursor.executemany(translate_sql(statement), params)
        return cursor

    def close(self):
        self._connection.close()


class PostgresStore(SQLiteStore):
    """PostgreSQL-backed implementation of the SQLiteStore public methods."""

    dialect = "postgres"

    def __init__(self, dsn: str | None = None, *, read_only: bool = False):
        self.dsn = (dsn or os.getenv("UB200_DATABASE_URL", "")).strip()
        self.read_only = read_only
        if not self.dsn:
            raise RuntimeError("UB200_DATABASE_URL is required for PostgreSQL storage")
        try:
            import psycopg  # noqa: F401
        except ImportError as exc:
            raise RuntimeError(
                "PostgreSQL support is not installed; install the 'postgres' extra"
            ) from exc

    def connect(self) -> PostgresConnection:
        import psycopg

        connect_options = {
            "row_factory": _hybrid_row,
            "connect_timeout": int(os.getenv("UB200_DB_CONNECT_TIMEOUT", "10")),
            "application_name": "ub200-api" if self.read_only else "ub200-worker",
        }
        if self.read_only:
            connect_options["options"] = "-c default_transaction_read_only=on"
        connection = psycopg.connect(self.dsn, **connect_options)
        return PostgresConnection(connection)


def open_store(*, read_only: bool = False):
    """Select PostgreSQL when configured; preserve SQLite for local development."""
    dsn = os.getenv("UB200_DATABASE_URL", "").strip()
    if dsn:
        return PostgresStore(dsn, read_only=read_only)
    if os.getenv("UB200_ENV", "development").lower() == "production":
        raise RuntimeError("UB200_DATABASE_URL is required in production; SQLite fallback is disabled")
    if read_only:
        from pathlib import Path
        import sqlite3

        class ReadOnlySQLiteStore(SQLiteStore):
            def __init__(self, path):
                self.path = str(path)

            def connect(self):
                uri = f"{Path(self.path).resolve().as_uri()}?mode=ro"
                connection = sqlite3.connect(uri, uri=True)
                connection.row_factory = sqlite3.Row
                connection.execute("PRAGMA query_only=ON")
                return connection

        path = os.getenv("UB200_DB_PATH", "data/ub200_intelligence.db")
        if not Path(path).is_file():
            raise RuntimeError("database_not_initialized")
        return ReadOnlySQLiteStore(path)
    return SQLiteStore(os.getenv("UB200_DB_PATH", "data/ub200_intelligence.db"))
