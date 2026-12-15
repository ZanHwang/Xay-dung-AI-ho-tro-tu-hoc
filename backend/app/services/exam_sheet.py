"""One look per photo (plan V, 15/12/2026): the printed questions, their
options, the circled answers and the handwriting are read together, question
by question, instead of once for the paper and once for the marks. Measured on
bo-6 (35 circled answers): the two separate gpt-4o readings found 12-13 marks,
one look by gpt-6.2-sol all 35 (18 and 34 + one question cut by a page break).

A cheaper model reads the same photo again; where the two differ, or the
reader itself was unsure, the question is marked as a doubt and the learner
has to look at it before anything is graded.

This module holds the prompt and everything done without an AI call:
numbering, joining a question cut by a page break, comparing the two readings,
and writing them out as the page readings the rest of the grading works from.
"""
import re
import unicodedata
from dataclasses import dataclass, field

from pydantic import BaseModel, Field, field_validator

from app.schemas.exam import ObservedChoice, PageReading, ReadingDoubt
from app.services.written_exam import QUESTION_NUMBER, question_id

LETTERS = "ABCDEFGHIJKL"
EMPTY_PAGE = "[trang trống]"
SHARED = "[Chung]"  # printed text that belongs to no single question
MAX_TEXT = 18000

SHEET_PROMPT = """Ảnh là một trang trong bài học sinh nộp. Trang có thể chỉ có đề in, chỉ có bài làm viết tay, hoặc có cả hai
(làm ngay trên đề). Với từng câu thấy trên trang, theo đúng thứ tự trên giấy, ghi:
- number: số câu đúng như in trên giấy, không kèm chữ "Câu"/"Bài" (ví dụ "18", "1.11"); "" nếu câu không có số.
- section: mã phần in trên trang mà câu thuộc về (ví dụ "I", "II"); "" nếu trang không in mã phần.
- continued: true nếu đây là phần nối tiếp của câu bắt đầu ở trang trước (đầu trang, không có số câu riêng).
- before: nguyên văn chữ in đứng ngay trước câu mà không thuộc riêng câu đó (tiêu đề đề thi, tiêu đề phần, hướng dẫn, thang điểm, đoạn dẫn chung); "" nếu không có.
- prompt: nguyên văn đề của câu (đề in hoặc đề chép tay), gồm cả số điểm in cạnh số câu và các ý a), b), c) của câu tự luận; "" nếu trang không có đề của câu.
- options: nguyên văn từng phương án lựa chọn A, B, C, D, đúng chữ cái trên giấy; {} nếu không có.
- statements: chỉ dùng khi câu yêu cầu chọn Đúng hay Sai cho từng ý: nguyên văn từng ý a, b, c, d; {} nếu không phải.
- true_false: học sinh trả lời từng ý đó là "Đ" hay "S" (chữ Đ/S viết ở lề, dấu tích, ô được chọn); bỏ qua ý không trả lời.
- figure: mô tả hình/đồ thị/bảng cần để làm câu đó: loại hình, mọi nhãn và số liệu; "" nếu không có.
- circled: mọi chữ cái có vòng khoanh/tô bằng bút, hoặc được viết riêng để trả lời. crossed: chữ cái được khoanh nhưng bị gạch bỏ. final: chữ cái học sinh chọn cuối cùng; [] nếu không chọn.
- written: nguyên văn lời giải/đáp số học sinh viết tay cho câu đó, giữ từng dòng, cả chỗ sai; "" nếu không có. Nháp, ghi chú nhỏ cạnh chữ in thì bỏ qua.
- cut: true nếu câu bị mép ảnh cắt mất một phần.
- unsure: những chữ/số/dấu chọn không chắc, nói ngắn gọn; "" nếu chắc.
Chép đúng như giấy: không giải, không sửa đề, không sửa bài làm, không đảo phương án, không đoán theo kiến thức.
Đọc kỹ từng chữ số, dấu phẩy thập phân, dấu âm, chỉ số và đơn vị. Dấu chấm và lời phê mực đỏ của người chấm thì bỏ qua.
Công thức viết LaTeX trong $...$ (chữ tiếng Việt trong công thức đặt trong \\text{...}).
Trả JSON {"questions":[{"number":"","section":"","continued":false,"before":"","prompt":"","options":{},"statements":{},
"true_false":{},"figure":"","circled":[],"crossed":[],"final":[],"written":"","cut":false,"unsure":""}]}"""


