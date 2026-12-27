"""Create an encrypted PostgreSQL logical backup and record its integrity metadata."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ub200_intelligence.postgres_store import open_store


def create_backup(output: Path) -> dict:
    dsn = os.getenv("UB200_DATABASE_URL", "").strip()
    recipient = os.getenv("UB200_BACKUP_AGE_RECIPIENT", "").strip()
    if not dsn or not recipient:
        raise RuntimeError("UB200_DATABASE_URL and UB200_BACKUP_AGE_RECIPIENT are required")
    output.parent.mkdir(parents=True, exist_ok=True)
    backup_key = f"gha:{os.getenv('GITHUB_RUN_ID') or uuid.uuid4().hex}"
    started = datetime.now(timezone.utc)
    store = open_store()
    with store.connect() as con:
        con.execute(
            """INSERT INTO ub200.backup_runs(backup_key,status,started_at)
               VALUES(?,'started',?)
               ON CONFLICT(backup_key) DO UPDATE SET
                 status='started',started_at=EXCLUDED.started_at,finished_at=NULL,
                 error_message=NULL,restore_verified_at=NULL""",
            (backup_key, started.isoformat()),
        )
    dump = None
    age = None
    try:
        env = os.environ.copy()
        dump = subprocess.Popen(
            [
                "docker", "run", "--rm", "--network", "host",
                "-e", "UB200_DATABASE_URL", "postgres:17",
                "sh", "-c",
                'pg_dump --format=custom --no-owner --no-acl "$UB200_DATABASE_URL"',
            ],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert dump.stdout is not None
        with output.open("wb") as target:
            age = subprocess.Popen(
                ["age", "-r", recipient],
                stdin=dump.stdout,
                stdout=target,
                stderr=subprocess.PIPE,
            )
            dump.stdout.close()
            age_error = age.communicate()[1]
            dump_error = dump.communicate()[1]
        if dump.returncode != 0:
            raise RuntimeError(f"pg_dump failed: {dump_error.decode('utf-8','replace')[-1500:]}")
        if age.returncode != 0:
            raise RuntimeError(f"age encryption failed: {age_error.decode('utf-8','replace')[-1500:]}")
        hasher = hashlib.sha256()
        with output.open("rb") as backup_file:
            for chunk in iter(lambda: backup_file.read(1024 * 1024), b""):
                hasher.update(chunk)
        digest = hasher.hexdigest()
        size = output.stat().st_size
        artifact_uri = (
            f"https://github.com/{os.getenv('GITHUB_REPOSITORY','')}/actions/runs/"
            f"{os.getenv('GITHUB_RUN_ID','')}"
        )
        with store.connect() as con:
            con.execute(
                """UPDATE ub200.backup_runs
                   SET status='succeeded',finished_at=now(),artifact_uri=?,
                       checksum_sha256=?,size_bytes=?
                   WHERE backup_key=?""",
                (artifact_uri, digest, size, backup_key),
            )
        return {
            "backup_key": backup_key,
            "file": str(output),
            "sha256": digest,
            "size_bytes": size,
            "status": "succeeded",
        }
    except Exception as exc:
        with store.connect() as con:
            con.execute(
                """UPDATE ub200.backup_runs
                   SET status='failed',finished_at=now(),error_message=?
                   WHERE backup_key=?""",
                (f"{type(exc).__name__}: {exc}"[:2000], backup_key),
            )
        output.unlink(missing_ok=True)
        raise


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(create_backup(args.output), ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
