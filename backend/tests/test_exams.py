import asyncio
import json
import unicodedata
from decimal import Decimal
from uuid import UUID, uuid4

import fitz
import pytest
from fastapi.testclient import TestClient
from fastapi import HTTPException
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

from app.ai.errors import AIAccountError, AIServiceError
from app.config import settings
from app.database import Base, get_db
from app.install_exam_schema import install_exam_schema
from app.main import app
from app.models import Essay, User
from app.models.exam import ExamFile, ExamSubmission
from app.schemas.exam import GradingKey
from app.services import exam_grading
from app.services.essay_arithmetic import check_equation
from app.services.essay_service import validated_rubric
from app.services.exam_uploads import ExamPage, ExamUpload, render_uploads
from app.utils.security import create_access_token


@pytest.fixture
def exam_db(tmp_path, monkeypatch):
    # Image-first reading is enabled; the optional text-only mode is checked separately.
    monkeypatch.setattr(settings, "exam_handwriting_enabled", True)
    async def unexpected_call(*args, **kwargs):
        raise AssertionError("The exam tests must supply their own vision responses.")

    monkeypatch.setattr(exam_grading, "exam_json", unexpected_call)
    engine = create_engine("sqlite:///" + (tmp_path / "exam.db").as_posix())
    Base.metadata.create_all(engine, tables=[
        table for table in Base.metadata.sorted_tables if not table.info.get("explicit_install")
    ])

    def override_db():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    try:
        yield engine, TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def account(engine, name, role="student"):
    with Session(engine) as db:
        user = User(email=f"{uuid4().hex}@example.com", full_name=name, hashed_password="unused", role=role)
        db.add(user)
        db.commit()
        user_id = user.id
    return user_id, {"Authorization": "Bearer " + create_access_token({"sub": str(user_id)})}


def document(kind):
    with fitz.open() as pdf:
        page = pdf.new_page(width=300, height=420)
        page.insert_text((15, 35), "Exam fixture")
        if kind == "pdf":
            return pdf.tobytes()
        return page.get_pixmap().tobytes(kind)


def uploads(include_official=True):
    files = [
        ("exam_files", ("de.pdf", document("pdf"), "application/pdf")),
        ("answer_files", ("bai.png", document("png"), "image/png")),
    ]
    if include_official:
        files.append(("official_files", ("dap-an.jpg", document("jpeg"), "image/jpeg")))
    return files


def model_response(
    *, bad_quote=False, wrong_points=False, unreadable=False, missing_answer=False,
    conflicting_exam=False, conflicting_choice=False, conflicting_mark=False, full_grade=False,
):
    async def fake(prompt, image=None):
        if image:
            assert image.startswith(b"\xff\xd8\xff")
        if prompt.startswith("Đọc đề in"):
            response = {"readable": True, "text": "Câu 1 (2 điểm): A hoặc B\nCâu 2 (8 điểm): Giải x."}
        elif prompt.startswith("Đọc nguyên văn chữ viết tay"):
            response = {"readable": not unreadable, "text": "Câu 1: A\nCâu 2: $x=2$ vì chia cả hai vế",
                        "choices": [{"label": "1", "selected_options": ["B" if conflicting_mark else "A"]},
                                    {"label": "2", "selected_options": []}]}
        elif prompt.startswith("Đọc nguyên văn đáp án"):
            response = {"readable": True, "text": "Câu 1: B"}
        elif prompt.startswith("Xác định cấu trúc"):
            response = {"complete": not conflicting_exam, "total_points": 10, "questions": [
                {"id": "1", "prompt": "Chọn", "max_points": 2, "options": {"A": "Đáp án A", "B": "Đáp án B"}},
                {"id": "2", "prompt": "Giải $2x=4$.", "max_points": 8},
            ]}
        elif prompt.startswith("Ghép bài làm"):
            response = {"complete": True, "answers": [
                {"id": "1", "status": "answered", "selected_options": ["A"], "evidence_lines": [3]},
            ]}
            if not missing_answer:
                response["answers"].append({
                    "id": "2", "status": "answered", "text": "$x=2$ vì chia cả hai vế", "evidence_lines": [2],
                })
        elif prompt.startswith("Đối chiếu đề"):
            response = {"readable": True, "missing": ["2"], "keys": [{
                "id": "1", "correct_options": ["B"], "solution": "Đáp án B theo đề.", "evidence": "Câu 1: B",
            }]}
        elif prompt.startswith("Tự giải"):
            keys = [
                {"id": "2", "solution": "Chia hai vế cho 2: $x=2$.", "correct_options": ["A"],
                 "rubric": [{"label": "Tính x", "max_points": 8}]},
            ]
            if "Đáp án A" in prompt:
                keys.insert(0, {"id": "1", "correct_options": ["A"], "solution": "Chọn A.",
                                "rubric": [{"label": "Chọn đúng", "max_points": 2}]})
            response = {"complete": True, "keys": keys}
        elif prompt.startswith("Kiểm chứng độc lập"):
            response = {"complete": True, "choices": [{"id": "1", "correct_options": ["B" if conflicting_choice else "A"]}]}
        elif prompt.startswith("Giải thích ngắn"):
            response = {"supported": True, "correction": "Đối chiếu dữ kiện với phương án B."}
        elif prompt.startswith("Chấm bài làm"):
            response = {"readable": True, "feedback": "Còn thiếu bước kiểm tra.", "correction": "Thử thế $x=2$ vào đề.", "scores": [
                {"index": 1, "points": 9 if wrong_points else "6.25", "quote": "dữ liệu bịa" if bad_quote else "$x=2$",
                 "feedback": "Thiếu bước thế lại."},
            ]}
            if full_grade:
                response.pop("correction")
                response["scores"][0]["points"] = 8
        else:
            raise AssertionError(prompt[:80])
        return json.dumps(response, ensure_ascii=False)

    return fake


def test_schema_is_explicit(exam_db):
    engine, client = exam_db
    _, auth = account(engine, "Học sinh")
    response = client.get("/api/exams/history", headers=auth)
    assert response.status_code == 503
    assert not inspect(engine).has_table("exam_submissions")
    install_exam_schema(engine)
    install_exam_schema(engine)
    assert client.get("/api/exams/history", headers=auth).json() == []


@pytest.mark.parametrize("error", [
    AIAccountError("Chưa cấu hình khóa AI (OPENAI_API_KEY)."),
    AIAccountError("Tài khoản AI đã hết hạn mức."),
    AIServiceError("Dịch vụ AI chưa phản hồi hợp lệ."),
])
def test_ai_failure_is_reported_as_failed_not_as_an_unreadable_submission(exam_db, monkeypatch, error):
    """Grading runs after the upload is saved: an unavailable AI leaves the
    submission "failed" with the real reason, and it can be graded again
    without uploading the files again."""
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")

    async def unavailable(*args):
        raise error

    monkeypatch.setattr(exam_grading, "exam_json", unavailable)
    response = client.post("/api/exams/submissions", files=uploads(False), headers=auth)
    assert response.status_code == 201, response.text
    data = response.json()
    assert data["state"] == "failed" and data["analysis"]["reason"] == str(error)
    assert data["analysis"]["pages"] == [] and data["ai_total"] is None
    assert client.get("/api/exams/history", headers=auth).json()[0]["state"] == "failed"

    monkeypatch.setattr(exam_grading, "exam_json", model_response())
    again = client.post(f"/api/exams/submissions/{data['id']}/regrade", json={"revision": data["revision"]}, headers=auth)
    assert again.status_code == 200, again.text
    assert again.json()["state"] == "graded"


