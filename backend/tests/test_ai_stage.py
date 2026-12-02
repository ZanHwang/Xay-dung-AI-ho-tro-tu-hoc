"""Each AI call of a grading is labelled with its step, so the evaluation
tools can show what each step costs (cost optimisation, step C0)."""
import asyncio

from tests.test_exams import exam_db, model_response  # noqa: F401 - exam_db is a fixture
from app.ai.stage import AI_STAGE
from app.services import exam_grading
from app.services.exam_uploads import ExamPage
from grading_eval.run_typed import cost_by_stage


def test_every_ai_call_of_a_grading_names_its_step(exam_db, monkeypatch):
    seen = []
    fake = model_response()

    async def model(prompt, image=None):
        seen.append((AI_STAGE.get(), prompt[:20]))
        return await fake(prompt, image)

    monkeypatch.setattr(exam_grading, "exam_json", model)
    pages = [ExamPage("exam", "de.jpg", 1, b"\xff\xd8\xffde"), ExamPage("answer", "bai.jpg", 1, b"\xff\xd8\xffbai")]
    analysis = asyncio.run(exam_grading.analyze_submission(pages))
    assert analysis.grades
    stages = [stage for stage, _ in seen]
    assert "-" not in stages
    assert stages[:2] == ["doc-trang", "doc-trang"]
    assert {"lay-de", "ghep-bai-lam", "giai-dap-an", "cham"} <= set(stages)
    # the steps come in order: reading, then the questions, ..., grading last
    order = ["doc-trang", "lay-de", "ghep-bai-lam", "giai-dap-an", "cham"]
    assert [order.index(s) for s in stages if s in order] == sorted(order.index(s) for s in stages if s in order)


def test_cost_by_stage_adds_up_each_step_most_expensive_first():
    calls = [
        {"stage": "doc-trang", "model": "gpt-4o", "in": 1000, "out": 1000},
        {"stage": "doc-trang", "model": "gpt-4o", "in": 1000, "out": 1000},
        {"stage": "cham", "model": "gpt-4o-mini", "in": 1000, "out": 1000},
        {"stage": "cham", "model": "gpt-4o-mini", "in": 1000, "out": 1000},
    ]
    stages = cost_by_stage(calls)
    assert list(stages) == ["doc-trang", "cham"]
    assert stages["doc-trang"] == {"calls": 2, "in": 2000, "out": 2000, "reasoning": 0, "usd": 0.025}
    assert stages["cham"] == {"calls": 2, "in": 2000, "out": 2000, "reasoning": 0, "usd": 0.0015}
