"""Extract plain text from stored PDFs (given as bytes - files live in shared
storage, see app/services/storage.py) and split it into chunks.

PDFs are read with PyMuPDF (keeps page structure better than pypdf for
formulas); each page's text is tagged `[Trang N]` so answers can cite which
page they came from. Scan-only pages (no text layer) are flagged for OCR in
the service layer. Embedded images large enough to be figures are detected
here too (PdfFile.figures) - the service captions them with the vision model.
"""
import io
import re
import threading
from typing import Any, Dict, List, Optional, Tuple

try:
    # PyMuPDF >= 2.0 renamed the package; `fitz` is now a legacy alias and
    # emits a FutureWarning on import. Prefer the new name, fall back to the
    # alias for older installs. Both expose the same API.
    import pymupdf as fitz  # PyMuPDF - page-accurate text, figures, page render
    _HAS_PYMUPDF = True
except ImportError:  # pragma: no cover - falls back to pypdf below
    try:
        import fitz  # type: ignore[no-redef]
        _HAS_PYMUPDF = True
    except ImportError:
        fitz = None
        _HAS_PYMUPDF = False

from pypdf import PdfReader

CHUNK_SIZE = 500     # characters per chunk
CHUNK_OVERLAP = 100  # overlap so sentences don't get split across chunks

# A page whose text layer yields fewer characters than this is treated as
# scan-only and routed through OCR.
MIN_TEXT_LENGTH = 200
# A thin-text page is taken as a scan (and OCR'd) when one picture covers at
# least this share of it: a scanner that stamps a page number or a header in
# a text layer leaves a few characters, but the page is still one big image.
# A lecture slide with a short title and a figure stays below it - its figure
# is captioned instead (much cheaper than OCR of the whole page).
SCAN_IMAGE_COVERAGE = 0.7
# Minimum pixel area for an embedded image to count as a figure/chart
# (icons, bullets and tiny logos fall below this).
MIN_FIGURE_AREA = 150 * 150
OCR_DPI = 150


def _open(data: bytes):
    return fitz.open(stream=data, filetype="pdf")


def page_texts(data: bytes) -> List[Tuple[int, str, bool]]:
    """Per-page text for a PDF: (page_no, text, needs_ocr).

    needs_ocr is True when the text layer is empty/too thin - the service
    renders the page and transcribes it with the vision model instead.
    Without PyMuPDF this degrades to pypdf with OCR flagged on empty pages.
    """
    pages: List[Tuple[int, str, bool]] = []
    if _HAS_PYMUPDF:
        try:
            doc = _open(data)
        except Exception:
            return pages
        try:
            for i, page in enumerate(doc, 1):
                text = (page.get_text("text") or "").strip()
                pages.append((i, text, len(text) < MIN_TEXT_LENGTH))
        finally:
            doc.close()
        return pages
    # pypdf fallback: OCR flags only when a page has no text at all.
    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception:
        return pages
    for i, page in enumerate(reader.pages, 1):
        text = (page.extract_text() or "").strip()
        pages.append((i, text, len(text) < MIN_TEXT_LENGTH))
    return pages


def pdf_page_count(data: bytes) -> Optional[int]:
    """Number of pages in a PDF (PyMuPDF preferred, pypdf fallback).

    Used to backfill documents.total_pages on demand - the import pipeline
    never wrote it, so "summarize the whole file" had no range to work on.
    """
    if _HAS_PYMUPDF:
        try:
            doc = _open(data)
            try:
                return doc.page_count
            finally:
                doc.close()
        except Exception:
            pass
    try:
        return len(PdfReader(io.BytesIO(data)).pages)
    except Exception:
        return None


def render_page_png(data: bytes, page_no: int, dpi: int = OCR_DPI) -> Optional[bytes]:
    """Render one PDF page to a PNG (for OCR and for the model to see it)."""
    if not _HAS_PYMUPDF:
        return None
    try:
        doc = _open(data)
        try:
            pix = doc[page_no - 1].get_pixmap(dpi=dpi)
            return pix.tobytes("png")
        finally:
            doc.close()
    except Exception:
        return None


