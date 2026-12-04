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
    for options in (
        ["1", "2", "Cả A và B", "3"], ["1", "2", "3", "Tất cả các đáp án trên"], ["x", "y", "z", "Cả hai đều sai"],
        ["Không có nghiệm", "Một nghiệm", "Hai nghiệm", "Có thể là tất cả các trường hợp trên"],
        ["1", "2", "3", "Đáp án A sai"], ["1", "2", "A, C", "4"], ["1", "2", "3", "Không có đáp án nào đúng"],
        ["1", "2", "3", "Các phương án nêu trên"],
    ):
        question = dict(QUESTION, options=options, correct_answer=2)
        assert shuffle_options(question, random.Random(1)) is question, options


# Options the generator wrote (measured 02/12/2026) that were kept in order by
# mistake: their a, b, c, A, D are variables, not option letters.
FORMULA_OPTIONS = (
    ["-b/2a", "b/2a", "c/a", "-c/a"],
    ["a(x - r)²", "a(x + r)²", "a(x - b/2a)²", "a(x + b/2a)²"],
    ["(0, a)", "(0, b)", "(0, c)", "(0, -c)"],
    ["Góc giữa hai cạnh a và b", "Góc đối diện cạnh c", "Góc vuông", "Góc giữa cạnh a và cạnh c"],
    ["a và b", "a và c", "b và c", "a và n"],
    ["A + C = B", "A + B = C", "A - B = C", "A + B = A"],
    ["F = ma", "F = mv", "F = m/a", "F = p/t"],
    ["D = b^2 - 4ac", "D = 4ab - c^2", "D = a^2 + b^2 + c^2", "D = b^2 + 4ac"],
    ["Khi Δ > 0", "Khi Δ = 0", "Khi Δ < 0", "Khi a = 0"],
    ["Tổng của hai góc bằng góc còn lại", "Ba cạnh phải bằng nhau", "Một cạnh lớn hơn hai cạnh còn lại",
     "Tất cả các cạnh phải bằng nhau"],
)


def test_variables_in_formulas_do_not_stop_the_shuffle():
    for options in FORMULA_OPTIONS:
        question = dict(QUESTION, options=options, correct_answer=0, explanation="Chọn a = 2 thì đáp án A đúng.")
        moved = {tuple(shuffle_options(question, random.Random(seed))["options"]) for seed in range(10)}
        assert len(moved) > 1, options


def test_a_lowercase_variable_in_the_explanation_is_not_relabelled():
    question = dict(QUESTION, options=FORMULA_OPTIONS[6], correct_answer=0, explanation="Chọn a = 2 thì đáp án A đúng.")
    for seed in range(10):
        shuffled = shuffle_options(question, random.Random(seed))
        letter = "ABCD"[shuffled["correct_answer"]]
        assert shuffled["explanation"] == f"Chọn a = 2 thì đáp án {letter} đúng."


def test_scanned_pages_are_read_with_the_ocr_model(monkeypatch):
    seen = {}

    async def fake_call(prompt, image, **kwargs):
        seen.update(kwargs)
        return ("chữ", "stop") if kwargs.get("with_finish") else "chữ"

    monkeypatch.setattr(vision, "_call", fake_call)
    assert asyncio.run(vision.ocr_page(b"png")) == "chữ"
    assert seen["model"] == settings.ocr_model == "gpt-4o"
