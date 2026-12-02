"""PDF → text with "[Trang N]" page markers, the same way the app does it
(app/ai/document_processor.py), so a chunk can be traced back to its page.

Only the PDF's own text layer is read (no OCR): choose PDFs whose text can be
selected / copied (most digital textbooks).
"""
from pathlib import Path

import pymupdf

MIN_PAGE_CHARS = 50  # an almost empty page (cover, picture) is skipped


def pdf_pages(path: Path) -> list[tuple[int, str]]:
    """[(page number from 1, text)] for the pages that have text."""
    pages = []
    with pymupdf.open(path) as doc:
        for index, page in enumerate(doc):
            text = page.get_text().strip()
            if len(text) >= MIN_PAGE_CHARS:
                pages.append((index + 1, text))
    return pages


def document_text(pages: list[tuple[int, str]]) -> str:
    """All pages in one text, each preceded by its "[Trang N]" marker."""
    return "\n".join(f"[Trang {number}]\n{text}" for number, text in pages)
