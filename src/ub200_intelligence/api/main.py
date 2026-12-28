"""Read-only API for the UB200 application."""
# Ruff formatting is kept compatible with the compact endpoint declarations below.
# ruff: noqa: E701, E702
from __future__ import annotations
import hmac
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from ub200_intelligence.domain import Match
from ub200_intelligence.engine import FootballAnalysisEngine
from ub200_intelligence.storage import SQLiteStore
from ub200_intelligence.providers.football_data import FREE_TIER_COMPETITIONS as FOOTBALL_DATA_FREE_COMPETITIONS
from ub200_intelligence.postgres_store import PostgresStore
from ub200_intelligence.api.decision import router as decision_router, analyze_stored_match
from ub200_intelligence.api.sync import router as sync_router
from ub200_intelligence.api.operations import router as operations_router

APP_VERSION = "1.0.0"
app = FastAPI(title="UB200 Football Intelligence API", version=APP_VERSION)
_origins = [x.strip() for x in os.getenv("UB200_CORS_ORIGINS", "").split(",") if x.strip()]
app.add_middleware(CORSMiddleware, allow_origins=_origins, allow_credentials=False, allow_methods=["GET", "POST", "OPTIONS"], allow_headers=["Authorization", "Content-Type"])

def _path() -> Path:
    return Path(os.getenv("UB200_DB_PATH", "data/ub200_intelligence.db"))

class ReadOnlySQLiteStore(SQLiteStore):
    """SQLite adapter that guarantees API requests cannot mutate production data."""

    def __init__(self, path: Path):
        self.path = str(path)

    def connect(self) -> sqlite3.Connection:
        uri = f"{Path(self.path).resolve().as_uri()}?mode=ro"
        con = sqlite3.connect(uri, uri=True)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA query_only=ON")
        return con


def _store() -> SQLiteStore:
    database_url = os.getenv("UB200_DATABASE_URL", "").strip()
    if database_url:
        try:
            return PostgresStore(database_url, read_only=True)
        except RuntimeError as exc:
            raise HTTPException(503, "postgres_database_not_configured") from exc
    if os.getenv("UB200_ENV", "development").lower() == "production":
        raise HTTPException(503, "postgres_database_url_missing")
    path = _path()
    if not path.is_file():
        raise HTTPException(503, "database_not_initialized")
    return ReadOnlySQLiteStore(path)

def require_api_token(authorization: str | None = Header(default=None)) -> None:
    expected = os.getenv("UB200_API_TOKEN", "").strip()
    if not expected:
        if os.getenv("UB200_ENV", "development").lower() == "production":
            raise HTTPException(503, "api_token_not_configured")
        return
    supplied = authorization.removeprefix("Bearer ").strip() if authorization else ""
    if not hmac.compare_digest(supplied, expected):
        raise HTTPException(401, "unauthorized", headers={"WWW-Authenticate": "Bearer"})

app.include_router(decision_router, prefix="/api/v1", dependencies=[Depends(require_api_token)])
app.include_router(sync_router, prefix="/api/v1", dependencies=[Depends(require_api_token)])
app.include_router(operations_router, prefix="/api/v1", dependencies=[Depends(require_api_token)])

def _serialize(row: sqlite3.Row) -> dict[str, Any]:
    return {"id": row["match_id"], "competition": row["competition_id"], "home_team_id": row["home_team_id"], "away_team_id": row["away_team_id"], "home_team": row["home_team_name"] or row["home_team_id"], "away_team": row["away_team_name"] or row["away_team_id"], "kickoff": datetime.fromisoformat(row["kickoff"]).astimezone(timezone.utc).isoformat(), "status": row["status"], "home_score": row["home_score"], "away_score": row["away_score"]}

def _query_match(store: SQLiteStore, match_id: str):
    with store.connect() as con:
        return con.execute("SELECT m.*,h.team_name AS home_team_name,a.team_name AS away_team_name FROM matches m LEFT JOIN teams h ON h.team_id=m.home_team_id LEFT JOIN teams a ON a.team_id=m.away_team_id WHERE m.match_id=?", (match_id,)).fetchone()

@app.get("/health/live")
@app.get("/health")
def health():
    configured = bool(os.getenv("UB200_DATABASE_URL", "").strip()) or _path().is_file()
    return {"status": "ok", "version": APP_VERSION,
            "database": "configured" if configured else "not_initialized"}


