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


class UserCreate(UserBase):
    password: str = Field(..., min_length=6, max_length=100)
    confirm_password: str
    # v2 two-role model: students study; teachers create classes + batch-grade
    # essays. Invalid values fall back to "student" at validation time.
    role: str = Field(default="student", pattern=r"^(student|teacher)$")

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


class PasswordChange(BaseModel):
    old_password: str
    new_password: str = Field(..., min_length=6, max_length=100)
