"""Read-only operational status endpoints for the UB200 API."""
from __future__ import annotations

import os
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException
from ub200_intelligence.postgres_store import PostgresStore

router = APIRouter(tags=["operations"])


@router.get("/providers/status")
def provider_status() -> dict[str, Any]:
    dsn = os.getenv("UB200_DATABASE_URL", "").strip()
    if not dsn:
        raise HTTPException(503, "postgres_provider_status_not_configured")
    store = PostgresStore(dsn, read_only=True)
    with store.connect() as con:
        rows = con.execute(
            """SELECT provider_key,status,last_checked_at,last_success_at,latency_ms,
                      http_status,error_code,error_message,consecutive_failures,
                      circuit_open_until
               FROM ub200.provider_health
               ORDER BY provider_key"""
        ).fetchall()
    items = []
    for row in rows:
        item = dict(row)
        for key in ("last_checked_at", "last_success_at", "circuit_open_until"):
            value = item.get(key)
            if isinstance(value, datetime):
                item[key] = value.isoformat()
        items.append(item)
    return {"items": items, "count": len(items)}
