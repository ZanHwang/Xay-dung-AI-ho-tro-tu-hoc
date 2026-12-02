"""Checked quiz questions get their options shuffled (the generator puts the
right answer mostly first); scanned pages are read with the OCR model."""
import asyncio
import random
from collections import Counter

from app.ai import vision
from app.config import settings
from app.services.quiz_service import shuffle_options

QUESTION = {
    "question_text": "Đơn vị của gia tốc là",
    "options": ["m/s²", "m/s", "m²/s", "s/m"],
    "correct_answer": 0,
    "explanation": "Đáp án A đúng: gia tốc đo bằng m/s², không phải phương án B (m/s).",
}


def test_the_right_option_follows_the_shuffle():
    for seed in range(20):
        shuffled = shuffle_options(QUESTION, random.Random(seed))
        assert sorted(shuffled["options"]) == sorted(QUESTION["options"])
        assert shuffled["options"][shuffled["correct_answer"]] == "m/s²"
        a = "ABCD"[shuffled["correct_answer"]]
        b = "ABCD"[shuffled["options"].index("m/s")]
        assert shuffled["explanation"] == f"Đáp án {a} đúng: gia tốc đo bằng m/s², không phải phương án {b} (m/s)."
    assert QUESTION["options"][0] == "m/s²"  # the input is not changed


def test_positions_spread_out():
    positions = Counter(shuffle_options(QUESTION, random.Random(seed))["correct_answer"] for seed in range(400))
    assert set(positions) == {0, 1, 2, 3}
    assert max(positions.values()) < 160  # no position takes the bulk (uniform: 100)


def test_order_kept_when_an_option_points_at_others():
    for options in (["1", "2", "Cả A và B", "3"], ["1", "2", "3", "Tất cả các đáp án trên"], ["x", "y", "z", "Cả hai đều sai"]):
        question = dict(QUESTION, options=options, correct_answer=2)
        assert shuffle_options(question, random.Random(1)) is question


def test_scanned_pages_are_read_with_the_ocr_model(monkeypatch):
    seen = {}

    async def fake_call(prompt, image, **kwargs):
        seen.update(kwargs)
        return ("chữ", "stop") if kwargs.get("with_finish") else "chữ"

    monkeypatch.setattr(vision, "_call", fake_call)
    assert asyncio.run(vision.ocr_page(b"png")) == "chữ"
    assert seen["model"] == settings.ocr_model == "gpt-4o"
