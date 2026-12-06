"""Answers only circled on the paper (plan S, 06/12/2026): a page with marks
and no handwriting is a full reading; the marks keep the printed question
numbers; the learner checks and corrects them before grading."""
import asyncio
import json

from app.schemas.exam import ObservedChoice
from app.services import exam_grading, exam_service
from app.services.exam_uploads import ExamPage
from tests.test_exam_review import awaiting
from tests.test_exams import exam_db  # noqa: F401 - fixture

JPEG = b"\xff\xd8\xff" + b"0" * 32


def read_one(monkeypatch, reply):
    prompts = []

    async def model(prompt, image=None):
        prompts.append(prompt)
        return json.dumps(reply)  # the vision call answers JSON text

    monkeypatch.setattr(exam_grading, "exam_json", model)
    page = ExamPage("answer", "anh-1.jpg", 1, JPEG, on_paper=True)
    reading = asyncio.run(exam_grading.read_pages([page], asyncio.Semaphore(2)))[0]
    return reading, prompts


def test_a_page_with_only_circled_answers_is_read(monkeypatch):
    reading, prompts = read_one(monkeypatch, {"readable": True, "text": "", "choices": [
        {"label": "18", "selected_options": ["B"]}, {"label": "19", "selected_options": ["A"]}]})
    assert reading.readable and reading.text == ""
    assert [(c.label, c.selected_options) for c in reading.choices] == [("18", ["B"]), ("19", ["A"])]
    # the marks keep the printed number, not 1, 2, 3...
    assert "không tự đánh số lại" in prompts[0]


def test_a_page_with_neither_text_nor_marks_is_still_unread(monkeypatch):
    reading, _ = read_one(monkeypatch, {"readable": True, "text": "", "choices": []})
    assert not reading.readable


def test_the_ai_saying_unsure_is_kept_even_with_marks(monkeypatch):
    reading, _ = read_one(monkeypatch, {"readable": False, "text": "", "choices": [{"label": "18", "selected_options": ["B"]}]})
    assert not reading.readable and reading.choices


def test_checked_marks_keep_what_the_ai_read_beside_an_unchanged_mark():
    read = [ObservedChoice(label="18", selected_options=["B"], option_text={"B": "+6"}),
            ObservedChoice(label="19", selected_options=["A"])]
    checked = [ObservedChoice(label="18", selected_options=["B"]), ObservedChoice(label="19", selected_options=["C"]),
               ObservedChoice(label="20", selected_options=[]), ObservedChoice(label="21", selected_options=["D"])]
    kept = exam_service.checked_choices(read, checked)
    assert [(c.label, c.selected_options, c.option_text) for c in kept] == [
        ("18", ["B"], {"B": "+6"}),  # unchanged: keeps the text beside the mark
        ("19", ["C"], {}),           # changed by the learner
        ("21", ["D"], {}),           # added by the learner; 20 left blank is dropped
    ]


def test_confirm_takes_the_checked_marks_and_an_empty_answer_text(exam_db, monkeypatch):
    engine, client = exam_db
    body, auth = awaiting(engine, client, monkeypatch)
    answer = next(p for p in body["analysis"]["pages"] if p["role"] == "answer")
    url = f"/api/exams/submissions/{body['id']}/confirm-pages"
    page = {"role": "answer", "file": answer["file"], "page": answer["page"]}

    # no text and no mark: nothing to grade on that page
    refused = client.post(url, headers=auth, json={"revision": body["revision"], "pages": [dict(page, text="", choices=[])]})
    assert refused.status_code == 422 and "chưa có nội dung" in refused.json()["detail"]

    sent = client.post(url, headers=auth, json={"revision": body["revision"], "pages": [
        dict(page, text="", choices=[{"label": "1", "selected_options": ["B"]}])]})
    assert sent.status_code == 200, sent.text
    saved = next(p for p in sent.json()["analysis"]["pages"] if p["role"] == "answer")
    assert saved["text"] == "" and saved["confirmed"]
    assert [(c["label"], c["selected_options"]) for c in saved["choices"]] == [("1", ["B"])]


def test_an_exam_page_still_needs_its_text(exam_db, monkeypatch):
    engine, client = exam_db
    body, auth = awaiting(engine, client, monkeypatch)
    exam = next(p for p in body["analysis"]["pages"] if p["role"] == "exam")
    sent = client.post(f"/api/exams/submissions/{body['id']}/confirm-pages", headers=auth, json={
        "revision": body["revision"], "pages": [{"role": "exam", "file": exam["file"], "page": exam["page"], "text": "",
                                                 "choices": [{"label": "1", "selected_options": ["A"]}]}]})
    assert sent.status_code == 422
