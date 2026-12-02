from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, String, Text

from app.database import Base


class ExamKeyCache(Base):
    """An answer key the AI worked out for one question (cost step C3,
    02/12/2026), shared by every learner: the same question - same wording,
    same options - is not solved again. Keyed by the SHA-256 of the
    question's normalised content (exam_grading.question_fingerprint); only
    keys the AI made itself, never a learner's uploaded official key."""

    __tablename__ = "exam_key_cache"

    fingerprint = Column(String(64), primary_key=True)
    key = Column(Text, nullable=False)  # GradingKey JSON
    used_count = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    last_used_at = Column(DateTime, nullable=True)