@app.get("/health/ready")
@app.get("/ready")
def ready():
    if os.getenv("UB200_ENV", "development").lower() == "production" and not os.getenv("UB200_API_TOKEN", "").strip():
        raise HTTPException(503, "api_token_not_configured")
    try:
        with _store().connect() as con:
            con.execute("SELECT 1").fetchone()
    except Exception as exc:
        raise HTTPException(503, "database_not_ready") from exc
    return {"status": "ready", "version": APP_VERSION}

@app.get("/api/v1/summary", dependencies=[Depends(require_api_token)])
def summary():
    store=_store()
    with store.connect() as con:
        total=con.execute("SELECT COUNT(*) FROM matches").fetchone()[0]
        finished=con.execute("SELECT COUNT(*) FROM matches WHERE lower(status)='finished' AND home_score IS NOT NULL AND away_score IS NOT NULL").fetchone()[0]
        upcoming=con.execute("SELECT COUNT(*) FROM matches WHERE lower(status) IN ('scheduled','not_started','timed') AND kickoff>=?",(datetime.now(timezone.utc).isoformat(),)).fetchone()[0]
        teams=con.execute("SELECT COUNT(*) FROM teams").fetchone()[0]
    return {"matches":total,"finished":finished,"upcoming":upcoming,"teams":teams,"model_version":"dixon-coles-multimarket-v2-goals-only"}

@app.get("/api/v1/competitions", dependencies=[Depends(require_api_token)])
def competitions():
    placeholders = ",".join("?" for _ in FOOTBALL_DATA_FREE_COMPETITIONS)
    with _store().connect() as con:
        rows=con.execute(
            "SELECT competition_id,COUNT(*) AS matches,MAX(kickoff) AS latest_kickoff "
            f"FROM matches WHERE competition_id IN ({placeholders}) "
            "AND substr(match_id,1,3)='fd:' GROUP BY competition_id",
            FOOTBALL_DATA_FREE_COMPETITIONS,
        ).fetchall()
    by_code = {
        code: {"code": code, "matches": 0, "latest_kickoff": None}
        for code in FOOTBALL_DATA_FREE_COMPETITIONS
    }
    for row in rows:
        by_code[row["competition_id"]] = {
            "code": row["competition_id"],
            "matches": row["matches"],
            "latest_kickoff": row["latest_kickoff"],
        }
    return {"items": list(by_code.values()),
            "source":"football-data.org_free_tier","competition_limit":len(FOOTBALL_DATA_FREE_COMPETITIONS)}

@app.get("/api/v1/matches", dependencies=[Depends(require_api_token)])
def matches(
    competition: str|None=Query(default=None,min_length=2,max_length=12),
    status: str|None=Query(default=None,max_length=24),
    upcoming_only: bool=True,
    include_finished: bool=False,
    limit: int=Query(default=50,ge=1,le=200),
):
    store=_store(); clauses=[]; params=[]
    placeholders = ",".join("?" for _ in FOOTBALL_DATA_FREE_COMPETITIONS)
    clauses.append(f"m.competition_id IN ({placeholders})")
    params.extend(FOOTBALL_DATA_FREE_COMPETITIONS)
    clauses.append("substr(m.match_id,1,3)='fd:'")
    if competition: clauses.append("m.competition_id=?"); params.append(competition.upper())
    if include_finished:
        clauses.append("lower(m.status)='finished' AND m.home_score IS NOT NULL AND m.away_score IS NOT NULL")
    else:
        clauses.append("m.kickoff>=? AND lower(m.status) IN (?,?,?)")
        params.extend([datetime.now(timezone.utc).isoformat(), "scheduled", "not_started", "timed"])
    if status: clauses.append("lower(m.status)=?"); params.append(status.lower())
    where=" WHERE "+" AND ".join(clauses)
    ordering = "DESC" if include_finished else "ASC"
    with store.connect() as con:
        rows=con.execute(
            "SELECT m.*,h.team_name AS home_team_name,a.team_name AS away_team_name "
            "FROM matches m LEFT JOIN teams h ON h.team_id=m.home_team_id "
            "LEFT JOIN teams a ON a.team_id=m.away_team_id"
            +where+f" ORDER BY m.kickoff {ordering} LIMIT ?",
            (*params,limit),
        ).fetchall()
    return {"items":[_serialize(r) for r in rows],"count":len(rows),
            "upcoming_only":upcoming_only and not include_finished,
            "include_finished":include_finished,
            "source":"football-data.org_free_tier",
            "competition_limit":len(FOOTBALL_DATA_FREE_COMPETITIONS)}