@pytest.mark.parametrize("include_official, score, source, full_grade", [
    (True, "6.25", "official", False), (False, "8.25", "ai", False), (True, "8", "official", True),
])
def test_personal_mixed_upload_history_and_private_files(exam_db, monkeypatch, include_official, score, source, full_grade):
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    _, outsider = account(engine, "Khác")
    monkeypatch.setattr(exam_grading, "exam_json", model_response(full_grade=full_grade))
    files = uploads(include_official)
    response = client.post("/api/exams/submissions", files=files, headers=auth)
    assert response.status_code == 201, response.text
    data = response.json()
    assert data["state"] == "graded"
    assert data["kind"] == "mixed"
    assert Decimal(data["ai_total"]) == Decimal(score)
    assert Decimal(data["max_total"]) == 10
    assert data["analysis"]["grades"][0]["source"] == source
    if include_official:
        assert data["analysis"]["grades"][0]["correction"] == "Đối chiếu dữ kiện với phương án B."
    assert "$x=2$" in data["analysis"]["grades"][1]["correction"]
    assert data["analysis"]["answers"][0]["evidence"] == "Dấu chọn câu 1: A"
    assert len(data["analysis"]["pages"]) == len(files)
    url = f"/api/exams/submissions/{data['id']}"
    assert client.get(url, headers=auth).json() == data
    assert client.get("/api/exams/history", headers=auth).json()[0]["id"] == data["id"]
    assert client.get("/api/exams/history", headers=outsider).json() == []
    assert client.get(url, headers=outsider).status_code == 404
    file_url = url + "/files/" + data["files"][1]["id"]
    assert client.get(file_url, headers=outsider).status_code == 404
    original = client.get(file_url, headers=auth)
    assert original.content == files[1][1][1]
    assert original.headers["cache-control"] == "private, no-store"


def test_submission_files_live_in_storage_not_in_the_database(exam_db, monkeypatch, isolated_storage):
    engine, client = exam_db
    install_exam_schema(engine)
    user_id, auth = account(engine, "Học sinh")
    monkeypatch.setattr(exam_grading, "exam_json", model_response())
    files = uploads(True)
    data = client.post("/api/exams/submissions", files=files, headers=auth).json()
    with Session(engine) as db:
        rows = db.query(ExamFile).filter_by(submission_id=UUID(data["id"])).order_by(ExamFile.position).all()
        assert [row.content for row in rows] == [None] * len(files)
        assert [row.storage_key for row in rows] == [
            f"exams/{user_id}/{data['id']}/{row.id}" for row in rows
        ]
    for sent, saved in zip(files, data["files"]):
        assert client.get(f"/api/exams/submissions/{data['id']}/files/{saved['id']}", headers=auth).content == sent[1][1]


def test_a_file_saved_before_storage_still_downloads(exam_db, monkeypatch):
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    monkeypatch.setattr(exam_grading, "exam_json", model_response())
    data = client.post("/api/exams/submissions", files=uploads(False), headers=auth).json()
    with Session(engine) as db:
        row = db.query(ExamFile).filter_by(submission_id=UUID(data["id"]), position=0).one()
        row.storage_key, row.content = None, b"%PDF-old"
        db.commit()
        file_id = row.id
    assert client.get(f"/api/exams/submissions/{data['id']}/files/{file_id}", headers=auth).content == b"%PDF-old"


def test_storage_failure_saves_nothing(exam_db, monkeypatch, isolated_storage):
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    monkeypatch.setattr(exam_grading, "exam_json", model_response())
    from app.services.storage import StorageError

    calls = []
    real_put = isolated_storage.put

    async def failing_put(key, data, content_type="application/octet-stream"):
        calls.append(key)
        if len(calls) == 2:
            raise StorageError("R2 down")
        await real_put(key, data, content_type)

    monkeypatch.setattr(isolated_storage, "put", failing_put)
    response = client.post("/api/exams/submissions", files=uploads(False), headers=auth)
    assert response.status_code == 503
    assert client.get("/api/exams/history", headers=auth).json() == []
    from app.services.storage import StorageError as Missing
    with pytest.raises(Missing):
        isolated_storage.backend.get(calls[0])


@pytest.mark.parametrize("problem", [
    "unreadable", "bad_quote", "wrong_points", "missing_answer", "conflicting_exam", "conflicting_choice", "conflicting_mark",
])
def test_uncertain_inputs_never_get_a_score(exam_db, monkeypatch, problem):
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    monkeypatch.setattr(exam_grading, "exam_json", model_response(**{problem: True}))
    result = client.post("/api/exams/submissions", files=uploads(problem != "conflicting_choice"), headers=auth)
    assert result.status_code == 201, result.text
    data = result.json()
    assert data["state"] == "needs_review"
    assert data["ai_total"] is None
    expected = {"bad_quote": ["1"], "wrong_points": ["1"], "missing_answer": ["1"], "conflicting_mark": ["2"]}
    assert [grade["id"] for grade in data["analysis"]["grades"]] == expected.get(problem, [])
    assert data["analysis"]["reason"]


def test_regrade_rereads_legacy_ocr_instead_of_reusing_old_wrong_transcripts(exam_db, monkeypatch):
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    monkeypatch.setattr(exam_grading, 'exam_json', model_response(bad_quote=True))
    response = client.post('/api/exams/submissions', files=uploads(), headers=auth)
    assert response.status_code == 201 and response.json()['state'] == 'needs_review'
    previous = response.json()
    with Session(engine) as db:
        row = db.get(ExamSubmission, UUID(previous['id']))
        analysis = json.loads(row.analysis)
        for page in analysis['pages']:
            page.pop('ocr_version', None)
        analysis['pages'][0]['text'] = 'Legacy OCR: wrong data.'
        row.analysis = json.dumps(analysis)
        db.commit()
    calls = []
    fresh_model = model_response()

    async def fresh(prompt, image=None):
        if image:
            calls.append(image)
        return await fresh_model(prompt, image)

    monkeypatch.setattr(exam_grading, 'exam_json', fresh)
    result = client.post(f"/api/exams/submissions/{previous['id']}/regrade", json={'revision': previous['revision']}, headers=auth)
    assert result.status_code == 200 and result.json()['state'] == 'graded'
    assert len(calls) == 3
    assert all(page['ocr_version'] == exam_grading.EXAM_OCR_VERSION for page in result.json()['analysis']['pages'])
    assert 'Legacy OCR' not in result.json()['analysis']['pages'][0]['text']


