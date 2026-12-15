"""Plan V (15/12/2026): one look per photo, a second cheaper look to find the
doubtful questions, and one bad question not stopping the paper."""
import asyncio
import json

import pytest

from app.ai import llm, vision
from app.config import settings
from app.schemas.exam import AnalysisOut, ObservedChoice, PageReading, Question, QuestionGrade, ReadingDoubt
from app.services import exam_grading, exam_service
from app.services.exam_sheet import EMPTY_PAGE, Sheet, SheetReading, plain, printed_questions, sheet_readings
from app.services.exam_uploads import ExamPage


def q(number="", **extra):
    return {"number": number, **extra}


def mcq(number, final="", **extra):
    return q(number, prompt=f"Đề {number}", options={"A": "1", "B": "2", "C": "3", "D": "4"},
             final=list(final), circled=list(final), **extra)


def sheet(page, *questions, second=None, kind="paper"):
    again = SheetReading.model_validate({"questions": second}) if second is not None else None
    return Sheet(kind, "a.jpg", page, SheetReading.model_validate({"questions": list(questions)}), again)


def rows(reading):
    return [(c.label, c.selected_options) for c in reading.choices]


def test_one_photo_gives_the_exam_text_and_one_row_per_choice_question():
    exam, answer = sheet_readings([sheet(1, mcq("18", "B"), mcq("19"), q("20", prompt="Tính $x$", written="x = 2"))], 3)
    assert (exam.role, answer.role) == ("exam", "answer")
    assert exam.text.startswith("Câu 18. Đề 18\nA. 1\nB. 2") and "Câu 20. Tính $x$" in exam.text
    assert rows(answer) == [("18", ["B"]), ("19", [])]
    assert answer.text == "Câu 20: x = 2" and not answer.doubts


def test_a_question_cut_by_the_page_break_is_joined():
    cut = q("18", prompt="Chất nào?", options={"A": "1", "B": "2"}, cut=True)
    rest = q("", continued=True, options={"C": "3", "D": "4"}, final=["C"], circled=["C"])
    exam1, answer1, exam2, answer2 = sheet_readings([sheet(1, mcq("17", "A"), cut), sheet(2, rest, mcq("19", "D"))], 3)
    assert "Câu 18. Chất nào?" in exam1.text and "Câu 18 (tiếp). C. 3" in exam2.text
    assert rows(answer1) == [("17", ["A"])] and rows(answer2) == [("18", ["C"]), ("19", ["D"])]


def test_a_question_cut_by_the_photo_edge_and_not_answered_is_left_out():
    exam, answer = sheet_readings([sheet(1, mcq("35", "A"), q("36", prompt="Cho các", cut=True))], 3)
    assert "36" not in exam.text and rows(answer) == [("35", ["A"])] and "Câu 36" in exam.reading_note


def test_sections_are_named_only_when_the_numbers_start_again():
    same = sheet_readings([sheet(1, mcq("I.1", "A")), sheet(2, mcq("2", "B"))], 3)
    assert rows(same[1]) == [("1", ["A"])] and rows(same[3]) == [("2", ["B"])]
    again = sheet_readings([sheet(1, mcq("1", "A", section="I"), mcq("1", "B", section="Phần II")), sheet(2, mcq("2", "C"))], 3)
    assert rows(again[1]) == [("I.1", ["A"]), ("II.1", ["B"])] and rows(again[3]) == [("II.2", ["C"])]


def test_true_false_statements_become_one_row_each():
    question = q("19", prompt="Xét các ý", statements={"a": "ý một", "b": "ý hai", "c": "ý ba"}, true_false={"a": "Đ", "b": "S"})
    exam, answer = sheet_readings([sheet(1, question)], 3)
    assert "a) ý một" in exam.text
    assert rows(answer) == [("19a", ["A"]), ("19b", ["B"]), ("19c", [])]
    assert "bỏ trống" not in answer.text


def test_an_unanswered_written_question_says_blank_and_an_empty_page_says_so():
    _, answer = sheet_readings([sheet(1, q("28", prompt="Tính"))], 3)
    assert answer.text == "Câu 28: bỏ trống"
    exam, _ = sheet_readings([sheet(1, q("", written="F = ma"))], 3)
    assert exam.text == EMPTY_PAGE


