# Phase 4 — PostgreSQL core schema

## What this migration adds

Migration `20261227170000_postgres_core_schema.sql` creates the canonical PostgreSQL equivalents of the 20 operational tables currently defined by `src/ub200_intelligence/storage.py`, plus their 14 indexes.

The migration intentionally keeps application tables in the `public` schema because the current repository SQL refers to unqualified table names. It does not move or rename existing SQLite data.

Covered domains include:
- fixtures, teams, identity aliases and standings;
- evidence, source observations and news;
- odds snapshots, quotes and advanced statistics;
- provider payload cache;
- model predictions and specialist forecasts/consensus;
- market probabilities, daily selections and settlements;
- publication idempotency log and legacy archive records.

## Safety and deployment status

- The migration is idempotent at the DDL level (`IF NOT EXISTS`) and wrapped in a transaction.
- It does not contain seed data, credentials, destructive drops, or SQLite file operations.
- It has been committed to the Phase 4 branch only.
- It has **not** been applied to a live Supabase or Neon database.
- A successful schema migration alone does not make the application PostgreSQL-compatible.

## Remaining blockers before production

1. Implement and test a PostgreSQL storage adapter. Existing runtime code still uses SQLite-specific connection behavior, `?` placeholders, `INSERT OR IGNORE`, `julianday()`, and SQLite-only metadata queries.
2. Port API and worker SQL to the adapter and verify transaction/concurrency behavior.
3. Build an idempotent SQLite-to-PostgreSQL import with row counts, checksums, and reconciliation.
4. Add integration tests against a real PostgreSQL service, including migrations, worker cycles, API read paths, sync cursor behavior, retries, and duplicate job delivery.
5. Provision the intended production database and secrets, apply migrations, import/validate data, then deploy.

Until those checks pass, SQLite remains the current runtime store and production cutover is blocked.
