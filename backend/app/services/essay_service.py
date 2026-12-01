"""Essay (bài tự luận) grading by rubric (barem), ported from tu-hoc-rag-v2.

- `parse_rubric`: accept a list [{criterion, max}] or a multi-line string
  like "Ý 1 - 2đ\\nÝ 2 - 3đ".
- `grade`: the same grader as written exam answers (exam_grading.grade_question):
  every point above 0 must quote the essay verbatim, the scores follow the
  barem's criteria one by one, and an unusable answer is never saved.
"""
import asyncio
import json
import math
import re
import unicodedata
from decimal import Decimal
from typing import Any, List, Optional
from uuid import UUID

from sqlalchemy.orm import Session
from fastapi import HTTPException
from app.models import Essay, Subject
from app.schemas.exam import Criterion, GradingKey, Question, RecognizedAnswer
from app.services.essay_arithmetic import grade_calculation
from app.services.exam_grading import ReviewRequired, grade_question

# The shared grader's limits (schemas/exam.py): at most 12 criteria, points in
# hundredths, a question worth at most 100.
MAX_CRITERIA = 12
MAX_TOTAL = 100
# What one "Chấm bài này" may send to the AI (the page counts the same).
# The essay limit is the grader's own (RecognizedAnswer.text).
LIMITS = {"prompt": (5000, "Đề bài"), "rubric": (3000, "Barem"), "essay": (16000, "Bài làm")}


def check_lengths(prompt: str, rubric: Any, essay: str) -> None:
    rubric_text = rubric if isinstance(rubric, str) else json.dumps(rubric, ensure_ascii=False, default=str)
    for field, value in (("prompt", prompt), ("rubric", rubric_text), ("essay", essay)):
        limit, name = LIMITS[field]
        if len(value.strip()) > limit:
            raise HTTPException(422, f"{name} tối đa {limit:,} ký tự (hiện có {len(value.strip()):,}).".replace(",", "."))


def criterion_key(name: str) -> str:
    return unicodedata.normalize("NFC", " ".join(name.split())).casefold()


def parse_rubric(rubric: Any) -> List[dict]:
    """Parse every criterion; never discard bad lines or invent a default rubric."""
    if isinstance(rubric, str):
        items = []
        for line in rubric.splitlines():
            if not line.strip():
                continue
            match = re.fullmatch(
                r"\s*(.+?)\s*[-:]\s*([+-]?\d+(?:[.,]\d+)?)\s*(?:điểm|đ)?\s*",
                line, flags=re.IGNORECASE,
            )
            if not match:
                raise ValueError("Invalid rubric line")
            items.append({"criterion": match[1], "max": match[2].replace(",", ".")})
        rubric = items
    if not isinstance(rubric, list) or not rubric:
        raise ValueError("A nonempty rubric is required")
    parsed = []
    seen = set()
    for item in rubric:
        if not isinstance(item, dict) or not isinstance(item.get("criterion"), str):
            raise ValueError("A criterion name is required")
        name = item["criterion"].strip()
        key = criterion_key(name)
        maximum = item.get("max")
        if not key or key in seen or isinstance(maximum, bool):
            raise ValueError("Invalid or duplicate criterion")
        maximum = float(maximum)
        if not math.isfinite(maximum) or maximum <= 0 or Decimal(str(maximum)) != Decimal(str(maximum)).quantize(Decimal("0.01")):
            raise ValueError("Invalid maximum points")
        seen.add(key)
        parsed.append({"criterion": name, "max": maximum})
    if len(parsed) > MAX_CRITERIA or not math.isfinite(sum(item["max"] for item in parsed)):
        raise ValueError("Invalid total points")
    if sum(Decimal(str(item["max"])) for item in parsed) > MAX_TOTAL:
        raise ValueError("Total points too large")
    return parsed


def validated_rubric(rubric: Any) -> list[dict]:
    try:
        return parse_rubric(rubric)
    except (TypeError, ValueError, OverflowError):
        pass
    raise HTTPException(
        422, "Barem cần 1–12 tiêu chí, tên không trùng, điểm là số dương (tối đa 2 chữ số thập phân) "
        "và tổng không quá 100. Mỗi dòng nhập theo dạng: Tên tiêu chí - số điểm.",
    )


