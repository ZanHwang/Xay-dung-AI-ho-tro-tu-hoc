"""Personalisation from grading (G5, 02/12/2026): each wrong or partly right
question gets a topic and a kind of mistake (cheap AI calls after the grading);
the learner does the missed questions again, topic by topic (16/12/2026), and
can make a quiz on a topic."""
import json
import logging
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field

from app.ai.llm import llm_manager
from app.ai.stage import AI_STAGE
from app.config import settings
from app.models.exam import ExamSubmission
from app.models.exam_mistake import ExamMistake
from app.schemas.exam import AnalysisOut

log = logging.getLogger(__name__)

ERROR_TYPES = {
    "tinh_toan": "Tính toán sai",
    "khai_niem": "Hiểu sai kiến thức",
    "doc_de": "Đọc sai / hiểu sai đề",
    "thieu_buoc": "Thiếu bước, thiếu ý",
    "trinh_bay": "Trình bày, diễn đạt",
    "khac": "Khác",
}


# ExamMistake.done: the learner put it right ("skipped" is dealt with, not put right)
FIXED = ("right", "understood")

# The tagger is asked about this many questions at a time: a long answer is cut
# off at max_tokens and lost, and one lost answer must not lose the whole paper.
TAGGED_AT_ONCE = 15

# G 7.2: an old mistake counts less in the ranking - half as much after 30 days
HALF_LIFE_DAYS = 30
_NOT_WORD = re.compile(r"[\W_]+", re.UNICODE)


def topic_key(topic: str) -> str:
    """G 7.3: names that differ only in punctuation, spaces or case are one
    topic ("Tích phân - diện tích" = "tích phân: diện tích")."""
    return " ".join(_NOT_WORD.sub(" ", unicodedata.normalize("NFC", topic).casefold()).split())


def _name(items) -> str:
    """The spelling of a topic used most often (the latest one on a tie)."""
    counts = Counter(item.topic for item in items)
    return max(counts, key=lambda name: (counts[name], -next(i for i, item in enumerate(items) if item.topic == name)))


# "Số oxi hóa - hợp chất": the topic, then the part of it. "Oxi hóa - khử" is
# one name, not a topic and a part.
_PART = re.compile(r"\s+[-–—]\s+(?!khử\b)|:\s+", re.IGNORECASE)


def _grouped(rows) -> list[tuple[str, list]]:
    """The mistakes by broad topic: (name, mistakes). Topics with the same
    beginning become one ("Số oxi hóa - calcium", "Số oxi hóa - nitrogen" ->
    "Số oxi hóa"); one alone keeps its full name."""
    heads = {row.topic: _PART.split(row.topic, maxsplit=1)[0].strip() for row in rows}
    members: dict[str, set[str]] = defaultdict(set)
    for topic, head in heads.items():
        members[topic_key(head)].add(topic_key(topic))
    groups: dict[str, list] = defaultdict(list)
    for row in rows:
        head = topic_key(heads[row.topic])
        groups[head if len(members[head]) > 1 else topic_key(row.topic)].append(row)
    return [
        (_name(items) if len({topic_key(item.topic) for item in items}) == 1
         else Counter(heads[item.topic] for item in items).most_common(1)[0][0], items)
        for items in groups.values()
    ]


def _marks(prompt: str) -> tuple[str, frozenset[str]]:
    """What tells a question apart: its digits in order and its words."""
    text = re.sub(r"\\[a-z]+", " ", unicodedata.normalize("NFKC", prompt).casefold())
    text = re.sub(r"[\\${}_^]", "", text)
    return "".join(re.findall(r"\d", text)), frozenset(re.findall(r"[^\W\d_]+", text))


# The same paper photographed again reads nearly the same: 58-100% of its
# questions found in the other reading, 0% between different papers (measured
# 15/12/2026 on 13 readings of 4 papers).
SAME_PAPER = 0.5


def _same_paper(old: list, new: list) -> bool:
    by_digits = defaultdict(list)
    for digits, words in new:
        by_digits[digits].append(words)
    found = sum(
        any(len(words & other) >= 0.6 * len(words | other) for other in by_digits[digits]) for digits, words in old if words
    )
    return bool(old) and found >= SAME_PAPER * len(old)


def graded_papers(db, user_id: UUID) -> list[tuple[UUID, datetime, dict]]:
    """The learner's papers, latest first: (id, handed in at, analysis)."""
    rows = (db.query(ExamSubmission.id, ExamSubmission.created_at, ExamSubmission.analysis)
            .filter(ExamSubmission.user_id == user_id).order_by(ExamSubmission.created_at.desc()).all())
    papers = [(row.id, row.created_at, json.loads(row.analysis)) for row in rows]
    return [paper for paper in papers if paper[2].get("grades")]


