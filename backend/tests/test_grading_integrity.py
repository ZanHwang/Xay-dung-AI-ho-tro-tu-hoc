"""Local regressions for answer grounding, point allocation and partial results."""
import asyncio
import json
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.schemas.exam import AnalysisOut, GradingKey, PageReading, Question, QuestionGrade, RecognizedAnswer
from app.services import exam_grading as grading
from app.services.written_official import check_awards


def question(qid='1', points=10):
    return Question(id=qid, prompt='Solve x.', max_points=points)


def answer_match(**kwargs):
    return grading.AnswerMatch(id='1', status='answered', **kwargs)


def test_model_cannot_replace_an_incorrect_answer_with_its_own_solution():
    with pytest.raises(grading.ReviewRequired):
        grading.ground_answer(question(), answer_match(text='x=2', evidence_lines=[1]), {1: 'Em chưa biết cách giải.'}, {})


def test_grading_uses_all_selected_source_lines_including_incorrect_steps():
    source = {1: 'x=2; kiểm tra: 2+2=5', 2: 'Vậy x=3.'}
    result = grading.ground_answer(question(), answer_match(text='x=2', evidence_lines=[2, 1]), source, {})
    assert result.text == '\n'.join(source.values())


@pytest.mark.parametrize('prefix', ['', 'Câu 1: '])
def test_an_omitted_correction_is_restored_from_the_whole_answer(prefix):
    source = {1: prefix + 'x=2.', 2: 'Sửa kết quả: x=3.'}
    result = grading.ground_answer(question(), answer_match(evidence_lines=[1]), source, {})
    assert result.text == '\n'.join(source.values())


@pytest.mark.asyncio
@pytest.mark.parametrize('refs', [[1], [1, 3]])
async def test_unheaded_multiquestion_work_must_not_drop_or_reuse_lines(monkeypatch, refs):
    calls = []

    async def fake(prompt, image=None):
        calls.append(prompt)
        return json.dumps({'complete': True, 'answers': [
            {'id': '1', 'status': 'answered', 'evidence_lines': refs},
            {'id': '2', 'status': 'answered', 'evidence_lines': [3]},
        ]})

    monkeypatch.setattr(grading, 'exam_json', fake)
    data = AnalysisOut(questions=[question('1', 5), question('2', 5)], pages=[
        PageReading(role='answer', file='a.pdf', page=1, readable=True, text='x=2\nSửa kết quả: x=3\ny=4'),
    ])
    with pytest.raises(grading.ReviewRequired):
        await grading.read_answers(data)
    assert len(calls) == 2 and not data.answers


@pytest.mark.asyncio
async def test_numbered_answers_include_omitted_steps_without_crossing_question_boundaries(monkeypatch):
    async def fake(prompt, image=None):
        return json.dumps({'complete': True, 'answers': [
            {'id': '1', 'status': 'answered', 'evidence_lines': [1]},
            {'id': '2', 'status': 'answered', 'evidence_lines': [3]},
        ]})

    monkeypatch.setattr(grading, 'exam_json', fake)
    data = AnalysisOut(questions=[question('1', 5), question('2', 5)], pages=[
        PageReading(role='answer', file='a.pdf', page=1, readable=True, text='Câu 1: x=2\nSửa kết quả: x=3\nCâu 2: y=4'),
    ])
    answers = await grading.read_answers(data)
    assert answers[0].text == 'Câu 1: x=2\nSửa kết quả: x=3'
    assert answers[1].text == 'Câu 2: y=4'


@pytest.mark.asyncio
async def test_failed_mapping_of_one_numbered_answer_keeps_the_other_answer(monkeypatch):
    async def fake(prompt, image=None):
        return json.dumps({'complete': False, 'answers': [
            {'id': '1', 'status': 'answered', 'evidence_lines': [1]},
        ]})

    monkeypatch.setattr(grading, 'exam_json', fake)
    data = AnalysisOut(questions=[question('1', 5), question('2', 5)], pages=[
        PageReading(role='answer', file='a.pdf', page=1, readable=True, text='Câu 1: x=2\nCâu 2: y=4'),
    ])
    answers = await grading.read_answers(data)
    assert [answer.id for answer in answers] == ['1']
    assert {item.id for item in data.review_items} == {'2'}


@pytest.mark.parametrize('refs', [[], [99], [True]])
def test_invalid_evidence_cannot_become_an_answer(refs):
    with pytest.raises((grading.ReviewRequired, ValueError)):
        grading.ground_answer(question(), answer_match(text='', evidence_lines=refs), {1: 'x=2'}, {})


@pytest.mark.parametrize('source', ['x=2', 'Câu 1: x=2', 'Câu 2: bỏ trống'])
def test_unmatched_or_nonempty_work_cannot_silently_receive_zero(source):
    match = grading.AnswerMatch(id='1', status='blank')
    with pytest.raises(grading.ReviewRequired):
        grading.ground_answer(question(), match, {1: source}, {})


