"""G (02/12/2026 evening) - documents, search, reading: running headers out
(1.4), sentence chunks (1.1), the shared OCR / caption cache (1.3), follow-up
searches merged by rank (2.1), neighbouring chunks stitched (2.2), the figure
sent with the answer (2.3), a summary reused (3.1), reasoning models (6.1)."""
import asyncio
import uuid
from datetime import datetime, timedelta

import pytest

from app.ai import document_processor as dp
from app.ai.llm import model_params
from app.ai.rag import RAGPipeline
from app.ai.vision import OcrText
from app.config import settings
from app.database import Base, SessionLocal, engine
from app.models import Document, DocumentStatus, ReadingChatMessage, User


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------- 1.4

def _page(n: int, body: str) -> tuple:
    lines = ["TRƯỜNG THPT CHU VĂN AN", "Chương 2: Động học"] + [f"{body} dòng {i}." for i in range(8)] + [f"Trang {n}"]
    return n, "\n".join(lines)


def test_running_headers_and_page_numbers_are_dropped():
    pages = [_page(n, f"nội dung riêng {n}") for n in range(1, 7)]
    out = dict(dp.strip_repeated_lines(pages))
    for n in range(1, 7):
        assert "TRƯỜNG THPT" not in out[n] and "Chương 2" not in out[n] and f"Trang {n}" not in out[n]
        assert f"nội dung riêng {n} dòng 0." in out[n] and f"nội dung riêng {n} dòng 7." in out[n]


def test_a_line_repeated_in_the_body_or_on_few_pages_stays():
    pages = [_page(n, "Ví dụ") for n in range(1, 7)]
    out = dict(dp.strip_repeated_lines(pages))
    # the body lines repeat too ("Ví dụ dòng 3." on every page) but sit in the middle of the page
    assert "Ví dụ dòng 3." in out[1]
    assert dp.strip_repeated_lines(pages[:3]) == pages[:3]  # too few pages to tell


def test_question_numbers_at_the_top_of_pages_are_content():
    pages = [(n, "\n".join([f"Câu {n}:"] + [f"ý {n}.{i} của câu" for i in range(8)])) for n in range(1, 7)]
    assert dp.strip_repeated_lines(pages) == pages


def test_short_pages_are_kept_whole():
    pages = [(n, f"Slide {n}\nĐịnh luật Newton") for n in range(1, 9)]
    assert dp.strip_repeated_lines(pages) == pages


# ---------------------------------------------------------------- 1.1

def test_sentence_chunks_keep_whole_sentences_and_their_pages():
    text = "[Trang 1]\n" + " ".join(f"Câu số {i} nói về vận tốc." for i in range(40)) + "\n\n[Trang 2]\nCâu cuối cùng."
    chunks = dp.chunk_sentences(text, target=200)
    assert all(chunk.startswith("[Trang ") for chunk in chunks)
    for chunk in chunks:
        body = chunk.split("\n", 1)[1]
        assert body.endswith(".")  # never cut inside a sentence
    assert "[Trang 2] Câu cuối cùng." in chunks[-1] or chunks[-1].startswith("[Trang 2]")
    # one sentence of overlap between neighbours
    last_of_first = chunks[0].rsplit(". ", 1)[-1]
    assert last_of_first.rstrip(".") in chunks[1]


def test_a_sentence_far_longer_than_the_target_is_cut_at_spaces():
    text = "[Trang 3]\n" + "chữ " * 600  # no full stop at all (a table, OCR)
    chunks = dp.chunk_sentences(text, target=300)
    assert len(chunks) > 3 and all(len(chunk) < 600 for chunk in chunks)


def test_the_chunk_mode_setting_picks_the_chunker(monkeypatch):
    text = "[Trang 1]\n" + "Một câu. " * 200
    monkeypatch.setattr(settings, "chunk_mode", "chars")
    assert dp.chunk_document(text) == dp.chunk_text(text)
    monkeypatch.setattr(settings, "chunk_mode", "sentences")
    monkeypatch.setattr(settings, "chunk_target", 300)
    assert dp.chunk_document(text) == dp.chunk_sentences(text, 300)


