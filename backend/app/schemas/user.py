from pydantic import BaseModel, EmailStr, Field, field_validator
from typing import Optional
from uuid import UUID
from datetime import datetime


def normalize_email(email: str) -> str:
    """One spelling per address: `A@Gmail.com ` signs in to `a@gmail.com`."""
    return (email or "").strip().lower()


class UserBase(BaseModel):
    email: EmailStr
    full_name: str = Field(..., min_length=1, max_length=255)

    @field_validator("email", mode="before")
    @classmethod
    def _normalize_email(cls, value):
        return normalize_email(value) if isinstance(value, str) else value


# One rule wherever a password is chosen: signing up, changing it, setting a
# new one from the emailed link (8–100, as the pages ask). Signing in checks
# no length, so an older 6–7 character password still works.
PASSWORD_MIN, PASSWORD_MAX = 8, 100


class UserCreate(UserBase):
    password: str = Field(..., min_length=PASSWORD_MIN, max_length=PASSWORD_MAX)
    confirm_password: str

    def validate_passwords_match(self):
        if self.password != self.confirm_password:
            raise ValueError("Passwords do not match")
        return self


class UserResponse(BaseModel):
    id: UUID
    email: str
    full_name: str
    role: str = "student"
    is_active: bool
    created_at: datetime

    class Config:
        from_attributes = True


class UserUpdate(BaseModel):
    full_name: Optional[str] = Field(None, min_length=1, max_length=255)


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class ForgotPassword(BaseModel):
    email: EmailStr

    @field_validator("email", mode="before")
    @classmethod
    def _normalize_email(cls, value):
        return normalize_email(value) if isinstance(value, str) else value


class PasswordReset(BaseModel):
    token: str = Field(..., min_length=20, max_length=200)
    new_password: str = Field(..., min_length=PASSWORD_MIN, max_length=PASSWORD_MAX)


class PasswordChange(BaseModel):
    old_password: str
    new_password: str = Field(..., min_length=PASSWORD_MIN, max_length=PASSWORD_MAX)
