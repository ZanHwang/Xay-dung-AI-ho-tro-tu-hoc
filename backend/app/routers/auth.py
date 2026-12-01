from datetime import datetime
from typing import Tuple

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from app.database import get_db
from app.schemas.user import (
    ForgotPassword, PasswordChange, PasswordReset, UserCreate, UserResponse, UserUpdate, Token, normalize_email,
)
from app.services.auth_service import AuthService
from app.services.mailer import mail_ready
from app.services.password_reset_service import create_reset_token, reset_password, send_reset_email
from app.utils.background import spawn
from app.utils.rate_limit import auth_limiter, client_ip
from app.utils.security import SESSION_MAX_AGE, get_current_session, get_current_user, timestamp
from app.models import User

router = APIRouter()


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(user_data: UserCreate, request: Request, db: Session = Depends(get_db)):
    """
    Register a new user (at most SIGNUPS_PER_IP new accounts per address per hour).
    """
    ip = client_ip(request)
    auth_limiter.before_signup(ip)
    user = AuthService(db).create_user(user_data)
    auth_limiter.signed_up(ip)
    return user


@router.post("/login", response_model=Token)
def login(request: Request, form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    """
    Login with email and password. Returns JWT access token.
    Too many attempts from one address, or too many wrong passwords for one
    email, answer 429 for a while (app/utils/rate_limit.py).
    """
    email = normalize_email(form_data.username)
    auth_limiter.before_login(client_ip(request), email)
    auth_service = AuthService(db)
    try:
        user = auth_service.authenticate_user(email, form_data.password)
    except HTTPException as exc:
        if exc.status_code == status.HTTP_401_UNAUTHORIZED:
            auth_limiter.login_failed(email)
        raise
    auth_limiter.login_succeeded(email)
    return auth_service.create_token(user)


# The same answer whether or not the email has an account.
RESET_SENT = "Nếu email này có tài khoản TuHoc, bạn sẽ nhận được thư hướng dẫn trong vài phút. Hãy xem cả mục Spam."


@router.post("/forgot-password")
async def forgot_password(data: ForgotPassword, request: Request, db: Session = Depends(get_db)):
    """Email a single-use link to set a new password (password_reset_service.py).
    The answer and its timing do not say whether the email has an account:
    the email is sent in the background."""
    if not mail_ready():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Chưa bật gửi email đặt lại mật khẩu. Hãy báo quản trị viên.")
    if auth_limiter.before_reset_request(client_ip(request), data.email):
        found = await run_in_threadpool(create_reset_token, db, data.email)
        if found is not None:
            spawn(send_reset_email(*found))
    return {"message": RESET_SENT}


@router.post("/reset-password")
def reset_password_route(data: PasswordReset, request: Request, db: Session = Depends(get_db)):
    """Set a new password with a link from the email. Every earlier session
    stops working; the user signs in again."""
    auth_limiter.before_reset(client_ip(request))
    reset_password(db, data.token, data.new_password)
    return {"message": "Đã đặt mật khẩu mới. Hãy đăng nhập lại."}


@router.post("/refresh", response_model=Token)
def refresh_token(session: Tuple[User, dict] = Depends(get_current_session), db: Session = Depends(get_db)):
    """
    Exchange a still-valid token for a fresh one (sliding session): the
    frontend calls this while the user is active, so they are only logged out
    after a full token lifetime of inactivity, not mid-session. A chain of
    refreshes ends SESSION_MAX_AGE after the sign-in it started from.
    """
    user, payload = session
    now = timestamp(datetime.utcnow())
    auth_time = payload.get("auth_time")
    if not isinstance(auth_time, (int, float)):
        auth_time = now  # a token from before auth_time existed
    if now - auth_time > SESSION_MAX_AGE.total_seconds():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Phiên đăng nhập đã quá hạn. Hãy đăng nhập lại.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return AuthService(db).create_token(user, auth_time=int(auth_time))


@router.post("/logout")
def logout(current_user: User = Depends(get_current_user)):
    """
    Logout current user.
    Note: Client should delete the access token.
    """
    return {"message": "Successfully logged out"}


@router.get("/me", response_model=UserResponse)
def get_current_user_info(current_user: User = Depends(get_current_user)):
    """
    Get current user's information.
    """
    return current_user


@router.put("/me", response_model=UserResponse)
def update_current_user(
    user_update: UserUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Update current user's information.
    """
    if user_update.full_name is not None:
        current_user.full_name = user_update.full_name

    db.commit()
    db.refresh(current_user)
    return current_user


@router.post("/change-password")
def change_password(
    password_change: PasswordChange,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Change current user's password. Sessions issued before the change stop
    working; the token returned keeps this device signed in.
    """
    token = AuthService(db).change_password(
        current_user,
        password_change.old_password,
        password_change.new_password
    )
    return {"message": "Password changed successfully", **token}
