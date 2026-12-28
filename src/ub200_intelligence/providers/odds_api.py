"""Opt-in The Odds API adapter. No requests are made unless explicitly enabled."""
from __future__ import annotations

import os
from difflib import SequenceMatcher
from datetime import datetime, timezone
from typing import Any

import requests

from ..domain import Match
from .football_data import ProviderError
from .api_football_sync import _norm


SPORT_KEYS = {
    "PL": "soccer_epl",
    "PD": "soccer_spain_la_liga",
    "SA": "soccer_italy_serie_a",
    "BL1": "soccer_germany_bundesliga",
    "FL1": "soccer_france_ligue_one",
    "ELC": "soccer_efl_champ",
    "DED": "soccer_netherlands_eredivisie",
    "PPL": "soccer_portugal_primeira_liga",
    "BSA": "soccer_brazil_campeonato",
    "CL": "soccer_uefa_champs_league",
    "EC": "soccer_uefa_european_championship",
    "WC": "soccer_fifa_world_cup",
}


class TheOddsAPIClient:
    BASE_URL = "https://api.the-odds-api.com/v4"

    def __init__(self, api_key: str | None = None, *, regions: str | None = None,
                 timeout: float = 12.0, session: Any = None):
        self.api_key = (api_key if api_key is not None else os.getenv("THE_ODDS_API_KEY", "")).strip()
        if not self.api_key:
            raise ProviderError("THE_ODDS_API_KEY is not configured")
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self.regions = (regions or os.getenv("UB200_ODDS_REGIONS", "eu")).strip()
        self.timeout = timeout
        self.session = session or requests.Session()
        self.quota_remaining: str | None = None
        self.quota_used: str | None = None
        self.quota_last_cost: str | None = None
        self.events_received = 0
        self.events_matched = 0
        self.snapshots_generated = 0
        self.matched_event_ids: dict[str, str] = {}

    def get_snapshots(self, competition: str, fixtures: list[Match],
                      captured_at: str | None = None, *, markets: str = "h2h,totals") -> list[dict[str, object]]:
        sport = SPORT_KEYS.get(competition.upper())
        if not sport:
            return []
        try:
            response = self.session.get(
                f"{self.BASE_URL}/sports/{sport}/odds",
                params={
                    "apiKey": self.api_key,
                    "regions": self.regions,
                    "markets": markets,
                    "oddsFormat": "decimal",
                },
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise ProviderError(f"The Odds API network error: {type(exc).__name__}") from exc
        headers = getattr(response, "headers", {}) or {}
        self.quota_remaining = headers.get("x-requests-remaining")
        self.quota_used = headers.get("x-requests-used")
        self.quota_last_cost = headers.get("x-requests-last")
        if response.status_code == 429:
            raise ProviderError("The Odds API rate limit reached (HTTP 429)")
        if response.status_code in (401, 403):
            raise ProviderError(f"The Odds API rejected credentials or plan (HTTP {response.status_code})")
        if response.status_code >= 400:
            raise ProviderError(f"The Odds API returned HTTP {response.status_code}")
        try:
            events = response.json()
        except ValueError as exc:
            raise ProviderError("The Odds API returned invalid JSON") from exc
        if not isinstance(events, list):
            raise ProviderError("The Odds API response must be a JSON list")

        self.events_received = len(events)
        return self._normalize_events(fixtures, events, captured_at)

    def _normalize_events(self, fixtures: list[Match], events: list[dict[str, Any]], captured_at: str | None = None) -> list[dict[str, object]]:
        captured = captured_at or datetime.now(timezone.utc).isoformat()
        self.events_received = len(events)
        self.events_matched = 0
        self.matched_event_ids = {}
        output: list[dict[str, object]] = []
        for event in events:
            if not isinstance(event, dict):
                continue
            event_home = _norm(str(event.get("home_team") or ""))
            event_away = _norm(str(event.get("away_team") or ""))
            try:
                kickoff = datetime.fromisoformat(str(event["commence_time"]).replace("Z", "+00:00"))
                if kickoff.tzinfo is None:
                    kickoff = kickoff.replace(tzinfo=timezone.utc)
            except (KeyError, TypeError, ValueError):
                continue
            candidates = [
                item for item in fixtures
                if abs((kickoff - item.kickoff).total_seconds()) <= 6 * 3600
            ]
            exact = [
                item for item in candidates
                if event_home == _norm(item.home_team_name or "")
                and event_away == _norm(item.away_team_name or "")
            ]
            if len(exact) == 1:
                fixture = exact[0]
            elif exact:
                continue
            else:
                ranked = []
                for item in candidates:
                    home_score = SequenceMatcher(
                        None, event_home, _norm(item.home_team_name or "")
                    ).ratio()
                    away_score = SequenceMatcher(
                        None, event_away, _norm(item.away_team_name or "")
                    ).ratio()
                    if min(home_score, away_score) >= 0.88:
                        ranked.append(((home_score + away_score) / 2, item))
                ranked.sort(key=lambda pair: pair[0], reverse=True)
                if (
                    not ranked or ranked[0][0] < 0.90
                    or (len(ranked) > 1 and ranked[0][0] - ranked[1][0] < 0.04)
                ):
                    continue
                fixture = ranked[0][1]

            self.events_matched += 1
            if event.get("id"):
                self.matched_event_ids[fixture.match_id] = str(event["id"])
            grouped: dict[tuple[str, str, float], list[tuple[str, float]]] = {}
            for bookmaker in event.get("bookmakers") or []:
                book_name = str(bookmaker.get("key") or bookmaker.get("title") or "unknown")
                for market in bookmaker.get("markets") or []:
                    key = market.get("key")
                    for outcome in market.get("outcomes") or []:
                        name = str(outcome.get("name") or "")
                        price = outcome.get("price")
                        if not isinstance(price, (int, float)) or price <= 1:
                            continue
                        line = float(outcome.get("point") or 0.0)
                        if key in {"h2h", "h2h_3_way"}:
                            if _norm(name) == _norm(fixture.home_team_name or ""):
                                market_name, selection = "1X2", "1"
                            elif _norm(name) == _norm(fixture.away_team_name or ""):
                                market_name, selection = "1X2", "2"
                            elif _norm(name) in {"draw", "tie"}:
                                market_name, selection = "1X2", "N"
                            else:
                                continue
                        elif key in {"totals", "alternate_totals"}:
                            if name not in {"Over", "Under"}:
                                continue
                            market_name, selection = "total_goals", f"{name} {line:g}"
                        elif key in {"spreads", "alternate_spreads"}:
                            if not isinstance(outcome.get("point"), (int, float)):
                                continue
                            if _norm(name) == _norm(fixture.home_team_name or ""):
                                market_name, selection = "asian_handicap", f"1 {line:+g}"
                            elif _norm(name) == _norm(fixture.away_team_name or ""):
                                market_name, selection = "asian_handicap", f"2 {line:+g}"
                            else:
                                continue
                        elif key == "team_totals":
                            if name not in {"Over", "Under"}:
                                continue
                            team = _norm(str(outcome.get("description") or ""))
                            if team == _norm(fixture.home_team_name or ""):
                                market_name = "home_team_goals"
                            elif team == _norm(fixture.away_team_name or ""):
                                market_name = "away_team_goals"
                            else:
                                continue
                            selection = f"{name} {line:g}"
                        elif key == "btts":
                            normalized = name.strip().lower()
                            if normalized not in {"yes", "no"}:
                                continue
                            market_name, selection = "BTTS", "Oui" if normalized == "yes" else "Non"
                        else:
                            # No corners/cards/player/first-half mapping without
                            # independent features and settlement logic.
                            continue
                        grouped.setdefault((market_name, selection, line), []).append((book_name, float(price)))

            for (market_name, selection, line), quotes in grouped.items():
                prices = [price for _, price in quotes]
                output.append({
                    "match_id": fixture.match_id,
                    "provider_event_id": str(event.get("id") or ""),
                    "captured_at": captured,
                    "market": market_name,
                    "selection": selection,
                    "line": line,
                    "best_odds": max(prices),
                    "average_odds": sum(prices) / len(prices),
                    "fair_probability": None,
                    "bookmaker_count": len({name for name, _ in quotes}),
                    "bookmaker_quotes": [
                        {"bookmaker": name, "odds": price}
                        for name, price in quotes
                    ],
                })
        self.snapshots_generated = len(output)
        return output

    def get_event_snapshots(self, competition: str, event_id: str, fixture: Match,
                            captured_at: str | None = None, *, markets: str = "btts") -> list[dict[str, object]]:
        sport = SPORT_KEYS.get(competition.upper())
        if not sport or not event_id.strip():
            return []
        try:
            response = self.session.get(
                f"{self.BASE_URL}/sports/{sport}/events/{event_id}/odds",
                params={
                    "apiKey": self.api_key,
                    "regions": self.regions,
                    "markets": markets,
                    "oddsFormat": "decimal",
                },
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise ProviderError(f"The Odds API network error: {type(exc).__name__}") from exc
        headers = getattr(response, "headers", {}) or {}
        self.quota_remaining = headers.get("x-requests-remaining")
        self.quota_used = headers.get("x-requests-used")
        self.quota_last_cost = headers.get("x-requests-last")
        if response.status_code == 429:
            raise ProviderError("The Odds API rate limit reached (HTTP 429)")
        if response.status_code in (401, 403):
            raise ProviderError(f"The Odds API rejected credentials or plan (HTTP {response.status_code})")
        if response.status_code >= 400:
            raise ProviderError(f"The Odds API returned HTTP {response.status_code}")
        try:
            event = response.json()
        except ValueError as exc:
            raise ProviderError("The Odds API returned invalid JSON") from exc
        if not isinstance(event, dict) or str(event.get("id") or "") != event_id:
            raise ProviderError("The Odds API event response did not match the requested event")
        rows = self._normalize_events([fixture], [event], captured_at)
        return rows
        captured = captured_at or datetime.now(timezone.utc).isoformat()
        self.events_received = len(events)
        self.events_matched = 0
        output: list[dict[str, object]] = []
        for event in events:
            if not isinstance(event, dict):
                continue
            event_home = _norm(str(event.get("home_team") or ""))
            event_away = _norm(str(event.get("away_team") or ""))
            try:
                kickoff = datetime.fromisoformat(str(event["commence_time"]).replace("Z", "+00:00"))
                if kickoff.tzinfo is None:
                    kickoff = kickoff.replace(tzinfo=timezone.utc)
            except (KeyError, TypeError, ValueError):
                continue
            candidates = [
                item for item in fixtures
                if abs((kickoff - item.kickoff).total_seconds()) <= 6 * 3600
            ]
            exact = [
                item for item in candidates
                if event_home == _norm(item.home_team_name or "")
                and event_away == _norm(item.away_team_name or "")
            ]
            if len(exact) == 1:
                fixture = exact[0]
            elif exact:
                continue
            else:
                ranked = []
                for item in candidates:
                    home_score = SequenceMatcher(
                        None, event_home, _norm(item.home_team_name or "")
                    ).ratio()
                    away_score = SequenceMatcher(
                        None, event_away, _norm(item.away_team_name or "")
                    ).ratio()
                    if min(home_score, away_score) >= 0.88:
                        ranked.append(((home_score + away_score) / 2, item))
                ranked.sort(key=lambda pair: pair[0], reverse=True)
                if (
                    not ranked or ranked[0][0] < 0.90
                    or (len(ranked) > 1 and ranked[0][0] - ranked[1][0] < 0.04)
                ):
                    continue
                fixture = ranked[0][1]

            self.events_matched += 1
            grouped: dict[tuple[str, str, float], list[tuple[str, float]]] = {}
            for bookmaker in event.get("bookmakers") or []:
                book_name = str(bookmaker.get("key") or bookmaker.get("title") or "unknown")
                for market in bookmaker.get("markets") or []:
                    key = market.get("key")
                    for outcome in market.get("outcomes") or []:
                        name = str(outcome.get("name") or "")
                        price = outcome.get("price")
                        if not isinstance(price, (int, float)) or price <= 1:
                            continue
                        line = float(outcome.get("point") or 0.0)
                        if key in {"h2h", "h2h_3_way"}:
                            if _norm(name) == _norm(fixture.home_team_name or ""):
                                market_name, selection = "1X2", "1"
                            elif _norm(name) == _norm(fixture.away_team_name or ""):
                                market_name, selection = "1X2", "2"
                            elif _norm(name) in {"draw", "tie"}:
                                market_name, selection = "1X2", "N"
                            else:
                                continue
                        elif key in {"totals", "alternate_totals"}:
                            if name not in {"Over", "Under"}:
                                continue
                            market_name, selection = "total_goals", f"{name} {line:g}"
                        elif key in {"spreads", "alternate_spreads"}:
                            if not isinstance(outcome.get("point"), (int, float)):
                                continue
                            if _norm(name) == _norm(fixture.home_team_name or ""):
                                market_name, selection = "asian_handicap", f"1 {line:+g}"
                            elif _norm(name) == _norm(fixture.away_team_name or ""):
                                market_name, selection = "asian_handicap", f"2 {line:+g}"
                            else:
                                continue
                        elif key == "team_totals":
                            if name not in {"Over", "Under"}:
                                continue
                            team = _norm(str(outcome.get("description") or ""))
                            if team == _norm(fixture.home_team_name or ""):
                                market_name = "home_team_goals"
                            elif team == _norm(fixture.away_team_name or ""):
                                market_name = "away_team_goals"
                            else:
                                continue
                            selection = f"{name} {line:g}"
                        elif key == "btts":
                            normalized = name.strip().lower()
                            if normalized not in {"yes", "no"}:
                                continue
                            market_name, selection = "BTTS", "Oui" if normalized == "yes" else "Non"
                        else:
                            # No corners/cards/player/first-half mapping without
                            # independent features and settlement logic.
                            continue
                        grouped.setdefault((market_name, selection, line), []).append((book_name, float(price)))

            for (market_name, selection, line), quotes in grouped.items():
                prices = [price for _, price in quotes]
                output.append({
                    "match_id": fixture.match_id,
                    "provider_event_id": str(event.get("id") or ""),
                    "captured_at": captured,
                    "market": market_name,
                    "selection": selection,
                    "line": line,
                    "best_odds": max(prices),
                    "average_odds": sum(prices) / len(prices),
                    "fair_probability": None,
                    "bookmaker_count": len({name for name, _ in quotes}),
                    "bookmaker_quotes": [
                        {"bookmaker": name, "odds": price}
                        for name, price in quotes
                    ],
                })
        self.snapshots_generated = len(output)
        return output