# ---------------------------------------------------------------- 1.3

def test_the_shared_cache_answers_for_the_same_page_only_with_the_same_model(monkeypatch):
    from app.services.document_service import SharedCache

    page = b"png-bytes-of-a-scanned-page"
    assert run(SharedCache.ocr(page)) is None
    run(SharedCache.set_ocr(page, OcrText("chữ của trang", truncated=True)))
    again = run(SharedCache.ocr(page))
    assert again == "chữ của trang" and again.truncated
    assert run(SharedCache.ocr(b"another page")) is None
    monkeypatch.setattr(settings, "ocr_model", "another-model")
    assert run(SharedCache.ocr(page)) is None  # a new model reads again

    run(SharedCache.set_caption("abc123", "mô tả hình"))
    assert run(SharedCache.caption("abc123")) == "mô tả hình"
    monkeypatch.setattr(settings, "caption_detail", "low")
    assert run(SharedCache.caption("abc123")) is None


# ---------------------------------------------------------------- 2.1

def test_a_follow_up_merges_its_two_searches_by_rank(monkeypatch):
    async def search(self, query, user_id, document_ids=None, limit=5, score_threshold=None, vector=None):
        if "\n" in query:
            # the joined search: a keyword-only chunk (score = the cutoff) ranks first
            return [{"id": "kw", "content": "từ hiếm", "score": 0.3}, {"id": "both", "content": "b", "score": 0.5}]
        return [{"id": "both", "content": "b", "score": 0.55}, {"id": "alone", "content": "a", "score": 0.6}]

    monkeypatch.setattr(RAGPipeline, "search_documents", search)
    out = run(RAGPipeline().search_followup("ý 2", uuid.uuid4(), previous="câu trước", limit=3))
    ids = [r["id"] for r in out]
    assert ids[0] == "both"  # found by both searches
    assert ids.index("kw") < ids.index("alone")  # rank 1 beats rank 2, whatever the raw score
    assert out[0]["score"] == 0.55  # the better copy is kept


# ---------------------------------------------------------------- 2.2

def _hit(index, content, doc="d1", figure=None):
    return {"id": f"{doc}-{index}", "document_id": doc, "document_name": f"{doc}.pdf", "page": index,
            "content": content, "figure": figure, "score": 0.5}


def test_neighbouring_chunks_become_one_passage_without_the_overlap():
    first = "[Trang 4]\nĐịnh luật I Newton: một vật đứng yên sẽ đứng yên mãi nếu không có lực tác dụng."
    second = "[Trang 4]\nđứng yên mãi nếu không có lực tác dụng. Định luật II: F = ma."
    results = [_hit(8, second), _hit(30, "[Trang 9]\nchỗ khác"), _hit(7, first),
               _hit(9, "[Trang 5]\n[Mô tả hình 1]\nđồ thị", figure="000.png")]
    passages = RAGPipeline().stitch(results)
    assert len(passages) == 3
    joined = passages[0]["content"]
    assert joined.count("đứng yên mãi nếu không có lực tác dụng.") == 1
    assert joined.index("Định luật I") < joined.index("Định luật II")
    assert joined.count("[Trang 4]") == 1
    assert passages[1]["content"] == "[Trang 9]\nchỗ khác"  # order of the best chunk kept
    assert "đồ thị" in passages[2]["content"]  # a figure chunk stays on its own
    context = RAGPipeline().build_context("q", results)
    assert context.count("[Tài liệu ") == 3 and "Trang: 4" in context


def test_chunks_of_different_documents_are_never_joined():
    passages = RAGPipeline().stitch([_hit(1, "[Trang 1]\nA", doc="a"), _hit(2, "[Trang 1]\nB", doc="b")])
    assert len(passages) == 2


# ---------------------------------------------------------------- 2.3

