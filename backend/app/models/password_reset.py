from datetime import datetime
from uuid import uuid4

from sqlalchemy import Column, DateTime, ForeignKey, String
from sqlalchemy.types import Uuid

from app.database import Base


class PasswordResetToken(Base):
    """One "forgot password" link. Only the SHA-256 of the secret in the link
    is kept, so a copy of the database cannot be used to reset passwords.
    A token works once, for RESET_TOKEN_MINUTES (password_reset_service.py)."""

    __tablename__ = "password_reset_tokens"

    id = Column(Uuid, primary_key=True, default=uuid4)
    user_id = Column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = Column(String(64), nullable=False, unique=True)
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
