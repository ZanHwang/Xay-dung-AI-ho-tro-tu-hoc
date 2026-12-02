"""Cost step C3: an answer key the AI worked out is shared - the same question
(same wording and options), submitted again by anyone, is not solved again."""
import asyncio
import json
from decimal import Decimal

from sqlalchemy.orm import sessionmaker

from app.models.exam_key_cache import ExamKeyCache
from app.schemas.exam import AnalysisOut, GradingKey, PageReading, Question
from app.services import exam_grading, exam_service
from tests.test_exams import exam_db  # noqa: F401 - fixture


class MemoryCache:
    def __init__(self):
        self.keys: dict[str, GradingKey] = {}
        self.gets = 0

    async def get(self, fingerprints):
        self.gets += 1
        return {f: self.keys[f] for f in fingerprints if f in self.keys}

    async def put(self, keys):
        self.keys.update(keys)


def question(qid, prompt="Tính 2 + 2.", options=None):
    return Question(id=qid, prompt=prompt, max_points=Decimal(5), options={"A": "3", "B": "4"} if options is None else options)


def solver(calls):
    async def model(prompt, image=None):
        calls.append(prompt.split()[0] + " " + prompt.split()[1])
        marker = "Dữ liệu:\n" if prompt.startswith("Tự giải") else "Nội dung đề:\n"
        ids = [item["id"] for item in json.loads(prompt.split(marker, 1)[1])]
        if prompt.startswith("Tự giải"):
            return json.dumps({"complete": True, "keys": [
                {"id": i, "correct_options": ["B"], "solution": "2 + 2 = 4."} for i in ids]})
        assert prompt.startswith("Kiểm chứng độc lập")
        return json.dumps({"complete": True, "choices": [{"id": i, "correct_options": ["B"]} for i in ids]})
    return model


def analysis_of(*questions):
    return AnalysisOut(questions=list(questions), pages=[PageReading(role="exam", file="de.jpg", page=1, readable=True, text="đề")])


def test_a_question_solved_once_is_not_solved_again_under_another_number(monkeypatch):
    calls, cache = [], MemoryCache()
    monkeypatch.setattr(exam_grading, "exam_json", solver(calls))
    exam_grading.KEY_CACHE.set(cache)
    try:
        first = asyncio.run(exam_grading.build_keys(analysis_of(question("1"))))
        assert calls == ["Tự giải", "Kiểm chứng"] and len(cache.keys) == 1
        calls.clear()
        # another learner, another paper: same question as "I.3", spaced and cased differently
        again = asyncio.run(exam_grading.build_keys(analysis_of(question("I.3", "  tính 2  +  2. "))))
        assert calls == [] and again["I.3"][0].correct_options == ["B"] and again["I.3"][0].id == "I.3"
        assert first["1"][1] == again["I.3"][1] == "ai"
    finally:
        exam_grading.KEY_CACHE.set(None)


def test_a_different_question_or_option_is_solved(monkeypatch):
    calls, cache = [], MemoryCache()
    monkeypatch.setattr(exam_grading, "exam_json", solver(calls))
    exam_grading.KEY_CACHE.set(cache)
    try:
        asyncio.run(exam_grading.build_keys(analysis_of(question("1"))))
        calls.clear()
        asyncio.run(exam_grading.build_keys(analysis_of(question("1", options={"A": "3", "B": "5"}))))
        assert calls[0] == "Tự giải"
    finally:
        exam_grading.KEY_CACHE.set(None)


def test_held_questions_are_not_shared(monkeypatch):
    calls, cache = [], MemoryCache()

    async def model(prompt, image=None):
        if prompt.startswith("Tự giải"):
            return json.dumps({"complete": True, "keys": [{"id": "1", "correct_options": ["A", "B"], "solution": "?"}]})
        return json.dumps({"complete": True, "choices": [{"id": "1", "correct_options": ["A", "B"]}]})

    monkeypatch.setattr(exam_grading, "exam_json", model)
    exam_grading.KEY_CACHE.set(cache)
    try:
        held = {}
        assert asyncio.run(exam_grading.build_keys(analysis_of(question("1")), held)) == {}
        assert held and cache.keys == {}
    finally:
        exam_grading.KEY_CACHE.set(None)


def test_the_database_cache_keeps_keys_and_counts_their_use(exam_db):
    engine, _ = exam_db
    sessions = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    cache = exam_service.DbKeyCache(sessions)
    key = GradingKey(id="1", correct_options=["B"], solution="4.")
    asyncio.run(cache.put({"f1": key}))
    asyncio.run(cache.put({"f1": key}))  # saved twice by two runs: kept once
    assert asyncio.run(cache.get(["f1", "f2"])) == {"f1": key}
    with sessions() as db:
        row, = db.query(ExamKeyCache).all()
        assert row.used_count == 1 and row.last_used_at is not None


def test_a_broken_cache_never_breaks_grading():
    def broken():
        raise RuntimeError("database down")

    cache = exam_service.DbKeyCache(broken)
    assert asyncio.run(cache.get(["f1"])) == {}
    asyncio.run(cache.put({"f1": GradingKey(id="1", correct_options=["B"], solution="4.")}))