def test_partial_readable_choices_are_graded_without_guessing_a_total(exam_db, monkeypatch):
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    data = [
        ("1", "Số có hai chữ số bé hơn 90 và lớn hơn 87 là:", {"A": "88", "B": "90", "C": "89", "D": "91"}, ""),
        ("2", "Kết quả của phép tính 4+65−23 là:", {"A": "86", "B": "46", "C": "42", "D": "82"}, ""),
        ("3", "Bố đi công tác một tuần và hai chức ngày. Hỏi bố đi bao nhiêu ngày?", {"A": "21 ngày", "B": "9 ngày", "C": "27 ngày"},
         "Cụm ‘hai chức’ chưa rõ."),
        ("4", "Mẹ Lan năm nay 42 tuổi, mẹ hơn chị Lan 22 tuổi. Hỏi chị Lan năm nay bao nhiêu tuổi?",
         {"A": "20 tuổi", "B": "64 tuổi", "C": "24 tuổi"}, "Câu có thông tin không đầy đủ để tính tuổi."),
        ("5", "Hình vẽ dưới đây có bao nhiêu tam giác?", {"A": "3", "B": "4", "C": "5", "D": "6"}, "Thiếu dữ kiện hình vẽ."),
        ("6", "Viết số gồm có 9 chục 8 đơn vị.", {}, ""),
        ("7", "Trong các số 89; 98; 79; 87; 97, số lớn nhất là:", {"A": "98", "B": "89", "C": "97", "D": "79"}, ""),
    ]
    questions = [
        {"id": qid, "prompt": prompt, "options": options, "review_reason": issue,
         "excerpt": f"Bài {qid}. {prompt}" + "".join(f"\n{letter}. {text}" for letter, text in options.items())}
        for qid, prompt, options, issue in data
    ]
    mark_values = [("1", "B", "88"), ("2", "B", "86"), ("3", "C", "9 ngày"), ("4", "B", "64 tuổi"),
                   ("5", "C", "5"), ("6", "B", "5 chục 7 đơn vị"), ("7", "B", "89")]
    image_reads = []

    async def model(prompt, image=None):
        if image:
            image_reads.append(image)
        if prompt.startswith("Đọc đề in"):
            response = {"readable": True, "text": "\n\n".join(x["excerpt"] for x in questions)}
        elif prompt.startswith("Đọc nguyên văn chữ viết tay"):
            response = {
                "readable": False,
                "text": "\n".join(f"Bài {qid}. {letter}. {value}" for qid, letter, value in mark_values),
                "choices": [{"label": f"Bài {qid}.", "selected_options": [letter]} for qid, letter, _ in mark_values],
            }
        elif prompt.startswith("Tách các câu"):
            response = {"questions": questions}
        elif prompt.startswith("Giải độc lập"):
            assert "tam giác" not in prompt and "42 tuổi" not in prompt and "số lớn nhất" not in prompt
            response = {"keys": [
                {"id": "1", "correct_options": ["A"], "solution": "88 nằm giữa 87 và 90."},
                {"id": "2", "correct_options": ["B"], "solution": "4 + 65 - 23 = 46."},
            ]}
        else:
            raise AssertionError(prompt[:75])
        return json.dumps(response, ensure_ascii=False)

    monkeypatch.setattr(exam_grading, "exam_json", model)
    response = client.post("/api/exams/submissions", files=uploads(False), headers=auth)
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["state"] == "needs_review"
    assert result["ai_total"] is None and result["max_total"] is None
    grades = result["analysis"]["grades"]
    assert [(item["id"], item["correct_options"], Decimal(item["points"])) for item in grades] == [
        ("4", ["A"], Decimal(0)), ("7", ["A"], Decimal(0)),
    ]
    items = {item["id"]: item["reason"] for item in result["analysis"]["review_items"]}
    assert set(items) == {"1", "2", "3", "5", "6"}
    assert "nhiều phương án" in items["1"] and "chưa khớp" in items["2"]
    assert items["5"] == "Thiếu dữ kiện hình vẽ."
    saved = client.get(f"/api/exams/submissions/{result['id']}", headers=auth).json()
    assert saved["analysis"]["review_items"] == result["analysis"]["review_items"]
    with Session(engine) as db:
        legacy = db.get(ExamSubmission, UUID(result["id"]))
        legacy.analysis = json.dumps({"state": "needs_review", "pages": saved["analysis"]["pages"]})
        db.commit()
    retry = client.post(f"/api/exams/submissions/{result['id']}/regrade", json={"revision": 1}, headers=auth)
    assert retry.status_code == 200, retry.text
    assert retry.json()["analysis"]["grades"] == grades
    # Two initial pages plus one bounded reread of the uncertain answer;
    # regrading still reuses the stored OCR and does not read images again.
    assert retry.json()["ai_total"] is None and len(image_reads) == 3


def test_retry_chickens_problem_uses_saved_ocr_and_keeps_the_history_entry(exam_db, monkeypatch):
    engine, client = exam_db
    install_exam_schema(engine)
    _, owner = account(engine, "Học sinh")
    _, outsider = account(engine, "Người khác")
    question = "Bài toán: Nhà An có 9 con gà, mẹ đem bán 3 con gà. Hỏi nhà An còn lại mấy con gà?"
    answer = "Bài giải: Số gà còn lại là 9 – 3 = 6 (con). Đáp số: 6 con gà."
    first_pass = {"complete": False, "reason": "Đề thiếu cấu trúc và không có câu trắc nghiệm.", "questions": []}

    async def first_attempt(prompt, image=None):
        if prompt.startswith("Đọc đề in"):
            return json.dumps({"readable": True, "text": question})
        if prompt.startswith("Đọc nguyên văn chữ viết tay"):
            return json.dumps({"readable": True, "text": answer})
        if prompt.startswith("Xác định cấu trúc"):
            return json.dumps(first_pass)
        assert prompt.startswith("Xác minh dữ liệu OCR")
        return json.dumps({"complete": False})

    monkeypatch.setattr(exam_grading, "exam_json", first_attempt)
    response = client.post("/api/exams/submissions", files=uploads(False), headers=owner)
    assert response.status_code == 201
    prior = response.json()
    assert prior["state"] == "needs_review"
    assert prior["ai_total"] is None
    path = f"/api/exams/submissions/{prior['id']}/regrade"

    async def model(prompt, image=None):
        assert image is None, "Readable OCR should be reused."
        if prompt.startswith("Xác định cấu trúc"):
            value = first_pass
        elif prompt.startswith("Xác minh dữ liệu OCR"):
            value = {"complete": True, "printed_points": None}
        elif prompt.startswith("Ghép bài làm"):
            assert question in prompt
            value = {"complete": True, "answers": [{"id": "1", "status": "answered", "text": answer, "evidence_lines": [1]}]}
        elif prompt.startswith("Tự giải"):
            assert answer not in prompt
            value = {"complete": True, "keys": [{"id": "1", "solution": "Còn lại 6 con gà.",
                     "rubric": [{"label": "Lập phép trừ đúng", "max_points": 6},
                                {"label": "Nêu kết quả và đơn vị", "max_points": 4}]}]}
        elif prompt.startswith("Chấm bài làm"):
            value = {"readable": True, "feedback": "Phép tính, kết quả và đơn vị đều đúng.", "scores": [
                {"index": 1, "points": 6, "quote": "$9 - 3 = 6$", "feedback": "Phép trừ đúng."},
                {"index": 2, "points": 4, "quote": "6 con gà", "feedback": "Kết quả và đơn vị đúng."},
            ]}
        else:
            raise AssertionError(prompt[:80])
        return json.dumps(value, ensure_ascii=False)

    monkeypatch.setattr(exam_grading, "exam_json", model)
    assert client.post(path, json={"revision": 1}, headers=outsider).status_code == 404
    assert client.post(path, json={"revision": 2}, headers=owner).status_code == 409
    retry = client.post(path, json={"revision": 1}, headers=owner)
    assert retry.status_code == 200, retry.text
    data = retry.json()
    assert data["id"] == prior["id"] and data["revision"] == 2
    assert data["files"] == prior["files"]
    assert data["state"] == "graded" and data["kind"] == "written"
    assert Decimal(data["ai_total"]) == Decimal(data["max_total"]) == 10
    assert "tạm dùng tổng 10 điểm" in data["analysis"]["reason"]
    assert data["analysis"]["questions"][0]["prompt"] == question
    assert len(client.get("/api/exams/history", headers=owner).json()) == 1
    assert client.post(path, json={"revision": 2}, headers=owner).status_code == 409


