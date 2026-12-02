"""Forgetting model in the app (H10): review waits from half-life regression
over the learner's own answer history, and "mức nắm chủ đề" per topic."""
import json
from datetime import datetime, timedelta

import pytest

from app.config import settings
from app.models import Quiz, QuizQuestion, Review
from app.services import forgetting
from tests.test_path import client, learner, sessions  # noqa: F401 (fixtures)


@pytest.fixture(autouse=True)
def fresh_weights():
    forgetting.theta.cache_clear()
    yield
    forgetting.theta.cache_clear()


def test_waits_grow_with_right_answers_and_shrink_with_wrong_ones():
    once, twice, five = (forgetting.review_interval(n, 0) for n in (1, 2, 5))
    assert once < twice < five
    assert forgetting.review_interval(0, 1) == forgetting.MIN_INTERVAL
    assert forgetting.review_interval(3, 1) < forgetting.review_interval(3, 0)
    assert forgetting.review_interval(500, 0) == forgetting.review_interval(5000, 0) <= forgetting.MAX_INTERVAL  # half-life capped
    assert 0.89 < forgetting.recall(2, 0, forgetting.review_interval(2, 0).total_seconds() / 86400) < 0.91


def test_trained_weights_are_used_when_the_file_is_there(tmp_path, monkeypatch):
    weights = tmp_path / "hlr_weights.json"
    weights.write_text(json.dumps({"feature_names": forgetting.FEATURE_NAMES, "theta": [1.0, 0.5, -0.5]}))
    monkeypatch.setattr(settings, "hlr_weights_path", str(weights))
    assert forgetting.theta() == (1.0, 0.5, -0.5)
    forgetting.theta.cache_clear()
    weights.write_text("not json")
    assert forgetting.theta() == forgetting.DEFAULT_THETA


def quiz(learner, topic, n=2):
    subject = learner.subject()
    quiz_id = learner._add(Quiz(user_id=learner.id, subject_id=subject, title="Quiz", topic=topic))
    ids = [learner._add(QuizQuestion(quiz_id=quiz_id, question_text=f"{topic} {i}", options='["a","b"]',
                                     correct_answer=0, topic=topic)) for i in range(n)]
    return subject, quiz_id, ids


def submit(learner, quiz_id, picks):
    response = learner.client.post(f"/api/quizzes/{quiz_id}/submit", headers=learner.headers, json={
        "answers": [{"question_id": str(qid), "selected_answer": pick} for qid, pick in picks.items()]})
    assert response.status_code in (200, 201), response.text


def waits(learner):
    with learner.sessions() as db:
        return {row.question_id: row.next_review for row in db.query(Review).filter(Review.user_id == learner.id)}


def test_a_submitted_quiz_is_scheduled_by_the_forgetting_model(learner, monkeypatch):
    monkeypatch.setattr(settings, "review_model", "hlr")
    _, quiz_id, (right, wrong) = quiz(learner, "Quang hợp")
    before = datetime.now()
    submit(learner, quiz_id, {right: 0, wrong: 1})
    due = waits(learner)
    # right once -> about a day; wrong -> the minimum hour (times are Vietnam time, +7h)
    right_wait = due[right] - before
    wrong_wait = due[wrong] - before
    assert right_wait - wrong_wait > timedelta(hours=20)


def test_the_old_ladder_can_still_be_chosen(learner, monkeypatch):
    monkeypatch.setattr(settings, "review_model", "ladder")
    _, quiz_id, (right, wrong) = quiz(learner, "Quang hợp")
    submit(learner, quiz_id, {right: 0, wrong: 1})
    due = waits(learner)
    assert abs((due[right] - due[wrong]).total_seconds()) < 60  # both at the ladder's first step (1 hour)


def test_topic_mastery_is_weakest_first(learner, monkeypatch):
    monkeypatch.setattr(settings, "review_model", "hlr")
    subject, quiz_a, (a1, a2) = quiz(learner, "Hô hấp")
    _, quiz_b, (b1, b2) = quiz(learner, "Quang hợp")
    submit(learner, quiz_a, {a1: 1, a2: 1})
    submit(learner, quiz_b, {b1: 0, b2: 0})
    with learner.sessions() as db:  # answered 2 days ago
        for row in db.query(Review).filter(Review.user_id == learner.id):
            row.updated_at = datetime.utcnow() - timedelta(days=2)
        db.commit()
    data = learner.client.get("/api/quizzes/mastery", headers=learner.headers).json()
    assert [item["topic"] for item in data] == ["Hô hấp", "Quang hợp"]
    assert data[0]["mastery"] < data[1]["mastery"] and data[0]["questions"] == 2 and data[0]["due"] == 0  # not due yet
    assert learner.client.get(f"/api/quizzes/mastery?subject_id={subject}", headers=learner.headers).json()[0]["topic"] == "Hô hấp"