def replaced_papers(papers, keep: UUID | None = None) -> set[UUID]:
    """Papers handed in again later (the same questions): only the latest
    grading of a paper counts. `keep` is counted in place of its other versions."""
    kept, replaced = [], set()
    for paper_id, _, analysis in sorted(papers, key=lambda paper: paper[0] != keep):  # the others still latest first
        marks = [_marks(question["prompt"]) for question in analysis.get("questions", [])]
        if any(_same_paper(marks, newer) for newer in kept):
            replaced.add(paper_id)
        else:
            kept.append(marks)
    return replaced


def _weight(items, now: datetime) -> float:
    return sum(0.5 ** (max((now - item.created_at).total_seconds(), 0) / 86400 / HALF_LIFE_DAYS) for item in items)


class TaggedMistake(BaseModel):
    id: str = Field(max_length=48)
    topic: str = Field(min_length=1, max_length=120)
    error_type: str
    summary: str = Field(default="", max_length=300)


class TaggedMistakes(BaseModel):
    mistakes: list[TaggedMistake] = Field(default_factory=list, max_length=50)


def missed(analysis: AnalysisOut) -> list:
    """The grades of questions not fully right."""
    return [grade for grade in analysis.grades if grade.points < grade.max_points]


def known_topics(db, user_id: UUID, limit: int = 40) -> list[str]:
    """The learner's topics so far, most used first (B3: the tagger reuses them)."""
    rows = (db.query(ExamMistake).filter(ExamMistake.user_id == user_id)
            .order_by(ExamMistake.created_at.desc()).all())
    groups: dict[str, list] = defaultdict(list)
    for row in rows:
        groups[topic_key(row.topic)].append(row)
    ordered = sorted(groups.values(), key=lambda items: -len(items))
    return [_name(items) for items in ordered[:limit]]


async def tag_mistakes(analysis: AnalysisOut, known: list[str] | None = None) -> list[TaggedMistake]:
    """Topic and kind of mistake of each missed question; [] when there is none
    or the AI cannot say (personalisation must never fail a grading)."""
    grades, known = missed(analysis), list(known or [])
    out: list[TaggedMistake] = []
    for start in range(0, len(grades), TAGGED_AT_ONCE):
        tagged = await _tag_some(analysis, grades[start:start + TAGGED_AT_ONCE], known)
        out += tagged
        known += [topic for topic in dict.fromkeys(item.topic for item in tagged) if topic not in known]
    return out


async def _tag_some(analysis: AnalysisOut, grades: list, known: list[str]) -> list[TaggedMistake]:
    questions = {q.id: q for q in analysis.questions}
    answers = {answer.id: answer for answer in analysis.answers}

    def seen(grade) -> dict:
        question, answer = questions.get(grade.id), answers.get(grade.id)
        item = {"id": grade.id, "question": (question.prompt if question else "")[:600]}
        if question and question.options:
            # what was picked says what went wrong; "does not match the key" does not
            item |= {
                "options": {label: text[:200] for label, text in question.options.items()},
                "chosen": answer.selected_options if answer else [], "right": grade.correct_options,
            }
        else:
            item |= {"answer": (answer.text if answer else "")[:600], "feedback": grade.feedback[:500]}
        return item | {"blank": bool(answer and answer.status == "blank"), "correction": grade.correction[:500]}

    data = [seen(grade) for grade in grades]
    prompt = (
        "Với mỗi câu học sinh làm sai hoặc chưa đủ dưới đây, ghi chủ đề kiến thức ngắn gọn (2-6 từ, tiếng Việt, "
        "ví dụ \"Tích phân - diện tích hình phẳng\"; là phần kiến thức chung cần ôn, không đưa tên chất, công thức "
        "hay con số riêng của câu vào tên) và loại lỗi chính, chọn đúng một trong: "
        + ", ".join(f"{key} ({label})" for key, label in ERROR_TYPES.items())
        + ". summary: một câu nêu lỗi cụ thể. Câu trắc nghiệm: so phương án đã chọn (chosen) với phương án đúng (right) "
        "để nói học sinh nhầm gì, ví dụ nhầm dấu, nhầm hai khái niệm, đọc sót chữ \"không đúng\" của đề; "
        "câu bỏ trống (blank) thì chỉ ghi là bỏ trống. Chỉ dựa vào dữ liệu, không giải lại. "
        + (("Nếu câu thuộc một chủ đề đã có dưới đây thì dùng lại ĐÚNG tên đó, chỉ đặt tên mới khi không chủ đề nào hợp: "
            + json.dumps(known, ensure_ascii=False) + ". ") if known else "")
        + 'Trả JSON {"mistakes":[{"id":"1","topic":"...","error_type":"tinh_toan","summary":"..."}]}.\n'
        "Dữ liệu:\n" + json.dumps(data, ensure_ascii=False)
    )
    AI_STAGE.set("phan-loai-loi")
    try:
        answer = await llm_manager.generate(prompt, temperature=0.0, max_tokens=1500, model=settings.openai_model)
        start, end = answer.find("{"), answer.rfind("}")
        tagged = TaggedMistakes.model_validate_json(answer[start:end + 1]).mistakes
    except Exception:  # noqa: BLE001 - personalisation must never fail a grading
        log.warning("Mistakes of a graded paper could not be tagged", exc_info=True)
        return []
    wanted = {grade.id for grade in grades}
    out = {}
    for item in tagged:
        if item.id in wanted and item.id not in out:
            out[item.id] = item.model_copy(update={
                "error_type": item.error_type if item.error_type in ERROR_TYPES else "khac",
                "topic": " ".join(item.topic.split())[:120],
            })
    return list(out.values())


