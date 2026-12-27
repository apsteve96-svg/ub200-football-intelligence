"""Read-only decision endpoint for modal outcome vs positive-value candidate."""
from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Any

from ub200_intelligence.storage import SQLiteStore

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ub200_intelligence.analyst_consensus import AnalystForecast, fit_analyst_consensus
from ub200_intelligence.features import HistoricalMatch
from ub200_intelligence.advanced_features import AdvancedMatch
from ub200_intelligence.specialist_analysts import build_specialist_panel
from ub200_intelligence.decision import Quote, build_decision

router = APIRouter()


class QuoteInput(BaseModel):
    market: str = Field(min_length=1, max_length=40)
    selection: str = Field(min_length=1, max_length=80)
    odds: float = Field(gt=1.0, le=1000.0)
    bookmaker: str = Field(min_length=1, max_length=80)
    captured_at: datetime


class DecisionInput(BaseModel):
    probabilities: dict[str, dict[str, float]]
    quotes: list[QuoteInput] = Field(default_factory=list, max_length=500)
    as_of: datetime | None = None
    sample_size: int = Field(ge=0, le=1000000)
    calibration_matches: int = Field(ge=0, le=1000000)
    ece: float | None = Field(default=None, ge=0, le=1)
    data_coverage: float = Field(ge=0, le=1)
    source_quality: float = Field(ge=0, le=1)
    data_age_minutes: float | None = Field(default=None, ge=0, le=100000)
    market_validation: dict[str, dict[str, float | int]] = Field(default_factory=dict)
    max_odds_age_minutes: int = Field(default=180, ge=1, le=1440)


@router.post("/decision/analyze")
def analyze_decision(payload: DecisionInput) -> dict[str, Any]:
    """Separate most likely result from value candidate; abstain if evidence weak."""
    try:
        as_of = payload.as_of or datetime.now(timezone.utc)
        quotes = [
            Quote(
                market=q.market, selection=q.selection, odds=q.odds,
                bookmaker=q.bookmaker, captured_at=q.captured_at,
            )
            for q in payload.quotes
        ]
        result = build_decision(
            payload.probabilities, quotes, as_of=as_of,
            sample_size=payload.sample_size,
            calibration_matches=payload.calibration_matches,
            ece=payload.ece, data_coverage=payload.data_coverage,
            source_quality=payload.source_quality,
            data_age_minutes=payload.data_age_minutes,
            market_validation=payload.market_validation,
            max_odds_age_minutes=payload.max_odds_age_minutes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        **result.to_dict(),
        "execution": {
            "enabled": False,
            "action": "none",
            "storage_mutation": False,
            "description": "Analyse uniquement : aucun pari n'est placé et aucune donnée n'est modifiée.",
        },
    }



class AnalystForecastInput(BaseModel):
    fixture_id: str = Field(min_length=1, max_length=120)
    kickoff: datetime
    issued_at: datetime
    analyst: str = Field(min_length=1, max_length=80)
    probabilities: tuple[float, float, float]
    outcome: str = Field(pattern="^(H|D|A)$")


class AnalystConsensusInput(BaseModel):
    forecasts: list[AnalystForecastInput] = Field(min_length=1, max_length=20000)
    minimum_fixtures: int = Field(default=200, ge=20, le=10000)
    minimum_validation_fixtures: int = Field(default=200, ge=20, le=10000)
    minimum_analyst_coverage: float = Field(default=0.60, ge=0.1, le=1.0)
    validation_fraction: float = Field(default=0.30, ge=0.1, le=0.5)


@router.post("/analysts/consensus/evaluate")
def evaluate_analyst_consensus(payload: AnalystConsensusInput) -> dict[str, Any]:
    """Fit specialist weights on older forecasts and score only the later holdout."""
    try:
        forecasts = [
            AnalystForecast(
                fixture_id=item.fixture_id,
                kickoff=item.kickoff,
                issued_at=item.issued_at,
                analyst=item.analyst,
                probabilities=item.probabilities,
                outcome=item.outcome,
            )
            for item in payload.forecasts
        ]
        result = fit_analyst_consensus(
            forecasts,
            minimum_fixtures=payload.minimum_fixtures,
            minimum_validation_fixtures=payload.minimum_validation_fixtures,
            minimum_analyst_coverage=payload.minimum_analyst_coverage,
            validation_fraction=payload.validation_fraction,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        **result.to_dict(),
        "activation_allowed": False,
        "execution_enabled": False,
        "notice": (
            "Poids calculés sur historique et évalués sur une période chronologique future. "
            "Ils restent candidats : aucune activation automatique en production."
        ),
    }



