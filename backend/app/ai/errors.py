"""Errors shared by the OpenAI clients (embeddings, vision)."""
from typing import Optional

import httpx

QUOTA_MESSAGE = "Tài khoản AI đã hết hạn mức (OpenAI). Vui lòng báo quản trị viên."
AUTH_MESSAGE = "Khóa AI (OpenAI) không hợp lệ. Vui lòng báo quản trị viên."


UNAVAILABLE_MESSAGE = "AI đang quá tải hoặc tạm thời không trả lời được. Bạn thử lại sau ít phút."
MISSING_KEY_MESSAGE = "Chưa cấu hình khóa AI (OPENAI_API_KEY). Vui lòng báo quản trị viên."


class AIServiceError(RuntimeError):
    """The AI service is unavailable, rather than the input being unreadable."""


class AIAccountError(AIServiceError):
    """The OpenAI account itself cannot serve calls (no quota left, bad key):
    retrying is pointless, and every following call fails the same way."""


class AITruncatedError(AIServiceError):
    """The answer was cut at its length limit - seen 02/12/2026 when a page
    reading fell into repeating itself up to 12 000 tokens. It is about that
    input (one page), not the service: the caller treats it as unreadable."""


class AIUnavailableError(AIServiceError):
    """A text answer could not be produced even after retrying (rate limit,
    OpenAI outage, timeout, broken response). Worth trying again later."""

    def __init__(self, message: str = UNAVAILABLE_MESSAGE):
        super().__init__(message)


def account_error(response: httpx.Response) -> Optional[AIAccountError]:
    """The account problem behind this response, if it is one.

    OpenAI answers 429 both for "too many calls, wait a moment" and for
    "insufficient_quota" (out of credit) - only the error code tells them apart.
    """
    if response.status_code == 401:
        return AIAccountError(AUTH_MESSAGE)
    if response.status_code == 429:
        try:
            error = response.json().get("error") or {}
        except Exception:
            return None
        if error.get("code") == "insufficient_quota" or error.get("type") == "insufficient_quota":
            return AIAccountError(QUOTA_MESSAGE)
    return None
