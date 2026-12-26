"""Read-only decision endpoint for modal outcome vs positive-value candidate."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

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
