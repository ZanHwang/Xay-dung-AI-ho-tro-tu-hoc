"""Personalisation from grading (G5): each missed question is tagged with a
topic and a kind of mistake, kept per learner, replaced on regrading, and
summed up by topic."""
import asyncio
import json
from decimal import Decimal

from app.ai import llm
from app.install_exam_schema import install_exam_schema
from app.schemas.exam import AnalysisOut, Question, QuestionGrade, RecognizedAnswer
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
    todo = client.get("/api/exams/mistakes", headers=auth).json()
    assert (todo["left"], todo["fixed"]) == (1, 0)
    topic, = todo["topics"]
    question, = topic["questions"]
    asked = next(q for q in body["analysis"]["questions"] if q["id"] == "2")
    graded = next(g for g in body["analysis"]["grades"] if g["id"] == "2")
    assert topic["topic"] == "Phương trình bậc nhất" and question["question_id"] == "2"
    assert question["prompt"] == asked["prompt"] and question["solution"] == graded["correction"]
    assert client.get("/api/exams/mistakes", headers=stranger).json() == {"left": 0, "fixed": 0, "topics": []}
    # dealt with: off the list, counted - and only its owner can say so
    mark = lambda done, who=auth: client.put(f"/api/exams/mistakes/{question['id']}", json={"done": done}, headers=who).status_code
    assert mark("understood", stranger) == 404 and mark("bịa") == 422
    assert mark("understood") == 204
    assert client.get("/api/exams/mistakes", headers=auth).json() == {"left": 0, "fixed": 1, "topics": []}
    assert mark("skipped") == 204
    assert client.get("/api/exams/mistakes", headers=auth).json() == {"left": 0, "fixed": 0, "topics": []}
    # graded again: the paper's mistakes are replaced, not added; a skipped question stays skipped
    page = next(p for p in body["analysis"]["pages"] if p["role"] == "answer")
    again = client.post(f"/api/exams/submissions/{body['id']}/confirm-pages", headers=auth, json={
        "revision": body["revision"], "pages": [{"role": "answer", "file": page["file"], "page": page["page"], "text": page["text"]}]})
    assert again.status_code == 200, again.text
    assert client.get("/api/exams/mistakes", headers=auth).json()["left"] == 0
    question["id"] = _only_mistake(engine)
    assert mark(None) == 204
    assert client.get("/api/exams/mistakes", headers=auth).json()["left"] == 1


def _only_mistake(engine) -> str:
    from sqlalchemy.orm import Session
    from app.models.exam_mistake import ExamMistake
    with Session(engine) as db:
        return str(db.query(ExamMistake).one().id)


def test_many_mistakes_are_tagged_in_groups_and_one_lost_answer_loses_only_its_group(monkeypatch):
    asked = []

    async def generate(prompt, **kwargs):
        asked.append(prompt)
        if len(asked) == 2:
            return '{"mistakes": [{"id": "16", "topic": "cắt ng'  # cut off at max_tokens
        ids = [item["id"] for item in json.loads(prompt.split("Dữ liệu:\n")[1])]
        return json.dumps({"mistakes": [{"id": i, "topic": "Đạo hàm", "error_type": "khac"} for i in ids]})

    monkeypatch.setattr(llm.llm_manager, "generate", generate)
    many = [str(n) for n in range(1, 36)]
    paper = AnalysisOut(questions=[Question(id=q, prompt=f"Câu {q}", max_points=Decimal(5)) for q in many],
                        grades=[grade(q, 0) for q in many])
    tagged = asyncio.run(tag_mistakes(paper))
    assert len(asked) == 3 and [t.id for t in tagged] == many[:15] + many[30:]
    assert "dùng lại" not in asked[0] and "Đạo hàm" in asked[2]  # later groups reuse the names already given