@app.get("/api/v1/matches/{match_id}", dependencies=[Depends(require_api_token)])
def match_detail(match_id: str):
    row=_query_match(_store(),match_id)
    if row is None: raise HTTPException(404,"match_not_found")
    return _serialize(row)

@app.get("/api/v1/matches/{match_id}/analysis", dependencies=[Depends(require_api_token)])
def match_analysis(match_id: str):
    store=_store(); row=_query_match(store,match_id)
    if row is None: raise HTTPException(404,"match_not_found")
    fixture=Match(match_id=row["match_id"],competition_id=row["competition_id"],home_team_id=row["home_team_id"],away_team_id=row["away_team_id"],kickoff=datetime.fromisoformat(row["kickoff"]),status=row["status"],home_score=row["home_score"],away_score=row["away_score"],home_team_name=row["home_team_name"],away_team_name=row["away_team_name"])
    history=store.load_history(fixture.competition_id,before=fixture.kickoff)
    try: league_home,league_away=store.league_goal_averages(history)
    except ValueError: return {"match_id":match_id,"ready":False,"reasons":["historique_championnat_insuffisant"],"markets":[]}
    result=FootballAnalysisEngine().analyze(fixture,history,league_home_goals=league_home,league_away_goals=league_away)
    out={"match_id":match_id,"ready":result.ready,"reasons":list(result.reasons),"history":{"home":result.home_history,"away":result.away_history,"home_venue":result.home_venue_history,"away_venue":result.away_venue_history},"model":"dixon-coles-multimarket-v2-goals-only","markets":[]}
    out["market_readiness"] = result.market_ready or {}
    out["market_reasons"] = {key: list(value) for key, value in (result.market_reasons or {}).items()}
    if result.ready and result.probabilities:
        p=result.probabilities
        out["expected_goals"]={"home":result.expected_goals_home,"away":result.expected_goals_away}
        out["probabilities"]={"home_win":p.home_win,"draw":p.draw,"away_win":p.away_win,"btts":p.btts,"over_25":p.over_25,"most_likely_score":list(p.most_likely_score)}
        out["markets"]=[{"market":"1X2","selection":s,"probability":v} for s,v in (("1",p.home_win),("N",p.draw),("2",p.away_win))]+[{"market":"BTTS","selection":"Oui","probability":p.btts},{"market":"total_goals","selection":"Over 2.5","probability":p.over_25}]
        out["notice"]="Probabilités statistiques du modèle; aucun marché n’est déclaré prêt sans validation chronologique OOS propre à la sélection."
    return out



@app.get("/api/v1/matches/{match_id}/decision", dependencies=[Depends(require_api_token)])
def stored_match_decision(
    match_id: str,
    model_version: str = Query(default=os.getenv("UB200_MODEL_VERSION", "dixon-coles-multimarket-v2-goals-only")),
    max_odds_age_minutes: int = Query(default=180, ge=1, le=1440),
):
    """Calculate a decision from persisted records only; the SQLite connection is query-only."""
    try:
        return analyze_stored_match(
            _store(), match_id, model_version=model_version,
            max_odds_age_minutes=max_odds_age_minutes,
        )
    except LookupError as exc:
        code = str(exc)
        status = 404 if code == "match_not_found" else 409
        raise HTTPException(status_code=status, detail=code) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc



