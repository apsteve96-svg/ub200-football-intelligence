# Phase 4 — Cloud backend, resilience and synchronization

## Verified implementation status

Work is isolated on `feat/phase4-cloud-backend` and PR #2. It has not been merged into the model branch or `main`.

Verified on 27 December 2026:
- Vercel deployment is serving the FastAPI application.
- `GET /health/live` returned `{"status":"ok","version":"1.0.0","database":"configured"}`.
- `GET /health/ready` returned `{"status":"ready","version":"1.0.0"}`; this endpoint opens the configured PostgreSQL connection and executes `SELECT 1`.
- GitHub CI passed PostgreSQL-backed migration/storage/sync checks and Android debug assembly on the Phase 4 branch.
- The Vercel runtime-log API did not return logs for the requested window on the Hobby retention tier; this is a logging-retention limitation, not evidence of an application failure.

Implemented in the branch:
- PostgreSQL schema migrations for the 20 core data tables and durable operations metadata.
- A PostgreSQL adapter preserving the existing storage method surface, with SQL compatibility translation.
- A checksum-protected migration runner.
- An idempotent SQLite-to-PostgreSQL import/reconciliation utility.
- Android incremental sync endpoints: `GET /api/v1/sync/changes` and `POST /api/v1/sync/ack`.
- Authenticated provider status endpoint: `GET /api/v1/providers/status`.
- Encrypted `pg_dump` backup and disposable restore-test workflow, with checksum and restore status recorded in `ub200.backup_runs`.
- Database triggers writing change events for fixtures, teams, standings, odds, advanced statistics, predictions, evidence, news and selections.
- GitHub worker workflows changed to use `UB200_DATABASE_URL`, not Actions cache, as the canonical store.
- PostgreSQL service-backed CI checks and health/smoke scripts.
- A Vercel FastAPI entrypoint and a Git-linked Vercel project named `ub200-api`.
- A manually triggered GitHub Actions workflow for applying migrations and verifying the live schema. It requires the GitHub Actions secret `UB200_DATABASE_URL` and the explicit confirmation input `APPLY`.

## Not yet verified in production

- The live PostgreSQL connection works, but the schema migrations have not yet been applied to that database.
- Historical SQLite data has not been imported or reconciled.
- API and Android end-to-end synchronization has not been tested against the live database.
- Scheduled collection, settlement and specialist forecast workers have not yet been demonstrated running against the live database.
- Durable retry/dead-letter handling, provider health reporting and backup/restore have not yet been exercised against the live database.
- The Phase 4 branch and PR #2 remain unmerged; the current Vercel endpoint is a preview deployment, not a production release.

## Target topology

- GitHub: source control, CI and scheduled cloud workers.
- Vercel: versioned HTTPS API.
- Neon PostgreSQL: canonical persistent data store.
- Android: local cache and offline queue only. Cloud collection and analysis continue while the phone is powered off.

The database must be separate from Sportime and any retired LassiProno project. Do not repurpose unrelated projects.

## Database connection and migration

The UB200 Vercel API now has a working PostgreSQL connection, verified by `/health/ready`. The database credential is stored in Vercel environment variables and is not exposed in this document.

To run the migration workflow:
1. Add the same dedicated database connection string as a GitHub Actions repository secret named `UB200_DATABASE_URL`. Do not paste it into chat, source code, an issue, or a commit.
2. Open the repository Actions tab and select **UB200 — Apply production PostgreSQL migrations**.
3. Choose branch `feat/phase4-cloud-backend` and type `APPLY` in the confirmation field.
4. Confirm the job prints the applied migration names and a `status: ready` schema report.
5. If the workflow reports missing tables or checksum drift, stop and investigate; do not edit an already-applied migration. Create a new migration instead.

Production workers fail closed when `UB200_DATABASE_URL` is missing; they no longer fall back to an ephemeral SQLite file in production.

## Migrations and data transfer

- `supabase/migrations/20261227154500_phase4_operations.sql`: job, provider, dead-letter, sync, device and backup metadata.
- `supabase/migrations/20261227170000_postgres_core_schema.sql`: core application tables and sync triggers.
- `scripts/apply_postgres_migrations.py`: versioned migration ledger with SHA-256 drift detection.
- `scripts/import_sqlite_to_postgres.py`: idempotent import with primary-key reconciliation. It requires the legacy SQLite file as an explicit input; it does not guess or download a historic artifact.
- `.github/workflows/phase4-production-migrate.yml`: manually confirmed migration and post-migration schema check.

## Android sync contract

- `GET /api/v1/sync/changes?cursor=<event-id>&limit=<n>`: ordered, paginated database changes and tombstones.
- `POST /api/v1/sync/ack`: acknowledge a cursor after the Android client commits its local transaction.

The Android client must apply each page locally in a transaction and only acknowledge after commit. The cursor must be persisted locally. Full offline recovery, retry and conflict behavior still require Android-side integration tests.

## Security

- Keep database credentials and API tokens in encrypted Vercel/GitHub secrets.
- Never put a database password, service-role key or provider key in Android or Git.
- API routes require a bearer token in production; Vercel SSO protection is disabled so Android clients can reach the API once a token is configured.
- The Vercel API is configured to fail closed without PostgreSQL.
- Use least-privilege database credentials for the API and workers where the provider supports them.
- Rotate credentials after any suspected exposure.

## Remaining production acceptance gates

1. Add the database URL to GitHub Actions secrets and apply the migrations to the live Neon database.
2. Import and reconcile the existing SQLite archive; verify row counts and key relationships.
3. Run scheduled collection, settlements, specialist forecasts and backtests against PostgreSQL.
4. Exercise durable job-run tracking, bounded retry/backoff, provider circuit breakers and dead-letter replay.
5. Verify Android incremental sync, pagination, tombstones, acknowledgement and offline restart.
6. Configure encrypted logical backups and successfully restore one into a disposable database.
7. Verify API token enforcement, provider status and operational alerts.
8. Only after these checks, merge and promote the release.

A successful Vercel build or a committed SQL migration alone does not mean Phase 4 is production-live.