def test_a_choice_question_comes_with_what_is_needed_to_do_it_again(exam_db):
    from datetime import datetime
    from uuid import uuid4
    from sqlalchemy.orm import Session
    from app.models.exam import ExamSubmission
    from app.models.exam_mistake import ExamMistake
    engine, client = exam_db
    install_exam_schema(engine)
    user_id, auth = account(engine, "Học sinh")
    options = {"A": "+3", "B": "+4"}
    paper = AnalysisOut(
        state="graded",
        questions=[Question(id=i, prompt=f"Câu hỏi {i}", max_points=Decimal(1), options=options) for i in ("16", "17", "18")],
        answers=[RecognizedAnswer(id="16", status="answered", selected_options=["B"]), RecognizedAnswer(id="17", status="blank")],
        grades=[QuestionGrade(id=i, points=Decimal(p), max_points=Decimal(1), correct_options=["A"], feedback="Không khớp.",
                              correction="Vì sao A.", source="ai", confidence="low") for i, p in (("16", 0), ("17", 0), ("18", 1))],
    )
    with Session(engine) as db:
        row = ExamSubmission(id=uuid4(), user_id=user_id, title="Bài", analysis=paper.model_dump_json(), created_at=datetime.utcnow())
        db.add(row)
        # 18 is right now and 99 is gone (the paper was graded again): neither is shown
        db.add_all(ExamMistake(user_id=user_id, submission_id=row.id, question_id=q, topic="Số oxi hóa", error_type="khac")
                   for q in ("17", "16", "18", "99"))
        db.commit()
    todo = client.get("/api/exams/mistakes", headers=auth).json()
    assert todo["left"] == 2
    first, second = todo["topics"][0]["questions"]
    assert (first["question_id"], first["options"], first["picked"], first["right"]) == ("16", options, ["B"], ["A"])
    assert first["solution"] == "Vì sao A." and first["unsure"] and not first["several"] and not first["blank"]
    assert second["question_id"] == "17" and second["blank"]


def test_the_done_column_is_added_once_and_keeps_the_rows():
    from sqlalchemy import create_engine, text
    from app.migrate_exam_mistakes import add_done_column
    with create_engine("sqlite://").begin() as connection:
        connection.execute(text("CREATE TABLE exam_mistakes (id INTEGER, topic TEXT)"))
        connection.execute(text("INSERT INTO exam_mistakes VALUES (1, 'x')"))
        assert "Chưa có" in add_done_column(connection, apply=False)
        assert "Đã thêm" in add_done_column(connection, apply=True)
        assert "Đã có" in add_done_column(connection, apply=True)
        assert connection.execute(text("SELECT id, topic, done FROM exam_mistakes")).all() == [(1, "x", None)]


def test_known_topics_are_offered_for_reuse(monkeypatch):
    asked = []
    monkeypatch.setattr(llm.llm_manager, "generate", tagger(json.dumps({"mistakes": []}), asked))
    asyncio.run(tag_mistakes(analysis(), ["Tích phân - diện tích", "Đạo hàm"]))
    (prompt, _), = asked
    assert "dùng lại ĐÚNG tên đó" in prompt and "Tích phân - diện tích" in prompt
    asked.clear()
    asyncio.run(tag_mistakes(analysis()))
    assert "dùng lại" not in asked[0][0]


def test_the_result_is_saved_before_the_mistakes_are_tagged(exam_db, monkeypatch):
    # G 7.1: tagging (one more AI call) no longer delays the result
    from sqlalchemy.orm import Session
    from app.models.exam import ExamSubmission
    from app.services import exam_service
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    monkeypatch.setattr(exam_grading, "exam_json", model_response())
    seen = []

    async def generate(prompt, **kwargs):
        with Session(engine) as db:
            row = db.query(ExamSubmission).one()
            seen.append((json.loads(row.analysis)["state"], row.id in exam_service._tagging))
        return json.dumps({"mistakes": [{"id": "2", "topic": "Phương trình", "error_type": "tinh_toan"}]})

    monkeypatch.setattr(llm.llm_manager, "generate", generate)
    body = client.post("/api/exams/submissions", files=uploads(), headers=auth).json()
    assert seen == [("graded", True)]
    paper = client.get(f"/api/exams/submissions/{body['id']}/mistakes", headers=auth).json()
    assert paper["ready"] is True
    assert [(i["question_id"], i["topic"], i["times"]) for i in paper["items"]] == [("2", "Phương trình", 1)]
    _, stranger = account(engine, "Người khác")
    assert client.get(f"/api/exams/submissions/{body['id']}/mistakes", headers=stranger).status_code == 404