class SheetQuestion(BaseModel):
    """One question as seen on one photo."""
    number: str = ""
    section: str = ""
    continued: bool = False
    before: str = ""
    prompt: str = ""
    options: dict[str, str] = Field(default_factory=dict)
    statements: dict[str, str] = Field(default_factory=dict)
    true_false: dict[str, str] = Field(default_factory=dict)
    figure: str = ""
    circled: list[str] = Field(default_factory=list)
    crossed: list[str] = Field(default_factory=list)
    final: list[str] = Field(default_factory=list)
    written: str = ""
    cut: bool = False
    unsure: str = ""

    @field_validator("number", "section", "before", "prompt", "figure", "written", "unsure", mode="before")
    @classmethod
    def as_text(cls, value):
        return "" if value is None else str(value).strip()

    @field_validator("continued", "cut", mode="before")
    @classmethod
    def as_flag(cls, value):
        return bool(value)

    @field_validator("options", mode="before")
    @classmethod
    def printed_options(cls, value):
        cleaned = {str(k).strip(" .)").upper(): str(v).strip() for k, v in (value or {}).items() if v is not None}
        return {letter: text for letter, text in cleaned.items() if len(letter) == 1 and letter in LETTERS and text}

    @field_validator("statements", mode="before")
    @classmethod
    def printed_statements(cls, value):
        cleaned = {str(k).strip(" .)").lower(): str(v).strip() for k, v in (value or {}).items() if v}
        return {letter: text for letter, text in cleaned.items() if re.fullmatch(r"[a-h]", letter)}

    @field_validator("true_false", mode="before")
    @classmethod
    def true_or_false(cls, value):
        out = {}
        for letter, mark in (value or {}).items():
            mark = str(mark or "").strip().upper()[:1]
            if mark in ("Đ", "D", "T", "S", "F"):
                out[str(letter).strip(" .)").lower()] = "A" if mark in ("Đ", "D", "T") else "B"
        return out

    @field_validator("circled", "crossed", "final", mode="before")
    @classmethod
    def option_letters(cls, value):
        letters = [str(item).strip(" .)").upper() for item in ([value] if isinstance(value, str) else value or [])]
        return sorted({letter for letter in letters if len(letter) == 1 and letter in LETTERS})

    @property
    def worked(self) -> bool:
        return bool(self.final or self.circled or self.true_false or self.written)


class SheetReading(BaseModel):
    questions: list[SheetQuestion] = Field(default_factory=list, max_length=80)


@dataclass
class Sheet:
    """One photo: the readings wanted from it ("paper" = exam and answer) and
    what the two models saw on it."""
    kind: str  # "paper" | "exam" | "answer"
    file: str
    page: int
    first: SheetReading
    second: SheetReading | None = None
    ids: list[str] = field(default_factory=list)


def split_number(question: SheetQuestion) -> tuple[str, str]:
    """(section, number) as printed: "Câu I.7:" -> ("I", "7")."""
    text = re.sub(r"(?i)^(?:câu|bài|question)\s*", "", question.number).strip(" .:)")
    section = re.sub(r"(?i)^phần\s*", "", question.section).strip(" .:)").upper()
    match = re.fullmatch(r"([IVX]+)\.(.+)", text)
    if match:
        section, text = match[1], match[2]
    if not re.fullmatch(QUESTION_NUMBER, text):
        return section[:8], ""
    return (section if re.fullmatch(r"[A-Z]{1,5}", section) else ""), question_id(text)


def number_sheets(sheets: list[Sheet]) -> None:
    """Give every question its id: the printed number, with its section in
    front only when the paper starts numbering again in another section. A
    piece continued from the page before takes that question's id."""
    found: list[list[tuple[str, str]]] = []
    last: dict[str, tuple[str, str]] = {}
    for sheet in sheets:
        row = []
        section, previous = last.get(sheet.kind, ("", ""))
        for index, question in enumerate(sheet.first.questions):
            own_section, number = split_number(question)
            if index == 0 and question.continued and not number and previous:
                number = previous
            elif number:
                section = own_section or section
                previous = number
            row.append((section, number))
        last[sheet.kind] = (section, previous)
        found.append(row)
    sections: dict[str, set[str]] = {}
    for sheet, row in zip(sheets, found):
        if sheet.kind != "answer" or not any(item.kind != "answer" for item in sheets):
            for section, number in row:
                if number:
                    sections.setdefault(number, set()).add(section)
    again = any(len({s for s in names if s}) > 1 for names in sections.values())
    for sheet, row in zip(sheets, found):
        sheet.ids = [f"{section}.{number}" if again and section and number else number for section, number in row]


