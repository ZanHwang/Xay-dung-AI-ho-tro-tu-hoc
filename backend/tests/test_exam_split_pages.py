"""G 6.3: a sharp handwritten page is read as a top and a bottom half."""
import asyncio
import json

import fitz
import pytest

from app.config import settings
from app.services import exam_grading
from app.services.exam_grading import OcrResult, merge_halves
from app.services.exam_uploads import ExamPage, page_halves


def jpeg(width, height):
    pixels = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, width, height), 0)
    pixels.clear_with(220)
    return pixels.tobytes("jpeg")


def test_only_tall_sharp_pages_are_cut():
    top, bottom = page_halves(jpeg(1500, 2000))
    assert (fitz.Pixmap(top).width, fitz.Pixmap(top).height) == (1500, 1100)
    assert (fitz.Pixmap(bottom).width, fitz.Pixmap(bottom).height) == (1500, 1100)
    # what the API keeps anyway (~768 px), a landscape page, not an image
    assert page_halves(jpeg(900, 1200)) is None
    assert page_halves(jpeg(2000, 1500)) is None
    assert page_halves(b"not an image") is None


def test_the_overlap_is_kept_once_and_choices_merged():
    top = OcrResult(readable=True, text="Câu 1: x = 2\nCâu 2: y = 3\nCâu 3: z =  4",
                    choices=[{"label": "1", "selected_options": ["A"]}], reading_note="mờ góc")
    bottom = OcrResult(readable=True, text="Câu 2: y = 3\nCâu 3: z = 4\nCâu 4: t = 5",
                       choices=[{"label": "1", "selected_options": ["B"]}, {"label": "4", "selected_options": ["C"]}])
    page = merge_halves(top, bottom)
    assert page.text.splitlines() == ["Câu 1: x = 2", "Câu 2: y = 3", "Câu 3: z =  4", "Câu 4: t = 5"]
    assert [(c.label, c.selected_options) for c in page.choices] == [("1", ["A"]), ("4", ["C"])]
    assert page.readable and page.reading_note == "mờ góc"
    assert not merge_halves(top, bottom.model_copy(update={"readable": False})).readable
    # no line in common: nothing dropped
    assert merge_halves(OcrResult(readable=True, text="a"), OcrResult(readable=True, text="b")).text == "a\nb"


def read(monkeypatch, split, image, answers):
    monkeypatch.setattr(settings, "exam_handwriting_enabled", True)
    monkeypatch.setattr(settings, "exam_split_pages", split)
    calls = []

    async def model(prompt, image=None):
        part = "top" if "NỬA TRÊN" in prompt else "bottom" if "NỬA DƯỚI" in prompt else "page"
        calls.append(part)
        answer = answers[part]
        return answer if isinstance(answer, str) else json.dumps(answer)

    monkeypatch.setattr(exam_grading, "exam_json", model)
    page, = asyncio.run(exam_grading.read_pages([ExamPage("answer", "bai.jpg", 1, image)], asyncio.Semaphore(2)))
    return page, sorted(calls)


ANSWERS = {"top": {"readable": True, "text": "Câu 1: 9,5\nCâu 2: x"}, "bottom": {"readable": True, "text": "Câu 2: x\nCâu 3: 7"},
           "page": {"readable": True, "text": "Câu 1: 0,5"}}


def test_with_the_flag_a_sharp_answer_page_is_read_in_halves(monkeypatch):
    page, calls = read(monkeypatch, True, jpeg(1500, 2000), ANSWERS)
    assert calls == ["bottom", "top"] and page.text == "Câu 1: 9,5\nCâu 2: x\nCâu 3: 7" and page.readable


@pytest.mark.parametrize("split, size", [(False, (1500, 2000)), (True, (900, 1200))])
def test_without_the_flag_or_on_a_small_page_it_is_read_whole(monkeypatch, split, size):
    page, calls = read(monkeypatch, split, jpeg(*size), ANSWERS)
    assert calls == ["page"] and page.text == "Câu 1: 0,5"


def test_a_half_that_fails_falls_back_to_the_whole_page(monkeypatch):
    page, calls = read(monkeypatch, True, jpeg(1500, 2000), {**ANSWERS, "bottom": "not json"})
    assert calls == ["bottom", "page", "top"] and page.text == "Câu 1: 0,5"