@app.get("/api/v1/matches/{match_id}/analysts", dependencies=[Depends(require_api_token)])
def stored_specialist_analysis(
    match_id: str,
    model_version: str = Query(default="specialist-panel-v1", min_length=1, max_length=80),
):
    """Read persisted specialist forecasts and the latest chronologically validated consensus."""
    store = _store()
    with store.connect() as con:
        fixture = con.execute(
            "SELECT match_id,competition_id,kickoff,home_team_id,away_team_id,status "
            "FROM matches WHERE match_id=?", (match_id,),
        ).fetchone()
        if fixture is None:
            raise HTTPException(404, "match_not_found")
        rows = con.execute(
            """SELECT analyst,issued_at,kickoff,home_probability,draw_probability,
                      away_probability,expected_home_goals,expected_away_goals,
                      evidence_matches,evidence_coverage,explanation,outcome
               FROM specialist_forecasts
               WHERE match_id=? AND model_version=?
               ORDER BY analyst""",
            (match_id, model_version),
        ).fetchall()
        consensus = con.execute(
            """SELECT generated_at,status,weights_json,metrics_json,confidence,
                      activation_status,validation_fixtures,training_fixtures
               FROM specialist_consensus_runs
               WHERE model_version=? ORDER BY generated_at DESC LIMIT 1""",
            (model_version,),
        ).fetchone()
    forecasts = [
        {
            "analyst": row["analyst"],
            "issued_at": row["issued_at"],
            "probabilities": {
                "home": float(row["home_probability"]),
                "draw": float(row["draw_probability"]),
                "away": float(row["away_probability"]),
            },
            "expected_goals": {
                "home": float(row["expected_home_goals"]),
                "away": float(row["expected_away_goals"]),
            },
            "evidence_matches": int(row["evidence_matches"]),
            "evidence_coverage": float(row["evidence_coverage"]),
            "explanation": row["explanation"],
            "settled_outcome": row["outcome"],
        }
        for row in rows
    ]
    latest_consensus = None
    consensus_probabilities = None
    if consensus is not None:
        try:
            weights = json.loads(consensus["weights_json"] or "{}")
            metrics = json.loads(consensus["metrics_json"] or "{}")
        except (TypeError, ValueError, json.JSONDecodeError):
            weights, metrics = {}, {}
        latest_consensus = {
            "generated_at": consensus["generated_at"],
            "status": consensus["status"],
            "weights": weights,
            "metrics": metrics,
            "confidence": float(consensus["confidence"]),
            "training_fixtures": int(consensus["training_fixtures"]),
            "validation_fixtures": int(consensus["validation_fixtures"]),
            "activation_status": consensus["activation_status"],
        }
        reliability = metrics.get("analysts", {}) if isinstance(metrics, dict) else {}
        for item in forecasts:
            item["validation"] = reliability.get(item["analyst"])
        available = {
            item["analyst"]: weights.get(item["analyst"], 0.0)
            for item in forecasts
            if isinstance(weights.get(item["analyst"]), (int, float))
            and weights.get(item["analyst"], 0.0) > 0
        }
        total_weight = sum(available.values())
        if (
            consensus["status"] == "validated_candidate"
            and total_weight > 0 and len(available) >= 2
        ):
            consensus_probabilities = {
                key: sum(
                    (available[item["analyst"]] / total_weight)
                    * item["probabilities"][key]
                    for item in forecasts if item["analyst"] in available
                )
                for key in ("home", "draw", "away")
            }
    return {
        "fixture": {
            "match_id": match_id,
            "competition_id": fixture["competition_id"],
            "kickoff": fixture["kickoff"],
            "home_team_id": fixture["home_team_id"],
            "away_team_id": fixture["away_team_id"],
            "status": fixture["status"],
        },
        "model_version": model_version,
        "analysts": forecasts,
        "specialist_consensus": {
            "status": (
                "available_for_monitoring" if consensus_probabilities
                else "insufficient_or_unvalidated"
            ),
            "probabilities": consensus_probabilities,
            "most_likely": (
                max(consensus_probabilities, key=consensus_probabilities.get)
                if consensus_probabilities else None
            ),
            "production_override": False,
            "explanation": (
                "Consensus spécialisé présenté comme signal de contrôle. Il ne remplace pas "
                "le modèle principal et ne crée aucune recommandation de valeur tant que sa "
                "comparaison walk-forward au modèle incumbent n'est pas validée."
            ),
        },
        "latest_validation": latest_consensus,
        "notice": (
            "Prévisions et résultats enregistrés automatiquement par le cycle spécialiste. "
            "Les poids restent en mode surveillance jusqu'à comparaison indépendante avec "
            "le modèle principal."
        ),
    }


