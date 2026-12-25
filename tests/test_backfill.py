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