def test_with_the_flag_the_figure_goes_into_the_answer_call(monkeypatch):
    from app.ai import figures, orchestrator

    async def search_followup(self, **kwargs):
        return [_hit(3, "[Trang 2]\n[Mô tả hình 1]\nbiểu đồ vận tốc", figure="000.png")]

    async def load_figure(user_id, document_id, filename):
        return b"\x89PNG-fake"

    async def inspect(*args, **kwargs):
        raise AssertionError("no separate inspect call with the flag on")

    monkeypatch.setattr(RAGPipeline, "search_followup", search_followup)
    monkeypatch.setattr(figures, "load_figure", load_figure)
    monkeypatch.setattr(figures, "shrink_image", lambda image: (image, "image/png"))
    monkeypatch.setattr(orchestrator, "inspect_top_figure", inspect)
    monkeypatch.setattr(settings, "rag_figure_in_answer", True)
    prepared = run(orchestrator.AIOrchestrator().prepare(uuid.uuid4(), "đồ thị nói gì?", mode="rag",
                                                         document_ids=[uuid.uuid4()]))
    assert prepared.images == [(b"\x89PNG-fake", "image/png", "auto")]
    assert "Ảnh kèm theo là một hình trong tài liệu" in prepared.prompt and "trang 2" in prepared.prompt


def test_an_image_with_a_detail_is_sent_at_that_detail():
    from app.ai.llm import _user_content

    parts = _user_content("hỏi", [(b"a", "image/png"), (b"b", "image/png", "auto")])
    assert [p["image_url"]["detail"] for p in parts[1:]] == ["low", "auto"]


# ---------------------------------------------------------------- 3.1

@pytest.fixture
def reading_world():
    Base.metadata.create_all(
        bind=engine, tables=[t for t in Base.metadata.sorted_tables if not t.info.get("explicit_install")],
    )
    with SessionLocal() as db:
        user = User(email=f"{uuid.uuid4()}@example.com", hashed_password="x", full_name="Người học")
        db.add(user)
        db.flush()
        doc = Document(user_id=user.id, filename="sach.pdf", file_path="documents/x.pdf", file_type="pdf",
                       status=DocumentStatus.READY, total_pages=30)
        db.add(doc)
        db.commit()
        yield db, user, doc


def test_a_summary_of_the_same_range_is_reused_until_asked_again(reading_world):
    from app.services.reading_service import ReadingService

    db, user, doc = reading_world
    service = ReadingService(db)
    assert service.cached_summary(doc, user.id, (1, 10), "tóm tắt trang 1-10") is None
    service.save_summary(doc.id, user, (1, 10), "Bản tóm tắt cũ", "tóm tắt trang 1-10")
    db.refresh(doc)
    assert service.cached_summary(doc, user.id, (1, 10), "tóm tắt trang 1 đến 10") == "Bản tóm tắt cũ"
    assert service.cached_summary(doc, user.id, (1, 12), "tóm tắt trang 1-12") is None
    assert service.cached_summary(doc, user.id, (1, 10), "Tóm tắt lại trang 1-10") is None
    # the document processed again since: a new summary
    doc.updated_at = datetime.utcnow() + timedelta(seconds=5)
    db.commit()
    assert service.cached_summary(doc, user.id, (1, 10), "tóm tắt trang 1-10") is None


def test_a_reused_summary_is_not_added_to_the_notes_twice(reading_world):
    from app.models import ReadingAnnotation
    from app.services.reading_service import ReadingService

    db, user, doc = reading_world
    service = ReadingService(db)
    service.save_summary(doc.id, user, (1, 10), "Bản tóm tắt", "tóm tắt")
    service.save_summary(doc.id, user, (1, 10), "Bản tóm tắt", "tóm tắt", reused=True)
    assert db.query(ReadingAnnotation).filter(ReadingAnnotation.document_id == doc.id).count() == 1
    assert db.query(ReadingChatMessage).filter(ReadingChatMessage.document_id == doc.id).count() == 4


# ---------------------------------------------------------------- 6.1

def test_reasoning_models_get_their_own_fields(monkeypatch):
    monkeypatch.setattr(settings, "reasoning_effort", "low")
    assert model_params("gpt-4o", 1000, 0.0) == {"temperature": 0.0, "max_tokens": 1000}
    params = model_params("gpt-5-mini", 1000, 0.0)
    assert "temperature" not in params and "max_tokens" not in params
    assert params["max_completion_tokens"] > 1000 and params["reasoning_effort"] == "low"
