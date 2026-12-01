from datetime import datetime
from typing import Optional
from sqlalchemy.orm import Session
from app.models import User
from app.schemas.user import UserCreate, normalize_email
from app.utils.security import hash_password, verify_password, create_access_token
from fastapi import HTTPException, status


class AuthService:
    def __init__(self, db: Session):
        self.db = db

    def get_user_by_email(self, email: str) -> Optional[User]:
        """Get user by email (case and surrounding spaces ignored)."""
        return self.db.query(User).filter(User.email == normalize_email(email)).first()

    def create_user(self, user_data: UserCreate) -> User:
        """Create a new user."""
        # Check if email already exists
        existing_user = self.get_user_by_email(user_data.email)
        if existing_user:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email này đã được đăng ký."
            )

        # Validate passwords match
        if user_data.password != user_data.confirm_password:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Mật khẩu nhập lại chưa khớp."
            )

        # Create user (role defaults to "student"; "teacher" unlocks
        # class creation + exam assignments).
        db_user = User(
            email=normalize_email(user_data.email),
            hashed_password=hash_password(user_data.password),
            full_name=user_data.full_name,
            role=getattr(user_data, "role", "student") or "student",
        )
        self.db.add(db_user)
        self.db.commit()
        self.db.refresh(db_user)
        return db_user

    def authenticate_user(self, email: str, password: str) -> User:
        """Authenticate user with email and password."""
        user = self.get_user_by_email(email)
        if not user or not verify_password(password, user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Email hoặc mật khẩu không đúng.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Tài khoản đã bị khóa."
            )

        return user

    def create_token(self, user: User, auth_time: Optional[int] = None) -> dict:
        """Create access token for user. `auth_time` carries a refreshed
        session's original sign-in forward."""
        access_token = create_access_token(
            data={"sub": str(user.id), "email": user.email}, auth_time=auth_time,
        )
        return {"access_token": access_token, "token_type": "bearer"}

    def change_password(self, user: User, old_password: str, new_password: str) -> dict:
        """Change user's password. Every session issued before now stops
        working; the returned token keeps this device signed in."""
        if not verify_password(old_password, user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Mật khẩu hiện tại không đúng."
            )

        user.hashed_password = hash_password(new_password)
        # Whole seconds: a token's `iat` is whole seconds, and the new token
        # issued below (same second) must still be accepted.
        user.password_changed_at = datetime.utcnow().replace(microsecond=0)
        self.db.commit()
        return self.create_token(user)
