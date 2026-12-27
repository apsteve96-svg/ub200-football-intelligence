"""Durable job lifecycle tracking and bounded recovery for PostgreSQL workers."""
from __future__ import annotations

import json
import os
import random
import time
import uuid
from functools import wraps
from typing import Any, Callable, TypeVar

from .postgres_store import open_store

F = TypeVar("F", bound=Callable[..., Any])


def provider_circuit_open(store, provider_key: str) -> bool:
    """Return true while the provider's persisted circuit-breaker window is open."""
    if getattr(store, "dialect", "sqlite") != "postgres":
        return False
    with store.connect() as con:
        row = con.execute(
            """SELECT circuit_open_until > now() AS is_open
               FROM ub200.provider_health WHERE provider_key=?""",
            (provider_key,),
        ).fetchone()
    return bool(row and row["is_open"])


def record_provider_health(
    store,
    provider_key: str,
    *,
    ok: bool,
    degraded: bool = False,
    latency_ms: int | None = None,
    http_status: int | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
) -> None:
    """Persist provider freshness, failure streak and a short circuit-open window."""
    if getattr(store, "dialect", "sqlite") != "postgres":
        return
    status = "healthy" if ok and not degraded else "degraded" if ok else "down"
    with store.connect() as con:
        con.execute(
            """INSERT INTO ub200.provider_health
               (provider_key,status,last_checked_at,last_success_at,latency_ms,http_status,
                error_code,error_message,consecutive_failures,circuit_open_until,updated_at)
               VALUES(?,?,now(),CASE WHEN ? THEN now() ELSE NULL END,?,?,?,?,?,
                      CASE WHEN ? THEN NULL ELSE NULL END,now())
               ON CONFLICT(provider_key) DO UPDATE SET
                 status=EXCLUDED.status,
                 last_checked_at=now(),
                 last_success_at=CASE WHEN EXCLUDED.status='healthy'
                                      THEN now() ELSE ub200.provider_health.last_success_at END,
                 latency_ms=EXCLUDED.latency_ms,
                 http_status=EXCLUDED.http_status,
                 error_code=EXCLUDED.error_code,
                 error_message=EXCLUDED.error_message,
                 consecutive_failures=CASE WHEN EXCLUDED.status='healthy'
                                            THEN 0 ELSE ub200.provider_health.consecutive_failures+1 END,
                 circuit_open_until=CASE
                     WHEN EXCLUDED.status='healthy' THEN NULL
                     WHEN ub200.provider_health.consecutive_failures+1 >= 3
                     THEN now()+interval '5 minutes'
                     ELSE ub200.provider_health.circuit_open_until END,
                 updated_at=now()""",
            (
                provider_key,
                status,
                status == "healthy",
                latency_ms,
                http_status,
                error_code,
                (error_message or "")[:2000] or None,
                0 if status == "healthy" else 1,
                status == "healthy",
            ),
        )


def tracked_job(job_key: str, *, max_attempts: int = 2, base_delay_seconds: float = 2.0) -> Callable[[F], F]:
    """Track a worker run, retry unexpected failures, and dead-letter exhaustion.

    SQLite/local development remains unchanged. PostgreSQL production runs are
    tracked in ub200.job_runs and ub200.dead_letter_jobs.
    """
    if not job_key or max_attempts < 1 or base_delay_seconds < 0:
        raise ValueError("invalid tracked job configuration")

    def decorate(function: F) -> F:
        @wraps(function)
        def wrapped(*args, **kwargs):
            store = open_store()
            if getattr(store, "dialect", "sqlite") != "postgres":
                return function(*args, **kwargs)

            github_run = os.getenv("GITHUB_RUN_ID", "").strip()
            run_key = (
                f"github:{github_run}:{os.getenv('GITHUB_RUN_ATTEMPT', '1')}"
                if github_run else f"manual:{uuid.uuid4().hex}"
            )
            last_error: Exception | None = None

            for attempt in range(1, max_attempts + 1):
                with store.connect() as con:
                    con.execute(
                        """INSERT INTO ub200.job_runs
                           (job_key,run_key,status,attempt,started_at,heartbeat_at)
                           VALUES(?,?,'running',?,now(),now())
                           ON CONFLICT(job_key,run_key) DO UPDATE SET
                             status='running',
                             attempt=EXCLUDED.attempt,
                             started_at=now(),
                             finished_at=NULL,
                             heartbeat_at=now(),
                             error_code=NULL,
                             error_message=NULL""",
                        (job_key, run_key, attempt),
                    )
                try:
                    result = function(*args, **kwargs)
                    if isinstance(result, int) and result != 0:
                        raise RuntimeError(f"worker returned exit code {result}")
                    with store.connect() as con:
                        con.execute(
                            """UPDATE ub200.job_runs
                               SET status='succeeded',finished_at=now(),heartbeat_at=now()
                               WHERE job_key=? AND run_key=?""",
                            (job_key, run_key),
                        )
                    return result
                except Exception as exc:
                    last_error = exc
                    final = attempt >= max_attempts
                    with store.connect() as con:
                        con.execute(
                            """UPDATE ub200.job_runs
                               SET status=?,finished_at=CASE WHEN ? THEN now() ELSE NULL END,
                                   heartbeat_at=now(),error_code=?,error_message=?
                               WHERE job_key=? AND run_key=?""",
                            (
                                "failed" if final else "retrying",
                                final,
                                type(exc).__name__[:120],
                                str(exc)[:2000],
                                job_key,
                                run_key,
                            ),
                        )
                        if final:
                            payload = json.dumps({
                                "job_key": job_key,
                                "run_key": run_key,
                                "exception": type(exc).__name__,
                            })
                            con.execute(
                                """INSERT INTO ub200.dead_letter_jobs
                                   (job_key,run_key,payload,error_code,error_message,attempts,
                                    first_failed_at,last_failed_at)
                                   VALUES(?,?,?::jsonb,?,?,?,now(),now())
                                   ON CONFLICT(job_key,run_key) DO UPDATE SET
                                     payload=EXCLUDED.payload,
                                     error_code=EXCLUDED.error_code,
                                     error_message=EXCLUDED.error_message,
                                     attempts=EXCLUDED.attempts,
                                     last_failed_at=now()""",
                                (
                                    job_key,
                                    run_key,
                                    payload,
                                    type(exc).__name__[:120],
                                    str(exc)[:2000],
                                    attempt,
                                ),
                            )
                    if not final:
                        delay = min(60.0, base_delay_seconds * (2 ** (attempt - 1)))
                        time.sleep(delay + random.uniform(0.0, min(1.0, delay * 0.25)))
            assert last_error is not None
            raise last_error

        return wrapped  # type: ignore[return-value]

    return decorate
