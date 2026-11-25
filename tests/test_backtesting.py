from datetime import datetime, timedelta, timezone

from ub200_intelligence.backtesting import rolling_backtest
from ub200_intelligence.features import HistoricalMatch


def _history(count=120):
    start = datetime(2024, 1, 1, tzinfo=timezone.utc)
    teams = [f"team-{i}" for i in range(10)]
    rows = []
    for i in range(count):
        home = teams[i % len(teams)]
        away = teams[(i * 3 + 1) % len(teams)]
        if home == away:
            away = teams[(i * 3 + 2) % len(teams)]
        # A deterministic but varied historical score sequence.
        hg = (i * 7 + i // 3) % 4
        ag = (i * 5 + i // 7) % 3
        rows.append(HistoricalMatch(
            kickoff=start + timedelta(days=i),
            home_team_id=home,
            away_team_id=away,
            home_goals=hg,
            away_goals=ag,
            competition_id="league-a",
        ))
    return rows


def test_rolling_backtest_returns_metrics_and_counts_abstentions():
    report = rolling_backtest(
        _history(), competition_id="league-a", min_training_matches=30
    )
    assert report.evaluated > 0
    assert report.abstained > 0
    assert 0 <= report.accuracy_1x2 <= 1
    assert report.brier_1x2 >= 0
    assert report.log_loss_1x2 >= 0
    assert report.brier_over_25 >= 0
    assert report.log_loss_over_25 >= 0
    assert report.baseline_log_loss_1x2 >= 0
    assert report.log_loss_improvement_vs_baseline is not None


def test_rolling_backtest_never_uses_other_competitions():
    rows = _history(40)
    report = rolling_backtest(
        rows, competition_id="missing", min_training_matches=1
    )
    assert report.evaluated == 0
    assert report.abstained == 0
    assert report.accuracy_1x2 is None
