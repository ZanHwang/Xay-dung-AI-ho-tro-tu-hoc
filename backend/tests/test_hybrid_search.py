"""Hybrid search (H9): vector + BM25 rankings merged by RRF."""
import asyncio
from uuid import uuid4

import pytest

from app.ai import hybrid, rag
from app.config import settings


def test_bm25_and_rrf_behave_as_in_the_research():
    docs = [hybrid.tokenize(t) for t in ["định luật Newton thứ hai", "quang hợp ở lá cây", "[Trang 3] Newton và lực"]]
    scores = hybrid.BM25(docs).scores(hybrid.tokenize("Newton"))
    assert scores[1] == 0 and scores[0] > 0 and scores[2] > 0
    assert hybrid.tokenize("[Trang 4] Định luật II Newton: F = m.a") == ["định", "luật", "ii", "newton", "f", "m", "a"]
    assert hybrid.rrf_merge([["3", "1"], ["1", "2"]]) == ["1", "3", "2"]


def chunk(cid, text, score=None):
    item = {"id": cid, "document_id": "d", "document_name": "Tài liệu", "page": 1, "content": text, "figure": None}
    return item if score is None else {**item, "score": score}


@pytest.fixture
def store(monkeypatch):
    hybrid.KeywordIndex._cache.clear()
    loads = []
    corpus = [chunk("a", "quang hợp tạo oxi"), chunk("b", "chu trình Calvin cố định CO2"),
              chunk("c", "hô hấp tế bào"), chunk("d", "pha sáng diễn ra ở tilacoit")]

    async def search(query, user_id, document_ids=None, limit=5, score_threshold=None, vector=None):
        return [chunk("a", "quang hợp tạo oxi", 0.7), chunk("c", "hô hấp tế bào", 0.5)][:limit]

    async def keyword_chunks(user_id, document_ids=None):
        loads.append(document_ids)
        return corpus

    monkeypatch.setattr(rag.qdrant_store, "search", search)
    monkeypatch.setattr(rag.qdrant_store, "keyword_chunks", keyword_chunks)
    return loads


def test_an_exact_rare_term_the_vectors_missed_is_found(store, monkeypatch):
    monkeypatch.setattr(settings, "rag_hybrid", True)
    results = asyncio.run(rag.RAGPipeline().search_documents("Calvin là gì", uuid4(), limit=3, score_threshold=0.3))
    ids = [r["id"] for r in results]
    assert "b" in ids and ids.index("a") < ids.index("c")
    added = next(r for r in results if r["id"] == "b")
    assert added["keyword_only"] and added["score"] == 0.3


def test_the_keyword_index_is_built_once_per_user_and_documents(store, monkeypatch):
    monkeypatch.setattr(settings, "rag_hybrid", True)
    user = uuid4()
    for _ in range(3):
        asyncio.run(rag.RAGPipeline().search_documents("oxi", user, limit=3))
    assert len(store) == 1


def test_off_means_the_vector_search_alone(store, monkeypatch):
    monkeypatch.setattr(settings, "rag_hybrid", False)
    results = asyncio.run(rag.RAGPipeline().search_documents("Calvin", uuid4(), limit=3))
    assert [r["id"] for r in results] == ["a", "c"] and store == []


def test_a_broken_keyword_search_falls_back_to_the_vectors(store, monkeypatch):
    monkeypatch.setattr(settings, "rag_hybrid", True)

    async def broken(user_id, document_ids=None):
        raise RuntimeError("qdrant scroll failed")

    monkeypatch.setattr(rag.qdrant_store, "keyword_chunks", broken)
    results = asyncio.run(rag.RAGPipeline().search_documents("Calvin", uuid4(), limit=3))
    assert [r["id"] for r in results] == ["a", "c"]


def test_rerank_is_off_by_default_and_reorders_when_on(store, monkeypatch):
    from app.ai import llm, rerank
    monkeypatch.setattr(settings, "rag_hybrid", True)
    assert settings.rag_rerank is False
    asked = []

    async def generate(prompt, **kwargs):
        asked.append((prompt, kwargs))
        return '{"order": [2, 0]}'

    monkeypatch.setattr(llm.llm_manager, "generate", generate)
    first = asyncio.run(rag.RAGPipeline().search_documents("Calvin", uuid4(), limit=3))
    assert asked == []
    monkeypatch.setattr(settings, "rag_rerank", True)
    hybrid.KeywordIndex._cache.clear()
    second = asyncio.run(rag.RAGPipeline().search_documents("Calvin", uuid4(), limit=3))
    (prompt, kwargs), = asked
    assert "Câu hỏi: Calvin" in prompt and kwargs["model"] == settings.openai_model
    # the model's order first, then the ones it left out in the search order
    assert [r["id"] for r in second] == [first[2]["id"], first[0]["id"], first[1]["id"]]
    assert rerank.parse_order("not json 5 1 1", 3) == [1, 0, 2]


def test_a_failed_rerank_keeps_the_search_order(store, monkeypatch):
    from app.ai import llm
    monkeypatch.setattr(settings, "rag_rerank", True)

    async def down(prompt, **kwargs):
        raise RuntimeError("down")

    monkeypatch.setattr(llm.llm_manager, "generate", down)
    results = asyncio.run(rag.RAGPipeline().search_documents("Calvin", uuid4(), limit=2))
    assert len(results) == 2


def test_common_words_do_not_count_in_the_keyword_search():
    assert hybrid.tokenize("Quang hợp là gì và của ai", drop_common=True) == ["quang", "hợp", "ai"]