def plain(text: str) -> str:
    """Letters, digits and signs only: two ways of writing the same formula
    ($\\mathrm{H_2O}$ / H₂O) compare equal."""
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"\\[a-z]+", "", text).translate(str.maketrans("−–—", "---"))
    return "".join(c for c in text if (c.isalnum() and not "Ͱ" <= c <= "Ͽ") or c in "+-=<>")


def numbers(text: str) -> set[str]:
    text = re.sub(r"(\\[dt]?frac)(\d)(\d)", r"\1{\2}{\3}", text).replace("{,}", ",")
    text = unicodedata.normalize("NFKC", text)
    return {value.replace(",", ".") for value in re.findall(r"\d+(?:[.,]\d+)?", text)}


def letters_text(letters: list[str]) -> str:
    return ", ".join(letters) if letters else "không chọn"


def differences(first: SheetQuestion, second: SheetQuestion) -> tuple[list[str], list[str]]:
    """What two readings of the same question do not agree on: (in the
    printed question, in the learner's work)."""
    printed, work = [], []
    asked = set(first.options or second.options)  # a letter beside "I, II, III" statements is no circle
    if set(first.final) != set(second.final) and (first.final or set(second.final) & asked):
        work.append(f"lượt đọc thứ hai thấy {letters_text(second.final)}, không phải {letters_text(first.final)}")
    if first.statements and first.true_false != second.true_false:
        work.append("hai lượt đọc dấu Đúng/Sai khác nhau")
    choice = first.options or first.statements  # working beside a circled question is not graded
    if not choice and numbers(first.written) != numbers(second.written):
        work.append("hai lượt đọc các con số viết tay khác nhau")
    wrong = [letter for letter, text in first.options.items()
             if letter in second.options and plain(text) != plain(second.options[letter])]
    if wrong:
        printed.append(f"hai lượt đọc phương án {', '.join(wrong)} khác nhau")
    if first.prompt and second.prompt and numbers(first.prompt) != numbers(second.prompt):
        printed.append("hai lượt đọc các con số trong đề khác nhau")
    return printed, work


def own_doubts(question: SheetQuestion, page_break: bool) -> list[str]:
    out = []
    if question.crossed:
        out.append(f"có vòng khoanh bị gạch ở {', '.join(question.crossed)}; AI hiểu là chọn {letters_text(question.final)}")
    elif len(question.final) > 1:
        out.append(f"thấy khoanh nhiều phương án: {', '.join(question.final)}")
    if question.unsure and (question.worked or not page_break):  # "the rest is not on this page" is no doubt
        out.append(f"AI chưa chắc: {question.unsure.rstrip('.')}")
    return out