class PdfFile:
    """One PDF opened once for a whole processing run.

    Opening the file is the costly part, so the pipeline keeps one PdfFile
    instead of re-opening the bytes for every page and figure. PyMuPDF is not
    safe to use from several threads on one document, and the pipeline calls
    these methods from worker threads (run_in_threadpool) while several AI
    calls are in flight: each method holds the lock.
    Raises ValueError when the bytes are not a readable PDF.
    """

    FIGURE_DPI = 110

    def __init__(self, data: bytes):
        if not _HAS_PYMUPDF:
            raise ValueError("PyMuPDF is not installed")
        try:
            self._doc = _open(data)
        except Exception as exc:
            raise ValueError("not a readable PDF") from exc
        self._lock = threading.Lock()

    def close(self) -> None:
        with self._lock:
            self._doc.close()

    def pages(self) -> List[Tuple[int, str, bool]]:
        """(page_no, text, needs_ocr) per page - same rule as page_texts."""
        with self._lock:
            out = []
            for i, page in enumerate(self._doc, 1):
                text = (page.get_text("text") or "").strip()
                out.append((i, text, len(text) < MIN_TEXT_LENGTH))
            return out

    def image_coverage(self, page_no: int) -> float:
        """Share (0..1) of the page covered by its largest picture."""
        with self._lock:
            try:
                page = self._doc[page_no - 1]
                rect = page.rect
                area = rect.width * rect.height
                if area <= 0:
                    return 0.0
                best = 0.0
                for info in page.get_image_info():
                    box = fitz.Rect(info.get("bbox") or (0, 0, 0, 0)) & rect
                    if not box.is_empty:
                        best = max(best, box.width * box.height / area)
                return min(best, 1.0)
            except Exception:
                return 0.0

    def is_scan(self, page_no: int, text: str) -> bool:
        """A page to OCR: no text layer at all, or a thin one (under
        MIN_TEXT_LENGTH) on a page that is mostly one picture."""
        if not text:
            return True
        return len(text) < MIN_TEXT_LENGTH and self.image_coverage(page_no) >= SCAN_IMAGE_COVERAGE

    def render(self, page_no: int, dpi: int = OCR_DPI) -> Optional[bytes]:
        """One page as a PNG (for OCR)."""
        with self._lock:
            try:
                return self._doc[page_no - 1].get_pixmap(dpi=dpi).tobytes("png")
            except Exception:
                return None

    def figures(self, skip_pages=()) -> List[Dict[str, Any]]:
        """Embedded pictures big enough to be figures, each picture ONCE.

        Returns [{"page", "bbox", "digest"}] in document order. A picture
        repeated across pages (a logo, a slide background) is one entry: by
        its content hash (`digest`), which also catches the same picture
        stored twice under different xrefs (merged PDFs). Pages in
        `skip_pages` are skipped: a scanned page is itself one full-page
        picture, already read by OCR.
        """
        out: List[Dict[str, Any]] = []
        seen = set()
        with self._lock:
            for i, page in enumerate(self._doc, 1):
                if i in skip_pages:
                    continue
                for info in page.get_image_info(hashes=True, xrefs=True):
                    width = info.get("width") or 0
                    height = info.get("height") or 0
                    if not (width and height and width * height >= MIN_FIGURE_AREA):
                        continue
                    digest = info.get("digest")
                    key = digest.hex() if digest else f"xref-{info.get('xref')}-{i}"
                    if key in seen:
                        continue
                    seen.add(key)
                    out.append({"page": i, "bbox": info.get("bbox") or [0, 0, 0, 0], "digest": key})
        return out

    def figure_png(self, info: Dict[str, Any]) -> Optional[bytes]:
        """The figure's region of its page, rendered as a PNG."""
        x0, y0, x1, y1 = (float(v) for v in (info.get("bbox") or [0, 0, 0, 0]))
        if x1 <= x0 or y1 <= y0:
            return None
        with self._lock:
            try:
                page = self._doc[info["page"] - 1]
                return page.get_pixmap(clip=fitz.Rect(x0, y0, x1, y1), dpi=self.FIGURE_DPI).tobytes("png")
            except Exception:
                return None


_PAGE_MARKER = re.compile(r"\[Trang \d+\]")

# 1.4: a line in the first / last REPEAT_ZONE lines of a page that comes back
# on more than half of the pages (a school name, a chapter title, a page
# number) is a running header / footer: it repeats in every chunk and only
# adds noise to the search. Short documents keep everything.
REPEAT_ZONE = 3
REPEAT_MIN_PAGES = 4
REPEAT_MAX_LINE = 120


def _repeat_key(line: str) -> str:
    """The same header line on every page; page numbers ("12", "- 12 -",
    "Trang 12", "page 3/40") count as one line. Other numbers stay as they
    are: "Câu 5:" / "Bài 3" at the top of many pages are content, not a header."""
    text = " ".join(line.split()).casefold()
    if re.fullmatch(r"[\d\W_]+", text):
        return "#"
    return re.sub(r"\b(trang|page|tr\.)\s*\d+(?:\s*/\s*\d+)?", r"\1 #", text)


def _zone(lines: List[str]) -> List[int]:
    """Indexes of the first and last REPEAT_ZONE non-empty lines."""
    filled = [i for i, line in enumerate(lines) if line.strip()]
    return sorted(set(filled[:REPEAT_ZONE] + filled[-REPEAT_ZONE:]))


