from datetime import datetime, timezone

from ub200_intelligence.domain import EvidenceStatus, EvidenceType
from ub200_intelligence.ai_research import GeminiResearchExtractor
from ub200_intelligence.providers.rss_news import NewsArticle


class FakeResponse:
    status_code = 200
    def __init__(self, payload):
        self.payload = payload
    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, response):
        self.response = response
        self.calls = []
    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


def test_ai_research_only_persists_exact_quoted_reported_claims(monkeypatch):
    article = NewsArticle(
        "https://example.test/arsenal", "BBC Sport",
        "Arsenal injury update", "https://example.test/arsenal",
        datetime(2026, 12, 27, tzinfo=timezone.utc),
        "Arsenal confirmed Bukayo Saka is unavailable with an ankle injury.",
        datetime(2026, 12, 28, tzinfo=timezone.utc),
    )
    output = {
        "candidates": [{"content": {"parts": [{"text":
            '{"items":[{"article_id":"https://example.test/arsenal","claims":['
            '{"team_name":"Arsenal","type":"injury","player_name":"Bukayo Saka",'
            '"claim":"Bukayo Saka is unavailable with an ankle injury.",'
            '"quote":"Bukayo Saka is unavailable with an ankle injury."},'
            '{"team_name":"Arsenal","type":"injury","player_name":"Bukayo Saka",'
            '"claim":"Bukayo Saka is out for 8 weeks.",'
            '"quote":"Bukayo Saka is unavailable with an ankle injury."},'
            '{"team_name":"Chelsea","type":"injury","player_name":null,'
            '"claim":"Chelsea injury update.","quote":"Arsenal confirmed Bukayo Saka"}'
            ']}]}'
        }]} }]
    }
    output["candidates"][0]["groundingMetadata"] = {"webSearchQueries": ["Arsenal latest injury news"], "groundingChunks": [{"web": {"uri": "https://www.arsenal.com/news/injury-update", "title": "Arsenal injury update"}}]}
    session = FakeSession(FakeResponse(output))
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("UB200_GEMINI_GOOGLE_SEARCH_ENABLED", "true")
    extractor = GeminiResearchExtractor(session=session)
    evidence, report = extractor.extract([article], team_names={"team-arsenal": "Arsenal"})

    assert len(evidence) == 1
    assert evidence[0].status is EvidenceStatus.REPORTED
    assert evidence[0].evidence_type is EvidenceType.INJURY
    assert evidence[0].details["prediction_feature_eligible"] is False
    assert report["provider"] == "gemini"
    assert report["claims_rejected"] == 2
    assert report["google_search_enabled"] is True
    assert report["google_search_queries"] == ["Arsenal latest injury news"]
    assert report["google_search_sources"] == [{"title": "Arsenal injury update", "url": "https://www.arsenal.com/news/injury-update"}]
    assert session.calls[0][1]["json"]["tools"] == [{"google_search": {}}]
    assert len(session.calls) == 1


def test_ai_research_never_runs_openai_fallback_without_explicit_opt_in(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    monkeypatch.delenv("UB200_AI_RESEARCH_OPENAI_FALLBACK", raising=False)

    class FailedSession:
        def post(self, *args, **kwargs):
            return FakeResponse({"error": "unavailable"})

    extractor = GeminiResearchExtractor(session=FailedSession())
    article = NewsArticle(
        "a1", "BBC", "Arsenal injury", "https://example.test/a1",
        datetime(2026, 12, 27, tzinfo=timezone.utc), "Arsenal injury update",
    )
    import pytest
    from ub200_intelligence.ai_research import AIResearchError
    with pytest.raises(AIResearchError):
        extractor.extract([article], team_names={"a": "Arsenal"})

def test_ai_research_falls_back_to_plain_gemini_when_search_quota_is_unavailable(monkeypatch):
    article = NewsArticle(
        "a2", "BBC Sport", "Arsenal update", "https://example.test/a2",
        datetime(2026, 12, 27, tzinfo=timezone.utc), "Arsenal confirmed an injury update.",
    )
    payload = {"candidates": [{"content": {"parts": [{"text": '{"items":[]}'}]}}]}

    class SearchQuotaSession:
        def __init__(self):
            self.calls = []
        def post(self, url, **kwargs):
            self.calls.append({**kwargs, "json": dict(kwargs.get("json") or {})})
            if len(self.calls) == 1:
                class QuotaResponse(FakeResponse):
                    status_code = 429
                return QuotaResponse({"error": "search grounding unavailable"})
            return FakeResponse(payload)

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("UB200_GEMINI_GOOGLE_SEARCH_ENABLED", "true")
    session = SearchQuotaSession()
    evidence, report = GeminiResearchExtractor(session=session).extract(
        [article], team_names={"arsenal": "Arsenal"},
    )

    assert evidence == []
    assert report["provider"] == "gemini"
    assert report["google_search_status"] == "unavailable_or_quota_limited_plain_gemini_fallback"
    assert report["google_search_enabled"] is False
    assert session.calls[0]["json"]["tools"] == [{"google_search": {}}]
    assert "tools" not in session.calls[1]["json"]

