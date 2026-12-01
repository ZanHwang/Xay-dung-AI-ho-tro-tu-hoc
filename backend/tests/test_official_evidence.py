import json
from decimal import Decimal

import pytest

from app.schemas.exam import AnalysisOut, PageReading, Question
from app.services import exam_grading


def official_analysis():
    return AnalysisOut(
        questions=[Question(id="4", prompt="Tính accuracy và recall.", max_points=3)],
        pages=[
            PageReading(role="official", file="barem.pdf", page=1, readable=True,
                        text="Câu 4  3,0 điểm\n\na) 80/100 = 80%: 1 điểm.\nGhi chú chung."),
            PageReading(role="official", file="barem.pdf", page=2, readable=True,
                        text="b) recall = TP/(TP + FN) = 0: 2 điểm."),
        ],
    )


def mock_key(monkeypatch, **evidence):
    async def fake(prompt, image=None):
        assert image is None
        data = json.loads(prompt.split("Dữ liệu:\n", 1)[1])
        assert data["official_lines"]["1"] == "Câu 4  3,0 điểm"
        assert data["official_lines"]["4"].startswith("b) recall")
        return json.dumps({"readable": True, "missing": [], "keys": [{
            "id": "4", "correct_options": [], "solution": "Accuracy 80%, recall 0.",
            "rubric": [{"label": "Accuracy", "max_points": 1}, {"label": "Recall", "max_points": 2}],
            **evidence,
        }]})

    monkeypatch.setattr(exam_grading, "exam_json", fake)


@pytest.mark.asyncio
async def test_official_evidence_is_copied_from_numbered_source_lines_across_pages(monkeypatch):
    mock_key(monkeypatch, evidence_lines=[4, 1, 2, 2], evidence="A paraphrase must not become evidence.")
    keys = await exam_grading.build_keys(official_analysis())
    key, source = keys["4"]
    assert source == "official"
    assert key.evidence == "Câu 4  3,0 điểm\na) 80/100 = 80%: 1 điểm.\nb) recall = TP/(TP + FN) = 0: 2 điểm."
    assert sum(item.max_points for item in key.rubric) == Decimal(3)


@pytest.mark.parametrize("references", [[], [99], [1, 99], [0], [-1], [True], [1.5], ["1"]])
@pytest.mark.asyncio
async def test_invalid_official_line_references_never_fall_back_to_a_quote(monkeypatch, references):
    mock_key(monkeypatch, evidence_lines=references, evidence="Câu 4  3,0 điểm")
    with pytest.raises(exam_grading.ReviewRequired):
        await exam_grading.build_keys(official_analysis())


@pytest.mark.parametrize("quote, accepted", [
    ("Câu 4 3,0 điểm a) 80/100 = 80%: 1 điểm.", True),
    ("Câu 4: Accuracy là 90%", False),
    ("", False),
    ("   ", False),
])
@pytest.mark.asyncio
async def test_legacy_literal_evidence_still_requires_a_real_nonempty_quote(monkeypatch, quote, accepted):
    mock_key(monkeypatch, evidence=quote)
    if accepted:
        assert (await exam_grading.build_keys(official_analysis()))["4"][1] == "official"
    else:
        with pytest.raises(exam_grading.ReviewRequired):
            await exam_grading.build_keys(official_analysis())


@pytest.mark.parametrize("initial_points", ["0.5", "1.5"])
@pytest.mark.asyncio
async def test_official_rubric_reread_counts_per_unit_points_without_rescaling(monkeypatch, initial_points):
    analysis = AnalysisOut(
        questions=[Question(id="1", prompt="Nêu hai bước (1 điểm) và giải thích (1 điểm).", max_points=2)],
        pages=[PageReading(role="official", file="barem.pdf", page=1, readable=True,
                           text="Câu 1: 2 điểm\nHai bước: 0,5 điểm/bước.\nGiải thích: 1 điểm.")],
    )
    calls = []

    async def fake(prompt, image=None):
        data = json.loads(prompt.split("Dữ liệu:\n", 1)[1])
        calls.append(data)
        if len(calls) == 2:
            error = data["validation_errors"][0]
            assert error["id"] == "1" and Decimal(error["expected_total"]) == 2
            assert Decimal(error["rubric_total"]) == Decimal(initial_points) + 1
            assert data["previous_keys"][0]["rubric"][0]["max_points"] == initial_points
            assert data["official_lines"] == calls[0]["official_lines"]
        return json.dumps({"readable": True, "missing": [], "keys": [{
            "id": "1", "solution": "Hai bước và giải thích.", "evidence_lines": [1, 2, 3],
            "rubric": [
                {"label": "Nêu đủ hai bước, mỗi bước 0,5 điểm", "max_points": initial_points if len(calls) == 1 else "1"},
                {"label": "Giải thích", "max_points": "1"},
            ],
        }]})

    monkeypatch.setattr(exam_grading, "exam_json", fake)
    key, source = (await exam_grading.build_keys(analysis))["1"]
    assert len(calls) == 2 and source == "official"
    assert [item.max_points for item in key.rubric] == [Decimal(1), Decimal(1)]


@pytest.mark.asyncio
async def test_conflicting_official_points_still_stop_after_one_reread(monkeypatch):
    calls = 0

    async def conflicting(prompt, image=None):
        nonlocal calls
        calls += 1
        return json.dumps({"readable": True, "missing": [], "keys": [{
            "id": "4", "solution": "Accuracy 80%, recall 0.", "evidence_lines": [1, 2, 4],
            "rubric": [{"label": "Accuracy", "max_points": 1}, {"label": "Recall", "max_points": 1}],
        }]})

    monkeypatch.setattr(exam_grading, "exam_json", conflicting)
    with pytest.raises(exam_grading.ReviewRequired, match="Tổng barem câu 4"):
        await exam_grading.build_keys(official_analysis())
    assert calls == 2


@pytest.mark.asyncio
async def test_official_reread_must_still_pass_source_evidence_validation(monkeypatch):
    calls = 0

    async def invalid_source(prompt, image=None):
        nonlocal calls
        calls += 1
        return json.dumps({"readable": True, "missing": [], "keys": [{
            "id": "4", "solution": "Accuracy 80%, recall 0.", "evidence_lines": [1, 2] if calls == 1 else [99],
            "rubric": [{"label": "Accuracy", "max_points": 1}, {"label": "Recall", "max_points": calls}],
        }]})

    monkeypatch.setattr(exam_grading, "exam_json", invalid_source)
    with pytest.raises(exam_grading.ReviewRequired, match="Tham chiếu barem"):
        await exam_grading.build_keys(official_analysis())
    assert calls == 2
