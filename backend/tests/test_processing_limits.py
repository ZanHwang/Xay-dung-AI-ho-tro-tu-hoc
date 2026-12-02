"""Retries, quotas, Qdrant batching, upload size, file cache, topic detection guard.
No real HTTP: OpenAI answers come from httpx.MockTransport, Qdrant is a fake client."""
import asyncio
import io
import json
import uuid

import httpx
import pytest
from fastapi import HTTPException
from qdrant_client.http.exceptions import UnexpectedResponse
from starlette.datastructures import Headers, UploadFile

from app.ai import embedding as embedding_module
from app.ai import vision
from app.ai.embedding import EmbeddingProvider
from app.ai.errors import AIAccountError, AIServiceError, QUOTA_MESSAGE
from app.ai.qdrant_store import QdrantStore
from app.config import settings
from app.services import document_service, quiz_service
from app.services.storage import Storage

# conftest swaps `embed` for a blocker in every test; keep the real one here.
REAL_EMBED = EmbeddingProvider.embed

QUOTA = (429, {"error": {"message": "You exceeded your current quota", "type": "insufficient_quota", "code": "insufficient_quota"}})
BUSY = (429, {"error": {"message": "Rate limit reached", "code": "rate_limit_exceeded"}})
OCR_OK = (200, {"choices": [{"message": {"content": "chữ đọc được"}, "finish_reason": "stop"}]})


