"""Work done on the question paper itself ("combined" photos): one upload
field, each photo counts once in the page limit and is read once for the
printed questions and once for the learner's work."""
import fitz

from tests.test_exams import account, document, exam_db, model_response  # noqa: F401 - exam_db is a fixture
from app.install_exam_schema import install_exam_schema
from app.services import exam_grading
from app.services.exam_uploads import MAX_PAGES, ExamUpload, render_uploads


def photo():
    return ("trang.png", document("png"), "image/png")


def test_a_combined_photo_is_read_as_questions_and_as_work_but_counts_once(exam_db, monkeypatch):
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    prompts = []
    fake = model_response()

    async def model(prompt, image=None):
        if image:
            prompts.append(prompt)
        return await fake(prompt, image)

    monkeypatch.setattr(exam_grading, "exam_json", model)
    response = client.post("/api/exams/submissions", files=[("combined_files", photo())], headers=auth)
    assert response.status_code == 201, response.text
    body = response.json()
    assert [(f["role"], f["name"]) for f in body["files"]] == [("combined", "trang.png")]
    assert sorted(p["role"] for p in body["analysis"]["pages"]) == ["answer", "exam"]
    assert {p["file"] for p in body["analysis"]["pages"]} == {"trang.png"}
    assert body["state"] in ("graded", "needs_review")
    # each reading is told which part of the shared sheet is its own
    assert any(p.startswith("Đọc đề in") and "chỉ chép phần đề in" in p for p in prompts)
    assert any(p.startswith("Đọc nguyên văn chữ viết tay") and "chỉ chép phần học sinh" in p for p in prompts)


def test_separate_uploads_keep_their_prompts_unchanged(exam_db, monkeypatch):
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    prompts = []
    fake = model_response()

    async def model(prompt, image=None):
        prompts.append(prompt)
        return await fake(prompt, image)

    monkeypatch.setattr(exam_grading, "exam_json", model)
    files = [("exam_files", photo()), ("answer_files", photo())]
    assert client.post("/api/exams/submissions", files=files, headers=auth).status_code == 201
    assert not any("làm bài ngay trên đó" in p for p in prompts)


def test_submission_kind_must_be_one_or_the_other(exam_db):
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    url = "/api/exams/submissions"
    mixed = [("combined_files", photo()), ("answer_files", photo())]
    assert client.post(url, files=mixed, headers=auth).status_code == 422
    assert client.post(url, files=[("exam_files", photo())], headers=auth).status_code == 422
    assert client.post(url, files=[("official_files", photo())], headers=auth).status_code == 422
    too_many = [("combined_files", photo())] * (MAX_PAGES + 1)
    assert client.post(url, files=too_many, headers=auth).status_code == 422


def test_twelve_combined_photos_fit_the_page_limit_and_thirteen_do_not():
    image = document("png")
    pages = render_uploads([ExamUpload("combined", f"{i}.png", "image/png", image) for i in range(MAX_PAGES)])
    assert len(pages) == 2 * MAX_PAGES and all(p.on_paper for p in pages)
    try:
        render_uploads([ExamUpload("combined", f"{i}.png", "image/png", image) for i in range(MAX_PAGES + 1)])
    except Exception as exc:  # HTTPException 422
        assert getattr(exc, "status_code", None) == 422
    else:
        raise AssertionError("13 pages must be refused")


def test_a_combined_pdf_is_read_from_the_image_not_its_embedded_text():
    with fitz.open() as pdf:
        pdf.new_page(width=300, height=420).insert_text((15, 35), "Cau 1: 2 + 2 = ? Tra loi: 4")
        data = pdf.tobytes()
    pages = render_uploads([ExamUpload("combined", "de.pdf", "application/pdf", data)])
    assert [p.role for p in pages] == ["exam", "answer"]
    assert all(p.native_text == "" and p.image for p in pages)