@pytest.mark.asyncio
async def test_unnumbered_question_with_missing_figure_is_still_held(monkeypatch):
    async def model(prompt, image=None):
        if prompt.startswith("Xác định cấu trúc"):
            return '{"complete":false,"questions":[]}'
        assert prompt.startswith("Xác minh dữ liệu OCR")
        return json.dumps({"complete": False, "reason": "Thiếu hình tam giác được nhắc trong đề."})

    monkeypatch.setattr(exam_grading, "exam_json", model)
    from app.schemas.exam import PageReading

    result = await exam_grading.analyze_submission([], page_readings=[
        PageReading(role="exam", file="de.png", page=1, readable=True, text="Dựa vào hình bên, hãy tính diện tích tam giác."),
        PageReading(role="answer", file="bai.png", page=1, readable=True, text="Diện tích là 18 cm²."),
    ])
    assert result.state == "needs_review" and result.total is None
    assert result.reason == "Thiếu hình tam giác được nhắc trong đề."


def test_missing_and_invalid_uploads(exam_db):
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    files = uploads()
    assert client.post("/api/exams/submissions", files=files[1:2], headers=auth).status_code == 422
    invalid = ("answer_files", ("not.png", b"<html>test", "image/png"))
    assert client.post("/api/exams/submissions", files=[files[0], invalid], headers=auth).status_code == 422
    assert client.get("/api/exams/history", headers=auth).json() == []


def test_generated_rubric_fits_the_question_scale_exactly():
    key = GradingKey(id="1", solution="Giải", rubric=[
        {"label": "Phương pháp", "max_points": 1},
        {"label": "Lập luận", "max_points": 1},
        {"label": "Kết quả", "max_points": 1},
    ])
    allocated = exam_grading.fit_generated_rubric(key, Decimal("2"))
    assert [item.max_points for item in allocated.rubric] == [Decimal("0.67"), Decimal("0.67"), Decimal("0.66")]


def test_native_pdf_keeps_both_embedded_text_and_the_image():
    question = "Question 1: Solve 2x = 4 and show the two steps."
    with fitz.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 50), question)
        content = pdf.tobytes()
    exam, answer = render_uploads([
        ExamUpload("exam", "de.pdf", "application/pdf", content),
        ExamUpload("answer", "bai.pdf", "application/pdf", content),
    ])
    assert exam.native_text == question
    assert answer.native_text == question
    assert answer.image.startswith(b"\xff\xd8\xff")


@pytest.mark.parametrize("role", ["exam", "answer", "official"])
@pytest.mark.parametrize("overlay", ["image", "annotation"])
def test_pdf_with_visual_content_still_requires_image_reading(overlay, role):
    with fitz.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 50), "A printed question with handwritten answers underneath.")
        if overlay == "image":
            page.insert_image(fitz.Rect(40, 80, 200, 250), stream=document("png"))
        else:
            page.add_ink_annot([[(50, 100), (80, 140), (120, 100)]])
        content = pdf.tobytes()
    answer, = render_uploads([ExamUpload(role, "bai.pdf", "application/pdf", content)])
    assert answer.native_text == ""


def text_pdf(text):
    with fitz.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 50), text)
        return pdf.tobytes()


@pytest.mark.parametrize("role", ["exam", "answer", "official"])
def test_short_pdfs_keep_their_embedded_text(role):
    answer, = render_uploads([ExamUpload(role, "bai.pdf", "application/pdf", text_pdf("x = 2"))])
    assert answer.native_text == "x = 2"


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["exam", "answer", "official"])
async def test_upload_uses_image_reading_first_when_enabled(monkeypatch, role):
    monkeypatch.setattr(settings, "exam_handwriting_enabled", True)
    page = ExamPage(role, "bai.pdf", 1, b"jpeg", "Embedded PDF text")
    calls = []

    async def model(prompt, image=None):
        calls.append(image)
        return json.dumps({"readable": True, "text": "Text read from the image", "choices": []})

    monkeypatch.setattr(exam_grading, "exam_json", model)
    readings = await exam_grading.read_pages([page], asyncio.Semaphore(4))
    assert readings[0].text == "Text read from the image"
    assert readings[0].readable and calls == [b"jpeg"]


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["exam", "answer", "official"])
@pytest.mark.parametrize("failure", ["unreadable", "empty", "uncertain", "json", "service", "none"])
async def test_upload_falls_back_to_pdf_text_when_image_reading_fails(monkeypatch, failure, role):
    monkeypatch.setattr(settings, "exam_handwriting_enabled", True)
    page = ExamPage(role, "bai.pdf", 1, b"jpeg", "Original selectable PDF text")
    calls = []

    async def model(prompt, image=None):
        calls.append(image)
        if failure == "service":
            raise AIServiceError("Dịch vụ AI chưa sẵn sàng.")
        if failure == "none":
            return None
        if failure == "json":
            return "invalid JSON"
        return json.dumps({"readable": failure != "unreadable", "choices": [],
                           "text": "" if failure == "empty" else "[không đọc được]" if failure == "uncertain" else "Uncertain OCR"})

    monkeypatch.setattr(exam_grading, "exam_json", model)
    readings = await exam_grading.read_pages([page], asyncio.Semaphore(4))
    assert readings[0].readable and readings[0].text == page.native_text
    assert readings[0].choices == [] and calls == [b"jpeg"]


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["exam", "answer", "official"])
async def test_page_without_pdf_text_remains_unreadable_when_image_reading_fails(monkeypatch, role):
    monkeypatch.setattr(settings, "exam_handwriting_enabled", True)

    async def model(*args):
        return json.dumps({"readable": False, "text": "", "choices": []})

    monkeypatch.setattr(exam_grading, "exam_json", model)
    readings = await exam_grading.read_pages([ExamPage(role, "scan.pdf", 1, b"jpeg")], asyncio.Semaphore(4))
    assert not readings[0].readable and not readings[0].text


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["exam", "answer", "official"])
@pytest.mark.parametrize("native_text", ["Selectable PDF text", ""])
async def test_absent_image_uses_pdf_text_without_an_ocr_call(monkeypatch, role, native_text):
    monkeypatch.setattr(settings, "exam_handwriting_enabled", True)

    async def unexpected(*args):
        raise AssertionError("A page with no image must not trigger image OCR.")

    monkeypatch.setattr(exam_grading, "exam_json", unexpected)
    readings = await exam_grading.read_pages([ExamPage(role, "page.pdf", 1, b"", native_text)], asyncio.Semaphore(4))
    assert readings[0].text == native_text
    assert readings[0].readable == bool(native_text)


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["exam", "answer", "official"])
async def test_image_service_error_is_preserved_when_there_is_no_pdf_text(monkeypatch, role):
    monkeypatch.setattr(settings, "exam_handwriting_enabled", True)

    async def unavailable(*args):
        raise AIServiceError("Dịch vụ AI chưa sẵn sàng.")

    monkeypatch.setattr(exam_grading, "exam_json", unavailable)
    with pytest.raises(HTTPException) as exc:
        await exam_grading.read_pages([ExamPage(role, "scan.png", 1, b"jpeg")], asyncio.Semaphore(4))
    assert exc.value.status_code == 503


