"""The grading evaluation's own measures (grading_eval/), without any AI call."""
import json
from pathlib import Path

import pytest

from grading_eval import metrics
from grading_eval.report import summarize_given, summarize_learner, typed_report


def test_score_errors():
    data = metrics.score_errors([(10, 10), (7, 7.5), (5, 8)])
    assert data == {"n": 3, "mae": round((0 + 0.5 + 3) / 3, 3), "within": round(2 / 3, 3), "worst": 3}
    assert metrics.score_errors([])["mae"] is None


def test_criterion_agreement_and_spread():
    assert metrics.criterion_agreement([2, 3, 2, 3], [2, 3, 1.5, 0]) == 0.5
    assert metrics.criterion_agreement([1, 2], [1]) is None
    assert metrics.spread([7, 7.5, 6]) == 1.5


def test_rewording_and_order_checks():
    assert metrics.same_score_violations([("a", 10, 10), ("b", 9.4, 10)]) == ["b"]
    # a fuller answer below a poorer one by more than 0.5 is wrong
    assert metrics.order_violations([("lỗi", 10, 7), ("ngược", 6, 7.5), ("sát", 7, 7.4)]) == ["ngược"]


@pytest.mark.parametrize("truth,read,rate", [
    ("v0 = 10/3, a = 37/3", "v0 = −10/3, a = −37/3", 1.0),      # both signs flipped: neither number right
    ("giây đầu đi được 9,5 m, giây cuối 0,5 m", "giây đầu đi được 0.5m, giây cuối 0,5 m", 0.5),
    ("a = −3 m/s², s = 37,5 m", "a = -3 m/s², s = 37.5 m", 0.0),  # minus and decimal written either way
    ("không có số", "gì cũng được", None),
])
def test_number_error_rate(truth, read, rate):
    assert metrics.number_error_rate(truth, read) == rate


def test_line_omission_rate():
    truth = "Liên kết hydrogen hình thành giữa H và nguyên tử có độ âm điện lớn (như O, N, F)\nĐây là liên kết yếu"
    assert metrics.line_omission_rate(truth, truth.replace("\n", "\n\n")) == 0
    assert metrics.line_omission_rate(truth, "Đây là liên kết yếu") == 0.5


def _row(set_id, answer, total, expected, attempt=1, mode="given", same_as=None, kind="tinh-toan", criteria=None,
         planted=None, signs=(), feedback="", marks=None):
    return {"set": set_id, "answer": answer, "mode": mode, "attempt": attempt, "kind": kind,
            "expected": expected, "expected_total": sum(expected), "same_as": same_as, "error": None,
            "total": total, "criteria": criteria if criteria is not None else expected,
            "planted": planted, "signs": list(signs), "feedback": feedback, "marks": marks}


def test_feedback_names_the_planted_error():
    signs = ["at²/2", "hệ số", "37,5"]
    assert metrics.mentions("Bạn quên chia 2: đúng là s = v0·t + a·t² / 2", ["a·t²/2"])
    assert metrics.mentions("Kết quả đúng phải là 37.5 m", signs)
    assert not metrics.mentions("Công thức đúng, trình bày rõ.", signs)
    assert metrics.caught(10, "Rất tốt", signs) == "missed"
    assert metrics.caught(8, "Thiếu hệ số 1/2 ở câu b", signs) == "caught"
    assert metrics.caught(8, "Trình bày chưa gọn", signs) == "unnamed"


def test_choice_marks():
    data = metrics.choice_marks([1, 0, 1, 0], [1, 0, 0, 1])
    assert data == {"n": 4, "agree": 2, "wrong": 2, "wrong_found": 1, "right": 2, "right_failed": 1}
    assert metrics.choice_marks([1, 1], [1])["n"] == 0


def test_learner_summary():
    rows = [
        _row("01", "dung", 10, [5, 5], mode="ai-key"), _row("01", "dung", 8, [5, 5], attempt=2, mode="ai-key"),
        _row("01", "loi", 5, [5, 0], mode="ai-key", planted="quên 1/2", signs=["1/2"], feedback="Câu b thiếu 1/2."),
        _row("01", "loi", 5, [5, 0], attempt=2, mode="ai-key", planted="quên 1/2", signs=["1/2"], feedback="Sai câu b."),
        _row("01", "loi", 10, [5, 0], attempt=3, mode="ai-key", planted="quên 1/2", signs=["1/2"]),
        _row("09", "sai", 8, [1, 0, 1], mode="ai-key", kind="trac-nghiem", marks=[1, 0, 0], planted="câu 2"),
        _row("09", "dung", None, [1, 1, 1], mode="ai-key", kind="trac-nghiem"),
    ]
    data = summarize_learner(rows, "ai-key")
    assert data["verdicts"] == {"caught": 1, "unnamed": 1, "missed": 1}
    assert data["false_alarms"] == ["01/dung"] and data["false_alarm_runs"] == 1 and data["right"] == 2
    assert data["changing"] == ["01/dung", "01/loi"]
    assert data["choice"] == {"n": 3, "agree": 2, "wrong": 1, "wrong_found": 1, "right": 2, "right_failed": 1}


