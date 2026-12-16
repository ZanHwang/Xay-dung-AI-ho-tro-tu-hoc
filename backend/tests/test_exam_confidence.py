"""SymPy re-checks an AI multiple-choice key; every conclusion says how sure
it is (02/12/2026)."""
import asyncio
import json
from decimal import Decimal

from app.schemas.exam import AnalysisOut, PageReading, Question, QuestionGrade
from app.services import exam_grading, sympy_check


def test_sympy_finds_the_options_equal_to_the_answer():
    options = {"A": "3/4", "B": "4/3", "C": "0", "D": "2/3"}
    assert sympy_check.matching_options("-Integral(x**2 - 2*x, (x, 0, 2))", options) == {"B"}
    assert sympy_check.matching_options("pi*Integral(sin(x)**2, (x, 0, pi))", {"A": "pi**2/2", "B": "pi/2"}) == {"A"}
    assert sympy_check.matching_options("2^3", {"A": "8", "B": "6"}) == {"A"}


def test_sympy_never_runs_anything_but_maths():
    for text in ['__import__("os").system("x")', "open('f')", "x.__class__", "eval(1)", "lambda: 1", "a" * 400]:
        assert sympy_check.matching_options(text, {"A": "1"}) is None
    assert sympy_check.matching_options("2", {"A": "một nửa"}) is None  # an option that is not a value


def test_sympy_tells_very_small_numbers_apart():
    # Mass of one amu in grams (17/12/2026): every option used to count as equal.
    amu = {"A": "Rational(9109,1000)*10**(-31)", "B": "Rational(1661,1000)*10**(-24)",
           "C": "Rational(9109,1000)*10**(-24)", "D": "Rational(1661,1000)*10**(-22)"}
    assert sympy_check.matching_options("Rational(1661,1000)*10**(-27)*10**3", amu) == {"B"}
    assert sympy_check.matching_options("1.26*10**(-17)", {"C": "-1.26*10**(-17)", "D": "1.26*10**(-17)"}) == {"D"}
    # zero: rounding noise is still zero, in both directions
    assert sympy_check.matching_options("0.1 + 0.2 - 0.3", {"A": "0", "B": "1"}) == {"A"}
    assert sympy_check.matching_options("sin(pi)", {"A": "0", "B": "1"}) == {"A"}


def question(qid):
    return Question(id=qid, prompt=f"Câu {qid}", max_points=Decimal(5), options={"A": "3/4", "B": "4/3"})


def run_build_keys(monkeypatch, sympy_answer):
    async def model(prompt, image=None):
        if prompt.startswith("Tự giải"):
            return json.dumps({"complete": True, "keys": [{"id": "1", "correct_options": ["B"], "solution": "4/3",
                                                            "sympy_answer": sympy_answer,
                                                            "sympy_options": {"A": "3/4", "B": "4/3"}}]})
        return json.dumps({"complete": True, "choices": [{"id": "1", "correct_options": ["B"]}]})

    monkeypatch.setattr(exam_grading, "exam_json", model)
    held, evidence = {}, {}
    analysis = AnalysisOut(questions=[question("1")], pages=[PageReading(role="exam", file="d", page=1, readable=True, text="đề")])
    keys = asyncio.run(exam_grading.build_keys(analysis, held, evidence))
    return keys, held, evidence


def test_a_key_sympy_agrees_with_is_marked_checked(monkeypatch):
    keys, held, evidence = run_build_keys(monkeypatch, "4/3")
    assert "1" in keys and not held and "SymPy" in evidence["1"]
    assert not hasattr(keys["1"][0], "sympy_answer")  # the stored key stays a plain key


def test_a_key_sympy_disagrees_with_is_held(monkeypatch):
    keys, held, _ = run_build_keys(monkeypatch, "3/4")
    assert keys == {} and "SymPy" in held["1"] and "A" in held["1"]


def test_sympy_without_a_conclusion_changes_nothing(monkeypatch):
    keys, held, evidence = run_build_keys(monkeypatch, "5")  # equals no option
    assert "1" in keys and not held and "SymPy" not in evidence["1"]


def grade(qid, options, source="ai"):
    return QuestionGrade(id=qid, points=Decimal(5), max_points=Decimal(5), correct_options=options,
                         feedback="", correction="", source=source)


def test_confidence_is_high_only_for_a_checked_key_on_readings_the_learner_confirmed():
    pages = [PageReading(role="exam", file="d", page=1, readable=True, text="đề", confirmed=True),
             PageReading(role="answer", file="b", page=1, readable=True, text="bài", confirmed=True)]
    analysis = AnalysisOut(pages=pages, grades=[grade("1", ["B"]), grade("2", []), grade("3", [], "official")])
    exam_grading.attach_confidence(analysis, {})
    assert [g.confidence for g in analysis.grades] == ["high", "low", "high"]
    assert "chưa được kiểm chứng" in analysis.grades[1].confidence_notes[0]
    pages[1].confirmed = False
    exam_grading.attach_confidence(analysis, {"2": "Đã tính lại bằng SymPy, khớp đáp án."})
    assert [g.confidence for g in analysis.grades] == ["low", "low", "low"]
    assert "chưa được bạn xác nhận" in analysis.grades[0].confidence_notes[1]


def run_written(monkeypatch, sympy_answer, final):
    async def model(prompt, image=None):
        assert prompt.startswith("Tự giải")
        return json.dumps({"complete": True, "keys": [{"id": "1", "correct_options": [], "solution": "v0 = 10 m/s",
                                                        "rubric": [{"label": "Kết quả", "max_points": 5}],
                                                        "sympy_answer": sympy_answer, "sympy_options": {"final": final}}]})

    monkeypatch.setattr(exam_grading, "exam_json", model)
    held, evidence = {}, {}
    written = Question(id="1", prompt="Tính v0.", max_points=Decimal(5))
    analysis = AnalysisOut(questions=[written], pages=[PageReading(role="exam", file="d", page=1, readable=True, text="đề")])
    keys = asyncio.run(exam_grading.build_keys(analysis, held, evidence))
    return keys, held, evidence


def test_a_written_final_value_sympy_agrees_with_counts_as_checked(monkeypatch):
    keys, held, evidence = run_written(monkeypatch, "9.5 + 1/2", "10")
    assert "1" in keys and not held and "SymPy" in evidence["1"]


def test_a_written_final_value_sympy_disagrees_with_is_held(monkeypatch):
    keys, held, _ = run_written(monkeypatch, "9.5 - 1/2", "10")
    assert keys == {} and "SymPy" in held["1"]


def test_a_written_answer_without_a_value_is_left_alone(monkeypatch):
    keys, held, evidence = run_written(monkeypatch, "", "")
    assert "1" in keys and not held and "1" not in evidence