def _market_line_key(market: str, selection: str) -> str:
    """Separate independent totals/handicap lines before probability normalization."""
    if market in {"total_goals", "home_team_goals", "away_team_goals"}:
        match = re.search(r"(-?\d+(?:\.\d+)?)\s*$", selection)
        return f"{market}@{match.group(1)}" if match else market
    if market == "asian_handicap":
        match = re.search(r"^[12]\s+([+-]?\d+(?:\.\d+)?)$", selection)
        return f"{market}@{abs(float(match.group(1))):g}" if match else market
    return market


def analyze_stored_match(
    store: SQLiteStore, match_id: str, *, model_version: str,
    as_of: datetime | None = None, max_odds_age_minutes: int = 180,
) -> dict[str, Any]:
    """Build a read-only decision from persisted pre-match predictions, OOS evidence and bookmaker quotes."""
    now = as_of or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    with store.connect() as con:
        fixture = con.execute(
            "SELECT match_id,competition_id,kickoff,home_team_id,away_team_id,status "
            "FROM matches WHERE match_id=?", (match_id,),
        ).fetchone()
        if fixture is None:
            raise LookupError("match_not_found")
        kickoff = datetime.fromisoformat(str(fixture["kickoff"]))
        if kickoff.tzinfo is None or kickoff.utcoffset() is None:
            raise ValueError("fixture kickoff must be timezone-aware")
        prediction = con.execute(
            """SELECT generated_at,probabilities_json FROM model_predictions
               WHERE match_id=? AND model_version=? AND generated_at < ?
               ORDER BY generated_at DESC LIMIT 1""",
            (match_id, model_version, kickoff.isoformat()),
        ).fetchone()
        if getattr(store, "dialect", "sqlite") == "postgres":
            quote_table = con.execute(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema=current_schema() AND table_name=?",
                ("market_quote_snapshots",),
            ).fetchone()
        else:
            quote_table = con.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='market_quote_snapshots'"
            ).fetchone()
        quote_rows = (
            con.execute(
                """SELECT bookmaker,market,selection,odds,captured_at,line
                   FROM market_quote_snapshots
                   WHERE match_id=? AND captured_at<=?
                   ORDER BY captured_at DESC""",
                (match_id, now.astimezone(timezone.utc).isoformat()),
            ).fetchall()
            if quote_table else []
        )
        source_scope = (
            match_id, str(fixture["home_team_id"]), str(fixture["away_team_id"]),
            f"{match_id}:%", f"%:{fixture['home_team_id']}", f"%:{fixture['away_team_id']}",
            now.astimezone(timezone.utc).isoformat(),
        )
        source_filter = (
            "(entity_id IN (?,?,?) OR entity_id LIKE ? OR entity_id LIKE ? OR entity_id LIKE ?)"
        )
        latest_source = con.execute(
            f"SELECT MAX(retrieved_at) FROM source_observations WHERE {source_filter} "
            "AND entity_type<>'market_snapshot' AND retrieved_at<=?",
            source_scope,
        ).fetchone()[0]
        evidence_quality = con.execute(
            """SELECT AVG(confidence), COUNT(DISTINCT source_name)
               FROM evidence
               WHERE subject_id IN (?,?,?) AND retrieved_at<=?
                 AND (valid_from IS NULL OR valid_from<=?)
                 AND lower(status) NOT IN ('retracted','disputed')""",
            (match_id, str(fixture["home_team_id"]), str(fixture["away_team_id"]),
             now.astimezone(timezone.utc).isoformat(), kickoff.astimezone(timezone.utc).isoformat()),
        ).fetchone()
        source_quality = (
            float(evidence_quality[0])
            if evidence_quality and evidence_quality[0] is not None else 0.0
        )
        training_count = con.execute(
            """SELECT COUNT(*) FROM model_predictions mp
               JOIN matches m ON m.match_id=mp.match_id
               WHERE mp.model_version=? AND m.competition_id=?
                 AND lower(m.status)='finished'
                 AND m.home_score IS NOT NULL AND m.away_score IS NOT NULL
                 AND julianday(mp.generated_at) < julianday(m.kickoff)
                 AND julianday(m.kickoff) < julianday(?)
                 AND julianday(m.kickoff) + (3.0/24.0) <= julianday(?)
                 AND julianday(m.updated_at) <= julianday(?)""",
            (model_version, str(fixture["competition_id"]),
             kickoff.astimezone(timezone.utc).isoformat(),
             kickoff.astimezone(timezone.utc).isoformat(),
             kickoff.astimezone(timezone.utc).isoformat()),
        ).fetchone()[0]
    if prediction is None:
        raise LookupError("prematch_prediction_not_found")
    if kickoff.astimezone(timezone.utc) <= now.astimezone(timezone.utc):
        raise LookupError("fixture_already_started")
    with store.connect() as con:
        market_rows = con.execute(
            """SELECT market,selection,probability,generated_at FROM market_probabilities
               WHERE match_id=? AND model_version=? AND generated_at=?
               ORDER BY market,selection""",
            (match_id, model_version, str(prediction["generated_at"])),
        ).fetchall()
    if not market_rows:
        raise LookupError("stored_market_probabilities_not_found")
    probabilities: dict[str, dict[str, float]] = {}
    for row in market_rows:
        market = str(row["market"])
        selection = str(row["selection"])
        market_key = _market_line_key(market, selection)
        probabilities.setdefault(market_key, {})[selection] = float(row["probability"])
    evidence = store.load_market_calibration_evidence(
        model_version, competition_id=str(fixture["competition_id"]),
        before=kickoff.astimezone(timezone.utc), limit=1500,
        calibration_training_minimum=100,
    )
    validation: dict[str, dict[str, float | int]] = {}
    for market, selections in probabilities.items():
        reports = []
        original_market = market.split("@", 1)[0]
        if original_market == "1X2":
            report = evidence.get("1X2")
            if report:
                reports.append(report)
        else:
            for selection in selections:
                report = evidence.get(f"{original_market}|{selection}")
                if report:
                    reports.append(report)
                else:
                    reports = []
                    break
        if reports and len(reports) == (1 if market == "1X2" else len(selections)):
            validation[market] = {
                "sample_size": min(int(item.get("sample_size", 0)) for item in reports),
                "ece": max(float(item.get("ece", 1.0)) for item in reports),
            }
    quotes = []
    for row in quote_rows:
        quotes.append(Quote(
            market=_market_line_key(str(row["market"]), str(row["selection"])),
            selection=str(row["selection"]),
            odds=float(row["odds"]), bookmaker=str(row["bookmaker"]),
            captured_at=datetime.fromisoformat(str(row["captured_at"])),
        ))
    data_age = None
    if latest_source:
        source_dt = datetime.fromisoformat(str(latest_source))
        if source_dt.tzinfo is None or source_dt.utcoffset() is None:
            data_age = None
        else:
            data_age = max(0.0, (now.astimezone(timezone.utc) - source_dt.astimezone(timezone.utc)).total_seconds() / 60)
    calibration_1x2 = evidence.get("1X2") or {}
    result = build_decision(
        probabilities, quotes, as_of=now,
        sample_size=int(training_count),
        calibration_matches=int(calibration_1x2.get("sample_size", 0)),
        ece=float(calibration_1x2["ece"]) if calibration_1x2.get("ece") is not None else None,
        data_coverage=(len(validation) / max(1, len(probabilities))),
        source_quality=source_quality,
        data_age_minutes=data_age,
        market_validation=validation,
        max_odds_age_minutes=max_odds_age_minutes,
    )
    return {
        **result.to_dict(),
        "fixture": {
            "match_id": match_id, "competition_id": str(fixture["competition_id"]),
            "kickoff": kickoff.astimezone(timezone.utc).isoformat(),
            "home_team_id": str(fixture["home_team_id"]),
            "away_team_id": str(fixture["away_team_id"]),
        },
        "model_version": model_version,
        "prediction_generated_at": str(prediction["generated_at"]),
        "source_data_latest_at": latest_source,
        "market_validation": validation,
        "quote_count": len(quotes),
        "execution": {
            "enabled": False, "action": "none", "storage_mutation": False,
            "description": "Lecture seule : aucune mise, écriture ou modification n'est exécutée.",
        },
    }