def sheet_readings(sheets: list[Sheet], ocr_version: int) -> list[PageReading]:
    """The page readings of all photos, in order. The exam reading holds the
    printed questions; the answer reading the learner's handwriting, and one
    row per choice question with what is circled (none = left blank)."""
    number_sheets(sheets)
    by_kind: dict[str, list[Sheet]] = {}
    for sheet in sheets:
        by_kind.setdefault(sheet.kind, []).append(sheet)
    continued = {  # (kind, id) continued on a later page: not a question cut by the photo's edge
        (sheet.kind, sheet.ids[0]) for sheet in sheets
        if sheet.ids and sheet.ids[0] and sheet.first.questions[0].continued
    }
    # all the pieces of a question, to know what it asks for and whether it was answered
    whole: dict[tuple[str, str], list[SheetQuestion]] = {}
    for sheet in sheets:
        for qid, question in zip(sheet.ids, sheet.first.questions):
            if qid:
                whole.setdefault((sheet.kind, qid), []).append(question)

    out = []
    shown_rows: set[tuple[str, str]] = set()
    for sheet in sheets:
        exam_lines, answer_lines, choices, skipped = [], [], [], []
        exam_doubts: dict[str, list[str]] = {}
        answer_doubts: dict[str, list[str]] = {}
        seen_again = {}
        if sheet.second is not None:
            for question in sheet.second.questions:
                seen_again.setdefault("+" if question.continued else split_number(question)[1], question)
        for index, (qid, question) in enumerate(zip(sheet.ids, sheet.first.questions)):
            pieces = whole.get((sheet.kind, qid), [question])
            joined = index == 0 and question.continued and len(pieces) > 1
            if (
                question.cut and not joined and (sheet.kind, qid) not in continued
                and not any(piece.worked for piece in pieces) and sheet.kind != "answer"
            ):
                # the photo's edge cuts it and nothing was answered: not part of this work
                if not any(not piece.cut for piece in pieces):
                    skipped.append(qid)
                continue
            head = f"Câu {qid}{' (tiếp)' if joined else ''}" if qid else ""
            # the printed question
            if question.before:
                exam_lines.append(f"{SHARED} {question.before}")
            body = [question.prompt] if question.prompt else []
            body += [f"{letter}) {text}" for letter, text in question.statements.items()]
            if question.figure:
                body.append(f"[Hình: {question.figure}]")
            body += [f"{letter}. {text}" for letter, text in question.options.items()]
            if body:
                exam_lines.append((f"{head}. " if head else "") + "\n".join(body))
            # the learner's work
            if question.written:
                answer_lines.append((f"{head}: " if head else "") + question.written)
            options = {letter for piece in pieces for letter in piece.options}
            statements = {letter for piece in pieces for letter in piece.statements}
            if qid and (options or question.final or question.circled):
                # one row, on the page where it is circled (else on its last page)
                marked = [piece for piece in pieces if piece.final]
                if (question.final or (not marked and question is pieces[-1])) and (sheet.kind, qid) not in shown_rows:
                    shown_rows.add((sheet.kind, qid))
                    choices.append(ObservedChoice(label=qid, selected_options=question.final, letter_only=True))
            for letter in (question.statements or question.true_false):
                mark = question.true_false.get(letter)
                choices.append(ObservedChoice(label=f"{qid}{letter}", selected_options=[mark] if mark else [], letter_only=True))
            if (
                qid and question is pieces[-1] and not options and not statements and not any(piece.worked for piece in pieces)
                and any(piece.prompt for piece in pieces)
            ):
                answer_lines.append(f"Câu {qid}: bỏ trống")
            # what the learner should look at
            own = own_doubts(question, (sheet.kind, qid) in continued)
            if question.final and any(piece.final and piece.final != question.final for piece in pieces):
                own.append("câu này có ở hai ảnh với lựa chọn khác nhau")
            printed, work = [], []
            again = seen_again.get("+" if question.continued else split_number(question)[1])
            if again is not None:
                printed, work = differences(question, again)
            label = qid or "không số"
            if sheet.kind == "exam":
                printed, work = own + printed, []
            elif sheet.kind == "answer":
                printed, work = [], own + work
            elif question.worked or question.crossed:
                work = own + work
            else:
                printed = own + printed
            if printed:
                exam_doubts.setdefault(label, []).extend(printed)
            if work:
                answer_doubts.setdefault(label, []).extend(work)

        note = f"Câu {', '.join(q or 'không số' for q in skipped)} bị mép ảnh cắt và chưa làm nên không chấm." if skipped else ""
        for role in ("exam", "answer"):
            if sheet.kind not in ("paper", role):
                continue
            lines, doubts = (exam_lines, exam_doubts) if role == "exam" else (answer_lines, answer_doubts)
            rows = choices[:50] if role == "answer" else []
            out.append(PageReading(
                role=role, file=sheet.file, page=sheet.page, readable=True, ocr_version=ocr_version,
                text="\n".join(lines)[:MAX_TEXT] or ("" if rows else EMPTY_PAGE),
                reading_note=note if role == "exam" else "", choices=rows,
                doubts=[ReadingDoubt(label=label, reason="; ".join(reasons)[:600]) for label, reasons in doubts.items()][:50],
            ))
    return out


