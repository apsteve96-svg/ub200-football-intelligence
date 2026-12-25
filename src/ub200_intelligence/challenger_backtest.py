"""Same-fixture rolling-origin evaluation of the experimental xG challenger."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import timezone
from math import lgamma, log
from typing import Iterable

from .advanced_features import AdvancedMatch
from .challenger import rolling_challenger_predictions
from .domain import Match
from .engine import FootballAnalysisEngine
from .features import HistoricalMatch


@dataclass(frozen=True, slots=True)
class GoalRateBacktestReport:
    competition_id: str
    season: str | None
    challenger_predictions: int
    advanced_score_mismatches: int
    baseline_duplicate_fixtures: int
    advanced_duplicate_fixtures: int
    compared_fixtures: int
    baseline_abstentions_on_challenger_cohort: int
    baseline_mae: float | None
    challenger_mae: float | None
    mae_improvement: float | None
    baseline_rmse: float | None
    challenger_rmse: float | None
    rmse_improvement: float | None
    baseline_poisson_nll: float | None
    challenger_poisson_nll: float | None
    poisson_nll_improvement: float | None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _poisson_nll(rate: float, observed: int) -> float:
    safe_rate = max(1e-9, rate)
    return safe_rate - observed * log(safe_rate) + lgamma(observed + 1)


def rolling_goal_rate_backtest(
    matches: Iterable[HistoricalMatch],
    advanced_matches: Iterable[AdvancedMatch],
    *,
    competition_id: str,
    min_training_matches: int = 30,
    target_season: str | None = None,
    factor: str = "combined",
    baseline_cache: dict[tuple[object, ...], tuple[float, float] | None] | None = None,
) -> GoalRateBacktestReport:
    """Compare baseline and challenger goal rates on the exact same fixtures.

    The challenger only emits predictions from strictly earlier advanced matches.
    Baseline predictions use the same target fixture and historical score prefix.
    Targets at identical kickoff timestamps never train one another. If an advanced
    row matches a baseline fixture but has a different scoreline, it is excluded
    from the challenger history and counted as a data-integrity mismatch.
    """
    if min_training_matches < 1:
        raise ValueError("min_training_matches must be positive")
    targets = sorted(
        (row for row in matches if row.competition_id == competition_id),
        key=lambda row: row.kickoff,
    )
    # European league season convention: season changes on 1 August.
    # All prior seasons remain in the training prefix; only target scoring is filtered.
    def season_label(kickoff) -> str:
        year = kickoff.year if kickoff.month >= 8 else kickoff.year - 1
        return f"{year}/{str(year + 1)[-2:]}"
    evaluation_targets = {
        (row.kickoff, row.home_team_id, row.away_team_id)
        for row in targets
        if target_season is None or season_label(row.kickoff) == target_season
    }
    def fixture_key(row: HistoricalMatch | AdvancedMatch) -> tuple[object, str, str]:
        return (
            row.kickoff.astimezone(timezone.utc),
            row.home_team_id,
            row.away_team_id,
        )

    baseline_groups: dict[tuple[object, str, str], list[HistoricalMatch]] = {}
    for row in targets:
        baseline_groups.setdefault(fixture_key(row), []).append(row)
    baseline_duplicate_keys = {
        key for key, group in baseline_groups.items() if len(group) > 1
    }
    # Remove ambiguous baseline identities from both the target cohort and the
    # historical training prefix; otherwise duplicate score rows would still
    # overweight the baseline even though the challenger excluded them.
    targets = [
        row for row in targets if fixture_key(row) not in baseline_duplicate_keys
    ]
    score_by_key = {
        key: (group[0].home_goals, group[0].away_goals)
        for key, group in baseline_groups.items()
        if len(group) == 1
    }

    advanced_groups: dict[tuple[object, str, str], list[AdvancedMatch]] = {}
    for row in advanced_matches:
        advanced_groups.setdefault(fixture_key(row), []).append(row)
    advanced_duplicate_keys = {
        key for key, group in advanced_groups.items() if len(group) > 1
    }
    advanced_rows: list[AdvancedMatch] = []
    advanced_score_mismatches = 0
    for key, group in advanced_groups.items():
        # Repeated provider rows are ambiguous even when their values happen to
        # match; do not let them overweight one fixture in model training.
        if key in advanced_duplicate_keys or key in baseline_duplicate_keys:
            continue
        row = group[0]
        baseline_score = score_by_key.get(key)
        if baseline_score is not None and baseline_score != (
            row.home_goals, row.away_goals,
        ):
            advanced_score_mismatches += 1
            continue
        advanced_rows.append(row)
    baseline_duplicate_fixtures = len(baseline_duplicate_keys)
    advanced_duplicate_fixtures = len(advanced_duplicate_keys)
    challenger_rows = rolling_challenger_predictions(
        advanced_rows, competition_id=competition_id, factor=factor,
    )
    candidate_by_key = {
        (
            row.match.kickoff,
            row.match.home_team_id,
            row.match.away_team_id,
        ): row.prediction
        for row in challenger_rows
    }

    engine = FootballAnalysisEngine()
    baseline_cache = baseline_cache if baseline_cache is not None else {}
    train: list[HistoricalMatch] = []
    paired_errors_baseline: list[float] = []
    paired_errors_challenger: list[float] = []
    baseline_squared: list[float] = []
    challenger_squared: list[float] = []
    baseline_nll: list[float] = []
    challenger_nll: list[float] = []
    baseline_abstentions = 0
    challenger_cohort = 0
    cursor = 0

    while cursor < len(targets):
        kickoff = targets[cursor].kickoff
        end = cursor + 1
        while end < len(targets) and targets[end].kickoff == kickoff:
            end += 1
        group = targets[cursor:end]

        for target in group:
            key = (target.kickoff, target.home_team_id, target.away_team_id)
            if key not in evaluation_targets:
                continue
            challenger = candidate_by_key.get(key)
            if challenger is None:
                continue
            challenger_cohort += 1
            if len(train) < min_training_matches:
                baseline_abstentions += 1
                continue

            cache_key = (
                competition_id, target.kickoff.astimezone(timezone.utc).isoformat(),
                target.home_team_id, target.away_team_id,
                len(train), train[-1].kickoff.astimezone(timezone.utc).isoformat(),
            )
            if cache_key not in baseline_cache:
                fixture = Match(
                    match_id=(
                        f"challenger-backtest:{competition_id}:"
                        f"{target.kickoff.isoformat()}:{target.home_team_id}:{target.away_team_id}"
                    ),
                    competition_id=competition_id,
                    home_team_id=target.home_team_id,
                    away_team_id=target.away_team_id,
                    kickoff=target.kickoff,
                    # Target result is withheld from the pre-match engine call.
                    status="scheduled",
                )
                league_home = sum(row.home_goals for row in train) / len(train)
                league_away = sum(row.away_goals for row in train) / len(train)
                baseline = engine.analyze(
                    fixture, train,
                    league_home_goals=league_home,
                    league_away_goals=league_away,
                )
                baseline_cache[cache_key] = (
                    (
                        baseline.expected_goals_home,
                        baseline.expected_goals_away,
                    )
                    if baseline.ready
                    and baseline.expected_goals_home is not None
                    and baseline.expected_goals_away is not None
                    else None
                )
            base_rates = baseline_cache[cache_key]
            if base_rates is None:
                baseline_abstentions += 1
                continue
            challenger_rates = (
                challenger.expected_goals_home,
                challenger.expected_goals_away,
            )
            observed = (target.home_goals, target.away_goals)
            for base_rate, challenger_rate, goals in zip(
                base_rates, challenger_rates, observed,
            ):
                paired_errors_baseline.append(abs(base_rate - goals))
                paired_errors_challenger.append(abs(challenger_rate - goals))
                baseline_squared.append((base_rate - goals) ** 2)
                challenger_squared.append((challenger_rate - goals) ** 2)
                baseline_nll.append(_poisson_nll(base_rate, goals))
                challenger_nll.append(_poisson_nll(challenger_rate, goals))

        # Strict chronological boundary: only now do same-time matches enter history.
        train.extend(group)
        cursor = end

    compared = len(paired_errors_baseline) // 2
    if not compared:
        return GoalRateBacktestReport(
            competition_id, target_season, challenger_cohort, advanced_score_mismatches,
            baseline_duplicate_fixtures, advanced_duplicate_fixtures,
            0, baseline_abstentions,
            None, None, None, None, None, None, None, None, None,
        )

    base_mae = sum(paired_errors_baseline) / len(paired_errors_baseline)
    challenger_mae = sum(paired_errors_challenger) / len(paired_errors_challenger)
    base_rmse = (sum(baseline_squared) / len(baseline_squared)) ** 0.5
    challenger_rmse = (sum(challenger_squared) / len(challenger_squared)) ** 0.5
    base_nll = sum(baseline_nll) / len(baseline_nll)
    challenger_nll = sum(challenger_nll) / len(challenger_nll)
    return GoalRateBacktestReport(
        competition_id, target_season, challenger_cohort, advanced_score_mismatches,
        baseline_duplicate_fixtures, advanced_duplicate_fixtures,
        compared, baseline_abstentions,
        base_mae, challenger_mae, base_mae - challenger_mae,
        base_rmse, challenger_rmse, base_rmse - challenger_rmse,
        base_nll, challenger_nll, base_nll - challenger_nll,
    )
