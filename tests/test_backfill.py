from datetime import datetime, timedelta, timezone
import json

from ub200_intelligence.backfill import backfill_walk_forward_predictions
from ub200_intelligence.domain import Match
from ub200_intelligence.storage import SQLiteStore


def test_walk_forward_backfill_uses_only_pre_kickoff_history_and_is_idempotent(tmp_path):
    store = SQLiteStore(tmp_path / "backfill.sqlite")
    teams = ("Alpha", "Bravo", "Charlie", "Delta")
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    matches = []
    index = 0
    for _cycle in range(4):
        for home_index in range(len(teams)):
            for away_index in range(len(teams)):
                if home_index == away_index:
                    continue
                kickoff = start + timedelta(days=7 * index)
                matches.append(Match(
                    f"match-{index}", "PL",
                    teams[home_index], teams[away_index], kickoff,
                    status="finished",
                    home_score=(index * 3 + home_index) % 4,
                    away_score=(index * 5 + away_index) % 3,
                    home_team_name=teams[home_index],
                    away_team_name=teams[away_index],
                ))
                index += 1

    cutoff = datetime(2026, 12, 27, tzinfo=timezone.utc)
    future = Match(
        "future-finished", "PL", "Alpha", "Bravo",
        datetime(2026, 12, 30, tzinfo=timezone.utc),
        status="finished", home_score=2, away_score=0,
        home_team_name="Alpha", away_team_name="Bravo",
    )
    store.upsert_matches([*matches, future])

    inserted = backfill_walk_forward_predictions(
        store, ["PL"], model_version="goals-only-v2", before=cutoff,
    )
    assert inserted > 0

    with store.connect() as con:
        rows = con.execute(
            """SELECT mp.match_id,mp.generated_at,mp.probabilities_json,m.kickoff
               FROM model_predictions mp JOIN matches m ON m.match_id=mp.match_id
               WHERE mp.model_version=?""",
            ("goals-only-v2",),
        ).fetchall()
    assert rows
    assert all(
        datetime.fromisoformat(row["generated_at"])
        < datetime.fromisoformat(row["kickoff"])
        for row in rows
    )
    assert "future-finished" not in {row["match_id"] for row in rows}
    assert all(
        json.loads(row["probabilities_json"])["prediction_origin"]
        == "walk_forward_reconstruction"
        for row in rows
    )
    assert backfill_walk_forward_predictions(
        store, ["PL"], model_version="goals-only-v2", before=cutoff,
    ) == 0


def test_backfill_withholds_every_fixture_on_the_same_utc_day(tmp_path):
    teams = ("Alpha", "Bravo", "Charlie", "Delta")
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    history = []
    index = 0
    for _cycle in range(4):
        for home_index in range(4):
            for away_index in range(4):
                if home_index == away_index:
                    continue
                history.append(Match(
                    f"prior-{index}", "PL",
                    teams[home_index], teams[away_index],
                    start + timedelta(days=7 * index),
                    status="finished",
                    home_score=(index * 3 + home_index) % 4,
                    away_score=(index * 5 + away_index) % 3,
                    home_team_name=teams[home_index],
                    away_team_name=teams[away_index],
                ))
                index += 1
    shared_kickoff = start + timedelta(days=7 * 48, hours=14)
    target_a = Match(
        "same-a", "PL", "Alpha", "Bravo", shared_kickoff,
        status="finished", home_score=0, away_score=0,
        home_team_name="Alpha", away_team_name="Bravo",
    )
    target_b = Match(
        "same-b", "PL", "Charlie", "Delta", shared_kickoff + timedelta(hours=6),
        status="finished", home_score=2, away_score=1,
        home_team_name="Charlie", away_team_name="Delta",
    )
    target_c = Match(
        "same-c", "PL", "Alpha", "Charlie",
        shared_kickoff + timedelta(hours=8),
        status="finished", home_score=1, away_score=2,
        home_team_name="Alpha", away_team_name="Charlie",
    )
    before = shared_kickoff + timedelta(days=1)
    second_predictions = []
    third_predictions = []

    for run_index, first_score in enumerate(((0, 0), (4, 0))):
        store = SQLiteStore(tmp_path / f"same-day-{run_index}.sqlite")
        altered_a = Match(
            target_a.match_id, target_a.competition_id,
            target_a.home_team_id, target_a.away_team_id, target_a.kickoff,
            status="finished", home_score=first_score[0], away_score=first_score[1],
            home_team_name=target_a.home_team_name,
            away_team_name=target_a.away_team_name,
        )
        store.upsert_matches([*history, altered_a, target_b, target_c])
        assert backfill_walk_forward_predictions(
            store, ["PL"], model_version="same-kickoff-v1", before=before,
        ) > 0
        with store.connect() as con:
            row = con.execute(
                """SELECT expected_home_goals,expected_away_goals,probabilities_json
                   FROM model_predictions
                   WHERE match_id='same-b' AND model_version='same-kickoff-v1'"""
            ).fetchone()
            later_row = con.execute(
                """SELECT expected_home_goals,expected_away_goals,probabilities_json
                   FROM model_predictions
                   WHERE match_id='same-c' AND model_version='same-kickoff-v1'"""
            ).fetchone()
        assert row is not None
        assert later_row is not None
        second_predictions.append((
            row["expected_home_goals"],
            row["expected_away_goals"],
            row["probabilities_json"],
        ))
        third_predictions.append((
            later_row["expected_home_goals"],
            later_row["expected_away_goals"],
            later_row["probabilities_json"],
        ))

    assert second_predictions[0] == second_predictions[1]
    assert third_predictions[0] == third_predictions[1]
