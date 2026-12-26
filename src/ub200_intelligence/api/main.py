"""Read-only API for the UB200 application."""
# Ruff formatting is kept compatible with the compact endpoint declarations below.
# ruff: noqa: E701, E702
from __future__ import annotations
import hmac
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
from ub200_intelligence.api.decision import router as decision_router, analyze_stored_match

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

def _serialize(row: sqlite3.Row) -> dict[str, Any]:
    return {"id": row["match_id"], "competition": row["competition_id"], "home_team_id": row["home_team_id"], "away_team_id": row["away_team_id"], "home_team": row["home_team_name"] or row["home_team_id"], "away_team": row["away_team_name"] or row["away_team_id"], "kickoff": datetime.fromisoformat(row["kickoff"]).astimezone(timezone.utc).isoformat(), "status": row["status"], "home_score": row["home_score"], "away_score": row["away_score"]}

def _query_match(store: SQLiteStore, match_id: str):
    with store.connect() as con:
        return con.execute("SELECT m.*,h.team_name AS home_team_name,a.team_name AS away_team_name FROM matches m LEFT JOIN teams h ON h.team_id=m.home_team_id LEFT JOIN teams a ON a.team_id=m.away_team_id WHERE m.match_id=?", (match_id,)).fetchone()

@app.get("/health")
def health():
    return {"status":"ok","version":APP_VERSION,"database":"ready" if _path().is_file() else "not_initialized"}


@app.get("/ready")
def ready():
    if not _path().is_file():
        raise HTTPException(503, "database_not_initialized")
    if os.getenv("UB200_ENV", "development").lower() == "production" and not os.getenv("UB200_API_TOKEN", "").strip():
        raise HTTPException(503, "api_token_not_configured")
    try:
        with _store().connect() as con:
            con.execute("SELECT 1").fetchone()
    except sqlite3.Error as exc:
        raise HTTPException(503, "database_not_ready") from exc
    return {"status":"ready","version":APP_VERSION}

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
    with _store().connect() as con:
        rows=con.execute("SELECT competition_id,COUNT(*) AS matches,MAX(kickoff) AS latest_kickoff FROM matches GROUP BY competition_id ORDER BY competition_id").fetchall()
    return {"items":[{"code":r["competition_id"],"matches":r["matches"],"latest_kickoff":r["latest_kickoff"]} for r in rows]}

@app.get("/api/v1/matches", dependencies=[Depends(require_api_token)])
def matches(competition: str|None=Query(default=None,min_length=2,max_length=12), status: str|None=Query(default=None,max_length=24), upcoming_only: bool=False, limit: int=Query(default=50,ge=1,le=200)):
    store=_store(); clauses=[]; params=[]
    if competition: clauses.append("m.competition_id=?"); params.append(competition.upper())
    if status: clauses.append("lower(m.status)=?"); params.append(status.lower())
    if upcoming_only:
        clauses.append("m.kickoff>=? AND lower(m.status) IN (?,?,?)")
        params.extend([datetime.now(timezone.utc).isoformat(), "scheduled", "not_started", "timed"])
    where=" WHERE "+" AND ".join(clauses) if clauses else ""
    with store.connect() as con:
        rows=con.execute("SELECT m.*,h.team_name AS home_team_name,a.team_name AS away_team_name FROM matches m LEFT JOIN teams h ON h.team_id=m.home_team_id LEFT JOIN teams a ON a.team_id=m.away_team_id"+where+" ORDER BY m.kickoff DESC LIMIT ?",(*params,limit)).fetchall()
    return {"items":[_serialize(r) for r in rows],"count":len(rows),"upcoming_only":upcoming_only}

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
