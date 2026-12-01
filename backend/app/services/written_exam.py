"""Extract an explicitly numbered, scored written exam without an AI call."""
import re
import unicodedata
from decimal import Decimal

from pydantic import ValidationError

from app.schemas.exam import Question


NUMBER = r"[0-9]+(?:[.,][0-9]+)?"
QUESTION_LABEL = r"(?:Câu|Bài|Question)"
QUESTION_NUMBER = r"(?:[A-Za-z]+\.)?[0-9]+(?:\.[0-9]+)*(?:[a-z])?"
HEADER = re.compile(
    rf"^[ \t]*{QUESTION_LABEL}[ \t]+({QUESTION_NUMBER})\b[ \t]*[.:)]?[ \t]*(.*?)[ \t]*"
    rf"\(?[ \t]*([+-]?{NUMBER})[ \t]*điểm[ \t]*\)?[ \t]*[:.]?[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)


def question_id(value: str) -> str:
    return '.'.join(str(int(part)) if part.isdecimal() else part for part in value.split('.'))


def parse_numbered_written_exam(pages: list[str]) -> list[Question] | None:
    text = unicodedata.normalize("NFC", "\n".join(pages))
    if not re.search(r"(?:hình\s+thức\s*:\s*tự\s+luận\b|đề(?:\s+thi)?\s+tự\s+luận\b)", text, re.IGNORECASE):
        return None
    # Mixed exams and references to visual material still require the full reader.
    if re.search(
        r"trắc\s+nghiệm|chọn\s+(?:một|đáp\s+án|phương\s+án)\b|"
        r"(?:hình|bảng|đoạn\s+trích)\s+(?:bên|dưới|sau|vẽ)\b", text, re.IGNORECASE,
    ):
        return None
    headers = list(HEADER.finditer(text))
    all_headers = re.findall(rf"^[ \t]*{QUESTION_LABEL}[ \t]+{QUESTION_NUMBER}\b[^\n]*$", text, re.IGNORECASE | re.MULTILINE)
    if not headers or len(headers) > 50 or len(headers) != len(all_headers):
        return None
    if len({question_id(header[1]) for header in headers}) != len(headers):
        return None
    totals = {
        Decimal(value.replace(",", "."))
        for value in re.findall(rf"(?:thang|tổng)[ \t]+điểm[ \t]*(?:[:=][ \t]*)?({NUMBER})(?![\d.,])", text, re.IGNORECASE)
    }
    if len(totals) != 1:
        return None
    preamble = text[:headers[0].start()].strip()
    questions = []
    for index, header in enumerate(headers):
        end = headers[index + 1].start() if index + 1 < len(headers) else len(text)
        body = text[header.end():end].strip()
        if not body:
            return None
        try:
            questions.append(Question(
                id=question_id(header[1]),
                prompt=f"{preamble}\n\n{text[header.start():end].strip()}",
                max_points=Decimal(header[3].replace(",", ".")),
                options={},
            ))
        except ValidationError:
            return None
    if sum((question.max_points for question in questions), Decimal(0)) != next(iter(totals)):
        return None
    return questions
