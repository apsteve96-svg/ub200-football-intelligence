"""Multi-source RSS/Atom football news collector.

News remains reported evidence; no feed item is silently promoted to a confirmed fact.
"""
from __future__ import annotations

import re
import unicodedata
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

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
    pass


@dataclass(frozen=True, slots=True)
class NewsArticle:
    article_id: str
    source_name: str
    title: str
    url: str | None
    published_at: datetime | None
    summary: str | None = None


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


def _parse_feed(root: ET.Element, source_name: str) -> list[NewsArticle]:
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
        articles.append(NewsArticle(key, source_name, title, url, published, summary))
    return articles


class RSSNewsCollector:
    def __init__(self, *, feeds=DEFAULT_FEEDS, timeout: float = 8.0, session=None, max_workers: int = 8):
        self.feeds = tuple(feeds)
        self.timeout = timeout
        self.session = session or requests.Session()
        self.max_workers = max_workers
        if timeout <= 0 or max_workers < 1:
            raise ValueError("timeout and max_workers must be positive")

    def _collect_one(self, source_name: str, feed_url: str) -> list[NewsArticle]:
        response = self.session.get(
            feed_url,
            headers={"User-Agent": "UB200-Football-Intelligence/0.2 (+https://github.com/apsteve96-svg/ub200-football-intelligence)"},
            timeout=self.timeout,
        )
        response.raise_for_status()
        return _parse_feed(ET.fromstring(response.content), source_name)

    def collect(self) -> list[NewsArticle]:
        articles: dict[str, NewsArticle] = {}
        # Independent workers prevent one slow publisher from delaying all other feeds.
        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            futures = {
                pool.submit(self._collect_one, source, url): source
                for source, url in self.feeds
            }
            for future in as_completed(futures):
                try:
                    for article in future.result():
                        # Prefer the item with a publication timestamp when duplicate
                        # URLs are syndicated by multiple feeds.
                        previous = articles.get(article.article_id)
                        if previous is None or (
                            previous.published_at is None and article.published_at is not None
                        ):
                            articles[article.article_id] = article
                except (requests.RequestException, ET.ParseError, ValueError):
                    # A broken feed must not prevent collection from other sources.
                    continue
        return sorted(
            articles.values(),
            key=lambda item: item.published_at or datetime.min.replace(tzinfo=timezone.utc),
            reverse=True,
        )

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
                    retrieved_at=retrieved_at,
                    confidence=0.5,
                    details={"title": article.title, "classification": "rss_keyword"},
                ))
        return evidence
