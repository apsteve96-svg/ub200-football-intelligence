# Phase 4 — Cloud backend, resilience and synchronization

## Current deployment state

This phase is being prepared on `feat/phase4-cloud-backend`. It is **not production-live yet**.

- Supabase could not create a third free project: the organization has reached its two-project limit.
- `lassiprono-core` was not paused: Supabase returned a hibernation error even though its project status endpoint reported `ACTIVE_HEALTHY`.
- Existing projects are not repurposed and no project data has been deleted.
- A dedicated operations schema has been added in `supabase/migrations/20261227154500_phase4_operations.sql`.
- The current API/storage implementation is SQLite-specific. It must not be pointed at Vercel's ephemeral filesystem and must not be described as persistent cloud storage until a PostgreSQL adapter and data migration are implemented and tested.

## Target topology

- GitHub: source control, CI, scheduled collection/analysis jobs and recovery workflows.
- Vercel: versioned HTTPS API, deployed from the production branch after validation.
- Dedicated PostgreSQL (preferred: Neon Free through Vercel Marketplace): canonical persistent data store.
- Android: local cache and offline queue only; cloud collection and analysis continue while the phone is powered off.

The database must be separate from Sportime and LassiProno. Never place UB200 data in either existing project.

## Database provisioning blocker

Create a dedicated Neon PostgreSQL database through the Vercel Marketplace integration. Select the Free plan and a European region where available. Vercel's integration injects database environment variables into the linked project. Do not commit any connection string.

Official integration: https://vercel.com/marketplace/neon

Free-plan limitations must be respected (storage, compute hours and network transfer). Neon Free scales compute to zero while idle; the first request can wake it. The API must handle connection retry/backoff. Do not claim a high-availability SLA on a free plan.

## Required application migration work

Before production activation:

1. Introduce a storage protocol and a PostgreSQL implementation; retain SQLite only for local development and tests.
2. Port all write paths (ingestion, settlement, specialist forecasts, consensus and model predictions) to PostgreSQL transactions and idempotent upserts.
3. Port read endpoints away from SQLite-only SQL (`sqlite_master`, `julianday`, PRAGMA and `?` placeholders).
4. Import historical SQLite records once, with deterministic IDs and reconciliation counts.
5. Add migration tests and API integration tests against PostgreSQL.
6. Deploy a Vercel preview, run health/readiness and data-integrity checks, then promote only after the release gate passes.

## Automation, retries and monitoring

The operations schema provides durable records for provider health, job runs, dead-letter jobs, sync events and backup runs. Scheduled jobs should:

- collect provider data and analyse fixtures on the cloud, independently of Android;
- use a stable idempotency key per provider/competition/fixture/window;
- persist job start, heartbeat, completion and failure;
- retry transient failures with bounded exponential backoff and jitter;
- open a provider circuit after repeated failures and probe it periodically;
- send exhausted jobs to the dead-letter table for replay;
- report provider freshness, latency, HTTP status, failure streak and circuit state.

GitHub Actions remains the scheduler/worker for long-running ingestion, not the database. SQLite cache/artifacts may be used for diagnostics only, never as the canonical record.

## Android sync contract

Keep existing API routes backward-compatible. Additive v1 endpoints should include:

- `GET /api/v1/sync/changes?cursor=<opaque>&limit=<n>`: ordered, paginated changes and tombstones.
- `POST /api/v1/sync/ack`: acknowledge a cursor after local commit.
- `GET /api/v1/providers/status`: provider freshness and degraded status.
- `GET /health/live` and `GET /health/ready`: process and dependency checks.

The server is authoritative for fixtures, results, odds observations and model analyses. Android can store a local read cache and queue permitted user preferences, but cannot overwrite canonical match/provider data. Apply changes locally in a transaction; only advance the cursor after commit. Retry offline operations with backoff. The phone may be off indefinitely without stopping collection or analysis.

## Security

- Keep database credentials, provider keys and API signing secrets in Vercel/GitHub encrypted environment secrets.
- Never put a database password, service-role key or provider API key in Android or in Git.
- Use TLS, token/JWT validation, strict CORS allowlists, request-size limits and rate limits.
- Use least-privilege database roles. Client-facing users must not access the private `ub200` schema.
- Keep RLS enabled; grant the server role only the required operations.
- Restrict GitHub Actions permissions and do not expose secrets to untrusted fork pull requests.
- Rotate secrets after any suspected exposure.

## Backups and recovery

A free database tier may not include automated daily backups or point-in-time recovery. Until a paid backup entitlement is verified:

- run scheduled encrypted logical exports (`pg_dump`) to a separate private object store;
- calculate and record SHA-256 checksums and export sizes;
- retain at least a rolling 7-day set within free storage limits;
- perform a restore test into a disposable database on a schedule;
- never treat a successful dump as a verified backup until restore succeeds.

Do not put unencrypted database dumps in public GitHub artifacts. Do not store backup credentials in the repository.

## Production acceptance gates

Production is not considered active until all are true:

- PostgreSQL connection is configured and reachable from the API and worker.
- Migration and historical import are complete and reconciled.
- All existing API tests pass against PostgreSQL.
- Cloud collection and analysis run with the phone powered off.
- A forced provider outage is retried and recorded; recovery drains the dead-letter queue.
- Android offline sync, pagination, tombstones and cursor recovery pass integration tests.
- A backup is restored successfully.
- Health/readiness, provider status and error alerts are verified.
