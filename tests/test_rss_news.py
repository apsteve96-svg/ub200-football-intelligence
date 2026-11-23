from datetime import datetime, timezone

from ub200_intelligence.domain import EvidenceStatus, EvidenceType
from ub200_intelligence.providers.rss_news import NewsArticle, RSSNewsCollector


def test_rss_news_is_never_promoted_to_confirmed():
    article = NewsArticle(
        "article-1", "BBC Sport", "Arsenal injury concern after player limps off",
        "https://example.test/story", datetime(2026, 11, 23, tzinfo=timezone.utc),
    )
    items = RSSNewsCollector.to_evidence(
        [article], team_names={"team-1": "Arsenal"},
        retrieved_at=datetime(2026, 11, 23, 1, tzinfo=timezone.utc),
    )
    assert len(items) == 1
    assert items[0].status is EvidenceStatus.REPORTED
    assert items[0].evidence_type is EvidenceType.INJURY


def test_rss_news_requires_explicit_team_name_match():
    article = NewsArticle("article-2", "Sky Sports", "Injury update ahead of weekend",
                          "https://example.test/2", None)
    items = RSSNewsCollector.to_evidence([article], team_names={"team-1": "Arsenal"})
    assert items == []


def test_duplicate_articles_collapse_by_url():
    class Response:
        content = b"""<rss><channel>
        <item><title>Match preview</title><link>https://example.test/a</link></item>
        <item><title>Different title</title><link>https://example.test/a</link></item>
        </channel></rss>"""
        def raise_for_status(self):
            return None
    class Session:
        def get(self, *args, **kwargs):
            return Response()
    collector = RSSNewsCollector(feeds=(("Test", "https://example.test/rss"),), session=Session())
    assert len(collector.collect()) == 1
