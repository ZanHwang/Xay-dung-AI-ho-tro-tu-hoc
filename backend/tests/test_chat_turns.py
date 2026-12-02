"""AI Tutor and Đọc answers (region 2): titles, history size, AI failures and
"Gửi lại", image transcripts, PDF attachments, follow-up search, streaming,
summaries. No real AI, Qdrant or database server."""
import asyncio
import json
import tempfile
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.ai.errors import AIUnavailableError
from app.ai.llm import OpenAIProvider
from app.ai.rag import RAGPipeline
from app.config import settings
from app.database import Base, get_db, get_session_factory
from app.main import app
from app.models import ChatAttachment, Document, DocumentStatus, Message, ReadingChatMessage, User

_db_dir = tempfile.mkdtemp(prefix="tuhoc-chat-tests-")
engine = create_engine(f"sqlite:///{Path(_db_dir, 'chat.db').as_posix()}", connect_args={"check_same_thread": False})
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(autouse=True)
def setup_database():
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


class FakeAI:
    """Stands in for OpenAI chat: records every call, answers from a script."""

    def __init__(self):
        self.calls = []
        self.answer = "Câu trả lời."
        self.fail = None

    def messages(self, n=-1):
        return self.calls[n].get("messages") or [{"role": "user", "content": self.calls[n]["prompt"]}]


@pytest.fixture
def ai(monkeypatch):
    fake = FakeAI()

    async def generate(self, prompt, **kwargs):
        fake.calls.append({"prompt": prompt, **kwargs})
        if fake.fail:
            raise fake.fail
        return fake.answer

    async def generate_stream(self, prompt, **kwargs):
        fake.calls.append({"prompt": prompt, **kwargs})
        if fake.fail:
            raise fake.fail
        for word in fake.answer.split(" "):
            yield word + " "

    monkeypatch.setattr(OpenAIProvider, "generate", generate)
    monkeypatch.setattr(OpenAIProvider, "generate_stream", generate_stream)
    return fake


@pytest.fixture
def searches(monkeypatch):
    """Document search: records each query; returns one chunk per document."""
    seen = []

    async def search(self, query, user_id, document_ids=None, limit=5, score_threshold=None, vector=None):
        seen.append({"query": query, "document_ids": document_ids, "score_threshold": score_threshold})
        return [
            {"id": f"c-{d}", "content": "[Trang 2] nội dung tài liệu.", "document_name": "tai-lieu.pdf",
             "document_id": str(d), "score": 0.5, "figure": None}
            for d in (document_ids or [])
        ]

    monkeypatch.setattr(RAGPipeline, "search_documents", search)
    return seen


@pytest.fixture
def no_background(monkeypatch):
    """PDF attachments start processing in the background: record, don't run."""
    from app.routers import conversations
    started = []

    def spawn(coro):
        started.append(coro)
        coro.close()

    monkeypatch.setattr(conversations, "spawn", spawn)
    return started


