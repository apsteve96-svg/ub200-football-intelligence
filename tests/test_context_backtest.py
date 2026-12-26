from datetime import datetime, timedelta, timezone

from ub200_intelligence.context_backtest import PairedForecast, evaluate_context_challenger


def dataset(n=600):
    start = datetime(2024, 1, 1, tzinfo=timezone.utc)
    rows = []
    for i in range(n):
        outcome = "H" if i % 2 == 0 else "A"
        baseline = (0.45, 0.20, 0.35) if outcome == "H" else (0.35, 0.20, 0.45)
        context = (0.65, 0.15, 0.20) if outcome == "H" else (0.20, 0.15, 0.65)
        rows.append(PairedForecast(
            match_id=f"m{i}", competition_id=f"L{i % 3}",
            kickoff=start + timedelta(days=i), issued_at=start + timedelta(days=i, hours=-2),
            outcome=outcome, baseline=baseline, context=context,
        ))
    return rows


def test_context_challenger_is_compared_on_future_holdout():
    result = evaluate_context_challenger(dataset())
    assert result["status"] == "challenger_passed"
    assert result["validation_matches"] == 180
    assert result["activation_allowed"] is False


def test_insufficient_history_abstains():
    result = evaluate_context_challenger(dataset(100))
    assert result["status"] == "insufficient_evidence"


def test_forecast_after_kickoff_is_rejected():
    start = datetime(2024, 1, 1, tzinfo=timezone.utc)
    try:
        PairedForecast("x", "PL", start, start + timedelta(hours=1), "H",
                       (0.5, 0.2, 0.3), (0.5, 0.2, 0.3))
        assert False
    except ValueError:
        pass
