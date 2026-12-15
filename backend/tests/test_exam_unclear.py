"""A question that cannot have been read right is held for the learner, never
marked wrong (measured on bo-4 02/12/2026: a small photo made options read the
same, and "trắc nghiệm nhiều phương án lựa chọn" was taken for "choose
several", so a right answer was marked wrong). The other questions are still
graded."""
import asyncio
import json
from decimal import Decimal

import pytest

from app.schemas.exam import AnalysisOut, PageReading, Question, RecognizedAnswer
from app.services import exam_grading
from tests.test_exams import exam_db  # noqa: F401 - fixture

HEADING = "PHẦN I. Câu trắc nghiệm nhiều phương án lựa chọn. Thí sinh trả lời từ câu 1 đến câu 2."


@pytest.mark.parametrize("text, several", [
    (HEADING, False),
    ("Mỗi câu hỏi thí sinh chỉ chọn một phương án.", False),
    ("Chọn tất cả phương án đúng.", True),
    ("Câu này có thể có nhiều đáp án đúng.", True),
    ("Select all that apply.", True),
])
def test_several_answers_only_when_the_paper_says_so_in_words(text, several):
    assert bool(exam_grading.MULTI_SELECT.search(text)) is several


def question(qid, options, several=False):
    return Question(id=qid, prompt=f"Câu {qid}", max_points=Decimal(5), options=options, allows_multiple_options=several)


def test_the_ai_cannot_turn_a_single_answer_paper_into_choose_several(monkeypatch):
    async def model(prompt, image=None):
        assert prompt.startswith("Xác định cấu trúc")
        return json.dumps({"complete": True, "questions": [
            {"id": "I.1", "prompt": "Tính 1+1.", "options": {"A": "1", "B": "2"}, "allows_multiple_options": True},
            {"id": "I.2", "prompt": "Tính 2+2.", "options": {"A": "4", "B": "5"}, "allows_multiple_options": True},
        ]})

    monkeypatch.setattr(exam_grading, "exam_json", model)
    analysis = AnalysisOut(pages=[PageReading(role="exam", file="de.jpg", page=1, readable=True,
                                              text=HEADING + "\nCâu 1. Tính 1+1. A. 1 B. 2\nCâu 2. Tính 2+2. A. 4 B. 5")])
    questions = asyncio.run(exam_grading.read_questions(analysis))
    assert [q.allows_multiple_options for q in questions] == [False, False]


def test_two_options_read_the_same_hold_only_that_question():
    held = exam_grading.unclear_options([
        question("I.4", {"A": "$S = \\int_a^b |f-g| dx$.", "B": "x", "C": "$S = \\int_a^b |f-g| dx$", "D": "y"}),
        question("I.3", {"A": "1", "B": "2", "C": "3", "D": "4"}),
    ])
    assert list(held) == ["I.4"] and "A và C" in held["I.4"] and "đọc đề" in held["I.4"]


def test_a_held_question_is_not_solved_nor_marked_and_the_others_are_graded(monkeypatch):
    questions = [question("I.1", {"A": "1", "B": "2"}), question("I.2", {"A": "4", "B": "4."})]
    solved_for = []

    async def read_questions(analysis):
        return questions

    async def read_answers(analysis):
        analysis.answers = [RecognizedAnswer(id=q.id, status="answered", selected_options=["B"]) for q in questions]
        return analysis.answers

    async def build_keys(analysis, held=None, evidence=None):
        solved_for.extend(q.id for q in analysis.questions)
        from app.schemas.exam import GradingKey
        return {"I.1": (GradingKey(id="I.1", correct_options=["B"], solution="2"), "ai")}

    async def grade_question(q, answer, key, source, limiter):
        from app.schemas.exam import QuestionGrade
        return QuestionGrade(id=q.id, points=q.max_points, max_points=q.max_points, correct_options=key.correct_options,
                             feedback="Đúng.", correction="", source=source)

    monkeypatch.setattr(exam_grading, "read_questions", read_questions)
    monkeypatch.setattr(exam_grading, "read_answers", read_answers)
    monkeypatch.setattr(exam_grading, "build_keys", build_keys)
    monkeypatch.setattr(exam_grading, "grade_question", grade_question)
    analysis = asyncio.run(exam_grading.analyze_submission([], page_readings=[
        PageReading(role="exam", file="de.jpg", page=1, readable=True, text="đề"),
        PageReading(role="answer", file="bai.jpg", page=1, readable=True, text="bài"),
    ]))
    assert solved_for == ["I.1"]
    assert [g.id for g in analysis.grades] == ["I.1"]
    assert [r.id for r in analysis.review_items] == ["I.2"] and "giống hệt" in analysis.review_items[0].reason
    assert analysis.state == "needs_review" and "điểm" not in analysis.reason