@pytest.mark.parametrize('source', ['Câu 1: bỏ trống', 'Câu 1.\nCâu 2: x=2', '[trang trống]'])
def test_explicit_blank_has_auditable_source_evidence(source):
    lines = dict(enumerate(source.splitlines(), 1))
    result = grading.ground_answer(question(), grading.AnswerMatch(id='1', status='blank'), lines, {})
    assert result.status == 'blank' and result.evidence


def reading(points, total=None):
    return grading.ExamReading(complete=True, total_points=total, questions=[
        grading.QuestionDraft(id=str(i), prompt='Solve.', max_points=p) for i, p in enumerate(points, 1)
    ])


@pytest.mark.parametrize('points,total', [([2, None, None], 20), ([2, None], None)])
def test_partial_printed_weights_are_not_overwritten_by_equal_defaults(points, total):
    with pytest.raises(grading.ReviewRequired):
        grading.question_points(reading(points, total))


@pytest.mark.parametrize('count,total,expected', [
    (1, None, ['10']), (2, None, ['5', '5']), (3, None, ['3.34', '3.33', '3.33']),
    (4, 20, ['5', '5', '5', '5']), (3, '2.50', ['0.84', '0.83', '0.83']),
])
def test_unweighted_questions_share_the_printed_total_or_default_ten(count, total, expected):
    result = grading.question_points(reading([None] * count, total))
    assert [q.max_points for q in result] == [Decimal(p) for p in expected]
    assert sum(q.max_points for q in result) == Decimal(total if total is not None else 10)


def test_equal_points_cannot_be_zero_or_exceed_question_limits():
    for count, total in [(2, '0.01'), (2, 300)]:
        with pytest.raises(grading.ReviewRequired):
            grading.question_points(reading([None] * count, total))


@pytest.mark.parametrize('total', ['Thang điểm: 20', 'Tổng điểm: 20.', 'Thang điểm = 20,00'])
def test_total_in_official_takes_priority_over_default_ten(total):
    result = grading.use_printed_official_points(reading([None, None]), [total + '\nĐáp án: nêu và giải thích.'])
    assert [q.max_points for q in grading.question_points(result)] == [10, 10]


def test_official_without_weights_allows_equal_default_points():
    result = grading.use_printed_official_points(reading([None, None]), ['Đáp án và hướng dẫn chấm điểm.\nGiải thích đúng ý nghĩa.'])
    assert [q.max_points for q in grading.question_points(result)] == [5, 5]


@pytest.mark.parametrize('source', ['Thang điểm: 20\nTổng điểm: 30', 'Thang điểm: 0', 'Thang điểm: -10', 'Ý đúng được 2 điểm.', 'Điểm: 2 cho ý đúng.'])
def test_ambiguous_or_invalid_official_points_do_not_fall_back_to_equal_ten(source):
    with pytest.raises(grading.ReviewRequired):
        grading.use_printed_official_points(reading([None, None]), [source])


def test_conflicting_printed_totals_are_not_silently_replaced():
    with pytest.raises(grading.ReviewRequired):
        grading.use_printed_official_points(reading([None, None], 10), ['Tổng điểm: 20'])


@pytest.mark.asyncio
async def test_unscored_official_solution_can_grade_using_default_ten(monkeypatch):
    async def fake(prompt, image=None):
        assert image is None
        if prompt.startswith('Xác định cấu trúc'):
            value = {'complete': True, 'questions': [{'id': '1', 'prompt': 'Giải 2x=4.', 'max_points': None}]}
        elif prompt.startswith('Ghép bài làm'):
            value = {'complete': True, 'answers': [{'id': '1', 'status': 'answered', 'evidence_lines': [1]}]}
        elif prompt.startswith('Đối chiếu đề'):
            value = {'readable': True, 'missing': [], 'keys': [{
                'id': '1', 'solution': 'Chia hai vế cho 2: x=2.', 'evidence_lines': [1],
                'rubric': [{'label': 'Giải đúng phương trình', 'max_points': 10}],
            }]}
        elif prompt.startswith('Chấm bài làm'):
            value = {'readable': True, 'feedback': 'Đúng.', 'scores': [
                {'index': 1, 'points': 10, 'quote': 'x=2', 'feedback': 'Kết quả đúng.'},
            ]}
        else:
            raise AssertionError(prompt[:60])
        return json.dumps(value)

    monkeypatch.setattr(grading, 'exam_json', fake)
    result = await grading.analyze_submission([], page_readings=[
        PageReading(role='exam', file='exam.pdf', page=1, readable=True, text='Giải 2x=4.'),
        PageReading(role='answer', file='answer.pdf', page=1, readable=True, text='Chia hai vế cho 2: x=2.'),
        PageReading(role='official', file='guide.pdf', page=1, readable=True, text='Câu 1: Chia hai vế cho 2: x=2.'),
    ])
    assert result.state == 'graded' and result.total == result.max_total == 10
    assert result.grades[0].source == 'official'
    assert 'điểm' not in result.reason  # no score is talked about (02/12/2026)


