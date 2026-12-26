"""Multi-source RSS/Atom collector with per-feed health and conditional HTTP cache.

News is reported evidence only. Feed failures are isolated and visible in the
collection report; one publisher never blocks the others.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import requests

from ..domain import Evidence, EvidenceStatus, EvidenceType

DEFAULT_FEEDS = (
    ("BBC Sport Football", "https://feeds.bbci.co.uk/sport/football/rss.xml"),
    ("BBC Sport Premier League", "https://feeds.bbci.co.uk/sport/football/premier-league/rss.xml"),
    ("BBC Sport Champions League", "https://feeds.bbci.co.uk/sport/football/champions-league/rss.xml"),
    ("Sky Sports Football", "https://www.skysports.com/rss/11095"),
    ("Sky Sports Premier League", "https://www.skysports.com/rss/11661"),
    ("The Guardian Football", "https://www.theguardian.com/football/rss"),
    ("The Athletic Football", "https://www.nytimes.com/athletic/rss/football/"),
    ("ESPN FC", "https://www.espn.com/espn/rss/soccer/news"),
    ("New York Times Soccer", "https://rss.nytimes.com/services/xml/rss/nyt/Soccer.xml"),
    ("The Hindu Football", "https://www.thehindu.com/sport/football/feeder/default.rss"),
    ("SoccerNews", "https://www.soccernews.com/feed"),
    ("L'Equipe Afrique", "https://dwh.lequipe.fr/api/edito/rss?path=/Football/Afrique-football-club/"),
    ("Google News global injuries", "https://news.google.com/rss/search?q=football+injury+team+news+ruled+out+doubtful&hl=en-US&gl=US&ceid=US:en"),
    ("Google News global suspensions", "https://news.google.com/rss/search?q=football+player+suspension+ban+disciplinary+team&hl=en-US&gl=US&ceid=US:en"),
    ("Google News confirmed lineups", "https://news.google.com/rss/search?q=football+confirmed+lineups+starting+XI+team+news&hl=en-US&gl=US&ceid=US:en"),
    ("Google News transfers", "https://news.google.com/rss/search?q=football+transfer+latest+club+official+announcement&hl=en-US&gl=US&ceid=US:en"),
    ("Google News Premier League", "https://news.google.com/rss/search?q=Premier+League+injury+suspension+lineup+team+news&hl=en-GB&gl=GB&ceid=GB:en"),
    ("Google News La Liga", "https://news.google.com/rss/search?q=La+Liga+injury+suspension+lineup+team+news&hl=es&gl=ES&ceid=ES:es"),
    ("Google News Serie A", "https://news.google.com/rss/search?q=Serie+A+injury+suspension+lineup+team+news&hl=it&gl=IT&ceid=IT:it"),
    ("Google News Bundesliga", "https://news.google.com/rss/search?q=Bundesliga+injury+suspension+lineup+team+news&hl=de&gl=DE&ceid=DE:de"),
    ("Google News Ligue 1", "https://news.google.com/rss/search?q=Ligue+1+blessure+suspension+composition+equipe&hl=fr&gl=FR&ceid=FR:fr"),
    ("Google News Africa football", "https://news.google.com/rss/search?q=football+Afrique+blessure+composition+CAN+CAF+club&hl=fr&gl=SN&ceid=SN:fr"),
    ("Google News CAF competitions", "https://news.google.com/rss/search?q=CAF+Champions+League+Confederation+Cup+team+news+injury&hl=en&gl=ZA&ceid=ZA:en"),
    ("Google News Morocco Botola", "https://news.google.com/rss/search?q=Botola+Pro+football+injury+team+news&hl=fr&gl=MA&ceid=MA:fr"),
    ("Google News South Africa PSL", "https://news.google.com/rss/search?q=South+African+Premier+Soccer+League+injury+team+news&hl=en&gl=ZA&ceid=ZA:en"),
    ("Google News Brazil Serie A", "https://news.google.com/rss/search?q=Brasileirao+Serie+A+injury+suspension+lineup&hl=pt-BR&gl=BR&ceid=BR:pt-419"),
    ("Google News Champions League", "https://news.google.com/rss/search?q=UEFA+Champions+League+injury+suspension+lineup&hl=en&gl=GB&ceid=GB:en"),
    ("Google News Eredivisie", "https://news.google.com/rss/search?q=Eredivisie+injury+suspension+team+news&hl=nl&gl=NL&ceid=NL:nl"),
    ("Google News Primeira Liga", "https://news.google.com/rss/search?q=Primeira+Liga+lesoes+castigos+equipa&hl=pt-PT&gl=PT&ceid=PT:pt"),
    ("Google News World Cup", "https://news.google.com/rss/search?q=FIFA+World+Cup+squad+injury+suspension+team+news&hl=en&gl=US&ceid=US:en"),
)


class NewsFeedError(RuntimeError):
    """A single RSS/Atom feed could not be retrieved or parsed."""


@dataclass(frozen=True, slots=True)
class NewsArticle:
    article_id: str
    source_name: str
    title: str
    url: str | None
    published_at: datetime | None
    summary: str | None = None
    retrieved_at: datetime | None = None


def _fold(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            parsed = parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def _local_text(element: ET.Element, *names: str) -> str | None:
    wanted = set(names)
    for child in list(element):
        local = child.tag.rsplit("}", 1)[-1]
        if local in wanted:
            if child.text and child.text.strip():
                return child.text.strip()
            href = child.attrib.get("href")
            if href:
                return href.strip()
    return None


def _parse_feed(
    root: ET.Element, source_name: str, retrieved_at: datetime | None = None
) -> list[NewsArticle]:
    articles: list[NewsArticle] = []
    items = [node for node in root.iter() if node.tag.rsplit("}", 1)[-1] in {"item", "entry"}]
    for item in items:
        title = _local_text(item, "title") or ""
        if not title:
            continue
        url = _local_text(item, "link")
        published = _parse_date(_local_text(item, "pubDate", "published", "updated", "date"))
        summary = _local_text(item, "description", "summary", "content")
        key = url or f"{source_name}:{_fold(title)}"
        articles.append(NewsArticle(key, source_name, title, url, published, summary, retrieved_at))
    return articles


def _source_key(source_name: str, feed_url: str) -> str:
    digest = hashlib.sha256(feed_url.encode("utf-8")).hexdigest()[:20]
    return f"feed:{digest}"


def _article_json(article: NewsArticle) -> dict[str, Any]:
    return {
        "article_id": article.article_id, "source_name": article.source_name,
        "title": article.title, "url": article.url,
        "published_at": article.published_at.isoformat() if article.published_at else None,
        "summary": article.summary,
        "retrieved_at": article.retrieved_at.isoformat() if article.retrieved_at else None,
    }


def _article_from_json(item: dict[str, Any]) -> NewsArticle:
    return NewsArticle(
        article_id=str(item["article_id"]), source_name=str(item["source_name"]),
        title=str(item["title"]), url=item.get("url"),
        published_at=_parse_date(item.get("published_at")), summary=item.get("summary"),
        retrieved_at=_parse_date(item.get("retrieved_at")),
    )


class RSSNewsCollector:
    def __init__(
        self, *, feeds=DEFAULT_FEEDS, timeout: float = 8.0, session=None,
        max_workers: int = 8, store=None, cache_hours: float = 72.0,
    ):
        self.feeds = tuple(feeds)
        self.timeout = timeout
        self.session = session
        self.max_workers = max_workers
        self.store = store
        self.cache_hours = cache_hours
        if timeout <= 0 or max_workers < 1 or cache_hours < 0:
            raise ValueError("timeout/max_workers must be positive and cache_hours non-negative")

    def _collect_one(self, source_name: str, feed_url: str) -> tuple[list[NewsArticle], dict[str, Any]]:
        started = datetime.now(timezone.utc)
        key = _source_key(source_name, feed_url)
        cached = self.store.get_provider_payload("rss-feed-cache", key, max_age_hours=self.cache_hours) if self.store else None
        headers = {
            "User-Agent": "UB200-Football-Intelligence/1.0 (+https://github.com/apsteve96-svg/ub200-football-intelligence)",
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml",
        }
        if cached:
            if cached.get("etag"):
                headers["If-None-Match"] = cached["etag"]
            if cached.get("last_modified"):
                headers["If-Modified-Since"] = cached["last_modified"]
        client = self.session or requests.Session()
        close_client = self.session is None
        try:
            response = client.get(feed_url, headers=headers, timeout=self.timeout)
            http_status = getattr(response, "status_code", 200)
            if http_status == 304 and cached:
                articles = [_article_from_json(item) for item in cached.get("articles", [])]
                status = "unchanged"
            else:
                response.raise_for_status()
                articles = _parse_feed(
                    ET.fromstring(response.content), source_name,
                    datetime.now(timezone.utc),
                )
                status = "updated" if articles else "empty"
                if self.store:
                    self.store.upsert_provider_payload(
                        "rss-feed-cache", key,
                        {
                            "source_name": source_name, "url": feed_url,
                            "etag": response.headers.get("ETag"),
                            "last_modified": response.headers.get("Last-Modified"),
                            "articles": [_article_json(item) for item in articles],
                        },
                        datetime.now(timezone.utc).isoformat(),
                    )
            finished = datetime.now(timezone.utc)
            report = {
                "source": source_name, "url": feed_url, "status": status,
                "http_status": http_status, "articles": len(articles),
                "latest_published_at": max(
                    (item.published_at for item in articles if item.published_at), default=None
                ).isoformat() if any(item.published_at for item in articles) else None,
                "latency_ms": round((finished - started).total_seconds() * 1000),
                "error": None,
            }
            return articles, report
        except (requests.RequestException, ET.ParseError, ValueError, OSError) as exc:
            finished = datetime.now(timezone.utc)
            return [], {
                "source": source_name, "url": feed_url, "status": "failed",
                "http_status": getattr(locals().get("response"), "status_code", None),
                "articles": 0, "latest_published_at": None,
                "latency_ms": round((finished - started).total_seconds() * 1000),
                "error": f"{type(exc).__name__}: {str(exc)[:240]}",
            }
        finally:
            if close_client:
                client.close()

    def collect_with_report(self) -> tuple[list[NewsArticle], list[dict[str, Any]]]:
        articles: dict[str, NewsArticle] = {}
        reports: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            futures = {
                pool.submit(self._collect_one, source, url): (source, url)
                for source, url in self.feeds
            }
            for future in as_completed(futures):
                source, url = futures[future]
                try:
                    rows, report = future.result()
                except Exception as exc:
                    rows = []
                    report = {
                        "source": source, "url": url, "status": "failed",
                        "http_status": None, "articles": 0,
                        "latest_published_at": None, "latency_ms": None,
                        "error": f"{type(exc).__name__}: {str(exc)[:240]}",
                    }
                reports.append(report)
                for article in rows:
                    previous = articles.get(article.article_id)
                    if previous is None or (
                        previous.published_at is None and article.published_at is not None
                    ):
                        articles[article.article_id] = article
                if self.store:
                    self.store.upsert_provider_payload(
                        "rss-feed-health", _source_key(source, url), report,
                        datetime.now(timezone.utc).isoformat(),
                    )
        reports.sort(key=lambda item: item["source"].casefold())
        ordered = sorted(
            articles.values(),
            key=lambda item: item.published_at or datetime.min.replace(tzinfo=timezone.utc),
            reverse=True,
        )
        return ordered, reports

    def collect(self) -> list[NewsArticle]:
        """Backward-compatible API; detailed callers should use collect_with_report."""
        articles, _reports = self.collect_with_report()
        return articles

    @staticmethod
    def to_evidence(
        articles: list[NewsArticle], *, team_names: dict[str, str],
        retrieved_at: datetime | None = None,
    ) -> list[Evidence]:
        """Attach an article only when a supplied team name is explicitly present."""
        retrieved_at = retrieved_at or datetime.now(timezone.utc)
        evidence: list[Evidence] = []
        patterns = (
            (EvidenceType.INJURY, ("injury", "injured", "injuries", "hamstring", "ankle", "ruled out", "doubtful", "fitness test", "blessure", "blesse", "absent", "lesion", "lesao")),
            (EvidenceType.SUSPENSION, ("suspended", "suspension", "banned", "ban", "suspendu", "suspension")),
            (EvidenceType.RETURN, ("returns", "return to training", "back in training", "fit again", "available", "availability", "line-up", "lineup", "retour", "de retour", "regresa")),
        )
        for article in articles:
            folded = f" {_fold(article.title + ' ' + (article.summary or ''))} "
            kind = next(
                (typ for typ, words in patterns if any(f" {_fold(word)} " in folded for word in words)),
                EvidenceType.TEAM_NEWS,
            )
            for team_id, team_name in team_names.items():
                normalized_name = _fold(team_name)
                if not normalized_name or f" {normalized_name} " not in folded:
                    continue
                evidence.append(Evidence(
                    evidence_id=article.article_id,
                    subject_id=team_id,
                    evidence_type=kind,
                    status=EvidenceStatus.REPORTED,
                    source_name=article.source_name,
                    source_url=article.url,
                    published_at=article.published_at,
                    retrieved_at=article.retrieved_at or retrieved_at,
                    confidence=0.5,
                    details={
                        "title": article.title,
                        "classification": "rss_keyword",
                        "confirmation_state": "reported_not_confirmed",
                        "source_kind": "publisher_or_news_aggregator",
                    },
                ))
        return evidence