class HistoricalMatchInput(BaseModel):
    kickoff: datetime
    home_team_id: str
    away_team_id: str
    home_goals: int = Field(ge=0)
    away_goals: int = Field(ge=0)
    competition_id: str


class AdvancedMatchInput(BaseModel):
    kickoff: datetime
    home_team_id: str
    away_team_id: str
    home_goals: int = Field(ge=0)
    away_goals: int = Field(ge=0)
    competition_id: str
    home_xg: float | None = Field(default=None, ge=0)
    away_xg: float | None = Field(default=None, ge=0)
    home_shots: int | None = Field(default=None, ge=0)
    away_shots: int | None = Field(default=None, ge=0)
    home_shots_on_target: int | None = Field(default=None, ge=0)
    away_shots_on_target: int | None = Field(default=None, ge=0)
    home_big_chances: int | None = Field(default=None, ge=0)
    away_big_chances: int | None = Field(default=None, ge=0)
    home_corners: int | None = Field(default=None, ge=0)
    away_corners: int | None = Field(default=None, ge=0)
    home_fouls: int | None = Field(default=None, ge=0)
    away_fouls: int | None = Field(default=None, ge=0)
    home_yellow_cards: int | None = Field(default=None, ge=0)
    away_yellow_cards: int | None = Field(default=None, ge=0)
    home_red_cards: int | None = Field(default=None, ge=0)
    away_red_cards: int | None = Field(default=None, ge=0)
    home_dangerous_attacks: int | None = Field(default=None, ge=0)
    away_dangerous_attacks: int | None = Field(default=None, ge=0)
    home_goal_minutes: tuple[int, ...] = ()
    away_goal_minutes: tuple[int, ...] = ()


