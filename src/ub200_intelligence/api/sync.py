"""Authenticated incremental synchronization API for Android clients."""
from __future__ import annotations

import os
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from ub200_intelligence.postgres_store import PostgresStore

router = APIRouter(tags=["sync"])


def _database_url() -> str:
    value = os.getenv("UB200_DATABASE_URL", "").strip()
    if not value:
        raise HTTPException(503, "postgres_sync_not_configured")
    return value


class SyncAcknowledgement(BaseModel):
    device_id: str = Field(min_length=8, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
    cursor: int = Field(ge=0)
    app_version: str | None = Field(default=None, max_length=40)


@router.get("/sync/changes")
def sync_changes(
    cursor: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=500),
) -> dict[str, Any]:
    """Return a stable, ordered page of database changes after the supplied event ID."""
    store = PostgresStore(_database_url(), read_only=True)
    with store.connect() as con:
        rows = con.execute(
            """SELECT id,entity_type,entity_id,operation,payload,occurred_at
               FROM ub200.sync_events
               WHERE id > ?
               ORDER BY id
               LIMIT ?""",
            (cursor, limit + 1),
        ).fetchall()
    has_more = len(rows) > limit
    page = rows[:limit]
    items = []
    for row in page:
        occurred_at = row["occurred_at"]
        if isinstance(occurred_at, datetime):
            occurred_at = occurred_at.isoformat()
        items.append({
            "id": int(row["id"]),
            "entity_type": row["entity_type"],
            "entity_id": row["entity_id"],
            "operation": row["operation"],
            "payload": row["payload"],
            "occurred_at": occurred_at,
        })
    next_cursor = items[-1]["id"] if items else cursor
    return {
        "items": items,
        "cursor": next_cursor,
        "has_more": has_more,
        "count": len(items),
    }


@router.post("/sync/ack")
def acknowledge_sync(payload: SyncAcknowledgement) -> dict[str, Any]:
    """Persist the highest event cursor safely acknowledged by an Android device."""
    store = PostgresStore(_database_url(), read_only=False)
    with store.connect() as con:
        maximum = con.execute(
            "SELECT COALESCE(MAX(id), 0) AS max_id FROM ub200.sync_events"
        ).fetchone()
        max_id = int(maximum["max_id"])
        if payload.cursor > max_id:
            raise HTTPException(422, "sync_cursor_ahead_of_server")
        con.execute(
            """INSERT INTO ub200.sync_devices
               (device_id,last_ack_event_id,last_seen_at,app_version,platform,updated_at)
               VALUES(?,?,now(),?,'android',now())
               ON CONFLICT(device_id) DO UPDATE SET
                 last_ack_event_id=GREATEST(ub200.sync_devices.last_ack_event_id,
                                            EXCLUDED.last_ack_event_id),
                 last_seen_at=now(),
                 app_version=COALESCE(EXCLUDED.app_version,ub200.sync_devices.app_version),
                 updated_at=now()""",
            (payload.device_id, payload.cursor, payload.app_version),
        )
        saved = con.execute(
            "SELECT last_ack_event_id,last_seen_at FROM ub200.sync_devices WHERE device_id=?",
            (payload.device_id,),
        ).fetchone()
    last_seen = saved["last_seen_at"]
    return {
        "device_id": payload.device_id,
        "acknowledged_cursor": int(saved["last_ack_event_id"]),
        "last_seen_at": last_seen.isoformat() if isinstance(last_seen, datetime) else str(last_seen),
    }
