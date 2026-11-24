"""football-data.org v4 adapter (fixtures, results and league standings)."""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

import requests

from ..domain import Match


FREE_TIER_COMPETITIONS = (
    "PL", "ELC", "BL1", "SA", "PD", "FL1",
    "DED", "PPL", "BSA", "CL", "WC", "EC",
)


def free_tier_competition_codes(catalogue: list[dict[str, Any]]) -> tuple[str, ...]:
    """Intersect the authenticated account catalogue with the official 12-code free tier."""
    visible = {
        str(item.get("code") or "").strip().upper()
        for item in catalogue
        if str(item.get("code") or "").strip()
    }
    return tuple(code for code in FREE_TIER_COMPETITIONS if code in visible)


class ProviderError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class StandingRow:
    competition_id: str
    season: int | None
    position: int
    team_id: str
    team_name: str
    played: int
    won: int
    draw: int
    lost: int
    goals_for: int
    goals_against: int
    points: int


class FootballDataClient:
    """Small, explicit API client. It never logs or returns the API token."""

    BASE_URL = "https://api.football-data.org/v4"

    def __init__(self, api_key: str | None = None, *, timeout: float = 20.0, session: Any = None, min_interval_seconds: float = 6.2):
        self.api_key = (api_key if api_key is not None else os.getenv("FOOTBALL_DATA_API_KEY", "")).strip()
        if not self.api_key:
            raise ProviderError("FOOTBALL_DATA_API_KEY is not configured")
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self.timeout = timeout
        if min_interval_seconds < 0:
            raise ValueError("min_interval_seconds cannot be negative")
        self.min_interval_seconds = min_interval_seconds
        self._last_request_at: float | None = None
        self.session = session or requests.Session()

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if self._last_request_at is not None and self.min_interval_seconds:
            elapsed = time.monotonic() - self._last_request_at
            wait = self.min_interval_seconds - elapsed
            if wait > 0:
                time.sleep(wait)
        self._last_request_at = time.monotonic()
        url = f"{self.BASE_URL}/{path.lstrip('/')}"
        try:
            response = self.session.get(
                url,
                headers={"X-Auth-Token": self.api_key, "User-Agent": "UB200-Football-Intelligence/0.1"},
                params=params or {},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise ProviderError(f"football-data.org network error: {type(exc).__name__}") from exc
        if response.status_code == 429:
            raise ProviderError("football-data.org rate limit reached (HTTP 429)")
        if response.status_code in (401, 403):
            raise ProviderError(f"football-data.org rejected credentials or plan (HTTP {response.status_code})")
        if response.status_code >= 400:
            raise ProviderError(f"football-data.org returned HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError("football-data.org returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise ProviderError("football-data.org response must be a JSON object")
        return payload

    def get_competitions(self) -> list[dict[str, Any]]:
        """Return the competitions visible to this authenticated account.

        football-data.org filters this catalogue by the authenticated plan. This is
        the source of truth; never assume that a hard-coded list equals account coverage.
        """
        payload = self._get("competitions")
        rows = payload.get("competitions") or []
        return [
            item for item in rows
            if isinstance(item, dict)
            and str(item.get("code") or "").strip()
            and str(item.get("type") or "").upper() in {"LEAGUE", "CUP"}
        ]

    @staticmethod
    def _score(value: Any) -> int | None:
        return value if isinstance(value, int) and value >= 0 else None

    def get_matches(self, competition: str, *, date_from: date, date_to: date) -> list[Match]:
        if date_to < date_from:
            raise ValueError("date_to must not precede date_from")
        payload = self._get(
            f"competitions/{competition}/matches",
            {"dateFrom": date_from.isoformat(), "dateTo": date_to.isoformat()},
        )
        result = []
        for item in payload.get("matches", []):
            home = item.get("homeTeam") or {}
            away = item.get("awayTeam") or {}
            if not item.get("id") or not home.get("id") or not away.get("id") or not item.get("utcDate"):
                continue
            try:
                kickoff = datetime.fromisoformat(item["utcDate"].replace("Z", "+00:00"))
                if kickoff.tzinfo is None:
                    kickoff = kickoff.replace(tzinfo=timezone.utc)
            except (TypeError, ValueError):
                continue
            score = item.get("score") or {}
            full_time = score.get("fullTime") or {}
            hg, ag = self._score(full_time.get("home")), self._score(full_time.get("away"))
            if hg is None or ag is None:
                hg = ag = None
            result.append(Match(
                match_id=f"fd:{item['id']}",
                competition_id=competition,
                home_team_id=f"fd:{home['id']}",
                away_team_id=f"fd:{away['id']}",
                kickoff=kickoff,
                status=str(item.get("status", "unknown")).lower(),
                home_score=hg,
                away_score=ag,
                home_team_name=home.get("name"),
                away_team_name=away.get("name"),
            ))
        return result

    def get_standings(self, competition: str, *, season: int | None = None) -> list[StandingRow]:
        params = {"season": season} if season is not None else None
        payload = self._get(f"competitions/{competition}/standings", params)
        rows: list[StandingRow] = []
        for table in payload.get("standings", []):
            if table.get("type") not in (None, "TOTAL"):
                continue
            for item in table.get("table", []):
                team = item.get("team") or {}
                if not team.get("id") or not item.get("position"):
                    continue
                rows.append(StandingRow(
                    competition_id=competition,
                    season=season,
                    position=int(item["position"]),
                    team_id=f"fd:{team['id']}",
                    team_name=str(team.get("name") or ""),
                    played=int(item.get("playedGames") or 0),
                    won=int(item.get("won") or 0),
                    draw=int(item.get("draw") or 0),
                    lost=int(item.get("lost") or 0),
                    goals_for=int(item.get("goalsFor") or 0),
                    goals_against=int(item.get("goalsAgainst") or 0),
                    points=int(item.get("points") or 0),
                ))
        return rows
