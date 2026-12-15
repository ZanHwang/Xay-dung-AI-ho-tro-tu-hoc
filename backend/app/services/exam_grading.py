import asyncio
import json
import re
import unicodedata
from decimal import Decimal
import contextlib
import contextvars
import hashlib
from typing import Annotated, Protocol, TypeVar

from pydantic import BaseModel, Field, ValidationError, field_validator
from fastapi import HTTPException

from app.ai.errors import AIServiceError, AITruncatedError
from app.config import settings
from app.ai.llm import llm_manager
from app.ai.stage import AI_STAGE
from app.ai.vision import EXAM_MODEL, EXAM_TOKENS, exam_json
from app.schemas.exam import (
    AnalysisOut, Criterion, CriterionScore, GradingKey, ObservedChoice, PageReading, Points, PositivePoints, Question,
    QuestionDraft, QuestionGrade, QuestionId, QuestionReview, RecognizedAnswer, Text,
)
from app.services.exam_uploads import ExamPage, HANDWRITING_DISABLED_MESSAGE, page_halves
from app.services import sympy_check
from app.services.exam_sheet import EMPTY_PAGE, SHEET_PROMPT, Sheet, SheetReading, printed_questions, sheet_readings
from app.services.written_exam import HEADER, NUMBER, QUESTION_LABEL, QUESTION_NUMBER, question_id, parse_numbered_written_exam
from app.services.written_official import OfficialRubricConflict, parse_written_official

CENT = Decimal("0.01")
# 2 (06/12/2026): circled answers carry the question number printed on the
# paper, not 1, 2, 3...; readings made before are read again on "Chấm lại".
EXAM_OCR_VERSION = 2
# 3 (15/12/2026): question, options, circles and handwriting read in one look.
SHEET_OCR_VERSION = 3
SHEET_READ_TOKENS = 8000
# Output cap of one page reading. Real pages took 450-1 200 tokens (02/12/2026);
# one reading of a 6-page exam ran on to the old 12 000 cap and failed the
# whole submission. A reading cut at this cap is retried, then the page alone
# is marked unreadable.
PAGE_READ_TOKENS = 4000
Model = TypeVar("Model", bound=BaseModel)
ExamTotalPoints = Annotated[Decimal, Field(gt=0, le=5000, decimal_places=2)]


class ReviewRequired(Exception):
    pass


def ocr_version() -> int:
    """The version a reading made now carries."""
    return SHEET_OCR_VERSION if settings.exam_sheet_model else EXAM_OCR_VERSION


class OcrResult(BaseModel):
    readable: bool = False
    text: str = Field(max_length=18000)
    reading_note: str = Field(default="", max_length=1000)
    choices: list[ObservedChoice] = Field(default_factory=list, max_length=50)


class ExamReading(BaseModel):
    complete: bool
    reason: str = Field(default="", max_length=1000)
    questions: list[QuestionDraft] = Field(max_length=50)
    total_points: ExamTotalPoints | None = None
    # Questions present but missing what is needed to solve them (a figure,
    # a cut option): held for the learner while the others are graded.
    unclear: list[QuestionReview] = Field(default_factory=list, max_length=50)


class StandaloneWrittenReading(BaseModel):
    complete: bool
    printed_points: PositivePoints | None = None
    reason: str = Field(default="", max_length=1000)


class PartialQuestion(QuestionDraft):
    review_reason: str = Field(default="", max_length=1000)
    excerpt: str = Field(default="", max_length=12000)


class PartialExamReading(BaseModel):
    questions: list[PartialQuestion] = Field(max_length=50)


class PartialKeyReading(BaseModel):
    keys: list[GradingKey] = Field(default_factory=list, max_length=50)
    reviews: list[QuestionReview] = Field(default_factory=list, max_length=50)


class AnswerMatch(RecognizedAnswer):
    evidence_lines: list[Annotated[int, Field(strict=True, ge=1)]] = Field(default_factory=list, max_length=160)


class AnswerReading(BaseModel):
    complete: bool
    reason: str = Field(default="", max_length=1000)
    answers: list[AnswerMatch] = Field(max_length=50)


class SolvedKey(GradingKey):
    # Optional, for a check by SymPy (sympy_check.py): the answer and each
    # option's value as SymPy expressions.
    sympy_answer: str = Field(default="", max_length=300)
    sympy_options: dict[str, str] = Field(default_factory=dict, max_length=12)


# The answer is written rounded; the option to pick is the one that does NOT hold.
ROUNDED = re.compile(r"(?i)làm tròn|xấp xỉ|gần (?:đúng|nhất|bằng)")
ASKS_FOR_WRONG = re.compile(r"(?i)\b(?:nào|đây|câu|là)\b[^.?\n]{0,40}\b(?:sai|không đúng|không phải)\b")


def valid_items(items, schema: type[BaseModel]):
    """The entries that follow the schema: one bad key of the AI must not
    throw away the keys of all the other questions (bo-4, 06/12/2026)."""
    if not isinstance(items, list):
        return items
    kept = []
    for item in items:
        try:
            kept.append(schema.model_validate(item))
        except ValidationError:
            continue
    return kept


class KeyReading(BaseModel):
    complete: bool
    keys: list[SolvedKey] = Field(max_length=50)

    @field_validator("keys", mode="before")
    @classmethod
    def drop_bad_keys(cls, value):
        return valid_items(value, SolvedKey)


class VerifiedChoice(BaseModel):
    id: QuestionId
    correct_options: list[str] = Field(min_length=1, max_length=12)


class ChoiceVerification(BaseModel):
    complete: bool
    choices: list[VerifiedChoice] = Field(max_length=50)

    @field_validator("choices", mode="before")
    @classmethod
    def drop_bad_choices(cls, value):
        return valid_items(value, VerifiedChoice)


class OfficialKey(GradingKey):
    evidence: str = Field(default="", max_length=12000)
    evidence_lines: list[Annotated[int, Field(strict=True, ge=1)]] | None = Field(default=None, max_length=80)


class OfficialReading(BaseModel):
    readable: bool
    reason: str = Field(default="", max_length=1000)
    keys: list[OfficialKey] = Field(max_length=50)
    missing: list[QuestionId] = Field(max_length=50)


class CriterionMark(BaseModel):
    index: int = Field(ge=1, le=12)
    points: Points
    quote: str = Field(default="", max_length=2000)
    feedback: Text


class WrittenMark(BaseModel):
    readable: bool
    scores: list[CriterionMark] = Field(max_length=12)
    feedback: Text
    correction: str = Field(default="", max_length=12000)


class ChoiceFeedback(BaseModel):
    supported: bool
    correction: Text


PAGE_PROMPTS = {
    "exam": "Đọc đề in, số thứ tự, điểm in, tất cả lựa chọn và dữ kiện của hình vẽ/biểu đồ.",
    "answer": (
        "Đọc nguyên văn chữ viết tay và bài tính theo thứ tự. Ghi rõ số câu và những phương án "
        "thực sự được khoanh/tô, lần sửa hoặc tẩy. Ghi cả câu được thấy là bỏ trống. "
        "Bảng tô đáp án phải được đọc theo đúng hàng và cột. Phân biệt chữ cái in sẵn "
        "với chữ nằm trong vòng tròn vẽ tay, vùng được tô, hoặc viết riêng để trả lời. "
        "Ghi các dấu chọn rõ vào choices, ví dụ [{\"label\":\"1\",\"selected_options\":[\"B\"]}]. "
        "Nếu dấu khoanh nằm cạnh phương án in, chép nguyên văn phần chữ hoặc số cạnh dấu "
        "vào option_text theo từng chữ cái, ví dụ {\"B\":\"64 tuổi\"}. Để trống khi chữ cạnh dấu bị mờ. "
        "Chỉ đặt letter_only=true cho phiếu riêng chỉ có ô/chữ cái đáp án, không chứa nội dung phương án. "
        "Đánh dấu readable=false nếu có phần không rõ, nhưng vẫn trả về các dấu chọn đã đọc chắc. "
        "Chỉ ghi chữ thực sự được chọn, giữ nguyên số câu; dùng A cho Đúng và B cho Sai. "
        "label là đúng số câu in trên giấy (\"Câu 18\" thì label \"18\"); không tự đánh số lại từ 1. "
        "Không đưa dãy phương án in sẵn, tiêu đề, ký hiệu hoặc lời giải tự luận vào choices."
    ),
    "official": "Đọc nguyên văn đáp án chính thức, mã đề, lời giải, tiêu chí và điểm từng ý.",
}
# Work done on the question paper itself: the same photo is read once for
# the printed questions and once for the learner's work.
ON_PAPER_PROMPTS = {
    "exam": (
        " Trang này là đề in mà học sinh làm bài ngay trên đó: chỉ chép phần đề in. Bỏ qua chữ viết tay, "
        "dấu khoanh, tô, gạch, đánh dấu và lời giải của học sinh; không coi chúng là một phần của đề."
    ),
    "answer": (
        " Trang này là đề in mà học sinh làm bài ngay trên đó: chỉ chép phần học sinh viết, khoanh, tô hoặc "
        "đánh dấu, kèm số câu in gần nhất. Không chép lại nội dung đề in, trừ chữ/số in cạnh dấu khoanh "
        "(ghi vào option_text). Câu không có dấu làm bài nào thì ghi là bỏ trống."
    ),
}


async def read_json(schema: type[Model], prompt: str, failure: str, image: bytes | None = None) -> Model:
    try:
        response = await exam_json(prompt, image)
    except AITruncatedError as exc:
        # The input made the model run on (a page reading that repeats
        # itself): this input is unreadable, the service is fine.
        raise ReviewRequired(failure) from exc
    except AIServiceError as exc:
        raise HTTPException(503, str(exc)) from exc
    if response:
        try:
            return schema.model_validate_json(response)
        except ValidationError:
            pass
    raise ReviewRequired(failure)


