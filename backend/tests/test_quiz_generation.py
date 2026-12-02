"""Quizzes and Lộ trình topics (region 3): written from the learner's own
documents only, the right part of them, checked in one call; topics from the
whole document; few database round trips. No real AI, Qdrant or server."""
import asyncio
import json
import logging
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.ai.errors import AIAccountError
from app.ai.llm import llm_manager
from app.ai.qdrant_store import qdrant_store
from app.ai.rag import RAGPipeline
from app.database import Base, get_db
from app.main import app
from app.models import Document, DocumentStatus, Quiz, QuizQuestion, QuizResult, QuizAnswer, Subject, TopicLesson, User
import app.services.quiz_service as quiz_module
from app.services.quiz_service import QuizService


@pytest.fixture
def sessions(tmp_path):
    engine = create_engine("sqlite:///" + (tmp_path / "quiz.db").as_posix(), connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    yield sessionmaker(autocommit=False, autoflush=False, bind=engine), engine
    engine.dispose()


@pytest.fixture
def client(sessions):
    factory, _ = sessions

    def override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.fixture
def world(sessions):
    """One user with a subject and one ready document."""
    factory, _ = sessions
    with factory() as db:
        user = User(email="hoc@example.com", hashed_password="x", full_name="Học")
        db.add(user)
        db.flush()
        subject = Subject(user_id=user.id, name="NLP")
        db.add(subject)
        db.flush()
        doc = Document(user_id=user.id, subject_id=subject.id, filename="Week5.pdf", file_path="documents/w5",
                       file_type="pdf", status=DocumentStatus.READY)
        db.add(doc)
        db.commit()
        return {"user": user.id, "subject": subject.id, "doc": doc.id}


class FakeAI:
    def __init__(self):
        self.generated = 0
        self.generate_calls = []
        self.verify_calls = []
        self.reject = set()  # question texts the check turns down
        self.repeat_text = None  # a question text every round proposes first

    async def generate_quiz(self, topic, num_questions, difficulty, context=None, subject=None, excluded=None):
        self.generate_calls.append({"topic": topic, "count": num_questions, "context": context or ""})
        out = []
        if self.repeat_text:
            out.append({"question_text": self.repeat_text, "options": ["a", "b", "c", "d"], "correct_answer": 0})
        for _ in range(num_questions):
            self.generated += 1
            out.append({"question_text": f"Câu {self.generated}", "options": ["a", "b", "c", "d"],
                        "correct_answer": "B", "explanation": "vì vậy"})
        return out

    async def verify_quiz_questions(self, subject, topic, questions, context=None):
        self.verify_calls.append([q["question_text"] for q in questions])
        return [{"ok": q["question_text"] not in self.reject, "reason": ""} for q in questions]


@pytest.fixture
def ai(monkeypatch):
    fake = FakeAI()
    monkeypatch.setattr(llm_manager, "generate_quiz", fake.generate_quiz)
    monkeypatch.setattr(llm_manager, "verify_quiz_questions", fake.verify_quiz_questions)
    return fake


@pytest.fixture
def material(monkeypatch):
    """Document search and the whole-document read, recorded."""
    seen = {"searches": [], "whole": [], "hits": 12}

    async def search(self, query, user_id, document_ids=None, limit=5, score_threshold=None, vector=None):
        seen["searches"].append({"query": query, "threshold": score_threshold, "limit": limit})
        return [{"id": f"s{i}", "content": f"[Trang {i}] về {query}", "document_name": "Week5.pdf", "score": 0.5}
                for i in range(min(limit, seen["hits"]))]

    async def chunks(user_id, document_id):
        seen["whole"].append(document_id)
        return [{"id": f"c{i}", "content": f"[Trang {i // 4 + 1}] đoạn {i}", "document_name": "Week5.pdf",
                 "chunk_index": i} for i in range(200)]

    monkeypatch.setattr(RAGPipeline, "search_documents", search)
    monkeypatch.setattr(qdrant_store, "document_chunks", chunks)
    return seen


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# Quiz material and the check (VĐ1, VĐ2, VĐ5)
# ---------------------------------------------------------------------------

def test_a_topic_quiz_is_written_from_that_topic_of_the_learners_document(sessions, world, ai, material):
    factory, _ = sessions
    ai.reject = {"Câu 2", "Câu 5", "Câu 7", "Câu 9", "Câu 11"}  # 14 proposed, 5 turned down: a second round fills the gap
    with factory() as db:
        quiz = run(QuizService(db).create_next_quiz(
            world["user"], world["subject"], topic="Stemming", num_questions=10, document_id=world["doc"],
        ))
        texts = [q.question_text for q in quiz.questions]
        assert len(texts) == 10 and not ai.reject & set(texts)
        assert {q.topic for q in quiz.questions} == {"Stemming"}
        assert quiz.source == "ai" and quiz.topic == "Stemming" and quiz.document_id == world["doc"]

    assert material["searches"] == [{"query": "Stemming", "threshold": None, "limit": 12}]  # once, by the topic
    assert material["whole"] == []
    assert len(ai.generate_calls) == 2 and all("về Stemming" in call["context"] for call in ai.generate_calls)
    assert len(ai.verify_calls) == 2  # one call per round for the whole set, not one per question


def test_an_all_knowledge_quiz_samples_the_whole_document(sessions, world, ai, material):
    factory, _ = sessions
    with factory() as db:
        run(QuizService(db).create_next_quiz(world["user"], world["subject"], all_knowledge=True, num_questions=10))

    assert material["searches"] == []
    context = ai.generate_calls[0]["context"]
    pages = sorted({int(part.split("]")[0]) for part in context.split("[Trang ")[1:] if part[0].isdigit()})
    assert pages[0] <= 10 and pages[-1] >= 40  # from the start to the end of a 50-page document


def test_recent_questions_are_not_asked_again(sessions, world, ai, material):
    factory, _ = sessions
    with factory() as db:
        first = run(QuizService(db).create_next_quiz(world["user"], world["subject"], topic="Stemming", num_questions=3))
        ai.repeat_text = first.questions[0].question_text
        second = run(QuizService(db).create_next_quiz(world["user"], world["subject"], topic="Stemming", num_questions=3))
        assert ai.repeat_text not in [q.question_text for q in second.questions]


def test_no_question_from_another_learner_ever_enters_a_quiz(sessions, world, ai, material):
    """Nothing is shared between accounts any more: another learner's quiz on a
    subject with the same name is never a source of questions."""
    factory, _ = sessions
    with factory() as db:
        other = User(email="khac@example.com", hashed_password="x", full_name="Khác")
        db.add(other)
        db.flush()
        other_subject = Subject(user_id=other.id, name="NLP")
        db.add(other_subject)
        db.flush()
        theirs = Quiz(user_id=other.id, subject_id=other_subject.id, title="Của người khác", source="ai")
        db.add(theirs)
        db.flush()
        db.add(QuizQuestion(quiz_id=theirs.id, question_text="Câu riêng của người khác", options='["a","b"]', correct_answer=0))
        db.commit()
        quiz = run(QuizService(db).create_next_quiz(world["user"], world["subject"], all_knowledge=True, num_questions=5))
        assert "Câu riêng của người khác" not in [q.question_text for q in quiz.questions]
    assert not hasattr(quiz_module, "SharedQuizQuestion")


def test_verify_all_at_once_fails_closed(monkeypatch):
    async def reply(prompt, **kwargs):
        return '{"results": [{"index": 1, "ok": true, "reason": "đúng"}, {"index": 3, "ok": "yes"}]}'

    monkeypatch.setattr(llm_manager, "_generate_or_empty", reply)
    questions = [{"question_text": f"Q{i}", "options": ["a", "b"], "correct_answer": 0} for i in range(3)]

    verdicts = run(llm_manager.verify_quiz_questions("NLP", None, questions, "tài liệu"))

    assert [v["ok"] for v in verdicts] == [True, False, False]  # missing and non-boolean answers do not pass


# ---------------------------------------------------------------------------
# Lộ trình topics from the whole document (VĐ3) and practice size (VĐ4)
# ---------------------------------------------------------------------------

def test_topics_come_from_every_part_of_a_long_document(sessions, world, monkeypatch):
    factory, _ = sessions
    listed, merged = [], []

    async def chunks(user_id, document_id):
        # 100,000 characters; each chunk starts differently (no overlap to drop)
        return [{"content": f"{i:04d}" + "x" * 996, "chunk_index": i} for i in range(100)]

    async def list_topics(subject, text, part, parts):
        listed.append((part, parts, len(text)))
        return [f"Chủ đề {part}.{i}" for i in range(5)]

    async def merge_topics(subject, parts, pages=None):
        merged.append(parts)
        return [t for part in parts for t in part]

    monkeypatch.setattr(qdrant_store, "document_chunks", chunks)
    monkeypatch.setattr(llm_manager, "list_topics", list_topics)
    monkeypatch.setattr(llm_manager, "merge_topics", merge_topics)
    with factory() as db:
        doc = db.get(Document, world["doc"])
        topics = run(QuizService(db).ensure_document_topics(world["user"], doc))

    assert sorted(p for p, _, _ in listed) == [1, 2, 3] and all(n == 3 for _, n, _ in listed)
    assert all(size <= 40000 + 100 for _, _, size in listed)  # + the line breaks between chunks
    assert len(merged) == 1 and len(topics) == 15  # not capped at 8
    with factory() as db:
        assert json.loads(db.get(Document, world["doc"]).topics_json) == topics


def test_a_document_with_topics_keeps_them(sessions, world, monkeypatch):
    factory, _ = sessions

    async def never(*args, **kwargs):
        raise AssertionError("topics must not be detected again")

    monkeypatch.setattr(qdrant_store, "document_chunks", never)
    with factory() as db:
        doc = db.get(Document, world["doc"])
        doc.topics_json = json.dumps(["A", "B"])
        db.commit()
        assert run(QuizService(db).ensure_document_topics(world["user"], doc)) == ["A", "B"]


@pytest.mark.parametrize("hits, expected", [(4, 10), (10, 10), (11, 15), (20, 15), (21, 20), (30, 20)])
def test_practice_size_follows_how_much_the_document_says_about_the_topic(sessions, world, material, hits, expected):
    from app.services.path_service import PathService
    factory, _ = sessions
    material["hits"] = hits
    with factory() as db:
        assert run(PathService(db).practice_question_count(world["user"], world["doc"], "Stemming")) == expected
    assert material["searches"][-1]["threshold"] == 0.3


# ---------------------------------------------------------------------------
# Database round trips (VĐ6, VĐ9)
# ---------------------------------------------------------------------------

def _seed_attempts(factory, user_id, subject_id, quizzes):
    with factory() as db:
        for n in range(quizzes):
            quiz = Quiz(user_id=user_id, subject_id=subject_id, title=f"Q{n}", source="ai")
            db.add(quiz)
            db.flush()
            questions = [QuizQuestion(quiz_id=quiz.id, question_text=f"{n}-{i}", options='["a","b"]', correct_answer=0)
                         for i in range(5)]
            db.add_all(questions)
            db.flush()
            result = QuizResult(user_id=user_id, quiz_id=quiz.id, score=60, total_questions=5, correct_count=3)
            db.add(result)
            db.flush()
            db.add_all([QuizAnswer(quiz_result_id=result.id, question_id=q.id, selected_answer=0, is_correct=i < 3)
                        for i, q in enumerate(questions)])
        db.commit()


def test_opening_the_app_costs_the_same_few_queries_however_many_quizzes(client, sessions):
    factory, engine = sessions
    client.post("/api/auth/register", json={"email": "a@example.com", "password": "password123",
                                            "confirm_password": "password123", "full_name": "A"})
    token = client.post("/api/auth/login", data={"username": "a@example.com", "password": "password123"}).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    with factory() as db:
        user = db.query(User).filter(User.email == "a@example.com").one()
        subject = Subject(user_id=user.id, name="Toán")
        db.add(subject)
        db.commit()
        user_id, subject_id = user.id, subject.id

    def queries(path):
        count = {"n": 0}

        def tick(*args, **kwargs):
            count["n"] += 1

        event.listen(engine, "before_cursor_execute", tick)
        try:
            response = client.get(path, headers=headers)
        finally:
            event.remove(engine, "before_cursor_execute", tick)
        assert response.status_code == 200, response.text
        return count["n"], response.json()

    _seed_attempts(factory, user_id, subject_id, 2)
    few_full, _ = queries("/api/quizzes/full")
    few_hist, _ = queries("/api/quizzes/history/results")
    _seed_attempts(factory, user_id, subject_id, 8)
    many_full, full = queries("/api/quizzes/full")
    many_hist, hist = queries("/api/quizzes/history/results")

    assert many_full == few_full and many_hist == few_hist
    assert len(full["quizzes"]) == 10 and all(len(q["questions"]) == 5 for q in full["quizzes"])
    assert len(hist["results"]) == 10 and all(len(r["answers"]) == 5 for r in hist["results"])
    assert all(a["correct_answer"] == 0 for r in hist["results"] for a in r["answers"])


def test_progress_counts_only_the_viewers_quizzes(sessions, world):
    """The full-attempt check counts questions per quiz; another user's quizzes
    must not change the result (and are not scanned)."""
    from app.services.progress_service import ProgressService
    factory, _ = sessions
    _seed_attempts(factory, world["user"], world["subject"], 2)
    with factory() as db:
        data = ProgressService(db).get_dashboard_data(world["user"])
    assert data["total_quizzes"] == 2 and round(data["avg_score"]) == 60


# ---------------------------------------------------------------------------
# Removed endpoints (VĐ1, VĐ7), failures (VĐ8), lessons (VĐ10)
# ---------------------------------------------------------------------------

def test_the_shared_bank_and_old_quiz_endpoints_are_gone(client):
    client.post("/api/auth/register", json={"email": "b@example.com", "password": "password123",
                                            "confirm_password": "password123", "full_name": "B"})
    token = client.post("/api/auth/login", data={"username": "b@example.com", "password": "password123"}).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    some_subject = str(uuid.uuid4())

    assert client.post("/api/quizzes/", headers=headers, json={"subject_id": some_subject}).status_code == 405
    for path in (f"/api/quizzes/suggested-topics/?subject_id={some_subject}",
                 f"/api/quizzes/known-topics/?subject_id={some_subject}",
                 "/api/subjects/known-names/"):
        assert client.get(path, headers=headers).status_code != 200, path


def test_a_failed_topic_detection_is_logged(sessions, world, monkeypatch, caplog):
    factory, _ = sessions

    async def broken(self, user_id, document):
        raise RuntimeError("mạng chập chờn")

    monkeypatch.setattr(QuizService, "ensure_document_topics", broken)
    monkeypatch.setattr(quiz_module, "_topic_running", set())
    monkeypatch.setattr("app.database.SessionLocal", factory)
    with caplog.at_level(logging.ERROR):
        run(quiz_module.backfill_document_topics_in_background(world["doc"], world["user"]))
    assert "Topic detection failed" in caplog.text and str(world["doc"]) in caplog.text


def test_an_ai_account_problem_stops_topic_retries(sessions, world, monkeypatch):
    factory, _ = sessions
    spawned = []

    async def no_quota(self, user_id, document):
        raise AIAccountError("Tài khoản AI đã hết hạn mức")

    monkeypatch.setattr(QuizService, "ensure_document_topics", no_quota)
    monkeypatch.setattr(quiz_module, "_topic_running", set())
    monkeypatch.setattr(quiz_module, "_topic_started", {})
    monkeypatch.setattr(quiz_module, "_topic_account_blocked", None)
    monkeypatch.setattr("app.database.SessionLocal", factory)
    monkeypatch.setattr("app.utils.background.spawn", lambda coro: (spawned.append(coro), coro.close()))

    run(quiz_module.backfill_document_topics_in_background(world["doc"], world["user"]))
    quiz_module.start_topic_backfill(uuid.uuid4(), world["user"])

    assert quiz_module._topic_account_blocked and spawned == []


def _topic_world(monkeypatch, factory):
    """Fresh topic-detection state; background runs recorded, not started."""
    spawned = []
    monkeypatch.setattr(quiz_module, "_topic_running", set())
    monkeypatch.setattr(quiz_module, "_topic_started", {})
    monkeypatch.setattr(quiz_module, "_topic_errors", {})
    monkeypatch.setattr(quiz_module, "_topic_account_blocked", None)
    monkeypatch.setattr("app.database.SessionLocal", factory)
    monkeypatch.setattr("app.utils.background.spawn", lambda coro: (spawned.append(coro), coro.close()))
    return spawned


def _doc_row(client, world, headers):
    rows = client.get(f"/api/documents/?subject_id={world['subject']}", headers=headers).json()["documents"]
    return next(row for row in rows if row["id"] == str(world["doc"]))


def test_a_failed_topic_search_is_shown_and_can_be_retried(client, sessions, world, monkeypatch):
    from app.utils.security import create_access_token
    factory, _ = sessions
    spawned = _topic_world(monkeypatch, factory)
    headers = {"Authorization": "Bearer " + create_access_token({"sub": str(world["user"])})}

    async def broken(self, user_id, document):
        raise RuntimeError("mạng chập chờn")

    monkeypatch.setattr(QuizService, "ensure_document_topics", broken)
    run(quiz_module.backfill_document_topics_in_background(world["doc"], world["user"]))

    row = _doc_row(client, world, headers)
    assert (row["topics_status"], row["topics_error"]) == ("failed", quiz_module.TOPIC_FAILED)
    assert spawned == []  # the list does not retry it again right away

    retried = client.post(f"/api/documents/{world['doc']}/topics/retry", headers=headers)
    assert retried.status_code == 200 and retried.json()["topics_status"] == "pending"
    assert len(spawned) == 1


def test_an_ai_account_stop_shows_its_reason_and_a_retry_lifts_it(client, sessions, world, monkeypatch):
    from app.utils.security import create_access_token
    factory, _ = sessions
    spawned = _topic_world(monkeypatch, factory)
    headers = {"Authorization": "Bearer " + create_access_token({"sub": str(world["user"])})}

    async def no_quota(self, user_id, document):
        raise AIAccountError("Tài khoản AI đã hết hạn mức")

    monkeypatch.setattr(QuizService, "ensure_document_topics", no_quota)
    run(quiz_module.backfill_document_topics_in_background(world["doc"], world["user"]))

    row = _doc_row(client, world, headers)
    assert (row["topics_status"], row["topics_error"]) == ("failed", "Tài khoản AI đã hết hạn mức")
    client.post(f"/api/documents/{world['doc']}/topics/retry", headers=headers)
    assert quiz_module._topic_account_blocked is None and len(spawned) == 1


def test_a_document_with_no_topics_found_can_be_searched_again(client, sessions, world, monkeypatch):
    from app.utils.security import create_access_token
    factory, _ = sessions
    spawned = _topic_world(monkeypatch, factory)
    headers = {"Authorization": "Bearer " + create_access_token({"sub": str(world["user"])})}
    with factory() as db:
        db.get(Document, world["doc"]).topics_json = "[]"
        db.commit()

    assert _doc_row(client, world, headers)["topics_status"] == "empty"
    assert client.post(f"/api/documents/{world['doc']}/topics/retry", headers=headers).json()["topics_status"] == "pending"
    with factory() as db:
        assert db.get(Document, world["doc"]).topics_json is None
    assert len(spawned) == 1


def test_reprocessing_a_document_drops_its_lessons(client, sessions, monkeypatch):
    from app.services.document_service import DocumentService

    async def skip(*args, **kwargs):
        return None

    monkeypatch.setattr(DocumentService, "process_document", skip)
    factory, _ = sessions
    client.post("/api/auth/register", json={"email": "c@example.com", "password": "password123",
                                            "confirm_password": "password123", "full_name": "C"})
    token = client.post("/api/auth/login", data={"username": "c@example.com", "password": "password123"}).json()["access_token"]
    with factory() as db:
        user = db.query(User).filter(User.email == "c@example.com").one()
        doc = Document(user_id=user.id, filename="a.pdf", file_path="documents/a", file_type="pdf",
                       status=DocumentStatus.FAILED)
        db.add(doc)
        db.flush()
        db.add(TopicLesson(document_id=doc.id, topic="Chủ đề", summary="bản cũ", excerpts_json="[]"))
        db.commit()
        doc_id = doc.id

    response = client.post(f"/api/documents/{doc_id}/reprocess", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code in (200, 202), response.text
    with factory() as db:
        assert db.query(TopicLesson).filter(TopicLesson.document_id == doc_id).count() == 0


def test_opening_the_app_again_downloads_only_new_quizzes_and_results(client, sessions, world):
    from datetime import datetime, timedelta
    from app.utils.security import create_access_token
    factory, _ = sessions
    headers = {"Authorization": "Bearer " + create_access_token({"sub": str(world["user"])})}
    old_time = datetime.utcnow() - timedelta(days=2)
    with factory() as db:
        ids = {}
        for name, at in (("cu", old_time), ("moi", datetime.utcnow())):
            quiz = Quiz(user_id=world["user"], subject_id=world["subject"], title=name, created_at=at)
            db.add(quiz)
            db.flush()
            question = QuizQuestion(quiz_id=quiz.id, question_text=f"Câu {name}?", options='["A", "B"]', correct_answer=0)
            db.add(question)
            db.flush()
            db.add(QuizResult(user_id=world["user"], quiz_id=quiz.id, score=100, total_questions=1, correct_count=1, created_at=at))
            ids[name] = str(quiz.id)
        db.commit()

    first = client.get("/api/quizzes/full", headers=headers).json()
    assert {q["title"] for q in first["quizzes"]} == {"cu", "moi"} and first["quiz_ids"] is None and first["synced_at"]

    since = (old_time + timedelta(days=1)).isoformat() + "Z"
    later = client.get("/api/quizzes/full", headers=headers, params={"since": since}).json()
    assert [q["title"] for q in later["quizzes"]] == ["moi"]
    assert set(later["quiz_ids"]) == {ids["cu"], ids["moi"]}
    results = client.get("/api/quizzes/history/results", headers=headers, params={"since": since}).json()
    assert [r["quiz_id"] for r in results["results"]] == [ids["moi"]] and results["synced_at"]
