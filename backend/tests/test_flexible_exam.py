import json
from decimal import Decimal

import pytest

from app.schemas.exam import AnalysisOut, PageReading, Question
from app.services import exam_grading


def analysis():
    return AnalysisOut(questions=[
        Question(id='topic-A', prompt='Giải thích cách biểu diễn văn bản.', max_points=2),
        Question(id='topic-B', prompt='Đánh giá cách kiểm chứng mô hình.', max_points=3),
    ], pages=[PageReading(role='official', file='guide.pdf', page=1, readable=True,
                        text='Biểu diễn: nêu và giải thích đúng, tối đa 2 điểm.\nKiểm chứng: so sánh và lập luận đúng, tối đa 3 điểm.')])


def keys():
    # Order and source labels do not need to match the internal question order.
    return [
        {'id': 'topic-B', 'solution': 'So sánh và lập luận.', 'evidence_lines': [2],
         'rubric': [{'label': 'So sánh và lập luận', 'max_points': 3}]},
        {'id': 'topic-A', 'solution': 'Nêu và giải thích.', 'evidence_lines': [1],
         'rubric': [{'label': 'Nêu và giải thích', 'max_points': 2}]},
    ]


@pytest.mark.asyncio
async def test_freeform_exam_reader_does_not_require_numbering_or_a_printed_template(monkeypatch):
    async def fake(prompt, image=None):
        assert prompt.startswith('Xác định cấu trúc')
        return json.dumps({'complete': True, 'total_points': 5, 'questions': [
            q.model_dump(mode='json') for q in analysis().questions
        ]})

    monkeypatch.setattr(exam_grading, 'exam_json', fake)
    source = AnalysisOut(pages=[PageReading(role='exam', file='freeform.pdf', page=1, readable=True,
                                          text='Giải thích cách biểu diễn văn bản. Đánh giá cách kiểm chứng mô hình.')])
    result = await exam_grading.read_questions(source)
    assert [q.id for q in result] == ['topic-A', 'topic-B']
    assert sum(q.max_points for q in result) == 5


@pytest.mark.asyncio
async def test_freeform_official_is_mapped_by_content_to_internal_ids(monkeypatch):
    calls = []

    async def fake(prompt, image=None):
        data = json.loads(prompt.split('Dữ liệu:\n', 1)[1])
        calls.append(data)
        assert data['expected_ids'] == ['topic-A', 'topic-B']
        return json.dumps({'readable': True, 'missing': [], 'keys': keys()})

    monkeypatch.setattr(exam_grading, 'exam_json', fake)
    result = await exam_grading.build_keys(analysis())
    assert set(result) == {'topic-A', 'topic-B'} and len(calls) == 1
    assert result['topic-B'][0].rubric[0].max_points == Decimal(3)


BAD_MAPPING = [
    {'readable': False, 'reason': 'Cách chia ý khác nhau', 'missing': [], 'keys': []},
    {'readable': True, 'missing': [], 'keys': [dict(keys()[0], id='II'), dict(keys()[1], id='I')]},
    {'readable': True, 'missing': [], 'keys': [keys()[0], keys()[0]]},
    {'readable': True, 'missing': ['topic-A'], 'keys': keys()},
]


@pytest.mark.parametrize('bad', BAD_MAPPING)
@pytest.mark.asyncio
async def test_mapping_mismatch_gets_one_reread_with_the_expected_ids_and_original_source(monkeypatch, bad):
    calls = []

    async def fake(prompt, image=None):
        data = json.loads(prompt.split('Dữ liệu:\n', 1)[1])
        calls.append(data)
        if len(calls) == 1:
            return json.dumps(bad)
        assert data['validation_errors'][0]['expected_ids'] == ['topic-A', 'topic-B']
        assert data['official_lines'] == calls[0]['official_lines']
        return json.dumps({'readable': True, 'missing': [], 'keys': keys()})

    monkeypatch.setattr(exam_grading, 'exam_json', fake)
    result = await exam_grading.build_keys(analysis())
    assert len(result) == 2 and len(calls) == 2


@pytest.mark.parametrize('bad', BAD_MAPPING)
@pytest.mark.asyncio
async def test_persistently_unmatched_official_still_blocks_a_total(monkeypatch, bad):
    calls = 0

    async def fake(*args):
        nonlocal calls
        calls += 1
        return json.dumps(bad)

    monkeypatch.setattr(exam_grading, 'exam_json', fake)
    with pytest.raises(exam_grading.ReviewRequired):
        await exam_grading.build_keys(analysis())
    assert calls == 2
