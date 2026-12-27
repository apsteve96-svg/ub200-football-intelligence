"""Manually replay allowlisted exhausted production jobs from the dead-letter table."""
from __future__ import annotations

import argparse
import json

from ub200_intelligence.postgres_store import open_store


def _runner(job_key: str):
    if job_key == "production_cycle":
        from scripts.production_cycle import main
        return main
    if job_key == "pre_match_refresh":
        from scripts.pre_match_refresh import main
        return main
    if job_key == "specialist_cycle":
        from ub200_intelligence.specialist_runtime import main
        return main
    raise ValueError(f"job is not allowlisted for replay: {job_key}")


def replay(limit: int = 10, job_key: str | None = None) -> dict:
    store = open_store()
    if getattr(store, "dialect", "sqlite") != "postgres":
        raise RuntimeError("dead-letter replay requires PostgreSQL")
    with store.connect() as con:
        if job_key:
            rows = con.execute(
                """SELECT id,job_key,run_key,attempts FROM ub200.dead_letter_jobs
                   WHERE resolved_at IS NULL AND job_key=?
                   ORDER BY last_failed_at LIMIT ?""",
                (job_key, limit),
            ).fetchall()
        else:
            rows = con.execute(
                """SELECT id,job_key,run_key,attempts FROM ub200.dead_letter_jobs
                   WHERE resolved_at IS NULL
                   ORDER BY last_failed_at LIMIT ?""",
                (limit,),
            ).fetchall()
    results = []
    for row in rows:
        item = {"id": int(row["id"]), "job_key": row["job_key"], "run_key": row["run_key"]}
        try:
            result = _runner(str(row["job_key"]))()
            if isinstance(result, int) and result != 0:
                raise RuntimeError(f"replay returned exit code {result}")
            with store.connect() as con:
                con.execute(
                    """UPDATE ub200.dead_letter_jobs
                       SET resolved_at=now(),resolution_note=?
                       WHERE id=? AND resolved_at IS NULL""",
                    ("manual replay succeeded", int(row["id"])),
                )
            item["status"] = "resolved"
        except Exception as exc:
            item["status"] = "failed"
            item["error"] = f"{type(exc).__name__}: {exc}"[:1000]
        results.append(item)
    return {"processed": len(results), "results": results}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=10, choices=range(1, 101))
    parser.add_argument("--job-key", choices=("production_cycle", "pre_match_refresh", "specialist_cycle"))
    args = parser.parse_args()
    print(json.dumps(replay(args.limit, args.job_key), ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
