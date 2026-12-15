"""A page reading that runs on to its token cap (seen 02/12/2026: one page of
a 6-page exam repeated itself up to 12 000 tokens and the whole submission
failed with 503) now marks only that page unreadable."""
import asyncio
import json

import pytest

from app.ai import vision
from app.ai.errors import AITruncatedError
from app.config import settings
from app.services import exam_grading
from app.services.exam_uploads import ExamPage
from tests.test_processing_limits import openai


def test_a_structured_answer_cut_at_the_cap_raises_truncated(monkeypatch):
    state = openai(monkeypatch, vision, [(200, {"choices": [{"message": {"content": "{\"text\": \"lặp lặp"}, "finish_reason": "length"}]})])
    monkeypatch.setattr(settings, "exam_vision_model", "gpt-4o")
    with pytest.raises(AITruncatedError):
        asyncio.run(vision.exam_json("Đọc trang", b"jpeg"))
    assert json.loads(state["requests"][0].content)["max_tokens"] == 12000
    assert len(state["requests"]) == 1  # not retried as if the service failed


def test_page_readings_use_the_lower_cap_and_one_runaway_page_stays_alone(monkeypatch):
    caps = []

    async def fake(prompt, image=None):
        caps.append(vision.EXAM_TOKENS.get())
        if image == b"runaway":
            raise AITruncatedError("cut")
        return json.dumps({"readable": True, "verification": "verified", "text": "Câu 1. 2 + 2 = 4", "choices": []})

    monkeypatch.setattr(exam_grading, "exam_json", fake)
    monkeypatch.setattr(settings, "exam_handwriting_enabled", True)
    pages = [ExamPage("answer", "a.jpg", 1, b"ok"), ExamPage("answer", "b.jpg", 1, b"runaway")]
    readings = asyncio.run(exam_grading.read_pages(pages, asyncio.Semaphore(2)))
    assert [r.readable for r in readings] == [True, False]
    assert set(caps) == {exam_grading.PAGE_READ_TOKENS}
    assert vision.EXAM_TOKENS.get() == 12000  # the lower cap does not leak out of the page tasks
