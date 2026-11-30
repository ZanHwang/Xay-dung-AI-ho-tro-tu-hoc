import asyncio
import json

import pytest

from app.config import settings
from app.schemas.exam import AnalysisOut, PageReading, Question
from app.services import exam_grading as grading
from app.services.exam_uploads import ExamPage


STATEMENT = '1.11. Tìm vận tốc ban đầu và gia tốc. Giây đầu đi 9,5 m, giây cuối trước khi dừng đi 0,5 m.'
WORK = 'Câu 1: s = v0 + at²/2\n9,5 = v0 + a/2\n0 = v0 + at\nt = -v0/a\nSuy ra v0 = 10/3; a = 37/3.'


@pytest.mark.asyncio
@pytest.mark.parametrize('source', [WORK, 'Phép tính sai: 9,5 = 1 + 1.\nSửa kết quả: v0 = 3.'])
async def test_one_written_question_uses_every_source_line_without_ai_matching(monkeypatch, source):
    async def forbidden(*args):
        raise AssertionError('One written target needs no model-based answer mapping.')

    monkeypatch.setattr(grading, 'exam_json', forbidden)
    data = AnalysisOut(questions=[Question(id='1', prompt=STATEMENT, max_points=10)], pages=[
        PageReading(role='answer', file='work.jpg', page=1, readable=True, text=source),
    ])
    answer, = await grading.read_answers(data)
    assert answer.status == 'answered' and answer.text == source


@pytest.mark.asyncio
async def test_one_question_does_not_hide_an_unreadable_source(monkeypatch):
    data = AnalysisOut(questions=[Question(id='1', prompt=STATEMENT, max_points=10)], pages=[
        PageReading(role='answer', file='work.jpg', page=1, readable=False, text=WORK),
    ])
    with pytest.raises(grading.ReviewRequired):
        await grading.read_answers(data)


@pytest.mark.asyncio
async def test_question_structure_extraction_cannot_change_an_original_number(monkeypatch):
    async def model(*args):
        return json.dumps({'complete': True, 'questions': [
            {'id': '1', 'prompt': STATEMENT.replace('9,5', '0,5'), 'max_points': None},
        ]})

    monkeypatch.setattr(grading, 'exam_json', model)
    data = AnalysisOut(pages=[PageReading(role='exam', file='exam.jpg', page=1, readable=True, text=STATEMENT)])
    question, = await grading.read_questions(data)
    assert question.prompt == STATEMENT and question.max_points == 10


@pytest.mark.asyncio
@pytest.mark.parametrize('values,readable', [(['0,5', '9,5', '9.5'], True), (['9,5', '9.5'], True), (['0,5', '8,5', '9,5'], False)])
async def test_confident_image_ocr_must_agree_on_the_printed_numbers(monkeypatch, values, readable):
    monkeypatch.setattr(settings, 'exam_handwriting_enabled', True)
    calls = []

    async def model(prompt, image=None):
        calls.append(prompt)
        value = values[len(calls) - 1]
        return json.dumps({'readable': True, 'verification': 'verified', 'text': STATEMENT.replace('9,5', value)})

    monkeypatch.setattr(grading, 'exam_json', model)
    page, = await grading.read_pages([ExamPage('exam', 'exam.jpg', 1, b'image')], asyncio.Semaphore(1))
    assert len(calls) == len(values) and page.readable == readable
    assert page.ocr_version == grading.EXAM_OCR_VERSION
    if readable:
        assert '9,5' in page.text or '9.5' in page.text
    else:
        assert 'chưa thống nhất' in page.reading_note
