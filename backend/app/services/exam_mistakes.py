"""Personalisation from grading (G5, 02/12/2026): each wrong or partly right
question gets a topic and a kind of mistake (one cheap AI call per paper);
the learner sees which topics and kinds of mistakes keep coming back, and can
make a quiz on a topic."""
import json
import logging
from collections import Counter, defaultdict
from uuid import UUID

from pydantic import BaseModel, Field

from app.ai.llm import llm_manager
from app.ai.stage import AI_STAGE
from app.config import settings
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
    rows = db.query(ExamMistake.topic).filter(ExamMistake.user_id == user_id).all()
    return [topic for topic, _ in Counter(topic for (topic,) in rows).most_common(limit)]


async def tag_mistakes(analysis: AnalysisOut, known: list[str] | None = None) -> list[TaggedMistake]:
    """Topic and kind of mistake of each missed question; [] when there is none
    or the AI cannot say (personalisation must never fail a grading)."""
    grades = missed(analysis)
    if not grades:
        return []
    questions = {q.id: q for q in analysis.questions}
    data = [{
        "id": grade.id,
        "question": (questions[grade.id].prompt if grade.id in questions else "")[:600],
        "feedback": grade.feedback[:500],
        "correction": grade.correction[:500],
    } for grade in grades]
    prompt = (
        "Với mỗi câu học sinh làm sai hoặc chưa đủ dưới đây, ghi chủ đề kiến thức ngắn gọn (2-6 từ, tiếng Việt, "
        "ví dụ \"Tích phân - diện tích hình phẳng\") và loại lỗi chính, chọn đúng một trong: "
        + ", ".join(f"{key} ({label})" for key, label in ERROR_TYPES.items())
        + ". summary: một câu nêu lỗi cụ thể. Chỉ dựa vào dữ liệu, không giải lại. "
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


def mistakes_summary(db, user_id: UUID, recent: int = 10) -> dict:
    """Topics and kinds of mistakes that keep coming back, most frequent first."""
    rows = db.query(ExamMistake).filter(ExamMistake.user_id == user_id).order_by(ExamMistake.created_at.desc()).all()
    by_topic: dict[str, list[ExamMistake]] = defaultdict(list)
    for row in rows:
        by_topic[row.topic.casefold()].append(row)
    topics = sorted((
        {
            "topic": items[0].topic,
            "count": len(items),
            "papers": len({item.submission_id for item in items}),
            "last_at": items[0].created_at,
            "error_types": dict(Counter(item.error_type for item in items).most_common()),
        }
        for items in by_topic.values()
    ), key=lambda item: (-item["count"], -item["last_at"].timestamp()))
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
