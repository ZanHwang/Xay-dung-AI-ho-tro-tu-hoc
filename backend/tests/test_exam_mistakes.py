"""Personalisation from grading (G5): each missed question is tagged with a
topic and a kind of mistake, kept per learner, replaced on regrading, and
summed up by topic."""
import asyncio
import json
from decimal import Decimal

from app.ai import llm
from app.install_exam_schema import install_exam_schema
from app.schemas.exam import AnalysisOut, Question, QuestionGrade
from app.services import exam_grading
from app.services.exam_mistakes import tag_mistakes
from tests.test_exams import account, exam_db, model_response, uploads  # noqa: F401 - exam_db is a fixture


def grade(qid, points):
    return QuestionGrade(id=qid, points=Decimal(points), max_points=Decimal(5), feedback="Sai dấu.",
                         correction="Đổi dấu.", source="ai")


def analysis():
    return AnalysisOut(questions=[Question(id=q, prompt=f"Câu {q}", max_points=Decimal(5)) for q in "123"],
                       grades=[grade("1", 5), grade("2", 0), grade("3", 2)])


def tagger(answer, asked=None):
    async def generate(prompt, **kwargs):
        if asked is not None:
            asked.append((prompt, kwargs))
        return answer
    return generate


def test_only_missed_questions_are_tagged_with_known_kinds(monkeypatch):
    asked = []
    monkeypatch.setattr(llm.llm_manager, "generate", tagger(json.dumps({"mistakes": [
        {"id": "2", "topic": "Tích  phân", "error_type": "tinh_toan", "summary": "Sai dấu."},
        {"id": "3", "topic": "Tích phân", "error_type": "bịa", "summary": "x"},
        {"id": "1", "topic": "Không hỏi", "error_type": "khac"},
    ]}), asked))
    tagged = asyncio.run(tag_mistakes(analysis()))
    assert [(t.id, t.topic, t.error_type) for t in tagged] == [("2", "Tích phân", "tinh_toan"), ("3", "Tích phân", "khac")]
    (prompt, kwargs), = asked
    assert '"id": "1"' not in prompt and kwargs["temperature"] == 0.0


def test_nothing_missed_or_the_ai_down_means_no_tags_and_no_failure(monkeypatch):
    right = AnalysisOut(grades=[grade("1", 5)])
    assert asyncio.run(tag_mistakes(right)) == []

    async def down(prompt, **kwargs):
        raise RuntimeError("down")
    monkeypatch.setattr(llm.llm_manager, "generate", down)
    assert asyncio.run(tag_mistakes(analysis())) == []


def test_a_graded_paper_keeps_its_mistakes_and_regrading_replaces_them(exam_db, monkeypatch):
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    _, stranger = account(engine, "Người khác")
    monkeypatch.setattr(exam_grading, "exam_json", model_response())
    monkeypatch.setattr(llm.llm_manager, "generate", tagger(json.dumps({"mistakes": [
        {"id": "2", "topic": "Phương trình bậc nhất", "error_type": "thieu_buoc", "summary": "Thiếu bước thử lại."}]})))
    body = client.post("/api/exams/submissions", files=uploads(), headers=auth).json()
    assert any(Decimal(g["points"]) < Decimal(g["max_points"]) for g in body["analysis"]["grades"])
    summary = client.get("/api/exams/mistakes", headers=auth).json()
    assert summary["total"] == 1
    topic, = summary["topics"]
    assert topic["topic"] == "Phương trình bậc nhất" and topic["count"] == 1 and topic["error_types"] == {"thieu_buoc": 1}
    assert summary["error_types"][0]["label"] == "Thiếu bước, thiếu ý"
    assert summary["recent"][0]["summary"] == "Thiếu bước thử lại."
    assert client.get("/api/exams/mistakes", headers=stranger).json()["total"] == 0
    # graded again: the paper's mistakes are replaced, not added
    page = next(p for p in body["analysis"]["pages"] if p["role"] == "answer")
    again = client.post(f"/api/exams/submissions/{body['id']}/confirm-pages", headers=auth, json={
        "revision": body["revision"], "pages": [{"role": "answer", "file": page["file"], "page": page["page"], "text": page["text"]}]})
    assert again.status_code == 200, again.text
    assert client.get("/api/exams/mistakes", headers=auth).json()["total"] == 1


def test_known_topics_are_offered_for_reuse(monkeypatch):
    asked = []
    monkeypatch.setattr(llm.llm_manager, "generate", tagger(json.dumps({"mistakes": []}), asked))
    asyncio.run(tag_mistakes(analysis(), ["Tích phân - diện tích", "Đạo hàm"]))
    (prompt, _), = asked
    assert "dùng lại ĐÚNG tên đó" in prompt and "Tích phân - diện tích" in prompt
    asked.clear()
    asyncio.run(tag_mistakes(analysis()))
    assert "dùng lại" not in asked[0][0]