class SpecialistPanelInput(BaseModel):
    home_team_id: str = Field(min_length=1, max_length=120)
    away_team_id: str = Field(min_length=1, max_length=120)
    kickoff: datetime
    league_home_goals: float = Field(gt=0, le=8)
    league_away_goals: float = Field(gt=0, le=8)
    history: list[HistoricalMatchInput] = Field(min_length=1, max_length=5000)
    advanced_matches: list[AdvancedMatchInput] = Field(default_factory=list, max_length=5000)


@router.post("/analysts/specialists/analyze")
def analyze_specialists(payload: SpecialistPanelInput) -> dict[str, Any]:
    """Return separate, evidence-gated specialist forecasts without arbitrary weights."""
    if payload.home_team_id == payload.away_team_id:
        raise HTTPException(status_code=422, detail="home_and_away_must_differ")
    try:
        history = [HistoricalMatch(**item.model_dump()) for item in payload.history]
        advanced = [AdvancedMatch(**item.model_dump()) for item in payload.advanced_matches]
        forecasts = build_specialist_panel(
            home_team_id=payload.home_team_id,
            away_team_id=payload.away_team_id,
            kickoff=payload.kickoff,
            history=history,
            advanced_matches=advanced,
            league_home_goals=payload.league_home_goals,
            league_away_goals=payload.league_away_goals,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "status": "specialists_available" if forecasts else "insufficient_specialist_evidence",
        "forecasts": [item.to_dict() for item in forecasts],
        "weights": None,
        "weight_status": "not_fitted_without_chronological_out_of_sample_results",
        "execution_enabled": False,
        "explanation": (
            "Chaque analyste utilise son propre domaine de données. Les analystes sans couverture suffisante sont exclus. "
            "Les poids ne sont pas inventés : appelez /analysts/consensus/evaluate avec leurs historiques de prévisions "
            "et résultats pour apprendre des poids sur la période ancienne puis les évaluer sur la période future."
        ),
    }
