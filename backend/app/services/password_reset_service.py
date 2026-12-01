"""Forgot password: a single-use link sent by email.

- The link holds a random secret (`secrets.token_urlsafe`); only its SHA-256
  is stored. It works once, for RESET_TOKEN_MINUTES.
- Asking for a link answers the same whether the email has an account or not,
  and the mail is sent in the background, so neither the answer nor its timing
  says which emails are registered.
- Setting the new password sets `password_changed_at`: every session issued
  before stops working (utils/security.py), like changing the password.
"""
import hashlib
import html
import logging
import secrets
from datetime import datetime, timedelta
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.config import settings
from app.models import User
from app.models.password_reset import PasswordResetToken
from app.schemas.user import normalize_email
from app.services.mailer import MailError, send_email
from app.utils.security import hash_password

RESET_TOKEN_MINUTES = 30
INVALID_LINK = "Link đặt lại mật khẩu không đúng, đã dùng rồi hoặc đã hết hạn. Hãy yêu cầu link mới."
log = logging.getLogger(__name__)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def reset_link(token: str) -> str:
    return f"{settings.frontend_url.rstrip('/')}/reset-password?token={token}"


def create_reset_token(db: Session, email: str) -> Optional[tuple[str, str]]:
    """(email, secret) for an active account, after voiding its earlier
    unused links; None when there is no such account."""
    user = db.query(User).filter(User.email == normalize_email(email)).first()
    if user is None or not user.is_active:
        return None
    now = datetime.utcnow()
    db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now)
    )
    token = secrets.token_urlsafe(32)
    db.add(PasswordResetToken(
        user_id=user.id, token_hash=token_hash(token), expires_at=now + timedelta(minutes=RESET_TOKEN_MINUTES),
    ))
    db.commit()
    return user.email, token


async def send_reset_email(email: str, token: str) -> None:
    """Background: mail the link. Failures are logged without the link."""
    link = reset_link(token)
    text = (
        "Xin chào,\n\n"
        "Bạn (hoặc ai đó) vừa yêu cầu đặt lại mật khẩu TuHoc cho email này.\n"
        f"Mở link sau trong {RESET_TOKEN_MINUTES} phút để đặt mật khẩu mới (link chỉ dùng được 1 lần):\n\n"
        f"{link}\n\n"
        "Nếu bạn không yêu cầu, hãy bỏ qua thư này: mật khẩu của bạn vẫn giữ nguyên.\n\n"
        "TuHoc"
    )
    safe = html.escape(link, quote=True)
    body = (
        "<p>Xin chào,</p>"
        "<p>Bạn (hoặc ai đó) vừa yêu cầu đặt lại mật khẩu <b>TuHoc</b> cho email này.</p>"
        f'<p><a href="{safe}">Đặt mật khẩu mới</a> (dùng được 1 lần, trong {RESET_TOKEN_MINUTES} phút)</p>'
        f"<p>Nếu nút không mở được, chép link này vào trình duyệt:<br>{safe}</p>"
        "<p>Nếu bạn không yêu cầu, hãy bỏ qua thư này: mật khẩu của bạn vẫn giữ nguyên.</p>"
        "<p>TuHoc</p>"
    )
    try:
        await send_email(email, "Đặt lại mật khẩu TuHoc", body, text)
    except MailError as exc:
        log.warning("Password reset email not sent: %s", exc)


def reset_password(db: Session, token: str, new_password: str) -> None:
    now = datetime.utcnow()
    row = db.query(PasswordResetToken).filter(PasswordResetToken.token_hash == token_hash(token)).first()
    if row is None or row.used_at is not None or row.expires_at < now:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, INVALID_LINK)
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, INVALID_LINK)
    user.hashed_password = hash_password(new_password)
    # Tokens' `iat` is whole seconds. Unlike change_password (which hands this
    # device a new token), nothing issued so far may survive - not even a
    # session started in this same second: round up to the next second.
    user.password_changed_at = now.replace(microsecond=0) + timedelta(seconds=1)
    db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now)
    )
    db.commit()
