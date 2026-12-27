# Phase 4 — Cloud backend, resilience and synchronization

## Verified implementation status

Work is isolated on `feat/phase4-cloud-backend` and PR #2. It has not been merged into the model branch or `main`.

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

Not yet verified in production:
- No production PostgreSQL database URL is connected to the project.
- Migrations have not been applied to the user's live database.
- Historical SQLite data has not been imported.
- API and Android end-to-end synchronization has not been tested against a live database.
- Job retry/dead-letter execution, provider health reporting and verified backup/restore remain to be completed.
- The Vercel project is linked and builds are being checked; it is not an accepted production release.

## Target topology

- GitHub: source control, CI and scheduled cloud workers.
- Vercel: versioned HTTPS API.
- Dedicated PostgreSQL: canonical persistent data store.
- Android: local cache and offline queue only. Cloud collection and analysis continue while the phone is powered off.

The database must be separate from Sportime and any retired LassiProno project. Do not repurpose unrelated projects.

## Database connection still required

The Vercel Marketplace integrations for Supabase and Neon are installed, but no database resource is currently linked to the `ub200-api` project through those integrations. The new Supabase account mentioned by the owner is not visible to the currently connected Supabase account integration.

Before production:
1. Provision or identify the dedicated PostgreSQL project.
2. Keep the connection string private.
3. Add `UB200_DATABASE_URL` to GitHub Actions secrets and Vercel production/preview environment variables.
4. Add a strong `UB200_API_TOKEN` to Vercel; do not put it in the Android APK.
5. Apply migrations with `python scripts/apply_postgres_migrations.py`.
6. Run `python scripts/postgres_health.py` and the PostgreSQL integration checks.

Production workers fail closed when `UB200_DATABASE_URL` is missing; they no longer fall back to an ephemeral SQLite file in production.

## Migrations and data transfer

- `supabase/migrations/20261227154500_phase4_operations.sql`: job, provider, dead-letter, sync, device and backup metadata.
- `supabase/migrations/20261227170000_postgres_core_schema.sql`: core application tables and sync triggers.
- `scripts/apply_postgres_migrations.py`: versioned migration ledger with SHA-256 drift detection.
- `scripts/import_sqlite_to_postgres.py`: idempotent import with primary-key reconciliation. It requires the legacy SQLite file as an explicit input; it does not guess or download a historic artifact.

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

1. Configure the dedicated PostgreSQL database and secrets.
2. Pass the PostgreSQL migration, adapter and worker CI tests.
3. Import and reconcile the existing SQLite archive.
4. Run scheduled collection, settlements, specialist forecasts and backtests against PostgreSQL.
5. Add durable job-run tracking, bounded retry/backoff, provider circuit breakers and dead-letter replay.
6. Verify Android incremental sync, pagination, tombstones, acknowledgement and offline restart.
7. Configure encrypted logical backups and successfully restore one into a disposable database.
8. Verify Vercel readiness, API token enforcement, provider status and operational alerts.
9. Only then merge and promote the release.

A successful Vercel build or a committed SQL migration alone does not mean Phase 4 is production-live.
