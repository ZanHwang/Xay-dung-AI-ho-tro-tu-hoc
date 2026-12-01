import calendar
from datetime import datetime, timedelta
from typing import Optional, Tuple
from uuid import UUID

import bcrypt
from jose import JWTError, jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import User

# OAuth2 scheme
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")

# A chain of /auth/refresh calls keeps a session alive while the user is
# active; it ends this long after the sign-in it started from.
SESSION_MAX_AGE = timedelta(days=30)

# bcrypt reads at most 72 bytes of a password. passlib (used before) cut
# longer ones off silently; doing the same keeps every stored hash valid.
_BCRYPT_MAX_BYTES = 72


def _password_bytes(password: str) -> bytes:
    return password.encode("utf-8")[:_BCRYPT_MAX_BYTES]


def hash_password(password: str) -> str:
    """Hash a password using bcrypt ($2b$, 12 rounds - the format passlib wrote)."""
    return bcrypt.hashpw(_password_bytes(password), bcrypt.gensalt(rounds=12)).decode("ascii")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a password against its hash."""
    try:
        return bcrypt.checkpw(_password_bytes(plain_password), hashed_password.encode("ascii"))
    except (ValueError, TypeError):
        return False


def timestamp(moment: datetime) -> int:
    """Seconds since the epoch for a naive UTC datetime."""
    return calendar.timegm(moment.utctimetuple())


def create_access_token(
    data: dict, expires_delta: Optional[timedelta] = None, auth_time: Optional[int] = None,
) -> str:
    """Create a JWT access token. `iat` lets a password change reject tokens
    issued before it; `auth_time` is the sign-in the session started from."""
    now = datetime.utcnow()
    to_encode = data.copy()
    to_encode.update({
        "exp": now + (expires_delta or timedelta(minutes=settings.access_token_expire_minutes)),
        "iat": timestamp(now),
        "auth_time": auth_time if auth_time is not None else timestamp(now),
    })
    return jwt.encode(to_encode, settings.secret_key, algorithm=settings.algorithm)


def decode_token(token: str) -> Optional[dict]:
    """Decode and verify a JWT token."""
    try:
        return jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
    except JWTError:
        return None


def get_current_session(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> Tuple[User, dict]:
    """The signed-in user and their token's claims.

    A plain `def`: FastAPI runs it on a worker thread, so the user lookup
    never stalls the event loop (and every other request) while the
    database is slow or waking up."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Phiên đăng nhập không hợp lệ. Hãy đăng nhập lại.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    payload = decode_token(token)
    if payload is None:
        raise credentials_exception

    user_id = payload.get("sub")
    if user_id is None:
        raise credentials_exception

    try:
        user = db.query(User).filter(User.id == UUID(user_id)).first()
    except ValueError:
        raise credentials_exception

    if user is None:
        raise credentials_exception

    # A password change ends every session issued before it.
    changed = getattr(user, "password_changed_at", None)
    if changed is not None:
        issued = payload.get("iat")
        if not isinstance(issued, (int, float)) or issued < timestamp(changed):
            raise credentials_exception

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tài khoản đã bị khóa."
        )

    return user, payload


def get_current_user(session: Tuple[User, dict] = Depends(get_current_session)) -> User:
    """Get current user from JWT token."""
    return session[0]