@pytest.mark.parametrize("first, second, role, words", [
    (mcq("1", "B", crossed=["A"]), None, "answer", "bị gạch ở A"),
    (mcq("1", "AB"), None, "answer", "nhiều phương án"),
    (mcq("1", "B", unsure="nét mờ."), None, "answer", "chưa chắc: nét mờ"),
    (mcq("1", "B"), mcq("1", "A"), "answer", "thấy A, không phải B"),
    (q("1", prompt="p", written="s = 37,5"), q("1", prompt="p", written="s = 375"), "answer", "viết tay khác nhau"),
    (mcq("1", "B"), mcq("1", "B") | {"options": {"A": "1", "B": "7", "C": "3", "D": "4"}}, "exam", "phương án B"),
    (q("1", prompt="v = 20", written="x"), q("1", prompt="v = 26", written="x"), "exam", "số trong đề"),
])
def test_doubts(first, second, role, words):
    readings = sheet_readings([sheet(1, first, second=[second] if second else None)], 3)
    doubts = {r.role: r.doubts for r in readings}
    assert [d.label for d in doubts[role]] == ["1"] and words in doubts[role][0].reason
    assert not doubts["exam" if role == "answer" else "answer"]


def test_the_same_formula_written_two_ways_is_not_a_difference():
    assert plain("$\\mathrm{H_2O}$.") == plain("H₂O") and plain("$-1$ và $+2$") == plain("−1 và +2")
    assert plain("SO_3") != plain("H_2SO_4")


def test_new_models_get_the_full_photo_and_reasoning_parameters():
    assert llm.is_reasoning_model("gpt-6.2-sol") and not llm.is_reasoning_model("gpt-4o")
    assert [vision.full_detail(m) for m in ("gpt-4o", "gpt-5-mini", "gpt-5.6-luna", "gpt-6.2-sol")] == ["high", "high", "original", "original"]


def test_the_questions_come_back_from_the_readings_as_they_were_read():
    cut = q("2", before="PHẦN I. Thí sinh trả lời từ câu 1 đến câu 18\nCho biết g = 10 m/s²", prompt="Chất nào?",
            figure="đồ thị v-t", options={"A": "1", "B": "2"}, cut=True)
    rest = q("", continued=True, options={"C": "3", "D": "4"}, final=["C"])
    judge = q("3", prompt="Các ý sau:", statements={"a": "một", "b": "hai"}, true_false={"a": "Đ"})
    written = q("4", prompt="Tính\na) vận tốc\nb) quãng đường", written="v = 2")
    readings = sheet_readings([sheet(1, mcq("1", "B"), cut), sheet(2, rest, judge, written)], 3)
    rows = {c.label for r in readings for c in r.choices}
    found = printed_questions([r.text for r in readings if r.role == "exam"], rows)
    assert [(p.id, list(p.options)) for p in found] == [
        ("1", list("ABCD")), ("2", list("ABCD")), ("3a", ["A", "B"]), ("3b", ["A", "B"]), ("4", [])]
    assert found[1].prompt == "Cho biết g = 10 m/s²\nChất nào?\n[Hình: đồ thị v-t]" and found[0].prompt == "Đề 1"
    assert found[2].prompt == "Các ý sau:\na) một" and found[4].prompt.endswith("b) quãng đường")


@pytest.mark.parametrize("text", [
    "đề không có số câu", "Câu 1. Đề\nCâu 1. Đề khác", "Câu 1 (2 điểm): Đề", "Câu 1. (2 điểm) Đề", "Câu 1. Đề\nA. một"])
def test_an_unexpected_form_is_left_to_the_ai(text):
    assert printed_questions([text], set()) is None


def test_a_figure_the_reading_does_not_have_is_noticed():
    found, = printed_questions(["Câu 1. Cho đồ thị như hình bên, tính v."], set())
    assert found.missing_figure


