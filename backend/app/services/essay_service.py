"""Essay (bài tự luận) grading by rubric (barem), ported from tu-hoc-rag-v2.

- `parse_rubric`: accept a list [{criterion, max}] or a multi-line string
  like "Ý 1 - 2đ\\nÝ 2 - 3đ".
- `grade`: ask the LLM to score strictly against the barem.
- Batch variant grades every pending essay in a class (teacher).
"""
import json
import math
import re
import unicodedata
from typing import Any, List, Optional
from uuid import UUID

from sqlalchemy.orm import Session
from fastapi import HTTPException
from app.models import Essay, Subject, User
from app.services.essay_arithmetic import grade_calculation


def criterion_key(name: str) -> str:
    return unicodedata.normalize("NFC", " ".join(name.split())).casefold()


def evidence_text(text: str) -> str:
    return unicodedata.normalize("NFC", " ".join(text.split()))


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
        if not math.isfinite(maximum) or maximum <= 0:
            raise ValueError("Invalid maximum points")
        seen.add(key)
        parsed.append({"criterion": name, "max": maximum})
    if not math.isfinite(sum(item["max"] for item in parsed)):
        raise ValueError("Invalid total points")
    return parsed


def validated_rubric(rubric: Any) -> list[dict]:
    try:
        return parse_rubric(rubric)
    except (TypeError, ValueError, OverflowError):
        pass
    raise HTTPException(
        422, "Barem cần ít nhất một tiêu chí, tên không trùng và điểm là số dương hợp lệ. "
        "Mỗi dòng nhập theo dạng: Tên tiêu chí - số điểm.",
    )


class EssayService:
    def __init__(self, db: Session):
        self.db = db

    # -- grading core -------------------------------------------------------

    async def _grade_one(self, prompt: str, rubric: List[dict], essay_text: str):
        """Return (scores, total, overall, mode) — shared by single + batch."""
        calculation = grade_calculation(prompt, rubric, essay_text)
        if calculation is not None:
            score = calculation["score"]
            overall = "Kết quả đúng." if score else "Kết quả chưa đúng."
            return [calculation], score, overall, "calculation"

        from app.ai.llm import llm_manager
        parsed = await llm_manager.grade_essay(prompt, json.dumps(rubric, ensure_ascii=False), essay_text)
        if (
            isinstance(parsed, dict)
            and isinstance(parsed.get("scores"), list)
            and len(parsed["scores"]) == len(rubric)
            and all(isinstance(score, dict) for score in parsed["scores"])
        ):
            by_criterion = {}
            expected = {criterion_key(item["criterion"]) for item in rubric}
            for score in parsed["scores"]:
                name = score.get("criterion")
                if not isinstance(name, str):
                    break
                key = criterion_key(name)
                if key not in expected or key in by_criterion:
                    break
                by_criterion[key] = score
            if by_criterion.keys() != expected:
                raise HTTPException(503, "AI chưa trả đủ điểm theo đúng tiêu chí. Hãy thử chấm lại.")
            scores = []
            evidence = evidence_text(essay_text)
            for r in rubric:
                s = by_criterion[criterion_key(r["criterion"])]
                raw_score = s.get("score")
                if isinstance(raw_score, bool):
                    break
                try:
                    score_val = float(raw_score)
                except (TypeError, ValueError, OverflowError):
                    break
                if not (0 <= score_val <= r["max"]):
                    break
                quote = s.get("quote", "")
                if not isinstance(quote, str):
                    break
                normalized_quote = evidence_text(quote)
                if (score_val > 0 and not normalized_quote) or (
                    normalized_quote and normalized_quote not in evidence
                ):
                    break
                scores.append({
                    "criterion": r["criterion"],
                    "score": score_val,
                    "max": r["max"],
                    "quote": quote[:300],
                    "feedback": str(s.get("feedback") or ""),
                })
            if len(scores) == len(rubric):
                total = round(sum(s["score"] for s in scores), 2)
                return scores, total, str(parsed.get("overall", "")).strip(), "llm"
        raise HTTPException(503, "AI chưa trả điểm hợp lệ. Hãy thử chấm lại.")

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

        if subject_id is not None:
            subject = self.db.query(Subject).filter(
                Subject.id == subject_id, Subject.user_id == user_id).first()
            if not subject:
                raise HTTPException(status_code=404, detail="Không tìm thấy môn học")

        parsed_rubric = validated_rubric(rubric)
        max_total = sum(r["max"] for r in parsed_rubric)
        scores, total, overall, mode = await self._grade_one(prompt, parsed_rubric, essay_text)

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
                {"scores": scores, "overall": overall}, ensure_ascii=False),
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

    # -- batch grading (teacher) ------------------------------------------

    async def grade_batch(
        self,
        teacher_id: UUID,
        class_id: UUID,
        prompt: str,
        rubric: Any,
    ) -> dict:
        from app.models import ClassRoom, Enrollment
        room = (
            self.db.query(ClassRoom)
            .filter(ClassRoom.id == class_id, ClassRoom.teacher_id == teacher_id)
            .first()
        )
        if not room:
            raise HTTPException(status_code=404, detail="Không tìm thấy lớp hoặc không phải lớp của bạn")

        parsed_rubric = validated_rubric(rubric)
        max_total = sum(r["max"] for r in parsed_rubric)

        # The class's students (teacher auto-enrolls themselves; grade everyone
        # enrolled who has a pending essay).
        pending = (
            self.db.query(Essay)
            .join(Enrollment, Enrollment.user_id == Essay.user_id)
            .filter(
                Enrollment.class_id == class_id,
                Essay.class_id == class_id,
                Essay.status == "pending",
            )
            .all()
        )
        if not pending:
            return {"graded": 0, "total": 0, "average": 0}

        graded = 0
        running = 0.0
        for e in pending:
            scores, total, overall, _mode = await self._grade_one(prompt, parsed_rubric, e.essay)
            e.total = total
            e.max_total = max_total
            e.feedback = json.dumps(
                {"scores": scores, "overall": overall}, ensure_ascii=False)
            e.status = "graded"
            graded += 1
            running += total
        self.db.commit()
        return {
            "graded": graded,
            "total": len(pending),
            "average": round(running / graded, 2) if graded else 0,
        }

    # -- list -------------------------------------------------------------

    def pending_for_class(self, class_id: UUID, teacher_id: UUID) -> List[dict]:
        """The class's pending essays, tagged with the student's name - only
        for the class's own teacher (they hold students' full essay text)."""
        from app.models import ClassRoom, Enrollment
        room = (
            self.db.query(ClassRoom)
            .filter(ClassRoom.id == class_id, ClassRoom.teacher_id == teacher_id)
            .first()
        )
        if not room:
            raise HTTPException(status_code=404, detail="Không tìm thấy lớp hoặc không phải lớp của bạn")
        rows = (
            self.db.query(Essay, User)
            .join(Enrollment, Enrollment.user_id == Essay.user_id)
            .join(User, User.id == Essay.user_id)
            .filter(Enrollment.class_id == class_id, Essay.class_id == class_id, Essay.status == "pending")
            .order_by(Essay.created_at.asc())
            .all()
        )
        return [
            {
                "id": e.id,
                "student": u.full_name,
                "prompt": e.prompt,
                "essay": e.essay,
                "status": e.status,
                "created_at": e.created_at,
            }
            for e, u in rows
        ]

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
