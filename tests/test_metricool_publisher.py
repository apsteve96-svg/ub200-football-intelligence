from ub200_intelligence.publishing.metricool import MetricoolPublisher


class Response:
    status_code = 201
    def json(self):
        return {"id": 12345}


class Session:
    def __init__(self):
        self.calls = []
    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return Response()


def test_metricool_fallback_schedules_facebook_text_post():
    session = Session()
    publisher = MetricoolPublisher(
        token="secret", user_id="6242851", blog_id="7958595",
        network="facebook", timezone_name="Africa/Porto-Novo", session=session,
    )
    result = publisher.schedule("2026-12-01", "<b>UB200 Nation</b>")
    assert result.status == "scheduled"
    assert result.post_id == "12345"
    url, kwargs = session.calls[0]
    assert url.endswith("/v2/scheduler/posts")
    assert kwargs["params"] == {"blogId": "7958595", "userId": "6242851"}
    assert kwargs["headers"]["X-Mc-Auth"] == "secret"
    assert kwargs["json"]["text"] == "UB200 Nation"
    assert "<b>" not in kwargs["json"]["text"]
    assert kwargs["json"]["providers"] == [{"network": "facebook"}]
    assert kwargs["json"]["facebookData"] == {"type": "POST"}
    assert kwargs["json"]["autoPublish"] is True
    assert kwargs["json"]["publicationDate"]["timezone"] == "Africa/Porto-Novo"


def test_metricool_fallback_never_attempts_without_rest_credentials():
    session = Session()
    result = MetricoolPublisher(session=session).schedule(
        "2026-12-01", "post"
    )
    assert result.status == "failed"
    assert session.calls == []


def test_metricool_fallback_refuses_text_only_instagram_posts():
    session = Session()
    result = MetricoolPublisher(
        token="secret", user_id="1", blog_id="2",
        network="instagram", session=session,
    ).schedule("2026-12-01", "post")
    assert result.status == "failed"
    assert session.calls == []



def test_metricool_plain_text_keeps_affiliate_link_url():
    message = '<b>UB200</b> <a href="https://example.com/?a=1&amp;b=2">Offre</a>'
    plain = MetricoolPublisher._plain_text(message)
    assert plain == "UB200 Offre — https://example.com/?a=1&b=2"
