"""Run the isolated multifactor challenger against the baseline on matched fixtures."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ub200_intelligence.challenger_backtest import rolling_goal_rate_backtest
from ub200_intelligence.providers.football_data import FREE_TIER_COMPETITIONS
from ub200_intelligence.storage import SQLiteStore
from ub200_intelligence.postgres_store import open_store


_METRICS = (
    "mae", "rmse", "poisson_nll",
)


def _weighted_summary(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """Weight each league/season by paired fixtures; never average means equally."""
    total = sum(int(row["compared_fixtures"]) for row in reports)
    result: dict[str, Any] = {"compared_fixtures": total}
    for metric in _METRICS:
        for model in ("baseline", "challenger"):
            key = f"{model}_{metric}"
            eligible = [
                row for row in reports
                if row.get(key) is not None and int(row["compared_fixtures"]) > 0
            ]
            denominator = sum(int(row["compared_fixtures"]) for row in eligible)
            result[key] = (
                sum(float(row[key]) * int(row["compared_fixtures"]) for row in eligible)
                / denominator
                if denominator else None
            )
        base = result[f"baseline_{metric}"]
        challenger = result[f"challenger_{metric}"]
        result[f"{metric}_improvement"] = (
            base - challenger if base is not None and challenger is not None else None
        )
    return result


def main() -> int:
    database = Path(os.getenv("UB200_DB_PATH", "data/ub200_intelligence.db"))
    if os.getenv("UB200_DATABASE_URL", "").strip():
        store = open_store()
    else:
        if not database.exists():
            print(f"BASE ABSENTE — {database}")
            return 2
        store = SQLiteStore(database)
    as_of = datetime.now(timezone.utc)
    factors = (
        "combined", "xg", "shots", "shots_on_target", "big_chances",
        "corners", "fouls", "cards", "dangerous_attacks",
    )
    factor_reports: dict[str, list[dict[str, Any]]] = {
        factor: [] for factor in factors
    }
    factor_holdout_reports: dict[str, list[dict[str, Any]]] = {
        factor: [] for factor in factors
    }
    data_diagnostics: dict[str, dict[str, Any]] = {}
    for competition in FREE_TIER_COMPETITIONS:
        history = store.load_history(competition, before=as_of)
        if not history:
            continue
        team_ids = sorted({
            team_id
            for match in history
            for team_id in (match.home_team_id, match.away_team_id)
        })
        advanced_history = store.load_advanced_history(team_ids, before=as_of)
        competition_advanced = [
            row for row in advanced_history
            if row.competition_id in {competition, f"11footy:{competition}"}
        ]
        seasons = sorted({
            f"{(row.kickoff.year if row.kickoff.month >= 8 else row.kickoff.year - 1)}/"
            f"{str((row.kickoff.year if row.kickoff.month >= 8 else row.kickoff.year - 1) + 1)[-2:]}"
            for row in history
        })
        latest_season = seasons[-1] if seasons else None
        baseline_cache = {}
        baseline_keys = {
            (
                row.kickoff.astimezone(timezone.utc),
                row.home_team_id, row.away_team_id,
            )
            for row in history
        }
        advanced_keys = {
            (
                row.kickoff.astimezone(timezone.utc),
                row.home_team_id, row.away_team_id,
            )
            for row in competition_advanced
        }
        factor_fields = {
            "xg": ("home_xg", "away_xg"),
            "shots": ("home_shots", "away_shots"),
            "shots_on_target": ("home_shots_on_target", "away_shots_on_target"),
            "big_chances": ("home_big_chances", "away_big_chances"),
            "corners": ("home_corners", "away_corners"),
            "fouls": ("home_fouls", "away_fouls"),
            "cards": ("home_yellow_cards", "away_yellow_cards"),
            "dangerous_attacks": ("home_dangerous_attacks", "away_dangerous_attacks"),
        }
        data_diagnostics[competition] = {
            "baseline_finished_matches": len(history),
            "advanced_rows": len(competition_advanced),
            "paired_exact_fixture_keys": len(baseline_keys & advanced_keys),
            "field_pair_coverage": {
                factor: sum(
                    getattr(row, home_field) is not None
                    and getattr(row, away_field) is not None
                    for row in competition_advanced
                )
                for factor, (home_field, away_field) in factor_fields.items()
            },
        }
        print(
            f"CHALLENGER DATA — {competition}: historiques={len(history)} ; "
            f"statistiques_avancées={len(competition_advanced)} ; "
            f"holdout={latest_season or 'indisponible'}"
        )
        for factor in factors:
            rolling_report = rolling_goal_rate_backtest(
                history,
                competition_advanced,
                competition_id=competition,
                min_training_matches=int(os.getenv("UB200_BACKTEST_MIN_TRAIN", "30")),
                target_season=None,
                factor=factor,
                baseline_cache=baseline_cache,
            )
            rolling_payload = rolling_report.to_dict()
            rolling_payload["factor"] = factor
            rolling_payload["season"] = "all"
            factor_reports[factor].append(rolling_payload)
            if latest_season is not None:
                holdout_report = rolling_goal_rate_backtest(
                    history,
                    competition_advanced,
                    competition_id=competition,
                    min_training_matches=int(os.getenv("UB200_BACKTEST_MIN_TRAIN", "30")),
                    target_season=latest_season,
                    factor=factor,
                    baseline_cache=baseline_cache,
                )
                holdout_payload = holdout_report.to_dict()
                holdout_payload["factor"] = factor
                holdout_payload["season"] = latest_season
                factor_holdout_reports[factor].append(holdout_payload)

    # Keep the historical combined-challenger fields stable for existing validators.
    reports = factor_reports["combined"]
    factor_summaries = {
        factor: _weighted_summary(rows)
        for factor, rows in factor_reports.items()
    }
    factor_holdout_summaries = {
        factor: _weighted_summary(rows)
        for factor, rows in factor_holdout_reports.items()
    }
    factor_totals = {
        factor: {
            "challenger_predictions": sum(
                int(row["challenger_predictions"]) for row in rows
            ),
            "compared_fixtures": sum(
                int(row["compared_fixtures"]) for row in rows
            ),
            "baseline_abstentions": sum(
                int(row["baseline_abstentions_on_challenger_cohort"]) for row in rows
            ),
        }
        for factor, rows in factor_reports.items()
    }
    total_predictions = sum(int(row["challenger_predictions"]) for row in reports)
    total_compared = sum(int(row["compared_fixtures"]) for row in reports)
    output = {
        "database": str(database),
        "as_of_utc": as_of.isoformat(),
        "method": "strict_rolling_origin_same_fixture_individual_factor_ablation_by_european_season",
        "season_convention": "1 August to 31 July; each target season is evaluated separately while strictly earlier completed matches remain eligible for training.",
        "factors": list(factors),
        "data_diagnostics": data_diagnostics,
        "reports": reports,
        "by_competition_and_season": reports,
        "weighted_summary": factor_summaries["combined"],
        "factor_reports": factor_reports,
        "factor_holdout_reports": factor_holdout_reports,
        "factor_summaries": factor_summaries,
        "factor_holdout_summaries": factor_holdout_summaries,
        "factor_totals": factor_totals,
        "total_challenger_predictions": total_predictions,
        "total_compared_fixtures": total_compared,
        "total_baseline_abstentions": sum(
            int(row["baseline_abstentions_on_challenger_cohort"]) for row in reports
        ),
        "total_advanced_score_mismatches": sum(
            int(row["advanced_score_mismatches"]) for row in reports
        ),
        "total_baseline_duplicate_fixtures": sum(
            int(row["baseline_duplicate_fixtures"]) for row in reports
        ),
        "total_advanced_duplicate_fixtures": sum(
            int(row["advanced_duplicate_fixtures"]) for row in reports
        ),
        "roi": None,
        "roi_note": (
            "Non calculé : aucune cote historique horodatée pré-match "
            "n'est utilisée dans cette évaluation."
        ),
        "promotion_rule": (
            "Aucun facteur ne doit être activé automatiquement. Chaque facteur isolé "
            "doit améliorer MAE, RMSE et Poisson NLL sur un holdout chronologique, "
            "avec couverture suffisante dans plusieurs compétitions et sans régression."
        ),
    }
    report_text = json.dumps(output, ensure_ascii=False, indent=2)
    report_path = os.getenv("UB200_CHALLENGER_REPORT_PATH", "").strip()
    if report_path:
        target = Path(report_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(report_text + "\n", encoding="utf-8")
    print(report_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
