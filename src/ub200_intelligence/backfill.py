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

    All fixtures on the same UTC date are withheld as one group. The generated_at timestamp is
    set five minutes before target kickoff; this is a deterministic walk-forward
    replay of the current goals-only engine, not a claim of historical publication.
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
                """SELECT match_id,home_team_id,away_team_id,kickoff,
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
        existing = {
            str(row["match_id"]): str(row["generated_at"])
            for row in existing_rows
        }
        ordered = []
        for row in rows:
            kickoff = datetime.fromisoformat(str(row["kickoff"]))
            if kickoff.tzinfo is None or kickoff.utcoffset() is None:
                kickoff = kickoff.replace(tzinfo=timezone.utc)
            kickoff = kickoff.astimezone(timezone.utc)
            if kickoff < cutoff:
                ordered.append((row, kickoff))

        training: list[HistoricalMatch] = []
        batch = []
        pending_groups: list[tuple[datetime, list[HistoricalMatch]]] = []
        cursor = 0
        while cursor < len(ordered):
            # Group every fixture on the same UTC date. Public archives may
            # publish only a date (or a synthetic noon time); withholding the
            # entire day prevents same-day result leakage across different kickoffs.
            group_day = ordered[cursor][1].date()
            group = []
            while cursor < len(ordered) and ordered[cursor][1].date() == group_day:
                group.append(ordered[cursor])
                cursor += 1
            group_start = group[0][1]
            group_end = max(kickoff for _row, kickoff in group)

            while pending_groups and pending_groups[0][0] <= group_start:
                _available_at, available_history = pending_groups.pop(0)
                training.extend(available_history)

            group_history: list[HistoricalMatch] = []
            for row, kickoff in group:
                match_id = str(row["match_id"])
                home_id = str(row["home_team_id"])
                away_id = str(row["away_team_id"])
                home_score = int(row["home_score"])
                away_score = int(row["away_score"])

                prior_generated_at = existing.get(match_id)
                already_valid = False
                if prior_generated_at:
                    try:
                        generated = datetime.fromisoformat(prior_generated_at)
                        if generated.tzinfo is None or generated.utcoffset() is None:
                            generated = generated.replace(tzinfo=timezone.utc)
                        already_valid = generated.astimezone(timezone.utc) < kickoff
                    except ValueError:
                        already_valid = False

                if not already_valid and len(training) >= 10:
                    fixture = Match(
                        match_id=match_id,
                        competition_id=competition,
                        home_team_id=home_id,
                        away_team_id=away_id,
                        kickoff=kickoff,
                        status="scheduled",
                        home_team_name=team_names.get(home_id),
                        away_team_name=team_names.get(away_id),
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

                group_history.append(HistoricalMatch(
                    kickoff, home_id, away_id, home_score, away_score, competition,
                ))

            # A result is not assumed available until three hours after kickoff.
            # This also withholds earlier-starting matches that may still be live.
            pending_groups.append((
                group_end + timedelta(hours=3), group_history,
            ))

        inserted += store.upsert_model_predictions_batch(batch)
    return inserted
