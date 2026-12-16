"""Personalisation from grading (G5, 02/12/2026): each wrong or partly right
question gets a topic and a kind of mistake (one cheap AI call per paper);
the learner sees which topics and kinds of mistakes keep coming back, and can
make a quiz on a topic."""
import json
import logging
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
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


def _grouped(rows) -> list[tuple[str, list, list[str]]]:
    """The mistakes by broad topic: (name, mistakes, parts of the topic).
    Topics with the same beginning become one ("Số oxi hóa - calcium",
    "Số oxi hóa - nitrogen" -> "Số oxi hóa"); one alone keeps its full name."""
    split = {}
    members: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        if row.topic not in split:
            head, *rest = _PART.split(row.topic, maxsplit=1)
            split[row.topic] = (head.strip(), rest[0].strip() if rest else "")
            members[topic_key(head)].add(topic_key(row.topic))
    groups: dict[str, list] = defaultdict(list)
    for row in rows:
        head = topic_key(split[row.topic][0])
        groups[head if len(members[head]) > 1 else topic_key(row.topic)].append(row)
    out = []
    for items in groups.values():
        if len({topic_key(item.topic) for item in items}) == 1:
            out.append((_name(items), items, []))
            continue
        parts: dict[str, list[str]] = defaultdict(list)
        for item in items:
            if part := split[item.topic][1]:
                parts[topic_key(part)].append(part)
        ordered = sorted(parts.values(), key=lambda names: -len(names))
        out.append((Counter(split[item.topic][0] for item in items).most_common(1)[0][0], items, [names[0] for names in ordered]))
    return out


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


def replaced_papers(db, user_id: UUID, keep: UUID | None = None) -> set[UUID]:
    """Papers handed in again later (the same questions): only the latest
    grading of a paper counts. `keep` is counted in place of its other versions."""
    rows = (db.query(ExamSubmission.id, ExamSubmission.analysis).filter(ExamSubmission.user_id == user_id)
            .order_by(ExamSubmission.created_at.desc()).all())
    rows.sort(key=lambda row: row.id != keep)  # `keep` first, the others still latest first
    kept, replaced = [], set()
    for submission_id, raw in rows:
        analysis = json.loads(raw)
        if not analysis.get("grades"):
            continue  # not graded (yet): takes nobody's place
        marks = [_marks(question["prompt"]) for question in analysis.get("questions", [])]
        if any(_same_paper(marks, newer) for newer in kept):
            replaced.add(submission_id)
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
    grades = missed(analysis)
    if not grades:
        return []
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
    """The mistakes of one paper, replacing those of an earlier grading of it."""
    db.query(ExamMistake).filter(ExamMistake.submission_id == submission_id).delete()
    db.add_all(ExamMistake(
        user_id=user_id, submission_id=submission_id, question_id=item.id,
        topic=item.topic, error_type=item.error_type, summary=item.summary,
    ) for item in tagged)


def mistakes_summary(db, user_id: UUID, recent: int = 10, replaced: set[UUID] = frozenset()) -> dict:
    """Topics and kinds of mistakes that keep coming back, without those of
    the `replaced` papers. Topics are ranked by their mistakes with older ones
    counting less (G 7.2: half as much after HALF_LIFE_DAYS); the plain count
    is shown too."""
    rows = db.query(ExamMistake).filter(ExamMistake.user_id == user_id).order_by(ExamMistake.created_at.desc()).all()
    rows = [row for row in rows if row.submission_id not in replaced]
    now = datetime.utcnow()
    topics = sorted((
        {
            "topic": name,
            "parts": parts,
            "count": len(items),
            "weight": round(_weight(items, now), 3),
            "papers": len({item.submission_id for item in items}),
            "last_at": items[0].created_at,
            "error_types": dict(Counter(item.error_type for item in items).most_common()),
        }
        for name, items, parts in _grouped(rows)
    ), key=lambda item: (-item["weight"], -item["count"], -item["last_at"].timestamp()))
    return {
        "total": len(rows),
        "error_types": [
            {"type": key, "label": ERROR_TYPES.get(key, key), "count": count}
            for key, count in Counter(row.error_type for row in rows).most_common()
        ],
        "topics": topics,
        "recent": [{
            "submission_id": row.submission_id, "question_id": row.question_id, "topic": row.topic,
            "error_type": row.error_type, "summary": row.summary, "created_at": row.created_at,
        } for row in rows[:recent]],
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
    } for name, items, _ in _grouped(rows) for row in items if row.submission_id == submission_id]
