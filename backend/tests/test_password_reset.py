"""Forgot password: a single-use, time-limited link by email; the same answer
whether or not the email has an account; earlier sessions end."""
import asyncio
from datetime import datetime, timedelta

import pytest

from app.config import settings
from app.models.password_reset import PasswordResetToken
from app.routers import auth as auth_router
from app.services import mailer, password_reset_service
from app.utils import rate_limit
from tests.test_foundation import (  # noqa: F401 (fixtures)
    PASSWORD, TestingSessionLocal, client, login, register, setup_database,
)

NEW_PASSWORD = "matkhau-moi-789"


@pytest.fixture
def mail(monkeypatch):
    """Mail is configured; spawned sends are kept to run here; sent mails recorded."""
    monkeypatch.setattr(settings, "brevo_api_key", "test-key")
    monkeypatch.setattr(settings, "mail_from_email", "tuhoc@example.com")
    monkeypatch.setattr(settings, "frontend_url", "https://tuhoc.example/")
    spawned, sent = [], []
    monkeypatch.setattr(auth_router, "spawn", spawned.append)

    async def fake_send(to, subject, html, text):
        sent.append({"to": to, "subject": subject, "html": html, "text": text})

    monkeypatch.setattr(password_reset_service, "send_email", fake_send)

    def deliver():
        while spawned:
            asyncio.run(spawned.pop(0))
        return sent

    return deliver


def ask(client, email="hoc@example.com", ip=None):
    headers = {"X-Forwarded-For": ip} if ip else {}
    return client.post("/api/auth/forgot-password", json={"email": email}, headers=headers)


def link_token(mail_item):
    text = mail_item["text"]
    start = text.index("https://tuhoc.example/reset-password?token=") + len("https://tuhoc.example/reset-password?token=")
    return text[start:].split()[0]


def test_the_answer_is_the_same_with_or_without_an_account(client, mail):
    register(client)
    known, unknown = ask(client), ask(client, "khong-co@example.com")
    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json()
    sent = mail()
    assert [m["to"] for m in sent] == ["hoc@example.com"]
    assert "Spam" in known.json()["message"]


def test_the_link_sets_a_new_password_once_and_ends_old_sessions(client, mail):
    register(client)
    old_token = login(client).json()["access_token"]
    ask(client, "  HOC@Example.com ")  # the same address however it is typed
    token = link_token(mail()[0])
    with TestingSessionLocal() as db:
        stored = db.query(PasswordResetToken).one()
        assert stored.token_hash != token and len(stored.token_hash) == 64  # only the hash is kept
    done = client.post("/api/auth/reset-password", json={"token": token, "new_password": NEW_PASSWORD})
    assert done.status_code == 200, done.text
    assert login(client).status_code == 401
    assert login(client, password=NEW_PASSWORD).status_code == 200
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {old_token}"}).status_code == 401
    again = client.post("/api/auth/reset-password", json={"token": token, "new_password": "khac-nua-123"})
    assert again.status_code == 400 and "đã dùng" in again.json()["detail"]


def test_an_expired_or_wrong_link_is_refused(client, mail):
    register(client)
    ask(client)
    token = link_token(mail()[0])
    with TestingSessionLocal() as db:
        db.query(PasswordResetToken).update({"expires_at": datetime.utcnow() - timedelta(minutes=1)})
        db.commit()
    for value in (token, "x" * 43):
        response = client.post("/api/auth/reset-password", json={"token": value, "new_password": NEW_PASSWORD})
        assert response.status_code == 400
    assert login(client).status_code == 200


def test_a_new_link_voids_the_previous_one(client, mail):
    register(client)
    ask(client)
    ask(client)
    first, second = (link_token(m) for m in mail())
    assert client.post("/api/auth/reset-password", json={"token": first, "new_password": NEW_PASSWORD}).status_code == 400
    assert client.post("/api/auth/reset-password", json={"token": second, "new_password": NEW_PASSWORD}).status_code == 200


