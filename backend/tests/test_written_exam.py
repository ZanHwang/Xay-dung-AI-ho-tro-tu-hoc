from decimal import Decimal

import pytest

from app.schemas.exam import AnalysisOut, PageReading
from app.services import exam_grading
from app.services.written_exam import parse_numbered_written_exam


WRITTEN = """Đề thi tự luận môn Toán
Hình thức: Tự luận | Thang điểm: 10
Quy ước: làm tròn đến hai chữ số thập phân.

Câu 1 Phép tính 2 điểm
a) Tính 2 + 3. (1,0 điểm)
b) Giải thích kết quả. (1,0 điểm)

Câu 2 Phương trình 3 điểm
Giải phương trình 2x = 4 và kiểm tra nghiệm.

Câu 3 Hình học 2 điểm
Tính chu vi hình vuông cạnh 3 cm.

Câu 4 Thống kê 3 điểm
Tính trung bình cộng của 1, 2 và 3.
"""


def test_numbered_written_exam_preserves_questions_subparts_and_shared_instructions():
    questions = parse_numbered_written_exam([WRITTEN])
    assert questions is not None
    assert [(q.id, q.max_points) for q in questions] == [
        ("1", Decimal(2)), ("2", Decimal(3)), ("3", Decimal(2)), ("4", Decimal(3)),
    ]
    assert all(not q.options for q in questions)
    assert all("làm tròn đến hai chữ số thập phân" in q.prompt for q in questions)
    assert "a) Tính 2 + 3" in questions[0].prompt and "b) Giải thích" in questions[0].prompt
    assert sum(q.max_points for q in questions) == 10


def test_numbered_written_exam_works_across_pages():
    first, second = WRITTEN.split("Câu 3", 1)
    questions = parse_numbered_written_exam([first, "Câu 3" + second])
    assert questions is not None and [q.id for q in questions] == ["1", "2", "3", "4"]


@pytest.mark.parametrize('total', ['Thang điểm 10', 'Thang điểm = 10', 'Tổng điểm 10', 'Thang điểm:10'])
@pytest.mark.parametrize('label', ['Câu', 'Bài', 'Question'])
def test_printed_questions_do_not_require_a_specific_label_or_total_punctuation(total, label):
    text = WRITTEN.replace('Thang điểm: 10', total).replace('Câu ', label + ' ')
    questions = parse_numbered_written_exam([text])
    assert questions is not None and len(questions) == 4
    assert sum(q.max_points for q in questions) == 10
    assert 'Giải phương trình' in questions[1].prompt


def test_numbered_written_exam_accepts_decimal_points_in_parentheses():
    text = """Hình thức: Tự luận | Tổng điểm: 2
Câu 1: Phép tính (1,25 điểm)
Tính 1 + 2.
Câu 2: Phương trình (0,75 điểm)
Tìm x khi x + 1 = 2.
"""
    questions = parse_numbered_written_exam([text])
    assert questions is not None
    assert [q.max_points for q in questions] == [Decimal("1.25"), Decimal("0.75")]


@pytest.mark.parametrize("text", [
    WRITTEN.replace("Thang điểm: 10", "Thang điểm: 11"),
    WRITTEN.replace(" | Thang điểm: 10", ""),
    WRITTEN.replace("Câu 2 Phương trình 3 điểm", "Câu 2 Phương trình"),
    WRITTEN.replace("Câu 2", "Câu 3"),
    WRITTEN.replace("Câu 2", "Câu 1"),
    WRITTEN.replace("Phương trình 3 điểm", "Phương trình -3 điểm"),
    WRITTEN.replace("Phương trình 3 điểm", "Phương trình 0 điểm"),
    WRITTEN.replace("Giải phương trình", "Dựa vào hình bên, giải phương trình"),
    WRITTEN.replace("Giải phương trình", "Chọn đáp án đúng, giải phương trình"),
    WRITTEN.replace("Đề thi tự luận môn Toán", "Đề kết hợp trắc nghiệm và tự luận"),
    WRITTEN.rsplit("Câu 4", 1)[0] + "Câu 4 Thống kê 3 điểm\n",
])
def test_ambiguous_or_incomplete_exams_still_require_the_full_reader(text):
    assert parse_numbered_written_exam([text]) is None


@pytest.mark.asyncio
async def test_explicit_numbered_written_questions_do_not_depend_on_model_structure_output(monkeypatch):
    async def unexpected_model(*args):
        raise AssertionError("The explicit printed structure must be read locally.")

    monkeypatch.setattr(exam_grading, "exam_json", unexpected_model)
    analysis = AnalysisOut(pages=[PageReading(role="exam", file="de.pdf", page=1, readable=True, text=WRITTEN)])
    questions = await exam_grading.read_questions(analysis)
    assert len(questions) == 4 and sum(q.max_points for q in questions) == 10
