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
    assert items[0].details["confirmation_state"] == "reported_not_confirmed"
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


def test_atom_feed_is_parsed_with_iso_timestamp():
    class Response:
        content = b"""<feed xmlns="http://www.w3.org/2005/Atom">
          <entry><title>Arsenal injury update</title>
          <link href="https://example.test/atom-story"/>
          <published>2026-11-24T10:30:00Z</published>
          <summary>Player unavailable</summary></entry></feed>"""
        def raise_for_status(self):
            return None
    class Session:
        def get(self, *args, **kwargs):
            return Response()
    collector = RSSNewsCollector(feeds=(("Atom", "https://example.test/atom"),), session=Session())
    articles = collector.collect()
    assert len(articles) == 1
    assert articles[0].url == "https://example.test/atom-story"
    assert articles[0].published_at == datetime(2026, 11, 24, 10, 30, tzinfo=timezone.utc)
    assert articles[0].retrieved_at is not None
    assert articles[0].retrieved_at.tzinfo is not None


def test_failed_feed_does_not_block_successful_feed():
    class Response:
        content = b"<rss><channel><item><title>Valid story</title></item></channel></rss>"
        def raise_for_status(self):
            return None
    class Session:
        def get(self, url, **kwargs):
            if url.endswith("bad"):
                import requests
                raise requests.Timeout()
            return Response()
    collector = RSSNewsCollector(
        feeds=(("Bad", "https://example.test/bad"), ("Good", "https://example.test/good")),
        session=Session(), max_workers=2,
    )
    assert [item.title for item in collector.collect()] == ["Valid story"]



def test_rss_health_and_cache_are_persisted():
    from ub200_intelligence.storage import SQLiteStore

    class Response:
        status_code = 200
        headers = {"ETag": '"v2"', "Last-Modified": "Fri, 26 Dec 2026 08:00:00 GMT"}
        content = b"<rss><channel><item><title>Team news</title></item></channel></rss>"
        def raise_for_status(self):
            return None
    class Session:
        def get(self, *args, **kwargs):
            return Response()

    store = SQLiteStore(":memory:")
    # SQLite :memory: connections are isolated, so use a file-backed test database.
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as folder:
        store = SQLiteStore(Path(folder) / "rss.db")
        collector = RSSNewsCollector(
            feeds=(("Test feed", "https://example.test/rss"),),
            session=Session(), store=store,
        )
        articles, health = collector.collect_with_report()
        assert len(articles) == 1
        assert health[0]["status"] == "updated"
        cache = store.get_provider_payload("rss-feed-cache", __import__(
            "ub200_intelligence.providers.rss_news", fromlist=["_source_key"]
        )._source_key("Test feed", "https://example.test/rss"), max_age_hours=24)
        assert cache["etag"] == '"v2"'
        health_row = store.get_provider_payload("rss-feed-health", __import__(
            "ub200_intelligence.providers.rss_news", fromlist=["_source_key"]
        )._source_key("Test feed", "https://example.test/rss"), max_age_hours=24)
        assert health_row["status"] == "updated"
