"""Document processing: OCR, figures, failures, reruns, deletion mid-run.

Real PDFs made on the fly with PyMuPDF; the AI calls (OCR, captions) and
Qdrant are replaced by fakes that record what they were asked.
"""
import asyncio
import json
import uuid

import pymupdf as fitz
import pytest

from app.ai import vision
from app.ai.errors import AIAccountError, QUOTA_MESSAGE
from app.ai.qdrant_store import qdrant_store
from app.database import Base, SessionLocal, engine
from app.models import Document, DocumentStatus
from app.services import document_service
from app.services.document_service import DocumentService
from app.services.storage import document_key, document_prefix, run_cache_key, storage


# ---------------------------------------------------------------- PDFs

def _picture(size=200, color=(0.2, 0.4, 0.8)) -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=size, height=size)
    page.draw_rect(page.rect, fill=color)
    return page.get_pixmap(dpi=72).tobytes("png")


def scanned_pdf(pages: int) -> bytes:
    """Every page one full-page picture (each a different one), no text layer."""
    doc = fitz.open()
    for n in range(1, pages + 1):
        page_image = fitz.open()
        p = page_image.new_page(width=595, height=842)
        p.insert_text((72, 100 + 20 * n), f"Trang scan so {n} " * 10, fontsize=14)
        png = p.get_pixmap(dpi=50).tobytes("png")
        page = doc.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=png)
    return doc.tobytes()


def slides_with_logo(pages: int) -> bytes:
    """Text slides, the same logo picture on every one."""
    logo = _picture()
    doc = fitz.open()
    for i in range(pages):
        page = doc.new_page(width=842, height=595)
        page.insert_text((72, 100), f"Slide {i} " + "noi dung bai giang " * 15, fontsize=12)
        page.insert_image(fitz.Rect(600, 20, 800, 220), stream=logo)
    return doc.tobytes()


def scanned_with_stamp(pages: int) -> bytes:
    """Scanned pages (one full-page picture each) where the scanner also put a
    short text line (page number / header) in a text layer."""
    doc = fitz.open(stream=scanned_pdf(pages), filetype="pdf")
    for n, page in enumerate(doc, 1):
        page.insert_text((40, 30), f"So GD-DT - trang {n}", fontsize=9)
    return doc.tobytes()


def short_slides(pages: int) -> bytes:
    """Lecture slides: a short title (under 200 characters) and a figure that
    covers a small part of the slide."""
    doc = fitz.open()
    for i in range(pages):
        page = doc.new_page(width=842, height=595)
        page.insert_text((72, 80), f"Chuong {i}: Dinh luat Newton", fontsize=20)
        page.insert_image(fitz.Rect(300, 200, 540, 440), stream=_picture(color=(0.1 * i, 0.5, 0.3)))
    return doc.tobytes()


def merged_copies() -> bytes:
    """The same picture stored twice (two files merged into one)."""
    def one() -> fitz.Document:
        doc = fitz.open()
        page = doc.new_page(width=842, height=595)
        page.insert_text((72, 100), "noi dung " * 40, fontsize=12)
        page.insert_image(fitz.Rect(600, 20, 800, 220), stream=_picture())
        return doc
    first = one()
    first.insert_pdf(one())
    return first.tobytes()


# ---------------------------------------------------------------- fixtures

@pytest.fixture(autouse=True)
def tables():
    Base.metadata.create_all(
        bind=engine, tables=[t for t in Base.metadata.sorted_tables if not t.info.get("explicit_install")],
    )
    with SessionLocal() as db:
        db.query(Document).delete()
        db.commit()


