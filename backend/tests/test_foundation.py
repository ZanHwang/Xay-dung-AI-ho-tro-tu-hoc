"""Backend foundation (region 5): sign-in limits and email spelling, password
change ending old sessions, the 30-day refresh chain, bcrypt without passlib,
health checks, the user lookup off the event loop, saving a message after a
dropped connection, and the DB connection handed back before AI calls."""

import inspect
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from jose import jwt
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from app.ai.llm import OpenAIProvider
from app.config import settings
from app.database import Base, get_db, get_session_factory
from app.main import app
from app.models import Conversation, Message, MessageRole, User
from app.utils import rate_limit, security
from app.utils.security import hash_password, timestamp, verify_password

_db_dir = tempfile.mkdtemp(prefix="tuhoc-foundation-tests-")
engine = create_engine(f"sqlite:///{Path(_db_dir, 'foundation.db').as_posix()}", connect_args={"check_same_thread": False})
_Sessions = sessionmaker(autocommit=False, autoflush=False, bind=engine)
opened = []  # every session handed to the app, to see which hold a transaction


def TestingSessionLocal():
    session = _Sessions()
    opened.append(session)
    return session


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(autouse=True)
def setup_database():
    opened.clear()
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client():
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_session_factory] = lambda: TestingSessionLocal
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_session_factory, None)


PASSWORD = "password123"


def register(client, email="hoc@example.com", ip=None, password=PASSWORD):
    headers = {"X-Forwarded-For": ip} if ip else {}
    return client.post("/api/auth/register", headers=headers, json={
        "email": email, "password": password, "confirm_password": password, "full_name": "Học sinh",
    })


def login(client, email="hoc@example.com", password=PASSWORD, ip=None):
    headers = {"X-Forwarded-For": ip} if ip else {}
    return client.post("/api/auth/login", headers=headers, data={"username": email, "password": password})


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def user_row(email="hoc@example.com"):
    db = _Sessions()
    try:
        return db.query(User).filter_by(email=email).first()
    finally:
        db.close()


def token_for(user_id, *, issued, auth_time=None):
    """A token as an earlier version (or an earlier moment) would have made it."""
    claims = {"sub": str(user_id), "exp": datetime.utcnow() + timedelta(minutes=30), "iat": timestamp(issued)}
    if auth_time is not None:
        claims["auth_time"] = timestamp(auth_time)
    return jwt.encode(claims, settings.secret_key, algorithm=settings.algorithm)


# ---------------------------------------------------------------------------
# Email spelling (VĐ4)
# ---------------------------------------------------------------------------

def test_an_email_is_one_account_whatever_its_capitals(client):
    assert register(client, email="  Hoc@Example.COM ").status_code == 201
    assert user_row("hoc@example.com") is not None
    assert login(client, email="HOC@example.com").status_code == 200
    assert register(client, email="hoc@EXAMPLE.com").status_code == 400


# ---------------------------------------------------------------------------
# Sign-in limits (VĐ4)
# ---------------------------------------------------------------------------

def test_ten_wrong_passwords_lock_the_email_even_for_the_right_one(client):
    register(client)
    for _ in range(10):
        assert login(client, password="sai-mat-khau").status_code == 401
    locked = login(client)
    assert locked.status_code == 429
    assert "phút" in locked.json()["detail"]
    assert int(locked.headers["Retry-After"]) > 14 * 60
    # Another account is not affected.
    register(client, email="ban@example.com")
    assert login(client, email="ban@example.com").status_code == 200


def test_a_right_password_clears_earlier_mistakes(client):
    register(client)
    for _ in range(9):
        login(client, password="sai")
    assert login(client).status_code == 200
    for _ in range(9):
        assert login(client, password="sai").status_code == 401
    assert login(client).status_code == 200


def test_the_lock_ends_after_15_minutes():
    limiter = rate_limit.AuthLimiter()
    for _ in range(10):
        limiter.login_failed("a@x.com", now=1000.0)
    with pytest.raises(Exception) as caught:
        limiter.before_login("1.2.3.4", "a@x.com", now=1000.0 + 14 * 60)
    assert caught.value.status_code == 429
    limiter.before_login("1.2.3.4", "a@x.com", now=1000.0 + 15 * 60 + 1)  # no error


