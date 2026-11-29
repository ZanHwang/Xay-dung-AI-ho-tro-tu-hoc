"""OpenAI embeddings client: request shape, batching, retries, errors. No real HTTP."""
import asyncio
import json

import httpx
import pytest

from app.ai import embedding as embedding_module
from app.ai.embedding import EmbeddingProvider
from app.ai.errors import AIAccountError
from app.config import settings

# conftest swaps `embed` for a blocker in every test; keep the real one here.
REAL_EMBED = EmbeddingProvider.embed


def vectors_for(request: httpx.Request) -> dict:
    """One vector per input, listed in reverse: the client must sort by "index"."""
    inputs = json.loads(request.content)["input"]
    return {"data": [{"index": i, "embedding": [float(i), 0.5]} for i in reversed(range(len(inputs)))]}


@pytest.fixture
def server(monkeypatch):
    """Answer the client's requests from a list of (status, body, headers), without waiting."""
    state = {"requests": [], "replies": [], "slept": []}

    def handler(request: httpx.Request) -> httpx.Response:
        state["requests"].append(request)
        replies = state["replies"]
        status, body, headers = replies.pop(0) if len(replies) > 1 else replies[0]
        return httpx.Response(status, json=body(request) if callable(body) else body, headers=headers or {})

    real_client = httpx.AsyncClient

    def client(*args, **kwargs):
        return real_client(*args, transport=httpx.MockTransport(handler), **kwargs)

    async def no_sleep(seconds):
        state["slept"].append(seconds)

    monkeypatch.setattr(EmbeddingProvider, "embed", REAL_EMBED)
    monkeypatch.setattr(embedding_module.httpx, "AsyncClient", client)
    monkeypatch.setattr(embedding_module.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(settings, "openai_api_key", "test-key")
    return state


def test_request_goes_to_openai_with_model_and_dimensions(server):
    server["replies"] = [(200, vectors_for, None)]

    result = asyncio.run(EmbeddingProvider().embed(["một", "hai"]))

    request = server["requests"][0]
    assert str(request.url) == "https://api.openai.com/v1/embeddings"
    assert request.headers["Authorization"] == "Bearer test-key"
    assert json.loads(request.content) == {
        "model": "text-embedding-3-small", "input": ["một", "hai"], "dimensions": settings.embedding_dimension,
    }
    assert result == [[0.0, 0.5], [1.0, 0.5]]  # back in input order


def test_many_texts_are_sent_in_batches_of_100(server):
    server["replies"] = [(200, vectors_for, None)]

    result = asyncio.run(EmbeddingProvider().embed_batched([f"đoạn {i}" for i in range(250)]))

    assert [len(json.loads(r.content)["input"]) for r in server["requests"]] == [100, 100, 50]
    assert len(result) == 250


def test_rate_limit_is_retried_after_the_wait_it_asks_for(server):
    server["replies"] = [(429, {"error": {"message": "Rate limit"}}, {"Retry-After": "3"}), (200, vectors_for, None)]

    result = asyncio.run(EmbeddingProvider().embed(["một"]))

    assert result == [[0.0, 0.5]]
    assert server["slept"] == [3.0]


def test_a_rejected_request_fails_at_once_with_the_reason(server):
    server["replies"] = [(400, {"error": {"message": "Invalid input"}}, None)]

    with pytest.raises(httpx.HTTPStatusError, match="OpenAI embeddings trả 400 Invalid input$"):
        asyncio.run(EmbeddingProvider().embed(["một"]))
    assert len(server["requests"]) == 1


def test_a_bad_key_fails_at_once_in_plain_words(server):
    server["replies"] = [(401, {"error": {"message": "Incorrect API key provided"}}, None)]

    with pytest.raises(AIAccountError, match="không hợp lệ"):
        asyncio.run(EmbeddingProvider().embed(["một"]))
    assert len(server["requests"]) == 1


def test_a_missing_key_is_reported(server, monkeypatch):
    monkeypatch.setattr(settings, "openai_api_key", "")
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        asyncio.run(EmbeddingProvider().embed(["một"]))
    assert server["requests"] == []
