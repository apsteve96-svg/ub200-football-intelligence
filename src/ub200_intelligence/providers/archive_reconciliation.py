"""Strict reconciliation of CC0 OpenFootball archives with UB200 competitions."""
from __future__ import annotations

import hashlib
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from ..domain import Match
from ..identity import normalize_team_name
from .public_datasets import PublicMatch

OPENFOOTBALL_TO_UB200_COMPETITIONS = {
    "PL": "PL",
    "ELC": "ELC",
    "BL1": "BL1",
    "SA": "SA",
    "PD": "PD",
    "FL1": "FL1",
    "DED": "DED",
    "PPL": "PPL",
    "BSA": "BSA",
}


def _team_index(store: Any) -> tuple[dict[str, str], set[str], dict[str, str]]:
    """Only unique exact names attached to football-data.org IDs can be resolved."""
    with store.connect() as con:
        rows = con.execute(
            "SELECT team_id,team_name FROM teams WHERE team_id LIKE 'fd:%'"
        ).fetchall()
    grouped: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        key = normalize_team_name(str(row["team_name"]))
        if key:
            grouped[key].add(str(row["team_id"]))
    resolved = {name: next(iter(ids)) for name, ids in grouped.items() if len(ids) == 1}
    ambiguous = {name for name, ids in grouped.items() if len(ids) > 1}
    canonical_names = {str(row["team_id"]): str(row["team_name"]) for row in rows}
    return resolved, ambiguous, canonical_names


