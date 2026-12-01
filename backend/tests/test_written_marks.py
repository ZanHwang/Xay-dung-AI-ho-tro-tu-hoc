import asyncio
import json
from decimal import Decimal

import pytest

from app.schemas.exam import Criterion, GradingKey, Question, RecognizedAnswer
from app.services import exam_grading


ANSWER = "BoW dùng số lần xuất hiện. Word2Vec dùng vector đặc. BoW bỏ qua thứ tự."


def score(index=1, points="1.5", quote=ANSWER):
    return {"index": index, "points": points, "quote": quote, "feedback": "Thiếu hạn chế Word2Vec."}


def response(scores=None, readable=True):
    return {"readable": readable, "scores": scores if scores is not None else [score()],
            "feedback": "Có ba trong bốn ý.", "correction": "Nêu thêm hạn chế Word2Vec."}


async def grade():
    question = Question(id="3", prompt="So sánh hai biểu diễn và nêu hạn chế.", max_points=2)
    answer = RecognizedAnswer(id="3", status="answered", text=ANSWER)
    key = GradingKey(id="3", solution="Hai biểu diễn và hai hạn chế.", rubric=[
        Criterion(label="BoW 0,5; Word2Vec 0,5; hạn chế mỗi phương pháp 0,5 điểm.", max_points=2),
    ])
    return await exam_grading.grade_question(question, answer, key, "official", asyncio.Semaphore(1))


@pytest.mark.asyncio
async def test_grouped_rubric_is_sent_with_explicit_indices_and_only_needs_one_valid_response(monkeypatch):
    calls = []

    async def fake(prompt, image=None):
        data = json.loads(prompt.split("Dữ liệu:\n", 1)[1])
        calls.append(data)
        assert data['expected_indices'] == [1]
        assert data['key']['rubric'][0]['index'] == 1
        assert Decimal(data['key']['rubric'][0]['max_points']) == 2
        return json.dumps(response())

    monkeypatch.setattr(exam_grading, 'exam_json', fake)
    result = await grade()
    assert result.points == Decimal('1.5') and len(result.criteria) == 1
    assert len(calls) == 1


BAD_RESPONSES = [
    response([score(1, '.5'), score(2, '.5'), score(3, '.5')]),  # model split a grouped criterion
    response([]),
    response([score(), score()]),
    response([score(3)]),
    response(readable=False),
    response([score(points='2.5')]),
    response([score(quote='A fabricated sentence.')]),
    {"readable": True, "scores": [{"points": 1}], "feedback": "Invalid schema"},
]


@pytest.mark.parametrize('bad', BAD_RESPONSES)
@pytest.mark.asyncio
async def test_invalid_written_response_can_be_repaired_once_against_the_same_source(monkeypatch, bad):
    calls = []

    async def fake(prompt, image=None):
        data = json.loads(prompt.split("Dữ liệu:\n", 1)[1])
        calls.append(data)
        if len(calls) == 1:
            return json.dumps(bad)
        assert data['validation_error']
        assert data['answer'] == calls[0]['answer'] == ANSWER
        assert data['key'] == calls[0]['key']
        assert data['expected_indices'] == [1]
        return json.dumps(response())

    monkeypatch.setattr(exam_grading, 'exam_json', fake)
    result = await grade()
    assert result.points == Decimal('1.5') and len(calls) == 2


@pytest.mark.parametrize('bad', BAD_RESPONSES)
@pytest.mark.asyncio
async def test_persistently_invalid_written_response_stops_without_guessing_or_adding_scores(monkeypatch, bad):
    calls = 0

    async def fake(prompt, image=None):
        nonlocal calls
        calls += 1
        return json.dumps(bad)

    monkeypatch.setattr(exam_grading, 'exam_json', fake)
    with pytest.raises(exam_grading.ReviewRequired):
        await grade()
    assert calls == 2


@pytest.mark.asyncio
async def test_a_clear_but_incorrect_answer_can_receive_zero_without_a_quote(monkeypatch):
    async def fake(*args):
        return json.dumps(response([score(points='0', quote='')]))

    monkeypatch.setattr(exam_grading, 'exam_json', fake)
    assert (await grade()).points == 0
