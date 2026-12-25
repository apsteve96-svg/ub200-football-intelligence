"""Fail an 11footy run when imported xG never reaches the model's coverage gate."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def validate_reports(import_dir: str | Path, backtest_path: str | Path) -> dict[str, int]:
    import_root = Path(import_dir)
    total_imported = 0
    total_xg_values = 0
    for competition in ("PL", "PD", "SA", "BL1", "FL1"):
        path = import_root / f"import-{competition}.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("source") != "11footy":
            raise ValueError(f"{competition}: unexpected source")
        counts = payload.get("counts") or {}
        coverage = payload.get("field_coverage") or {}
        imported = int(counts.get("advanced_matches_imported", 0))
        home_xg = int(coverage.get("home_xg", 0))
        away_xg = int(coverage.get("away_xg", 0))
        xg_values = home_xg + away_xg
        if imported <= 0 or home_xg <= 0 or away_xg <= 0:
            raise ValueError(
                f"{competition}: incomplete paired match-level xG coverage "
                f"(home={home_xg}, away={away_xg})"
            )
        total_imported += imported
        total_xg_values += xg_values

    report = json.loads(Path(backtest_path).read_text(encoding="utf-8"))
    rows = report.get("reports") or []
    covered = sum(int(row.get("advanced_coverage_predictions", 0)) for row in rows)
    if not rows or covered <= 0:
        raise ValueError(
            "11footy import completed, but no evaluated prediction met the "
            "paired-xG history gate (at least five prior matches for both teams)"
        )
    return {
        "advanced_matches_imported": total_imported,
        "xg_field_values_imported": total_xg_values,
        "predictions_with_paired_xg_history": covered,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import-dir", default="reports")
    parser.add_argument("--backtest", default="reports/11footy-historical-backtest.json")
    args = parser.parse_args()
    result = validate_reports(args.import_dir, args.backtest)
    print("11FOOTY COVERAGE VALIDATED: " + json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
