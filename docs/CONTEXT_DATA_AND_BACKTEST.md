# Context data collection and chronological evaluation

## Data-source roles

- API-Football v3: injuries are already collected by the daily matchday sync as reported evidence. This module optionally collects official provider lineups and season-to-date player statistics for all five canonical competitions (PL, PD, SA, BL1, FL1).
- Sportmonks v3: existing enrichment collects sidelined reports and team match statistics for PL and BL1 only. These remain separate source observations; coverage must not be generalized to the other three leagues.
- Canonical fixture database: rest days, match congestion and head-to-head are derived locally. Travel distance is intentionally null until stadium coordinates are verified.

## Quota controls

Set `UB200_ENABLE_LINEUPS=true` to request starting XIs only for fixtures within three hours (maximum five fixtures per run by default). Set `UB200_ENABLE_PLAYER_STATS=true` to fetch cached player season statistics per team/competition/season. Both default to false to protect API-Football plans and avoid assuming the account has access. API errors are isolated by the existing pre-match job; no source is fabricated when a feature is unavailable.

## Provenance and temporal integrity

Every lineup/player item is stored as Evidence with provider, endpoint documentation URL, retrieved_at, subject, provider IDs, fixture context and raw normalized details. Injury reports retain their existing reported/confirmed separation; a provider-reported injury is never promoted to confirmed by this collector.

The `context_analyst_snapshots` table stores the pre-match cutoff, collection time, schedule fatigue fields, source evidence IDs and competition. It records only information collected by the cutoff. Schedule metrics are derived only from completed matches before the cutoff.

## Chronological challenger evaluation

`context_backtest.py` compares baseline and context-enhanced 1X2 probability forecasts using a chronological 70/30 split. Every forecast must have an issue time strictly before kickoff. The holdout requires at least 200 validation matches and at least three competitions with 50 validation matches each (so the default 70/30 split needs at least 667 paired fixtures overall). Brier and log loss must both improve. The function never enables production: a passed result is only a challenger candidate and still requires rolling-origin validation, calibration checks and per-competition regression checks.

Historical final scores alone cannot reconstruct what injuries, lineups or player statistics were known before old kickoffs. Do not backfill historical context from current pages or treat present-day data as historical truth. The backtest must use timestamped archived pre-match snapshots and paired forecasts.