def test_one_unknown_weight_can_be_deduced_from_a_printed_total():
    result = grading.question_points(reading([7, None], 20))
    assert [q.max_points for q in result] == [7, 13]


@pytest.mark.parametrize('points', [[3, 2, 2, 3], [7, 13], [40, 60]])
def test_arbitrary_printed_point_scales_remain_supported(points):
    assert [q.max_points for q in grading.question_points(reading(points, sum(points)))] == points


def test_missing_exam_weights_can_come_from_printed_official_headers():
    result = grading.use_printed_official_points(reading([None, None]), ['Câu 1 (7 điểm)\nLời giải.\nCâu 2 (13 điểm)\nLời giải.'])
    assert [q.max_points for q in grading.question_points(result)] == [7, 13]


@pytest.mark.parametrize('qid', ['1.11', 'I.1', 'II.1a', '6'])
def test_official_weights_preserve_nonsequential_and_nested_question_identifiers(qid):
    source = grading.ExamReading(complete=True, questions=[grading.QuestionDraft(id=qid, prompt='Giải bài toán.')])
    result = grading.use_printed_official_points(source, [f'Câu {qid} (10 điểm)\nLời giải đầy đủ.'])
    assert [(q.id, q.max_points) for q in grading.question_points(result)] == [(qid, 10)]


def test_official_weights_must_not_override_a_known_conflicting_exam_weight():
    with pytest.raises(grading.ReviewRequired):
        grading.use_printed_official_points(reading([2, None]), ['Câu 1 (7 điểm)\nLời giải.\nCâu 2 (13 điểm)\nLời giải.'])


def test_unit_rates_and_alternative_awards_are_not_added_twice():
    assert check_awards('Hai ý, mỗi ý 0,5 điểm; tổng 1 điểm.', Decimal(1), '1')
    assert not check_awards('Cách 1: 1 điểm hoặc cách 2: 1 điểm.', Decimal(1), '1')


@pytest.mark.asyncio
async def test_single_written_answer_never_needs_a_model_to_rewrite_or_match_it(monkeypatch):
    calls = []

    async def fake(prompt, image=None):
        calls.append(prompt)
        return json.dumps({'complete': True, 'answers': [{'id': '1', 'status': 'answered', 'text': 'x=2', 'evidence_lines': [1]}]})

    monkeypatch.setattr(grading, 'exam_json', fake)
    data = AnalysisOut(questions=[question()], pages=[PageReading(role='answer', file='a.pdf', page=1, readable=True, text='Em chưa biết cách giải.')])
    answers = await grading.read_answers(data)
    assert not calls and answers[0].text == 'Em chưa biết cách giải.'
    assert not data.grades


@pytest.mark.asyncio
@pytest.mark.parametrize('failure', [grading.ReviewRequired('Bad criterion coverage'), HTTPException(503, 'Unavailable')])
async def test_valid_question_grade_survives_another_questions_failure(monkeypatch, failure):
    questions = [question('1', 3), question('2', 7)]

    async def read_questions(data):
        return questions

    async def read_answers(data):
        # Deliberately reverse the order: alignment must use question IDs.
        return [RecognizedAnswer(id=qid, status='answered', text=f'answer-{qid}') for qid in ['2', '1']]

    async def build_keys(data, held=None, evidence=None):
        return {q.id: (GradingKey(id=q.id, solution='Solution', rubric=[{'label': 'Criterion', 'max_points': q.max_points}]), 'ai') for q in questions}

    async def grade(q, answer, key, source, limiter):
        assert answer.text == f'answer-{q.id}'
        if q.id == '2':
            raise failure
        return QuestionGrade(id=q.id, points=3, max_points=3, feedback='Good', correction='Solution', source=source)

    monkeypatch.setattr(grading, 'read_questions', read_questions)
    monkeypatch.setattr(grading, 'read_answers', read_answers)
    monkeypatch.setattr(grading, 'build_keys', build_keys)
    monkeypatch.setattr(grading, 'grade_question', grade)
    data = await grading.analyze_submission([], page_readings=[
        PageReading(role=role, file='a.pdf', page=1, readable=True, text='Source') for role in ['exam', 'answer']
    ])
    assert data.state == 'needs_review' and data.total is None and data.max_total == 10
    assert [(g.id, g.points) for g in data.grades] == [('1', 3)]
    assert [item.id for item in data.review_items] == ['2']
