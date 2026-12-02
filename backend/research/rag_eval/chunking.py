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
    chunks = []
    start = 0
    while True:
        end = start + 1  # at least one sentence
        length = len(items[start][1])
        while end < len(items) and length + 1 + len(items[end][1]) <= target:
            length += 1 + len(items[end][1])
            end += 1
        part = items[start:end]
        text = f"[Trang {part[0][0]}]\n{part[0][1]}"
        for (prev_page, _), (page, sentence) in zip(part, part[1:]):
            text += f" [Trang {page}] {sentence}" if page != prev_page else f" {sentence}"
        chunks.append(text)
        if end >= len(items):
            break
        start = max(end - overlap, start + 1)
    return chunks


# ---------------------------------------------------------------------------
# G 1.1 / 1.4 (02/12/2026): copies of the app's code (app/ai/document_processor.py
# strip_repeated_lines and chunk_sentences), so the evaluation measures exactly
# what the app would do. Keep them the same as the app's.
# ---------------------------------------------------------------------------

REPEAT_ZONE = 3
REPEAT_MIN_PAGES = 4
REPEAT_MAX_LINE = 120


def _repeat_key(line: str) -> str:
    text = " ".join(line.split()).casefold()
    if re.fullmatch(r"[\d\W_]+", text):
        return "#"
    return re.sub(r"\b(trang|page|tr\.)\s*\d+(?:\s*/\s*\d+)?", r"\1 #", text)


def _zone(lines: list[str]) -> list[int]:
    filled = [i for i, line in enumerate(lines) if line.strip()]
    return sorted(set(filled[:REPEAT_ZONE] + filled[-REPEAT_ZONE:]))


def strip_repeated_lines(pages: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """Running headers / footers (a line in the first / last 3 lines of more
    than half of the full pages) removed."""
    split = [(page_no, text.splitlines()) for page_no, text in pages]
    full = [lines for _, lines in split if sum(1 for line in lines if line.strip()) > 2 * REPEAT_ZONE]
    if len(full) < REPEAT_MIN_PAGES:
        return pages
    seen: dict[str, int] = {}
    for lines in full:
        for key in {_repeat_key(lines[i]) for i in _zone(lines) if len(lines[i].strip()) <= REPEAT_MAX_LINE}:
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


_APP_SENTENCE_END = re.compile(r"(?<=[.!?…:;])[ \t]*\n[ \t]*|(?<=[.!?…:;])[ \t]+|\n[ \t]*\n\s*")


def _app_sentences(text: str, target: int) -> list[tuple[int, str]]:
    items = []
    parts = PAGE_MARKER.split(text)
    pieces = [(None, parts[0])] + list(zip(parts[1::2], parts[2::2]))
    for number, body in pieces:
        page = int(number) if number is not None else 0
        for sentence in _APP_SENTENCE_END.split(body):
            sentence = "\n".join(" ".join(line.split()) for line in sentence.splitlines()).strip()
            while len(sentence) > target * 1.5:
                cut = sentence.rfind(" ", 0, target)
                cut = cut if cut > target // 2 else target
                items.append((page, sentence[:cut].strip()))
                sentence = sentence[cut:].strip()
            if sentence:
                items.append((page, sentence))
    return items


def chunk_like_app(text: str, target: int = 1000, overlap: int = 1) -> list[str]:
    """The app's CHUNK_MODE=sentences chunker."""
    items = _app_sentences(text.strip(), target)
    if not items:
        return []
    chunks = []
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