def test_one_address_gets_30_tries_per_15_minutes(client):
    for n in range(30):
        assert login(client, email=f"khong-co-{n}@example.com", ip="203.0.113.7").status_code == 401
    assert login(client, email="khac@example.com", ip="203.0.113.7").status_code == 429
    assert login(client, email="khac@example.com", ip="198.51.100.9").status_code == 401


def test_one_address_signs_up_at_most_10_accounts_an_hour(client):
    for n in range(10):
        assert register(client, email=f"hs{n}@example.com", ip="203.0.113.8").status_code == 201
    assert register(client, email="hs10@example.com", ip="203.0.113.8").status_code == 429
    assert register(client, email="hs10@example.com", ip="198.51.100.1").status_code == 201


# ---------------------------------------------------------------------------
# Sessions (VĐ5)
# ---------------------------------------------------------------------------

def test_changing_the_password_ends_older_sessions_but_keeps_this_device(client):
    register(client)
    user = user_row()
    old = token_for(user.id, issued=datetime.utcnow() - timedelta(seconds=5))
    assert client.get("/api/auth/me", headers=bearer(old)).status_code == 200

    changed = client.post("/api/auth/change-password", headers=bearer(old),
                          json={"old_password": PASSWORD, "new_password": "matkhau-moi-456"})
    assert changed.status_code == 200
    fresh = changed.json()["access_token"]

    assert client.get("/api/auth/me", headers=bearer(old)).status_code == 401
    assert client.get("/api/auth/me", headers=bearer(fresh)).status_code == 200
    assert login(client).status_code == 401
    assert login(client, password="matkhau-moi-456").status_code == 200


def test_refreshing_keeps_the_original_sign_in_time(client):
    register(client)
    user = user_row()
    signed_in = datetime.utcnow() - timedelta(days=3)
    token = token_for(user.id, issued=datetime.utcnow(), auth_time=signed_in)
    refreshed = client.post("/api/auth/refresh", headers=bearer(token))
    assert refreshed.status_code == 200
    claims = jwt.decode(refreshed.json()["access_token"], settings.secret_key, algorithms=[settings.algorithm])
    assert claims["auth_time"] == timestamp(signed_in)


def test_a_refresh_chain_ends_30_days_after_signing_in(client):
    register(client)
    user = user_row()
    token = token_for(user.id, issued=datetime.utcnow(), auth_time=datetime.utcnow() - timedelta(days=31))
    assert client.post("/api/auth/refresh", headers=bearer(token)).status_code == 401
    # Still a valid token for everything else until it expires.
    assert client.get("/api/auth/me", headers=bearer(token)).status_code == 200


def test_a_token_from_before_this_version_still_works_and_refreshes(client):
    register(client)
    user = user_row()
    legacy = jwt.encode({"sub": str(user.id), "exp": datetime.utcnow() + timedelta(minutes=30)},
                        settings.secret_key, algorithm=settings.algorithm)
    assert client.get("/api/auth/me", headers=bearer(legacy)).status_code == 200
    assert client.post("/api/auth/refresh", headers=bearer(legacy)).status_code == 200


# ---------------------------------------------------------------------------
# bcrypt without passlib, dead routes (VĐ6)
# ---------------------------------------------------------------------------

PASSLIB_HASH = "$2b$12$nYTciGdvym5kxMBLUxyZjesVLbBdRN7.ft7XbWR5e./SrgXjJWuYK"  # passlib, "matkhau-cu-123"


def test_a_password_hashed_by_passlib_still_signs_in(client):
    assert verify_password("matkhau-cu-123", PASSLIB_HASH)
    assert not verify_password("matkhau-khac", PASSLIB_HASH)
    register(client)
    db = _Sessions()
    db.query(User).filter_by(email="hoc@example.com").update({"hashed_password": PASSLIB_HASH})
    db.commit()
    db.close()
    assert login(client, password="matkhau-cu-123").status_code == 200