def test_handwritten_answer_reading_and_grading_are_disabled(exam_db, monkeypatch):
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    monkeypatch.setattr(settings, "exam_handwriting_enabled", False)
    files = [("answer_files", ("bai.png", document("png"), "image/png"))]
    files.append(("exam_files", ("de.pdf", text_pdf("Explain how photosynthesis supports life on Earth."), "application/pdf")))
    response = client.post("/api/exams/submissions", headers=auth, files=files)
    assert response.status_code == 422 and "viết tay" in response.json()["detail"]
    assert client.get("/api/exams/history", headers=auth).json() == []


def test_written_pdf_is_graded_from_embedded_text_without_image_ocr(exam_db, monkeypatch):
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    monkeypatch.setattr(settings, "exam_handwriting_enabled", False)
    prompt_text = "Explain how photosynthesis supports life on Earth."
    answer_text = "Photosynthesis makes oxygen and food for living organisms."

    async def model(prompt, image=None):
        assert image is None, "A typed written PDF must not require image OCR."
        if prompt.startswith("Xác định cấu trúc"):
            response = {"complete": True, "questions": [{"id": "1", "prompt": prompt_text, "max_points": 10}]}
        elif prompt.startswith("Ghép bài làm"):
            assert answer_text in prompt
            response = {"complete": True, "answers": [
                {"id": "1", "status": "answered", "text": answer_text, "evidence_lines": [1]},
            ]}
        elif prompt.startswith("Tự giải"):
            response = {"complete": True, "keys": [{"id": "1", "solution": "Explain oxygen and food production.",
                         "rubric": [{"label": "Content", "max_points": 10}]}]}
        else:
            assert prompt.startswith("Chấm bài làm")
            response = {"readable": True, "scores": [{"index": 1, "points": 8, "quote": answer_text,
                         "feedback": "Cần giải thích thêm."}], "feedback": "Đúng các ý chính.",
                         "correction": "Giải thích thêm vai trò của thức ăn."}
        return json.dumps(response, ensure_ascii=False)

    monkeypatch.setattr(exam_grading, "exam_json", model)
    result = client.post("/api/exams/submissions", headers=auth, files=[
        ("exam_files", ("de.pdf", text_pdf(prompt_text), "application/pdf")),
        ("answer_files", ("bai.pdf", text_pdf(answer_text), "application/pdf")),
    ])
    assert result.status_code == 201, result.text
    data = result.json()
    assert data["state"] == "graded" and data["kind"] == "written"
    assert Decimal(data["ai_total"]) == 8
    answer_page = next(page for page in data["analysis"]["pages"] if page["role"] == "answer")
    assert answer_page["readable"] and answer_page["text"] == answer_text


@pytest.mark.parametrize("model_output,reason", [
    ({"complete": False, "reason": "Chưa xác định được các ý của đề.", "questions": [
        {"id": "1", "prompt": "Giải thích", "max_points": 1},
        {"id": "2", "prompt": "So sánh", "max_points": 1},
    ]}, "Chưa xác định được các ý của đề."),
    ({"complete": True, "total_points": 2, "questions": [
        {"id": "1", "prompt": "Câu gồm hai ý", "max_points": 2},
        {"id": "1.a", "prompt": "Giải thích", "max_points": 1},
        {"id": "1.b", "prompt": "So sánh", "max_points": 1},
    ]}, "Tổng điểm trên đề không khớp với điểm từng câu."),
    ("invalid JSON", "Chưa nhận diện được đầy đủ đề thi."),
])
def test_native_pdf_structure_errors_keep_the_original_reason_when_handwriting_is_off(
    exam_db, monkeypatch, model_output, reason,
):
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    monkeypatch.setattr(settings, "exam_handwriting_enabled", False)
    calls = []

    async def model(prompt, image=None):
        assert image is None, "Text PDF failures must not trigger handwriting OCR."
        calls.append(prompt)
        assert prompt.startswith("Xác định cấu trúc")
        return json.dumps(model_output, ensure_ascii=False) if isinstance(model_output, dict) else model_output

    monkeypatch.setattr(exam_grading, "exam_json", model)
    result = client.post("/api/exams/submissions", headers=auth, files=[
        ("exam_files", ("de.pdf", text_pdf("Question 1 (2 points): a) Explain preprocessing. b) Compare tokenization methods."), "application/pdf")),
        ("answer_files", ("bai.pdf", text_pdf("1a. Preprocessing normalizes text. 1b. Tokenization splits text into units."), "application/pdf")),
    ])
    assert result.status_code == 201, result.text
    data = result.json()
    assert data["state"] == "needs_review" and data["ai_total"] is None
    assert data["analysis"]["reason"] == reason
    assert data["analysis"]["grades"] == []
    assert all(page["readable"] and page["text"] for page in data["analysis"]["pages"])
    assert len(calls) == 1


def test_mixed_pdf_still_reads_choice_marks_from_the_image(exam_db, monkeypatch):
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    calls = []
    fake = model_response()

    async def model(prompt, image=None):
        if prompt.startswith("Đọc nguyên văn chữ viết tay"):
            calls.append(image)
        return await fake(prompt, image)

    monkeypatch.setattr(exam_grading, "exam_json", model)
    result = client.post("/api/exams/submissions", headers=auth, files=[
        uploads(False)[0],
        ("answer_files", ("bai.pdf", text_pdf("Printed options A and B do not identify a selected answer."), "application/pdf")),
    ])
    assert result.status_code == 201, result.text
    data = result.json()
    assert data["state"] == "graded" and data["kind"] == "mixed"
    assert data["analysis"]["answers"][0]["selected_options"] == ["A"]
    assert len(calls) == 1 and calls[0].startswith(b"\xff\xd8\xff")


def typed_marks(monkeypatch, *replies, calls=None):
    """The typed essay page grades through exam_grading (one shared grader):
    answer each model call with the next reply (a WrittenMark-shaped dict)."""
    queue = list(replies)

    async def model(prompt, image=None):
        if calls is not None:
            calls.append(prompt)
        reply = queue.pop(0) if len(queue) > 1 else queue[0]
        return reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)

    monkeypatch.setattr(exam_grading, "exam_json", model)


