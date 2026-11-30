from decimal import Decimal

import pytest

from app.schemas.exam import AnalysisOut, PageReading
from app.services import exam_grading
from app.services.written_exam import parse_numbered_written_exam
from app.services.written_official import OfficialRubricConflict, parse_written_official


EXAM = """Đề thi tự luận. Thang điểm: 4
Câu 1 Phép tính 2 điểm
a) Nêu hai phép tính và kết quả. (1,0 điểm)
b) Giải thích. (1,0 điểm)
Câu 2 Nhận xét 2 điểm
Nêu nhận xét và hai cách kiểm tra.
"""
OFFICIAL = """Đáp án và barem. Chấp nhận cách trình bày tương đương.
Câu 1 2,0 điểm
a) Hai phép tính đúng: 0,5 điểm/phép tính. b) Giải thích đúng: 1 điểm.
Câu 2 2,0 điểm
Nhận xét: 1 điểm; hai cách kiểm tra: 0,5 điểm/cách.
"""


def test_printed_subquestion_weights_preserve_per_unit_instructions_and_examples():
    questions = parse_numbered_written_exam([EXAM])
    keys = parse_written_official([OFFICIAL], questions)
    assert keys is not None
    assert [c.max_points for c in keys['1'].rubric] == [Decimal(1), Decimal(1)]
    assert '0,5 điểm/phép tính' in keys['1'].rubric[0].label
    assert 'Chấp nhận cách trình bày tương đương' in keys['1'].solution
    assert keys['2'].rubric[0].max_points == 2
    assert 'hai cách kiểm tra' in keys['2'].rubric[0].label


def test_official_sections_can_cross_pages():
    first, second = OFFICIAL.split('b)')
    keys = parse_written_official([first, 'b)' + second], parse_numbered_written_exam([EXAM]))
    assert keys is not None and set(keys) == {'1', '2'}


@pytest.mark.parametrize('source', [
    OFFICIAL.replace('Câu 1 2,0', 'Câu 1 3,0'),
    OFFICIAL.replace('Câu 2 2,0', 'Câu 1 2,0'),
    OFFICIAL.replace('Câu 2 2,0', 'Câu 3 2,0'),
    OFFICIAL.split('Câu 2')[0],
    OFFICIAL.replace('b) Giải thích', 'c) Giải thích'),
    OFFICIAL.replace('b) Giải thích đúng: 1 điểm.', ''),
    OFFICIAL.replace('Câu 2 2,0 điểm', 'Câu 2'),
    OFFICIAL.replace('Câu 2 2,0 điểm\nNhận xét: 1 điểm; hai cách kiểm tra: 0,5 điểm/cách.', 'Câu 2 2,0 điểm'),
])
def test_ambiguous_official_sources_fall_back_to_full_reader(source):
    assert parse_written_official([source], parse_numbered_written_exam([EXAM])) is None


@pytest.mark.parametrize('award', ['3 điểm', '-1 điểm', '0,75 điểm; ý tiếp theo: 0,75 điểm', '0,5 điểm'])
def test_conflicting_official_awards_are_rejected_instead_of_hidden_by_grouping(award):
    source = OFFICIAL.replace('b) Giải thích đúng: 1 điểm.', f'b) Giải thích đúng: {award}.')
    with pytest.raises(OfficialRubricConflict):
        parse_written_official([source], parse_numbered_written_exam([EXAM]))


@pytest.mark.parametrize('total', ['tổng 1 điểm', 'tổng cộng: 1 điểm', 'tối đa 1 điểm'])
def test_printed_total_does_not_hide_conflicting_component_awards(total):
    exam = 'Đề thi tự luận\nThang điểm: 1\nCâu 1 (1 điểm)\nNêu hai ý.'
    official = f'Câu 1 (1 điểm)\nÝ thứ nhất: 0,75 điểm; ý thứ hai: 0,75 điểm; {total}.'
    with pytest.raises(OfficialRubricConflict):
        parse_written_official([official], parse_numbered_written_exam([exam]))


def test_consistent_components_and_total_are_not_double_counted():
    exam = 'Đề thi tự luận\nThang điểm: 1\nCâu 1 (1 điểm)\nNêu hai ý.'
    official = 'Câu 1 (1 điểm)\nÝ thứ nhất: 0,5 điểm; ý thứ hai: 0,5 điểm; tổng 1 điểm.'
    keys = parse_written_official([official], parse_numbered_written_exam([exam]))
    assert keys['1'].rubric[0].max_points == 1


@pytest.mark.parametrize('qid', ['1.11', 'I.1', 'II.1a'])
def test_nested_question_ids_work_through_exam_and_official_readers(qid):
    exam = f'Đề thi tự luận\nThang điểm: 1\nCâu {qid} (1 điểm)\nNêu một ý.'
    official = f'Câu {qid} (1 điểm)\nNêu ý đúng: 1 điểm.'
    questions = parse_numbered_written_exam([exam])
    assert questions[0].id == qid
    assert parse_written_official([official], questions)[qid].rubric[0].max_points == 1


@pytest.mark.parametrize('prompt', [
    EXAM.replace('(1,0 điểm)', '', 1),
    EXAM.replace('(1,0 điểm)', '(0,5 điểm)', 1),
    EXAM.replace('b) Giải thích', 'c) Giải thích'),
])
def test_subquestion_weights_must_be_explicit_complete_and_sum_to_question_total(prompt):
    assert parse_written_official([OFFICIAL], parse_numbered_written_exam([prompt])) is None


@pytest.mark.asyncio
async def test_explicit_written_official_rubric_does_not_require_model_extraction(monkeypatch):
    async def unexpected(*args, **kwargs):
        raise AssertionError('Explicit source weights should be read locally.')

    monkeypatch.setattr(exam_grading, 'exam_json', unexpected)
    analysis = AnalysisOut(questions=parse_numbered_written_exam([EXAM]), pages=[
        PageReading(role='official', file='barem.pdf', page=1, readable=True, text=OFFICIAL),
    ])
    keys = await exam_grading.build_keys(analysis)
    assert all(source == 'official' for _, source in keys.values())
    assert sum(c.max_points for key, _ in keys.values() for c in key.rubric) == 4


@pytest.mark.parametrize('official_code, recognized', [('A01', True), ('B02', False), ('', False)])
def test_exam_codes_must_match_before_using_printed_weights(official_code, recognized):
    questions = parse_numbered_written_exam(['Mã đề: A01\n' + EXAM])
    source = ('Mã đề: ' + official_code + '\n' if official_code else '') + OFFICIAL
    assert (parse_written_official([source], questions) is not None) is recognized


def test_wrapped_subquestion_points_and_per_unit_precision_preserve_printed_totals():
    exam = EXAM.replace('Thang điểm: 4', 'Thang điểm 4').replace('(1,0 điểm)', '(1,0\n\nđiểm)')
    source = OFFICIAL.replace('Hai phép tính đúng: 0,5 điểm/phép tính.',
                              'Bốn bước, mỗi bước 0,125 điểm, tổng 0,5 điểm; kết quả 0,5 điểm.')
    questions = parse_numbered_written_exam([exam])
    keys = parse_written_official([source], questions)
    assert keys is not None
    assert keys['1'].rubric[0].max_points == 1
    assert '0,125 điểm' in keys['1'].rubric[0].label


def test_exam_and_official_can_use_different_question_labels():
    questions = parse_numbered_written_exam([EXAM.replace('Câu ', 'Bài ')])
    assert parse_written_official([OFFICIAL], questions) is not None