def test_new_hashes_keep_the_same_format():
    hashed = hash_password("mật khẩu tiếng Việt")
    assert hashed.startswith("$2b$12$")
    assert verify_password("mật khẩu tiếng Việt", hashed)
    assert not verify_password("mat khau tieng Viet", hashed)
    assert not verify_password("x", "not-a-hash")


def test_the_old_empty_forgot_password_call_is_not_accepted(client):
    # The empty route took ?email= and did nothing (removed in region 5). The
    # real one (test_password_reset.py) takes a JSON body.
    assert client.post("/api/auth/forgot-password?email=a@example.com").status_code in (422, 503)


# ---------------------------------------------------------------------------
# The user lookup runs off the event loop (VĐ1)
# ---------------------------------------------------------------------------

def test_the_user_lookup_is_a_plain_function():
    assert not inspect.iscoroutinefunction(security.get_current_user)
    assert not inspect.iscoroutinefunction(security.get_current_session)


# ---------------------------------------------------------------------------
# Health (VĐ7)
# ---------------------------------------------------------------------------

def test_health_touches_nothing_outside_the_process(client, monkeypatch):
    from app.utils import health

    def broken():
        raise RuntimeError("could not connect to server ep-secret-host.neon.tech")

    monkeypatch.setattr(health, "_ping_database", broken)
    assert client.get("/health").json() == {"status": "healthy"}


def test_deep_health_reports_parts_without_error_text(client, monkeypatch):
    from app.utils import health

    def broken():
        raise RuntimeError("could not connect to server ep-secret-host.neon.tech")

    async def qdrant_ok():
        return "ok"

    monkeypatch.setattr(health, "_ping_database", broken)
    monkeypatch.setattr(health, "check_qdrant", qdrant_ok)
    body = client.get("/health/deep").json()
    assert body == {"status": "degraded", "components": {"database": "error", "qdrant": "ok"}}
    assert client.get("/health/db").status_code == 404


# ---------------------------------------------------------------------------
# Saving after a dropped connection, connection handed back (VĐ2)
# ---------------------------------------------------------------------------

def test_a_message_is_saved_once_after_the_connection_drops(client, monkeypatch):
    from app.services import conversation_service
    from app.services.conversation_service import ConversationService

    register(client)
    user = user_row()
    db = _Sessions()
    conversation = Conversation(user_id=user.id, title="Hỏi")
    db.add(conversation)
    db.commit()
    conversation_id = conversation.id

    real_commit = db.commit
    failures = []

    def flaky_commit():
        if not failures:
            failures.append(1)
            raise OperationalError("COMMIT", {}, Exception("SSL connection has been closed unexpectedly"))
        real_commit()

    monkeypatch.setattr(db, "commit", flaky_commit)
    monkeypatch.setattr(conversation_service.time, "sleep", lambda seconds: None)
    ConversationService(db).create_message(conversation_id, user.id, MessageRole.ASSISTANT, "Câu trả lời.")
    db.close()

    assert failures == [1]
    check = _Sessions()
    assert [m.content for m in check.query(Message).filter_by(conversation_id=conversation_id)] == ["Câu trả lời."]
    check.close()


def test_no_db_connection_is_held_while_the_ai_works(client, monkeypatch):
    from app.services import chat_service

    async def generate_stream(self, prompt, **kwargs):
        for word in ["Câu", "trả", "lời."]:
            yield word + " "

    monkeypatch.setattr(OpenAIProvider, "generate_stream", generate_stream)
    held = []
    real_prepare = chat_service.ai_orchestrator.prepare

    async def prepare(*args, **kwargs):
        held.append([s for s in opened if s.in_transaction()])
        return await real_prepare(*args, **kwargs)

    monkeypatch.setattr(chat_service.ai_orchestrator, "prepare", prepare)
    register(client)
    token = login(client).json()["access_token"]
    response = client.post("/api/conversations/chat/stream", headers=bearer(token),
                           json={"content": "Xin chào", "mode": "chat"})
    assert response.status_code == 200 and "event: done" in response.text
    assert held == [[]]
    check = _Sessions()
    assert check.query(Message).filter_by(role=MessageRole.ASSISTANT).count() == 1
    check.close()