def mark(*scores, feedback="Nhận xét chung.", correction="Cách sửa."):
    return {"readable": True, "feedback": feedback, "correction": correction, "scores": [
        {"index": index, "points": points, "quote": quote, "feedback": "Nhận xét tiêu chí."}
        for index, (points, quote) in enumerate(scores, 1)
    ]}


def no_model(monkeypatch):
    async def unexpected_call(*args, **kwargs):
        raise AssertionError("This essay must not reach the model.")

    monkeypatch.setattr(exam_grading, "exam_json", unexpected_call)


def test_typed_essay_never_saves_a_fallback_score(exam_db, monkeypatch):
    engine, client = exam_db
    _, auth = account(engine, "Học sinh")
    typed_marks(monkeypatch, {"scores": []})
    response = client.post("/api/essays/grade", headers=auth, json={
        "prompt": "Tính x", "rubric": [{"criterion": "Phương pháp", "max": 2}], "essay": "x = 2",
    })
    assert response.status_code == 503
    assert client.get("/api/essays/", headers=auth).json()["essays"] == []


def test_typed_essay_reports_the_ai_account_problem(exam_db, monkeypatch):
    """Out of quota is said as such, not as "AI chưa trả điểm hợp lệ"."""
    engine, client = exam_db
    _, auth = account(engine, "Học sinh")

    async def out_of_quota(prompt, image=None):
        raise AIAccountError("Tài khoản AI đã hết hạn mức (OpenAI). Vui lòng báo quản trị viên.")

    monkeypatch.setattr(exam_grading, "exam_json", out_of_quota)
    response = client.post("/api/essays/grade", headers=auth, json={
        "prompt": "Nêu vai trò quang hợp", "rubric": "Nội dung - 2", "essay": "Cây xanh tạo ra ôxi.",
    })
    assert response.status_code == 503
    assert "hết hạn mức" in response.json()["detail"]
    assert client.get("/api/essays/", headers=auth).json()["essays"] == []


@pytest.mark.parametrize("rubric", [
    "Nội dung - -2", "Nội dung - 0", "Nội dung - 2 điểm thừa",
    "Nội dung - 2\nLập luận - không hợp lệ", "Nội dung", "", "  \n ",
    [], None, {}, ["Nội dung"], [{}], [{"criterion": "Nội dung"}],
    [{"criterion": " ", "max": 2}], [{"criterion": 1, "max": 2}],
    [{"criterion": "Nội dung", "max": True}],
    [{"criterion": "Nội dung", "max": float("inf")}],
    [{"criterion": "Nội dung", "max": float("nan")}],
    "Nội dung - 2\nnội dung - 3",
    "Nội dung - 0,333", "Nội dung - 101", "Nội dung - 60\nLập luận - 41",
    "\n".join(f"Ý {i} - 1" for i in range(13)),
])
def test_typed_rubric_rejects_invalid_or_ambiguous_criteria(rubric):
    with pytest.raises(HTTPException) as exc:
        validated_rubric(rubric)
    assert exc.value.status_code == 422


@pytest.mark.parametrize("rubric", [
    " Nội dung - 2,5đ\n\nLập luận: 3 điểm ",
    [{"criterion": " Nội dung ", "max": 2.5}, {"criterion": "Lập luận", "max": 3}],
])
def test_typed_rubric_preserves_all_valid_criteria(rubric):
    assert validated_rubric(rubric) == [
        {"criterion": "Nội dung", "max": 2.5}, {"criterion": "Lập luận", "max": 3},
    ]


@pytest.mark.parametrize("field,size,name", [
    ("prompt", 5001, "Đề bài tối đa 5.000"), ("rubric", 3001, "Barem tối đa 3.000"), ("essay", 16001, "Bài làm tối đa 16.000"),
])
def test_typed_essay_too_long_is_refused_before_the_model(exam_db, monkeypatch, field, size, name):
    engine, client = exam_db
    _, auth = account(engine, "Học sinh")
    no_model(monkeypatch)
    body = {"prompt": "Đề", "rubric": "Nội dung - 2", "essay": "Bài làm"}
    body[field] = ("Nội dung - 2\n" + "a" * size) if field == "rubric" else "a" * size
    response = client.post("/api/essays/grade", headers=auth, json=body)
    assert response.status_code == 422
    assert name in response.json()["detail"]
    assert client.get("/api/essays/", headers=auth).json()["essays"] == []


def test_typed_essay_at_the_limits_is_graded(exam_db, monkeypatch):
    engine, client = exam_db
    _, auth = account(engine, "Học sinh")
    essay = "Cây xanh tạo ra ôxi. " + "a" * (16000 - 21)
    typed_marks(monkeypatch, mark((2, "Cây xanh tạo ra ôxi.")))
    response = client.post("/api/essays/grade", headers=auth, json={
        "prompt": "Đ" * 5000, "rubric": "Nội dung - 2", "essay": essay,
    })
    assert response.status_code == 200, response.text


def test_invalid_typed_rubric_is_rejected_before_grading_or_saving(exam_db, monkeypatch):
    engine, client = exam_db
    _, auth = account(engine, "Học sinh")
    no_model(monkeypatch)
    response = client.post("/api/essays/grade", headers=auth, json={
        "prompt": "Giải thích", "rubric": "Nội dung - 2\nLập luận - sai", "essay": "Bài làm",
    })
    assert response.status_code == 422
    assert client.get("/api/essays/", headers=auth).json()["essays"] == []


@pytest.mark.parametrize("points,quote", [
    (2, None), (2, ""), (2, "Câu không có trong bài làm"), (2, 123),
    (0, "Câu không có trong bài làm"),
])
def test_typed_essay_rejects_unsupported_quotes_without_saving(exam_db, monkeypatch, points, quote):
    engine, client = exam_db
    _, auth = account(engine, "Học sinh")
    reply = mark((points, ""))
    reply["scores"][0]["quote"] = quote
    typed_marks(monkeypatch, reply)
    response = client.post("/api/essays/grade", headers=auth, json={
        "prompt": "Nêu vai trò quang hợp", "rubric": "Nội dung - 2", "essay": "Em chưa biết.",
    })
    assert response.status_code == 503
    assert client.get("/api/essays/", headers=auth).json()["essays"] == []


def test_typed_essay_gets_one_correction_round(exam_db, monkeypatch):
    """Like exam answers: an unsupported quote is sent back once with the
    reason; a corrected reply is then accepted."""
    engine, client = exam_db
    _, auth = account(engine, "Học sinh")
    calls = []
    typed_marks(monkeypatch, mark((2, "Câu bịa")), mark((2, "Cây xanh tạo ra ôxi.")), calls=calls)
    response = client.post("/api/essays/grade", headers=auth, json={
        "prompt": "Nêu vai trò quang hợp", "rubric": "Nội dung - 2", "essay": "Cây xanh tạo ra ôxi.",
    })
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 2 and len(calls) == 2
    assert "validation_error" in calls[1]


