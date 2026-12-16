from datetime import datetime
from uuid import uuid4

from sqlalchemy import Column, DateTime, ForeignKey, String, Text
from sqlalchemy.types import Uuid

from app.database import Base


class ExamMistake(Base):
    """One question a learner got wrong or partly right in a graded paper,
    with its topic and kind of mistake (personalisation G5, 02/12/2026).
    Replaced when the same paper is graded again."""

    __tablename__ = "exam_mistakes"

    id = Column(Uuid, primary_key=True, default=uuid4)
    user_id = Column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    # No foreign key: the exam tables are installed separately (install_exam_schema).
    submission_id = Column(Uuid, nullable=False, index=True)
    question_id = Column(String(48), nullable=False)
    topic = Column(String(120), nullable=False)
    error_type = Column(String(20), nullable=False)
    summary = Column(Text, nullable=False, default="")
    # What the learner did with it in "Câu cần làm lại": "right" (answered
    # right), "understood" (a written one), "skipped"; NULL = still to do.
    # Added to an existing database by app/migrate_exam_mistakes.py.
    done = Column(String(12), nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