def openai(monkeypatch, module, replies):
    """Answer requests from `replies` in turn (the last one repeats); record them and the waits."""
    state = {"requests": [], "slept": []}

    def handler(request):
        state["requests"].append(request)
        status, body = replies.pop(0) if len(replies) > 1 else replies[0]
        return httpx.Response(status, json=body)

    real = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda *a, **k: real(*a, transport=httpx.MockTransport(handler), **k))
    if hasattr(module, "_http"):  # vision shares the chat calls' connection pool
        monkeypatch.setattr(module, "_http", lambda: real(transport=httpx.MockTransport(handler)))

    async def no_sleep(seconds):
        state["slept"].append(seconds)

    monkeypatch.setattr(module.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(settings, "openai_api_key", "test-key")
    return state


# ---------------------------------------------------------------- vision (VĐ6.1)

def test_ocr_retries_a_passing_failure(monkeypatch):
    state = openai(monkeypatch, vision, [(500, {}), BUSY, OCR_OK])

    assert asyncio.run(vision.ocr_page(b"png")) == "chữ đọc được"
    assert len(state["requests"]) == 3


def test_ocr_gives_up_after_three_tries(monkeypatch):
    state = openai(monkeypatch, vision, [(503, {})])

    assert asyncio.run(vision.ocr_page(b"png")) is None
    assert len(state["requests"]) == 3


def test_ocr_stops_at_once_when_the_quota_is_gone(monkeypatch):
    state = openai(monkeypatch, vision, [QUOTA])

    with pytest.raises(AIAccountError, match="hết hạn mức"):
        asyncio.run(vision.ocr_page(b"png"))
    assert len(state["requests"]) == 1


def test_ocr_asks_for_room_for_a_full_page(monkeypatch):
    state = openai(monkeypatch, vision, [OCR_OK])

    text = asyncio.run(vision.ocr_page(b"png"))

    assert json.loads(state["requests"][0].content)["max_tokens"] == vision.OCR_TOKENS == 4000
    assert text == "chữ đọc được" and text.truncated is False


def test_ocr_cut_at_the_cap_is_kept_and_marked(monkeypatch):
    openai(monkeypatch, vision, [(200, {"choices": [{"message": {"content": "nửa trang"}, "finish_reason": "length"}]})])

    text = asyncio.run(vision.ocr_page(b"png"))

    assert text == "nửa trang" and text.truncated is True


def test_query_time_figure_look_just_returns_nothing_without_quota(monkeypatch):
    openai(monkeypatch, vision, [QUOTA])

    assert asyncio.run(vision.inspect_figure("câu hỏi", "ngữ cảnh", b"png")) is None


def test_the_ocr_prompt_asks_for_figure_lines():
    assert vision.FIGURE_LINE in vision.OCR_PROMPT


def test_exam_requires_a_key_before_calling_the_ai(monkeypatch):
    monkeypatch.setattr(settings, "openai_api_key", "")

    def unexpected_client(*args, **kwargs):
        raise AssertionError("Missing credentials must not make an AI request.")

    monkeypatch.setattr(vision.httpx, "AsyncClient", unexpected_client)
    with pytest.raises(AIAccountError, match="OPENAI_API_KEY"):
        asyncio.run(vision.exam_json("Đọc bài làm", b"jpeg"))


@pytest.mark.parametrize("reply,message,attempts", [
    (QUOTA, "hết hạn mức", 1), ((401, {}), "không hợp lệ", 1),
    ((503, {}), "Dịch vụ AI", 3),
])
def test_exam_surfaces_ai_failures_instead_of_an_unreadable_page(monkeypatch, reply, message, attempts):
    state = openai(monkeypatch, vision, [reply])
    with pytest.raises(AIServiceError, match=message):
        asyncio.run(vision.exam_json("Đọc bài làm", b"jpeg"))
    assert len(state["requests"]) == attempts


# ---------------------------------------------------------------- embeddings (VĐ7)

@pytest.fixture
def real_embed(monkeypatch):
    monkeypatch.setattr(EmbeddingProvider, "embed", REAL_EMBED)


def vectors(n=1):
    return (200, {"data": [{"index": i, "embedding": [0.1, 0.2]} for i in range(n)]})


def test_embeddings_stop_at_once_when_the_quota_is_gone(monkeypatch, real_embed):
    state = openai(monkeypatch, embedding_module, [QUOTA])

    with pytest.raises(AIAccountError) as stopped:
        asyncio.run(EmbeddingProvider().embed(["một"]))
    assert str(stopped.value) == QUOTA_MESSAGE
    assert len(state["requests"]) == 1


def test_a_question_waits_at_most_three_short_tries(monkeypatch, real_embed):
    state = openai(monkeypatch, embedding_module, [BUSY])

    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(EmbeddingProvider().embed(["câu hỏi"], interactive=True))
    assert len(state["requests"]) == 3
    assert all(wait <= 5 for wait in state["slept"])


def test_a_document_run_still_waits_out_a_busy_spell(monkeypatch, real_embed):
    state = openai(monkeypatch, embedding_module, [BUSY, BUSY, BUSY, BUSY, vectors()])

    assert asyncio.run(EmbeddingProvider().embed(["đoạn"])) == [[0.1, 0.2]]
    assert len(state["requests"]) == 5


# ---------------------------------------------------------------- Qdrant (VĐ8, 9, 14)

class FakeQdrant:
    def __init__(self, exists=True):
        self.exists = exists
        self.upserts = []
        self.calls = []

    def _need(self):
        if not self.exists:
            raise UnexpectedResponse(404, "Not Found", b"{}", httpx.Headers())

    async def collection_exists(self, name):
        self.calls.append("collection_exists")
        return self.exists

    async def create_collection(self, **kwargs):
        self.calls.append("create_collection")
        self.exists = True

    async def create_payload_index(self, **kwargs):
        self.calls.append("create_payload_index")

    async def upsert(self, collection_name, points):
        self._need()
        self.upserts.append(len(points))

    async def query_points(self, **kwargs):
        self._need()
        self.calls.append("query_points")
        return type("R", (), {"points": []})()

    async def delete(self, **kwargs):
        self._need()


@pytest.fixture
def store(monkeypatch):
    s = QdrantStore()
    s.client = FakeQdrant()

    async def embed(texts, interactive=False):
        return [[0.0, 1.0] for _ in texts]

    async def embed_batched(texts):
        return [[0.0, 1.0] for _ in texts]

    monkeypatch.setattr(s.embedding, "embed", embed)
    monkeypatch.setattr(s.embedding, "embed_batched", embed_batched)
    return s


def test_a_search_does_not_check_the_collection_first(store):
    asyncio.run(store.search("câu hỏi", uuid.uuid4()))

    assert store.client.calls == ["query_points"]


def test_chunks_are_stored_in_batches(store):
    asyncio.run(store.store_chunks(uuid.uuid4(), uuid.uuid4(), "sach.pdf", [f"đoạn {i}" for i in range(450)]))

    assert store.client.upserts == [200, 200, 50]


def test_a_missing_collection_is_created_on_the_way(store):
    store.client.exists = False

    asyncio.run(store.store_chunks(uuid.uuid4(), uuid.uuid4(), "sach.pdf", ["đoạn"]))

    assert "create_collection" in store.client.calls and store.client.upserts == [1]


# ---------------------------------------------------------------- upload size, file cache (VĐ12)

def upload(content: bytes, size=None) -> UploadFile:
    return UploadFile(io.BytesIO(content), size=size, filename="sach.pdf", headers=Headers({"content-type": "application/pdf"}))


def test_an_oversized_upload_is_refused_before_it_is_read(monkeypatch):
    file = upload(b"%PDF", size=60 * 1024 * 1024)

    async def must_not_read(*args):
        raise AssertionError("read the whole file")
    monkeypatch.setattr(file, "read", must_not_read)

    with pytest.raises(HTTPException) as refused:
        asyncio.run(document_service.DocumentService(None).upload_document(uuid.uuid4(), file))
    assert refused.value.status_code == 400


def test_an_upload_without_a_size_reads_at_most_one_byte_past_the_limit(monkeypatch):
    monkeypatch.setattr(document_service, "MAX_FILE_SIZE", 1000)
    file = upload(b"x" * 5000)

    with pytest.raises(HTTPException) as refused:
        asyncio.run(document_service.DocumentService(None).upload_document(uuid.uuid4(), file))
    assert refused.value.status_code == 400
    assert file.file.tell() == 1001


def test_the_file_cache_keeps_at_most_50_mb_and_no_file_over_20_mb():
    cache = Storage()
    cache._remember("big", b"x" * (21 * 1024 * 1024))
    for i in range(4):
        cache._remember(f"f{i}", b"x" * (15 * 1024 * 1024))

    assert "big" not in cache._cache
    assert cache._cache_bytes <= 50 * 1024 * 1024 and "f3" in cache._cache


# ---------------------------------------------------------------- topic detection guard (B1b)

def test_topic_detection_runs_once_while_a_page_is_polled(monkeypatch):
    started = []

    async def detect(document_id, user_id):
        started.append(document_id)

    monkeypatch.setattr(quiz_service, "backfill_document_topics_in_background", detect)
    monkeypatch.setattr(quiz_service, "_topic_started", {})
    monkeypatch.setattr(quiz_service, "_topic_running", set())
    document_id = uuid.uuid4()

    async def poll_three_times():
        for _ in range(3):
            quiz_service.start_topic_backfill(document_id, uuid.uuid4())
            await asyncio.sleep(0)

    asyncio.run(poll_three_times())
    assert started == [document_id]


def test_exam_grading_ocr_and_captions_each_use_their_own_model(monkeypatch):
    state = openai(monkeypatch, vision, [OCR_OK])
    monkeypatch.setattr(settings, "vision_model", "doc-model")
    monkeypatch.setattr(settings, "ocr_model", "ocr-model")
    monkeypatch.setattr(settings, "exam_vision_model", "exam-model")
    asyncio.run(vision.ocr_page(b"png"))
    asyncio.run(vision.exam_json("Đọc bài làm", b"jpeg"))
    asyncio.run(vision.caption_figure(b"png"))
    models = [json.loads(request.content)["model"] for request in state["requests"]]
    assert models == ["ocr-model", "exam-model", "doc-model"]
