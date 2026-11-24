"""Idempotent settlement of stored football selections against final scores.

Model-only picks are evaluated for hit-rate reporting. Profit/ROI is recorded only
when a real decimal bookmaker price was captured before kickoff.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

from .storage import SQLiteStore


def evaluate(market: str, selection: str, home: int, away: int) -> bool | None:
    total = home + away
    if market == "1X2":
        return {"1": home > away, "N": home == away, "2": home < away}.get(selection)
    if market == "double_chance":
        return {"1X": home >= away, "X2": away >= home, "12": home != away}.get(selection)
    if market == "BTTS":
        return {"Oui": home > 0 and away > 0, "Non": home == 0 or away == 0}.get(selection)
    if market == "total_goals" or market in {"home_team_goals", "away_team_goals"}:
        score = total if market == "total_goals" else home if market == "home_team_goals" else away
        parts = selection.split()
        if len(parts) != 2 or parts[0] not in {"Over", "Under"}:
            return None
        try:
            line = float(parts[1])
        except ValueError:
            return None
        return score > line if parts[0] == "Over" else score < line
    if market == "combo":
        outcomes = {
            "BTTS Oui + Over 2.5": home > 0 and away > 0 and total >= 3,
            "BTTS Non + Under 2.5": (home == 0 or away == 0) and total <= 2,
            "1 + Over 1.5": home > away and total >= 2,
            "2 + Over 1.5": away > home and total >= 2,
        }
        return outcomes.get(selection)
    return None


def settle_pending(store: SQLiteStore) -> dict[str, int | float]:
    """Settle only finished matches. Repeated calls do not double count."""
    with store.connect() as con:
        con.execute(
            """CREATE TABLE IF NOT EXISTS selection_settlements (
                selection_date TEXT NOT NULL, match_id TEXT NOT NULL,
                model_version TEXT NOT NULL, market TEXT NOT NULL, selection TEXT NOT NULL,
                outcome TEXT NOT NULL, home_score INTEGER NOT NULL, away_score INTEGER NOT NULL,
                settled_at TEXT NOT NULL, offered_odds REAL, profit_units REAL,
                PRIMARY KEY(selection_date, match_id, model_version, market, selection)
            )"""
        )
        rows = con.execute(
            """SELECT s.selection_date,s.match_id,s.model_version,s.market,s.selection,
                      s.offered_odds,m.home_score,m.away_score
               FROM daily_selections s JOIN matches m ON m.match_id=s.match_id
               WHERE lower(m.status)='finished' AND m.home_score IS NOT NULL
                 AND m.away_score IS NOT NULL
                 AND s.status IN ('model_only_no_bookmaker_odds','pending')"""
        ).fetchall()
        settled = won = lost = priced = 0
        for row in rows:
            result = evaluate(row["market"], row["selection"], row["home_score"], row["away_score"])
            if result is None:
                continue
            outcome = "won" if result else "lost"
            odds = row["offered_odds"]
            profit = (float(odds) - 1.0) if result else -1.0 if odds is not None else None
            if odds is None:
                profit = None
            con.execute(
                """INSERT OR IGNORE INTO selection_settlements
                   (selection_date,match_id,model_version,market,selection,outcome,
                    home_score,away_score,settled_at,offered_odds,profit_units)
                   VALUES (?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP,?,?)""",
                (row["selection_date"],row["match_id"],row["model_version"],row["market"],
                 row["selection"],outcome,row["home_score"],row["away_score"],odds,profit),
            )
            con.execute(
                """UPDATE daily_selections SET status=?
                   WHERE selection_date=? AND match_id=? AND model_version=? AND market=? AND selection=?""",
                (outcome,row["selection_date"],row["match_id"],row["model_version"],row["market"],row["selection"]),
            )
            settled += 1
            won += int(result)
            lost += int(not result)
            priced += int(odds is not None)
        aggregate = con.execute(
            """SELECT COUNT(*) AS n, SUM(outcome='won') AS wins,
                      SUM(CASE WHEN offered_odds IS NOT NULL THEN profit_units ELSE 0 END) AS pnl,
                      SUM(CASE WHEN offered_odds IS NOT NULL THEN 1 ELSE 0 END) AS priced_n
               FROM selection_settlements"""
        ).fetchone()
    n = int(aggregate["n"] or 0)
    wins = int(aggregate["wins"] or 0)
    priced_n = int(aggregate["priced_n"] or 0)
    pnl = float(aggregate["pnl"] or 0.0)
    return {
        "newly_settled": settled, "new_wins": won, "new_losses": lost,
        "total_settled": n, "hit_rate": wins / n if n else 0.0,
        "priced_selections": priced_n, "profit_units": pnl,
        "roi_percent": (pnl / priced_n * 100.0) if priced_n else 0.0,
    }


def report_by_market(store: SQLiteStore) -> list[dict[str, Any]]:
    with store.connect() as con:
        exists = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='selection_settlements'"
        ).fetchone()
        if not exists:
            return []
        rows = con.execute(
            """SELECT market, COUNT(*) AS settled,
                      SUM(outcome='won') AS wins,
                      SUM(CASE WHEN offered_odds IS NOT NULL THEN 1 ELSE 0 END) AS priced,
                      SUM(CASE WHEN offered_odds IS NOT NULL THEN profit_units ELSE 0 END) AS pnl
               FROM selection_settlements GROUP BY market ORDER BY market"""
        ).fetchall()
    return [
        {"market": r["market"], "settled": int(r["settled"]),
         "wins": int(r["wins"] or 0), "hit_rate": (int(r["wins"] or 0) / int(r["settled"])),
         "priced": int(r["priced"] or 0), "profit_units": float(r["pnl"] or 0.0)}
        for r in rows
    ]
