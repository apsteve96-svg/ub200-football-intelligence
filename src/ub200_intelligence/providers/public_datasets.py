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
    "PPL": "pt.1.json", "ELC": "en.2.json", "BSA": "br.1.json",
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

    def collect_with_coverage(
        self, season: str, competitions: dict[str, str] | None = None
    ) -> tuple[list[PublicMatch], dict[str, dict[str, Any]]]:
        """Collect one season and report every requested competition file."""
        output: list[PublicMatch] = []
        coverage: dict[str, dict[str, Any]] = {}
        for code, filename in (competitions or OPENFOOTBALL_COMPETITIONS).items():
            url = f"{OPENFOOTBALL_BASE}/{quote(season)}/{quote(filename)}"
            try:
                payload = json.loads(self.downloader.text(url))
            except PublicDatasetError as exc:
                coverage[code] = {
                    "file": filename, "status": "unavailable",
                    "received": 0, "finished": 0, "detail": str(exc),
                }
                continue
            except json.JSONDecodeError as exc:
                coverage[code] = {
                    "file": filename, "status": "invalid_json",
                    "received": 0, "finished": 0,
                    "detail": f"{type(exc).__name__}: {exc}",
                }
                continue
            rows = payload.get("matches", []) if isinstance(payload, dict) else []
            if not isinstance(rows, list):
                coverage[code] = {
                    "file": filename, "status": "invalid_schema",
                    "received": 0, "finished": 0,
                    "detail": "matches must be a JSON array",
                }
                continue
            received = 0
            finished = 0
            for row in rows:
                if not isinstance(row, dict):
                    continue
                home, away, day = row.get("team1"), row.get("team2"), row.get("date")
                if not home or not away or not day:
                    continue
                try:
                    kickoff = _parse_datetime(str(day), row.get("time"), timezone.utc)
                except PublicDatasetError:
                    continue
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
                received += 1
                finished += int(hg is not None and ag is not None)
            coverage[code] = {
                "file": filename,
                "status": "available" if received else "empty",
                "received": received,
                "finished": finished,
                "scheduled_or_unscored": received - finished,
            }
        return output, coverage

    def collect(self, season: str, competitions: dict[str, str] | None = None) -> list[PublicMatch]:
        """Backward-compatible convenience method; use collect_with_coverage for audits."""
        rows, _coverage = self.collect_with_coverage(season, competitions)
        return rows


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


# Direct raw Football.TXT files from openfootball/world (public domain).
# Paths are versioned by season; refresh this manifest as the upstream repository grows.
OPENFOOTBALL_AFRICA_FILES = (
    "africa/algeria/2024-25_dz1.txt",
    "africa/angola/2025-26_ao1.txt",
    "africa/benin/2025-26_bj1.txt",
    "africa/botswana/2025-26_bw1.txt",
    "africa/cameroon/2024-25_cm1.txt",
    "africa/dr-congo/2024-25_cd1.txt",
    "africa/egypt/2024-25_eg1.txt",
    "africa/gabon/2026_ga1.txt",
    "africa/ghana/2025-26_gh1.txt",
    "africa/guinea-bissau/2025-26_gw1.txt",
    "africa/ivory-coast/2025-26_ci1.txt",
    "africa/kenya/2025-26_ke1.txt",
    "africa/malawi/2025_mw1.txt",
    "africa/mauritania/2025-26_mr1.txt",
    "africa/mauritius/2025-26_mu1.txt",
    "africa/morocco/2024-25_ma1.txt",
    "africa/niger/2025-26_ne1.txt",
    "africa/nigeria/2025-26_ng1.txt",
    "africa/nigeria/2025-26_ng2.txt",
    "africa/rwanda/2025-26_rw1.txt",
    "africa/senegal/2025-26_sn1.txt",
    "africa/south-africa/2024-25_za1.txt",
    "africa/tanzania/2025-26_tz1.txt",
    "africa/tunisia/2024-25_tn1.txt",
    "africa/uganda/2025-26_ug1.txt",
    "africa/zambia/2025-26_zm1.txt",
    "africa/zimbabwe/2025_zw1.txt",
)


class OpenFootballWorldTXTCollector:
    """Parse openfootball/world Football.TXT files, including African leagues."""

    _date_re = re.compile(
        r"^\s{2}(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+"
        r"([A-Z][a-z]{2})\s+(\d{1,2})(?:\s+(\d{4}))?\s*$"
    )
    _match_re = re.compile(
        r"^\s{4}(?:(\d{1,2}:\d{2})\s+)?(.+?)\s+v\s+(.+?)"
        r"(?:\s+(\d+)-(\d+)(?:\s+\((\d+)-(\d+)\))?)?\s*$"
    )

    def __init__(self, *, downloader: PublicFileDownloader | None = None):
        self.downloader = downloader or PublicFileDownloader()

    def parse(self, path: str, text: str) -> list[PublicMatch]:
        from calendar import month_abbr

        season_match = re.search(r"/(\d{4})(?:-\d{2})?_", path)
        year = int(season_match.group(1)) if season_match else datetime.now(timezone.utc).year
        last_month: int | None = None
        current_date: datetime | None = None
        competition_code = path.rsplit("_", 1)[-1].removesuffix(".txt")
        competition = f"openfootball-world:{competition_code}"
        output: list[PublicMatch] = []
        for line in text.splitlines():
            date_match = self._date_re.match(line)
            if date_match:
                month_name, day_text, explicit_year = date_match.groups()
                month = list(month_abbr).index(month_name)
                if explicit_year:
                    year = int(explicit_year)
                elif last_month is not None and month < last_month:
                    year += 1
                last_month = month
                try:
                    current_date = datetime(year, month, int(day_text), 12, tzinfo=timezone.utc)
                except ValueError:
                    current_date = None
                continue
            match = self._match_re.match(line)
            if not match or current_date is None:
                continue
            clock, home, away, home_score, away_score, _ht_home, _ht_away = match.groups()
            home, away = home.strip(), away.strip()
            if not home or not away:
                continue
            kickoff = current_date
            if clock:
                try:
                    hour, minute = (int(part) for part in clock.split(":"))
                    kickoff = current_date.replace(hour=hour, minute=minute)
                except (TypeError, ValueError):
                    pass
            hg, ag = _int(home_score), _int(away_score)
            if hg is None or ag is None:
                hg = ag = None
            row = {"path": path, "line": line.strip()}
            item = _make_match(
                provider="openfootball-world", competition=competition,
                kickoff=kickoff, home=home, away=away,
                status="finished" if hg is not None else "scheduled",
                home_score=hg, away_score=ag,
            )
            output.append(PublicMatch(
                item, "openfootball-world",
                f"https://github.com/openfootball/world/blob/master/{path}",
                raw=row,
            ))
        return output

    def collect(self, paths: tuple[str, ...] = OPENFOOTBALL_AFRICA_FILES) -> tuple[list[PublicMatch], dict[str, str]]:
        output: list[PublicMatch] = []
        failures: dict[str, str] = {}
        for path in paths:
            url = f"https://raw.githubusercontent.com/openfootball/world/master/{quote(path)}"
            try:
                text = self.downloader.text(url)
                rows = self.parse(path, text)
                if rows:
                    output.extend(rows)
                else:
                    failures[path] = "no parseable match rows"
            except Exception as exc:
                failures[path] = f"{type(exc).__name__}: {exc}"
        return output, failures