@pytest.fixture
def ai(monkeypatch):
    """Fake OCR / caption / Qdrant. `ai.ocr_reply(page_no)` decides each OCR answer."""
    class AI:
        ocr_pages = []
        captions = 0
        stored = []
        ocr_reply = staticmethod(lambda page_no: f"chữ của trang {page_no}")
        caption_reply = staticmethod(lambda: "mô tả hình")

    rendered = {}

    real_render = document_service.PdfFile.render

    def render(self, page_no, dpi=150):
        png = real_render(self, page_no, dpi=30)  # small and fast
        rendered[png] = page_no
        return png

    async def ocr(png):
        page_no = rendered.get(png)
        AI.ocr_pages.append(page_no)
        await asyncio.sleep(0)
        return AI.ocr_reply(page_no)

    async def caption(image, mime):
        AI.captions += 1
        return AI.caption_reply()

    async def store_chunks(document_id, user_id, document_name, chunks, figures):
        AI.stored.append((list(chunks), list(figures)))
        return len(chunks)

    async def delete_document(document_id, user_id):
        return None

    monkeypatch.setattr(document_service.PdfFile, "render", render)
    monkeypatch.setattr(document_service, "ocr_page", ocr)
    monkeypatch.setattr(document_service, "caption_figure", caption)
    monkeypatch.setattr(qdrant_store, "store_chunks", store_chunks)
    monkeypatch.setattr(qdrant_store, "delete_document", delete_document)
    return AI


def add_document(pdf: bytes):
    user_id, document_id = uuid.uuid4(), uuid.uuid4()
    asyncio.run(storage.put(document_key(user_id, document_id), pdf, "application/pdf"))
    with SessionLocal() as db:
        db.add(Document(
            id=document_id, user_id=user_id, filename="tai-lieu.pdf", file_path=document_key(user_id, document_id),
            file_type="pdf", status=DocumentStatus.UPLOADED,
        ))
        db.commit()
    return document_id, user_id


def process(document_id, user_id):
    asyncio.run(DocumentService(None).process_document(document_id, user_id))
    with SessionLocal() as db:
        return db.query(Document).filter(Document.id == document_id).first()


# ---------------------------------------------------------------- scanned pages (VĐ1)

def test_a_scanned_page_is_read_once_and_not_described_as_a_figure(ai):
    doc = process(*add_document(scanned_pdf(5)))

    assert doc.status == DocumentStatus.READY and doc.error_message is None
    assert sorted(ai.ocr_pages) == [1, 2, 3, 4, 5]
    assert ai.captions == 0
    chunks, figures = ai.stored[0]
    assert all(f is None for f in figures)  # no "[Hình:" line, nothing to look at again


def test_a_figure_line_in_a_scanned_page_points_at_that_page(ai):
    ai.ocr_reply = lambda page_no: (
        f"Nội dung trang {page_no}.\n[Hình: biểu đồ cột doanh thu 2020-2023, tăng dần]" if page_no == 2
        else f"Nội dung trang {page_no}."
    )

    process(*add_document(scanned_pdf(3)))

    chunks, figures = ai.stored[0]
    marked = [(c, f) for c, f in zip(chunks, figures) if f]
    assert [f for _, f in marked] == ["page-002.png"]
    assert "[Hình: biểu đồ cột" in marked[0][0]


def test_pages_stay_in_order_when_read_at_the_same_time(ai, monkeypatch):
    order = []

    real_ocr = document_service.ocr_page

    async def finishes_in_reverse(png):
        text = await real_ocr(png)
        page_no = int(text.rsplit(" ", 1)[1])
        await asyncio.sleep((7 - page_no) * 0.01)  # page 1 answers last
        order.append(page_no)
        return text

    monkeypatch.setattr(document_service, "ocr_page", finishes_in_reverse)

    process(*add_document(scanned_pdf(6)))

    assert order != sorted(order)  # really answered out of order
    text = "\n".join(ai.stored[0][0])
    assert [text.index(f"chữ của trang {n}") for n in range(1, 7)] == sorted(
        text.index(f"chữ của trang {n}") for n in range(1, 7)
    )


# ---------------------------------------------------------------- thin text layers (P1.1)

def test_a_scan_with_a_stamped_text_line_is_still_read(ai):
    doc = process(*add_document(scanned_with_stamp(3)))

    assert sorted(ai.ocr_pages) == [1, 2, 3]
    text = "\n".join(ai.stored[0][0])
    assert all(f"chữ của trang {n}" in text for n in (1, 2, 3))
    assert ai.captions == 0  # the page picture is the page, not a figure
    assert doc.status == DocumentStatus.READY and doc.error_message is None


