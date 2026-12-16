"""G 5.1: quiz questions asking the same thing in other words are dropped."""
import asyncio
from types import SimpleNamespace

from app.services import quiz_service
from app.services.near_duplicate import THRESHOLD, is_repeat, same_answer, similarity
from app.services.quiz_service import QuizService
from tests.near_duplicate_pairs import DIFFERENT, REPEATS


def test_the_calibration_pairs_are_told_apart():
    caught = sum(is_repeat(b[0], b[1], [a]) for a, b in REPEATS)
    flagged = sum(is_repeat(b[0], b[1], [a]) for a, b in DIFFERENT)
    assert caught == len(REPEATS) and flagged == 0


def test_wording_alone_is_not_enough():
    # "tỉ lệ thuận" / "tỉ lệ nghịch": very similar words, a different question
    a, b = DIFFERENT[1]
    assert similarity(a[0], b[0]) >= THRESHOLD
    assert not is_repeat(b[0], b[1], [a])
    assert not is_repeat(b[0], None, [(a[0], None)])  # unknown answers never match


def test_a_minus_sign_makes_a_different_answer():
    maximum = ("Hàm số y = x³ - 3x đạt cực đại tại điểm nào?", "x = -1")
    assert not is_repeat("Hàm số y = x³ - 3x đạt cực tiểu tại điểm nào?", "x = 1", [maximum])
    assert not same_answer("-2", "2") and not same_answer("3 - x", "3 + x")
    assert same_answer("x = -1", "x = \u22121") and same_answer("3-x", "3 - x.")
    assert same_answer("Phan-xi-păng", "Phan xi păng")  # a hyphen is not a minus sign


def test_a_reworded_question_is_dropped_before_the_check(monkeypatch):
    checked = []

    async def generate_quiz(**kwargs):
        return [
            {"question_text": "Trong hệ SI, lực có đơn vị đo là gì?", "options": ["Niutơn (N)", "Jun", "Oát", "Pa"],
             "correct_answer": 0},
            {"question_text": "Đơn vị đo của công trong hệ SI là gì?", "options": ["Niutơn", "Jun (J)", "Oát", "Pa"],
             "correct_answer": 1},
            {"question_text": "Lực có đơn vị đo là gì trong hệ SI?", "options": ["Jun", "Niutơn (N)", "Oát", "Pa"],
             "correct_answer": 1},
        ]

    async def verify(subject, topic, candidates, context):
        checked.extend(c["question_text"] for c in candidates)
        return [{"ok": True} for _ in candidates]

    monkeypatch.setattr(quiz_service.llm_manager, "generate_quiz", generate_quiz)
    monkeypatch.setattr(quiz_service.llm_manager, "verify_quiz_questions", verify)
    earlier = [("Đơn vị đo của lực trong hệ SI là gì?", "Niutơn (N)")]
    out = asyncio.run(QuizService(None)._generate_verified_ai_questions(
        SimpleNamespace(name="Vật lý"), None, 3, "medium", set(), "", earlier,
    ))
    assert checked == ["Đơn vị đo của công trong hệ SI là gì?"]
    assert [q["question_text"] for q in out] == checked