def test_an_ai_key_with_several_answers_where_one_is_asked_holds_that_question_only(monkeypatch):
    async def model(prompt, image=None):
        if prompt.startswith("Tự giải"):
            return json.dumps({"complete": True, "keys": [
                {"id": "I.1", "correct_options": ["A", "C"], "solution": "A và C đều đúng."},
                {"id": "I.2", "correct_options": ["B"], "solution": "B."},
                {"id": "I.3", "correct_options": ["A"], "solution": "A."},
            ]})
        assert prompt.startswith("Kiểm chứng độc lập")
        return json.dumps({"complete": True, "choices": [
            {"id": "I.1", "correct_options": ["A", "C"]}, {"id": "I.2", "correct_options": ["B"]},
            {"id": "I.3", "correct_options": ["B"]},  # the second solving disagrees
        ]})

    monkeypatch.setattr(exam_grading, "exam_json", model)
    options = {"A": "1", "B": "2", "C": "3", "D": "4"}
    analysis = AnalysisOut(questions=[question("I.1", options), question("I.2", options), question("I.3", options)],
                           pages=[PageReading(role="exam", file="de.jpg", page=1, readable=True, text="đề")])
    held = {}
    keys = asyncio.run(exam_grading.build_keys(analysis, held))
    assert list(keys) == ["I.2"]
    assert set(held) == {"I.1", "I.3"}
    assert "nhiều phương án cùng đúng (A và C)" in held["I.1"] and "chưa thống nhất" in held["I.3"]


def test_history_says_how_many_questions_are_right_not_a_score(exam_db, monkeypatch):
    from tests.test_exams import account, model_response, uploads
    from app.install_exam_schema import install_exam_schema
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    monkeypatch.setattr(exam_grading, "exam_json", model_response(full_grade=True))
    body = client.post("/api/exams/submissions", files=uploads(False), headers=auth).json()
    item, = client.get("/api/exams/history", headers=auth).json()
    graded = sum(1 for g in body["analysis"]["grades"] if Decimal(g["points"]) >= Decimal(g["max_points"]))
    assert item["question_count"] == len(body["analysis"]["questions"]) and item["correct_count"] == graded


def structure_model(complete, unclear):
    async def model(prompt, image=None):
        assert prompt.startswith("Xác định cấu trúc")
        return json.dumps({"complete": complete, "reason": "Thiếu hình vẽ cần thiết để giải một số câu.", "unclear": unclear,
                           "questions": [
                               {"id": "I.1", "prompt": "Tính 1+1.", "options": {"A": "1", "B": "2"}},
                               {"id": "I.7", "prompt": "Dựa vào đồ thị…", "options": {"A": "x", "B": "y"}},
                           ]})
    return model


def exam_analysis():
    return AnalysisOut(pages=[PageReading(role="exam", file="de.jpg", page=1, readable=True,
                                          text="Câu 1. Tính 1+1. A. 1 B. 2\nCâu 7. Dựa vào đồ thị… A. x B. y")])


def test_one_question_missing_its_graph_is_held_and_the_paper_still_goes_on(monkeypatch):
    monkeypatch.setattr(exam_grading, "exam_json", structure_model(False, [{"id": "I.7", "reason": "thiếu đồ thị."}]))
    analysis = exam_analysis()
    questions = asyncio.run(exam_grading.read_questions(analysis))
    assert [q.id for q in questions] == ["I.1", "I.7"]
    item, = analysis.review_items
    assert item.id == "I.7" and "thiếu đồ thị" in item.reason


def test_a_paper_with_nothing_solvable_still_stops(monkeypatch):
    unclear = [{"id": "I.1", "reason": "mờ."}, {"id": "I.7", "reason": "thiếu đồ thị."}]
    monkeypatch.setattr(exam_grading, "exam_json", structure_model(False, unclear))
    with pytest.raises(exam_grading.ReviewRequired):
        asyncio.run(exam_grading.read_questions(exam_analysis()))
    monkeypatch.setattr(exam_grading, "exam_json", structure_model(False, []))
    with pytest.raises(exam_grading.ReviewRequired):
        asyncio.run(exam_grading.read_questions(exam_analysis()))


def test_exam_calls_ask_for_the_same_answer_every_time(monkeypatch):
    from app.ai import vision
    seen = {}

    async def call(prompt, image=None, *args, **kwargs):
        seen.update(kwargs)
        return "{}"

    monkeypatch.setattr(vision, "_call", call)
    asyncio.run(vision.exam_json("x"))
    assert seen["temperature"] == 0.0