def test_a_slide_with_a_short_title_is_not_ocrd_its_figure_is_described(ai):
    process(*add_document(short_slides(3)))

    assert ai.ocr_pages == []
    assert ai.captions == 3
    text = "\n".join(ai.stored[0][0])
    assert "Dinh luat Newton" in text


def test_a_stamped_scan_whose_ocr_fails_keeps_its_text_line(ai):
    ai.ocr_reply = lambda page_no: None if page_no == 2 else f"chữ của trang {page_no}"

    doc = process(*add_document(scanned_with_stamp(4)))

    text = "\n".join(ai.stored[0][0])
    assert "So GD-DT - trang 2" in text
    assert doc.error_message.startswith("Không đọc được 1/4 trang scan.")


# ---------------------------------------------------------------- OCR cut at its cap (P1.2)

def test_a_page_cut_at_the_output_cap_is_kept_and_reported(ai):
    ai.ocr_reply = lambda page_no: vision.OcrText(f"chữ của trang {page_no}", truncated=page_no == 2)

    doc = process(*add_document(scanned_pdf(3)))

    assert doc.status == DocumentStatus.READY
    assert "chữ của trang 2" in "\n".join(ai.stored[0][0])
    assert doc.error_message == "1/3 trang scan quá dài, có thể thiếu phần cuối trang."


def test_a_rerun_still_reports_a_cut_page_without_reading_it_again(ai):
    document_id, user_id = add_document(scanned_pdf(3))
    ai.ocr_reply = lambda page_no: vision.OcrText(f"chữ của trang {page_no}", truncated=page_no == 1)
    process(document_id, user_id)

    ai.ocr_pages.clear()
    doc = process(document_id, user_id)

    assert ai.ocr_pages == []
    assert doc.error_message == "1/3 trang scan quá dài, có thể thiếu phần cuối trang."


def test_failed_and_cut_pages_are_both_reported(ai):
    ai.ocr_reply = lambda page_no: (
        None if page_no == 1 else vision.OcrText("chữ", truncated=page_no == 2)
    )

    doc = process(*add_document(scanned_pdf(4)))

    assert doc.error_message == (
        "Không đọc được 1/4 trang scan. Bấm Xử lý lại để thử phần còn thiếu. "
        "1/4 trang scan quá dài, có thể thiếu phần cuối trang."
    )


# ---------------------------------------------------------------- repeated pictures (VĐ2)

def test_a_logo_on_every_slide_is_described_once(ai):
    process(*add_document(slides_with_logo(30)))

    assert ai.captions == 1
    assert ai.ocr_pages == []


def test_the_same_picture_stored_twice_is_described_once(ai):
    process(*add_document(merged_copies()))

    assert ai.captions == 1


# ---------------------------------------------------------------- failures (VĐ6)

def test_a_few_unreadable_pages_leave_the_document_ready_with_a_notice(ai):
    ai.ocr_reply = lambda page_no: None if page_no == 2 else f"chữ của trang {page_no}"

    doc = process(*add_document(scanned_pdf(4)))

    assert doc.status == DocumentStatus.READY
    assert doc.error_message == "Không đọc được 1/4 trang scan. Bấm Xử lý lại để thử phần còn thiếu."


def test_mostly_unreadable_scans_fail_the_document(ai):
    ai.ocr_reply = lambda page_no: None if page_no != 1 else "chữ"

    doc = process(*add_document(scanned_pdf(4)))

    assert doc.status == DocumentStatus.FAILED
    assert "3/4 trang scan" in doc.error_message
    assert ai.stored == []


def test_an_exhausted_ai_quota_fails_the_document_with_that_reason(ai):
    def no_quota(page_no):
        raise AIAccountError(QUOTA_MESSAGE)
    ai.ocr_reply = no_quota

    doc = process(*add_document(scanned_pdf(8)))

    assert doc.status == DocumentStatus.FAILED and doc.error_message == QUOTA_MESSAGE
    assert len(ai.ocr_pages) <= 4  # the run stopped instead of trying every page


