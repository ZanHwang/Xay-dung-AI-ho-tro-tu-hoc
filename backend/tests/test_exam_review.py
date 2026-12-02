"""Read once, the learner checks, then grade (owner's choice 02/12/2026):
an upload is only READ (each page once) and waits as "awaiting_review"; the
learner corrects the readings beside the photos - by hand or by asking the AI
("Nhờ AI sửa", text only) - and confirm-pages grades them."""
import asyncio
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from app.ai import llm
from app.ai.errors import AIUnavailableError
from app.config import settings
from app.install_exam_schema import install_exam_schema
from app.models.exam import ExamSubmission
from app.schemas.exam import AnalysisOut
from app.services import exam_grading, exam_service
from tests.test_exams import account, exam_db, model_response, uploads  # noqa: F401 - exam_db is a fixture


def recording(prompts, **options):
    fake = model_response(**options)

    async def model(prompt, image=None):
        prompts.append((prompt, image is not None))
        return await fake(prompt, image)

    return model


def awaiting(engine, client, monkeypatch, prompts=None):
    monkeypatch.setattr(settings, "exam_review_before_grading", True)
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    prompts = [] if prompts is None else prompts
    monkeypatch.setattr(exam_grading, "exam_json", recording(prompts))
    response = client.post("/api/exams/submissions", files=uploads(False), headers=auth)
    assert response.status_code == 201, response.text
    return response.json(), auth


def test_an_upload_is_only_read_once_and_waits_for_the_learner(exam_db, monkeypatch):
    engine, client = exam_db
    prompts = []
    body, auth = awaiting(engine, client, monkeypatch, prompts)
    assert body["state"] == "awaiting_review" and body["ai_total"] is None
    assert "Xác nhận và chấm" in body["analysis"]["reason"]
    assert sorted(p["role"] for p in body["analysis"]["pages"]) == ["answer", "exam"]
    # two pages, one reading each, nothing graded yet
    assert len(prompts) == 2 and all(with_image for _, with_image in prompts)
    assert not body["analysis"]["grades"] and not body["analysis"]["questions"]
    assert client.get("/api/exams/history", headers=auth).json()[0]["state"] == "awaiting_review"


def test_confirming_the_readings_grades_them_without_reading_the_photos_again(exam_db, monkeypatch):
    engine, client = exam_db
    body, auth = awaiting(engine, client, monkeypatch)
    prompts = []
    monkeypatch.setattr(exam_grading, "exam_json", recording(prompts))
    pages = [{"role": p["role"], "file": p["file"], "page": p["page"], "text": p["text"]} for p in body["analysis"]["pages"]]
    result = client.post(f"/api/exams/submissions/{body['id']}/confirm-pages", headers=auth,
                         json={"revision": body["revision"], "pages": pages})
    assert result.status_code == 200, result.text
    assert result.json()["state"] == "graded"
    assert prompts and not any(with_image for _, with_image in prompts)


def test_a_restart_while_grading_confirmed_readings_grades_them_again_not_the_photos(exam_db, monkeypatch):
    engine, client = exam_db
    body, auth = awaiting(engine, client, monkeypatch)
    readings = AnalysisOut.model_validate(body["analysis"]).pages
    for page in readings:
        page.text, page.confirmed = page.text + " ", True
    # the server stopped while grading them: the grading row still has them
    with Session(engine) as db:
        row = db.get(ExamSubmission, UUID(body["id"]))
        row.analysis = exam_service.grading_analysis(pages=readings)
        db.commit()
        revision = row.revision
    prompts = []
    monkeypatch.setattr(exam_grading, "exam_json", recording(prompts))
    sessions = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    asyncio.run(exam_service._resume_later(sessions, UUID(body["id"]), revision, 0))
    result = client.get(f"/api/exams/submissions/{body['id']}", headers=auth).json()
    assert result["state"] == "graded" and result["revision"] == revision + 1
    assert prompts and not any(with_image for _, with_image in prompts)
    assert all(page["confirmed"] for page in result["analysis"]["pages"])


def test_a_restart_before_anything_was_read_reads_the_photos_again(exam_db, monkeypatch):
    engine, client = exam_db
    body, auth = awaiting(engine, client, monkeypatch)
    with Session(engine) as db:
        row = db.get(ExamSubmission, UUID(body["id"]))
        row.analysis = AnalysisOut(state="grading", started_at=datetime.utcnow(), attempts=1).model_dump_json()
        db.commit()
        revision = row.revision
    prompts = []
    monkeypatch.setattr(exam_grading, "exam_json", recording(prompts))
    sessions = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    asyncio.run(exam_service._resume_later(sessions, UUID(body["id"]), revision, 0))
    result = client.get(f"/api/exams/submissions/{body['id']}", headers=auth).json()
    assert result["state"] == "awaiting_review" and len(prompts) == 2


def test_ask_the_ai_to_fix_a_reading_text_only_and_nothing_is_saved(exam_db, monkeypatch):
    engine, client = exam_db
    body, auth = awaiting(engine, client, monkeypatch)
    asked = []

    async def generate(prompt, **kwargs):
        asked.append((prompt, kwargs))
        return "```\nCâu 1: s = 37,5 m\n```"

    monkeypatch.setattr(llm.llm_manager, "generate", generate)
    url = f"/api/exams/submissions/{body['id']}/fix-reading"
    sent = {"text": "Câu 1: s = 375 m", "instruction": "câu 1 tôi viết 37,5 chứ không phải 375"}
    response = client.post(url, headers=auth, json=sent)
    assert response.status_code == 200, response.text
    assert response.json() == {"text": "Câu 1: s = 37,5 m"}
    (prompt, kwargs), = asked
    assert sent["text"] in prompt and sent["instruction"] in prompt and "images" not in kwargs
    assert kwargs["model"] == settings.openai_model and kwargs["temperature"] == 0.0
    # not saved: the submission is unchanged
    again = client.get(f"/api/exams/submissions/{body['id']}", headers=auth).json()
    assert again["revision"] == body["revision"] and again["analysis"]["pages"] == body["analysis"]["pages"]


def test_fix_reading_refuses_another_learner_an_empty_request_and_reports_the_ai_down(exam_db, monkeypatch):
    engine, client = exam_db
    body, auth = awaiting(engine, client, monkeypatch)
    url = f"/api/exams/submissions/{body['id']}/fix-reading"
    _, stranger = account(engine, "Người khác")
    sent = {"text": "Câu 1", "instruction": "sửa câu 1"}
    assert client.post(url, headers=stranger, json=sent).status_code == 404
    assert client.post(url, headers=auth, json=dict(sent, instruction="  ")).status_code == 422
    assert client.post(url, headers=auth, json=dict(sent, instruction="x" * 501)).status_code == 422

    async def down(prompt, **kwargs):
        raise AIUnavailableError()

    monkeypatch.setattr(llm.llm_manager, "generate", down)
    assert client.post(url, headers=auth, json=sent).status_code == 503