def run_pages(monkeypatch, replies, pages):
    monkeypatch.setattr(settings, "exam_sheet_model", "sol")
    monkeypatch.setattr(settings, "exam_sheet_check_model", "luna")
    calls = []

    async def model(prompt, image=None):
        name = vision.EXAM_MODEL.get()
        calls.append(name)
        return replies[name]

    monkeypatch.setattr(exam_grading, "exam_json", model)
    return asyncio.run(exam_grading.read_pages(pages, asyncio.Semaphore(4))), calls


PAPER = [ExamPage(role, "a.jpg", 1, b"jpeg", on_paper=True) for role in ("exam", "answer")]


def test_a_photo_is_read_once_by_each_model(monkeypatch):
    replies = {"sol": json.dumps({"questions": [mcq("1", "B")]}), "luna": json.dumps({"questions": [mcq("1", "C")]})}
    readings, calls = run_pages(monkeypatch, replies, PAPER)
    assert sorted(calls) == ["luna", "sol"]
    assert [r.role for r in readings] == ["exam", "answer"] and readings[1].ocr_version == 3
    assert readings[1].doubts[0].label == "1"


def test_a_failed_second_look_changes_nothing_and_a_failed_first_look_falls_back(monkeypatch):
    good = json.dumps({"questions": [mcq("1", "B")]})
    readings, _ = run_pages(monkeypatch, {"sol": good, "luna": "hỏng"}, PAPER)
    assert rows(readings[1]) == [("1", ["B"])] and not readings[1].doubts
    old = json.dumps({"readable": True, "text": "Câu 1: đọc kiểu cũ"})
    readings, _ = run_pages(monkeypatch, {"sol": "hỏng", "luna": good, "": old, settings.exam_vision_model: old}, PAPER)
    assert [r.text for r in readings] == ["Câu 1: đọc kiểu cũ"] * 2


def analysis_of(questions, choices, text=""):
    return AnalysisOut(
        questions=[Question(id=i, prompt="p", max_points=1, options=o) for i, o in questions],
        pages=[PageReading(role="answer", file="a", page=1, readable=True, text=text, ocr_version=3,
                           choices=[ObservedChoice(label=l, selected_options=s, letter_only=True) for l, s in choices])],
    )


OPTIONS = {"A": "1", "B": "2"}


def test_circled_answers_need_no_ai_and_a_blank_row_is_a_blank_answer(monkeypatch):
    async def no_call(prompt, image=None):
        raise AssertionError("no AI call expected")

    monkeypatch.setattr(exam_grading, "exam_json", no_call)
    answers = asyncio.run(exam_grading.read_answers(analysis_of([("1", OPTIONS), ("2", OPTIONS)], [("1", ["B"]), ("2", [])])))
    assert [(a.id, a.status, a.selected_options) for a in answers] == [("1", "answered", ["B"]), ("2", "blank", [])]


def test_the_written_question_is_matched_without_the_working_beside_circled_ones():
    analysis = analysis_of([("1", OPTIONS), ("2", {})], [("1", ["B"])], "Câu 1: nháp 3 + 4\nCâu 2: x = 5\nvậy x = 5")
    answers = asyncio.run(exam_grading.read_answers(analysis))  # one written question left: bound directly
    assert answers[1].text == "Câu 2: x = 5\nvậy x = 5" and answers[0].selected_options == ["B"]


def test_blank_rows_survive_the_learners_check():
    read = [ObservedChoice(label="1", selected_options=["B"], letter_only=True), ObservedChoice(label="2", selected_options=[], letter_only=True)]
    checked = [ObservedChoice(label="1", selected_options=[]), ObservedChoice(label="2", selected_options=["C"]),
               ObservedChoice(label="9", selected_options=[])]
    kept = exam_service.checked_choices(read, checked)
    assert [(c.label, c.selected_options, c.letter_only) for c in kept] == [("1", [], True), ("2", ["C"], True)]


def test_pieces_of_one_question_are_joined():
    draft = exam_grading.QuestionDraft
    one, = exam_grading.joined_pieces([draft(id="8", prompt="p", options={"A": "1", "B": "2"}), draft(id="8", prompt="p", options={"C": "3", "D": "4"})])
    assert list(one.options) == ["A", "B", "C", "D"]