def strip_repeated_lines(pages: List[Tuple[int, str]]) -> List[Tuple[int, str]]:
    """[(page_no, text)] without the running headers / footers (see REPEAT_ZONE)."""
    split = [(page_no, text.splitlines()) for page_no, text in pages]
    # Only a full page has a header / footer apart from its body: a short page
    # (a slide, a one-line OCR answer) is all body and stays as it is.
    full = [lines for _, lines in split if sum(1 for line in lines if line.strip()) > 2 * REPEAT_ZONE]
    if len(full) < REPEAT_MIN_PAGES:
        return pages
    seen: Dict[str, int] = {}
    for lines in full:
        keys = {_repeat_key(lines[i]) for i in _zone(lines) if len(lines[i].strip()) <= REPEAT_MAX_LINE}
        for key in keys:
            seen[key] = seen.get(key, 0) + 1
    repeated = {key for key, count in seen.items() if count >= 3 and count * 2 > len(full)}
    if not repeated:
        return pages
    out = []
    for page_no, lines in split:
        if sum(1 for line in lines if line.strip()) <= 2 * REPEAT_ZONE:
            out.append((page_no, "\n".join(lines)))
            continue
        drop = {i for i in _zone(lines) if _repeat_key(lines[i]) in repeated and len(lines[i].strip()) <= REPEAT_MAX_LINE}
        out.append((page_no, "\n".join(line for i, line in enumerate(lines) if i not in drop).strip()))
    return out


def chunk_document(text: str) -> List[str]:
    """Chunks the way settings.chunk_mode says (1.1): "chars" (chunk_text) or
    "sentences" (chunk_sentences)."""
    from app.config import settings
    if settings.chunk_mode == "sentences":
        return chunk_sentences(text, settings.chunk_target)
    return chunk_text(text)


# A sentence ends at . ! ? … : ; before a space or a line break, or at an
# empty line. Single line breaks inside a sentence (a list, a formula) stay.
_SENTENCE_END = re.compile(r"(?<=[.!?…:;])[ \t]*\n[ \t]*|(?<=[.!?…:;])[ \t]+|\n[ \t]*\n\s*")
_PAGE_SPLIT = re.compile(r"\[Trang (\d+)\]")


def _sentences(text: str, target: int) -> List[Tuple[int, str]]:
    """[(page, sentence)] in reading order; a "sentence" longer than 1.5 x
    target (a table, OCR text with no full stops) is cut at spaces."""
    items: List[Tuple[int, str]] = []
    parts = _PAGE_SPLIT.split(text)
    pieces = [(None, parts[0])] + list(zip(parts[1::2], parts[2::2]))
    for number, body in pieces:
        page = int(number) if number is not None else 0
        for sentence in _SENTENCE_END.split(body):
            sentence = "\n".join(" ".join(line.split()) for line in sentence.splitlines()).strip()
            while len(sentence) > target * 1.5:
                cut = sentence.rfind(" ", 0, target)
                cut = cut if cut > target // 2 else target
                items.append((page, sentence[:cut].strip()))
                sentence = sentence[cut:].strip()
            if sentence:
                items.append((page, sentence))
    return items


def chunk_sentences(text: str, target: int = 1000, overlap: int = 1) -> List[str]:
    """Whole sentences packed into chunks of about `target` characters, the
    last `overlap` sentences repeated at the start of the next chunk. Each
    chunk starts with the "[Trang N]" of its first sentence; a page change
    inside it is marked " [Trang M] " (same format as research/rag_eval)."""
    items = _sentences(text.strip(), target)
    if not items:
        return []
    chunks: List[str] = []
    start = 0
    while True:
        end = start + 1
        length = len(items[start][1])
        while end < len(items) and length + 1 + len(items[end][1]) <= target:
            length += 1 + len(items[end][1])
            end += 1
        part = items[start:end]
        first_page, first = part[0]
        out = f"[Trang {first_page}]\n{first}" if first_page else first
        for (prev_page, _), (page, sentence) in zip(part, part[1:]):
            out += f" [Trang {page}] {sentence}" if page != prev_page and page else f" {sentence}"
        chunks.append(out)
        if end >= len(items):
            break
        start = max(end - overlap, start + 1)
    return chunks


def chunk_text(text: str) -> List[str]:
    """Split text into overlapping chunks suitable for embedding.

    Chunks are cut by character count, so most start mid-page with no
    "[Trang N]" marker of their own; each such chunk is prefixed with the
    marker of the page it starts on, so every chunk can be cited by page
    (see RAGPipeline._page_of, which reads the last marker in a chunk).
    """
    text = text.strip()
    if not text:
        return []
    markers = [(m.start(), m.group()) for m in _PAGE_MARKER.finditer(text)]
    chunks: List[str] = []
    start = 0
    while start < len(text):
        end = start + CHUNK_SIZE
        chunk = text[start:end]
        current = next((label for pos, label in reversed(markers) if pos <= start), None)
        if current and not chunk.lstrip().startswith("[Trang "):
            chunk = f"{current}\n{chunk}"
        if chunk.strip():
            chunks.append(chunk)
        if end >= len(text):
            break
        start = end - CHUNK_OVERLAP
    return chunks