class EssayService:
    def __init__(self, db: Session):
        self.db = db

    # -- grading core -------------------------------------------------------

    async def _grade_one(self, prompt: str, rubric: List[dict], essay_text: str):
        """Return (scores, total, overall, mode, correction)."""
        calculation = grade_calculation(prompt, rubric, essay_text)
        if calculation is not None:
            score = calculation["score"]
            overall = "Kết quả đúng." if score else "Kết quả chưa đúng."
            return [calculation], score, overall, "calculation", ""

        # The essay is the answer itself (already text, nothing to read), so
        # it goes straight to the grader the written exam answers use.
        question = Question(
            id="1", prompt=prompt,
            max_points=sum((Decimal(str(item["max"])) for item in rubric), Decimal(0)),
        )
        key = GradingKey(
            id="1", solution="Chấm theo barem.",
            rubric=[Criterion(label=item["criterion"], max_points=Decimal(str(item["max"]))) for item in rubric],
        )
        answer = RecognizedAnswer(id="1", status="answered", text=essay_text)
        try:
            grade = await grade_question(question, answer, key, "ai", asyncio.Semaphore(1))
        except ReviewRequired as exc:
            raise HTTPException(503, f"{exc} Hãy thử chấm lại.") from exc
        scores = [
            {
                "criterion": item["criterion"],
                "score": float(mark.points),
                "max": item["max"],
                "quote": mark.quote[:300],
                "feedback": mark.feedback,
            }
            for item, mark in zip(rubric, grade.criteria)
        ]
        total = round(sum(score["score"] for score in scores), 2)
        return scores, total, grade.feedback, "llm", grade.correction

    # -- single-essay grade + store ----------------------------------------

    async def grade_essay(
        self,
        user_id: UUID,
        subject_id: Optional[UUID],
        class_id: Optional[UUID],
        prompt: str,
        rubric: Any,
        essay_text: str,
    ) -> dict:
        if not (essay_text or "").strip():
            raise HTTPException(status_code=400, detail="Bài làm trống")
        if not (prompt or "").strip():
            raise HTTPException(status_code=400, detail="Thiếu đề bài")
        check_lengths(prompt, rubric, essay_text)

        if subject_id is not None:
            subject = self.db.query(Subject).filter(
                Subject.id == subject_id, Subject.user_id == user_id).first()
            if not subject:
                raise HTTPException(status_code=404, detail="Không tìm thấy môn học")

        parsed_rubric = validated_rubric(rubric)
        max_total = sum(r["max"] for r in parsed_rubric)
        scores, total, overall, mode, correction = await self._grade_one(prompt, parsed_rubric, essay_text)

        essay = Essay(
            subject_id=subject_id,
            user_id=user_id,
            class_id=class_id,
            prompt=prompt,
            rubric=json.dumps(parsed_rubric, ensure_ascii=False),
            essay=essay_text,
            total=total,
            max_total=max_total,
            feedback=json.dumps(
                {"scores": scores, "overall": overall, "correction": correction}, ensure_ascii=False),
            status="graded",
        )
        self.db.add(essay)
        self.db.commit()
        self.db.refresh(essay)

        return {
            "essay_id": essay.id,
            "scores": scores,
            "total": total,
            "max_total": max_total,
            "overall": overall,
            "mode": mode,
        }

    # -- list -------------------------------------------------------------

    def list_for_user(self, user_id: UUID, class_id: Optional[UUID] = None) -> List[dict]:
        q = self.db.query(Essay).filter(Essay.user_id == user_id)
        if class_id:
            q = q.filter(Essay.class_id == class_id)
        rows = q.order_by(Essay.created_at.desc()).all()
        return [self._out(e) for e in rows]

    def _out(self, e: Essay) -> dict:
        def _loads(s):
            try:
                return json.loads(s) if s else None
            except (TypeError, ValueError):
                return s
        return {
            "id": e.id,
            "subject_id": e.subject_id,
            "class_id": e.class_id,
            "prompt": e.prompt,
            "rubric": _loads(e.rubric),
            "essay": e.essay,
            "total": e.total,
            "max_total": e.max_total,
            "feedback": _loads(e.feedback),
            "status": e.status,
            "created_at": e.created_at,
        }