def test_a_short_new_password_is_refused(client, mail):
    register(client)
    ask(client)
    token = link_token(mail()[0])
    assert client.post("/api/auth/reset-password", json={"token": token, "new_password": "ngan"}).status_code == 422


def test_limits_per_email_and_per_ip(client, mail):
    register(client)
    for _ in range(rate_limit.RESET_MAILS_PER_EMAIL + 2):
        assert ask(client, ip="1.1.1.1").status_code == 200  # still the same answer
    assert len(mail()) == rate_limit.RESET_MAILS_PER_EMAIL
    for i in range(rate_limit.RESET_REQUESTS_PER_IP):
        ask(client, f"ai{i}@example.com", ip="2.2.2.2")
    assert ask(client, "nua@example.com", ip="2.2.2.2").status_code == 429


def test_trying_links_is_limited_per_ip(client, mail):
    for _ in range(rate_limit.RESET_ATTEMPTS_PER_IP):
        client.post("/api/auth/reset-password", json={"token": "y" * 43, "new_password": NEW_PASSWORD},
                    headers={"X-Forwarded-For": "3.3.3.3"})
    blocked = client.post("/api/auth/reset-password", json={"token": "y" * 43, "new_password": NEW_PASSWORD},
                          headers={"X-Forwarded-For": "3.3.3.3"})
    assert blocked.status_code == 429


def test_without_mail_settings_the_feature_says_it_is_off(client, monkeypatch):
    monkeypatch.setattr(settings, "brevo_api_key", "")
    register(client)
    response = ask(client)
    assert response.status_code == 503 and "Chưa bật" in response.json()["detail"]


def test_the_email_holds_the_link_and_a_failure_is_logged_without_it(monkeypatch, caplog):
    monkeypatch.setattr(settings, "frontend_url", "https://tuhoc.example")
    sent = []

    async def capture(to, subject, html, text):
        sent.append((to, subject, html, text))

    monkeypatch.setattr(password_reset_service, "send_email", capture)
    asyncio.run(password_reset_service.send_reset_email("hoc@example.com", "BI-MAT-123"))
    to, subject, html, text = sent[0]
    assert to == "hoc@example.com" and "TuHoc" in subject
    assert "https://tuhoc.example/reset-password?token=BI-MAT-123" in text and "BI-MAT-123" in html

    async def broken(*args):
        raise mailer.MailError("Brevo answered 401: key not found")

    monkeypatch.setattr(password_reset_service, "send_email", broken)
    asyncio.run(password_reset_service.send_reset_email("hoc@example.com", "BI-MAT-456"))
    assert "401" in caplog.text and "BI-MAT-456" not in caplog.text


def test_brevo_request_shape(monkeypatch):
    import httpx
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(201, json={"messageId": "x"})

    monkeypatch.setattr(settings, "brevo_api_key", "test-key")
    monkeypatch.setattr(settings, "mail_from_email", "tuhoc@example.com")
    monkeypatch.setattr("app.ai.llm._http", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    asyncio.run(mailer.send_email("hoc@example.com", "Chủ đề", "<p>a</p>", "a"))
    request = seen[0]
    assert str(request.url) == mailer.BREVO_SEND_URL and request.headers["api-key"] == "test-key"
    import json
    body = json.loads(request.content)
    assert body["sender"]["email"] == "tuhoc@example.com" and body["to"] == [{"email": "hoc@example.com"}]


def test_a_new_password_needs_8_to_100_characters_everywhere(client):
    """Signing up and changing the password follow the reset rule (S3,
    04/12/2026): the pages ask for 8+, the server took 6."""
    from tests.test_foundation import bearer
    assert register(client, password="bay-ky7").status_code == 422
    assert register(client, password="x" * 101).status_code == 422
    assert register(client).status_code in (200, 201)
    token = login(client).json()["access_token"]
    change = lambda new: client.post("/api/auth/change-password", headers=bearer(token),
                                     json={"old_password": PASSWORD, "new_password": new})
    assert change("bay-ky7").status_code == 422
    assert change("x" * 101).status_code == 422
    assert change("tam-ky-tu").status_code == 200
