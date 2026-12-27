"""SQLite persistence for normalized core records."""
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from typing import Iterable

from .domain import Match
from .features import HistoricalMatch


SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS matches (
    match_id TEXT PRIMARY KEY,
    competition_id TEXT NOT NULL,
    home_team_id TEXT NOT NULL,
    away_team_id TEXT NOT NULL,
    kickoff TEXT NOT NULL,
    status TEXT NOT NULL,
    home_score INTEGER,
    away_score INTEGER,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_matches_competition_kickoff ON matches(competition_id, kickoff);
CREATE INDEX IF NOT EXISTS idx_matches_home_kickoff ON matches(home_team_id, kickoff);
CREATE INDEX IF NOT EXISTS idx_matches_away_kickoff ON matches(away_team_id, kickoff);
CREATE TABLE IF NOT EXISTS teams (
    team_id TEXT PRIMARY KEY,
    team_name TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS team_identity_aliases (
    provider TEXT NOT NULL,
    external_team_id TEXT NOT NULL,
    canonical_team_id TEXT NOT NULL,
    external_name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (provider, external_team_id)
);
CREATE INDEX IF NOT EXISTS idx_team_identity_canonical ON team_identity_aliases(canonical_team_id);
CREATE TABLE IF NOT EXISTS standings (
    competition_id TEXT NOT NULL,
    season INTEGER NOT NULL,
    team_id TEXT NOT NULL,
    team_name TEXT NOT NULL,
    position INTEGER NOT NULL,
    played INTEGER NOT NULL,
    won INTEGER NOT NULL,
    draw INTEGER NOT NULL,
    lost INTEGER NOT NULL,
    goals_for INTEGER NOT NULL,
    goals_against INTEGER NOT NULL,
    points INTEGER NOT NULL,
    retrieved_at TEXT NOT NULL,
    PRIMARY KEY (competition_id, season, team_id)
);
CREATE TABLE IF NOT EXISTS evidence (
    evidence_id TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    evidence_type TEXT NOT NULL,
    status TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_url TEXT,
    published_at TEXT,
    retrieved_at TEXT NOT NULL,
    valid_from TEXT,
    confidence REAL,
    details_json TEXT NOT NULL,
    PRIMARY KEY (evidence_id, subject_id)
);
CREATE INDEX IF NOT EXISTS idx_evidence_subject_type ON evidence(subject_id, evidence_type, published_at);

CREATE TABLE IF NOT EXISTS source_observations (
    observation_id TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_url TEXT,
    published_at TEXT,
    retrieved_at TEXT NOT NULL,
    evidence_status TEXT,
    payload_sha256 TEXT NOT NULL,
    details_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_source_observations_entity
    ON source_observations(entity_type, entity_id, retrieved_at);
CREATE INDEX IF NOT EXISTS idx_source_observations_source
    ON source_observations(source_name, retrieved_at);
CREATE TABLE IF NOT EXISTS news_articles (
    article_id TEXT PRIMARY KEY,
    source_name TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT,
    source_url TEXT,
    published_at TEXT,
    retrieved_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_news_articles_published ON news_articles(published_at);
CREATE TABLE IF NOT EXISTS market_snapshots (
    match_id TEXT NOT NULL,
    provider_event_id TEXT,
    captured_at TEXT NOT NULL,
    market TEXT NOT NULL,
    selection TEXT NOT NULL,
    line REAL NOT NULL DEFAULT 0,
    best_odds REAL,
    average_odds REAL,
    fair_probability REAL,
    bookmaker_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (match_id, captured_at, market, selection, line)
);
CREATE INDEX IF NOT EXISTS idx_market_match_time ON market_snapshots(match_id, captured_at);
CREATE TABLE IF NOT EXISTS market_quote_snapshots (
    match_id TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    bookmaker TEXT NOT NULL,
    market TEXT NOT NULL,
    selection TEXT NOT NULL,
    line REAL NOT NULL DEFAULT 0,
    odds REAL NOT NULL,
    provider TEXT NOT NULL,
    PRIMARY KEY (match_id, captured_at, bookmaker, market, selection, line)
);
CREATE INDEX IF NOT EXISTS idx_market_quotes_match_time
    ON market_quote_snapshots(match_id, captured_at, market);
CREATE TABLE IF NOT EXISTS advanced_stats (
    match_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    provider_fixture_id TEXT,
    competition_id TEXT,
    kickoff TEXT,
    retrieved_at TEXT NOT NULL,
    stats_json TEXT NOT NULL,
    raw_json TEXT,
    PRIMARY KEY (match_id, provider)
);
CREATE TABLE IF NOT EXISTS team_stat_snapshots (
    team_id TEXT NOT NULL,
    team_name TEXT NOT NULL,
    competition_id TEXT NOT NULL,
    as_of_utc TEXT NOT NULL,
    window_matches INTEGER NOT NULL,
    stats_json TEXT NOT NULL,
    PRIMARY KEY (team_id, as_of_utc, window_matches)
);
CREATE INDEX IF NOT EXISTS idx_team_stat_time ON team_stat_snapshots(competition_id, as_of_utc);
CREATE TABLE IF NOT EXISTS provider_payloads (
    provider TEXT NOT NULL,
    resource_key TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY(provider, resource_key)
);
CREATE TABLE IF NOT EXISTS model_predictions (
    match_id TEXT NOT NULL,
    model_version TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    expected_home_goals REAL NOT NULL,
    expected_away_goals REAL NOT NULL,
    probabilities_json TEXT NOT NULL,
    PRIMARY KEY (match_id, model_version)
);
CREATE TABLE IF NOT EXISTS specialist_forecasts (
    match_id TEXT NOT NULL,
    model_version TEXT NOT NULL,
    analyst TEXT NOT NULL,
    issued_at TEXT NOT NULL,
    kickoff TEXT NOT NULL,
    home_probability REAL NOT NULL,
    draw_probability REAL NOT NULL,
    away_probability REAL NOT NULL,
    expected_home_goals REAL NOT NULL,
    expected_away_goals REAL NOT NULL,
    evidence_matches INTEGER NOT NULL,
    evidence_coverage REAL NOT NULL,
    explanation TEXT NOT NULL,
    outcome TEXT,
    settled_at TEXT,
    PRIMARY KEY (match_id, model_version, analyst)
);
CREATE INDEX IF NOT EXISTS idx_specialist_forecasts_kickoff
    ON specialist_forecasts(kickoff, outcome, analyst);
CREATE TABLE IF NOT EXISTS specialist_consensus_runs (
    run_id TEXT PRIMARY KEY,
    model_version TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    status TEXT NOT NULL,
    training_fixtures INTEGER NOT NULL,
    validation_fixtures INTEGER NOT NULL,
    weights_json TEXT NOT NULL,
    metrics_json TEXT NOT NULL,
    confidence REAL NOT NULL,
    activation_status TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_specialist_consensus_latest
    ON specialist_consensus_runs(model_version, generated_at);

CREATE TABLE IF NOT EXISTS market_probabilities (
    match_id TEXT NOT NULL,
    model_version TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    market TEXT NOT NULL,
    selection TEXT NOT NULL,
    probability REAL NOT NULL,
    fair_odds REAL,
    offered_odds REAL,
    expected_value REAL,
    PRIMARY KEY (match_id, model_version, market, selection)
);
CREATE INDEX IF NOT EXISTS idx_market_probabilities_match ON market_probabilities(match_id, generated_at);
CREATE TABLE IF NOT EXISTS daily_selections (
    selection_date TEXT NOT NULL,
    match_id TEXT NOT NULL,
    model_version TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    market TEXT NOT NULL,
    selection TEXT NOT NULL,
    probability REAL NOT NULL,
    fair_odds REAL,
    offered_odds REAL,
    expected_value REAL,
    status TEXT NOT NULL,
    PRIMARY KEY (selection_date, match_id, model_version, market, selection)
);
CREATE TABLE IF NOT EXISTS selection_settlements (
    selection_date TEXT NOT NULL,
    match_id TEXT NOT NULL,
    model_version TEXT NOT NULL,
    market TEXT NOT NULL,
    selection TEXT NOT NULL,
    outcome TEXT NOT NULL,
    home_score INTEGER NOT NULL,
    away_score INTEGER NOT NULL,
    settled_at TEXT NOT NULL,
    offered_odds REAL,
    profit_units REAL,
    PRIMARY KEY (selection_date, match_id, model_version, market, selection)
);
CREATE TABLE IF NOT EXISTS publication_log (
    publication_id TEXT PRIMARY KEY,
    channel_id TEXT NOT NULL,
    publication_date TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    message_id TEXT,
    published_at TEXT,
    last_error TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE(channel_id, publication_date, content_hash)
);
CREATE TABLE IF NOT EXISTS legacy_archive_records (
    dataset TEXT NOT NULL,
    record_id TEXT NOT NULL,
    source_key TEXT,
    payload_json TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    PRIMARY KEY(dataset, record_id)
);
"""


class SQLiteStore:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as con:
            con.executescript(SCHEMA)

    def connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path)
        con.row_factory = sqlite3.Row
        return con

    def upsert_matches(self, matches: Iterable[Match]) -> int:
        matches = list(matches)
        rows = [
            (m.match_id, m.competition_id, m.home_team_id, m.away_team_id,
             m.kickoff.astimezone(timezone.utc).isoformat(), m.status, m.home_score, m.away_score)
            for m in matches
        ]
        if not rows:
            return 0
        with self.connect() as con:
            con.executemany(
                """INSERT INTO matches
                (match_id, competition_id, home_team_id, away_team_id, kickoff, status, home_score, away_score)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(match_id) DO UPDATE SET
                  competition_id=excluded.competition_id,
                  home_team_id=excluded.home_team_id,
                  away_team_id=excluded.away_team_id,
                  kickoff=excluded.kickoff, status=excluded.status,
                  home_score=excluded.home_score, away_score=excluded.away_score,
                  updated_at=CURRENT_TIMESTAMP""",
                rows,
            )
        team_rows = []
        for match in matches:
            if match.home_team_name:
                team_rows.append((match.home_team_id, match.home_team_name))
            if match.away_team_name:
                team_rows.append((match.away_team_id, match.away_team_name))
        if team_rows:
            with self.connect() as con:
                con.executemany(
                    """INSERT INTO teams (team_id, team_name) VALUES (?, ?)
                    ON CONFLICT(team_id) DO UPDATE SET
                      team_name=excluded.team_name, updated_at=CURRENT_TIMESTAMP""",
                    team_rows,
                )
        observed_at = datetime.now(timezone.utc).isoformat()
        for match in matches:
            source_prefix = str(match.match_id).partition(":")[0] or "unknown"
            source = {
                "fd": "football-data.org",
                "openligadb": "OpenLigaDB",
                "apifootball": "API-Football",
                "sportmonks": "Sportmonks",
                "archive": "OpenFootball archive",
            }.get(source_prefix, source_prefix)
            self.record_source_observation(
                entity_type="match", entity_id=match.match_id, source_name=source,
                retrieved_at=observed_at,
                payload={"competition_id": match.competition_id,
                         "home_team_id": match.home_team_id, "away_team_id": match.away_team_id,
                         "kickoff": match.kickoff.astimezone(timezone.utc).isoformat(),
                         "status": match.status, "home_score": match.home_score,
                         "away_score": match.away_score},
                details={"provenance_note": "source namespace inferred from match_id",
                         "retrieval_timestamp_basis": "local ingestion/persistence time"},
            )
        return len(rows)

    def list_teams(self) -> dict[str, str]:
        with self.connect() as con:
            rows = con.execute("SELECT team_id, team_name FROM teams ORDER BY team_name").fetchall()
        return {row["team_id"]: row["team_name"] for row in rows}

    def upsert_team_identity_alias(
        self, provider: str, external_team_id: str, canonical_team_id: str, external_name: str
    ) -> bool:
        """Persist a provider ID link; refuse to silently remap an existing ID."""
        from .identity import normalize_team_name
        provider = str(provider).strip().lower()
        external_team_id = str(external_team_id).strip()
        canonical_team_id = str(canonical_team_id).strip()
        external_name = str(external_name).strip()
        normalized_name = normalize_team_name(external_name)
        if not all((provider, external_team_id, canonical_team_id, external_name, normalized_name)):
            return False
        with self.connect() as con:
            existing = con.execute(
                "SELECT canonical_team_id FROM team_identity_aliases WHERE provider=? AND external_team_id=?",
                (provider, external_team_id),
            ).fetchone()
            if existing and str(existing["canonical_team_id"]) != canonical_team_id:
                return False
            team = con.execute(
                "SELECT team_name FROM teams WHERE team_id=?", (canonical_team_id,)
            ).fetchone()
            if team is None or normalize_team_name(team["team_name"]) != normalized_name:
                return False
            conflicting_name = con.execute(
                """SELECT canonical_team_id FROM team_identity_aliases
                   WHERE provider=? AND normalized_name=? AND canonical_team_id<>? LIMIT 1""",
                (provider, normalized_name, canonical_team_id),
            ).fetchone()
            if conflicting_name:
                return False
            con.execute(
                """INSERT INTO team_identity_aliases
                   (provider,external_team_id,canonical_team_id,external_name,normalized_name)
                   VALUES(?,?,?,?,?)
                   ON CONFLICT(provider,external_team_id) DO UPDATE SET
                     external_name=excluded.external_name,
                     normalized_name=excluded.normalized_name,
                     updated_at=CURRENT_TIMESTAMP""",
                (provider, external_team_id, canonical_team_id, external_name, normalized_name),
            )
        return True

    def resolve_team_identity(self, provider: str, external_team_id: str) -> str | None:
        with self.connect() as con:
            row = con.execute(
                "SELECT canonical_team_id FROM team_identity_aliases WHERE provider=? AND external_team_id=?",
                (str(provider).strip().lower(), str(external_team_id).strip()),
            ).fetchone()
        return str(row["canonical_team_id"]) if row else None

    def list_team_identity_aliases(self, canonical_team_id: str | None = None) -> list[dict]:
        with self.connect() as con:
            if canonical_team_id is None:
                rows = con.execute(
                    "SELECT * FROM team_identity_aliases ORDER BY provider,external_team_id"
                ).fetchall()
            else:
                rows = con.execute(
                    "SELECT * FROM team_identity_aliases WHERE canonical_team_id=? ORDER BY provider,external_team_id",
                    (canonical_team_id,),
                ).fetchall()
        return [dict(row) for row in rows]

    def get_provider_payload(self, provider: str, resource_key: str, *, max_age_hours: float) -> dict | None:
        """Return a cached JSON payload only while it is within the caller's freshness window."""
        from datetime import timedelta

        if max_age_hours < 0:
            raise ValueError("max_age_hours cannot be negative")
        with self.connect() as con:
            row = con.execute(
                "SELECT retrieved_at, payload_json FROM provider_payloads WHERE provider=? AND resource_key=?",
                (provider, resource_key),
            ).fetchone()
        if row is None:
            return None
        try:
            retrieved = datetime.fromisoformat(row["retrieved_at"])
            if retrieved.tzinfo is None:
                retrieved = retrieved.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) - retrieved.astimezone(timezone.utc) > timedelta(hours=max_age_hours):
                return None
            return json.loads(row["payload_json"])
        except (TypeError, ValueError, json.JSONDecodeError):
            return None

    def upsert_provider_payload(self, provider: str, resource_key: str, payload: dict,
                                retrieved_at: str | None = None) -> None:
        retrieved_at = retrieved_at or datetime.now(timezone.utc).isoformat()
        with self.connect() as con:
            con.execute(
                """INSERT INTO provider_payloads(provider,resource_key,retrieved_at,payload_json)
                   VALUES(?,?,?,?)
                   ON CONFLICT(provider,resource_key) DO UPDATE SET
                     retrieved_at=excluded.retrieved_at,payload_json=excluded.payload_json""",
                (provider, resource_key, retrieved_at,
                 json.dumps(payload, ensure_ascii=False, sort_keys=True)),
            )
        self.record_source_observation(
            entity_type="provider_payload", entity_id=f"{provider}:{resource_key}",
            source_name=provider, source_url=payload.get("url") if isinstance(payload.get("url"), str) else None,
            retrieved_at=retrieved_at, payload=payload,
            details={"resource_key": resource_key},
        )

    def upsert_standings(self, standings: Iterable[object]) -> int:
        standings = list(standings)
        retrieved_at = datetime.now(timezone.utc).isoformat()
        rows = [
            (item.competition_id, item.season or 0, item.team_id, item.team_name,
             item.position, item.played, item.won, item.draw, item.lost,
             item.goals_for, item.goals_against, item.points, retrieved_at)
            for item in standings
        ]
        if not rows:
            return 0
        with self.connect() as con:
            con.executemany(
                """INSERT INTO standings
                (competition_id, season, team_id, team_name, position, played, won, draw,
                 lost, goals_for, goals_against, points, retrieved_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(competition_id, season, team_id) DO UPDATE SET
                  team_name=excluded.team_name, position=excluded.position,
                  played=excluded.played, won=excluded.won, draw=excluded.draw,
                  lost=excluded.lost, goals_for=excluded.goals_for,
                  goals_against=excluded.goals_against, points=excluded.points,
                  retrieved_at=excluded.retrieved_at""",
                rows,
            )
        for item in standings:
            self.record_source_observation(
                entity_type="standing",
                entity_id=f"{item.competition_id}:{item.season or 0}:{item.team_id}",
                source_name=str(getattr(item, "source_name", None) or {
                    "fd": "football-data.org", "apifootball": "API-Football"
                }.get(str(item.team_id).partition(":")[0], "unknown_provider")),
                source_url=getattr(item, "source_url", None), retrieved_at=retrieved_at,
                payload={"position": item.position, "played": item.played,
                         "won": item.won, "draw": item.draw, "lost": item.lost,
                         "goals_for": item.goals_for, "goals_against": item.goals_against,
                         "points": item.points},
            )
        return len(rows)

    def recent_team_risk_evidence(self, team_ids: Iterable[str], *, since: str) -> dict[str, list[dict]]:
        """Return fresh reported injury/suspension items by team; never treat RSS as confirmed."""
        ids = list(dict.fromkeys(str(team_id) for team_id in team_ids if team_id))
        if not ids:
            return {}
        placeholders = ",".join("?" for _ in ids)
        with self.connect() as con:
            rows = con.execute(
                f"SELECT subject_id,evidence_type,status,source_name,source_url,published_at,"
                f"retrieved_at,confidence,details_json FROM evidence "
                f"WHERE subject_id IN ({placeholders}) "
                "AND evidence_type IN ('injury','suspension') "
                "AND status IN ('reported','confirmed') "
                "AND COALESCE(published_at,retrieved_at)>=? "
                "AND (confidence IS NULL OR confidence>=0.45) "
                "ORDER BY COALESCE(published_at,retrieved_at) DESC",
                (*ids, since),
            ).fetchall()
        result: dict[str, list[dict]] = {}
        for row in rows:
            item = dict(row)
            try:
                item["details"] = json.loads(item.pop("details_json") or "{}")
            except (TypeError, ValueError, json.JSONDecodeError):
                item["details"] = {}
            result.setdefault(item["subject_id"], []).append(item)
        return result

    def record_source_observation(
        self, *, entity_type: str, entity_id: str, source_name: str,
        retrieved_at: str, payload: object, source_url: str | None = None,
        published_at: str | None = None, evidence_status: str | None = None,
        details: dict | None = None,
    ) -> str:
        """Append an immutable, timestamped source observation (deduplicated by exact content/time)."""
        retrieved = datetime.fromisoformat(str(retrieved_at).replace("Z", "+00:00"))
        if retrieved.tzinfo is None or retrieved.utcoffset() is None:
            raise ValueError("retrieved_at must be timezone-aware")
        if published_at:
            published = datetime.fromisoformat(str(published_at).replace("Z", "+00:00"))
            if published.tzinfo is None or published.utcoffset() is None:
                raise ValueError("published_at must be timezone-aware")
        source_urls = {
            "football-data.org": "https://www.football-data.org/documentation/api",
            "OpenLigaDB": "https://api.openligadb.de",
            "API-Football": "https://www.api-football.com/documentation-v3",
            "Sportmonks": "https://docs.sportmonks.com/v3",
            "OpenFootball archive": "https://github.com/openfootball/football.json",
            "the-odds-api": "https://the-odds-api.com/liveapi/guides/v4/",
            "api-football": "https://www.api-football.com/documentation-v3",
            "sportmonks": "https://docs.sportmonks.com/v3",
            "openligadb": "https://api.openligadb.de",
            "openfootball-json": "https://github.com/openfootball/football.json",
            "openfootball-world": "https://github.com/openfootball/world",
        }
        source_url = source_url or source_urls.get(source_name)
        payload_json = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
        payload_hash = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
        identity = "|".join((
            str(entity_type), str(entity_id), str(source_name), str(source_url or ""),
            str(published_at or ""), str(retrieved_at), str(evidence_status or ""), payload_hash,
        ))
        observation_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        with self.connect() as con:
            con.execute(
                """INSERT OR IGNORE INTO source_observations
                   (observation_id,entity_type,entity_id,source_name,source_url,
                    published_at,retrieved_at,evidence_status,payload_sha256,details_json)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (observation_id, entity_type, entity_id, source_name, source_url,
                 published_at, retrieved_at, evidence_status, payload_hash,
                 json.dumps(details or {}, ensure_ascii=False, sort_keys=True)),
            )
        return observation_id

    def list_source_observations(
        self, entity_type: str, entity_id: str
    ) -> list[dict]:
        with self.connect() as con:
            rows = con.execute(
                """SELECT * FROM source_observations
                   WHERE entity_type=? AND entity_id=? ORDER BY retrieved_at,observation_id""",
                (entity_type, entity_id),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["details"] = json.loads(item.pop("details_json") or "{}")
            result.append(item)
        return result

    def upsert_evidence(self, evidence_items: Iterable[object]) -> int:
        items = list(evidence_items)
        for item in items:
            if (
                item.evidence_type.value == "injury"
                and item.status.value == "confirmed"
                and not (
                    item.details.get("official_source_verified") is True
                    and str(item.details.get("confirmation_basis") or "").strip()
                )
            ):
                raise ValueError(
                    "confirmed injury requires official_source_verified=true "
                    "and a non-empty confirmation_basis"
                )
        rows = [
            (item.evidence_id, item.subject_id, item.evidence_type.value, item.status.value,
             item.source_name, item.source_url,
             item.published_at.isoformat() if item.published_at else None,
             item.retrieved_at.isoformat(),
             item.valid_from.isoformat() if item.valid_from else None,
             item.confidence, json.dumps(item.details, ensure_ascii=False, sort_keys=True))
            for item in items
        ]
        if not rows:
            return 0
        with self.connect() as con:
            con.executemany(
                """INSERT INTO evidence
                (evidence_id, subject_id, evidence_type, status, source_name, source_url,
                 published_at, retrieved_at, valid_from, confidence, details_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(evidence_id, subject_id) DO UPDATE SET
                  evidence_type=excluded.evidence_type, status=excluded.status,
                  source_name=excluded.source_name, source_url=excluded.source_url,
                  published_at=excluded.published_at, retrieved_at=excluded.retrieved_at,
                  valid_from=excluded.valid_from, confidence=excluded.confidence,
                  details_json=excluded.details_json""",
                rows,
            )
        for item in items:
            self.record_source_observation(
                entity_type="evidence",
                entity_id=f"{item.evidence_id}:{item.subject_id}",
                source_name=item.source_name,
                source_url=item.source_url,
                published_at=item.published_at.isoformat() if item.published_at else None,
                retrieved_at=item.retrieved_at.isoformat(),
                evidence_status=item.status.value,
                payload={
                    "evidence_type": item.evidence_type.value,
                    "subject_id": item.subject_id,
                    "valid_from": item.valid_from.isoformat() if item.valid_from else None,
                    "confidence": item.confidence,
                    "details": item.details,
                },
                details={"evidence_id": item.evidence_id, "subject_id": item.subject_id},
            )
        return len(rows)

    def upsert_news_articles(self, articles: Iterable[object]) -> int:
        articles = list(articles)
        retrieved_at = datetime.now(timezone.utc).isoformat()
        rows = [
            (item.article_id, item.source_name, item.title, item.summary, item.url,
             item.published_at.isoformat() if item.published_at else None,
             item.retrieved_at.isoformat() if getattr(item, "retrieved_at", None) else retrieved_at)
            for item in articles
        ]
        if not rows:
            return 0
        with self.connect() as con:
            con.executemany(
                "INSERT INTO news_articles "
                "(article_id,source_name,title,summary,source_url,published_at,retrieved_at) "
                "VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(article_id) DO UPDATE SET "
                "source_name=excluded.source_name,title=excluded.title,"
                "summary=excluded.summary,source_url=excluded.source_url,"
                "published_at=excluded.published_at,retrieved_at=excluded.retrieved_at",
                rows,
            )
        for item in articles:
            self.record_source_observation(
                entity_type="news_article", entity_id=item.article_id,
                source_name=item.source_name, source_url=item.url,
                published_at=item.published_at.isoformat() if item.published_at else None,
                retrieved_at=(item.retrieved_at.isoformat()
                              if getattr(item, "retrieved_at", None) else retrieved_at),
                payload={"title": item.title, "summary": item.summary},
            )
        return len(rows)

    def latest_market_odds(
        self, match_ids: Iterable[str], *, since: str
    ) -> dict[str, dict[tuple[str, str], float]]:
        """Return the best current price across the latest snapshot from each provider."""
        ids = list(dict.fromkeys(str(item) for item in match_ids if item))
        if not ids:
            return {}
        placeholders = ",".join("?" for _ in ids)
        with self.connect() as con:
            rows = con.execute(
                f"""SELECT match_id,provider_event_id,market,selection,best_odds,captured_at
                    FROM market_snapshots
                    WHERE match_id IN ({placeholders})
                      AND captured_at>=? AND best_odds IS NOT NULL
                    ORDER BY captured_at DESC""",
                (*ids, since),
            ).fetchall()
        latest_by_provider: dict[tuple[str, str, str, str], tuple[str, float]] = {}
        for row in rows:
            provider_event = str(row["provider_event_id"] or "")
            provider = "api-football" if provider_event.startswith("apifootball:") else "the-odds-api"
            key = (row["match_id"], row["market"], row["selection"], provider)
            if key not in latest_by_provider:
                latest_by_provider[key] = (
                    str(row["captured_at"]), float(row["best_odds"])
                )
        result: dict[str, dict[tuple[str, str], float]] = {}
        for (match_id, market, selection, _provider), (_captured_at, odds) in latest_by_provider.items():
            market_key = (market, selection)
            current = result.setdefault(match_id, {}).get(market_key)
            if current is None or odds > current:
                result[match_id][market_key] = odds
        return result

    def upsert_market_snapshots(self, snapshots: Iterable[dict[str, object]]) -> int:
        snapshots = list(snapshots)
        rows = [
            (item["match_id"], item.get("provider_event_id"), item["captured_at"],
             item["market"], item["selection"], item.get("line") or 0,
             item.get("best_odds"), item.get("average_odds"), item.get("fair_probability"),
             item.get("bookmaker_count") or 0)
            for item in snapshots
        ]
        if not rows:
            return 0
        with self.connect() as con:
            con.executemany(
                """INSERT INTO market_snapshots
                (match_id, provider_event_id, captured_at, market, selection, line,
                 best_odds, average_odds, fair_probability, bookmaker_count)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(match_id, captured_at, market, selection, line) DO UPDATE SET
                  provider_event_id=excluded.provider_event_id,
                  best_odds=excluded.best_odds, average_odds=excluded.average_odds,
                  fair_probability=excluded.fair_probability,
                  bookmaker_count=excluded.bookmaker_count""",
                rows,
            )
        quote_rows = []
        for item in snapshots:
            provider_event_id = str(item.get("provider_event_id") or "")
            provider = "api-football" if provider_event_id.startswith("apifootball:") else "the-odds-api"
            for quote in item.get("bookmaker_quotes") or []:
                bookmaker = str(quote.get("bookmaker") or "").strip()
                odds = quote.get("odds")
                if bookmaker and isinstance(odds, (int, float)) and float(odds) > 1:
                    quote_rows.append((
                        str(item["match_id"]), str(item["captured_at"]), bookmaker,
                        str(item["market"]), str(item["selection"]),
                        float(item.get("line") or 0), float(odds), provider,
                    ))
        if quote_rows:
            with self.connect() as con:
                con.executemany(
                    """INSERT INTO market_quote_snapshots
                    (match_id,captured_at,bookmaker,market,selection,line,odds,provider)
                    VALUES (?,?,?,?,?,?,?,?)
                    ON CONFLICT(match_id,captured_at,bookmaker,market,selection,line)
                    DO UPDATE SET odds=excluded.odds,provider=excluded.provider""",
                    quote_rows,
                )
        for item in snapshots:
            provider_event_id = str(item.get("provider_event_id") or "")
            source = "api-football" if provider_event_id.startswith("apifootball:") else "the-odds-api"
            self.record_source_observation(
                entity_type="market_snapshot",
                entity_id=f"{item['match_id']}:{item['market']}:{item['selection']}:{item.get('line') or 0}",
                source_name=source, retrieved_at=str(item["captured_at"]),
                payload=item, details={"provider_event_id": provider_event_id},
            )
        return len(rows)

    def upsert_advanced_stats(self, stats_items: Iterable[dict[str, object]]) -> int:
        stats_items = list(stats_items)
        rows = [
            (item["match_id"], item["provider"], item.get("provider_fixture_id"),
             item.get("competition_id"), item.get("kickoff"), item["retrieved_at"],
             json.dumps(item.get("stats") or {}, ensure_ascii=False, sort_keys=True),
             item.get("raw_json"))
            for item in stats_items
        ]
        if not rows:
            return 0
        with self.connect() as con:
            con.executemany(
                """INSERT INTO advanced_stats
                (match_id, provider, provider_fixture_id, competition_id, kickoff,
                 retrieved_at, stats_json, raw_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(match_id, provider) DO UPDATE SET
                  provider_fixture_id=excluded.provider_fixture_id,
                  competition_id=excluded.competition_id, kickoff=excluded.kickoff,
                  retrieved_at=excluded.retrieved_at, stats_json=excluded.stats_json,
                  raw_json=excluded.raw_json""",
                rows,
            )
        for item in stats_items:
            self.record_source_observation(
                entity_type="advanced_stats", entity_id=f"{item['match_id']}:{item['provider']}",
                source_name=str(item["provider"]), retrieved_at=str(item["retrieved_at"]),
                payload=item.get("stats") or {},
                details={"provider_fixture_id": item.get("provider_fixture_id"),
                         "competition_id": item.get("competition_id"), "kickoff": item.get("kickoff")},
            )
        return len(rows)

    def upsert_team_stat_snapshots(self, snapshots: Iterable[dict[str, object]]) -> int:
        snapshots = list(snapshots)
        rows = [
            (item["team_id"], item["team_name"], item["competition_id"],
             item["as_of_utc"], item["window_matches"],
             json.dumps(item.get("stats") or {}, ensure_ascii=False, sort_keys=True))
            for item in snapshots
        ]
        if not rows:
            return 0
        with self.connect() as con:
            con.executemany(
                """INSERT INTO team_stat_snapshots
                (team_id, team_name, competition_id, as_of_utc, window_matches, stats_json)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(team_id, as_of_utc, window_matches) DO UPDATE SET
                  team_name=excluded.team_name, competition_id=excluded.competition_id,
                  stats_json=excluded.stats_json""",
                rows,
            )
        for item in snapshots:
            self.record_source_observation(
                entity_type="team_stat_snapshot",
                entity_id=f"{item['team_id']}:{item['as_of_utc']}:{item['window_matches']}",
                source_name=str(item.get("provider") or "derived_team_statistics"),
                retrieved_at=str(item.get("retrieved_at") or datetime.now(timezone.utc).isoformat()),
                payload=item.get("stats") or {},
                details={"competition_id": item["competition_id"],
                         "as_of_utc": item["as_of_utc"], "window_matches": item["window_matches"]},
            )
        return len(rows)

    def load_advanced_history(self, team_ids: Iterable[str], *, before: datetime) -> list[object]:
        """Load finished advanced-stat matches for exact team IDs across competitions.

        Exact IDs only: no fuzzy team-name joins are permitted in production.
        Missing provider metrics remain None and future matches are excluded.
        """
        from .advanced_features import AdvancedMatch

        if before.tzinfo is None or before.utcoffset() is None:
            raise ValueError("before must be timezone-aware")
        requested_values = [team_ids] if isinstance(team_ids, str) else team_ids
        ids = list(dict.fromkeys(str(item) for item in requested_values if item))
        if not ids:
            return []
        # Cross-provider identity bridge: only a single exact normalized-name
        # pair (one requested ID + one alternate ID) is eligible. Any collision
        # or multiple aliases is deliberately left unresolved.
        from .identity import normalize_team_name

        canonical_ids = set(ids)
        alias_to_canonical: dict[str, str] = {team_id: team_id for team_id in ids}
        with self.connect() as con:
            team_rows = con.execute(
                "SELECT team_id, team_name FROM teams"
            ).fetchall()
        by_name: dict[str, set[str]] = {}
        names_by_id: dict[str, str] = {}
        for team_row in team_rows:
            team_id = str(team_row["team_id"])
            normalized = normalize_team_name(str(team_row["team_name"]))
            if normalized:
                by_name.setdefault(normalized, set()).add(team_id)
                names_by_id[team_id] = normalized
        requested_by_name: dict[str, list[str]] = {}
        for requested_id in ids:
            normalized = names_by_id.get(requested_id)
            if normalized:
                requested_by_name.setdefault(normalized, []).append(requested_id)
        for normalized, requested_matches in requested_by_name.items():
            candidates = by_name.get(normalized, set())
            if len(requested_matches) != 1 or len(candidates) != 2:
                continue
            requested_id = requested_matches[0]
            alternates = candidates - {requested_id}
            if len(alternates) != 1:
                continue
            alternate_id = next(iter(alternates))
            canonical_ids.add(alternate_id)
            alias_to_canonical[alternate_id] = requested_id
        ids = sorted(canonical_ids)
        placeholders = ",".join("?" for _ in ids)
        with self.connect() as con:
            if len(ids) == 1 and ids[0].startswith("openmatchday:"):
                # Backward-compatible competition-scoped diagnostic read.
                # Production prediction calls always pass exact team IDs.
                rows = con.execute(
                    """SELECT m.kickoff,m.home_team_id,m.away_team_id,m.home_score,m.away_score,
                              m.competition_id,a.stats_json
                       FROM matches m JOIN advanced_stats a
                         ON a.match_id=m.match_id
                        AND a.provider=(
                            SELECT a2.provider FROM advanced_stats a2
                            WHERE a2.match_id=m.match_id
                            ORDER BY a2.retrieved_at DESC, a2.provider ASC LIMIT 1
                        )
                       WHERE lower(m.status)='finished'
                         AND m.home_score IS NOT NULL AND m.away_score IS NOT NULL
                         AND m.competition_id=?
                       ORDER BY m.kickoff""",
                    ids,
                ).fetchall()
            else:
                rows = con.execute(
                    f"""SELECT m.kickoff,m.home_team_id,m.away_team_id,m.home_score,m.away_score,
                               m.competition_id,a.stats_json
                        FROM matches m JOIN advanced_stats a
                          ON a.match_id=m.match_id
                         AND a.provider=(
                             SELECT a2.provider FROM advanced_stats a2
                             WHERE a2.match_id=m.match_id
                             ORDER BY a2.retrieved_at DESC, a2.provider ASC LIMIT 1
                         )
                        WHERE lower(m.status)='finished'
                          AND m.home_score IS NOT NULL AND m.away_score IS NOT NULL
                          AND (m.home_team_id IN ({placeholders}) OR m.away_team_id IN ({placeholders}))
                        ORDER BY m.kickoff""",
                    (*ids, *ids),
                ).fetchall()
        result = []
        cutoff = before.astimezone(timezone.utc)
        for row in rows:
            kickoff = datetime.fromisoformat(row["kickoff"])
            if kickoff.astimezone(timezone.utc) >= cutoff:
                continue
            try:
                stats = json.loads(row["stats_json"] or "{}")
            except (TypeError, ValueError, json.JSONDecodeError):
                stats = {}

            # Sportmonks stores statistics as typed rows, not flat canonical
            # keys. Normalize only recognized labels and explicit home/away locations.
            typed = stats.get("statistics")
            if isinstance(typed, list):
                aliases = {
                    "expected goals": "xg", "expected goals (xg)": "xg", "xg": "xg",
                    "shots total": "shots", "total shots": "shots",
                    "shots on target": "shots_on_target", "shots on goal": "shots_on_target",
                    "big chances": "big_chances",
                    "corner kicks": "corners", "corners": "corners",
                    "fouls": "fouls", "yellow cards": "yellow_cards",
                    "red cards": "red_cards", "dangerous attacks": "dangerous_attacks",
                }
                for item in typed:
                    if not isinstance(item, dict):
                        continue
                    location = str(item.get("location") or "").strip().casefold()
                    if location not in {"home", "away"}:
                        continue
                    type_info = item.get("type")
                    label = type_info.get("name") if isinstance(type_info, dict) else item.get("name")
                    canonical = aliases.get(" ".join(str(label or "").casefold().split()))
                    if not canonical:
                        continue
                    data = item.get("data")
                    value = data.get("value") if isinstance(data, dict) else item.get("value")
                    if value is not None:
                        stats.setdefault(f"{location}_{canonical}", value)

            def number(*keys: str, cast=float):
                for key in keys:
                    value = stats.get(key)
                    if value is None or value == "":
                        continue
                    try:
                        parsed = cast(value)
                        if parsed >= 0:
                            return parsed
                    except (TypeError, ValueError, OverflowError):
                        continue
                return None

            def minutes(*keys: str) -> tuple[int, ...]:
                import re
                for key in keys:
                    value = stats.get(key)
                    if value is None:
                        continue
                    found = re.findall(r"(?<!\d)(\d{1,3})(?:\+\d{1,2})?(?!\d)", str(value))
                    parsed = tuple(int(item) for item in found if 1 <= int(item) <= 130)
                    if parsed:
                        return parsed
                return ()

            result.append(AdvancedMatch(
                kickoff=kickoff,
                home_team_id=alias_to_canonical.get(row["home_team_id"], row["home_team_id"]),
                away_team_id=alias_to_canonical.get(row["away_team_id"], row["away_team_id"]),
                home_goals=int(row["home_score"]),
                away_goals=int(row["away_score"]), competition_id=row["competition_id"],
                home_xg=number("home_xg"), away_xg=number("away_xg"),
                home_shots=number("home_shots", cast=int), away_shots=number("away_shots", cast=int),
                home_shots_on_target=number("home_shots_on_target", "home_sot", "home_target", cast=int),
                away_shots_on_target=number("away_shots_on_target", "away_sot", "away_target", cast=int),
                home_big_chances=number("home_big_chances", cast=int),
                away_big_chances=number("away_big_chances", cast=int),
                home_corners=number("home_corners", cast=int), away_corners=number("away_corners", cast=int),
                home_fouls=number("home_fouls", cast=int), away_fouls=number("away_fouls", cast=int),
                home_yellow_cards=number("home_yellow", "home_yellow_cards", cast=int),
                away_yellow_cards=number("away_yellow", "away_yellow_cards", cast=int),
                home_red_cards=number("home_red", "home_red_cards", cast=int),
                away_red_cards=number("away_red", "away_red_cards", cast=int),
                home_dangerous_attacks=number("home_dangerous_attacks", cast=int),
                away_dangerous_attacks=number("away_dangerous_attacks", cast=int),
                home_goal_minutes=minutes("home_goal_minutes"),
                away_goal_minutes=minutes("away_goal_minutes"),
            ))
        return result

    def load_history(self, competition_id: str, *, before: datetime) -> list[HistoricalMatch]:
        if before.tzinfo is None or before.utcoffset() is None:
            raise ValueError("before must be timezone-aware")
        with self.connect() as con:
            rows = con.execute(
                """SELECT kickoff, home_team_id, away_team_id, home_score, away_score
                FROM matches
                WHERE competition_id=? AND lower(status)='finished'
                  AND home_score IS NOT NULL AND away_score IS NOT NULL
                ORDER BY kickoff""",
                (competition_id,),
            ).fetchall()
        result = []
        for row in rows:
            kickoff = datetime.fromisoformat(row["kickoff"])
            if kickoff >= before:
                continue
            result.append(HistoricalMatch(
                kickoff=kickoff,
                home_team_id=row["home_team_id"],
                away_team_id=row["away_team_id"],
                home_goals=row["home_score"],
                away_goals=row["away_score"],
                competition_id=competition_id,
            ))
        return result

    def load_team_history(
        self, team_ids: Iterable[str], *, before: datetime
    ) -> list[HistoricalMatch]:
        """Load leakage-safe finished matches for selected teams across all competitions."""
        if before.tzinfo is None or before.utcoffset() is None:
            raise ValueError("before must be timezone-aware")
        ids = list(dict.fromkeys(str(item) for item in team_ids if item))
        if not ids:
            return []
        placeholders = ",".join("?" for _ in ids)
        with self.connect() as con:
            rows = con.execute(
                f"""SELECT kickoff,home_team_id,away_team_id,home_score,away_score,competition_id
                    FROM matches
                    WHERE lower(status)='finished'
                      AND home_score IS NOT NULL AND away_score IS NOT NULL
                      AND (home_team_id IN ({placeholders}) OR away_team_id IN ({placeholders}))
                    ORDER BY kickoff""",
                (*ids, *ids),
            ).fetchall()
        result = []
        for row in rows:
            kickoff = datetime.fromisoformat(row["kickoff"])
            if kickoff >= before:
                continue
            result.append(HistoricalMatch(
                kickoff=kickoff,
                home_team_id=row["home_team_id"],
                away_team_id=row["away_team_id"],
                home_goals=row["home_score"],
                away_goals=row["away_score"],
                competition_id=row["competition_id"],
            ))
        return result

    def upcoming_fixtures(self, competition_id: str, *, after: datetime, limit: int = 100) -> list[Match]:
        """Return the upcoming fixture window, ordered by kickoff."""
        if after.tzinfo is None or after.utcoffset() is None:
            raise ValueError("after must be timezone-aware")
        if limit < 1:
            raise ValueError("limit must be positive")
        with self.connect() as con:
            rows = con.execute(
                """SELECT m.match_id, m.competition_id, m.home_team_id, m.away_team_id,
                          m.kickoff, m.status, m.home_score, m.away_score,
                          h.team_name AS home_name, a.team_name AS away_name
                   FROM matches m
                   LEFT JOIN teams h ON h.team_id=m.home_team_id
                   LEFT JOIN teams a ON a.team_id=m.away_team_id
                   WHERE m.competition_id=? AND lower(m.status) IN ('timed','scheduled')
                     AND m.kickoff>=?
                   ORDER BY m.kickoff LIMIT ?""",
                (competition_id, after.astimezone(timezone.utc).isoformat(), limit),
            ).fetchall()
        return [
            Match(
                match_id=row["match_id"], competition_id=row["competition_id"],
                home_team_id=row["home_team_id"], away_team_id=row["away_team_id"],
                kickoff=datetime.fromisoformat(row["kickoff"]), status=row["status"],
                home_score=row["home_score"], away_score=row["away_score"],
                home_team_name=row["home_name"], away_team_name=row["away_name"],
            )
            for row in rows
        ]

    def next_fixture(self, competition_id: str, *, after: datetime) -> Match | None:
        if after.tzinfo is None or after.utcoffset() is None:
            raise ValueError("after must be timezone-aware")
        with self.connect() as con:
            row = con.execute(
                """SELECT m.match_id, m.competition_id, m.home_team_id, m.away_team_id,
                          m.kickoff, m.status, m.home_score, m.away_score,
                          h.team_name AS home_name, a.team_name AS away_name
                   FROM matches m
                   LEFT JOIN teams h ON h.team_id=m.home_team_id
                   LEFT JOIN teams a ON a.team_id=m.away_team_id
                   WHERE m.competition_id=? AND lower(m.status) IN ('timed','scheduled')
                     AND m.kickoff>=?
                   ORDER BY m.kickoff LIMIT 1""",
                (competition_id, after.astimezone(timezone.utc).isoformat()),
            ).fetchone()
        if row is None:
            return None
        return Match(
            match_id=row["match_id"],
            competition_id=row["competition_id"],
            home_team_id=row["home_team_id"],
            away_team_id=row["away_team_id"],
            kickoff=datetime.fromisoformat(row["kickoff"]),
            status=row["status"],
            home_score=row["home_score"],
            away_score=row["away_score"],
            home_team_name=row["home_name"],
            away_team_name=row["away_name"],
        )

    @staticmethod
    def league_goal_averages(history: Iterable[HistoricalMatch]) -> tuple[float, float]:
        rows = list(history)
        if not rows:
            raise ValueError("no historical matches available to estimate league baselines")
        return (
            sum(match.home_goals for match in rows) / len(rows),
            sum(match.away_goals for match in rows) / len(rows),
        )

    def upsert_legacy_archive_records(self, records: Iterable[dict[str, object]]) -> int:
        imported_at = datetime.now(timezone.utc).isoformat()
        rows = [
            (str(item["dataset"]), str(item["record_id"]),
             str(item["source_key"]) if item.get("source_key") is not None else None,
             json.dumps(item.get("payload") or {}, ensure_ascii=False, sort_keys=True, default=str),
             imported_at)
            for item in records
        ]
        if not rows:
            return 0
        with self.connect() as con:
            con.executemany(
                """INSERT INTO legacy_archive_records
                (dataset, record_id, source_key, payload_json, imported_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(dataset, record_id) DO UPDATE SET
                  source_key=excluded.source_key,
                  payload_json=excluded.payload_json,
                  imported_at=excluded.imported_at""",
                rows,
            )
        return len(rows)

    def load_market_calibration_evidence(
        self, model_version: str, *, competition_id: str, before: datetime,
        limit: int = 1500, calibration_training_minimum: int = 100,
    ) -> dict[str, dict[str, object]]:
        """Build per-selection calibration evidence from strictly prior stored forecasts.

        Each validation probability is temperature-scaled using only outcomes that
        occurred earlier in the chronological sequence. A forecast is eligible only
        when it was generated before its fixture kickoff and the finished result was
        already recorded before the target kickoff.
        """
        import math
        from .calibration import (
            binary_temperature_scale, fit_binary_temperature,
            fit_temperature, temperature_scale,
        )
        from .markets import derive_markets
        from .models.poisson import DixonColesModel
        from .settlement import evaluate

        if before.tzinfo is None or before.utcoffset() is None:
            raise ValueError("before must be timezone-aware")
        if limit < 1 or calibration_training_minimum < 1:
            raise ValueError("calibration limits must be positive")
        cutoff = before.astimezone(timezone.utc)
        with self.connect() as con:
            rows = con.execute(
                """SELECT mp.generated_at,mp.expected_home_goals,mp.expected_away_goals,
                          mp.probabilities_json,m.kickoff,m.home_score,m.away_score,
                          m.updated_at
                   FROM model_predictions mp
                   JOIN matches m ON m.match_id=mp.match_id
                   WHERE mp.model_version=? AND m.competition_id=?
                     AND lower(m.status)='finished'
                     AND m.home_score IS NOT NULL AND m.away_score IS NOT NULL
                     AND mp.generated_at < m.kickoff AND m.kickoff < ?
                   ORDER BY m.kickoff DESC LIMIT ?""",
                (model_version, competition_id, cutoff.isoformat(), limit),
            ).fetchall()

        model = DixonColesModel()
        binary_rows: dict[str, list[tuple[float, int, datetime, datetime]]] = {}
        multiclass_rows: list[
            tuple[tuple[float, float, float], int, datetime, datetime]
        ] = []
        for row in reversed(rows):
            try:
                kickoff = datetime.fromisoformat(str(row["kickoff"]))
                if kickoff.tzinfo is None:
                    kickoff = kickoff.replace(tzinfo=timezone.utc)
                kickoff = kickoff.astimezone(timezone.utc)
                if kickoff + timedelta(hours=3) > cutoff:
                    continue
                generated = datetime.fromisoformat(str(row["generated_at"]))
                if generated.tzinfo is None or generated.astimezone(timezone.utc) >= kickoff:
                    continue
                validated = datetime.fromisoformat(str(row["updated_at"]))
                if validated.tzinfo is None:
                    validated = validated.replace(tzinfo=timezone.utc)
                validated = validated.astimezone(timezone.utc)
                if validated > cutoff:
                    continue
                payload = json.loads(row["probabilities_json"] or "{}")
                raw_1x2 = (
                    float(
                        payload["raw_home_win"]
                        if payload.get("raw_home_win") is not None
                        else payload["home_win"]
                    ),
                    float(
                        payload["raw_draw"]
                        if payload.get("raw_draw") is not None
                        else payload["draw"]
                    ),
                    float(
                        payload["raw_away_win"]
                        if payload.get("raw_away_win") is not None
                        else payload["away_win"]
                    ),
                )
                if (
                    any(not math.isfinite(value) or value < 0 for value in raw_1x2)
                    or sum(raw_1x2) <= 0
                ):
                    continue
                total = sum(raw_1x2)
                raw_1x2 = tuple(value / total for value in raw_1x2)
                actual = (
                    0 if int(row["home_score"]) > int(row["away_score"])
                    else 1 if int(row["home_score"]) == int(row["away_score"])
                    else 2
                )
                prior_multiclass = [
                    (probabilities, outcome)
                    for probabilities, outcome, prior_kickoff, _validated
                    in multiclass_rows
                    if prior_kickoff + timedelta(hours=3) <= kickoff
                ][-250:]
                current_1x2_temperature = (
                    fit_temperature(prior_multiclass)
                    if len(prior_multiclass) >= calibration_training_minimum
                    else 1.0
                )
                calibrated_1x2 = temperature_scale(
                    raw_1x2, current_1x2_temperature,
                )
                multiclass_rows.append((raw_1x2, actual, kickoff, validated))
                matrix = model.score_matrix(
                    float(row["expected_home_goals"]),
                    float(row["expected_away_goals"]),
                )
                # Double-chance calibration must see the same already-calibrated
                # 1X2 inputs that production will derive from for the target fixture.
                selections = derive_markets(
                    matrix, one_x_two_probabilities=calibrated_1x2,
                )
                for selection in selections:
                    if selection.market == "1X2":
                        continue
                    outcome = evaluate(
                        selection.market, selection.selection,
                        int(row["home_score"]), int(row["away_score"]),
                    )
                    if outcome is None:
                        continue
                    key = f"{selection.market}|{selection.selection}"
                    binary_rows.setdefault(key, []).append((
                        float(selection.probability), int(outcome),
                        kickoff, validated,
                    ))
            except (TypeError, ValueError, KeyError, OverflowError, json.JSONDecodeError):
                continue

        def binary_metrics(
            observations: list[tuple[float, int]],
        ) -> tuple[float, float, float]:
            count = len(observations)
            if not count:
                return 0.0, 0.0, 0.0
            brier = sum((probability - outcome) ** 2 for probability, outcome in observations) / count
            log_loss = -sum(
                math.log(max(1e-15, probability if outcome else 1.0 - probability))
                for probability, outcome in observations
            ) / count
            bins = [[0, 0.0, 0.0] for _ in range(10)]
            for probability, outcome in observations:
                index = min(9, int(probability * 10))
                bins[index][0] += 1
                bins[index][1] += probability
                bins[index][2] += outcome
            ece = sum(
                values[0] / count
                * abs(values[1] / values[0] - values[2] / values[0])
                for values in bins if values[0]
            )
            return brier, log_loss, ece

        def make_binary_evidence(
            key: str, observations: list[tuple[float, int, datetime, datetime]],
        ) -> dict[str, object] | None:
            if len(observations) <= calibration_training_minimum:
                return None
            scored_raw: list[tuple[float, int]] = []
            scored_calibrated: list[tuple[float, int]] = []
            scored_rows = []
            # Every ten-row block is calibrated only with earlier forecasts whose
            # results would have been available at the block's first kickoff.
            for block_start in range(
                calibration_training_minimum, len(observations), 10
            ):
                block_kickoff = observations[block_start][2]
                prefix = [
                    (probability, outcome)
                    for probability, outcome, kickoff, _validated
                    in observations[:block_start]
                    if kickoff + timedelta(hours=3) <= block_kickoff
                ][-250:]
                if len(prefix) < calibration_training_minimum:
                    continue
                temperature = fit_binary_temperature(prefix)
                for index in range(block_start, min(block_start + 10, len(observations))):
                    probability, outcome, _kickoff, _validated = observations[index]
                    scored_raw.append((probability, outcome))
                    scored_calibrated.append((
                        binary_temperature_scale(probability, temperature), outcome,
                    ))
                    scored_rows.append(observations[index])
            if not scored_rows:
                return None
            raw_brier, raw_log_loss, raw_ece = binary_metrics(scored_raw)
            brier, log_loss, ece = binary_metrics(scored_calibrated)
            temperature = fit_binary_temperature([
                (probability, outcome)
                for probability, outcome, _kickoff, _validated in observations[-250:]
            ])
            latest_prediction = max(item[2] for item in scored_rows)
            latest_validation = latest_prediction + timedelta(hours=3)
            return {
                "sample_size": len(scored_rows),
                "ece": ece, "raw_ece": raw_ece,
                "brier": brier, "raw_brier": raw_brier,
                "log_loss": log_loss, "raw_log_loss": raw_log_loss,
                "temperature": temperature,
                "validated_at": latest_validation.isoformat(),
                "last_validation_kickoff": latest_prediction.isoformat(),
                "competition_id": competition_id,
                "calibration_scope": "rolling_competition_pre_match_oos",
            }

        result: dict[str, dict[str, object]] = {}
        for key, observations in binary_rows.items():
            evidence = make_binary_evidence(key, observations)
            if evidence is not None:
                result[key] = evidence

        if len(multiclass_rows) > calibration_training_minimum:
            raw_scores: list[tuple[tuple[float, float, float], int]] = []
            calibrated_scores: list[tuple[tuple[float, float, float], int]] = []
            scored_multiclass_rows = []
            for block_start in range(
                calibration_training_minimum, len(multiclass_rows), 10
            ):
                block_kickoff = multiclass_rows[block_start][2]
                prefix = [
                    (probabilities, actual)
                    for probabilities, actual, kickoff, _validated
                    in multiclass_rows[:block_start]
                    if kickoff + timedelta(hours=3) <= block_kickoff
                ][-250:]
                if len(prefix) < calibration_training_minimum:
                    continue
                temperature = fit_temperature(prefix)
                for index in range(block_start, min(block_start + 10, len(multiclass_rows))):
                    probabilities, actual, _kickoff, _validated = multiclass_rows[index]
                    raw_scores.append((probabilities, actual))
                    calibrated_scores.append((
                        temperature_scale(probabilities, temperature), actual,
                    ))
                    scored_multiclass_rows.append(multiclass_rows[index])

            def multiclass_metrics(
                observations: list[tuple[tuple[float, float, float], int]],
            ) -> tuple[float, float, float]:
                count = len(observations)
                brier = sum(
                    sum((probability - int(class_index == actual)) ** 2
                        for class_index, probability in enumerate(probabilities)) / 3.0
                    for probabilities, actual in observations
                ) / count
                log_loss = -sum(
                    math.log(max(1e-15, probabilities[actual]))
                    for probabilities, actual in observations
                ) / count
                bins = [[0, 0.0, 0.0] for _ in range(10)]
                for probabilities, actual in observations:
                    confidence = max(probabilities)
                    correct = int(probabilities.index(confidence) == actual)
                    index = min(9, int(confidence * 10))
                    bins[index][0] += 1
                    bins[index][1] += confidence
                    bins[index][2] += correct
                ece = sum(
                    values[0] / count
                    * abs(values[1] / values[0] - values[2] / values[0])
                    for values in bins if values[0]
                )
                return brier, log_loss, ece

            if not scored_multiclass_rows:
                return result
            raw_brier, raw_log_loss, raw_ece = multiclass_metrics(raw_scores)
            brier, log_loss, ece = multiclass_metrics(calibrated_scores)
            final_temperature = fit_temperature([
                (probabilities, actual)
                for probabilities, actual, _kickoff, _validated in multiclass_rows[-250:]
            ])
            result["1X2"] = {
                "sample_size": len(scored_multiclass_rows),
                "ece": ece, "raw_ece": raw_ece,
                "brier": brier, "raw_brier": raw_brier,
                "log_loss": log_loss, "raw_log_loss": raw_log_loss,
                "temperature": final_temperature,
                "validated_at": (
                    max(
                        item[2] for item in scored_multiclass_rows
                    ) + timedelta(hours=3)
                ).isoformat(),
                "last_validation_kickoff": max(
                    item[2] for item in scored_multiclass_rows
                ).isoformat(),
                "competition_id": competition_id,
                "calibration_scope": "rolling_competition_pre_match_oos",
            }
        return result

    def load_calibration_history(
        self, model_version: str, *, before: datetime, limit: int = 250,
        competition_id: str | None = None,
    ) -> list[tuple[tuple[float, float, float], int]]:
        """Load only earlier finished fixtures with a prediction captured before kickoff."""
        import math

        if before.tzinfo is None or before.utcoffset() is None:
            raise ValueError("before must be timezone-aware")
        if limit < 1:
            raise ValueError("limit must be positive")
        cutoff_dt = before.astimezone(timezone.utc)
        cutoff = cutoff_dt.isoformat()
        query = """SELECT mp.probabilities_json,m.home_score,m.away_score,
                          m.kickoff,m.updated_at
                   FROM model_predictions mp
                   JOIN matches m ON m.match_id=mp.match_id
                   WHERE mp.model_version=?
                     AND lower(m.status)='finished'
                     AND m.home_score IS NOT NULL AND m.away_score IS NOT NULL
                     AND m.kickoff < ?
                     AND mp.generated_at < m.kickoff"""
        params: list[object] = [model_version, cutoff]
        if competition_id is not None:
            query += " AND m.competition_id=?"
            params.append(competition_id)
        query += " ORDER BY m.kickoff DESC LIMIT ?"
        params.append(limit)
        with self.connect() as con:
            rows = con.execute(query, params).fetchall()
        history = []
        for row in reversed(rows):
            try:
                kickoff = datetime.fromisoformat(str(row["kickoff"]))
                if kickoff.tzinfo is None or kickoff.utcoffset() is None:
                    kickoff = kickoff.replace(tzinfo=timezone.utc)
                kickoff = kickoff.astimezone(timezone.utc)
                if kickoff + timedelta(hours=3) > cutoff_dt:
                    continue
                updated_at = datetime.fromisoformat(str(row["updated_at"]))
                if updated_at.tzinfo is None or updated_at.utcoffset() is None:
                    updated_at = updated_at.replace(tzinfo=timezone.utc)
                if updated_at.astimezone(timezone.utc) > cutoff_dt:
                    continue
                payload = json.loads(row["probabilities_json"] or "{}")
                probabilities = (
                    float(payload["raw_home_win"] if "raw_home_win" in payload else payload["home_win"]),
                    float(payload["raw_draw"] if "raw_draw" in payload else payload["draw"]),
                    float(payload["raw_away_win"] if "raw_away_win" in payload else payload["away_win"]),
                )
            except (TypeError, ValueError, KeyError, json.JSONDecodeError):
                continue
            if (
                any(not math.isfinite(value) or value < 0 for value in probabilities)
                or sum(probabilities) <= 0
            ):
                continue
            actual = (
                0 if row["home_score"] > row["away_score"]
                else 1 if row["home_score"] == row["away_score"]
                else 2
            )
            history.append((probabilities, actual))
        return history

    def upsert_model_prediction(self, match_id: str, model_version: str, generated_at: str,
                                expected_home_goals: float, expected_away_goals: float,
                                probabilities: dict[str, object]) -> None:
        with self.connect() as con:
            con.execute(
                """INSERT INTO model_predictions
                (match_id, model_version, generated_at, expected_home_goals,
                 expected_away_goals, probabilities_json)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(match_id, model_version) DO UPDATE SET
                  generated_at=excluded.generated_at,
                  expected_home_goals=excluded.expected_home_goals,
                  expected_away_goals=excluded.expected_away_goals,
                  probabilities_json=excluded.probabilities_json""",
                (match_id, model_version, generated_at, expected_home_goals,
                 expected_away_goals, json.dumps(probabilities, sort_keys=True)),
            )

    def upsert_model_predictions_batch(
        self,
        records: Iterable[tuple[str, str, str, float, float, dict[str, object]]],
    ) -> int:
        """Insert walk-forward/live predictions in one SQLite transaction."""
        rows = [
            (
                match_id, model_version, generated_at, expected_home_goals,
                expected_away_goals, json.dumps(probabilities, sort_keys=True),
            )
            for (
                match_id, model_version, generated_at, expected_home_goals,
                expected_away_goals, probabilities,
            ) in records
        ]
        if not rows:
            return 0
        with self.connect() as con:
            con.executemany(
                """INSERT INTO model_predictions
                (match_id, model_version, generated_at, expected_home_goals,
                 expected_away_goals, probabilities_json)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(match_id, model_version) DO UPDATE SET
                  generated_at=excluded.generated_at,
                  expected_home_goals=excluded.expected_home_goals,
                  expected_away_goals=excluded.expected_away_goals,
                  probabilities_json=excluded.probabilities_json""",
                rows,
            )
        return len(rows)

    def upsert_market_probabilities(self, match_id: str, model_version: str,
                                    generated_at: str, selections: Iterable[object]) -> int:
        rows = [
            (match_id, model_version, generated_at, item.market, item.selection,
             item.probability, item.fair_odds, item.offered_odds, item.expected_value)
            for item in selections
        ]
        if not rows:
            return 0
        with self.connect() as con:
            con.executemany(
                """INSERT INTO market_probabilities
                (match_id, model_version, generated_at, market, selection, probability,
                 fair_odds, offered_odds, expected_value)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(match_id, model_version, market, selection) DO UPDATE SET
                  generated_at=excluded.generated_at, probability=excluded.probability,
                  fair_odds=excluded.fair_odds, offered_odds=excluded.offered_odds,
                  expected_value=excluded.expected_value""",
                rows,
            )
        return len(rows)

    def normalize_daily_selection_dates(self, timezone_name: str) -> int:
        zone = ZoneInfo(timezone_name)
        corrected = 0
        with self.connect() as con:
            rows = con.execute(
                """SELECT s.selection_date, s.match_id, s.model_version, s.market,
                          s.selection, m.kickoff
                   FROM daily_selections s JOIN matches m ON m.match_id=s.match_id"""
            ).fetchall()
            for row in rows:
                actual_date = datetime.fromisoformat(row["kickoff"]).astimezone(zone).date().isoformat()
                if actual_date == row["selection_date"]:
                    continue
                duplicate = con.execute(
                    """SELECT 1 FROM daily_selections
                       WHERE selection_date=? AND match_id=? AND model_version=?
                         AND market=? AND selection=?""",
                    (actual_date, row["match_id"], row["model_version"],
                     row["market"], row["selection"]),
                ).fetchone()
                if duplicate:
                    con.execute(
                        """DELETE FROM daily_selections
                           WHERE selection_date=? AND match_id=? AND model_version=?
                             AND market=? AND selection=?""",
                        (row["selection_date"], row["match_id"], row["model_version"],
                         row["market"], row["selection"]),
                    )
                else:
                    con.execute(
                        """UPDATE daily_selections SET selection_date=?
                           WHERE selection_date=? AND match_id=? AND model_version=?
                             AND market=? AND selection=?""",
                        (actual_date, row["selection_date"], row["match_id"],
                         row["model_version"], row["market"], row["selection"]),
                    )
                corrected += 1
        return corrected

    def upsert_daily_selections(self, selection_date: str, match_id: str,
                                model_version: str, generated_at: str,
                                selections: Iterable[object]) -> int:
        rows = [
            (selection_date, match_id, model_version, generated_at, item.market,
             item.selection, item.probability, item.fair_odds, item.offered_odds,
             item.expected_value, "pending" if item.offered_odds is not None else "model_only_no_bookmaker_odds")
            for item in selections
        ]
        if not rows:
            return 0
        with self.connect() as con:
            con.executemany(
                """INSERT INTO daily_selections
                (selection_date, match_id, model_version, generated_at, market,
                 selection, probability, fair_odds, offered_odds, expected_value, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(selection_date, match_id, model_version, market, selection)
                DO UPDATE SET generated_at=excluded.generated_at,
                  probability=excluded.probability, fair_odds=excluded.fair_odds,
                  offered_odds=excluded.offered_odds, expected_value=excluded.expected_value,
                  status=CASE
                    WHEN daily_selections.status IN ('won','lost','void')
                    THEN daily_selections.status
                    ELSE excluded.status
                  END""",
                rows,
            )
        return len(rows)

    def summary_counts(self) -> dict[str, int]:
        tables = (
            "matches", "teams", "standings", "evidence", "news_articles",
            "market_snapshots", "market_probabilities", "model_predictions", "daily_selections",
            "advanced_stats", "team_stat_snapshots", "legacy_archive_records", "selection_settlements", "publication_log", "provider_payloads", "source_observations",
        )
        with self.connect() as con:
            return {
                table: int(con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                for table in tables
            }

    def begin_publication(self, publication_id: str, channel_id: str,
                          publication_date: str, content_hash: str) -> bool:
        """Claim an idempotent publication; sent/unknown/pending posts are never duplicated."""
        now = datetime.now(timezone.utc).isoformat()
        with self.connect() as con:
            day_row = con.execute(
                "SELECT status FROM publication_log WHERE channel_id=? AND publication_date=? "
                "AND status IN ('sent','pending','unknown') LIMIT 1",
                (channel_id, publication_date),
            ).fetchone()
            if day_row:
                return False
            row = con.execute(
                "SELECT status FROM publication_log WHERE publication_id=?",
                (publication_id,),
            ).fetchone()
            if row and row["status"] in {"sent", "pending", "unknown"}:
                return False
            if row:
                con.execute(
                    "UPDATE publication_log SET status='pending',last_error=NULL,updated_at=? "
                    "WHERE publication_id=?",
                    (now, publication_id),
                )
            else:
                con.execute(
                    "INSERT INTO publication_log "
                    "(publication_id,channel_id,publication_date,content_hash,status,updated_at) "
                    "VALUES(?,?,?,?,?,?)",
                    (publication_id, channel_id, publication_date, content_hash, "pending", now),
                )
        return True

    def finish_publication(self, publication_id: str, *, status: str,
                           message_id: str | None = None, error: str | None = None) -> None:
        if status not in {"sent", "failed", "unknown"}:
            raise ValueError("invalid publication status")
        now = datetime.now(timezone.utc).isoformat()
        published_at = now if status == "sent" else None
        with self.connect() as con:
            con.execute(
                "UPDATE publication_log SET status=?,message_id=?,published_at=?,"
                "last_error=?,updated_at=? WHERE publication_id=?",
                (status, message_id, published_at, error, now, publication_id),
            )

    def count_matches(self, competition_id: str | None = None) -> int:
        with self.connect() as con:
            if competition_id is None:
                return int(con.execute("SELECT COUNT(*) FROM matches").fetchone()[0])
            return int(con.execute("SELECT COUNT(*) FROM matches WHERE competition_id=?", (competition_id,)).fetchone()[0])
