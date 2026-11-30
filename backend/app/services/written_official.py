"""Read matching, explicitly scored written rubrics without inventing weights."""
import re
import unicodedata
from decimal import Decimal

from pydantic import ValidationError

from app.schemas.exam import Criterion, GradingKey, Question
from app.services.written_exam import HEADER, NUMBER, QUESTION_LABEL, QUESTION_NUMBER, question_id


PART = re.compile(r"(?<!\S)([a-l])\)[ \t]+")
PRINTED_POINTS = re.compile(rf"\(([+-]?{NUMBER})\s+điểm\)", re.IGNORECASE)


class OfficialRubricConflict(ValueError):
    pass


def check_awards(text: str, maximum: Decimal, label: str) -> bool:
    awards = list(re.finditer(rf"(?<![\w.,])([+-]?{NUMBER})\s+điểm", text, re.IGNORECASE))
    values = [Decimal(match[1].replace(',', '.')) for match in awards]
    if any(value < 0 or value > maximum for value in values):
        raise OfficialRubricConflict(f"Barem {label} có mức điểm không phù hợp với điểm tối đa {maximum}.")
    if not values:
        return True
    # Unit prices need their quantities and printed subtotals; preserve those
    # instructions. A total alone must never disable validation of flat awards.
    if re.search(r"\bmỗi\b|điểm\s*/", text, re.IGNORECASE):
        return True
    components, totals = [], []
    for award, value in zip(awards, values):
        prefix = text[max(0, award.start() - 40):award.start()]
        is_total = re.search(r"(?:\btổng(?:\s+cộng)?|tối\s+đa)(?:\s+điểm)?\s*[:=]?\s*$", prefix, re.IGNORECASE)
        (totals if is_total else components).append(value)
    if components and sum(components) != maximum:
        if re.search(r"\b(?:hoặc|hay)\b|ví\s+dụ|chẳng\s+hạn", text, re.IGNORECASE):
            return False  # Alternative awards need the full reader, not arithmetic summation.
        raise OfficialRubricConflict(
            f"Tổng điểm các ý trong barem {label} là {sum(components)}, khác điểm tối đa {maximum}. Hãy kiểm tra lại barem."
        )
    if len(totals) == 1 and totals[0] != maximum:
        raise OfficialRubricConflict(f"Barem {label} ghi tổng {totals[0]}, khác điểm tối đa {maximum}.")
    if len(totals) > 1:
        return False  # Nested subtotals need the full reader.
    return True


def parts(text: str) -> dict[str, str] | None:
    matches = list(PART.finditer(text))
    labels = [match[1] for match in matches]
    if labels != [chr(ord('a') + i) for i in range(len(labels))]:
        return None
    return {
        match[1]: text[match.end():matches[i + 1].start() if i + 1 < len(matches) else len(text)].strip()
        for i, match in enumerate(matches)
    }


def parse_written_official(pages: list[str], questions: list[Question]) -> dict[str, GradingKey] | None:
    """Group source criteria by printed subquestion weights, never rescale them.

    Unrecognized layouts, duplicate IDs, missing sections, conflicting totals and
    mixed exams stay with the full reader. Each label retains the official text,
    including per-unit awards and examples, for the subsequent grading step.
    """
    if not questions or any(question.options for question in questions):
        return None
    text = unicodedata.normalize("NFC", "\n".join(pages))
    exam_codes = {
        code.casefold() for question in questions
        for code in re.findall(r"mã\s+đề\s*[:：]?\s*([\w.-]+)", question.prompt, re.IGNORECASE)
    }
    official_codes = {code.casefold() for code in re.findall(r"mã\s+đề\s*[:：]?\s*([\w.-]+)", text, re.IGNORECASE)}
    if exam_codes != official_codes or len(exam_codes) > 1:
        return None
    headers = list(HEADER.finditer(text))
    all_headers = re.findall(rf"^[ \t]*{QUESTION_LABEL}[ \t]+{QUESTION_NUMBER}\b[^\n]*$", text, re.IGNORECASE | re.MULTILINE)
    ids = [question_id(header[1]) for header in headers]
    if not headers or len(headers) != len(all_headers) or len(set(ids)) != len(ids):
        return None
    if set(ids) != {question.id for question in questions}:
        return None
    by_id = {question.id: question for question in questions}
    preamble = text[:headers[0].start()].strip()
    keys = {}
    for i, header in enumerate(headers):
        question = by_id[question_id(header[1])]
        if Decimal(header[3].replace(',', '.')) != question.max_points:
            return None
        end = headers[i + 1].start() if i + 1 < len(headers) else len(text)
        body = text[header.end():end].strip()
        prompt = unicodedata.normalize("NFC", question.prompt)
        prompt_headers = list(HEADER.finditer(prompt))
        if not body or len(prompt_headers) != 1 or question_id(prompt_headers[0][1]) != question.id:
            return None
        prompt_parts = parts(prompt[prompt_headers[0].end():])
        source_parts = parts(body)
        if prompt_parts is None or source_parts is None or prompt_parts.keys() != source_parts.keys():
            return None
        criteria = []
        try:
            if prompt_parts:
                for label, content in prompt_parts.items():
                    printed = PRINTED_POINTS.findall(content)
                    if len(printed) != 1 or not source_parts[label]:
                        return None
                    maximum = Decimal(printed[0].replace(',', '.'))
                    if not check_awards(source_parts[label], maximum, f"câu {question.id}, ý {label}"):
                        return None
                    criteria.append(Criterion(label=f"Ý {label}) {source_parts[label]}", max_points=maximum))
            else:
                if not check_awards(body, question.max_points, f"câu {question.id}"):
                    return None
                criteria.append(Criterion(label=body, max_points=question.max_points))
            key = GradingKey(id=question.id, rubric=criteria, solution=f"{preamble}\n\n{text[header.start():end].strip()}".strip())
            key.validate_for(question)
        except OfficialRubricConflict:
            raise
        except (ValidationError, ValueError):
            return None
        keys[question.id] = key
    return keys
