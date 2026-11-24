"""RSS football news collector. Articles are reported evidence, never official confirmation."""
from __future__ import annotations

import re
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests

from ..domain import Evidence, EvidenceStatus, EvidenceType


DEFAULT_FEEDS = (
    ("BBC Sport", "https://feeds.bbci.co.uk/sport/football/rss.xml"),
    ("Sky Sports", "https://www.skysports.com/rss/11095"),
    ("The Guardian", "https://www.theguardian.com/football/rss"),
    ("ESPN FC", "https://www.espn.com/espn/rss/soccer/news"),
    ("The Athletic", "https://www.nytimes.com/athletic/rss/news/"),
    ("Google News Football", "https://news.google.com/rss/search?q=football+injury+team+news&hl=en-US&gl=US&ceid=US:en"),
    ("Google News Premier League", "https://news.google.com/rss/search?q=Premier+League+injury+team+news&hl=en-US&gl=US&ceid=US:en"),
    ("Google News La Liga", "https://news.google.com/rss/search?q=La+Liga+injury+team+news&hl=en-US&gl=US&ceid=US:en"),
    ("Google News Serie A", "https://news.google.com/rss/search?q=Serie+A+injury+team+news&hl=en-US&gl=US&ceid=US:en"),
    ("Google News Bundesliga", "https://news.google.com/rss/search?q=Bundesliga+injury+team+news&hl=en-US&gl=US&ceid=US:en"),
    ("Google News Ligue 1", "https://news.google.com/rss/search?q=Ligue+1+injury+team+news&hl=en-US&gl=US&ceid=US:en"),
    ("Google News Champions League", "https://news.google.com/rss/search?q=UEFA+Champions+League+injury+suspension+team+news+lineup&hl=en-US&gl=US&ceid=US:en"),
    ("Google News EFL Championship", "https://news.google.com/rss/search?q=EFL+Championship+injury+suspension+team+news&hl=en-GB&gl=GB&ceid=GB:en"),
    ("Google News Eredivisie", "https://news.google.com/rss/search?q=Eredivisie+injury+suspension+team+news&hl=en-US&gl=US&ceid=US:en"),
    ("Google News Primeira Liga", "https://news.google.com/rss/search?q=Primeira+Liga+injury+suspension+team+news&hl=en-US&gl=US&ceid=US:en"),
    ("Google News Brazil Serie A", "https://news.google.com/rss/search?q=Brazil+Serie+A+injury+suspension+team+news&hl=en-US&gl=US&ceid=US:en"),
    ("Google News Copa Libertadores", "https://news.google.com/rss/search?q=Copa+Libertadores+injury+suspension+team+news+lineup&hl=en-US&gl=US&ceid=US:en"),
    ("Google News World Cup", "https://news.google.com/rss/search?q=FIFA+World+Cup+injury+suspension+squad+team+news&hl=en-US&gl=US&ceid=US:en"),
    ("Google News European Championship", "https://news.google.com/rss/search?q=UEFA+European+Championship+injury+suspension+squad+team+news&hl=en-US&gl=US&ceid=US:en"),
    ("Google News global football availability", "https://news.google.com/rss/search?q=football+injury+return+from+injury+suspension+probable+lineup+team+news&hl=en-US&gl=US&ceid=US:en"),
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
        parsed = parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


class RSSNewsCollector:
    def __init__(self, *, feeds=DEFAULT_FEEDS, timeout: float = 15.0, session=None):
        self.feeds = tuple(feeds)
        self.timeout = timeout
        self.session = session or requests.Session()
        if timeout <= 0:
            raise ValueError("timeout must be positive")

    def collect(self) -> list[NewsArticle]:
        articles: dict[str, NewsArticle] = {}
        for source_name, feed_url in self.feeds:
            try:
                response = self.session.get(
                    feed_url,
                    headers={"User-Agent": "UB200-Football-Intelligence/0.1"},
                    timeout=self.timeout,
                )
                response.raise_for_status()
                root = ET.fromstring(response.content)
            except (requests.RequestException, ET.ParseError):
                # A broken feed must not prevent collection from other sources.
                continue
            for item in root.findall(".//item"):
                title = (item.findtext("title") or "").strip()
                if not title:
                    continue
                url = (item.findtext("link") or "").strip() or None
                published = _parse_date(item.findtext("pubDate"))
                summary = (item.findtext("description") or "").strip() or None
                key = url or f"{source_name}:{_fold(title)}"
                articles[key] = NewsArticle(
                    article_id=key,
                    source_name=source_name,
                    title=title,
                    url=url,
                    published_at=published,
                    summary=summary,
                )
        return sorted(articles.values(), key=lambda item: item.published_at or datetime.min.replace(tzinfo=timezone.utc), reverse=True)

    @staticmethod
    def to_evidence(articles: list[NewsArticle], *, team_names: dict[str, str], retrieved_at: datetime | None = None) -> list[Evidence]:
        """Attach an article only when a supplied team name is explicitly present in its title."""
        retrieved_at = retrieved_at or datetime.now(timezone.utc)
        evidence: list[Evidence] = []
        patterns = (
            (EvidenceType.INJURY, ("injury", "injured", "injuries", "hamstring", "ankle", "ruled out", "doubtful", "fitness test", "blessure", "blesse", "absent")),
            (EvidenceType.SUSPENSION, ("suspended", "suspension", "banned", "ban", "suspendu")),
            (EvidenceType.RETURN, ("returns", "return to training", "back in training", "fit again", "available", "availability", "line-up", "lineup", "retour")),
        )
        for article in articles:
            folded = f" {_fold(article.title + ' ' + (article.summary or ''))} "
            kind = next((typ for typ, words in patterns if any(f" {_fold(word)} " in folded for word in words)), EvidenceType.TEAM_NEWS)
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