def save_mistakes(db, user_id: UUID, submission_id: UUID, tagged: list[TaggedMistake]) -> None:
    """The mistakes of one paper, replacing those of an earlier grading of it;
    what the learner did with a question stays."""
    earlier = db.query(ExamMistake).filter(ExamMistake.submission_id == submission_id)
    done = {row.question_id: row.done for row in earlier}
    earlier.delete()
    db.add_all(ExamMistake(
        user_id=user_id, submission_id=submission_id, question_id=item.id,
        topic=item.topic, error_type=item.error_type, summary=item.summary, done=done.get(item.id),
    ) for item in tagged)


def ranked_topics(rows) -> list[tuple[str, list]]:
    """The mistakes by topic, the topic to work on first on top: older
    mistakes count less (G 7.2: half as much after HALF_LIFE_DAYS)."""
    now = datetime.utcnow()
    return sorted(_grouped(rows), key=lambda group: (-_weight(group[1], now), -len(group[1])))


def _question(row, handed_in: datetime, analysis: dict) -> dict | None:
    """A missed question with all that is needed to do it again: what was
    asked, what the learner answered, the right answer and why. None when the
    paper no longer says it was missed (graded again meanwhile)."""
    def find(part: str) -> tuple[int, dict]:
        return next(((n, item) for n, item in enumerate(analysis.get(part, [])) if item["id"] == row.question_id), (0, {}))

    position, question = find("questions")
    _, grade = find("grades")
    _, answer = find("answers")
    if not question or not grade or Decimal(str(grade["points"])) >= Decimal(str(grade["max_points"])):
        return None
    return {
        "id": row.id, "question_id": row.question_id, "submission_id": row.submission_id, "handed_in_at": handed_in,
        "position": position, "prompt": question["prompt"], "options": question.get("options", {}),
        "several": bool(question.get("allows_multiple_options")) or len(grade.get("correct_options", [])) > 1,
        "right": grade.get("correct_options", []), "solution": grade["correction"], "feedback": grade["feedback"],
        "unsure": grade.get("confidence") == "low",
        "blank": answer.get("status") == "blank", "picked": answer.get("selected_options", []), "answer": answer.get("text", ""),
    }


def questions_to_redo(db, user_id: UUID) -> dict:
    """"Câu cần làm lại": the missed questions the learner has not dealt with
    yet, by topic, and how many were put right. A paper handed in again
    counts once, with its latest grading."""
    papers = graded_papers(db, user_id)
    replaced = replaced_papers(papers)
    current = {paper_id: (at, analysis) for paper_id, at, analysis in papers if paper_id not in replaced}
    rows = db.query(ExamMistake).filter(ExamMistake.user_id == user_id).order_by(ExamMistake.created_at.desc()).all()
    shown = {}
    for row in rows:
        if row.submission_id in current and (question := _question(row, *current[row.submission_id])):
            shown[row.id] = question
    rows = [row for row in rows if row.id in shown]
    left = [row for row in rows if row.done is None]
    return {
        "left": len(left),
        "fixed": sum(row.done in FIXED for row in rows),
        "topics": [{
            "topic": name,
            # the latest paper first, its questions in the paper's order
            "questions": sorted((shown[row.id] for row in items),
                                key=lambda item: (-item["handed_in_at"].timestamp(), item["position"])),
        } for name, items in ranked_topics(left)],
    }


def paper_mistakes(db, user_id: UUID, submission_id: UUID, replaced: set[UUID] = frozenset()) -> list[dict]:
    """P1: the mistakes found in one paper, each with how many times the
    learner has got its topic wrong in all papers but the `replaced` ones
    (this one included)."""
    rows = db.query(ExamMistake).filter(ExamMistake.user_id == user_id).all()
    rows = [row for row in rows if row.submission_id not in replaced]
    return [{
        "question_id": row.question_id, "topic": name, "error_type": row.error_type,
        "summary": row.summary, "times": len(items),
    } for name, items in _grouped(rows) for row in items if row.submission_id == submission_id]
