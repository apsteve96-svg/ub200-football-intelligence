"""Leakage-safe historical forecast reconstruction for production calibration."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .domain import Match
from .engine import FootballAnalysisEngine
from .features import HistoricalMatch
from .storage import SQLiteStore


def backfill_walk_forward_predictions(
    store: SQLiteStore,
    competitions: tuple[str, ...] | list[str],
    *,
    model_version: str,
    before: datetime,
) -> int:
    """Reconstruct missing historical predictions using only earlier finished matches.

    The generated_at timestamp is set five minutes before the target kickoff. This is
    a deterministic walk-forward replay of the current goals-only engine, not a claim
    that the forecast was originally published at that historical time.
    """
    if before.tzinfo is None or before.utcoffset() is None:
        raise ValueError("before must be timezone-aware")
    cutoff = before.astimezone(timezone.utc)
    team_names = store.list_teams()
    engine = FootballAnalysisEngine(min_history=10, min_venue_history=5)
    inserted = 0

    for competition in competitions:
        with store.connect() as con:
            rows = con.execute(
                """SELECT match_id,competition_id,home_team_id,away_team_id,kickoff,
                          home_score,away_score
                   FROM matches
                   WHERE competition_id=? AND lower(status)='finished'
                     AND home_score IS NOT NULL AND away_score IS NOT NULL
                   ORDER BY kickoff,match_id""",
                (competition,),
            ).fetchall()
            existing_rows = con.execute(
                """SELECT match_id,generated_at FROM model_predictions
                   WHERE model_version=?""",
                (model_version,),
            ).fetchall()
        existing = {str(row["match_id"]): str(row["generated_at"]) for row in existing_rows}
        training: list[HistoricalMatch] = []
        batch = []

        for row in rows:
            kickoff = datetime.fromisoformat(str(row["kickoff"]))
            if kickoff.tzinfo is None or kickoff.utcoffset() is None:
                kickoff = kickoff.replace(tzinfo=timezone.utc)
            kickoff = kickoff.astimezone(timezone.utc)
            if kickoff >= cutoff:
                continue

            match_id = str(row["match_id"])
            prior_generated_at = existing.get(match_id)
            if prior_generated_at:
                try:
                    generated = datetime.fromisoformat(prior_generated_at)
                    if generated.tzinfo is None or generated.utcoffset() is None:
                        generated = generated.replace(tzinfo=timezone.utc)
                    if generated.astimezone(timezone.utc) < kickoff:
                        training.append(HistoricalMatch(
                            kickoff, str(row["home_team_id"]), str(row["away_team_id"]),
                            int(row["home_score"]), int(row["away_score"]), competition,
                        ))
                        continue
                except ValueError:
                    pass

            if len(training) >= 10:
                fixture = Match(
                    match_id=match_id,
                    competition_id=competition,
                    home_team_id=str(row["home_team_id"]),
                    away_team_id=str(row["away_team_id"]),
                    kickoff=kickoff,
                    status="scheduled",
                    home_team_name=team_names.get(str(row["home_team_id"])),
                    away_team_name=team_names.get(str(row["away_team_id"])),
                )
                league_home = sum(item.home_goals for item in training) / len(training)
                league_away = sum(item.away_goals for item in training) / len(training)
                result = engine.analyze(
                    fixture, training,
                    league_home_goals=league_home,
                    league_away_goals=league_away,
                )
                probabilities = result.probabilities
                if (
                    result.ready
                    and result.expected_goals_home is not None
                    and result.expected_goals_away is not None
                    and probabilities is not None
                ):
                    batch.append((
                        match_id,
                        model_version,
                        (kickoff - timedelta(minutes=5)).isoformat(),
                        result.expected_goals_home,
                        result.expected_goals_away,
                        {
                            "home_win": probabilities.home_win,
                            "draw": probabilities.draw,
                            "away_win": probabilities.away_win,
                            "raw_home_win": probabilities.home_win,
                            "raw_draw": probabilities.draw,
                            "raw_away_win": probabilities.away_win,
                            "prediction_origin": "walk_forward_reconstruction",
                        },
                    ))

            # The target score enters the training prefix only after its own forecast.
            training.append(HistoricalMatch(
                kickoff, str(row["home_team_id"]), str(row["away_team_id"]),
                int(row["home_score"]), int(row["away_score"]), competition,
            ))

        inserted += store.upsert_model_predictions_batch(batch)
    return inserted
