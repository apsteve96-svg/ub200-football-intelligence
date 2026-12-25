"""Additive collectors for public, downloadable football datasets.

These adapters download published JSON/CSV files; they do not call upstream sports APIs.
Raw source records are kept in source-namespaced competitions to prevent duplicate
matches from silently inflating the existing production model's history.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from typing import Any
from urllib.parse import quote

import requests

OPENFOOTBALL_BASE = "https://raw.githubusercontent.com/openfootball/football.json/master"
OPENMATCHDAY_BASE = "https://raw.githubusercontent.com/oladeeayo/open-matchday/master"
OPENMATCHDAY_INDEX = f"{OPENMATCHDAY_BASE}/LEAGUE_INDEX.md"
OPENFOOTBALL_COMPETITIONS = {
    "PL": "en.1.json", "BL1": "de.1.json", "PD": "es.1.json",
    "FL1": "fr.1.json", "SA": "it.1.json", "DED": "nl.1.json",
    "PPL": "pt.1.json",
}
DEFAULT_OPENMATCHDAY_LEAGUES = (
    "ENG_1_premier-league", "ESP_1_la-liga", "GER_1_bundesliga",
    "ITA_1_serie-a", "FRA_1_ligue-1", "ENG_2_championship",
    "NED_1_eredivisie", "POR_1_primeira-liga", "BEL_1_pro-league",
    "TUR_1_super-lig", "SCO_1_premiership", "BRA_1_serie-a",
    "ARG_1_liga-profesional", "USA_1_mls", "SAU_1_pro-league",
)
OPENMATCHDAY_TZ = timezone(timedelta(hours=1), name="UTC+01:00")


class PublicDatasetError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class PublicMatch:
    match: Any
    provider: str
    source_url: str
    stats: dict[str, Any] | None = None
    raw: dict[str, Any] | None = None


def _slug(value: str) -> str:
    folded = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", folded.lower()).strip("-")


def _match_id(provider: str, competition: str, day: str, home: str, away: str) -> str:
    key = "|".join((competition, day, _slug(home), _slug(away)))
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
    return f"{provider}:{digest}"


def _team_id(name: str) -> str:
    slug = _slug(name)
    if not slug:
        raise PublicDatasetError("team name is empty after normalization")
    return f"public-team:{slug}"


def _parse_datetime(day: str, clock: str | None, zone=timezone.utc) -> datetime:
    try:
        raw = f"{day}T{clock or '12:00'}"
        return datetime.fromisoformat(raw).replace(tzinfo=zone).astimezone(timezone.utc)
    except (TypeError, ValueError) as exc:
        raise PublicDatasetError(f"invalid match date/time: {day} {clock or ''}") from exc


def _int(value: Any) -> int | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        result = int(float(str(value).strip()))
        return result if result >= 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def _number(value: Any) -> int | float | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        result = float(str(value).strip())
        if result < 0:
            return None
        return int(result) if result.is_integer() else result
    except (TypeError, ValueError, OverflowError):
        return None


class PublicFileDownloader:
    """Small resilient HTTP downloader with conservative retry and response limits."""

    def __init__(self, *, timeout: float = 25.0, session: Any = None, max_bytes: int = 30_000_000):
        if timeout <= 0 or max_bytes < 1:
            raise ValueError("timeout and max_bytes must be positive")
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.session = session or requests.Session()

    def text(self, url: str) -> str:
        last_error = None
        for attempt in range(3):
            try:
                response = self.session.get(
                    url,
                    headers={"User-Agent": "UB200-Personal-Football-Research/1.0"},
                    timeout=self.timeout,
                )
                if response.status_code == 404:
                    raise PublicDatasetError(f"dataset file not found: {url}")
                if response.status_code == 429 or response.status_code >= 500:
                    last_error = f"HTTP {response.status_code}"
                    if attempt < 2:
                        time.sleep(1.5 * (attempt + 1))
                        continue
                response.raise_for_status()
                content = response.content
                if len(content) > self.max_bytes:
                    raise PublicDatasetError(f"dataset file exceeds {self.max_bytes} bytes")
                return content.decode("utf-8-sig")
            except requests.RequestException as exc:
                last_error = type(exc).__name__
                if attempt < 2:
                    time.sleep(1.5 * (attempt + 1))
        raise PublicDatasetError(f"download failed ({last_error}): {url}")


class OpenFootballJSONCollector:
    """Collect openfootball/football.json fixtures and full-time results (CC0)."""

    def __init__(self, *, downloader: PublicFileDownloader | None = None):
        self.downloader = downloader or PublicFileDownloader()

    def collect(self, season: str, competitions: dict[str, str] | None = None) -> list[PublicMatch]:
        output: list[PublicMatch] = []
        for code, filename in (competitions or OPENFOOTBALL_COMPETITIONS).items():
            url = f"{OPENFOOTBALL_BASE}/{quote(season)}/{quote(filename)}"
            try:
                payload = json.loads(self.downloader.text(url))
            except PublicDatasetError:
                continue
            except json.JSONDecodeError as exc:
                raise PublicDatasetError(f"invalid JSON from {url}") from exc
            for row in payload.get("matches", []):
                if not isinstance(row, dict):
                    continue
                home, away, day = row.get("team1"), row.get("team2"), row.get("date")
                if not home or not away or not day:
                    continue
                kickoff = _parse_datetime(str(day), row.get("time"), timezone.utc)
                score = row.get("score") or {}
                ft = score.get("ft") if isinstance(score, dict) else None
                hg = _int(ft[0]) if isinstance(ft, list) and len(ft) == 2 else None
                ag = _int(ft[1]) if isinstance(ft, list) and len(ft) == 2 else None
                if hg is None or ag is None:
                    hg = ag = None
                match = _make_match(
                    provider="openfootball", competition=f"openfootball:{code}",
                    kickoff=kickoff, home=str(home), away=str(away),
                    status="finished" if hg is not None else "scheduled",
                    home_score=hg, away_score=ag,
                )
                output.append(PublicMatch(match, "openfootball", url, raw=row))
        return output


def _make_match(*, provider: str, competition: str, kickoff: datetime,
                home: str, away: str, status: str,
                home_score: int | None, away_score: int | None):
    from ..domain import Match
    day = kickoff.date().isoformat()
    return Match(
        match_id=_match_id(provider, competition, day, home, away),
        competition_id=competition,
        home_team_id=_team_id(home),
        away_team_id=_team_id(away),
        kickoff=kickoff,
        status=status,
        home_score=home_score,
        away_score=away_score,
        home_team_name=home,
        away_team_name=away,
    )


class OpenMatchdayCSVCollector:
    """Collect the publisher's explicitly non-commercial public CSV snapshots."""

    def __init__(self, *, downloader: PublicFileDownloader | None = None, season_code: str = "2627"):
        if not re.fullmatch(r"\d{4}", season_code):
            raise ValueError("season_code must contain four digits, e.g. 2627")
        self.downloader = downloader or PublicFileDownloader()
        self.season_code = season_code

    @staticmethod
    def _parse_rows(text: str) -> list[dict[str, str]]:
        return list(csv.DictReader(io.StringIO(text)))

    def collect_league(self, folder: str) -> list[PublicMatch]:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", folder):
            raise ValueError("invalid Open-Matchday folder")
        base = f"{OPENMATCHDAY_BASE}/data/{folder}"
        competition = f"openmatchday:{folder}"
        output: list[PublicMatch] = []
        for kind in ("results", "fixtures"):
            url = f"{base}/{kind}_{self.season_code}.csv"
            try:
                rows = self._parse_rows(self.downloader.text(url))
            except PublicDatasetError:
                continue
            for row in rows:
                home, away, day = row.get("home"), row.get("away"), row.get("date")
                if not home or not away or not day:
                    continue
                kickoff = _parse_datetime(day, row.get("time"), OPENMATCHDAY_TZ)
                hg, ag = _int(row.get("ft_home")), _int(row.get("ft_away"))
                finished = kind == "results" and hg is not None and ag is not None
                if not finished:
                    hg = ag = None
                match = _make_match(
                    provider="openmatchday", competition=competition,
                    kickoff=kickoff, home=home, away=away,
                    status="finished" if finished else "scheduled",
                    home_score=hg, away_score=ag,
                )
                stats = None
                if finished:
                    stats = {
                        key: _number(value)
                        for key, value in row.items()
                        if key not in {"date", "time", "home", "away", "source", "ft_result", "ht_result", "goal_minutes"}
                    }
                    stats["goal_minutes"] = row.get("goal_minutes") or None
                    stats["source_row_provider"] = row.get("source") or None
                output.append(PublicMatch(match, "openmatchday", url, stats=stats, raw=row))
        return output

    def list_leagues(self) -> list[str]:
        text = self.downloader.text(OPENMATCHDAY_INDEX)
        folders = re.findall(r"^\|\s+`([A-Za-z0-9_-]+)`\s+\|", text, flags=re.MULTILINE)
        return list(dict.fromkeys(folders))

    def collect(self, *, all_leagues: bool = False, leagues: tuple[str, ...] = DEFAULT_OPENMATCHDAY_LEAGUES,
                max_workers: int = 6) -> tuple[list[PublicMatch], dict[str, str]]:
        targets = self.list_leagues() if all_leagues else list(leagues)
        collected: list[PublicMatch] = []
        failures: dict[str, str] = {}
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {pool.submit(self.collect_league, folder): folder for folder in targets}
            for future in as_completed(futures):
                folder = futures[future]
                try:
                    rows = future.result()
                    if rows:
                        collected.extend(rows)
                    else:
                        failures[folder] = "no published results/fixtures file for configured season"
                except Exception as exc:
                    failures[folder] = f"{type(exc).__name__}: {exc}"
        return collected, failures


def persist_public_matches(store: Any, records: list[PublicMatch]) -> dict[str, int]:
    """Persist source-namespaced fixtures and advanced stats without altering model history."""
    matches = [record.match for record in records]
    count = store.upsert_matches(matches)
    now = datetime.now(timezone.utc).isoformat()
    advanced = []
    for record in records:
        if record.stats is None:
            continue
        advanced.append({
            "match_id": record.match.match_id,
            "provider": record.provider,
            "provider_fixture_id": record.match.match_id,
            "competition_id": record.match.competition_id,
            "kickoff": record.match.kickoff.isoformat(),
            "retrieved_at": now,
            "stats": record.stats,
            "raw_json": json.dumps(record.raw or {}, ensure_ascii=False, sort_keys=True),
        })
    stats_count = store.upsert_advanced_stats(advanced)
    return {"matches": count, "advanced_stats": stats_count}
