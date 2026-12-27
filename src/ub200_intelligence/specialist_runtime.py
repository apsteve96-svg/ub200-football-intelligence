"""Persistent production cycle for specialist forecasts and chronological consensus."""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from .analyst_consensus import AnalystForecast, fit_analyst_consensus
from .specialist_analysts import build_specialist_panel
from .storage import SQLiteStore
from .postgres_store import open_store
from .operations import tracked_job

TOP_FIVE = ("PL", "PD", "SA", "BL1", "FL1")
MODEL_VERSION = "specialist-panel-v1"


def _settle_completed(store: SQLiteStore, now: datetime) -> int:
    with store.connect() as con:
        rows = con.execute(
            """SELECT f.match_id,m.home_score,m.away_score
               FROM specialist_forecasts f JOIN matches m ON m.match_id=f.match_id
               WHERE f.outcome IS NULL AND lower(m.status)='finished'
                 AND m.home_score IS NOT NULL AND m.away_score IS NOT NULL
                 AND julianday(m.kickoff) < julianday(?)""",
            (now.astimezone(timezone.utc).isoformat(),),
        ).fetchall()
        for row in rows:
            home, away = int(row["home_score"]), int(row["away_score"])
            outcome = "H" if home > away else "D" if home == away else "A"
            con.execute(
                """UPDATE specialist_forecasts SET outcome=?,settled_at=?
                   WHERE match_id=? AND outcome IS NULL""",
                (outcome, now.astimezone(timezone.utc).isoformat(), row["match_id"]),
            )
    return len(rows)


def _persist_forecasts(
    store: SQLiteStore, match_id: str, kickoff: datetime,
    forecasts: list[Any], *, issued_at: datetime,
) -> int:
    rows = [
        (
            match_id, MODEL_VERSION, item.analyst, issued_at.astimezone(timezone.utc).isoformat(),
            kickoff.astimezone(timezone.utc).isoformat(), *item.probabilities,
            item.expected_home_goals, item.expected_away_goals, item.evidence_matches,
            item.evidence_coverage, item.explanation,
        )
        for item in forecasts
    ]
    if not rows:
        return 0
    with store.connect() as con:
        con.executemany(
            """INSERT INTO specialist_forecasts
               (match_id,model_version,analyst,issued_at,kickoff,
                home_probability,draw_probability,away_probability,
                expected_home_goals,expected_away_goals,evidence_matches,
                evidence_coverage,explanation)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(match_id,model_version,analyst) DO UPDATE SET
                 issued_at=excluded.issued_at,
                 kickoff=excluded.kickoff,
                 home_probability=excluded.home_probability,
                 draw_probability=excluded.draw_probability,
                 away_probability=excluded.away_probability,
                 expected_home_goals=excluded.expected_home_goals,
                 expected_away_goals=excluded.expected_away_goals,
                 evidence_matches=excluded.evidence_matches,
                 evidence_coverage=excluded.evidence_coverage,
                 explanation=excluded.explanation
               WHERE specialist_forecasts.outcome IS NULL
                 AND excluded.issued_at > specialist_forecasts.issued_at""",
            rows,
        )
    return len(rows)


