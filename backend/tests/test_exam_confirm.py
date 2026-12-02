"""POST /exams/submissions/{id}/confirm-pages: the learner's checked or
corrected readings are graded again WITHOUT reading the photos again."""
from tests.test_exams import account, exam_db, model_response, uploads  # noqa: F401 - exam_db is a fixture
from app.install_exam_schema import install_exam_schema
from app.services import exam_grading


def submitted(engine, client, monkeypatch):
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    monkeypatch.setattr(exam_grading, "exam_json", model_response(bad_quote=True))
    response = client.post("/api/exams/submissions", files=uploads(), headers=auth)
    assert response.status_code == 201 and response.json()["state"] == "needs_review"
    return response.json(), auth


def test_confirmed_readings_are_graded_without_reading_the_photos_again(exam_db, monkeypatch):
    engine, client = exam_db
    previous, auth = submitted(engine, client, monkeypatch)
    page = next(p for p in previous["analysis"]["pages"] if p["role"] == "answer")
    image_reads = []
    fresh = model_response()

    async def model(prompt, image=None):
        if image:
            image_reads.append(prompt)
        return await fresh(prompt, image)

    monkeypatch.setattr(exam_grading, "exam_json", model)
    result = client.post(f"/api/exams/submissions/{previous['id']}/confirm-pages", headers=auth, json={
        "revision": previous["revision"],
        "pages": [{"role": "answer", "file": page["file"], "page": page["page"], "text": page["text"]}],
    })
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["state"] == "graded" and body["revision"] == previous["revision"] + 1
    assert image_reads == []
    confirmed = next(p for p in body["analysis"]["pages"] if p["role"] == "answer")
    assert confirmed["confirmed"] and confirmed["readable"] and confirmed["disputes"] == []


def test_confirm_refuses_another_learner_a_stale_revision_and_an_unknown_page(exam_db, monkeypatch):
    engine, client = exam_db
    previous, auth = submitted(engine, client, monkeypatch)
    page = previous["analysis"]["pages"][0]
    body = {"revision": previous["revision"],
            "pages": [{"role": page["role"], "file": page["file"], "page": page["page"], "text": "sửa"}]}
    url = f"/api/exams/submissions/{previous['id']}/confirm-pages"
    _, stranger = account(engine, "Người khác")
    assert client.post(url, headers=stranger, json=body).status_code == 404
    assert client.post(url, headers=auth, json=dict(body, revision=previous["revision"] + 5)).status_code == 409
    unknown = dict(body, pages=[{"role": "answer", "file": "khong-co.jpg", "page": 1, "text": "x"}])
    assert client.post(url, headers=auth, json=unknown).status_code == 422
    assert client.post(url, headers=auth, json=dict(body, pages=[])).status_code == 422
