"""Ways to cut a document into chunks.

- chunk_chars: what the app does today (500 characters, 100 overlapping),
  copied from app/ai/document_processor.py.chunk_text.
- chunk_sentences: whole sentences packed up to a target size (ĐỨC VIẾT).

Every chunk carries "[Trang N]" markers, so pages_of(chunk) tells which pages
it covers: a retrieved chunk is right when it covers the page the question
was written from.
"""
import re

PAGE_MARKER = re.compile(r"\[Trang (\d+)\]")


def pages_of(chunk: str) -> set[int]:
    """The pages a chunk covers (every "[Trang N]" marker inside it)."""
    return {int(n) for n in PAGE_MARKER.findall(chunk)}


def chunk_chars(text: str, size: int = 500, overlap: int = 100) -> list[str]:
    """Cut by character count, `overlap` characters shared by neighbours.
    A chunk that starts in the middle of a page gets that page's marker in
    front (same as the app)."""
    text = text.strip()
    if not text:
        return []
    markers = [(m.start(), m.group()) for m in PAGE_MARKER.finditer(text)]
    chunks, start = [], 0
    while start < len(text):
        end = start + size
        chunk = text[start:end]
        current = next((label for pos, label in reversed(markers) if pos <= start), None)
        if current and not chunk.lstrip().startswith("[Trang "):
            chunk = f"{current}\n{chunk}"
        if chunk.strip():
            chunks.append(chunk)
        if end >= len(text):
            break
        start = end - overlap
    return chunks


_SENTENCE_END = re.compile(r"(?<=[.!?…:;])\s+|\n\s*\n")


def page_sentences(text: str) -> list[tuple[int, str]]:
    """[(page, sentence)] in reading order. A sentence ends at . ! ? … : ;
    followed by a space, or at an empty line. Single line breaks inside a
    sentence (PDF line wrapping) become spaces."""
    items = []
    parts = PAGE_MARKER.split(text)
    # parts = [before first marker, page, text, page, text, ...]
    for number, body in zip(parts[1::2], parts[2::2]):
        for sentence in _SENTENCE_END.split(body):
            sentence = re.sub(r"\s+", " ", sentence).strip()
            if sentence:
                items.append((int(number), sentence))
    return items


def chunk_sentences(items: list[tuple[int, str]], target: int = 1000, overlap: int = 1) -> list[str]:
    """ĐỨC VIẾT. Pack whole sentences into chunks of about `target` characters.

    items: [(page, sentence)] from page_sentences().
    Rules (the tests check each one):
    1. Add sentences in order to the current chunk while its text length
       (sentences joined by one space, markers NOT counted) stays <= target.
       A chunk always has at least one sentence, even one longer than target.
    2. The next chunk starts again with the last `overlap` sentences of the
       previous chunk (overlap=0: no repetition). Stop when the last sentence
       has been placed (never output a chunk made only of repeated sentences).
    3. Chunk text: "[Trang p]" of its first sentence, a newline, then the
       sentences joined by " "; when the page changes before a sentence,
       insert " [Trang q] " before it.
       Example: [(3, "A."), (3, "B."), (4, "C.")] in one chunk →
       "[Trang 3]\\nA. B. [Trang 4] C."
    """
    if not items:
        return []
    if target <= 0:
        raise ValueError("target must be positive")
    if overlap < 0:
        raise ValueError("overlap must be non-negative")

    chunks = []
    start = 0
    while start < len(items):
        end = start
        length = 0
        while end < len(items):
            sentence_length = len(items[end][1])
            candidate = sentence_length if end == start else length + 1 + sentence_length
            if end > start and candidate > target:
                break
            length = candidate
            end += 1
        group = items[start:end]
        first_page = group[0][0]
        parts = [f"[Trang {first_page}]\n", group[0][1]]
        for page, sentence in group[1:]:
            if page != first_page and not parts[-1].endswith(" "):
                parts.append(f" [Trang {page}] ")
            elif page != first_page:
                parts.append(f"[Trang {page}] ")
            else:
                parts.append(" ")
            parts.append(sentence)
        chunks.append("".join(parts))
        if end >= len(items):
            break
        start = max(start + 1, end - overlap)
    return chunks
