from ub200_intelligence.publishing.telegram import TelegramPublisher


class Response:
    def __init__(self, status, payload):
        self.status_code = status
        self.payload = payload
    def json(self):
        return self.payload


class Session:
    def __init__(self):
        self.calls = []
    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if url.endswith("/getMe") and "new-invalid" in url:
            return Response(401, {"ok": False, "description": "Unauthorized"})
        if url.endswith("/getMe"):
            return Response(200, {"ok": True, "result": {"id": 123, "username": "ub200_bot"}})
        if url.endswith("/getChat"):
            return Response(200, {"ok": True, "result": {"id": "-100123"}})
        if url.endswith("/getChatMember"):
            return Response(200, {"ok": True, "result": {
                "status": "administrator", "can_post_messages": True,
            }})
        if url.endswith("/sendMessage"):
            return Response(200, {"ok": True, "result": {"message_id": 77}})
        raise AssertionError(url)


def test_publisher_tries_new_secret_then_legacy_and_checks_channel_permissions(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:new-invalid-token-long-enough")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN_LEGACY", "654321:legacy-valid-token-long-enough")
    session = Session()
    result = TelegramPublisher(session=session).publish("-100123", "<b>Test</b>")
    assert result.status == "sent"
    assert result.message_id == "77"
    assert result.credential_name == "BOT_TOKEN"
    assert session.calls[-1][0].endswith("/sendMessage")


def test_publisher_never_sends_when_bot_lacks_channel_permission(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "654321:legacy-valid-token-long-enough")
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN_LEGACY", raising=False)

    class NoPermission(Session):
        def get(self, url, **kwargs):
            if url.endswith("/getChatMember"):
                return Response(200, {"ok": True, "result": {
                    "status": "member", "can_post_messages": False,
                }})
            return super().get(url, **kwargs)

    session = NoPermission()
    result = TelegramPublisher(session=session).publish("-100123", "Test")
    assert result.status == "failed"
    assert "administrator" in result.error or "can_post_messages" in result.error
    assert not any(url.endswith("/sendMessage") for url, _ in session.calls)
