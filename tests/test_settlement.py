from datetime import datetime, timezone

from ub200_intelligence.domain import Match
from ub200_intelligence.markets import MarketSelection
from ub200_intelligence.settlement import evaluate, report_by_market, settle_pending
from ub200_intelligence.storage import SQLiteStore


def test_market_settlement_matrix():
    assert evaluate("1X2", "1", 2, 0) is True
    assert evaluate("double_chance", "X2", 1, 1) is True
    assert evaluate("BTTS", "Non", 0, 2) is True
    assert evaluate("total_goals", "Over 1.5", 2, 0) is True
    assert evaluate("total_goals", "Under 2.5", 2, 1) is False
    assert evaluate("home_team_goals", "Under 1.5", 1, 2) is True
    assert evaluate("combo", "1 + Over 1.5", 2, 1) is True
    assert evaluate("unknown", "x", 1, 0) is None


def test_settlement_is_idempotent_and_never_invents_roi(tmp_path):
    store = SQLiteStore(tmp_path / "settlement.db")
    match = Match("fd:finished", "PL", "h", "a",
                  datetime(2026, 11, 20, tzinfo=timezone.utc),
                  status="finished", home_score=2, away_score=1,
                  home_team_name="Home", away_team_name="Away")
    store.upsert_matches([match])
    store.upsert_daily_selections(
        "2026-11-20", match.match_id, "test-v1", "2026-11-19T00:00:00+00:00",
        [MarketSelection("total_goals", "Over 1.5", .7, 1.43)]
    )
    first = settle_pending(store)
    second = settle_pending(store)
    assert first["newly_settled"] == 1
    assert first["new_wins"] == 1
    assert first["priced_selections"] == 0
    assert first["profit_units"] == 0
    assert second["newly_settled"] == 0
    assert report_by_market(store)[0]["hit_rate"] == 1.0


def test_priced_settlement_roi_uses_real_offered_price_only(tmp_path):
    store = SQLiteStore(tmp_path / "priced.db")
    match = Match("fd:priced", "PL", "h", "a",
                  datetime(2026, 11, 20, tzinfo=timezone.utc),
                  status="finished", home_score=0, away_score=1)
    store.upsert_matches([match])
    item = MarketSelection("1X2", "2", .6, 1.67, offered_odds=2.2)
    store.upsert_daily_selections(
        "2026-11-20", match.match_id, "test-v1", "2026-11-19T00:00:00+00:00", [item]
    )
    with store.connect() as con:
        assert con.execute("SELECT status FROM daily_selections").fetchone()["status"] == "pending"
    report = settle_pending(store)
    assert report["priced_selections"] == 1
    assert round(report["profit_units"], 2) == 1.2
    assert round(report["roi_percent"], 2) == 120.0



def test_refreshing_existing_selection_never_resets_a_settled_outcome(tmp_path):
    store = SQLiteStore(tmp_path / "settled-refresh.db")
    match = Match(
        "fd:refresh", "PL", "h", "a",
        datetime(2026, 11, 20, tzinfo=timezone.utc),
        status="finished", home_score=2, away_score=0,
    )
    store.upsert_matches([match])
    item = MarketSelection("total_goals", "Over 1.5", .7, 1.43)
    store.upsert_daily_selections(
        "2026-11-20", match.match_id, "test-v1",
        "2026-11-19T00:00:00+00:00", [item],
    )
    assert settle_pending(store)["newly_settled"] == 1
    store.upsert_daily_selections(
        "2026-11-20", match.match_id, "test-v1",
        "2026-11-20T12:00:00+00:00", [item],
    )
    with store.connect() as con:
        status = con.execute("SELECT status FROM daily_selections").fetchone()["status"]
    assert status == "won"
    assert settle_pending(store)["newly_settled"] == 0


def test_asian_handicap_half_goal_settlement():
    assert evaluate("asian_handicap", "1 -0.5", 2, 1) is True
    assert evaluate("asian_handicap", "1 -0.5", 1, 1) is False
    assert evaluate("asian_handicap", "2 +1.5", 1, 2) is True
    assert evaluate("asian_handicap", "2 +1.5", 3, 2) is True
    assert evaluate("asian_handicap", "1 +0.5", 0, 1) is False
    assert evaluate("asian_handicap", "1 0", 1, 1) is None