def _fit_and_store_consensus(
    store: SQLiteStore, now: datetime, *,
    minimum_fixtures: int = 200,
    minimum_validation_fixtures: int = 200,
) -> dict[str, Any]:
    with store.connect() as con:
        rows = con.execute(
            """SELECT match_id,kickoff,issued_at,analyst,
                      home_probability,draw_probability,away_probability,outcome
               FROM specialist_forecasts
               WHERE model_version=? AND outcome IN ('H','D','A')
               ORDER BY kickoff,match_id,analyst""",
            (MODEL_VERSION,),
        ).fetchall()
    forecasts = [
        AnalystForecast(
            fixture_id=str(row["match_id"]),
            kickoff=datetime.fromisoformat(str(row["kickoff"])),
            issued_at=datetime.fromisoformat(str(row["issued_at"])),
            analyst=str(row["analyst"]),
            probabilities=(
                float(row["home_probability"]), float(row["draw_probability"]),
                float(row["away_probability"]),
            ),
            outcome=str(row["outcome"]),
        )
        for row in rows
    ]
    result = fit_analyst_consensus(
        forecasts,
        minimum_fixtures=minimum_fixtures,
        minimum_validation_fixtures=minimum_validation_fixtures,
    )
    report = result.to_dict()
    training_fixtures = (
        max(0, len({item.fixture_id for item in forecasts}) - result.validation_fixtures)
        if result.status == "validated_candidate" else 0
    )
    # This candidate is deliberately monitor-only until a separate walk-forward
    # comparison against UB200's incumbent model demonstrates non-inferiority.
    activation_status = (
        "monitor_only_requires_incumbent_model_comparison"
        if result.status == "validated_candidate"
        else "blocked_insufficient_evidence"
    )
    generated_at = now.astimezone(timezone.utc).isoformat()
    run_id = hashlib.sha256(
        f"{MODEL_VERSION}|{generated_at}|{json.dumps(report, sort_keys=True, default=str)}".encode()
    ).hexdigest()
    with store.connect() as con:
        con.execute(
            """INSERT OR IGNORE INTO specialist_consensus_runs
               (run_id,model_version,generated_at,status,training_fixtures,
                validation_fixtures,weights_json,metrics_json,confidence,activation_status)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                run_id, MODEL_VERSION, generated_at, result.status, training_fixtures,
                result.validation_fixtures,
                json.dumps(dict(result.weights), sort_keys=True),
                json.dumps(report, ensure_ascii=False, sort_keys=True, default=str),
                float(result.confidence), activation_status,
            ),
        )
    return {
        "status": result.status,
        "settled_forecasts": len(forecasts),
        "training_fixtures": training_fixtures,
        "validation_fixtures": result.validation_fixtures,
        "weights": dict(result.weights),
        "confidence": result.confidence,
        "activation_status": activation_status,
        "notes": list(result.notes),
    }


def run_specialist_cycle(
    store: SQLiteStore, *, now: datetime | None = None,
    lookahead_hours: int = 72,
    minimum_fixtures: int = 200,
    minimum_validation_fixtures: int = 200,
) -> dict[str, Any]:
    """Settle prior forecasts, issue fresh forecasts, and evaluate consensus."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if lookahead_hours < 1:
        raise ValueError("lookahead_hours must be positive")

    settled = _settle_completed(store, current)
    issued = skipped = 0
    for competition in TOP_FIVE:
        fixtures = store.upcoming_fixtures(
            competition, after=current, limit=200,
        )
        for fixture in fixtures:
            kickoff = fixture.kickoff.astimezone(timezone.utc)
            if kickoff > current.astimezone(timezone.utc) + timedelta(hours=lookahead_hours):
                continue
            history = store.load_history(competition, before=kickoff)
            if len(history) < 10:
                skipped += 1
                continue
            try:
                league_home, league_away = store.league_goal_averages(history)
            except ValueError:
                skipped += 1
                continue
            advanced = store.load_advanced_history(
                [fixture.home_team_id, fixture.away_team_id], before=kickoff,
            )
            forecasts = build_specialist_panel(
                home_team_id=fixture.home_team_id,
                away_team_id=fixture.away_team_id,
                kickoff=kickoff,
                history=history,
                advanced_matches=advanced,
                league_home_goals=league_home,
                league_away_goals=league_away,
            )
            issued += _persist_forecasts(
                store, fixture.match_id, kickoff, forecasts, issued_at=current,
            )
    consensus = _fit_and_store_consensus(
        store, current, minimum_fixtures=minimum_fixtures,
        minimum_validation_fixtures=minimum_validation_fixtures,
    )
    return {
        "issued_forecast_rows": issued,
        "settled_fixtures": settled,
        "skipped_fixtures": skipped,
        "lookahead_hours": lookahead_hours,
        "consensus": consensus,
    }


@tracked_job("specialist_cycle", max_attempts=2)
def main() -> int:
    store = open_store()
    report = run_specialist_cycle(
        store,
        lookahead_hours=int(os.getenv("UB200_SPECIALIST_LOOKAHEAD_HOURS", "72")),
        minimum_fixtures=int(os.getenv("UB200_SPECIALIST_MIN_FIXTURES", "200")),
        minimum_validation_fixtures=int(
            os.getenv("UB200_SPECIALIST_MIN_VALIDATION_FIXTURES", "200")
        ),
    )
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