def test_report_finds_unstable_reworded_and_inverted_answers():
    rows = [
        _row("01", "dung", 10, [5, 5]), _row("01", "dung", 10, [5, 5], attempt=2),
        _row("01", "viet-lai", 8, [5, 5], same_as="dung"), _row("01", "viet-lai", 8, [5, 5], attempt=2, same_as="dung"),
        _row("01", "loi", 4, [5, 0]), _row("01", "loi", 6, [5, 0], attempt=2),   # unstable
        _row("02", "dung", 6, [5, 5], kind="ly-thuyet"), _row("02", "thieu", 9, [5, 0], kind="ly-thuyet"),  # inverted
        _row("01", "dung", None, [5, 5], mode="ai-key"),
    ]
    data = summarize_given(rows)
    assert data["unstable"] == ["01/loi"]
    assert data["same_violations"] == ["01/viet-lai"]
    assert data["order_violations"] == ["02/thieu"]
    report = typed_report({"label": "thử", "when": "now", "model": "gpt-4o", "repeats": {"given": 2, "ai-key": 1},
                           "seconds": 1, "cost_usd": 0.01, "calls": [], "rows": rows})
    assert "Bài cài lỗi cao điểm hơn bài đúng: `02/thieu`" in report
    assert "không ra điểm" in report
    assert "## 1. AI tự lập đáp án" in report and "## 2. barem có sẵn" in report


def test_the_owner_set_is_well_formed():
    """The evaluation set lives outside the repo; checked when present."""
    folder = Path(r"D:\WORKSPACE\do an\mau-cham-bai\eval\typed")
    files = sorted(folder.glob("*.json")) if folder.is_dir() else []
    if not files:
        pytest.skip("evaluation set not on this machine")
    for path in files:
        item = json.loads(path.read_text(encoding="utf-8"))
        assert sum(c["diem"] for c in item["barem"]) == 10, path.name
        ids = {answer["id"] for answer in item["bai"]}
        assert "dung" in ids, path.name
        for answer in item["bai"]:
            assert len(answer["diem_mong_doi"]) == len(item["barem"]), (path.name, answer["id"])
            assert answer.get("giong_diem_voi", "dung") in ids
            if item["loai"] == "trac-nghiem":
                # one mark per answered question, worth its point only when it is the key's
                key = {str(i): c["tieu_chi"][-1] for i, c in enumerate(item["barem"], 1)}
                assert answer["diem_mong_doi"] == [int(answer["chon"].get(i) == k) for i, k in key.items()], (path.name, answer["id"])
            elif answer["loi_cai"]:
                assert answer["dau_hieu"], (path.name, answer["id"])


def test_the_runner_grades_with_a_given_barem_without_real_ai(monkeypatch):
    import asyncio

    from app.services import exam_grading
    from grading_eval import run_typed

    item = {
        "id": "x", "loai": "ly-thuyet", "de": "Nêu hai ý.",
        "barem": [{"tieu_chi": "Ý một", "diem": 5}, {"tieu_chi": "Ý hai", "diem": 5}],
        "bai": [{"id": "dung", "bai_lam": "Ý một đúng. Ý hai đúng.", "diem_mong_doi": [5, 5]}],
    }

    async def fake(prompt, image=None):
        return json.dumps({"readable": True, "feedback": "Tốt.", "correction": "", "scores": [
            {"index": 1, "points": 5, "quote": "Ý một đúng.", "feedback": "Đủ."},
            {"index": 2, "points": 4, "quote": "Ý hai đúng.", "feedback": "Gần đủ."},
        ]})

    monkeypatch.setattr(exam_grading, "exam_json", fake)
    rows = asyncio.run(run_typed.run([item], ["given"], {"given": 2}))
    assert [r["total"] for r in rows] == [9, 9]
    assert rows[0]["criteria"] == [5, 4] and rows[0]["expected_total"] == 10
    assert rows[0]["marks"] == [1, 0.8] and "Ý hai: Gần đủ." in rows[0]["feedback"]
    assert run_typed.cost([{"model": "gpt-4o", "in": 1_000_000, "out": 100_000}]) == 3.5


def test_a_choice_answer_carries_its_marks_like_an_answer_sheet():
    from grading_eval import run_typed

    page = run_typed.answer_page({"bai_lam": "Câu 1: B\nCâu 2: bỏ trống", "chon": {"1": "B"}})
    assert page.role == "answer" and [(c.label, c.selected_options, c.letter_only) for c in page.choices] == [("1", ["B"], True)]


def test_reasoning_tokens_are_recorded_and_priced_as_output():
    # G 6.1: gpt-5 / o models bill their thinking as output tokens
    import asyncio
    from grading_eval import run_typed

    class Response:
        status_code = 200

        def json(self):
            return {"usage": {"prompt_tokens": 1000, "completion_tokens": 3000,
                              "completion_tokens_details": {"reasoning_tokens": 2500}}}

    class Client:
        async def post(self, url, **kwargs):
            return Response()

    run_typed.CALLS.clear()
    asyncio.run(run_typed.Recording(Client()).post("u", json={"model": "gpt-5-mini"}))
    call, = run_typed.CALLS
    assert call["reasoning"] == 2500 and call["out"] == 3000
    assert run_typed.cost(run_typed.CALLS) == round(1000 * 0.25 / 1e6 + 3000 * 2.0 / 1e6, 4)
    assert run_typed.cost_by_stage(run_typed.CALLS)["-"]["reasoning"] == 2500
    run_typed.CALLS.clear()