HEAD = re.compile(rf"^Câu ({QUESTION_NUMBER})( \(tiếp\))?\.(?:\s+(.*))?$")
OPTION = re.compile(r"^([A-L])\.\s*(.*)$")
STATEMENT = re.compile(r"^([a-h])\)\s*(.*)$")
# Titles and instructions to the candidate: nothing a question needs to be solved.
HEADING = re.compile(
    r"(?i)thí sinh|https?://|www\.|inbox|hotline|luyện thi|đăng k[íý]|^\W*(?:phần|đề|sở|trường|mã đề|họ|số báo danh|thời gian|môn|lớp|năm học|kì|kỳ|ngày|trang|bài tập|chương|dạng)\b"
)
TRUE_FALSE = re.compile(r"(?i)đúng\s*(?:hay|hoặc|,|/)\s*sai")
NEEDS_FIGURE = re.compile(r"(?i)(?:hình|đồ thị|sơ đồ|biểu đồ|bảng)\s+(?:vẽ\s+)?(?:bên|dưới|sau)")
PRINTED_POINTS = re.compile(r"(?i)\(\s*\d+(?:[.,]\d+)?\s*(?:đ|điểm)\s*\)")


@dataclass
class Printed:
    """A question taken from the exam text as written by sheet_readings (and
    maybe corrected by the learner)."""
    id: str
    prompt: str
    options: dict[str, str] = field(default_factory=dict)
    missing_figure: bool = False


def shared_text(block: str) -> str:
    return "\n".join(line for line in block.splitlines() if line.strip() and not HEADING.search(line.strip()))


def printed_questions(pages: list[str], rows: set[str]) -> list[Printed] | None:
    """The questions, straight from the confirmed readings - no AI call that
    could renumber them or copy an option wrong. `rows`: the labels of the
    answer rows ("19a": question 19 asks true / false for each statement).
    None when the text is not in the expected form (then the AI reads it)."""
    entries: dict[str, dict] = {}
    order: list[str] = []
    current, target, shared, for_next = None, None, None, ""
    for line in "\n".join(pages).splitlines():
        line = line.strip()
        if not line or line == EMPTY_PAGE:
            continue
        if line.startswith(SHARED):
            shared = line[len(SHARED):].strip()
            current = None
            continue
        head = HEAD.match(line)
        if head:
            if shared is not None:
                for_next, shared = shared_text(shared), None
            qid, again, line = head[1], bool(head[2]), (head[3] or "").strip()
            if qid in entries and not again:
                return None  # the same number twice
            if qid not in entries:
                entries[qid] = {"prompt": [for_next] if for_next else [], "options": {}, "statements": {}}
                order.append(qid)
            for_next = ""
            current, target = entries[qid], None
            if not line:
                continue
        elif shared is not None:
            shared += "\n" + line
            continue
        if current is None:
            return None  # text before the first question
        option, statement = OPTION.match(line), STATEMENT.match(line)
        if option and option[1] == LETTERS[len(current["options"])]:
            target = ("options", option[1])
            current["options"][option[1]] = option[2]
        elif statement and not current["options"] and statement[1] == "abcdefgh"[len(current["statements"])]:
            target = ("statements", statement[1])
            current["statements"][statement[1]] = statement[2]
        elif target and not line.startswith("[Hình"):
            current[target[0]][target[1]] += "\n" + line
        else:
            current["prompt"].append(line)
    out = []
    for qid in order:
        entry = entries[qid]
        prompt = "\n".join(entry["prompt"]).strip()
        options = {letter: text.strip() for letter, text in entry["options"].items()}
        statements = entry["statements"]
        if not prompt or len(options) == 1 or not all(options.values()) or PRINTED_POINTS.search(prompt):
            return None
        missing = bool(NEEDS_FIGURE.search(prompt)) and "[Hình" not in prompt
        if statements and not options and (f"{qid}a" in rows or TRUE_FALSE.search(prompt)):
            out += [Printed(f"{qid}{letter}", f"{prompt}\n{letter}) {text}", {"A": "Đúng", "B": "Sai"}, missing)
                    for letter, text in statements.items()]
            continue
        prompt = "\n".join([prompt, *(f"{letter}) {text}" for letter, text in statements.items())])
        out.append(Printed(qid, prompt, options, missing))
    return out or None
