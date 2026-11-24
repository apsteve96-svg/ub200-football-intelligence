# UB200 Nation — production readiness

## Identité et distribution

The non-secret channel configuration is stored in `config/ub200.json`:
- Owner Telegram ID: `1105001277`
- Channel: `@UB200Nation` / `-1001821052725`
- Affiliate destination: the 1xBet registration URL supplied by the owner
- Timezone: `Africa/Porto-Novo`

The bot token and provider credentials must only exist as GitHub Actions repository
**Secrets**. Never put them in repository Variables, source files, commits, logs,
workflow outputs, or artifacts.

## Required GitHub Actions secrets

- `FOOTBALL_DATA_API_KEY` — required for the current live fixture/standings adapter
- `TELEGRAM_BOT_TOKEN` — required for channel access and later publishing
- `API_FOOTBALL_KEY` — optional until its adapter is implemented and tested
- `ODDS_API_KEY` — optional until its adapter is implemented and tested
- `GEMINI_API_KEY` — optional until its adapter is implemented and tested
- `OPENAI_API_KEY` — optional fallback; never required for the core statistical engine

GitHub does not allow repository secret values to be read back through this integration.
The manual workflow `UB200 production smoke test` checks the required credentials
without printing them and verifies football-data.org authentication plus Telegram
bot/channel access. It does not send a message.

## Release gates

Do not enable unattended publication until all gates are green:

1. Read-only provider and Telegram smoke test passes.
2. Live fixture collection, standings refresh, and RSS ingestion succeed.
3. Migration report confirms deduplication and source preservation.
4. Chronological out-of-sample backtest and probability calibration are reviewed.
5. Telegram messages are tested in preview mode and approved.
6. Publishing limits, duplicate prevention, failure recovery, and responsible-gambling
   disclaimers are verified.

The core currently has no production Telegram publisher. The channel configuration
is ready, but publishing remains explicitly disabled. A successful CI test suite is
not proof of live provider access or production operation.

## Database archive policy

Keep the source database immutable. Before placing an archive in Git, remove API
response caches, operational API logs, and runtime key/value caches. Preserve a
checksum and an integrity-check result. The normalized central database should be
built through idempotent migration rather than treating an old archive as live state.
