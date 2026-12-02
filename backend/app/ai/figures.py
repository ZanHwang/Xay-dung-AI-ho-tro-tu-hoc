"""Shared figure-inspection helper for query-time vision.

Moved out of the RAG orchestrator so the reading workspace (document-scoped
Q&A) can reuse the exact same "look at the top figure-backed hit" flow.
"""
import re
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple
from uuid import UUID

from starlette.concurrency import run_in_threadpool

from app.ai.document_processor import render_page_png
from app.ai.vision import inspect_figure
from app.services.storage import storage, chat_attachment_key, document_key, figure_key

try:
    import pymupdf as fitz  # PyMuPDF
except ImportError:  # pragma: no cover - PyMuPDF is in requirements
    fitz = None

# A scanned page has no separate figure files: its figures are part of the
# page picture. Chunks of such a page that describe a figure carry this
# virtual filename; load_figure renders the page from the PDF on request.
_SCANNED_PAGE = re.compile(r"^page-(\d{1,5})\.png$")

# Only a figure of one of the best few hits is worth an image call: with a
# low score cutoff the 8th hit is often barely related, and the call costs
# several times the answer itself.
TOP_HITS_WITH_FIGURE = 3
# Longest side sent to the vision model. A full scanned page rendered for OCR
# is ~1700 px and costs ~37k tokens on gpt-4o-mini; the model scales big
# images down itself anyway, so text in a figure stays readable at this size.
MAX_FIGURE_SIDE = 1024


def scanned_page_figure(page_no: int) -> str:
    return f"page-{page_no:03d}.png"


async def _document_pdf(user_id: UUID, document_id) -> Optional[bytes]:
    """The original PDF: a subject document's own file, or - for a PDF attached
    in AI Tutor chat (same id as the attachment) - the attachment file."""
    data = await storage.try_get(document_key(user_id, document_id))
    if data is None:
        data = await storage.try_get(chat_attachment_key(user_id, document_id))
    return data


async def load_figure(user_id: UUID, document_id, filename: str) -> Optional[bytes]:
    """A figure's image: a stored figure file, or - for a scanned page's
    virtual figure - the page rendered from the original PDF. None if missing."""
    match = _SCANNED_PAGE.match(filename)
    if not match:
        return await storage.try_get(figure_key(user_id, document_id, filename))
    data = await _document_pdf(user_id, document_id)
    if data is None:
        return None
    return await run_in_threadpool(render_page_png, data, int(match.group(1)))


def shrink_image(data: bytes, max_side: int = MAX_FIGURE_SIDE, mime: str | None = None) -> tuple[bytes, str]:
    """(image, mime) with the longest side at most `max_side` pixels, as PNG.
    Small images, or anything PyMuPDF cannot read, are returned unchanged
    (with `mime` when given, else guessed from the bytes)."""
    same = (data, mime or _mime_of(data))
    if fitz is None:
        return same
    try:
        pix = fitz.Pixmap(data)
        side = max(pix.width, pix.height)
        if side <= max_side:
            return same
        if pix.alpha:
            pix = fitz.Pixmap(pix, 0)  # drop transparency; PNG output stays valid
        with fitz.open() as doc:
            page = doc.new_page(width=pix.width, height=pix.height)
            page.insert_image(page.rect, pixmap=pix)
            scale = max_side / side
            out = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB)
            return out.tobytes("png"), "image/png"
    except Exception:  # noqa: BLE001 - an odd image is still worth sending as is
        return same


def _mime_of(data: bytes) -> str:
    return "image/jpeg" if data.startswith(bytes([0xFF, 0xD8, 0xFF])) else "image/png"


async def top_figure(
    user_id: UUID, search_results: List[Dict[str, Any]],
) -> Optional[Tuple[bytes, str, Dict[str, Any]]]:
    """(image, mime, hit) of the first figure among the TOP_HITS_WITH_FIGURE
    best hits, shrunk to MAX_FIGURE_SIDE; None when there is none."""
    for result in search_results[:TOP_HITS_WITH_FIGURE]:
        if not result.get("figure"):
            continue
        # result["figure"] is just the stored filename (e.g. "000.png"),
        # resolved under the document's figure key prefix (storage.figure_key).
        doc_id = result.get("document_id")
        if not doc_id:
            continue
        image = await load_figure(user_id, doc_id, result["figure"])
        if image is None:
            continue
        image, mime = await run_in_threadpool(shrink_image, image)
        return image, mime, result
    return None


FIGURE_IN_ANSWER_NOTE = (
    "Ảnh kèm theo là một hình trong tài liệu (đoạn có hình: {where}). Chỉ dùng hình khi nó thực sự giúp trả lời "
    "câu hỏi, chỉ nêu số liệu bạn thấy rõ trong hình; nếu hình không liên quan thì bỏ qua, không nhắc tới nó."
)


async def figure_for_answer(
    user_id: UUID, search_results: List[Dict[str, Any]],
    on_status: Optional[Callable[[str], Awaitable[None]]] = None,
) -> Optional[Tuple[Tuple[bytes, str, str], str]]:
    """G 2.3 (settings.rag_figure_in_answer): the top figure as an image for
    the answer call itself, plus the line telling the model how to use it."""
    found = await top_figure(user_id, search_results)
    if found is None:
        return None
    image, mime, hit = found
    if on_status is not None:
        await on_status("Đang xem hình trong tài liệu…")
    where = f"{hit.get('document_name') or 'tài liệu'}"
    page = re.findall(r"\[Trang (\d+)\]", hit.get("content") or "")
    if page:
        where += f", trang {page[-1]}"
    return (image, mime, "auto"), FIGURE_IN_ANSWER_NOTE.format(where=where)


async def inspect_top_figure(
    user_id: UUID,
    message: str,
    search_results: List[Dict[str, Any]],
    on_status: Optional[Callable[[str], Awaitable[None]]] = None,
) -> Optional[str]:
    """Look at the figure of the best figure-backed hit with the vision model.

    No keyword gate on the question: retrieval already decided these chunks
    are relevant, so if one of the best hits carries a figure it is worth
    looking at regardless of wording - an earlier keyword gate both missed
    valid phrasings and false-triggered on de-accented words ("bang" catching
    "bằng", "diem" catching "điểm", "doi" catching "đổi").

    Limits that keep the cost and the answer in check:
      * only the TOP_HITS_WITH_FIGURE best hits are considered (callers pass
        results in relevance order), and only the first figure among them is
        inspected - one image call at most;
      * the image is shrunk to MAX_FIGURE_SIDE before sending;
      * a figure the vision model judges irrelevant gives None, so callers
        never prefix the answer with a stray "PHÂN TÍCH HÌNH" section.
    """
    found = await top_figure(user_id, search_results)
    if found is None:
        return None
    image, mime, result = found
    if on_status is not None:
        await on_status("Đang xem hình trong tài liệu…")
    return await inspect_figure(
        question=message,
        context=result.get("content", "")[:600],
        figure=image,
        mime=mime,
    )
