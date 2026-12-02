"""Cost step C2: an exam page is read first by the cheaper model; only a page
it is unsure of (or cannot read) is read again by the stronger model."""
import asyncio
import json

import pytest

from app.ai.vision import EXAM_MODEL
from app.config import settings
from app.services import exam_grading
from app.services.exam_uploads import ExamPage


def model_answers(answers):
    calls = []

    async def model(prompt, image=None):
        model_name = EXAM_MODEL.get() or settings.exam_vision_model
        calls.append(model_name)
        answer = answers[model_name]
        if isinstance(answer, Exception):
            raise answer
        return json.dumps(answer) if isinstance(answer, dict) else answer

    return model, calls


@pytest.fixture
def cascade(monkeypatch):
    monkeypatch.setattr(settings, "exam_handwriting_enabled", True)
    monkeypatch.setattr(settings, "exam_read_model", "cheap-model")
    monkeypatch.setattr(settings, "exam_vision_model", "strong-model")


def read(monkeypatch, answers, role="exam"):
    model, calls = model_answers(answers)
    monkeypatch.setattr(exam_grading, "exam_json", model)
    page, = asyncio.run(exam_grading.read_pages([ExamPage(role, "trang.jpg", 1, b"jpeg")], asyncio.Semaphore(1)))
    return page, calls


def test_a_clear_page_is_read_once_by_the_cheaper_model(cascade, monkeypatch):
    page, calls = read(monkeypatch, {"cheap-model": {"readable": True, "text": "Câu 1: x = 2"}})
    assert calls == ["cheap-model"] and page.readable and page.text == "Câu 1: x = 2"


@pytest.mark.parametrize("cheap", [
    {"readable": False, "text": "Câu 1: x = [không đọc được]"},
    {"readable": True, "text": "Câu 1: x = [không đọc được]"},
    {"readable": True, "text": ""},
    "not json",
])
def test_a_page_the_cheaper_model_is_unsure_of_is_read_again_by_the_stronger(cascade, monkeypatch, cheap):
    page, calls = read(monkeypatch, {"cheap-model": cheap, "strong-model": {"readable": True, "text": "Câu 1: x = 2,5"}})
    assert calls == ["cheap-model", "strong-model"] and page.readable and page.text == "Câu 1: x = 2,5"


def test_when_both_are_unsure_the_stronger_reading_is_kept_for_the_learner(cascade, monkeypatch):
    page, calls = read(monkeypatch, {"cheap-model": {"readable": False, "text": "mờ"},
                                     "strong-model": {"readable": False, "text": "Câu 1: x = [không đọc được]"}})
    assert calls == ["cheap-model", "strong-model"] and not page.readable and "Câu 1" in page.text


def test_without_a_cheaper_model_the_stronger_reads_straight_away(cascade, monkeypatch):
    monkeypatch.setattr(settings, "exam_read_model", "")
    _, calls = read(monkeypatch, {"strong-model": {"readable": True, "text": "Câu 1"}})
    assert calls == ["strong-model"]


def test_the_next_calls_use_the_stronger_model_again(cascade, monkeypatch):
    read(monkeypatch, {"cheap-model": {"readable": True, "text": "Câu 1"}})
    assert EXAM_MODEL.get() == ""


def test_handwriting_is_read_by_the_stronger_model_straight_away(cascade, monkeypatch):
    # B1: the cheaper model misread handwriting with confidence (01/12/2026)
    page, calls = read(monkeypatch, {"strong-model": {"readable": True, "text": "Câu 1: x = 9,5"}}, role="answer")
    assert calls == ["strong-model"] and page.text == "Câu 1: x = 9,5"


@pytest.mark.parametrize("role", ["exam", "official"])
def test_printed_pages_try_the_cheaper_model(cascade, monkeypatch, role):
    _, calls = read(monkeypatch, {"cheap-model": {"readable": True, "text": "Câu 1"}}, role=role)
    assert calls == ["cheap-model"]


@pytest.mark.parametrize("match_model, expected", [("cheap-model", "cheap-model"), ("", "strong-model")])
def test_matching_answers_can_use_its_own_model(monkeypatch, match_model, expected):
    # B5 (A/B measurement): EXAM_MATCH_MODEL for the text-only matching step
    from tests.test_exams import model_response
    from app.schemas.exam import PageReading
    monkeypatch.setattr(settings, "exam_vision_model", "strong-model")
    monkeypatch.setattr(settings, "exam_match_model", match_model)
    fake, models = model_response(), {}

    async def model(prompt, image=None):
        models.setdefault(prompt.split()[0] + " " + prompt.split()[1], set()).add(EXAM_MODEL.get() or settings.exam_vision_model)
        return await fake(prompt, image)

    monkeypatch.setattr(exam_grading, "exam_json", model)
    asyncio.run(exam_grading.analyze_submission([], page_readings=[
        PageReading(role="exam", file="de", page=1, readable=True, text="Câu 1 (2 điểm): A hoặc B\nCâu 2 (8 điểm): Giải x."),
        PageReading(role="answer", file="bai", page=1, readable=True, text="Câu 1: A\nCâu 2: $x=2$ vì chia cả hai vế",
                    choices=[{"label": "1", "selected_options": ["A"]}]),
    ]))
    assert models["Ghép bài"] == {expected}
    assert models["Xác định"] == {"strong-model"} and models["Tự giải"] == {"strong-model"}


def test_solving_and_structure_can_use_their_own_models(monkeypatch):
    # G 6.1: a cheaper / reasoning model per text step; reading and grading stay as they were
    from tests.test_exams import model_response
    from app.schemas.exam import PageReading
    monkeypatch.setattr(settings, "exam_vision_model", "strong-model")
    monkeypatch.setattr(settings, "exam_match_model", "")
    monkeypatch.setattr(settings, "exam_solve_model", "solve-model")
    monkeypatch.setattr(settings, "exam_structure_model", "structure-model")
    fake, models = model_response(), {}

    async def model(prompt, image=None):
        models.setdefault(prompt.split()[0] + " " + prompt.split()[1], set()).add(EXAM_MODEL.get() or settings.exam_vision_model)
        return await fake(prompt, image)

    monkeypatch.setattr(exam_grading, "exam_json", model)
    asyncio.run(exam_grading.analyze_submission([], page_readings=[
        PageReading(role="exam", file="de", page=1, readable=True, text="Câu 1 (2 điểm): A hoặc B\nCâu 2 (8 điểm): Giải x."),
        PageReading(role="answer", file="bai", page=1, readable=True, text="Câu 1: A\nCâu 2: $x=2$ vì chia cả hai vế",
                    choices=[{"label": "1", "selected_options": ["A"]}]),
    ]))
    assert models["Xác định"] == {"structure-model"}
    assert models["Tự giải"] == {"solve-model"} and models["Kiểm chứng"] == {"solve-model"}
    assert models["Ghép bài"] == {"strong-model"}
    others = set().union(*(m for k, m in models.items() if k not in ("Xác định", "Tự giải", "Kiểm chứng")))
    assert others == {"strong-model"}  # grading itself is unchanged
    assert EXAM_MODEL.get() == ""