def test_topics_differing_only_in_punctuation_or_case_are_one():
    # G 7.3
    from app.services.exam_mistakes import topic_key
    assert topic_key("Tích phân - diện tích") == topic_key("tích phân: diện  tích") == "tích phân diện tích"
    assert topic_key("Đạo hàm") != topic_key("Đạo hàm cấp hai")


def _mistakes(db_rows):
    from types import SimpleNamespace
    from uuid import uuid4
    paper = uuid4()
    return [SimpleNamespace(topic=t, error_type="tinh_toan", summary="", submission_id=paper, question_id=str(i),
                            created_at=at) for i, (t, at) in enumerate(db_rows)]


class FakeQuery:
    def __init__(self, rows):
        self.rows = rows

    def filter(self, *args):
        return self

    def order_by(self, *args):
        return self

    def all(self):
        return sorted(self.rows, key=lambda r: r.created_at, reverse=True)


class FakeDb:
    def __init__(self, rows):
        self.rows = rows

    def query(self, *args):
        return FakeQuery(self.rows)


def test_recent_mistakes_rank_above_more_numerous_old_ones():
    # G 7.2: 3 mistakes 4 months ago weigh less than 2 this week; counts still shown
    from datetime import datetime, timedelta
    from app.services.exam_mistakes import known_topics, ranked_topics
    now = datetime.utcnow()
    rows = _mistakes([("Lượng giác", now - timedelta(days=120))] * 3
                     + [("Tích phân - diện tích", now - timedelta(days=2)), ("tích phân: diện tích", now - timedelta(days=1))])
    latest_first = sorted(rows, key=lambda row: row.created_at, reverse=True)
    assert [(name, len(items)) for name, items in ranked_topics(latest_first)] == [("tích phân: diện tích", 2), ("Lượng giác", 3)]
    # the tagger is offered one name per topic
    assert sorted(known_topics(FakeDb(rows), None)) == ["Lượng giác", "tích phân: diện tích"]


def test_parts_of_one_topic_are_one_entry():
    from datetime import datetime, timedelta
    from app.services.exam_mistakes import ranked_topics
    now = datetime.utcnow()
    names = ["Số oxi hóa - hợp chất", "Số oxi hóa - hợp chất", "Số oxi hóa - CaH$_2$", "Phản ứng oxi hóa - khử", "TF-IDF - tính toán IDF"]
    rows = _mistakes([(name, now - timedelta(minutes=i)) for i, name in enumerate(names)])
    assert [(name, len(items)) for name, items in ranked_topics(rows)] == [
        ("Số oxi hóa", 3), ("Phản ứng oxi hóa - khử", 1), ("TF-IDF - tính toán IDF", 1),
    ]


def test_the_tagger_sees_the_options_and_what_was_picked(monkeypatch):
    asked = []
    monkeypatch.setattr(llm.llm_manager, "generate", tagger(json.dumps({"mistakes": []}), asked))
    question = Question(id="1", prompt="Số oxi hóa của Fe trong Fe2O3 là", max_points=Decimal(1), options={"A": "+3", "B": "3+"})
    missed = QuestionGrade(id="1", points=Decimal(0), max_points=Decimal(1), correct_options=["A"],
                           feedback="Lựa chọn của bạn không khớp đáp án.", correction="+3", source="ai")
    answer = RecognizedAnswer(id="1", status="answered", selected_options=["B"], evidence="khoanh B")
    asyncio.run(tag_mistakes(AnalysisOut(questions=[question], answers=[answer], grades=[missed])))
    data, = json.loads(asked[0][0].split("Dữ liệu:\n")[1])
    assert data["options"] == {"A": "+3", "B": "3+"} and data["chosen"] == ["B"] and data["right"] == ["A"]
    assert data["blank"] is False and "feedback" not in data