def login(client, email="hoc@example.com"):
    client.post("/api/auth/register", json={
        "email": email, "password": "password123", "confirm_password": "password123", "full_name": "Học sinh",
    })
    token = client.post("/api/auth/login", data={"username": email, "password": "password123"}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def events(response):
    """[(event, data)] from a server-sent-events body."""
    out = []
    for block in response.text.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in lines:
            out.append((lines["event"], json.loads(lines["data"])))
    return out


def chat(client, headers, **body):
    return client.post("/api/conversations/chat", headers=headers, json={"mode": "chat", **body})


def db_rows(model, **filters):
    db = TestingSessionLocal()
    try:
        return db.query(model).filter_by(**filters).all()
    finally:
        db.close()


# ---------------------------------------------------------------------------
# History size (VĐ8)
# ---------------------------------------------------------------------------

def test_history_keeps_the_newest_messages_within_the_size():
    from app.ai.history import SHORTENED, trim_history
    messages = [{"role": "user", "content": f"tin {i} " + "x" * 90} for i in range(10)]  # ~100 chars each

    kept = trim_history(messages, max_messages=30, max_chars=350, max_each=3000)

    assert [m["content"][:6] for m in kept] == ["tin 7 ", "tin 8 ", "tin 9 "]
    long = trim_history([{"role": "user", "content": "y" * 5000}], 30, 16000, 3000)
    assert long[0]["content"].endswith(SHORTENED) and len(long[0]["content"]) < 3100
    assert len(trim_history(messages, max_messages=2, max_chars=99999, max_each=3000)) == 2


def test_a_question_longer_than_8000_characters_is_refused(client, ai):
    headers = login(client)

    response = chat(client, headers, content="a" * (settings.chat_message_max_chars + 1))

    assert response.status_code == 422
    assert ai.calls == []


def test_each_question_carries_a_bounded_history(client, ai):
    headers = login(client)
    ai.answer = "z" * 5000  # long answers: each goes back shortened
    conversation_id = chat(client, headers, content="câu 1").json()["message"]["conversation_id"]
    for n in range(2, 9):
        chat(client, headers, content=f"câu {n}", conversation_id=conversation_id)

    sent = ai.messages()[1:-1]  # without the system prompt and the new question
    assert sum(len(m["content"]) for m in sent) <= settings.ask_memory_chars
    assert all(len(m["content"]) <= settings.ask_memory_message_chars + 20 for m in sent)



# ---------------------------------------------------------------------------
# Titles (VĐ5)
# ---------------------------------------------------------------------------

def test_a_new_conversation_takes_the_apps_title(client, ai):
    headers = login(client)

    reply = chat(client, headers, content="stemming khác lemmatization thế nào", title="Stemming và lemmatization")

    conversation_id = reply.json()["message"]["conversation_id"]
    assert client.get(f"/api/conversations/{conversation_id}", headers=headers).json()["title"] == "Stemming và lemmatization"
    found = client.get("/api/conversations/?q=lemmatization", headers=headers).json()
    assert found["total"] == 1


def test_without_a_title_the_question_names_the_conversation(client, ai):
    from app.services.chat_service import title_from_question
    headers = login(client)

    reply = chat(client, headers, content="Giải thích giúp em định luật bảo toàn năng lượng trong cơ học cổ điển là gì vậy ạ")

    title = client.get(f"/api/conversations/{reply.json()['message']['conversation_id']}", headers=headers).json()["title"]
    assert title.endswith("…") and len(title) <= 61
    assert title_from_question("  ngắn gọn \n dòng hai") == "ngắn gọn"


# ---------------------------------------------------------------------------
# AI failures and "Gửi lại" (VĐ4)
# ---------------------------------------------------------------------------

def test_a_failed_answer_saves_no_made_up_reply_and_can_be_sent_again(client, ai):
    headers = login(client)
    ai.fail = AIUnavailableError()

    failed = client.post("/api/conversations/chat/stream", headers=headers, json={"content": "hỏi", "mode": "chat"})

    got = events(failed)
    assert [e for e, _ in got] == ["start", "error"]
    assert "thử lại" in got[-1][1]["message"]
    start = got[0][1]
    assert [m.role.value for m in db_rows(Message)] == ["user"]  # no answer saved

    ai.fail = None
    again = events(client.post("/api/conversations/chat/stream", headers=headers, json={
        "content": "hỏi", "mode": "chat",
        "conversation_id": start["conversation_id"], "retry_message_id": start["user_message_id"],
    }))
    assert again[-1][0] == "done"
    assert [m.role.value for m in sorted(db_rows(Message), key=lambda m: m.created_at)] == ["user", "assistant"]

    # The question now has an answer: sending it again is refused.
    refused = events(client.post("/api/conversations/chat/stream", headers=headers, json={
        "content": "hỏi", "mode": "chat",
        "conversation_id": start["conversation_id"], "retry_message_id": start["user_message_id"],
    }))
    assert refused[-1][0] == "error" and "câu trả lời" in refused[-1][1]["message"]


def test_out_of_quota_is_a_clear_503_on_the_plain_route(client, ai):
    from app.ai.errors import AIAccountError, QUOTA_MESSAGE
    headers = login(client)
    ai.fail = AIAccountError(QUOTA_MESSAGE)

    response = chat(client, headers, content="hỏi")

    assert response.status_code == 503
    assert response.json()["detail"] == QUOTA_MESSAGE
    assert [m.role.value for m in db_rows(Message)] == ["user"]


# ---------------------------------------------------------------------------
# Streaming (VĐ9b)
# ---------------------------------------------------------------------------

def test_the_answer_streams_in_order_and_is_saved_once_complete(client, ai):
    headers = login(client)
    ai.answer = "Một hai ba"

    got = events(client.post("/api/conversations/chat/stream", headers=headers, json={
        "content": "đếm đi", "mode": "chat", "title": "Đếm số",
    }))

    names = [e for e, _ in got]
    assert names[0] == "start" and names[-1] == "done" and set(names[1:-1]) == {"delta"}
    assert "".join(d["text"] for e, d in got if e == "delta") == "Một hai ba "
    assert got[0][1]["title"] == "Đếm số" and got[0][1]["new_conversation"] is True
    assert got[-1][1]["message"]["content"] == "Một hai ba "
    assert ai.calls[-1].get("max_tokens", 4000) == 4000


# ---------------------------------------------------------------------------
# Images (VĐ2)
# ---------------------------------------------------------------------------

def test_an_image_is_read_once_and_its_text_follows_the_conversation(client, ai, monkeypatch):
    from app.services import chat_service
    reads = []

    async def transcribe(image, mime):
        reads.append(mime)
        return "Bài 3: Tính đạo hàm của $x^2$"

    monkeypatch.setattr(chat_service, "transcribe_chat_image", transcribe)
    headers = login(client)
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 32
    image = client.post("/api/conversations/attachments", headers=headers,
                        files={"file": ("de.png", png, "image/png")}).json()

    first = chat(client, headers, content="giải giúp em", attachment_ids=[image["id"]]).json()
    question = ai.calls[-1]["messages"][-1]["content"]
    assert isinstance(question, list)  # text + the picture
    assert "Bài 3: Tính đạo hàm" in question[0]["text"]
    assert question[1]["image_url"]["detail"] == "low"

    chat(client, headers, content="còn câu b thì sao", conversation_id=first["message"]["conversation_id"])
    assert reads == ["image/png"]  # read once, not again on the next turn
    history = " ".join(m["content"] for m in ai.messages()[1:-1] if isinstance(m["content"], str))
    assert "Bài 3: Tính đạo hàm" in history
    assert isinstance(ai.calls[-1]["messages"][-1]["content"], str)  # no picture re-sent


def test_an_unreadable_image_is_reported_not_skipped(client, ai, monkeypatch):
    from app.services import chat_service

    async def transcribe(image, mime):
        return None

    monkeypatch.setattr(chat_service, "transcribe_chat_image", transcribe)
    headers = login(client)
    image = client.post("/api/conversations/attachments", headers=headers,
                        files={"file": ("mo.png", b"\x89PNG\r\n\x1a\n" + b"0" * 32, "image/png")}).json()

    response = chat(client, headers, content="đọc giúp", attachment_ids=[image["id"]])

    assert response.status_code == 503
    assert "Không đọc được ảnh" in response.json()["detail"]
    assert ai.calls == []


# ---------------------------------------------------------------------------
# PDF attachments (VĐ3)
# ---------------------------------------------------------------------------

def _pdf() -> bytes:
    import pymupdf
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Noi dung")
    return doc.tobytes()


def test_a_pdf_attachment_is_one_file_and_serves_every_later_turn(client, ai, searches, no_background, monkeypatch):
    from app.ai.qdrant_store import qdrant_store
    from app.services.storage import chat_attachment_key, storage

    async def skip(*args, **kwargs):
        return None

    monkeypatch.setattr(qdrant_store, "delete_document", skip)
    headers = login(client)
    uploaded = client.post("/api/conversations/attachments", headers=headers,
                           files={"file": ("bai-giang.pdf", _pdf(), "application/pdf")}).json()

    assert uploaded["document_status"] == "uploaded"
    assert len(no_background) == 1  # processing started right away
    document = db_rows(Document, id=uuid.UUID(uploaded["id"]))[0]
    assert document.subject_id is None
    assert document.file_path == chat_attachment_key(document.user_id, document.id)  # no second copy

    db = TestingSessionLocal()
    db.get(Document, document.id).status = DocumentStatus.READY
    db.commit()
    db.close()

    first = chat(client, headers, content="tóm ý chính", attachment_ids=[uploaded["id"]]).json()
    conversation_id = first["message"]["conversation_id"]
    chat(client, headers, content="trang 2 nói gì", conversation_id=conversation_id)  # no ids sent this time
    assert all(s["document_ids"] == [document.id] for s in searches)
    assert len(searches) >= 2

    assert client.delete(f"/api/conversations/{conversation_id}", headers=headers).status_code == 204
    assert db_rows(Document) == [] and db_rows(ChatAttachment) == []
    assert asyncio.run(storage.try_get(chat_attachment_key(document.user_id, document.id))) is None


def test_removing_an_unsent_pdf_removes_its_document(client, no_background, monkeypatch):
    from app.ai.qdrant_store import qdrant_store

    async def skip(*args, **kwargs):
        return None

    monkeypatch.setattr(qdrant_store, "delete_document", skip)
    headers = login(client)
    uploaded = client.post("/api/conversations/attachments", headers=headers,
                           files={"file": ("x.pdf", _pdf(), "application/pdf")}).json()

    assert client.delete(f"/api/conversations/attachments/{uploaded['id']}", headers=headers).status_code == 204
    assert db_rows(Document) == []


# ---------------------------------------------------------------------------
# Search (VĐ1, VĐ11)
# ---------------------------------------------------------------------------

def test_a_follow_up_also_searches_with_the_previous_question(monkeypatch):
    calls = []

    async def search(self, query, user_id, document_ids=None, limit=5, score_threshold=None, vector=None):
        calls.append(query)
        if "\n" in query:
            return [{"id": "on-topic", "content": "lemmatization", "score": 0.65}]
        return [{"id": "off-topic", "content": "word cloud", "score": 0.40}]

    monkeypatch.setattr(RAGPipeline, "search_documents", search)

    out = asyncio.run(RAGPipeline().search_followup(
        "giải thích thêm ý 2", uuid.uuid4(), previous="stemming khác lemmatization thế nào", limit=8,
    ))

    assert sorted(calls) == ["giải thích thêm ý 2", "stemming khác lemmatization thế nào\ngiải thích thêm ý 2"]
    assert [r["id"] for r in out] == ["on-topic", "off-topic"]
    assert asyncio.run(RAGPipeline().search_followup("câu đầu", uuid.uuid4(), previous=None)) == [
        {"id": "off-topic", "content": "word cloud", "score": 0.40}
    ]


def test_chat_uses_the_lower_cutoff(client, ai, searches):
    headers = login(client)

    chat(client, headers, content="hỏi về tài liệu", mode="rag", document_ids=[str(uuid.uuid4())])

    assert settings.rag_score_threshold == 0.3
    assert all(s["score_threshold"] == 0.3 for s in searches)


# ---------------------------------------------------------------------------
# Đọc (VĐ1, VĐ6, VĐ9b, VĐ11)
# ---------------------------------------------------------------------------

@pytest.fixture
def reading_doc(client):
    headers = login(client, "doc@example.com")
    db = TestingSessionLocal()
    user = db.query(User).filter(User.email == "doc@example.com").first()
    doc = Document(user_id=user.id, filename="bai.pdf", file_path="documents/x.pdf", file_type="pdf",
                   status=DocumentStatus.READY, total_pages=10)
    db.add(doc)
    db.commit()
    ids = (user.id, doc.id)
    db.close()
    return headers, ids[0], ids[1]


def test_reading_searches_without_a_cutoff_and_remembers_the_last_exchanges(client, ai, searches, reading_doc):
    headers, user_id, doc_id = reading_doc
    db = TestingSessionLocal()
    db.add(ReadingChatMessage(user_id=user_id, document_id=doc_id, role="user", content="stemming là gì"))
    db.add(ReadingChatMessage(user_id=user_id, document_id=doc_id, role="assistant", content="Stemming là cắt đuôi từ."))
    db.commit()
    db.close()

    got = events(client.post(f"/api/reading/{doc_id}/ask/stream", headers=headers, json={"question": "cho ví dụ đi"}))

    assert got[-1][0] == "done"
    assert all(s["score_threshold"] is None for s in searches)
    assert "stemming là gì\ncho ví dụ đi" in [s["query"] for s in searches]
    roles = [m["role"] for m in ai.messages()]
    assert roles == ["system", "user", "assistant", "user"]


def test_reading_answer_streams(client, ai, searches, reading_doc):
    headers, _, doc_id = reading_doc
    ai.answer = "Theo trang 2"

    got = events(client.post(f"/api/reading/{doc_id}/ask/stream", headers=headers, json={"question": "trang 2 nói gì"}))

    assert got[-1][0] == "done"
    assert "".join(d["text"] for e, d in got if e == "delta") == "Theo trang 2 "
    assert got[-1][1]["answer"] == "Theo trang 2 "
    # The server saved the exchange itself (the panel no longer posts it).
    saved = client.get(f"/api/reading/{doc_id}/chat-history", headers=headers).json()
    assert [(m["role"], m["content"]) for m in saved] == [("user", "trang 2 nói gì"), ("assistant", "Theo trang 2 ")]
    assert saved[1]["sources"] and saved[1]["sources"][0]["page"] == "2"


def test_a_failed_reading_answer_saves_nothing(client, ai, searches, reading_doc):
    headers, _, doc_id = reading_doc
    ai.fail = AIUnavailableError()

    got = events(client.post(f"/api/reading/{doc_id}/ask/stream", headers=headers, json={"question": "trang 2 nói gì"}))

    assert got[-1][0] == "error" and "thử lại" in got[-1][1]["message"]
    assert client.get(f"/api/reading/{doc_id}/chat-history", headers=headers).json() == []


def test_a_document_still_processing_is_not_asked(client, ai, searches, reading_doc):
    headers, _, doc_id = reading_doc
    db = TestingSessionLocal()
    db.get(Document, doc_id).status = DocumentStatus.EXTRACTING
    db.commit()
    db.close()

    got = events(client.post(f"/api/reading/{doc_id}/ask/stream", headers=headers, json={"question": "x?"}))

    assert got == [("error", {"message": "Tài liệu chưa sẵn sàng để hỏi (đang xử lý)."})]
    assert ai.calls == []


def test_the_old_reading_routes_are_gone(client, reading_doc):
    headers, _, doc_id = reading_doc
    assert client.post(f"/api/reading/{doc_id}/ask", headers=headers, json={"question": "x"}).status_code in (404, 405)
    assert client.post(f"/api/reading/{doc_id}/summarize", headers=headers,
                       json={"from_page": 1, "to_page": 2}).status_code in (404, 405)
    assert client.post(f"/api/reading/{doc_id}/chat-history", headers=headers,
                       json={"user_message": "x"}).status_code in (404, 405)


def _pages_pdf(texts) -> bytes:
    import pymupdf
    doc = pymupdf.open()
    for text in texts:
        page = doc.new_page()
        if text:
            page.insert_textbox(page.rect + (36, 36, -36, -36), text, fontsize=4)
    return doc.tobytes()


def test_a_summary_reads_the_pdf_once_uses_stored_ocr_and_cuts_nothing(client, ai, reading_doc, monkeypatch):
    from app.services import reading_service as rs
    from app.services.document_service import RunCache
    from app.services.storage import storage

    headers, user_id, doc_id = reading_doc
    long_text = ("chu " * 700).strip()  # ~2,800 characters per page
    pdf = _pages_pdf([long_text] * 20 + [""])  # 20 text pages + 1 scanned (empty) page
    db = TestingSessionLocal()
    db.get(Document, doc_id).total_pages = 21
    db.commit()
    db.close()
    asyncio.run(storage.put("documents/x.pdf", pdf, "application/pdf"))
    cache = RunCache(user_id, doc_id)
    asyncio.run(cache.set_ocr(21, "chữ trang scan đã đọc lúc xử lý"))
    asyncio.run(cache.save())

    opened = []
    real_pdf = rs.PdfFile

    def counting(data):
        opened.append(1)
        return real_pdf(data)

    async def no_ocr(png):
        raise AssertionError("page 21 was read when the document was processed")

    monkeypatch.setattr(rs, "PdfFile", counting)
    monkeypatch.setattr(rs, "ocr_page", no_ocr)
    monkeypatch.setattr(rs, "SUMMARY_PART_CHARS", 20000)
    ai.answer = "Tóm tắt."

    got = events(client.post(f"/api/reading/{doc_id}/ask/stream", headers=headers,
                             json={"question": "tóm tắt trang 1-21"}))

    assert got[-1][0] == "done" and got[-1][1]["kind"] == "summary"
    saved = client.get(f"/api/reading/{doc_id}/chat-history", headers=headers).json()
    assert [(m["role"], m.get("kind"), m.get("label")) for m in saved] == [
        ("user", None, None), ("assistant", "summary", "Tóm tắt trang 1–21")]
    assert opened == [1]
    prompts = [c["prompt"] for c in ai.calls if "Tóm tắt trang" in c["prompt"]]
    assert len(prompts) == 3  # ~58,800 characters -> 3 parts, each summarized
    assert all("bị lược bỏ" not in p for p in prompts)
    assert any("chữ trang scan đã đọc lúc xử lý" in p for p in prompts)
    assert "gộp" in ai.calls[-1]["prompt"]


# ---------------------------------------------------------------------------
# Looking at a figure (VĐ7)
# ---------------------------------------------------------------------------

def test_only_a_figure_among_the_best_three_hits_is_looked_at(monkeypatch):
    from app.ai import figures
    looked = []

    async def load(user_id, document_id, filename):
        return b"img"

    async def inspect(question, context, figure, mime="image/png"):
        looked.append(context)
        return "phân tích"

    monkeypatch.setattr(figures, "load_figure", load)
    monkeypatch.setattr(figures, "inspect_figure", inspect)
    hits = [{"content": f"đoạn {i}", "document_id": "d", "figure": None} for i in range(3)]
    hits.append({"content": "đoạn 4", "document_id": "d", "figure": "000.png"})

    assert asyncio.run(figures.inspect_top_figure(uuid.uuid4(), "hỏi", hits)) is None
    hits[1]["figure"] = "001.png"
    assert asyncio.run(figures.inspect_top_figure(uuid.uuid4(), "hỏi", hits)) == "phân tích"
    assert looked == ["đoạn 1"]


def test_the_first_question_gets_the_instructions_as_a_system_message(client, ai):
    """Pasted in front of the question, the instructions read as part of it
    ("công thức tiếng anh" became maths formulas 4/4 times)."""
    headers = login(client)

    chat(client, headers, content="cho tôi 1 vài công thức tiếng anh")

    messages = ai.calls[-1]["messages"]
    assert [m["role"] for m in messages] == ["system", "user"]
    assert messages[-1]["content"] == "cho tôi 1 vài công thức tiếng anh"