@pytest.mark.parametrize("points,quote", [(2, "Cây xanh tạo ra ôxi."), (0, "")])
def test_typed_essay_accepts_supported_evidence_and_zero_without_a_quote(exam_db, monkeypatch, points, quote):
    engine, client = exam_db
    _, auth = account(engine, "Học sinh")
    typed_marks(monkeypatch, mark((points, quote)))
    response = client.post("/api/essays/grade", headers=auth, json={
        "prompt": "Nêu vai trò quang hợp", "rubric": "Nội dung - 2",
        "essay": unicodedata.normalize("NFD", "Cây xanh\n  tạo ra ôxi."),
    })
    assert response.status_code == 200, response.text
    assert response.json()["total"] == points


def test_typed_essay_keeps_barem_order_and_recomputes_totals(exam_db, monkeypatch):
    engine, client = exam_db
    _, auth = account(engine, "Học sinh")
    reply = mark((1, "x = 2"), (6, "Chia hai vế cho 2"))
    reply["scores"].reverse()  # the index, not the order, says which criterion
    reply["total"] = 999
    typed_marks(monkeypatch, reply)
    response = client.post("/api/essays/grade", headers=auth, json={
        "prompt": "Giải thích cách giải 2x = 4", "rubric": "Nội dung - 2\nLập luận - 8",
        "essay": "Chia hai vế cho 2, ta được x = 2.",
    })
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["total"] == 7 and data["max_total"] == 10
    assert [(s["criterion"], s["score"], s["max"]) for s in data["scores"]] == [
        ("Nội dung", 1, 2), ("Lập luận", 6, 8),
    ]
    saved = client.get("/api/essays/", headers=auth).json()["essays"][0]
    assert saved["total"] == 7 and saved["feedback"]["scores"] == data["scores"]
    assert saved["feedback"]["correction"] == "Cách sửa."


@pytest.mark.parametrize("scores", [
    [{"points": 1}, {"index": 2, "points": 1}],
    [{"index": 3, "points": 1}, {"index": 2, "points": 1}],
    [{"index": 1, "points": 1}, {"index": 1, "points": 1}],
    [{"index": 1, "points": -1}, {"index": 2, "points": 1}],
    [{"index": 1, "points": 3}, {"index": 2, "points": 1}],
    [{"index": 1, "points": "NaN"}, {"index": 2, "points": 1}],
    [{"index": 1, "points": "Infinity"}, {"index": 2, "points": 1}],
    [{"index": 1, "points": 1}],
])
def test_typed_essay_rejects_invalid_criterion_scores_without_saving(exam_db, monkeypatch, scores):
    engine, client = exam_db
    _, auth = account(engine, "Học sinh")
    typed_marks(monkeypatch, {"readable": True, "feedback": "Nhận xét.", "scores": [
        score | {"quote": "x = 2", "feedback": "Nhận xét tiêu chí."} for score in scores
    ]})
    response = client.post("/api/essays/grade", headers=auth, json={
        "prompt": "Giải thích cách giải", "rubric": "Nội dung - 2\nLập luận - 8", "essay": "x = 2",
    })
    assert response.status_code == 503
    assert client.get("/api/essays/", headers=auth).json()["essays"] == []


@pytest.mark.parametrize(("prompt", "answer", "rubric", "expected"), [
    ("11 + 1 = ?", "11 + 1 = 12", "đúng - 10", 10),
    ("11 + 1 = ?", "11 + 1 = 13", "đúng - 10", 0),
    ("11 + 1 = ?", "11 + 1 = 13 = 12", "đúng - 10", 0),
    ("Tính 0,1 + 0,2", "Đáp số: 0,3", "Kết quả đúng - 7", 7),
    ("(5 − 1) × 2 = ?", "8", "đúng - 10", 10),
    ("1 ÷ 3 = ?", "1/3", "đúng - 10", 10),
    ("11 = 10 + x\nvậy x = ?", "x=1", "đúng - 10", 10),
    ("11 = 10 + x\nvậy x = ?", "x=2", "đúng - 10", 0),
    ("Tìm x: 2(x - 1) = 5", "Vậy: x = 7/2", "Kết quả đúng - 7", 7),
    ("Giải phương trình 3y + 4 = y - 2", "y = -3", "Đáp án đúng - 10", 10),
    ("Tìm t biết t + 0,5 = 1", "Đáp số: t = 1/2", "đúng - 10", 10),
    ("11 = 10 + x\nx = ?", "11 - 10 = 1\n⇒ x = 1", "đúng - 10", 10),
])
def test_typed_calculation_grades_exactly_without_an_llm(exam_db, monkeypatch, prompt, answer, rubric, expected):
    engine, client = exam_db
    _, auth = account(engine, "Học sinh")

    no_model(monkeypatch)
    response = client.post("/api/essays/grade", headers=auth, json={
        "prompt": prompt, "rubric": rubric, "essay": answer,
    })
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["mode"] == "calculation"
    assert data["total"] == data["scores"][0]["score"] == expected
    assert data["scores"][0]["quote"] == answer
    if prompt.startswith("11 = 10 + x"):
        assert data["scores"][0]["feedback"] == "Nghiệm của phương trình là x = 1."
    assert client.get("/api/essays/", headers=auth).json()["essays"][0]["total"] == expected


@pytest.mark.parametrize("prompt", [
    "x*x = 1", "4/x = 2", "x + 1 = x + 1", "x + 1 = x + 2", "x + y = 2", "Tìm y: x + 1 = 2",
])
def test_calculation_only_solves_supported_equations_with_a_unique_answer(prompt):
    assert check_equation(prompt, "x = 1") is None


def test_calculation_does_not_replace_rubrics_that_assess_explanation(exam_db, monkeypatch):
    engine, client = exam_db
    _, auth = account(engine, "Học sinh")
    calls = []
    typed_marks(monkeypatch, mark((8, "x = 1"), (0, ""), feedback="Kết quả đúng. Cần giải thích."), calls=calls)
    response = client.post("/api/essays/grade", headers=auth, json={
        "prompt": "11 = 10 + x", "rubric": "Đúng - 8\nGiải thích cách tính - 2", "essay": "x = 1",
    })
    assert response.status_code == 200
    assert response.json()["mode"] == "llm"
    assert response.json()["total"] == 8
    assert "Giải thích cách tính" in calls[0] and '"answer": "x = 1"' in calls[0]