def reconcile_openfootball_records(
    store: Any,
    records: list[PublicMatch],
    *,
    season: str,
) -> dict[str, Any]:
    """Map only exact, unique team names and unambiguous score/date fixtures.

    Existing canonical football-data.org team IDs are required. No fuzzy matching,
    guessed provider IDs, or automatic cross-competition matching is permitted.
    """
    team_ids, ambiguous_teams, canonical_team_names = _team_index(store)
    by_competition: dict[str, list[dict[str, Any]]] = defaultdict(list)
    with store.connect() as con:
        for code in OPENFOOTBALL_TO_UB200_COMPETITIONS.values():
            rows = con.execute(
                """SELECT match_id,home_team_id,away_team_id,kickoff,status,
                          home_score,away_score
                   FROM matches WHERE competition_id=?""",
                (code,),
            ).fetchall()
            for row in rows:
                by_competition[code].append(dict(row))

    report: dict[str, Any] = {
        "season": season,
        "records_seen": len(records),
        "finished_records": 0,
        "imported": 0,
        "matched_existing": 0,
        "duplicate": 0,
        "unmapped_competition": 0,
        "unmatched_team": 0,
        "ambiguous_team": 0,
        "ambiguous_fixture": 0,
        "date_mismatch": 0,
        "score_conflict": 0,
        "not_finished": 0,
        "competitions": {},
    }
    imports: list[Match] = []
    archive_audit: list[dict[str, Any]] = []
    for record in records:
        source_competition = str(record.match.competition_id).partition(":")[2]
        target_competition = OPENFOOTBALL_TO_UB200_COMPETITIONS.get(source_competition)
        outcome = "skipped"
        details: dict[str, Any] = {
            "source_match_id": record.match.match_id,
            "source_competition": record.match.competition_id,
            "target_competition": target_competition,
            "home_name": record.match.home_team_name,
            "away_name": record.match.away_team_name,
            "kickoff": record.match.kickoff.isoformat(),
            "home_score": record.match.home_score,
            "away_score": record.match.away_score,
        }
        if target_competition is None:
            report["unmapped_competition"] += 1
            outcome = "unmapped_competition"
        elif record.match.home_score is None or record.match.away_score is None:
            report["not_finished"] += 1
            outcome = "not_finished"
        else:
            report["finished_records"] += 1
            home_name = normalize_team_name(record.match.home_team_name or "")
            away_name = normalize_team_name(record.match.away_team_name or "")
            if home_name in ambiguous_teams or away_name in ambiguous_teams:
                report["ambiguous_team"] += 1
                outcome = "ambiguous_team"
            elif home_name not in team_ids or away_name not in team_ids:
                report["unmatched_team"] += 1
                outcome = "unmatched_team"
            else:
                home_id, away_id = team_ids[home_name], team_ids[away_name]
                day = record.match.kickoff.astimezone(timezone.utc).date().isoformat()
                candidates = []
                for existing in by_competition[target_competition]:
                    try:
                        existing_day = datetime.fromisoformat(str(existing["kickoff"])).date().isoformat()
                    except ValueError:
                        continue
                    if (
                        existing_day == day
                        and existing["home_team_id"] == home_id
                        and existing["away_team_id"] == away_id
                    ):
                        candidates.append(existing)
                nearby = []
                for existing in by_competition[target_competition]:
                    if (
                        existing["home_team_id"] == home_id
                        and existing["away_team_id"] == away_id
                    ):
                        try:
                            existing_day = datetime.fromisoformat(str(existing["kickoff"])).date()
                        except ValueError:
                            continue
                        if abs((existing_day - datetime.fromisoformat(day).date()).days) == 1:
                            nearby.append(existing)
                if len(candidates) > 1:
                    report["ambiguous_fixture"] += 1
                    outcome = "ambiguous_fixture"
                elif not candidates and nearby:
                    report["date_mismatch"] += 1
                    outcome = "date_mismatch"
                elif candidates:
                    existing = candidates[0]
                    old_home, old_away = existing["home_score"], existing["away_score"]
                    new_home, new_away = record.match.home_score, record.match.away_score
                    if old_home is not None and old_away is not None:
                        if (int(old_home), int(old_away)) != (new_home, new_away):
                            report["score_conflict"] += 1
                            outcome = "score_conflict"
                        else:
                            report["matched_existing"] += 1
                            report["duplicate"] += 1
                            outcome = "matched_existing_same_score"
                    else:
                        home_display = canonical_team_names.get(home_id, home_name)
                        away_display = canonical_team_names.get(away_id, away_name)
                        imports.append(Match(
                            match_id=str(existing["match_id"]),
                            competition_id=target_competition,
                            home_team_id=home_id, away_team_id=away_id,
                            kickoff=datetime.fromisoformat(str(existing["kickoff"])),
                            status="finished", home_score=new_home, away_score=new_away,
                            home_team_name=home_display, away_team_name=away_display,
                        ))
                        existing["home_score"], existing["away_score"] = new_home, new_away
                        existing["status"] = "finished"
                        report["matched_existing"] += 1
                        outcome = "filled_existing_result"
                else:
                    digest = hashlib.sha256(
                        f"{target_competition}|{record.match.match_id}".encode("utf-8")
                    ).hexdigest()[:24]
                    canonical_id = f"archive:openfootball:{digest}"
                    imports.append(Match(
                        match_id=canonical_id,
                        competition_id=target_competition,
                        home_team_id=home_id, away_team_id=away_id,
                        kickoff=record.match.kickoff,
                        status="finished",
                        home_score=record.match.home_score,
                        away_score=record.match.away_score,
                        home_team_name=canonical_team_names.get(home_id, home_name),
                        away_team_name=canonical_team_names.get(away_id, away_name),
                    ))
                    new_row = {
                        "match_id": canonical_id,
                        "home_team_id": home_id,
                        "away_team_id": away_id,
                        "kickoff": record.match.kickoff.isoformat(),
                        "status": "finished",
                        "home_score": record.match.home_score,
                        "away_score": record.match.away_score,
                    }
                    by_competition[target_competition].append(new_row)
                    report["imported"] += 1
                    outcome = "imported"
        details["decision"] = outcome
        details["source_url"] = record.source_url
        archive_audit.append({
            "dataset": "openfootball-json-reconciliation",
            "record_id": f"{season}:{record.match.match_id}",
            "source_key": record.source_url,
            "payload": details,
        })
        comp = target_competition or source_competition or "unknown"
        summary = report["competitions"].setdefault(comp, {
            "seen": 0, "finished": 0, "imported": 0, "matched_existing": 0,
            "unmatched_team": 0, "ambiguous_team": 0, "ambiguous_fixture": 0,
            "score_conflict": 0, "date_mismatch": 0, "not_finished": 0,
        })
        summary["seen"] += 1
        if record.match.home_score is not None and record.match.away_score is not None:
            summary["finished"] += 1
        if outcome == "imported":
            summary["imported"] += 1
        elif outcome in {"matched_existing_same_score", "filled_existing_result"}:
            summary["matched_existing"] += 1
        elif outcome in {"unmatched_team", "ambiguous_team", "ambiguous_fixture", "date_mismatch", "score_conflict", "not_finished"}:
            summary[outcome] += 1

    if imports:
        store.upsert_matches(imports)
    if archive_audit:
        store.upsert_legacy_archive_records(archive_audit)
    report["canonical_rows_written"] = len(imports)
    return report