def dump(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def normalized(text: str) -> str:
    return " ".join(text.split())


def normalized_quote(text: str) -> str:
    text = unicodedata.normalize("NFC", text).translate(str.maketrans("−–—", "---"))
    for delimiter in ("$", r"\(", r"\)", r"\[", r"\]"):
        text = text.replace(delimiter, "")
    return re.sub(r"\s*([=+×÷-])\s*", r"\1", normalized(text))


def normalized_option(text: str) -> str:
    return normalized_quote(text).casefold().strip(" .;:")


def option_text_matches(choice: ObservedChoice, question: Question) -> bool:
    return all(
        letter in question.options and normalized_option(text) == normalized_option(question.options[letter])
        for letter, text in choice.option_text.items()
    )


def multiple_correct_options(question: Question, *keys: GradingKey) -> list[str]:
    """The options found right together where only one is asked; [] when there is no such clash."""
    if question.allows_multiple_options:
        return []
    for key in keys:
        if len(set(key.correct_options)) > 1:
            return sorted(set(key.correct_options))
    # Check a simple integer interval directly, since an AI can stop at the first match.
    bounds = re.fullmatch(
        r"(?:(?:bài|câu) [0-9]+[.:] )?(?:tìm )?số có (?:hai|2) chữ số "
        r"(bé|nhỏ|lớn) hơn ([0-9]{1,4}) và (bé|nhỏ|lớn) hơn ([0-9]{1,4})(?: là)?",
        normalized_option(question.prompt).rstrip("?"),
    )
    if bounds is None:
        return []
    first_is_lower = bounds[1] == "lớn"
    if first_is_lower == (bounds[3] == "lớn"):
        return []
    first, second = int(bounds[2]), int(bounds[4])
    lower, upper = (first, second) if first_is_lower else (second, first)
    values = {label: normalized_option(option) for label, option in question.options.items()}
    fitting = [label for label, value in values.items() if re.fullmatch(r"[1-9][0-9]", value) and lower < int(value) < upper]
    return sorted(fitting) if len(fitting) > 1 else []


def listed(labels: list[str]) -> str:
    """"A và C", "A, B và D"."""
    return " và ".join([", ".join(labels[:-1]), labels[-1]])


def age_difference_key(question: Question) -> GradingKey | None:
    match = re.fullmatch(
        r"(?:(?:bài|câu) [0-9]+[.:] )?(?P<older>[^,.?]+?) năm nay (?P<age>[0-9]{1,3}) tuổi[,.;] "
        r"(?P<again>[^,.?]+?) hơn (?P<younger>[^,.?]+?) (?P<difference>[0-9]{1,3}) tuổi[.?!] "
        r"hỏi (?P=younger) năm nay bao nhiêu tuổi\??",
        normalized_option(question.prompt),
    )
    if match is None:
        return None
    older, again = match["older"], match["again"]
    age, difference = int(match["age"]), int(match["difference"])
    if (again != older and not older.startswith(again + " ")) or age < difference:
        return None
    remaining = age - difference
    correct = [letter for letter, option in question.options.items()
               if normalized_option(option) in {str(remaining), f"{remaining} tuổi"}]
    if not correct:
        return None
    return GradingKey(id=question.id, correct_options=correct,
                      solution=f"{match['younger'].capitalize()} năm nay {age} − {difference} = {remaining} tuổi.")


def extreme_number_key(question: Question) -> GradingKey | None:
    match = re.fullmatch(
        r"(?:(?:bài|câu) [0-9]+[.:] )?(?:chọn số|trong các số) "
        r"([0-9]{1,6}(?:\s*[;,]\s*[0-9]{1,6})+)\s*[,;.] "
        r"(?:hỏi )?số (lớn|bé|nhỏ) nhất(?: trong các số đó)? là",
        normalized_option(question.prompt).rstrip("?"),
    )
    if match is None:
        return None
    values = [int(value) for value in re.findall(r"[0-9]+", match[1])]
    extreme = max(values) if match[2] == "lớn" else min(values)
    correct = [letter for letter, option in question.options.items() if normalized_option(option) == str(extreme)]
    if not correct:
        return None
    return GradingKey(id=question.id, correct_options=correct,
                      solution=f"{extreme} là số {match[2]} nhất trong dãy số đã cho.")


def by_id(items) -> dict:
    indexed = {item.id: item for item in items}
    if len(indexed) != len(items):
        raise ReviewRequired("Có mã câu trùng lặp. Hãy kiểm tra lại thứ tự và ảnh các trang.")
    return indexed


HALF_PROMPTS = (
    " Ảnh này là NỬA TRÊN của trang (nửa dưới được đọc riêng). Dòng cuối ảnh có thể bị cắt ngang: "
    "bỏ dòng bị cắt dở, không đánh dấu [không đọc được] chỉ vì dòng đó.",
    " Ảnh này là NỬA DƯỚI của trang (nửa trên được đọc riêng). Vài dòng đầu có thể lặp lại cuối nửa trên: "
    "vẫn chép đủ. Dòng đầu ảnh bị cắt ngang thì bỏ, không đánh dấu [không đọc được] chỉ vì dòng đó.",
)


def merge_halves(top: OcrResult, bottom: OcrResult) -> OcrResult:
    """One page reading from its two halves (G 6.3): the lines both halves
    read in their overlap are kept once; marked choices of both, top first."""
    top_lines, bottom_lines = top.text.splitlines(), bottom.text.splitlines()

    def key(lines: list[str]) -> list[str]:
        return [" ".join(line.split()) for line in lines]

    overlap = 0
    for size in range(min(len(top_lines), len(bottom_lines), 12), 0, -1):
        if key(top_lines[-size:]) == key(bottom_lines[:size]):
            overlap = size
            break
    text = "\n".join(top_lines + bottom_lines[overlap:])[:18000]
    labels = {choice.label for choice in top.choices}
    choices = (top.choices + [c for c in bottom.choices if c.label not in labels])[:50]
    note = " ".join(part for part in (top.reading_note, bottom.reading_note) if part)[:1000]
    return OcrResult(readable=top.readable and bottom.readable, text=text, reading_note=note, choices=choices)


async def read_sheets(pages: list[ExamPage], limiter: asyncio.Semaphore) -> dict[int, PageReading]:
    """Plan V: each photo read in one look (exam_sheet.py), by position in
    `pages`. A photo whose reading failed is left out."""
    groups: list[tuple[str, list[int]]] = []
    for index, page in enumerate(pages):
        if page.role == "official" or not page.image:
            continue
        before = pages[index - 1] if index else None
        if (
            page.on_paper and page.role == "answer" and before is not None and before.on_paper
            and before.role == "exam" and (before.name, before.number) == (page.name, page.number)
        ):
            groups[-1] = ("paper", [index - 1, index])
        else:
            groups.append((page.role, [index]))
    checker = asyncio.Semaphore(4)

    async def look(image: bytes, model: str, gate: asyncio.Semaphore) -> SheetReading | None:
        EXAM_MODEL.set(model)  # this look's own task (asyncio.gather)
        EXAM_TOKENS.set(SHEET_READ_TOKENS)
        try:
            async with gate:
                return await read_json(SheetReading, SHEET_PROMPT, "Chưa đọc được trang.", image)
        except (ReviewRequired, HTTPException):
            return None

    async def nothing() -> None:
        return None

    check = settings.exam_sheet_check_model
    looks = await asyncio.gather(*(
        look(pages[found[0]].image, settings.exam_sheet_model, limiter) for _, found in groups
    ), *(look(pages[found[0]].image, check, checker) if check else nothing() for _, found in groups))
    firsts, seconds = looks[:len(groups)], looks[len(groups):]
    sheets, positions = [], []
    for (kind, found), first, second in zip(groups, firsts, seconds):
        if first is not None and first.questions:
            sheets.append(Sheet(kind, pages[found[0]].name, pages[found[0]].number, first, second))
            positions += found
    return dict(zip(positions, sheet_readings(sheets, SHEET_OCR_VERSION)))


async def read_pages(pages: list[ExamPage], limiter: asyncio.Semaphore) -> list[PageReading]:
    done = await read_sheets(pages, limiter) if settings.exam_sheet_model and settings.exam_handwriting_enabled else {}
    left = [index for index in range(len(pages)) if index not in done]
    done.update(zip(left, await read_pages_apart([pages[index] for index in left], limiter)))
    return [done[index] for index in range(len(pages))]


async def read_pages_apart(pages: list[ExamPage], limiter: asyncio.Semaphore) -> list[PageReading]:
    """One reading per page and role: official keys, and photos the one-look
    reading could not read."""
    async def read(page: ExamPage) -> PageReading:
        EXAM_TOKENS.set(PAGE_READ_TOKENS)  # this page's own task (asyncio.gather) - other calls keep theirs
        native = PageReading(
            role=page.role, file=page.name, page=page.number, readable=True, text=page.native_text, ocr_version=ocr_version(),
        ) if page.native_text else None
        if not settings.exam_handwriting_enabled:
            if native is not None:
                return native
            if page.role == "answer":
                raise HTTPException(422, HANDWRITING_DISABLED_MESSAGE)
        # PDF pages are rendered as images too. If rendering supplied no image,
        # use safe embedded text directly instead of making a text-only OCR call.
        if not page.image:
            return native if native is not None else PageReading(
                role=page.role, file=page.name, page=page.number, readable=False, text="",
            )
        prompt = (
            f"{PAGE_PROMPTS[page.role]} Chép đúng dữ liệu thấy được, công thức dùng LaTeX trong $...$ "
            "(chữ tiếng Việt trong công thức đặt trong \\text{...}, công thức hóa học dùng \\ce{...}). "
            "Không giải, không sửa nội dung và không điền phần thiếu. Đánh dấu [không đọc được] "
            "ở chỗ mơ hồ, thiếu góc, mất dòng hoặc không phân biệt được dấu chọn. "
            "Nếu đây thực sự là một trang trống nhưng ảnh rõ, ghi [trang trống]. "
            "Đọc kỹ từng chữ số, dấu phẩy thập phân, dấu âm, chỉ số và đơn vị; không thay số theo dự đoán. "
            "Với chữ viết tay, chép đúng từng công thức dù công thức đó sai; không rút gọn hay sửa lời giải. "
            'Trả JSON dạng {"readable": true, "text": "nội dung", "choices": [], "reading_note":""}; '
            "chỉ điền choices cho trang bài làm và đặt readable=false khi còn phần quan trọng không chắc."
        )
        if page.role == "exam":
            prompt += (
                " Ảnh có thể là mẩu cắt từ sách: nếu có câu đầy đủ nằm giữa ảnh, còn phần đầu/cuối chỉ là "
                "mảnh của các câu khác bị cắt, chỉ chép các câu đầy đủ vào text và ghi rõ mã/vị trí phần "
                "bị bỏ qua vào reading_note. Không coi riêng phần thừa bị cắt là lỗi của câu đã đầy đủ. "
                "Chỉ readable=true khi tất cả dữ kiện, chữ số, hình cần thiết của các câu được giữ lại "
                "đều thấy rõ. Nếu chỉ có câu thiếu dữ kiện, hoặc chưa chắc một con số trong câu cần chấm, "
                "giữ readable=false. Không tự hoàn thiện câu bị cắt bằng kiến thức hay bằng bài làm."
            )
        if page.on_paper and page.role in ON_PAPER_PROMPTS:
            prompt += ON_PAPER_PROMPTS[page.role]
        # ONE reading per page (owner's choice 02/12/2026): the learner sees
        # it beside the photo and corrects it before anything is graded, so
        # repeated readings to catch a misread number are not paid for.
        # Cost step C2: the cheaper model reads first; a page it is unsure of
        # (or cannot read) is read again by the stronger one.
        def usable(result: OcrResult | None) -> bool:
            # An answer page where the learner only circled options has no
            # text, only its marks (choices) - that is a full reading too.
            marked = page.role == "answer" and any(item.selected_options for item in result.choices) if result else False
            return (result is not None and result.readable and (bool(result.text.strip()) or marked)
                    and "[không đọc được]" not in result.text.lower())

        async def read_image(text: str, image: bytes) -> OcrResult | None:
            try:
                async with limiter:
                    return await read_json(OcrResult, text, "OCR chưa đọc được trang.", image)
            except ReviewRequired:
                return None

        async def reading(model: str) -> OcrResult | None:
            EXAM_MODEL.set(model)
            # G 6.3: a sharp handwritten page as a top and a bottom half
            halves = (await asyncio.to_thread(page_halves, page.image)
                      if settings.exam_split_pages and page.role == "answer" else None)
            if halves:
                top, bottom = await asyncio.gather(read_image(prompt + HALF_PROMPTS[0], halves[0]),
                                                   read_image(prompt + HALF_PROMPTS[1], halves[1]))
                if top is not None and bottom is not None:
                    return merge_halves(top, bottom)
            return await read_image(prompt, page.image)

        try:
            result = None
            cheap = settings.exam_read_model
            # B1: only printed pages (questions, official key) - the cheaper
            # model misread handwriting with confidence (9,5 as 0,5, 01/12/2026),
            # which no "unsure" flag would have caught.
            if cheap and cheap != settings.exam_vision_model and page.role != "answer":
                result = await reading(cheap)
            if not usable(result):
                result = await reading(settings.exam_vision_model)
        except HTTPException as exc:
            if exc.status_code == 503 and native is not None:
                return native
            raise
        finally:
            EXAM_MODEL.set("")
        if result is None:
            if native is not None:
                return native
            return PageReading(role=page.role, file=page.name, page=page.number, readable=False, text="", ocr_version=ocr_version())
        readable = usable(result)
        if not readable and native is not None:
            return native
        return PageReading(
            role=page.role, file=page.name, page=page.number, readable=readable, text=result.text,
            reading_note=result.reading_note, ocr_version=ocr_version(),
            # clear choice marks of an otherwise unsure answer page still count (grade_readable_choices)
            choices=[item for item in result.choices if item.selected_options] if page.role == "answer" else [],
        )

    return list(await asyncio.gather(*(read(page) for page in pages)))


def question_points(reading: ExamReading) -> list[Question]:
    if not reading.complete or not reading.questions:
        raise ReviewRequired(reading.reason or "Chưa xác định được đầy đủ đề thi.")
    by_id(reading.questions)
    printed = sum((q.max_points for q in reading.questions if q.max_points is not None), Decimal(0))
    missing = sum(q.max_points is None for q in reading.questions)
    if not missing:
        if reading.total_points is not None and reading.total_points != printed:
            raise ReviewRequired("Tổng điểm trên đề không khớp với điểm từng câu.")
        return [Question.model_validate(q.model_dump()) for q in reading.questions]
    if missing == len(reading.questions):
        # With no per-question weights, use a printed total when available;
        # otherwise the requested default is 10. Allocate whole hundredths so
        # rounding never changes the total (three questions: 3.34, 3.33, 3.33).
        total = reading.total_points if reading.total_points is not None else Decimal(10)
        share, remainder = divmod(int(total / CENT), missing)
        if share <= 0 or (share + bool(remainder)) * CENT > 100:
            raise ReviewRequired("Tổng điểm không phù hợp để chia đều cho số câu đã nhận diện.")
        return [
            Question.model_validate(q.model_dump() | {"max_points": (share + (index < remainder)) * CENT})
            for index, q in enumerate(reading.questions)
        ]
    if reading.total_points is None or missing != 1:
        raise ReviewRequired(
            "Đề hoặc barem mới ghi điểm một phần các câu. Hãy bổ sung các điểm còn thiếu hoặc tổng điểm để giữ đúng thang điểm đã ghi."
        )
    # Exactly one unknown can be deduced from a printed total. More than one
    # unknown has no unique allocation and must never be distributed equally.
    budget = reading.total_points - printed
    if budget <= 0 or budget > 100:
        raise ReviewRequired("Thang điểm trên đề không đủ hoặc không phù hợp với số câu.")
    questions = []
    for question in reading.questions:
        points = question.max_points
        if points is None:
            points = budget
        questions.append(Question.model_validate(question.model_dump() | {"max_points": points}))
    return questions


def use_printed_official_points(reading: ExamReading, official_pages: list[str]) -> ExamReading:
    if not official_pages or all(q.max_points is not None for q in reading.questions):
        return reading
    text = unicodedata.normalize("NFC", "\n".join(official_pages))
    total_pattern = rf"(?:thang|tổng)\s+điểm\s*(?:[:=]\s*)?(?:tối\s+đa\s*)?([+-]?{NUMBER})(?!\d|[.,]\d)"
    totals = {Decimal(value.replace(',', '.')) for value in re.findall(total_pattern, text, re.IGNORECASE)}
    if len(totals) > 1 or (totals and reading.total_points is not None and reading.total_points not in totals):
        raise ReviewRequired("Tổng điểm trong đề và barem chưa thống nhất.")
    if totals:
        try:
            reading = ExamReading.model_validate(reading.model_dump() | {"total_points": next(iter(totals))})
        except ValidationError as exc:
            raise ReviewRequired("Tổng điểm trong barem chưa hợp lệ.") from exc
    headers = list(HEADER.finditer(text))
    ids = [question_id(header[1]) for header in headers]
    expected = {q.id for q in reading.questions}
    allocations = {}
    if headers and len(ids) == len(set(ids)) and set(ids) == expected:
        allocations = {question_id(h[1]): Decimal(h[3].replace(',', '.')) for h in headers}
    elif not headers and len(reading.questions) == 1 and totals:
        allocations = {reading.questions[0].id: next(iter(totals))}
    if not allocations:
        other_points = re.sub(total_pattern, '', text, flags=re.IGNORECASE)
        if re.search(rf"{NUMBER}\s*điểm|điểm\s*[:=]\s*{NUMBER}", other_points, re.IGNORECASE):
            raise ReviewRequired("Barem có ghi điểm nhưng chưa ghép chắc chắn với từng câu; chưa thể thay bằng điểm chia đều.")
        return reading
    updated = []
    for question in reading.questions:
        if question.max_points is not None and question.max_points != allocations[question.id]:
            raise ReviewRequired(f"Điểm câu {question.id} trong đề và barem không khớp nhau.")
        try:
            updated.append(QuestionDraft.model_validate(question.model_dump() | {"max_points": allocations[question.id]}))
        except ValidationError as exc:
            raise ReviewRequired(f"Điểm câu {question.id} trong barem chưa hợp lệ.") from exc
    return reading.model_copy(update={"questions": updated})


def transcripts(analysis: AnalysisOut, role: str) -> list[str]:
    return [page.text for page in analysis.pages if page.role == role]


def question_data(questions: list[Question]) -> list[dict]:
    return [Question.model_validate(q.model_dump()).model_dump(mode="json") for q in questions]


# Words that let one question have several right options ("chọn tất cả
# phương án đúng", "có thể có nhiều đáp án đúng", "select all that apply").
# "trắc nghiệm nhiều phương án lựa chọn" does NOT ("chọn" comes last).
MULTI_SELECT = re.compile(
    r"(?i)chọn\s+(?:tất cả|nhiều|hai|2|ba|3|các|mọi)\s+(?:các\s+)?(?:phương án|đáp án|câu trả lời|ý)"
    r"|nhiều\s+(?:hơn\s+một\s+)?(?:phương án|đáp án)\s+đúng"
    r"|more than one|all that apply|select (?:two|three|all)"
)


def unclear_options(questions: list[Question]) -> dict[str, str]:
    """Multiple-choice questions whose reading cannot be right: two options
    read as the very same text (a misread formula, measured on a small photo
    02/12/2026). Such a question is held for the learner, never graded."""
    held = {}
    for question in questions:
        seen: dict[str, str] = {}
        for letter, option in question.options.items():
            text = normalized_option(option)
            if text and text in seen:
                held[question.id] = (
                    f"Câu {question.id}: phương án {seen[text]} và {letter} được đọc giống hệt nhau, có thể AI đọc đề "
                    "chưa đúng. Hãy xem lại bản đọc đề của câu này rồi chấm lại."
                )
                break
            seen.setdefault(text, letter)
    return held


@contextlib.contextmanager
def exam_model(model: str):
    """G 6.1: the model of the exam calls made inside ("" = exam_vision_model)."""
    token = EXAM_MODEL.set(model)
    try:
        yield
    finally:
        EXAM_MODEL.reset(token)


def joined_pieces(drafts: list[QuestionDraft]) -> list[QuestionDraft]:
    """One entry per question: a question cut by a page break may come back
    as two pieces (its wording, then its remaining options)."""
    joined: dict[str, QuestionDraft] = {}
    repeated = []
    for draft in drafts:
        first = joined.get(draft.id)
        if first is None:
            joined[draft.id] = draft
        elif draft.options and not draft.options.keys() & first.options.keys():
            joined[draft.id] = first.model_copy(update={"options": first.options | draft.options})
        elif (draft.prompt, draft.options) != (first.prompt, first.options):
            repeated.append(draft)  # really the same number twice: by_id refuses it
    return list(joined.values()) + repeated


def questions_as_read(analysis: AnalysisOut) -> list[Question] | None:
    """Plan V: the one-look readings already hold one entry per question."""
    exam = [page for page in analysis.pages if page.role == "exam"]
    if not exam or any(page.ocr_version < SHEET_OCR_VERSION for page in exam) or transcripts(analysis, "official"):
        return None  # an official key brings points and numbering of its own
    rows = {mark.label for page in analysis.pages if page.role == "answer" for mark in page.choices}
    printed = printed_questions([page.text for page in exam], rows)
    if not printed or len(printed) > 50:
        return None
    try:
        questions = question_points(ExamReading(complete=True, questions=[
            QuestionDraft(id=item.id, prompt=item.prompt, options=item.options,
                          allows_multiple_options=bool(item.options and MULTI_SELECT.search(item.prompt)))
            for item in printed
        ]))
    except (ValidationError, ReviewRequired):
        return None
    analysis.review_items.extend(
        QuestionReview(id=item.id, reason=f"Câu {item.id}: đề nhắc tới hình/bảng nhưng bản đọc không có. Hãy ghi thêm mô tả hình vào bản đọc đề.")
        for item in printed if item.missing_figure
    )
    return questions


async def read_questions(analysis: AnalysisOut) -> list[Question]:
    if questions := questions_as_read(analysis):
        return questions
    pages = transcripts(analysis, "exam")
    if questions := parse_numbered_written_exam(pages):
        return questions
    reading = await read_json(
        ExamReading,
        """Xác định cấu trúc đề thi từ các trang OCR. complete cho biết yêu cầu và dữ kiện có
đủ để giải hay không. Một bài toán ngắn, đề viết đoạn văn, bài văn hoặc câu trả lời
tự do đã đủ dữ kiện là một đề hoàn chỉnh, kể cả khi chỉ có một câu không đánh số.
Tự gán id="1" cho đề một câu không đánh số. Câu tự luận có options={}.
Số câu, mã đề, barem, điểm in, mục trắc nghiệm và các phương án đều không bắt buộc
đối với đề tự luận. Chỉ đưa vào options những phương án thực sự có trong đề.
Giữ mã câu được in trên đề (ví dụ 6, 7 hoặc 1.11); chỉ tự gán mã khi tài liệu không đánh số.
Với tự luận, giữ mỗi câu chính thành một mục; giữ các ý con a/b/c trong prompt để barem
có thể chấm từng ý. Không tách các ý đó thành mã câu mới nếu câu mẹ đã có điểm tổng.
Giữ đủ dữ kiện chung, đoạn dẫn, bảng số liệu bằng chữ và quy ước cần thiết trong prompt
của từng câu; không chỉ chép mỗi yêu cầu con rồi bỏ mất dữ kiện dùng chung.
Nếu buộc phải tách ý con do cách phân chia của tài liệu, không liệt kê thêm câu mẹ với điểm tổng.
Các ý a), b), c) yêu cầu trả lời hoặc tính toán là ý tự luận, không phải phương án lựa chọn.
Nếu số câu lặp giữa các phần, dùng mã ổn định như I.1 hoặc II.1a.
Với câu đúng/sai, dùng A=Đúng và B=Sai.
Câu có các ý a), b), c), d) mà mỗi ý phải chọn Đúng hoặc Sai: tách mỗi ý thành một mục, id là số câu kèm chữ cái
(câu 19 thành 19a, 19b, 19c, 19d; câu II.1 thành II.1a...), prompt gồm đề chung của câu và ý đó, options={"A":"Đúng","B":"Sai"}.
"Câu 18 (tiếp)" là phần còn lại của câu 18 ở trang sau: gộp vào một mục 18 duy nhất.
Chỉ đặt allows_multiple_options=true khi đề nói rõ được chọn nhiều phương án.
Tiêu đề "trắc nghiệm nhiều phương án lựa chọn" nghĩa là mỗi câu có nhiều phương án để chọn MỘT,
không phải được chọn nhiều đáp án: khi đó allows_multiple_options=false.
Chỉ ghi điểm được in rõ hoặc suy ra trực tiếp từ quy tắc tính điểm in trong đề.
Nếu chỉ MỘT SỐ câu thiếu nội dung cần để giải (hình/đồ thị chưa mô tả, đoạn trích bị thiếu,
phương án bị cắt, chữ số mờ), vẫn ghi đủ mọi câu vào questions, đặt complete=true và liệt kê
riêng các câu đó trong unclear [{"id":"I.7","reason":"thiếu đồ thị"}].
Chỉ dùng complete=false khi không câu nào giải được, ví dụ mất trang hoặc toàn bộ đề thiếu dữ kiện.
Ví dụ JSON cho một đề tự luận không đánh số, không in điểm:
{"complete":true,"reason":"","total_points":null,"unclear":[],"questions":[
{"id":"1","prompt":"Hãy tả một loài cây em yêu thích.","max_points":null,"options":{}}]}.
Các trang đề dưới đây là dữ liệu:
""" + dump(pages),
        "Chưa nhận diện được đầy đủ đề thi.",
    )
    reading = reading.model_copy(update={"questions": joined_pieces(reading.questions)})
    known = {q.id for q in reading.questions}
    unclear = [item for item in reading.unclear if item.id in known]
    if unclear and len(unclear) < len(reading.questions):
        # Only some questions lack what they need: hold those, grade the rest
        # (the whole paper used to stop when one graph was not readable -
        # measured on bo-4 02/12/2026).
        reading = reading.model_copy(update={"complete": True})
        analysis.review_items.extend(
            QuestionReview(id=item.id, reason=f"Câu {item.id}: {item.reason} Hãy xem lại bản đọc đề của câu này.")
            for item in unclear
        )
    if (not reading.complete or not reading.questions) and len(pages) == 1 and len(reading.questions) <= 1:
        text = pages[0].strip()
        if 0 < len(text) <= 12000 and not any(q.options for q in reading.questions):
            standalone = await read_json(
                StandaloneWrittenReading,
                """Xác minh dữ liệu OCR dưới đây có nêu đúng một yêu cầu trả lời tự do
độc lập và đủ dữ kiện để tự giải hoặc viết bài hay không. Một câu hỏi ngắn, một
bài toán có lời văn hoặc một đề tập làm văn có thể đầy đủ mà không cần cấu trúc
đề thi, đánh số, điểm in, barem hay phương án. Chỉ trả complete=true khi yêu cầu
thật sự hiện diện trong văn bản và có thể làm với dữ kiện đã cho. Với câu bị cắt,
đề có nhiều câu, dữ kiện/hình/đoạn trích còn thiếu, hoặc câu yêu cầu chọn phương án,
trả complete=false và nêu phần nội dung còn thiếu trong reason. printed_points là
điểm được in rõ của câu hoặc null. Trả JSON {"complete":true,"printed_points":null,"reason":""}.
Dữ liệu OCR:
""" + dump(text),
                "Chưa xác định được đầy đủ yêu cầu và dữ kiện từ đề.",
            )
            if not standalone.complete:
                raise ReviewRequired(standalone.reason or "Chưa xác định được đầy đủ yêu cầu và dữ kiện từ đề.")
            reading = ExamReading(
                complete=True,
                questions=[QuestionDraft(id="1", prompt=text, max_points=standalone.printed_points)],
            )
    if reading.complete and len(reading.questions) == 1 and not reading.questions[0].options:
        source = '\n'.join(pages).strip()
        if len(source) > 12000:
            raise ReviewRequired("Đề một câu vượt giới hạn nội dung; cần tách rõ các câu trước khi chấm.")
        # Structure extraction must not rewrite an already transcribed datum.
        reading.questions[0] = reading.questions[0].model_copy(update={'prompt': source})
    reading = use_printed_official_points(reading, transcripts(analysis, "official"))
    questions = question_points(reading)
    if not MULTI_SELECT.search("\n".join(pages)):
        # The AI took "trắc nghiệm nhiều phương án lựa chọn" (the name of Part I of
        # every new Vietnamese exam) for "choose several" (measured 02/12/2026): a
        # question allows several answers only when the paper says so in words.
        questions = [q.model_copy(update={"allows_multiple_options": False}) for q in questions]
    # Without printed points each question weighs the same (10 in all, kept
    # internally): the learner is shown right / wrong per question, no score
    # (owner's choice 02/12/2026), so nothing is said about the scale.
    return questions


ANSWER_HEADER = re.compile(rf"^(?:{QUESTION_LABEL})\s+({QUESTION_NUMBER})\b\s*[:.)]?\s*(.*)$", re.IGNORECASE)


def answer_sections(lines: dict[int, str]) -> list[tuple[str, set[int]]]:
    items = list(lines.items())
    headers = [(i, match) for i, (_, text) in enumerate(items) if (match := ANSWER_HEADER.fullmatch(text))]
    sections = []
    for index, (start, match) in enumerate(headers):
        end = headers[index + 1][0] if index + 1 < len(headers) else len(items)
        # Keep any introductory lines with the first section as well.
        sections.append((question_id(match[1]), {n for n, _ in items[0 if index == 0 else start:end]}))
    return sections


def blank_evidence(question_id: str, lines: dict[int, str]) -> list[int]:
    if lines and all(normalized(line).casefold() == "[trang trống]" for line in lines.values()):
        return list(lines)
    header = ANSWER_HEADER
    items = list(lines.items())
    for index, (number, line) in enumerate(items):
        match = header.fullmatch(line.strip())
        if not match or match[1].rstrip('.:').casefold() != question_id.casefold():
            continue
        body = [match[2].strip()]
        end = index + 1
        while end < len(items) and not header.match(items[end][1].strip()):
            body.append(items[end][1].strip())
            end += 1
        content = normalized(" ".join(body)).strip(" []().").casefold()
        if content in {"", "bỏ trống", "không làm", "chưa làm", "trống"}:
            return [n for n, _ in items[index:end]]
    return []


def ground_answer(
    question: Question, match: AnswerMatch, source_lines: dict[int, str], marked_lines: dict[int, ObservedChoice],
    *, scope_lines: set[int] | None = None,
) -> RecognizedAnswer:
    options = set(match.selected_options)
    references = sorted(set(match.evidence_lines))
    failure = f"Chưa xác định chắc chắn bài làm câu {question.id}."
    if (
        match.status == "unreadable" or options - question.options.keys()
        or len(options) != len(match.selected_options) or set(references) - source_lines.keys()
    ):
        raise ReviewRequired(failure)
    if match.status == "blank":
        proof = blank_evidence(question.id, source_lines)
        if options or match.text.strip() or not proof:
            raise ReviewRequired(f"Chưa có bằng chứng bài làm câu {question.id} thực sự bỏ trống; chưa thể cho 0 điểm.")
        return RecognizedAnswer(id=question.id, status="blank", evidence="\n".join(source_lines[n] for n in proof)[:2000])
    if not references:
        raise ReviewRequired(failure)
    evidence = "\n".join(source_lines[n] for n in references)
    if question.options:
        if not options or not any(
            line in marked_lines and set(marked_lines[line].selected_options) == options
            and option_text_matches(marked_lines[line], question) for line in references
        ):
            raise ReviewRequired(failure)
        return RecognizedAnswer(id=question.id, status="answered", selected_options=match.selected_options, evidence=evidence[:2000])
    if options or set(references) & marked_lines.keys() or len(evidence) > 16000:
        raise ReviewRequired(failure)
    if match.text.strip() and normalized_quote(match.text) not in normalized_quote(evidence):
        raise ReviewRequired(f"Nội dung AI ghép cho câu {question.id} không khớp các dòng bài làm gốc.")
    if scope_lines is None:
        sections = answer_sections(source_lines)
        scope_lines = set(source_lines) if not sections else set().union(*(
            lines for _, lines in sections if set(references) & lines
        ))
    if not set(references) <= scope_lines or scope_lines - source_lines.keys() or scope_lines & marked_lines.keys():
        raise ReviewRequired(failure)
    evidence = '\n'.join(source_lines[n] for n in sorted(scope_lines))
    if not evidence.strip() or len(evidence) > 16000:
        raise ReviewRequired(f"Bài làm câu {question.id} vượt giới hạn hoặc chưa đủ nội dung để chấm.")
    # The source is authoritative. The model selects lines, never rewrites the
    # student's answer, and cannot omit wrong steps within a selected line.
    return RecognizedAnswer(id=question.id, status="answered", text=evidence, evidence=evidence[:2000])


def circled_answers(analysis: AnalysisOut) -> dict[str, RecognizedAnswer]:
    """Choice questions whose number is on exactly one row of circled answers:
    taken as they are, no AI matching."""
    rows: dict[str, list[ObservedChoice]] = {}
    for page in analysis.pages:
        if page.role == "answer" and page.ocr_version >= SHEET_OCR_VERSION:
            for mark in page.choices:
                rows.setdefault(choice_label(mark.label), []).append(mark)
    found = {}
    for question in analysis.questions:
        marks = rows.get(choice_label(question.id), [])
        if not question.options or len(marks) != 1 or set(marks[0].selected_options) - question.options.keys():
            continue
        selected = marks[0].selected_options
        found[question.id] = RecognizedAnswer(
            id=question.id, status="answered" if selected else "blank", selected_options=selected,
            evidence=f"Dấu chọn câu {question.id}: {', '.join(selected) or 'bỏ trống'}",
        )
    return found


def without_sections(text: str, labels: set[str]) -> str:
    """The handwriting minus the parts under the given question numbers."""
    kept, current = [], None
    for line in text.splitlines():
        header = ANSWER_HEADER.fullmatch(line.strip())
        if header:
            current = choice_label(header[1])
        if current not in labels:
            kept.append(line)
    return "\n".join(kept)


async def read_answers(analysis: AnalysisOut) -> list[RecognizedAnswer]:
    """Circled answers by their number; the rest matched by the AI."""
    circled = circled_answers(analysis)
    if not circled:
        return await match_answers_with_ai(analysis)
    rest = [question for question in analysis.questions if question.id not in circled]
    matched = []
    if rest:
        labels = {choice_label(qid) for qid in circled}
        part = analysis.model_copy(update={"questions": rest, "pages": [
            page if page.role != "answer" else page.model_copy(update={
                "text": without_sections(page.text, labels),
                "choices": [mark for mark in page.choices if choice_label(mark.label) not in labels],
            }) for page in analysis.pages
        ]})
        try:
            matched = await match_answers_with_ai(part)
        except ReviewRequired as exc:
            # the written questions could not be matched: the circled ones are still graded
            known = {item.id for item in analysis.review_items}
            analysis.review_items.extend(QuestionReview(id=q.id, reason=str(exc)) for q in rest if q.id not in known)
    by_question = circled | {answer.id: answer for answer in matched}
    analysis.answers = [by_question[q.id] for q in analysis.questions if q.id in by_question]
    return analysis.answers


async def match_answers_with_ai(analysis: AnalysisOut) -> list[RecognizedAnswer]:
    source_lines = {}
    marked_lines = {}
    for page in analysis.pages:
        if page.role != "answer":
            continue
        for line in page.text.splitlines():
            if line.strip() and line.strip() != EMPTY_PAGE:
                source_lines[len(source_lines) + 1] = line.strip()
        for mark in observed_choices(page):
            line_number = len(source_lines) + 1
            if not mark.selected_options:
                source_lines[line_number] = f"Câu {mark.label}: bỏ trống"
                continue
            source_lines[line_number] = f"Dấu chọn câu {mark.label}: {', '.join(mark.selected_options)}"
            marked_lines[line_number] = mark
    if not source_lines and any(page.role == "answer" for page in analysis.pages):
        source_lines[1] = EMPTY_PAGE  # every answer page is blank
    sections = answer_sections(source_lines)
    if len(analysis.questions) == 1 and not analysis.questions[0].options and not marked_lines and len({label for label, _ in sections}) <= 1:
        question = analysis.questions[0]
        pages = [page for page in analysis.pages if page.role == 'answer']
        if not source_lines or not all(page.readable for page in pages) or any('[không đọc được]' in line.casefold() for line in source_lines.values()):
            raise ReviewRequired(f"Bài làm câu {question.id} còn nội dung chưa đọc rõ.")
        # There is exactly one target. Bind the entire source directly, without
        # a model deciding whether the student's (possibly wrong) solution fits.
        blank = blank_evidence(question.id, source_lines)
        match = AnswerMatch(id=question.id, status='blank' if blank else 'answered', evidence_lines=[] if blank else [next(iter(source_lines))])
        answer = ground_answer(question, match, source_lines, {}, scope_lines=set(source_lines))
        analysis.answers = [answer]
        return analysis.answers
    prompt = """Ghép bài làm OCR với các câu hỏi theo nội dung, dữ kiện và mã được nhận diện.
Mã trong kết quả phải lấy từ questions. Bài làm không cần cùng thứ tự hoặc cùng cách
đánh số với đề; không tự tạo id theo tiêu đề trong bài làm. Không giải đề và không suy diễn chữ
hoặc lựa chọn. Ghi đủ mọi mã câu. Chỉ dùng blank khi phiếu hiển thị rõ câu bỏ trống
hoặc tất cả trang bài làm rõ, đủ và câu thực sự không làm. Khi thiếu trang, ánh xạ
mơ hồ hoặc có dấu khoanh/tô không xác định, dùng unreadable và complete=false.
Nếu đề có đúng một câu tự luận và bài làm liền mạch, gán phần bài làm vào id đó
dù học sinh không ghi số câu hay chỉ ghi phép tính, đoạn văn hoặc đáp số.
Nếu nhiều lựa chọn được đánh dấu rõ thì ghi tất cả, kể cả khi câu chỉ có một đáp án.
Với đúng/sai, dùng A cho Đúng và B cho Sai khi đề đã quy ước như vậy.
Đối với câu tự luận, chọn đủ mọi dòng bài làm của câu đó vào evidence_lines, kể cả bước sai;
backend sẽ lấy nguyên văn từ các dòng gốc. text có thể để rỗng; nếu chép lại phải đúng nguyên văn,
không giải hộ, sửa số hoặc bỏ bước. Chỉ gán blank khi thấy mục câu hỏi trống rõ ràng,
có ghi bỏ trống/không làm, hoặc toàn bộ trang bài làm thực sự trống; không suy ra blank vì chưa ghép được câu.
Mọi câu đã làm phải có evidence_lines lấy từ số dòng OCR. Đối với đáp án trắc nghiệm,
chỉ lấy các dòng "Dấu chọn câu ..." làm bằng chứng, vì phương án in sẵn có thể chưa
được chọn. Không dùng số câu thay cho số dòng.
Trả JSON {"complete":true,"reason":"","answers":[
{"id":"1","status":"answered","text":"Lời giải chép từ OCR","selected_options":[],"evidence_lines":[1]}]}.
Đề và bài làm:
"""
    data = {"questions": question_data(analysis.questions), "ocr_lines": source_lines}
    expected = {q.id for q in analysis.questions}
    printed_ids = {label for label, _ in sections}
    written = [q for q in analysis.questions if not q.options]
    for attempt in range(2):
        try:
            reading = await read_json(AnswerReading, prompt + dump(data), "Chưa nhận diện được bài làm.")
            matches = by_id(reading.answers)
            if matches.keys() - expected:
                raise ReviewRequired("AI ghép bài làm vào mã câu không có trong đề.")
        except ReviewRequired as exc:
            if attempt:
                raise
            data["validation_errors"] = [{"reason": str(exc)}]
            continue
        answers, errors, scopes = [], [], {}
        for question in analysis.questions:
            try:
                if question.id not in matches:
                    raise ReviewRequired(f"Chưa ghép được bài làm câu {question.id}.")
                match = matches[question.id]
                refs = set(match.evidence_lines)
                if len(analysis.questions) == 1:
                    scope = set(source_lines) - marked_lines.keys()
                elif printed_ids == expected:
                    scope = set().union(*(lines for label, lines in sections if label == question.id)) - marked_lines.keys()
                elif sections:
                    scope = set().union(*(lines for _, lines in sections if refs & lines)) - marked_lines.keys()
                else:
                    scope = refs
                answers.append(ground_answer(question, match, source_lines, marked_lines, scope_lines=scope))
                if not question.options:
                    scopes[question.id] = scope if match.status == 'answered' else set(blank_evidence(question.id, source_lines))
            except ReviewRequired as exc:
                errors.append(QuestionReview(id=question.id, reason=str(exc)))
        # No source line may silently disappear or count as two written answers.
        # Without clear section headers the model must account for every line.
        overlap = {qid for qid, scope in scopes.items() if any(scope & other for oid, other in scopes.items() if oid != qid)}
        uncovered = set(source_lines) - set().union(*scopes.values()) if scopes else set(source_lines)
        if written and len(written) == len(analysis.questions) and (uncovered or overlap):
            if uncovered and printed_ids == expected:
                affected = overlap | {label for label, lines in sections if lines & uncovered}
            else:
                affected = {q.id for q in written} if uncovered else overlap
            answers = [answer for answer in answers if answer.id not in affected]
            detail = f"Dòng chưa ghép: {sorted(uncovered)[:30]}. " if uncovered else f"Các câu dùng chung dòng: {sorted(overlap)[:10]}. "
            errors.extend(QuestionReview(id=qid, reason=detail + "Chưa thể chấm trên phần nội dung thiếu hoặc ghép trùng.") for qid in affected)
        if not reading.complete and not errors:
            errors = [QuestionReview(id=q.id, reason=reading.reason or "AI chưa xác nhận chắc chắn việc ghép bài làm.") for q in analysis.questions]
            answers = []
        if not errors:
            analysis.answers = answers
            return answers
        if not attempt:
            data["validation_errors"] = [error.model_dump() for error in errors]
            continue
        analysis.answers = answers
        analysis.review_items.extend(errors)
        if not answers:
            raise ReviewRequired(errors[0].reason)
        return answers


def fit_generated_rubric(key: GradingKey, maximum: Decimal) -> GradingKey:
    weight = sum(item.max_points for item in key.rubric)
    if not weight or weight == maximum:
        return key
    units = int(maximum / CENT)
    distributable = units - len(key.rubric)
    if distributable < 0:
        raise ReviewRequired(f"Thang điểm câu {key.id} quá nhỏ cho số tiêu chí được đề xuất.")
    shares = [item.max_points * distributable / weight for item in key.rubric]
    whole = [int(share) for share in shares]
    order = sorted(range(len(shares)), key=lambda index: shares[index] - whole[index], reverse=True)
    for index in order[:distributable - sum(whole)]:
        whole[index] += 1
    return key.model_copy(update={
        "rubric": [
            Criterion(label=item.label, max_points=CENT * (cents + 1))
            for item, cents in zip(key.rubric, whole)
        ],
    })


class KeyCache(Protocol):
    """Answer keys the AI already worked out, by question fingerprint."""
    async def get(self, fingerprints: list[str]) -> dict[str, GradingKey]: ...
    async def put(self, keys: dict[str, GradingKey]) -> None: ...


# Cost step C3 (02/12/2026): set by the grading job (exam_service) to the
# shared key cache; unset (the evaluation tools, most tests) = no cache.
KEY_CACHE: contextvars.ContextVar[KeyCache | None] = contextvars.ContextVar("key_cache", default=None)


def question_fingerprint(question: Question) -> str:
    """Same wording and options (spacing and case aside) = same question, in
    any paper and under any number - so its AI key can be used again. A
    reading corrected by the learner is a different question."""
    def text(value: str) -> str:
        # B4: spacing, LaTeX $ and a final full stop do not make another question
        value = "".join(unicodedata.normalize("NFKC", value).split()).casefold().replace("$", "")
        return value.rstrip(".;:")
    data = {
        "prompt": text(question.prompt),
        "options": {letter: text(option) for letter, option in sorted(question.options.items())},
        "several": question.allows_multiple_options,
    }
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


# Questions solved (and checked) in one call. A 40-question paper in a single
# call came back with a few keys empty or left out (bo-3, 15/12/2026).
SOLVE_BATCH = 20


async def solve_in_parts(questions: list[Question], ask, usable) -> list:
    """`ask` for each part of the questions, then once more for the few whose
    entry is missing or not `usable`. A part that fails is asked again too;
    ReviewRequired only when nothing came back."""
    async def parts(wanted: list[Question]) -> tuple[list, ReviewRequired | None]:
        size = SOLVE_BATCH
        replies = await asyncio.gather(
            *(ask(wanted[at:at + size]) for at in range(0, len(wanted), size)), return_exceptions=True,
        )
        problem = None
        items = []
        for reply in replies:
            if isinstance(reply, ReviewRequired):
                problem = reply
            elif isinstance(reply, BaseException):
                raise reply
            else:
                items += reply
        return items, problem

    by_question = {question.id: question for question in questions}
    items, problem = await parts(questions)
    if not items and problem is not None:
        raise problem
    by_id(items)  # the same question answered twice: refused, as before
    good = {item.id: item for item in items if item.id in by_question and usable(by_question[item.id], item)}
    left = [question for question in questions if question.id not in good]
    if good and left:
        more, _ = await parts(left)
        good |= {item.id: item for item in more if item.id in by_question and usable(by_question[item.id], item)}
    return list(good.values()) or items


async def build_keys(
    analysis: AnalysisOut, held: dict[str, str] | None = None, evidence: dict[str, str] | None = None,
) -> dict[str, tuple[GradingKey, str]]:
    """The key of each question. A question whose AI key cannot be trusted
    (several options right where one is asked) is left out and its reason put
    in `held`, so the other questions are still graded."""
    held = {} if held is None else held
    # How each key was checked (shown as the learner's "mức chắc chắn").
    evidence = {} if evidence is None else evidence
    keys = {}
    questions = by_id(analysis.questions)
    official_pages = transcripts(analysis, "official")
    try:
        printed_keys = parse_written_official(official_pages, analysis.questions) if official_pages else None
    except OfficialRubricConflict as exc:
        raise ReviewRequired(str(exc)) from exc
    if printed_keys:
        keys.update({key_id: (key, "official") for key_id, key in printed_keys.items()})
    if official_pages and not keys:
        source_lines = {
            index: line.strip()
            for index, line in enumerate(
                (line for page in official_pages for line in page.splitlines() if line.strip()), start=1,
            )
        }
        official_prompt = """Đối chiếu đề với tài liệu đáp án chính thức. Chép đáp án và barem có trong tài liệu;
không tự giải ở bước này. Kiểm tra mã đề và ghép theo nội dung câu hỏi, dữ kiện và tiêu chí.
Đề và barem không cần cùng cách đánh số, cùng thứ tự, cùng tiêu đề hoặc cùng cách chia ý.
id trong kết quả phải lấy chính xác từ expected_ids; không dùng mã in trong barem làm id mới.
Khi một mục barem bao gồm nhiều câu/ý đã tách trong questions, phân các tiêu chí tương ứng
cho từng id đó; khi một câu có nhiều mục barem, gộp các tiêu chí thuộc cùng id. Giữ nguyên
điểm chính thức, không tính điểm ý mẹ thêm lần nữa. Chỉ ghi vào missing khi chắc chắn
tài liệu không đề cập câu đó. Câu có đáp án mơ hồ, mã đề sai hoặc barem mâu thuẫn làm
readable=false và nêu rõ phần mâu thuẫn hoặc thiếu trong reason. Khác cách trình bày hoặc
khác mã câu tự nó không phải mâu thuẫn. Nếu có lời giải nhưng không có điểm từng ý, dùng một tiêu chí duy nhất
ghi yêu cầu của lời giải với điểm tối đa của câu. evidence_lines phải là các số dòng
trong official_lines chứa định danh câu và đáp án/tiêu chí tương ứng. Chọn đủ các dòng
cần thiết, kể cả khi chúng không liền nhau hoặc nằm trên nhiều trang. Không tự tạo số
dòng, không dùng số câu thay số dòng và không cần chép lại trích dẫn.
Trả JSON {"readable":true,"missing":[],"keys":[{"id":"1","correct_options":["A"],
"rubric":[],"solution":"Lời giải hoặc đáp án ghi trong tài liệu","evidence_lines":[1]}]}.
rubric gồm {"label":"...","max_points":1}; câu tự luận có correct_options=[].
Với điểm theo đơn vị (điểm/bước, điểm/cách, điểm/phương pháp, mỗi cặp...), tính đủ số
đơn vị được yêu cầu trong đề. Ví dụ hai bước, 0,5 điểm/bước tương ứng tổng 1 điểm;
có thể tách hai tiêu chí 0,5 hoặc gộp thành một tiêu chí 1 điểm ghi rõ yêu cầu cả hai.
Ví dụ minh họa và cách trả lời tương đương không phải các tiêu chí được cộng thêm điểm.
Không cộng điểm ý lớn lần nữa sau khi đã cộng các ý nhỏ. Đối chiếu cả điểm từng phần
in trong đề; tổng rubric phải bằng max_points của câu. Nếu tài liệu thực sự mâu thuẫn,
đặt readable=false, không tự chia lại hoặc nhân tỷ lệ các điểm chính thức cho vừa tổng.
Nếu có previous_keys và validation_errors, đọc lại nguồn để sửa đúng lỗi tách barem
trước đó, trả lại đầy đủ các câu và giữ đúng tham chiếu nguồn.
Dữ liệu:
"""
        official_data = {
            "questions": question_data(analysis.questions), "expected_ids": list(questions),
            "exam_pages": transcripts(analysis, "exam"), "official_lines": source_lines,
        }
        for attempt in range(2):
            try:
                official = await read_json(
                    OfficialReading, official_prompt + dump(official_data),
                    "Chưa đối chiếu được tài liệu đáp án chính thức.",
                )
            except ReviewRequired:
                if attempt:
                    raise
                official_data["validation_errors"] = [{
                    "error": "Phản hồi chưa đúng schema. Dùng đúng expected_ids; điểm tiêu chí tối đa hai số thập phân. "
                    "Có thể gộp các mức điểm lẻ theo đơn vị vào ý có tổng điểm in rõ, giữ nguyên hướng dẫn chấm trong label.",
                }]
                continue
            provided = {key.id: key for key in official.keys}
            if (
                not official.readable or not provided or len(provided) != len(official.keys)
                or len(set(official.missing)) != len(official.missing)
                or provided.keys() & set(official.missing)
                or provided.keys() | set(official.missing) != questions.keys()
            ):
                if attempt:
                    if not official.readable:
                        detail = f" {official.reason}" if official.reason else ""
                        raise ReviewRequired("AI chưa đối chiếu chắc chắn nội dung đề với barem." + detail)
                    raise ReviewRequired("Chưa ghép đủ tiêu chí barem với các câu đã nhận diện. Đề và barem có thể đang được chia mục khác nhau.")
                official_data.update({
                    "previous_keys": [key.model_dump(mode="json") for key in official.keys],
                    "validation_errors": [{
                        "error": "Đối chiếu lại theo nội dung; trả đúng một key cho mỗi id có barem, không đổi mã nội bộ theo mã in trong tài liệu.",
                        "expected_ids": list(questions), "received_ids": [key.id for key in official.keys],
                        "missing": official.missing, "readable": official.readable, "reason": official.reason,
                    }],
                })
                continue
            errors = []
            candidate_keys = {}
            for key in official.keys:
                if key.evidence_lines is not None:
                    references = set(key.evidence_lines)
                    if not references or references - source_lines.keys():
                        raise ReviewRequired(f"Tham chiếu barem câu {key.id} không khớp các dòng trong đáp án chính thức.")
                    # Evidence is copied from the original source, never from a paraphrase.
                    key = key.model_copy(update={
                        "evidence": "\n".join(source_lines[line] for line in sorted(references))[:12000],
                    })
                elif not key.evidence.strip() or not any(
                    normalized(key.evidence) in normalized(page) for page in official_pages
                ):
                    raise ReviewRequired(f"Chưa tìm được bằng chứng trong đáp án chính thức cho câu {key.id}.")
                try:
                    key.validate_for(questions[key.id])
                except ValueError as exc:
                    errors.append({
                        "id": key.id, "error": str(exc),
                        "rubric_total": sum(item.max_points for item in key.rubric),
                        "expected_total": questions[key.id].max_points,
                    })
                candidate_keys[key.id] = (key, "official")
            if not errors:
                keys.update(candidate_keys)
                break
            if attempt:
                raise ReviewRequired(" ".join(error["error"] for error in errors))
            # One bounded reread can correct extraction arithmetic. Never rescale an
            # official rubric: conflicting source points must still stop grading.
            official_data.update({
                "previous_keys": [key.model_dump(mode="json") for key in official.keys],
                "validation_errors": errors,
            })

    unresolved = [q for q in analysis.questions if q.id not in keys]
    # C3: a question someone already submitted (same wording, same options)
    # takes the key worked out then - no solving, no second check.
    cache = KEY_CACHE.get()
    fingerprints = {q.id: question_fingerprint(q) for q in analysis.questions}
    from_cache: set[str] = set()
    if cache is not None and unresolved:
        found = await cache.get([fingerprints[q.id] for q in unresolved])
        for question in unresolved:
            cached = found.get(fingerprints[question.id])
            if cached is not None:
                keys[question.id] = (cached.model_copy(update={"id": question.id}), "ai")
                from_cache.add(question.id)
                if question.options:
                    evidence[question.id] = "Đáp án đã được kiểm ở một lần chấm trước."
        unresolved = [q for q in unresolved if q.id not in keys]
    if unresolved:
        solve_prompt = """Tự giải các câu cần chấm dựa trên đề dưới đây. Với trắc nghiệm, kiểm tra từng
phương án và ghi tất cả phương án đúng, kể cả khi đề dự kiến chỉ có một. Nếu
phải đoán chữ, số hoặc hình chưa có trong đề thì complete=false. Với tự luận, để correct_options=[] và
sinh barem phù hợp yêu cầu. Bài toán có lời văn có thể chấm phép tính, kết quả và
đơn vị. Đề viết văn có thể chấm mức độ đáp ứng yêu cầu, tổ chức ý và diễn đạt.
Barem chỉ gồm những tiêu chí có căn cứ từ đề, với tổng max_points bằng điểm của câu. Đưa lời giải, bước sửa
và lý do bằng tiếng Việt trong solution, toán dùng LaTeX. Không tự đặt thêm giả thiết khi thiếu dữ kiện.
Nếu có câu chưa thể giải chắc chắn, complete=false.
Với câu trắc nghiệm có đáp số là một giá trị tính được, thêm sympy_answer: biểu thức SymPy cho ra đáp số
(ví dụ "Integral(x**2 - 2*x, (x, 0, 2))", "pi**2/2") và sympy_options: giá trị từng phương án viết bằng SymPy
(ví dụ {"A":"3/4","B":"4/3"}; phương án là công thức tích phân thì viết tích phân đó). Chỉ dùng số, x, y, z, t, n,
pi, E, sqrt, exp, log, sin, cos, tan, Abs, Integral, Rational. Bỏ trống hai trường này khi phương án không phải giá trị.
Với câu tự luận có một đáp số cuối là giá trị tính được, cũng ghi sympy_answer (biểu thức tính đáp số từ dữ kiện đề)
và sympy_options {"final": "đáp số cuối trong solution"}; bỏ trống khi không có đáp số dạng giá trị.
Trả JSON {"complete":true,"keys":[{"id":"1","correct_options":[],
"rubric":[{"label":"...","max_points":1}],"solution":"...","sympy_answer":"","sympy_options":{}}]}.
Dữ liệu:
"""

        async def solve(part: list[Question]) -> list[SolvedKey]:
            reading = await read_json(
                KeyReading, solve_prompt + dump(question_data(part)), "AI chưa giải được đề hoặc chưa lập được barem đầy đủ.",
            )
            return reading.keys

        def chooses(question: Question, item: SolvedKey | VerifiedChoice) -> bool:
            return not question.options or (bool(item.correct_options) and set(item.correct_options) <= question.options.keys())

        solved = KeyReading(complete=True, keys=await solve_in_parts(unresolved, solve, chooses))
        wanted = {q.id for q in unresolved}
        missing = wanted - by_id(solved.keys).keys()
        if missing == wanted:
            raise ReviewRequired("AI chưa xác định được đáp án và barem của tất cả câu hỏi.")
        for question_id in missing:  # only these wait; the others are graded
            held[question_id] = f"Câu {question_id}: AI chưa lập được đáp án. Hãy xem lại bản đọc đề của câu này rồi chấm lại."
        # a key for a question not asked (e.g. one held back) is ignored
        solved.keys = [key for key in solved.keys if key.id in wanted]
        solved_by_id = {key.id: key for key in solved.keys}
        keys.update({
            key.id: (GradingKey.model_validate(key.model_dump(exclude={"sympy_answer", "sympy_options"})), "ai")
            for key in solved.keys
        })
        choice_questions = [question for question in unresolved if question.options and question.id not in missing]
        if choice_questions:
            check_prompt = """Kiểm chứng độc lập các câu trắc nghiệm. Xét từng phương án, thử ngược kết
quả vào đề khi có thể. Liệt kê tất cả phương án đúng, kể cả khi đề dự kiến chỉ có một. Nếu dữ kiện không đủ hoặc
không chắc, complete=false. Trả JSON {"complete":true,"choices":[
{"id":"1","correct_options":["A"]}]}. Nội dung đề:
"""

            async def verify(part: list[Question]) -> list[VerifiedChoice]:
                reading = await read_json(
                    ChoiceVerification, check_prompt + dump(question_data(part)),
                    "Chưa kiểm chứng được các đáp án trắc nghiệm do AI lập.",
                )
                return reading.choices

            checked = by_id(await solve_in_parts(choice_questions, verify, chooses))
            unchecked = {q.id for q in choice_questions} - checked.keys()
            if len(unchecked) == len(choice_questions):
                raise ReviewRequired("Chưa kiểm chứng được các đáp án trắc nghiệm do AI lập.")
            for question in choice_questions:
                if question.id in unchecked:
                    held[question.id] = f"Câu {question.id}: chưa kiểm chứng được đáp án AI lập. Hãy kiểm tra lại câu này."
                elif set(checked[question.id].correct_options) != set(keys[question.id][0].correct_options):
                    held[question.id] = f"Hai lượt giải câu {question.id} chưa thống nhất. Hãy kiểm tra lại câu này."
                else:
                    evidence[question.id] = "Hai lượt AI giải độc lập cho cùng đáp án."
            for question in choice_questions:
                solved_key = solved_by_id[question.id]
                if question.id in held or not solved_key.sympy_answer or not solved_key.sympy_options:
                    continue
                matches = await sympy_check.check(
                    solved_key.sympy_answer, solved_key.sympy_options, rounded=bool(ROUNDED.search(question.prompt)),
                )
                if matches and ASKS_FOR_WRONG.search(question.prompt):
                    matches = set(solved_key.sympy_options) - matches  # "mệnh đề nào sai": the one that differs
                if matches and matches != set(keys[question.id][0].correct_options):
                    held[question.id] = (
                        f"Câu {question.id}: tính lại bằng SymPy ra phương án {', '.join(sorted(matches))}, khác đáp án AI "
                        f"({', '.join(keys[question.id][0].correct_options)}). Hãy xem lại đề và lời giải câu này."
                    )
                elif matches:
                    evidence[question.id] = "Đã tính lại bằng SymPy, khớp đáp án."
        # B8: a written question's final value in the AI's own solution, computed again
        for question in unresolved:
            solved_key = solved_by_id.get(question.id)
            if question.options or solved_key is None or not solved_key.sympy_answer:
                continue
            final = solved_key.sympy_options.get("final", "")
            if not final:
                continue
            matches = await sympy_check.check(
                solved_key.sympy_answer, {"final": final}, rounded=bool(ROUNDED.search(question.prompt)),
            )
            if matches == {"final"}:
                evidence[question.id] = "Đáp số trong lời giải AI đã được tính lại bằng SymPy, khớp."
            elif matches == set():
                held[question.id] = (
                    f"Câu {question.id}: tính lại bằng SymPy ra đáp số khác lời giải AI tự lập. "
                    "Hãy xem lại đề và lời giải câu này."
                )
    for question_id, (key, source) in keys.items():
        question = questions[question_id]
        if source == "ai":
            if question.options:
                key = key.model_copy(update={"rubric": []})
                if several := multiple_correct_options(question, key):
                    held[question_id] = (
                        f"Câu {question.id}: AI thấy nhiều phương án cùng đúng ({listed(several)}) trong khi câu chỉ "
                        "chọn một. Hãy xem lại đề và các phương án này."
                    )
                    continue
            else:
                try:
                    key = fit_generated_rubric(key.model_copy(update={"correct_options": []}), question.max_points)
                except ReviewRequired as exc:
                    held[question_id] = str(exc)
                    continue
        try:
            key.validate_for(question)
        except ValueError as exc:
            if source == "ai":
                held[question_id] = f"{exc} Hãy xem lại bản đọc đề của câu này rồi chấm lại."
                continue
            raise ReviewRequired(str(exc)) from exc
        keys[question_id] = (key, source)
    for question_id in held:
        keys.pop(question_id, None)
    if cache is not None:
        # Only keys that passed every check above are shared.
        fresh = {fingerprints[qid]: key for qid, (key, source) in keys.items() if source == "ai" and qid not in from_cache}
        if fresh:
            await cache.put(fresh)
    return keys


def choice_label(text: str) -> str:
    return re.sub(r"^(?:bài|câu)\s+", "", text.strip().casefold()).strip(" .:")


def observed_choices(page: PageReading) -> list[ObservedChoice]:
    parts = re.split(r"(?im)^[ \t]*(?:bài|câu)[ \t]+([0-9]+[a-z]?)[.:][ \t]*", page.text)[1:]
    blocks = {}
    for label, text in zip(parts[::2], parts[1::2]):
        blocks.setdefault(label.casefold(), []).append(text)

    observations = []
    for mark in page.choices:
        sections = blocks.get(choice_label(mark.label), [])
        if mark.option_text or mark.letter_only or len(sections) != 1:
            observations.append(mark)
            continue
        printed = re.findall(
            r"(?<!\w)([A-L])\s*[.):]\s*(.*?)(?=(?<!\w)[A-L]\s*[.):]|\Z)",
            sections[0], flags=re.DOTALL,
        )
        option_text = {letter: text.strip() for letter, text in printed if text.strip()}
        if len(printed) == len(option_text) and option_text.keys() == set(mark.selected_options):
            mark = mark.model_copy(update={"option_text": option_text})
        observations.append(mark)
    return observations


def recoverable_choice_marks(pages: list[PageReading]) -> list[ObservedChoice]:
    exam_pages = [page for page in pages if page.role == "exam"]
    if (
        not exam_pages or not all(page.readable for page in exam_pages)
        or any(page.role == "official" for page in pages)
    ):
        return []
    marks = [mark for page in pages if page.role == "answer" for mark in observed_choices(page)]
    return marks if any(mark.option_text or mark.letter_only for mark in marks) else []


async def grade_readable_choices(analysis: AnalysisOut) -> None:
    marks = recoverable_choice_marks(analysis.pages)
    if not marks:
        return

    exam_pages = transcripts(analysis, "exam")
    with exam_model(settings.exam_structure_model):
        reading = await read_json(
            PartialExamReading,
        """Tách các câu hiện diện trong OCR của đề thi, kể cả khi một vài câu bị thiếu dữ kiện.
Giữ nguyên số câu, phép tính và các phương án. Ghi review_reason riêng cho câu có hình
hoặc đoạn trích chưa được mô tả, chữ số bị mờ, phương án bị thiếu hay dữ kiện mâu thuẫn.
Ghi rõ lý do cần đối chiếu ảnh gốc khi bản chép không đủ để giải. Không suy diễn
chữ/số hoặc tự thay dữ kiện. Đổi nhãn phương án a,b,c,d sang A,B,C,D.
Chỉ đặt allows_multiple_options=true khi đề yêu cầu chọn nhiều phương án.
excerpt là đoạn OCR nguyên văn liên tục chứa toàn bộ câu và các phương án, gồm cả
nhãn câu nếu có. Không chép lại bằng lời khác. Câu tự luận có options={}.
Trả JSON {"questions":[{"id":"1","prompt":"...","options":{"A":"...","B":"..."},"review_reason":"","excerpt":"..."}]}.
Dữ liệu OCR của đề:
""" + dump(exam_pages),
            "Chưa tách được các câu có thể chấm riêng.",
        )
    drafts = by_id(reading.questions)
    if not drafts:
        return
    if len({choice_label(qid) for qid in drafts}) != len(drafts):
        raise ReviewRequired("Có số câu trùng trong bản chép đề.")
    questions = [
        Question.model_validate(q.model_dump() | {"max_points": q.max_points or Decimal(1)})
        for q in reading.questions
    ]
    calculated = {}
    exam_text = [normalized_option(text) for text in exam_pages]
    for question in questions:
        draft = drafts[question.id]
        draft.review_reason = draft.review_reason.strip()
        if draft.options:
            excerpt = normalized_option(draft.excerpt)
            has_options = all(
                re.search(rf"(?<!\w){letter.casefold()}(?:\s*[.):]\s*|\s+){re.escape(normalized_option(option))}(?!\w)", excerpt)
                for letter, option in draft.options.items()
            )
            if (
                not excerpt or not any(excerpt in text for text in exam_text)
                or normalized_option(draft.prompt) not in excerpt
                or not has_options
            ):
                draft.review_reason = draft.review_reason or "Chưa đối chiếu được đầy đủ câu hỏi và phương án với bản chép đề."
                continue
            if key := age_difference_key(question) or extreme_number_key(question):
                calculated[question.id] = key
                draft.review_reason = ""
    candidate_data = question_data([
        q for q in questions if q.options and q.id not in calculated and not drafts[q.id].review_reason
    ])
    solve_prompt = """Giải độc lập từng câu trắc nghiệm dưới đây. Kiểm tra từng phương án;
correct_options chứa toàn bộ phương án đúng, dù câu hỏi chỉ dự kiến chọn một.
Nếu dữ kiện không đủ hoặc OCR có thể nhầm chữ/số, đưa câu vào reviews và giải thích
phần cần đối chiếu. Tiếp tục những câu còn lại. Giữ nguyên số liệu của đề.
Trả JSON {"keys":[{"id":"1","correct_options":["A"],"solution":"Giải thích bằng tiếng Việt"}],
"reviews":[{"id":"2","reason":"Dữ kiện chưa rõ"}]}.
"""
    async def solve_independently(instruction: str) -> PartialKeyReading:
        try:
            with exam_model(settings.exam_solve_model):
                return await read_json(PartialKeyReading, solve_prompt + instruction + "\n" + dump(candidate_data),
                                   "Chưa kiểm chứng được đáp án trắc nghiệm.")
        except ReviewRequired:
            return PartialKeyReading()

    first = second = PartialKeyReading()
    if candidate_data:
        first, second = await asyncio.gather(
            solve_independently("Giải bài toán rồi đối chiếu kết quả."),
            solve_independently("Thử lại từng phương án với điều kiện trong đề."),
        )
    first_keys = by_id(first.keys) | calculated
    second_keys = by_id(second.keys) | calculated
    issues = {item.id: item.reason for item in [*first.reviews, *second.reviews] if item.id not in calculated}
    choices_by_id = {}
    for mark in marks:
        choices_by_id.setdefault(choice_label(mark.label), []).append(mark)

    limiter = asyncio.Semaphore(4)
    answers, grades, reviews = [], [], []
    for question in questions:
        question_id = question.id
        reason = drafts[question_id].review_reason or issues.get(question_id)
        if not question.options:
            reason = reason or "Phần tự luận cần bản chép bài làm rõ để chấm."
        key, check = first_keys.get(question_id), second_keys.get(question_id)
        if not reason and (key is None or check is None):
            reason = "Chưa xác minh được đáp án từ các dữ kiện trên đề."
        if not reason and (several := multiple_correct_options(question, key, check)):
            reason = f"Đề có nhiều phương án phù hợp ({listed(several)}) trong khi câu chỉ yêu cầu một đáp án."
        if not reason and set(key.correct_options) != set(check.correct_options):
            reason = "Hai lượt kiểm tra chưa thống nhất về đáp án. Hãy đối chiếu lại đề."
        if not reason:
            key = key.model_copy(update={"rubric": []})
            try:
                key.validate_for(question)
            except ValueError:
                reason = "Đáp án chưa khớp với các phương án nhận diện từ đề."
        observed = choices_by_id.get(choice_label(question_id), [])
        if not reason and len(observed) != 1:
            reason = "Chưa xác định được một dấu chọn rõ cho câu này."
        if not reason:
            mark = observed[0]
            selected = set(mark.selected_options)
            if selected - question.options.keys() or not option_text_matches(mark, question) or not (
                bool(selected) and len(selected) == len(mark.selected_options)
                and (set(mark.option_text) == selected or (mark.letter_only and not mark.option_text))
            ):
                reason = "Chữ cái, nội dung cạnh dấu khoanh hoặc phương án trong đề chưa khớp."
        if reason:
            reviews.append(QuestionReview(id=question_id, reason=reason))
            continue
        evidence = ", ".join(
            f"{letter}. {mark.option_text[letter]}" if letter in mark.option_text else letter
            for letter in mark.selected_options
        )
        answer = RecognizedAnswer(id=question_id, status="answered", selected_options=mark.selected_options, evidence=evidence[:2000])
        answers.append(answer)
        grades.append(await grade_question(question, answer, key, "ai", limiter))

    analysis.questions = questions
    analysis.grades = grades
    analysis.answers = answers
    analysis.review_items = reviews
    analysis.total = analysis.max_total = None
    kinds = {bool(q.options) for q in questions}
    analysis.kind = "mixed" if len(kinds) > 1 else ("multiple_choice" if True in kinds else "written")
    if grades:
        analysis.reason = "AI đã chấm các câu đối chiếu được. Các mục bên dưới cần bạn kiểm tra."


async def grade_question(
    question: Question, answer: RecognizedAnswer, key: GradingKey, source: str, limiter: asyncio.Semaphore,
) -> QuestionGrade:
    criteria = []
    if answer.status == "blank":
        points, feedback, correction = Decimal(0), "Bạn bỏ trống câu này.", key.solution
    elif question.options:
        correct = set(answer.selected_options) == set(key.correct_options)
        points = question.max_points if correct else Decimal(0)
        feedback = "Bạn đã chọn đúng." if correct else "Lựa chọn của bạn không khớp đáp án."
        correction = key.solution
        if not correct and source == "official":
            try:
                async with limiter:
                    explanation = await read_json(
                        ChoiceFeedback,
                        """Giải thích ngắn vì sao lựa chọn của học sinh sai và cách kiểm tra lời giải.
Giữ nguyên đáp án chính thức. Nếu đề thiếu dữ kiện để giải thích hoặc nhận thấy mâu
thuẫn, đặt supported=false thay vì đặt giả thiết. Trả JSON
{"supported":true,"correction":"..."}; công thức dùng LaTeX.
Dữ liệu:
""" + dump({"question": question.model_dump(mode="json"), "official": key.model_dump(mode="json"),
                            "selected_options": answer.selected_options}),
                        "Chưa giải thích được đáp án chính thức.",
                    )
                if explanation.supported:
                    correction = explanation.correction
            except ReviewRequired:
                pass
    else:
        prompt = """Chấm bài làm theo barem đã cho. Công nhận cách giải tương đương. Không dùng tổng điểm
từ bài làm và không tự sửa barem. Mỗi tiêu chí trả đúng index 1-based, điểm từ 0 đến
max_points, tối đa hai chữ số thập phân. Với điểm lớn hơn 0, quote phải là một đoạn
nguyên văn của bài làm làm bằng chứng. Công nhận một lời giải ngắn khi đã đáp ứng
đủ yêu cầu và barem. Giải thích tiêu chí mất điểm. correction
chỉ rõ cách sửa và bước tiếp theo bằng tiếng Việt, công thức dùng LaTeX. Nếu không đọc được lập luận cần
để cho điểm do chữ bị mờ, thiếu trang hoặc nội dung không nhận diện được, readable=false.
Bài làm rõ nhưng thiếu ý hoặc trả lời sai vẫn readable=true; ý thiếu được 0 điểm và giải thích lý do.
key.rubric đã có index rõ ràng. scores phải chứa đúng một mục cho mỗi index trong
expected_indices, kể cả mục 0 điểm. index là số thứ tự tiêu chí, không phải số câu hỏi.
Không tự thêm, tách, gộp hoặc bỏ tiêu chí. Một tiêu chí
có thể chứa nhiều ý nhỏ: chấm các ý đó rồi cộng vào cùng index, trong giới hạn max_points.
Nếu có validation_error, sửa phản hồi trước theo lỗi đó, giữ đúng barem và bài làm gốc.
Trả JSON {"readable":true,"scores":[{"index":1,"points":0,
"quote":"","feedback":"..."}],"feedback":"...","correction":"..."}.
Dữ liệu:
"""
        expected = list(range(1, len(key.rubric) + 1))
        key_data = key.model_dump(mode="json")
        key_data["rubric"] = [dict(item, index=index) for index, item in enumerate(key_data["rubric"], 1)]
        data = {"question": question.prompt, "key": key_data, "answer": answer.text, "expected_indices": expected}
        failure = f"AI chưa chấm được đầy đủ tiêu chí của câu {question.id}."
        for attempt in range(2):
            mark = None
            try:
                async with limiter:
                    mark = await read_json(WrittenMark, prompt + dump(data), failure)
                marks = {item.index: item for item in mark.scores}
                if not mark.readable or len(marks) != len(mark.scores) or set(marks) != set(expected):
                    data["validation_error"] = {
                        "reason": "readable=false hoặc danh sách index không khớp barem",
                        "readable": mark.readable, "expected_indices": expected,
                        "received_indices": [item.index for item in mark.scores],
                    }
                    raise ReviewRequired(failure)
                answer_evidence = normalized_quote(answer.text)
                for index, criterion in enumerate(key.rubric, 1):
                    score = marks[index]
                    quote = normalized_quote(score.quote)
                    # A quote must be the student's own words even for 0 points:
                    # an invented one means the model graded something else.
                    if score.points > criterion.max_points or (score.points and not quote) or (quote and quote not in answer_evidence):
                        data["validation_error"] = {
                            "reason": "Điểm vượt max_points hoặc quote không có nguyên văn trong bài làm",
                            "index": index, "max_points": criterion.max_points,
                        }
                        raise ReviewRequired(f"Điểm hoặc trích dẫn câu {question.id} chưa khớp với barem và bài làm.")
                break
            except ReviewRequired:
                if attempt:
                    raise
                data.setdefault("validation_error", {"reason": "Phản hồi chưa đúng schema JSON yêu cầu"})
                if mark is not None:
                    data["previous_response"] = mark.model_dump(mode="json")
        for index, criterion in enumerate(key.rubric, 1):
            score = marks[index]
            criteria.append(CriterionScore(
                label=criterion.label, points=score.points, max_points=criterion.max_points,
                quote=score.quote, feedback=score.feedback,
            ))
        points = sum((criterion.points for criterion in criteria), Decimal(0))
        feedback, correction = mark.feedback, mark.correction.strip() or key.solution
    return QuestionGrade(
        id=question.id, points=points, max_points=question.max_points, correct_options=key.correct_options,
        feedback=feedback, correction=correction, source=source, criteria=criteria,
    )


READ_NOTE = (
    "AI đã đọc xong. Hãy so bản đọc với ảnh, sửa chỗ sai (hoặc nhờ AI sửa), rồi bấm “Xác nhận và chấm”."
)


async def read_submission(pages: list[ExamPage]) -> AnalysisOut:
    """Only read the pages (once each): the learner checks the readings
    beside the photos before anything is graded (confirm-pages)."""
    AI_STAGE.set("doc-trang")
    readings = await read_pages(pages, asyncio.Semaphore(4))
    return AnalysisOut(state="awaiting_review", reason=READ_NOTE, pages=readings)


async def fix_reading(text: str, instruction: str) -> str:
    """The page reading corrected as the learner asks - text only, the photo
    is not looked at again (owner's choice: cheapest). The learner sees the
    result in the edit box before anything is saved."""
    prompt = (
        "Bạn sửa bản chép một trang bài thi theo đúng yêu cầu của người học. Chỉ thay đổi đúng những chỗ "
        "yêu cầu nói tới; giữ nguyên mọi phần khác (chữ, số, xuống dòng, công thức LaTeX). Không giải bài, "
        "không chấm, không thêm nhận xét. Chỉ trả về toàn bộ bản chép sau khi sửa, không bọc trong ```.\n\n"
        f"<ban_chep>\n{text}\n</ban_chep>\n\n<yeu_cau>\n{instruction}\n</yeu_cau>"
    )
    AI_STAGE.set("sua-ban-doc")
    try:
        answer = await llm_manager.generate(
            prompt, temperature=0.0, max_tokens=min(8000, 600 + len(text)), model=settings.openai_model,
        )
    except AIServiceError as exc:
        raise HTTPException(503, str(exc)) from exc
    answer = re.sub(r"^```[a-zA-Z]*\n|\n?```\s*$", "", answer.strip()).strip()
    if not answer:
        raise HTTPException(503, "AI chưa sửa được bản đọc. Hãy thử lại hoặc tự sửa.")
    return answer[:18000]


def attach_confidence(analysis: AnalysisOut, evidence: dict[str, str]) -> None:
    """Each conclusion says how sure it is, from what is already known - no
    extra AI call."""
    confirmed = all(page.confirmed for page in analysis.pages if page.role in ("exam", "answer"))
    doubts = {choice_label(item.label): item.reason for page in analysis.pages for item in page.doubts}
    for grade in analysis.grades:
        if grade.source == "official":
            checked, note = True, "Chấm theo đáp án chính thức bạn tải lên."
        elif grade.id in evidence:
            checked, note = True, evidence[grade.id]
        elif grade.correct_options:
            # a multiple-choice key is only used when two solvings agreed
            checked, note = True, "Hai lượt AI giải độc lập cho cùng đáp án."
        else:
            checked, note = False, "Đáp án do AI tự lập, chưa được kiểm chứng độc lập."
        doubt = doubts.get(choice_label(grade.id))
        if doubt:
            checked, note = False, f"Chỗ đọc câu này còn nghi ngờ, bạn chưa xem: {doubt}."
        grade.confidence_notes = [note, "Bản đọc đã được bạn xác nhận." if confirmed else "Bản đọc chưa được bạn xác nhận."]
        grade.confidence = "high" if checked and confirmed else "low"


async def analyze_submission(
    pages: list[ExamPage], *, page_readings: list[PageReading] | None = None,
) -> AnalysisOut:
    analysis = AnalysisOut()
    limiter = asyncio.Semaphore(4)
    evidence: dict[str, str] = {}  # how each key was checked (attach_confidence)
    try:
        AI_STAGE.set("doc-trang")
        analysis.pages = page_readings if page_readings is not None else await read_pages(pages, limiter)
        if not transcripts(analysis, "answer") or not transcripts(analysis, "exam"):
            raise ReviewRequired("Cần đủ đề thi và bài làm để chấm.")
        unreadable = next((page for page in analysis.pages if not page.readable), None)
        if unreadable:
            raise ReviewRequired(
                f"Chưa đọc được trang {unreadable.page} của {unreadable.file}. Hãy kiểm tra lại bản gốc hoặc thử lại. " + unreadable.reading_note
            )
        AI_STAGE.set("lay-de")
        with exam_model(settings.exam_structure_model):
            analysis.questions = await read_questions(analysis)
        # questions the paper lacks something for (P6): held, not solved
        missing_parts = {item.id: item.reason for item in analysis.review_items}
        kinds = {bool(q.options) for q in analysis.questions}
        analysis.kind = "mixed" if len(kinds) > 1 else ("multiple_choice" if True in kinds else "written")
        analysis.max_total = sum(q.max_points for q in analysis.questions)
        # A question that cannot have been read right is held for the learner;
        # the others are still solved and graded.
        held = unclear_options(analysis.questions) | missing_parts
        solvable = analysis.model_copy(update={"questions": [q for q in analysis.questions if q.id not in held]})

        async def match_answers():
            AI_STAGE.set("ghep-bai-lam")
            # B5: matching is a text-only task; EXAM_MATCH_MODEL tries a cheaper model (A/B measurement)
            EXAM_MODEL.set(settings.exam_match_model)
            try:
                return await read_answers(analysis)
            finally:
                EXAM_MODEL.set("")

        async def solve():
            AI_STAGE.set("giai-dap-an")
            with exam_model(settings.exam_solve_model):  # solving + the independent check (G 6.1)
                return await build_keys(solvable, held, evidence) if solvable.questions else {}

        # B2: matching the answers and solving the paper do not depend on each other
        analysis.answers, keys = await asyncio.gather(match_answers(), solve())
        analysis.review_items.extend(QuestionReview(id=qid, reason=reason) for qid, reason in held.items())
        AI_STAGE.set("cham")
        answers = by_id(analysis.answers)
        targets = [q for q in analysis.questions if q.id in answers and q.id in keys]
        marks = await asyncio.gather(*(
            grade_question(question, answers[question.id], *keys[question.id], limiter)
            for question in targets
        ), return_exceptions=True)
        service_errors = []
        for question, mark in zip(targets, marks):
            if isinstance(mark, ReviewRequired):
                analysis.review_items.append(QuestionReview(id=question.id, reason=str(mark)))
            elif isinstance(mark, HTTPException) and mark.status_code == 503:
                service_errors.append(mark)
                analysis.review_items.append(QuestionReview(id=question.id, reason=str(mark.detail)[:1000]))
            elif isinstance(mark, BaseException):
                raise mark
            else:
                analysis.grades.append(mark)
        if service_errors and not analysis.grades:
            raise service_errors[0]
        analysis.review_items = list({item.id: item for item in analysis.review_items}.values())
        if analysis.review_items:
            analysis.reason = (
                f"Đã chấm được {len(analysis.grades)}/{len(analysis.questions)} câu; "
                "các câu còn lại cần bạn kiểm tra."
            ) if analysis.grades else analysis.review_items[0].reason
        else:
            analysis.total = sum(mark.points for mark in analysis.grades)
            analysis.state = "graded"
        notes = list(dict.fromkeys(page.reading_note for page in analysis.pages if page.reading_note))
        if notes:
            analysis.reason = (analysis.reason + " " if analysis.reason else "") + "Kết quả chỉ áp dụng cho phần nội dung đã đọc đầy đủ. " + " ".join(notes)
    except ReviewRequired as exc:
        analysis.reason = str(exc)
        try:
            AI_STAGE.set("cham-trac-nghiem")
            await grade_readable_choices(analysis)
        except ReviewRequired:
            pass
    except ValueError:
        analysis.reason = "Dữ liệu nhận diện, đáp án hoặc barem chưa hợp lệ để chấm."
    attach_confidence(analysis, evidence)
    return analysis
