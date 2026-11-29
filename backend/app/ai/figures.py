"""Shared figure-inspection helper for query-time vision.

Moved out of the RAG orchestrator so the reading workspace (document-scoped
Q&A) can reuse the exact same "look at the top figure-backed hit" flow.
"""
import re
from typing import Any, Dict, List, Optional
from uuid import UUID

from starlette.concurrency import run_in_threadpool

from app.ai.document_processor import render_page_png
from app.ai.vision import inspect_figure
from app.services.storage import storage, document_key, figure_key

# A scanned page has no separate figure files: its figures are part of the
# page picture. Chunks of such a page that describe a figure carry this
# virtual filename; load_figure renders the page from the PDF on request.
_SCANNED_PAGE = re.compile(r"^page-(\d{1,5})\.png$")


def scanned_page_figure(page_no: int) -> str:
    return f"page-{page_no:03d}.png"


async def load_figure(user_id: UUID, document_id, filename: str) -> Optional[bytes]:
    """A figure's image: a stored figure file, or - for a scanned page's
    virtual figure - the page rendered from the original PDF. None if missing."""
    match = _SCANNED_PAGE.match(filename)
    if not match:
        return await storage.try_get(figure_key(user_id, document_id, filename))
    data = await storage.try_get(document_key(user_id, document_id))
    if data is None:
        return None
    return await run_in_threadpool(render_page_png, data, int(match.group(1)))


async def inspect_top_figure(
    user_id: UUID,
    message: str,
    search_results: List[Dict[str, Any]],
) -> Optional[str]:
    """Look at the top figure-backed hit with the vision model.

    No keyword gate on the question: RAG retrieval already decided these
    chunks are relevant to the question, so if the best-matching one carries
    a figure, that figure is worth looking at regardless of exact wording -
    an earlier keyword-based gate here both missed valid cases (any phrasing
    that didn't use the listed words) and false-triggered on common unrelated
    words (de-accented substring matches like "bang" catching "bằng" (equals),
    "diem" catching "điểm" (score/point), "doi" catching "đổi" (change)).

    Guardrail that keeps the caller's answer from being polluted with an
    irrelevant figure section:
      * Only the FIRST figure-backed result is inspected (one image call
        keeps query cost bounded) - callers already retrieve in relevance
        order, so this is the best-matching figure available.
      * If the vision model judges the figure irrelevant (replies with the
        marker), the analysis is dropped to None - so callers never prefix
        the answer with a stray "PHÂN TÍCH HÌNH" section.
    """
    for result in search_results:
        if not result.get("figure"):
            continue
        # result["figure"] is just the stored filename (e.g. "000.png"),
        # resolved under the document's figure key prefix (storage.figure_key).
        doc_id = result.get("document_id")
        if not doc_id:
            continue
        filename = result["figure"]
        image = await load_figure(user_id, doc_id, filename)
        if image is None:
            continue
        mime = "image/jpeg" if filename.lower().endswith((".jpg", ".jpeg")) else "image/png"
        return await inspect_figure(
            question=message,
            context=result.get("content", "")[:600],
            figure=image,
            mime=mime,
        )
    return None
