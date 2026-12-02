import asyncio
import json

import pytest

from app.config import settings
from app.services import exam_grading
from app.services.exam_uploads import ExamPage


COMPLETE = "1.11. Tìm vận tốc ban đầu và gia tốc. Giây đầu đi 9,5 m, giây cuối trước khi dừng đi 0,5 m."
NOTE = "Bỏ mảnh câu trước ở mép trên và câu 1.12 bị cắt ở mép dưới."


@pytest.mark.asyncio
async def test_an_uncertain_page_is_read_once_and_kept_for_the_learner_to_correct(monkeypatch):
    # One reading per page (02/12/2026): an unsure reading is not read again,
    # it is shown beside the photo for the learner to correct.
    monkeypatch.setattr(settings, 'exam_handwriting_enabled', True)
    calls = []
    unsure = '1.11. Giây đầu đi 0,5 m. 1.12 [không đọc được]'

    async def fake(prompt, image=None):
        calls.append(prompt)
        assert image == b'jpeg'
        return json.dumps({'readable': False, 'text': unsure, 'reading_note': NOTE})

    monkeypatch.setattr(exam_grading, 'exam_json', fake)
    result, = await exam_grading.read_pages([ExamPage('exam', 'crop.jpg', 1, b'jpeg')], asyncio.Semaphore(1))
    assert len(calls) == 1 and not result.readable
    assert result.text == unsure and result.reading_note == NOTE


@pytest.mark.asyncio
@pytest.mark.parametrize('role', ['exam', 'answer', 'official'])
async def test_invalid_image_json_without_pdf_text_is_not_read_again_and_left_for_the_learner(monkeypatch, role):
    monkeypatch.setattr(settings, 'exam_handwriting_enabled', True)
    calls = 0

    async def fake(*args):
        nonlocal calls
        calls += 1
        return 'invalid JSON' if calls == 1 else json.dumps({'readable': True, 'text': 'Clear source text'})

    monkeypatch.setattr(exam_grading, 'exam_json', fake)
    result, = await exam_grading.read_pages([ExamPage(role, 'crop.jpg', 1, b'jpeg')], asyncio.Semaphore(1))
    assert not result.readable and result.text == '' and calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize('readable', [False, True])
async def test_a_margin_note_cannot_override_uncertain_numbers_in_the_main_question(monkeypatch, readable):
    monkeypatch.setattr(settings, 'exam_handwriting_enabled', True)
    calls = 0

    async def fake(*args):
        nonlocal calls
        calls += 1
        return json.dumps({'readable': readable, 'text': '1.11. Giây đầu đi [không đọc được] m.', 'reading_note': NOTE})

    monkeypatch.setattr(exam_grading, 'exam_json', fake)
    result, = await exam_grading.read_pages([ExamPage('exam', 'crop.jpg', 1, b'jpeg')], asyncio.Semaphore(1))
    assert not result.readable and calls == 1


@pytest.mark.asyncio
async def test_a_grade_from_complete_cropped_content_displays_its_limited_scope(monkeypatch):
    monkeypatch.setattr(settings, 'exam_handwriting_enabled', True)

    async def fake(prompt, image=None):
        if prompt.startswith('Đọc đề in'):
            return json.dumps({'readable': True, 'text': COMPLETE, 'reading_note': NOTE})
        if prompt.startswith('Đọc nguyên văn chữ viết tay'):
            return json.dumps({'readable': True, 'text': 'Bài giải: v0 = 10; a = -1.'})
        if prompt.startswith('Xác định cấu trúc'):
            assert COMPLETE in prompt
            assert '1.12' not in prompt
            return json.dumps({'complete': True, 'questions': [{'id': '1.11', 'prompt': COMPLETE, 'max_points': 10}]})
        if prompt.startswith('Ghép bài làm'):
            return json.dumps({'complete': True, 'answers': [{'id': '1.11', 'status': 'answered',
                               'text': 'Bài giải: v0 = 10; a = -1.', 'evidence_lines': [1]}]})
        if prompt.startswith('Tự giải'):
            return json.dumps({'complete': True, 'keys': [{'id': '1.11', 'solution': 'Đối chiếu hai quãng đường.',
                               'rubric': [{'label': 'Lập luận và kết quả', 'max_points': 10}]}]})
        assert prompt.startswith('Chấm bài làm')
        return json.dumps({'readable': True, 'scores': [{'index': 1, 'points': 5, 'quote': 'v0 = 10; a = -1.',
                           'feedback': 'Cần ghi các bước lập luận.'}], 'feedback': 'Thiếu bước giải.'})

    monkeypatch.setattr(exam_grading, 'exam_json', fake)
    result = await exam_grading.analyze_submission([
        ExamPage('exam', 'crop.jpg', 1, b'exam image'), ExamPage('answer', 'work.jpg', 1, b'answer image'),
    ])
    assert result.state == 'graded' and result.total == 5
    assert [q.id for q in result.questions] == ['1.11']
    assert 'chỉ áp dụng' in result.reason and NOTE in result.reason


@pytest.mark.asyncio
async def test_an_uncertain_main_question_never_reaches_grading_even_with_a_margin_note(monkeypatch):
    monkeypatch.setattr(settings, 'exam_handwriting_enabled', True)

    async def fake(prompt, image=None):
        if prompt.startswith('Đọc đề in'):
            return json.dumps({'readable': False, 'text': '1.11. Số liệu chưa rõ.', 'reading_note': NOTE})
        assert prompt.startswith('Đọc nguyên văn chữ viết tay')
        return json.dumps({'readable': True, 'text': 'Bài giải rõ.'})

    monkeypatch.setattr(exam_grading, 'exam_json', fake)
    result = await exam_grading.analyze_submission([
        ExamPage('exam', 'crop.jpg', 1, b'exam image'), ExamPage('answer', 'work.jpg', 1, b'answer image'),
    ])
    assert result.state == 'needs_review' and result.total is None
    assert not result.grades and 'Chưa đọc được trang' in result.reason


@pytest.mark.asyncio
@pytest.mark.parametrize('text', ['', 'Câu 1: Giá trị [không đọc được] m.'])
async def test_a_readable_flag_cannot_override_missing_or_uncertain_source_text(monkeypatch, text):
    monkeypatch.setattr(settings, 'exam_handwriting_enabled', True)
    calls = 0

    async def fake(*args):
        nonlocal calls
        calls += 1
        return json.dumps({'readable': True, 'text': text})

    monkeypatch.setattr(exam_grading, 'exam_json', fake)
    result, = await exam_grading.read_pages([ExamPage('exam', 'unclear.jpg', 1, b'jpeg')], asyncio.Semaphore(1))
    assert not result.readable and calls == 1