def test_an_unexpected_error_shows_a_plain_message(ai, monkeypatch):
    async def broken(**kwargs):
        raise RuntimeError("HTTPStatusError: 500 from https://example")
    monkeypatch.setattr(qdrant_store, "store_chunks", broken)

    doc = process(*add_document(slides_with_logo(2)))

    assert doc.status == DocumentStatus.FAILED
    assert "https://" not in doc.error_message and "Xử lý lại" in doc.error_message


def test_a_broken_pdf_says_so(ai):
    doc = process(*add_document(b"%PDF-1.4 not really a pdf"))

    assert doc.status == DocumentStatus.FAILED
    assert doc.error_message == "File PDF bị hỏng hoặc không đọc được."


# ---------------------------------------------------------------- reruns reuse results (VĐ6.4)

def test_a_rerun_only_asks_the_ai_for_what_is_missing(ai):
    document_id, user_id = add_document(scanned_pdf(4))
    ai.ocr_reply = lambda page_no: None if page_no == 3 else f"chữ của trang {page_no}"
    process(document_id, user_id)

    ai.ocr_pages.clear()
    ai.ocr_reply = lambda page_no: f"chữ của trang {page_no}"
    doc = process(document_id, user_id)

    assert ai.ocr_pages == [3]
    assert doc.status == DocumentStatus.READY and doc.error_message is None


def test_captions_are_reused_by_a_rerun(ai):
    document_id, user_id = add_document(slides_with_logo(3))
    process(document_id, user_id)
    process(document_id, user_id)

    assert ai.captions == 1


def test_a_new_ocr_prompt_reads_the_pages_again(ai, monkeypatch):
    document_id, user_id = add_document(scanned_pdf(2))
    process(document_id, user_id)
    saved = json.loads(asyncio.run(storage.get(run_cache_key(user_id, document_id))))
    assert saved["ocr_version"] == vision.OCR_PROMPT_VERSION and set(saved["ocr"]) == {"1", "2"}

    ai.ocr_pages.clear()
    monkeypatch.setattr(document_service, "OCR_PROMPT_VERSION", vision.OCR_PROMPT_VERSION + 1)
    process(document_id, user_id)

    assert sorted(ai.ocr_pages) == [1, 2]


# ---------------------------------------------------------------- deleted mid-run (VĐ5)

def test_deleting_a_document_mid_run_stops_it_and_leaves_nothing(ai):
    document_id, user_id = add_document(scanned_pdf(12))

    def delete_then_answer(page_no):
        with SessionLocal() as db:
            db.query(Document).filter(Document.id == document_id).delete()
            db.commit()
        return "chữ"
    ai.ocr_reply = delete_then_answer

    process(document_id, user_id)

    assert len(ai.ocr_pages) <= 4  # stopped at the next page, not after all 12
    assert ai.stored == []
    assert not (storage.backend.root / document_prefix(user_id, document_id)).exists()


def test_each_page_and_figure_sends_a_heartbeat(ai, monkeypatch):
    beats = []
    monkeypatch.setattr(DocumentService, "_heartbeat", staticmethod(lambda document_id: beats.append(document_id) or True))

    document_id, user_id = add_document(scanned_pdf(3))
    process(document_id, user_id)

    assert beats == [document_id] * 3


def test_pages_read_before_the_quota_ran_out_are_kept(ai, monkeypatch):
    # One page at a time, so pages 1 and 2 are read before page 3 fails. In
    # parallel a slow machine could see page 3 fail while page 2 was still on
    # its way - that page is rightly dropped (not paid for), and the test was flaky.
    monkeypatch.setattr(document_service.settings, "vision_concurrency", 1)
    document_id, user_id = add_document(scanned_pdf(6))

    def quota_after_two(page_no):
        if page_no > 2:
            raise AIAccountError(QUOTA_MESSAGE)
        return f"chữ của trang {page_no}"
    ai.ocr_reply = quota_after_two
    process(document_id, user_id)

    saved = json.loads(asyncio.run(storage.get(run_cache_key(user_id, document_id))))
    assert set(saved["ocr"]) == {"1", "2"}