def test_a_doubt_not_looked_at_makes_the_grade_unsure():
    grade = QuestionGrade(id="1", points=1, max_points=1, correct_options=["B"], feedback="", correction="", source="ai")
    page = PageReading(role="answer", file="a", page=1, readable=True, text="", confirmed=True)
    analysis = AnalysisOut(grades=[grade], pages=[page])
    exam_grading.attach_confidence(analysis, {})
    assert grade is not None and analysis.grades[0].confidence == "high"
    page.doubts = [ReadingDoubt(label="1", reason="hai lượt đọc khác nhau")]
    analysis.pages = [page]
    exam_grading.attach_confidence(analysis, {})
    assert analysis.grades[0].confidence == "low" and "chưa xem" in analysis.grades[0].confidence_notes[0]


@pytest.mark.parametrize("bad", [
    {"id": "2", "correct_options": ["C"], "solution": "x"},                    # not one of the options
    {"id": "2", "correct_options": ["A"], "solution": ""},                     # does not follow the schema
    None,                                                                         # not solved at all
])
def test_one_bad_key_holds_only_its_question(monkeypatch, bad):
    keys = [{"id": "1", "correct_options": ["B"], "solution": "x"}] + ([bad] if bad else [])

    async def model(prompt, image=None):
        if "Kiểm chứng độc lập" in prompt:
            return json.dumps({"complete": True, "choices": [{"id": "1", "correct_options": ["B"]}, {"id": "2", "correct_options": ["C"]}]})
        return json.dumps({"complete": bad is not None, "keys": keys})

    monkeypatch.setattr(exam_grading, "exam_json", model)
    held = {}
    found = asyncio.run(exam_grading.build_keys(analysis_of([("1", OPTIONS), ("2", OPTIONS)], []), held))
    assert list(found) == ["1"] and list(held) == ["2"]


def test_a_rounded_result_and_a_question_asking_for_the_wrong_statement_are_not_held(monkeypatch):
    from app.services import sympy_check
    assert sympy_check.matching_options("770.7374", {"final": "771"}, rounded=True) == {"final"}
    assert sympy_check.matching_options("770.7374", {"final": "771"}) == set()
    assert sympy_check.matching_options("770.4", {"final": "771"}, rounded=True) == set()
    options = {"A": "-1", "B": "1", "C": "1"}

    async def model(prompt, image=None):
        if "Kiểm chứng độc lập" in prompt:
            return json.dumps({"complete": True, "choices": [{"id": "6", "correct_options": ["A"]}]})
        return json.dumps({"complete": True, "keys": [
            {"id": "6", "correct_options": ["A"], "solution": "x", "sympy_answer": "1", "sympy_options": options}]})

    monkeypatch.setattr(exam_grading, "exam_json", model)
    analysis = AnalysisOut(questions=[Question(id="6", prompt="Mệnh đề nào dưới đây sai?", max_points=1, options=options)])
    held, evidence = {}, {}
    assert list(asyncio.run(exam_grading.build_keys(analysis, held, evidence))) == ["6"]
    assert not held and "SymPy" in evidence["6"]


def test_a_long_paper_is_solved_in_parts_and_the_few_left_out_are_asked_once_more(monkeypatch):
    sizes = []

    async def model(prompt, image=None):
        ids = [q["id"] for q in json.loads(prompt[prompt.rindex("[{\"id\""):])]
        first = len(ids) > 2
        if "Kiểm chứng độc lập" in prompt:
            return json.dumps({"complete": True, "choices": [{"id": i, "correct_options": ["A"]} for i in ids]})
        sizes.append(len(ids))
        return json.dumps({"complete": True, "keys": [
            {"id": i, "correct_options": [] if first and i == "7" else ["A"], "solution": "x"} for i in ids if not (first and i == "30")]})

    monkeypatch.setattr(exam_grading, "exam_json", model)
    held = {}
    keys = asyncio.run(exam_grading.build_keys(analysis_of([(str(n), OPTIONS) for n in range(1, 41)], []), held))
    assert len(keys) == 40 and not held and sizes == [20, 20, 2]
