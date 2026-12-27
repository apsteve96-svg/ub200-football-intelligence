"""Mark an encrypted backup as restore-tested after a successful disposable restore."""
from __future__ import annotations

import argparse

from ub200_intelligence.postgres_store import open_store


def mark_restore_tested(backup_key: str) -> None:
    store = open_store()
    with store.connect() as con:
        cursor = con.execute(
            """UPDATE ub200.backup_runs
               SET status='restore_tested',restore_verified_at=now()
               WHERE backup_key=? AND status='succeeded'""",
            (backup_key,),
        )
        if cursor.rowcount != 1:
            raise RuntimeError(f"backup not found or not in succeeded state: {backup_key}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup-key", required=True)
    args = parser.parse_args()
    mark_restore_tested(args.backup_key)
    print(f"RESTORE_VERIFIED {args.backup_key}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
