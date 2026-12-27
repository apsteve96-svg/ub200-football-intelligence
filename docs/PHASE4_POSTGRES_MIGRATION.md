# Phase 4 — PostgreSQL migration and storage adapter

## Core schema

`supabase/migrations/20261227170000_postgres_core_schema.sql` creates the PostgreSQL equivalents of the 20 application tables in `src/ub200_intelligence/storage.py`, their indexes and database triggers that append Android sync events.

`supabase/migrations/20261227154500_phase4_operations.sql` creates the durable `ub200` operations schema for provider health, job runs, dead-letter jobs, sync events, device acknowledgements and backup records.

The application tables remain in `public` because existing application SQL uses unqualified table names. The migrations contain no credentials and no destructive drops.

## Runtime adapter

`src/ub200_intelligence/postgres_store.py` implements a PostgreSQL-backed store with the existing `SQLiteStore` method surface. It:
- uses Psycopg 3 and named/positional-compatible rows;
- translates legacy `?` placeholders;
- translates the used `INSERT OR IGNORE` form to `ON CONFLICT DO NOTHING`;
- translates the remaining `julianday()` comparisons;
- keeps SQLite as a local-development fallback only;
- disables SQLite fallback whenever `UB200_ENV=production`.

The API uses read-only PostgreSQL sessions for normal reads. The sync acknowledgement route uses a write session to persist the device cursor.

## Migration and import tools

- `scripts/apply_postgres_migrations.py` applies migrations in filename order and records SHA-256 checksums in `ub200.schema_migrations`. An already-applied migration whose contents change is rejected; create a new migration instead.
- `scripts/import_sqlite_to_postgres.py --sqlite <path> --dry-run` counts source rows without writing.
- `UB200_DATABASE_URL=<dsn> python scripts/import_sqlite_to_postgres.py --sqlite <path>` imports rows idempotently and verifies each source row by primary key.

The importer requires the original SQLite database file. It does not infer a path or silently import a partial artifact.

## CI verification

The Phase 4 Python workflow starts a disposable PostgreSQL 16 service, installs the `postgres` extra, applies the migrations, runs adapter tests and verifies the sync outbox with `scripts/postgres_smoke.py`.

## Live deployment status

The adapter, migrations, import utility, sync endpoints and Vercel FastAPI entrypoint are committed to `feat/phase4-cloud-backend`. The branch is not merged. The migrations have not been applied to a live user database, and no production connection string is currently configured. A Vercel build does not prove that the database or API is production-ready.

## Remaining validation

1. Confirm CI passes on the latest branch commit.
2. Configure the dedicated PostgreSQL connection in GitHub and Vercel secrets.
3. Apply migrations and verify the migration ledger.
4. Import the legacy SQLite file and reconcile counts/keys.
5. Exercise the ingestion cycle, specialist worker, decision API and Android sync against PostgreSQL.
6. Run a backup and restore test before production promotion.
