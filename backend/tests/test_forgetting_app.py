"""Forgetting model in the app (G 5.2): review waits from FSRS over the
learner's own answers and their times, and "mức nắm chủ đề" per topic."""
from datetime import datetime, timedelta

from app.config import settings
from app.models import Quiz, QuizQuestion, Review
from app.models.quiz_result import QuizAnswer
from app.services import forgetting
from tests.test_path import client, learner, sessions  # noqa: F401 (fixtures)

T0 = datetime(2026, 1, 1, 8)


def replay(pattern):
    """Answer at each due time: pattern of True (right) / False (wrong)."""
    answers, now = [], T0
    for correct in pattern:
        answers.append((now, correct))
        now += forgetting.review_interval(answers)
    return answers


def test_waits_grow_with_right_answers_and_shrink_with_wrong_ones():
    once, twice, three = (forgetting.review_interval(replay([True] * n)) for n in (1, 2, 3))
    assert once < twice < three
    wrong = forgetting.review_interval(replay([False]))
    assert timedelta(hours=1) < wrong < timedelta(hours=12)  # FSRS-6: about 5 hours
    assert timedelta(days=1) < once < timedelta(days=4)  # about 2.3 days
    assert forgetting.review_interval(replay([True, True, False])) < once  # a lapse starts over short
    assert forgetting.review_interval(replay([True] * 8)) == forgetting.MAX_INTERVAL
    assert forgetting.review_interval([]) == forgetting.MIN_INTERVAL


def test_recall_falls_to_the_target_at_the_due_time():
    answers = replay([True, True])
    due = answers[-1][0] + forgetting.review_interval(answers)
    assert abs(forgetting.recall(answers, due) - forgetting.TARGET_RECALL) < 0.005
    assert forgetting.recall(answers, answers[-1][0]) > 0.999
    assert forgetting.recall(answers, due + timedelta(days=30)) < forgetting.TARGET_RECALL
    assert forgetting.recall([]) == 0.0


def test_answers_out_of_order_give_the_same_card():
    answers = replay([True, False, True])
    assert forgetting.review_interval(list(reversed(answers))) == forgetting.review_interval(answers)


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
    monkeypatch.setattr(settings, "review_model", "fsrs")
    _, quiz_id, (right, wrong) = quiz(learner, "Quang hợp")
    before = datetime.now()
    submit(learner, quiz_id, {right: 0, wrong: 1})
    due = waits(learner)
    # right once -> about 2.3 days; wrong -> about 5 hours (times are Vietnam time, +7h)
    right_wait = due[right] - before
    wrong_wait = due[wrong] - before
    assert right_wait - wrong_wait > timedelta(days=1)
    assert wrong_wait < timedelta(hours=7 + 12)


def test_the_old_ladder_can_still_be_chosen(learner, monkeypatch):
    monkeypatch.setattr(settings, "review_model", "ladder")
    _, quiz_id, (right, wrong) = quiz(learner, "Quang hợp")
    submit(learner, quiz_id, {right: 0, wrong: 1})
    due = waits(learner)
    assert abs((due[right] - due[wrong]).total_seconds()) < 60  # both at the ladder's first step (1 hour)


def test_topic_mastery_is_weakest_first(learner, monkeypatch):
    monkeypatch.setattr(settings, "review_model", "fsrs")
    subject, quiz_a, (a1, a2) = quiz(learner, "Hô hấp")
    _, quiz_b, (b1, b2) = quiz(learner, "Quang hợp")
    submit(learner, quiz_a, {a1: 1, a2: 1})
    submit(learner, quiz_b, {b1: 0, b2: 0})
    with learner.sessions() as db:  # answered 2 days ago
        for row in db.query(Review).filter(Review.user_id == learner.id):
            row.updated_at = datetime.utcnow() - timedelta(days=2)
        for answer in db.query(QuizAnswer):
            answer.created_at = datetime.utcnow() - timedelta(days=2)
        db.commit()
    data = learner.client.get("/api/quizzes/mastery", headers=learner.headers).json()
    assert [item["topic"] for item in data] == ["Hô hấp", "Quang hợp"]
    assert data[0]["mastery"] < data[1]["mastery"] and data[0]["questions"] == 2 and data[0]["due"] == 0  # not due yet
    assert learner.client.get(f"/api/quizzes/mastery?subject_id={subject}", headers=learner.headers).json()[0]["topic"] == "Hô hấp"