def _paper(db, user_id, prompts, days_ago, wrong, state="graded"):
    """A graded paper whose questions `wrong` (by number) were missed."""
    from datetime import datetime, timedelta
    from uuid import uuid4
    from app.models.exam import ExamSubmission
    from app.models.exam_mistake import ExamMistake
    at = datetime.utcnow() - timedelta(days=days_ago)
    paper = AnalysisOut(
        state=state, questions=[Question(id=str(n), prompt=text, max_points=Decimal(5)) for n, text in enumerate(prompts, 1)],
        grades=[grade(str(n), 0 if n in wrong else 5) for n in range(1, len(prompts) + 1)] if state == "graded" else [],
    )
    row = ExamSubmission(id=uuid4(), user_id=user_id, title="Bài", analysis=paper.model_dump_json(), created_at=at)
    db.add(row)
    db.add_all(ExamMistake(user_id=user_id, submission_id=row.id, question_id=str(n), topic="Số oxi hóa",
                           error_type="khai_niem", created_at=at) for n in wrong)
    return row.id


CHEMISTRY = ["Số oxi hóa của lưu huỳnh trong $H_2SO_4$ là", "Số oxi hóa của carbon trong $CH_4$ là",
             "Chất nhường electron được gọi là", "Dấu hiệu nhận biết phản ứng oxi hóa khử là"]
# the same paper, read a little differently
CHEMISTRY_AGAIN = ["Số oxi hoá của lưu huỳnh trong hợp chất $\\mathrm{H_2SO_4}$ là", "Số oxi hóa của carbon trong CH₄ là",
                   "Chất nhường electron được gọi là", "Dấu hiệu để nhận biết phản ứng oxi hóa khử là"]
OTHER = ["Số oxi hóa của nitrogen trong $HNO_3$ là", "Tính đạo hàm của $x^5$", "Chất nhận proton được gọi là"]


def test_a_paper_handed_in_again_counts_once_with_its_latest_grading(exam_db):
    from sqlalchemy.orm import Session
    engine, client = exam_db
    install_exam_schema(engine)
    user_id, auth = account(engine, "Học sinh")
    with Session(engine) as db:
        old = _paper(db, user_id, CHEMISTRY, 9, [1, 2, 3])
        _paper(db, user_id, OTHER, 5, [1])
        new = _paper(db, user_id, CHEMISTRY_AGAIN, 1, [2])
        _paper(db, user_id, CHEMISTRY, 0, [], state="failed")  # not graded: takes nobody's place
        db.commit()
    todo = client.get("/api/exams/mistakes", headers=auth).json()
    questions = todo["topics"][0]["questions"]
    assert todo["left"] == 2 and len(questions) == 2
    assert questions[0]["submission_id"] == str(new) and questions[0]["prompt"] == CHEMISTRY_AGAIN[1]
    # opened by itself, an older version still shows its own mistakes - not added to the newer ones
    items = client.get(f"/api/exams/submissions/{old}/mistakes", headers=auth).json()["items"]
    assert [item["times"] for item in items] == [4, 4, 4]


def test_a_paper_is_deleted_with_its_files_and_mistakes(exam_db, monkeypatch):
    from sqlalchemy.orm import Session
    from app.models.exam import ExamFile, ExamSubmission
    from app.models.exam_mistake import ExamMistake
    from app.services import exam_service
    engine, client = exam_db
    install_exam_schema(engine)
    _, auth = account(engine, "Học sinh")
    _, stranger = account(engine, "Người khác")
    monkeypatch.setattr(exam_grading, "exam_json", model_response())
    monkeypatch.setattr(llm.llm_manager, "generate", tagger(json.dumps({"mistakes": [
        {"id": "2", "topic": "Phương trình", "error_type": "tinh_toan"}]})))
    dropped = []

    async def delete_prefix(prefix):
        dropped.append(prefix)
    paper, other = (client.post("/api/exams/submissions", files=uploads(), headers=auth).json()["id"] for _ in range(2))
    monkeypatch.setattr(exam_service.storage, "delete_prefix", delete_prefix)
    assert client.delete(f"/api/exams/submissions/{paper}", headers=stranger).status_code == 404 and not dropped
    assert client.delete(f"/api/exams/submissions/{paper}", headers=auth).status_code == 204
    assert len(dropped) == 1 and paper in dropped[0]
    assert [item["id"] for item in client.get("/api/exams/history", headers=auth).json()] == [other]
    with Session(engine) as db:
        assert db.query(ExamSubmission).count() == 1
        assert {str(f.submission_id) for f in db.query(ExamFile)} == {other} == {str(m.submission_id) for m in db.query(ExamMistake)}
    assert client.delete(f"/api/exams/submissions/{paper}", headers=auth).status_code == 404