@app.get("/api/v1/history/performance", dependencies=[Depends(require_api_token)])
def history_performance(
    competition: str | None = Query(default=None, min_length=2, max_length=12),
    model_version: str | None = Query(default=None, min_length=1, max_length=80),
    limit: int = Query(default=50, ge=1, le=200),
):
    """Return settled selections and measured performance; ROI uses priced selections only."""
    store = _store()
    with store.connect() as con:
        if getattr(store, "dialect", "sqlite") == "postgres":
            exists = con.execute(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema=current_schema() AND table_name=?",
                ("selection_settlements",),
            ).fetchone()
        else:
            exists = con.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                ("selection_settlements",),
            ).fetchone()
        if not exists:
            return {
                "summary": {"settled": 0, "wins": 0, "losses": 0,
                            "hit_rate": None, "priced": 0,
                            "profit_units": None, "roi_percent": None},
                "by_market": [], "items": [], "count": 0,
                "notice": "Aucun règlement enregistré.",
            }

        clauses = []
        params = []
        if competition:
            clauses.append("m.competition_id=?")
            params.append(competition.upper())
        if model_version:
            clauses.append("s.model_version=?")
            params.append(model_version)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""

        aggregate = con.execute(
            """SELECT COUNT(*) AS settled,
                      SUM(CASE WHEN s.outcome='won' THEN 1 ELSE 0 END) AS wins,
                      SUM(CASE WHEN s.outcome='lost' THEN 1 ELSE 0 END) AS losses,
                      SUM(CASE WHEN s.offered_odds IS NOT NULL THEN 1 ELSE 0 END) AS priced,
                      SUM(CASE WHEN s.offered_odds IS NOT NULL
                               THEN COALESCE(s.profit_units,0) ELSE 0 END) AS pnl
               FROM selection_settlements s
               JOIN matches m ON m.match_id=s.match_id""" + where,
            tuple(params),
        ).fetchone()
        grouped = con.execute(
            """SELECT s.market,COUNT(*) AS settled,
                      SUM(CASE WHEN s.outcome='won' THEN 1 ELSE 0 END) AS wins,
                      SUM(CASE WHEN s.offered_odds IS NOT NULL THEN 1 ELSE 0 END) AS priced,
                      SUM(CASE WHEN s.offered_odds IS NOT NULL
                               THEN COALESCE(s.profit_units,0) ELSE 0 END) AS pnl
               FROM selection_settlements s
               JOIN matches m ON m.match_id=s.match_id""" + where +
            " GROUP BY s.market ORDER BY s.market",
            tuple(params),
        ).fetchall()
        recent = con.execute(
            """SELECT s.selection_date,s.match_id,s.model_version,s.market,s.selection,
                      s.outcome,s.home_score,s.away_score,s.settled_at,s.offered_odds,
                      s.profit_units,m.competition_id,
                      h.team_name AS home_team,a.team_name AS away_team
               FROM selection_settlements s
               JOIN matches m ON m.match_id=s.match_id
               LEFT JOIN teams h ON h.team_id=m.home_team_id
               LEFT JOIN teams a ON a.team_id=m.away_team_id""" + where +
            " ORDER BY s.settled_at DESC LIMIT ?",
            tuple(params + [limit]),
        ).fetchall()

    settled = int(aggregate["settled"] or 0)
    wins = int(aggregate["wins"] or 0)
    losses = int(aggregate["losses"] or 0)
    priced = int(aggregate["priced"] or 0)
    pnl = float(aggregate["pnl"] or 0.0) if priced else None
    by_market = []
    for row in grouped:
        count = int(row["settled"] or 0)
        market_priced = int(row["priced"] or 0)
        market_pnl = float(row["pnl"] or 0.0) if market_priced else None
        by_market.append({
            "market": row["market"], "settled": count,
            "wins": int(row["wins"] or 0),
            "hit_rate": (int(row["wins"] or 0) / count) if count else None,
            "priced": market_priced, "profit_units": market_pnl,
            "roi_percent": (market_pnl / market_priced * 100.0)
                if market_priced and market_pnl is not None else None,
        })
    items = [{
        "selection_date": row["selection_date"], "match_id": row["match_id"],
        "model_version": row["model_version"], "competition": row["competition_id"],
        "home_team": row["home_team"] or "", "away_team": row["away_team"] or "",
        "market": row["market"], "selection": row["selection"],
        "outcome": row["outcome"], "score": f"{row['home_score']}-{row['away_score']}",
        "settled_at": str(row["settled_at"]), "offered_odds": row["offered_odds"],
        "profit_units": row["profit_units"],
    } for row in recent]
    return {
        "summary": {
            "settled": settled, "wins": wins, "losses": losses,
            "hit_rate": (wins / settled) if settled else None,
            "priced": priced, "profit_units": pnl,
            "roi_percent": (pnl / priced * 100.0)
                if priced and pnl is not None else None,
        },
        "by_market": by_market, "items": items, "count": len(items),
        "notice": "ROI calculé uniquement sur les sélections avec une cote réelle enregistrée.",
    }
