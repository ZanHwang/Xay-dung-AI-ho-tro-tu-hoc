"""Exam grading in the background: the upload answers at once with "grading",
a run cut off by a server restart is started again (a few times at most), a
run nobody finishes shows as failed, and an old run never overwrites a newer one."""
import asyncio
import time
from datetime import datetime, timedelta
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.install_exam_schema import install_exam_schema
from app.main import app
from app.models.exam import ExamSubmission
from app.schemas.exam import AnalysisOut
from app.services import exam_grading, exam_service
from tests.test_exams import account, exam_db, model_response, uploads  # noqa: F401 (fixture)


def sessions(engine):
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def submitted(engine, client, monkeypatch, auth):
    monkeypatch.setattr(exam_grading, "exam_json", model_response())
    response = client.post("/api/exams/submissions", files=uploads(False), headers=auth)
    assert response.status_code == 201, response.text
    return response.json()


def set_analysis(engine, submission_id, **fields):
    with Session(engine) as db:
        row = db.get(ExamSubmission, UUID(submission_id))
        row.analysis = AnalysisOut(**fields).model_dump_json()
        db.commit()
        return row.revision


def test_upload_answers_at_once_and_the_result_arrives_later(exam_db, monkeypatch):
    engine, _ = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    monkeypatch.setattr(exam_service, "INLINE_GRADING", False)
    release = asyncio.Event()
    graded = model_response()

    async def slow(prompt, image=None):
        await release.wait()
        return await graded(prompt, image)

    monkeypatch.setattr(exam_grading, "exam_json", slow)
    with TestClient(app) as client:  # one event loop for the request and the background run
        data = client.post("/api/exams/submissions", files=uploads(False), headers=auth).json()
        assert data["state"] == "grading" and data["ai_total"] is None
        assert data["analysis"]["attempts"] == 1
        url = f"/api/exams/submissions/{data['id']}"
        assert client.get(url, headers=auth).json()["state"] == "grading"
        client.portal.call(release.set)
        for _ in range(100):
            result = client.get(url, headers=auth).json()
            if result["state"] != "grading":
                break
            time.sleep(0.05)
    assert result["state"] == "graded" and result["revision"] == data["revision"]
    assert client.get("/api/exams/history", headers=auth).json()[0]["state"] == "graded"


def test_regrading_or_finalizing_waits_for_a_running_grade(exam_db, monkeypatch):
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    data = submitted(engine, client, monkeypatch, auth)
    revision = set_analysis(engine, data["id"], state="grading", started_at=datetime.utcnow(), attempts=1)
    exam_service._running.add(UUID(data["id"]))
    response = client.post(f"/api/exams/submissions/{data['id']}/regrade", json={"revision": revision}, headers=auth)
    assert response.status_code == 409 and "đang được AI chấm" in response.json()["detail"]


def test_a_run_nobody_finishes_is_shown_as_failed_and_can_be_graded_again(exam_db, monkeypatch):
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    data = submitted(engine, client, monkeypatch, auth)
    old = datetime.utcnow() - exam_service.GRADING_STALE - timedelta(minutes=1)
    revision = set_analysis(engine, data["id"], state="grading", started_at=old, attempts=1)
    shown = client.get(f"/api/exams/submissions/{data['id']}", headers=auth).json()
    assert shown["state"] == "failed" and "gián đoạn" in shown["analysis"]["reason"]
    again = client.post(f"/api/exams/submissions/{data['id']}/regrade", json={"revision": revision}, headers=auth)
    assert again.status_code == 200 and again.json()["state"] == "graded"


def test_an_interrupted_run_is_started_again(exam_db, monkeypatch):
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    data = submitted(engine, client, monkeypatch, auth)
    revision = set_analysis(engine, data["id"], state="grading", started_at=datetime.utcnow(), attempts=1)
    asyncio.run(exam_service._resume_later(sessions(engine), UUID(data["id"]), revision, 0))
    result = client.get(f"/api/exams/submissions/{data['id']}", headers=auth).json()
    assert result["state"] == "graded" and result["revision"] == revision + 1


def test_a_run_interrupted_too_often_stops_as_failed(exam_db, monkeypatch):
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    data = submitted(engine, client, monkeypatch, auth)
    revision = set_analysis(
        engine, data["id"], state="grading", started_at=datetime.utcnow(), attempts=exam_service.MAX_STARTS,
    )

    async def unexpected(*args, **kwargs):
        raise AssertionError("No more AI calls for a run out of starts.")

    monkeypatch.setattr(exam_grading, "exam_json", unexpected)
    asyncio.run(exam_service._resume_later(sessions(engine), UUID(data["id"]), revision, 0))
    result = client.get(f"/api/exams/submissions/{data['id']}", headers=auth).json()
    assert result["state"] == "failed" and "gián đoạn" in result["analysis"]["reason"]


def test_boot_waits_for_young_runs_and_resumes_old_ones_now(exam_db, monkeypatch):
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    young = submitted(engine, client, monkeypatch, auth)
    old = submitted(engine, client, monkeypatch, auth)
    done = submitted(engine, client, monkeypatch, auth)
    set_analysis(engine, young["id"], state="grading", started_at=datetime.utcnow() - timedelta(minutes=1), attempts=1)
    set_analysis(engine, old["id"], state="grading", started_at=datetime.utcnow() - timedelta(minutes=9), attempts=1)
    planned = {}

    def capture(coro):
        planned[str(coro.cr_frame.f_locals["submission_id"])] = coro.cr_frame.f_locals["wait"]
        coro.close()

    monkeypatch.setattr(exam_service, "spawn", capture)
    assert asyncio.run(exam_service.recover_interrupted_grading(sessions(engine))) == 2
    assert done["id"] not in planned and planned[old["id"]] == 0
    assert 230 < planned[young["id"]] <= 240  # looked at again once 5 minutes old


def test_an_old_run_never_overwrites_a_newer_one(exam_db, monkeypatch):
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    data = submitted(engine, client, monkeypatch, auth)
    revision = data["revision"]
    with Session(engine) as db:
        db.get(ExamSubmission, UUID(data["id"])).revision = revision + 1  # a regrade started meanwhile
        db.commit()
    late = AnalysisOut(state="failed", reason="Kết quả cũ").model_dump_json()
    assert not exam_service._save_result(sessions(engine), UUID(data["id"]), revision, late)
    assert client.get(f"/api/exams/submissions/{data['id']}", headers=auth).json()["state"] == "graded"
