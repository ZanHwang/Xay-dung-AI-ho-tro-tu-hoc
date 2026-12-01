from datetime import datetime
from uuid import uuid4

from sqlalchemy import Column, DateTime, ForeignKey, Integer, LargeBinary, String, Text
from sqlalchemy.types import Uuid

from app.database import Base


class ExamSubmission(Base):
    __tablename__ = "exam_submissions"
    # Databases made before 01/12/2026 also hold the unused class columns
    # `assignment_id` and `official` (classes and teachers were removed).
    __table_args__ = {"info": {"explicit_install": True}}

    id = Column(Uuid, primary_key=True, default=uuid4)
    user_id = Column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(160), nullable=False)
    analysis = Column(Text, nullable=False)
    revision = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class ExamFile(Base):
    __tablename__ = "exam_files"
    __table_args__ = {"info": {"explicit_install": True}}

    id = Column(Uuid, primary_key=True, default=uuid4)
    submission_id = Column(Uuid, ForeignKey("exam_submissions.id", ondelete="CASCADE"), nullable=False, index=True)
    role = Column(String(16), nullable=False)
    position = Column(Integer, nullable=False)
    name = Column(String(255), nullable=False)
    media_type = Column(String(32), nullable=False)
    # The file lives in storage (R2) under storage_key. `content` only holds
    # files saved before that (migrate_exam_files.py moves them out).
    storage_key = Column(String(255), nullable=True)
    content = Column(LargeBinary, nullable=True)