def test_classroom_submit_review_regrade_and_finalize(exam_db, monkeypatch):
    engine, client = exam_db
    install_exam_schema(engine)
    _, teacher = account(engine, "Giáo viên", "teacher")
    _, other_teacher = account(engine, "Giáo viên khác", "teacher")
    student_id, student = account(engine, "Học sinh")
    _, other_student = account(engine, "Bạn cùng lớp")
    _, outsider = account(engine, "Người ngoài")
    room = client.post("/api/classes/", headers=teacher, json={"name": "Lớp thử"}).json()
    for member in (student, other_student, other_teacher):
        assert client.post("/api/classes/join", headers=member, json={"code": room["code"]}).status_code == 200
    base = f"/api/classes/{room['id']}"
    path = base + "/assignments"
    questions = [
        {"id": "1", "prompt": "Chọn", "max_points": 2, "options": {"A": "Đáp án A", "B": "Đáp án B"},
         "correct_options": ["A"], "solution": "Chọn A."},
        {"id": "2", "prompt": "Giải $2x=4$.", "max_points": 8, "rubric": [{"label": "Tính x", "max_points": 8}],
         "solution": "Chia hai vế cho 2."},
    ]
    payload = {"title": "Đề kết hợp", "questions": questions}
    assert client.post(path, json=payload, headers=student).status_code == 403
    assert client.post(path, json=payload, headers=other_teacher).status_code == 404
    assert client.get(path, headers=outsider).status_code == 404
    result = client.post(path, json=payload, headers=teacher)
    assert result.status_code == 201, result.text
    assignment_id = result.json()["id"]
    assert result.json()["questions"][0]["correct_options"] == ["A"]
    assignment_path = path + "/" + assignment_id
    detail = client.get(assignment_path, headers=student).json()
    assert all("correct_options" not in question and "rubric" not in question and "solution" not in question
               for question in detail["questions"])
    submission_path = assignment_path + "/submissions"
    monkeypatch.setattr(exam_grading, "exam_json", model_response())
    files = uploads()[1:2]
    assert client.post(submission_path, files=files, headers=outsider).status_code == 404
    assert client.post(submission_path, files=files, headers=teacher).status_code == 403
    result = client.post(submission_path, files=files, headers=student)
    assert result.status_code == 201, result.text
    submitted = result.json()
    submission_id = submitted["id"]
    assert Decimal(submitted["ai_total"]) == Decimal("8.25")
    assert submitted["official"] is None
    assert not submitted["analysis"]["grades"] and not submitted["analysis"]["pages"]
    assert client.get(path, headers=student).json()[0]["submission_id"] == submission_id
    assert client.get(path, headers=teacher).json()[0]["submission_count"] == 1
    assert client.get("/api/exams/history", headers=student).json() == []
    assert client.post(submission_path, files=files, headers=student).status_code == 409
    assert client.get(submission_path, headers=student).status_code == 403
    assert client.get(submission_path, headers=other_teacher).status_code == 404
    assert client.get(submission_path, headers=teacher).json()[0]["student_name"] == "Học sinh"
    detail_path = "/api/exams/submissions/" + submission_id
    assert client.get(detail_path, headers=other_student).status_code == 403
    assert client.get(detail_path, headers=other_teacher).status_code == 404
    teacher_view = client.get(detail_path, headers=teacher).json()
    assert teacher_view["analysis"]["grades"][0]["correct_options"] == ["A"]
    assert teacher_view["analysis"]["pages"][0]["readable"]
    original = detail_path + "/files/" + submitted["files"][0]["id"]
    assert client.get(original, headers=teacher).content == files[0][1][1]
    assert client.get(original, headers=other_teacher).status_code == 404

    mutation_path = submission_path + "/" + submission_id
    assert client.post(mutation_path + "/regrade", json={"revision": 1}, headers=student).status_code == 403
    regrade = client.post(mutation_path + "/regrade", json={"revision": 1}, headers=teacher)
    assert regrade.status_code == 200, regrade.text
    assert regrade.json()["revision"] == 2
    scores = [{"id": "1", "points": 2}, {"id": "2", "points": "7.50"}]
    finalize = {"revision": 2, "scores": scores, "comment": "Kiểm tra nghiệm sau khi giải."}
    assert client.post(mutation_path + "/finalize", json=finalize | {"revision": 1}, headers=teacher).status_code == 409
    assert client.post(mutation_path + "/finalize", json=finalize | {
        "scores": [scores[0], {"id": "2", "points": 9}],
    }, headers=teacher).status_code == 422
    assert client.post(mutation_path + "/finalize", json=finalize, headers=teacher).status_code == 200
    student_view = client.get(detail_path, headers=student).json()
    assert student_view["state"] == "finalized"
    assert Decimal(student_view["official"]["total"]) == Decimal("9.50")
    assert Decimal(student_view["ai_total"]) == Decimal("8.25")
    assert "nghiệm" in student_view["official"]["comment"]
    assert client.post(mutation_path + "/regrade", json={"revision": 3}, headers=teacher).status_code == 409

    with Session(engine) as db:
        db.add(Essay(user_id=student_id, class_id=None, prompt="Riêng tư", rubric="[]", essay="Riêng tư", status="pending"))
        db.commit()
    assert client.get(base + "/members", headers=student).status_code == 403
    assert client.get(base + "/members", headers=other_teacher).status_code == 404
    assert len(client.get(base + "/members", headers=teacher).json()) == 4  # teacher, two students, other teacher
    assert client.get(base + "/essays/pending", headers=teacher).status_code == 404  # the old pending list is gone


def test_migration_moves_old_files_to_storage_once(exam_db, monkeypatch, isolated_storage):
    from app.migrate_exam_files import move_files

    engine, client = exam_db
    install_exam_schema(engine)
    user_id, auth = account(engine, "Học sinh")
    monkeypatch.setattr(exam_grading, "exam_json", model_response())
    data = client.post("/api/exams/submissions", files=uploads(False), headers=auth).json()
    with Session(engine) as db:  # as saved before files moved to storage
        for row in db.query(ExamFile).filter_by(submission_id=UUID(data["id"])):
            row.content, row.storage_key = isolated_storage.backend.get(row.storage_key), None
        db.commit()
        assert asyncio.run(move_files(db, apply=False))[0] == 2
        assert db.query(ExamFile).filter(ExamFile.content.isnot(None)).count() == 2
        assert asyncio.run(move_files(db, apply=True))[0] == 2
        assert db.query(ExamFile).filter(ExamFile.content.isnot(None)).count() == 0
        assert asyncio.run(move_files(db, apply=True))[0] == 0
    for saved in data["files"]:
        assert client.get(f"/api/exams/submissions/{data['id']}/files/{saved['id']}", headers=auth).status_code == 200


def test_class_list_counts_members_in_one_query_however_many_classes(exam_db):
    from sqlalchemy import event

    engine, client = exam_db
    _, teacher = account(engine, "Giáo viên", "teacher")
    students = [account(engine, f"Học sinh {i}")[1] for i in range(3)]
    codes = set()
    for name, joining in (("Lớp A", students[:1]), ("Lớp B", students), ("Lớp C", [])):
        room = client.post("/api/classes/", headers=teacher, json={"name": name}).json()
        codes.add(room["code"])
        assert len(room["code"]) == 6 and room["students"] == 1  # the teacher
        for student in joining:
            assert client.post("/api/classes/join", headers=student, json={"code": room["code"]}).json()["students"] >= 2
    assert len(codes) == 3
    statements = []

    def tick(*args):
        statements.append(args[2])

    event.listen(engine, "before_cursor_execute", tick)
    try:
        listed = client.get("/api/classes/", headers=teacher).json()
    finally:
        event.remove(engine, "before_cursor_execute", tick)
    assert {room["name"]: room["students"] for room in listed} == {"Lớp A": 2, "Lớp B": 4, "Lớp C": 1}
    assert sum("count(" in sql.lower() for sql in statements) == 1
