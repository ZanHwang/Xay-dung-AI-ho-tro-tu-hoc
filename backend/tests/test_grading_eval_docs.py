"""grading_eval.ocr_docs and grading_eval.quiz_verifier without any AI call."""
import asyncio
import random

import pymupdf

from grading_eval import ocr_docs, quiz_verifier


def _pdf(path, pages):
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(40, 40, 560, 800), text, fontsize=10)
    doc.save(path)


NUMBERS = "\n".join(f"Bai {i}: v = {i}{i}.5 m/s, t = {i + 2} s, a = -{i}.25 m/s2" for i in range(1, 9)) + \
    "\nKet luan chung: vat dung lai hoan toan."


def test_plain_drops_latex_keeps_figure_words():
    reading = "$v = \\frac{10}{3}$ m/s và $a = 2^{3} \\cdot t_{1}$\n[Hình: đồ thị v-t]\nHết"
    assert ocr_docs.plain(reading) == "v = 10/3 m/s và a = 23  ·  t1\n đồ thị v-t]\nHết"


def test_pick_pages_only_number_rich_pages(tmp_path):
    _pdf(tmp_path / "ly.pdf", [NUMBERS, "Trang chỉ có chữ, không có số nào cả. " * 20, NUMBERS])
    pages = ocr_docs.pick_pages(tmp_path, 5, seed=1)
    assert sorted(n for _, n, _ in pages) == [1, 3]


def test_ocr_run_measures_against_the_text_layer(tmp_path, monkeypatch):
    _pdf(tmp_path / "ly.pdf", [NUMBERS])
    pages = ocr_docs.pick_pages(tmp_path, 1, seed=1)

    async def fake_call(prompt, image, **kwargs):
        assert prompt == ocr_docs.vision.OCR_PROMPT and image.startswith(b"\x89PNG")
        if kwargs["model"] == "tot":
            return pages[0][2]
        lines = [line for line in pages[0][2].splitlines() if line.strip()]
        return "\n".join(lines[:-1]).replace("-1.25", "1.25")  # a lost sign, a lost line

    monkeypatch.setattr(ocr_docs.vision, "_call", fake_call)
    rows = asyncio.run(ocr_docs.run(pages, ["tot", "kem"], [150]))
    by_model = {r["model"]: r for r in rows}
    assert by_model["tot"]["number_error"] == 0 and by_model["tot"]["word_omission"] == 0
    assert by_model["kem"]["number_error"] > 0 and by_model["kem"]["word_omission"] > 0
    report = ocr_docs.report({"when": "now", "seconds": 1, "cost_usd": 0.0, "rows": rows, "calls": []})
    assert "`kem` | 150" in report and "ly.pdf tr.1" in report


def test_plant_moves_half_the_keys():
    questions = [{"question_text": f"Câu {i}", "options": ["a", "b", "c", "d"], "correct_answer": i % 4} for i in range(8)]
    mixed = quiz_verifier.plant(questions, random.Random(0))
    planted = [q for q in mixed if q["planted"]]
    assert len(planted) == 4
    assert all(q["correct_answer"] != q["true_answer"] for q in planted)
    assert all(q["correct_answer"] == q["true_answer"] for q in mixed if not q["planted"])


def test_quiz_verifier_counts_caught_and_rejected(tmp_path, monkeypatch):
    _pdf(tmp_path / "ly.pdf", [NUMBERS] * 15)
    passages = quiz_verifier.pick_passages(tmp_path, 1, seed=1)
    assert passages and len(passages[0][1]) == quiz_verifier.PASSAGE_CHARS

    async def fake_generate(**kwargs):
        assert kwargs["context"] == passages[0][1]
        return [{"question_text": f"Câu {i}?", "options": ["1", "2", "3", "4"], "correct_answer": "B"} for i in range(6)]

    async def fake_verify(subject, topic, questions, context):
        assert all("planted" not in q for q in questions)  # the checker never sees which is planted
        # a perfect checker: accepts exactly the questions whose key is still B (index 1)
        return [{"ok": q["correct_answer"] == 1, "reason": ""} for q in questions]

    monkeypatch.setattr(quiz_verifier.llm_manager, "generate_quiz", fake_generate)
    monkeypatch.setattr(quiz_verifier.llm_manager, "verify_quiz_questions", fake_verify)
    rows = asyncio.run(quiz_verifier.run(passages, "Vật lý", 6, seed=2))
    data = quiz_verifier.summarize(rows)
    assert data == {"n": 6, "planted": 3, "caught": 3, "intact": 3, "rejected": 0, "positions": {"A": 0, "B": 6, "C": 0, "D": 0}}
    report = quiz_verifier.report({"when": "now", "subject": "Vật lý", "per": 6, "passages": ["x"],
                                   "calls": [], "cost_usd": 0.0, "rows": rows})
    assert "3/3 (100%)" in report and "0/3 (0%)" in report


def test_reference_pages_and_subjects():
    assert ocr_docs.is_reference_page("1. Smith (1999). ISBN 978-0. Truy cập 2020. http://x")
    assert not ocr_docs.is_reference_page("v = 10 m/s, t = 3 s")
    assert ocr_docs.normal("𝑥2 + 𝑎") == "x2 + a"
    assert quiz_verifier.subject_of("wiki-phuong-trinh-bac-hai.pdf@12", {"newton": "Vật lý", "bac-hai": "Toán"}, "Lý") == "Toán"
    assert quiz_verifier.subject_of("khac.pdf@1", {"newton": "Vật lý"}, "Lý") == "Lý"


def test_word_omission_ignores_line_breaks_and_old_capped_readings():
    from grading_eval import metrics

    truth = "Quang hợp tạo ra chất hữu cơ" + chr(10) + "và giải phóng khí oxi cho"
    assert metrics.word_omission_rate(truth, "Quang hợp tạo ra chất hữu cơ và giải phóng khí oxi cho") == 0
    assert metrics.word_omission_rate(truth, "Quang hợp tạo ra chất hữu cơ") == round(6 / 13, 3)  # 6 of 13 words lost
    long_truth = ("Dòng văn bản đủ dài số 12 và 13" + chr(10)) * 3
    assert ocr_docs.score(long_truth, "x" * ocr_docs.OLD_CAP, capped=True)["number_error"] is None
    assert ocr_docs.score(long_truth, long_truth)["number_error"] == 0
    crumbs = "1/2" + chr(10) + "-4/3" + chr(10)  # axis labels of a chart: left out
    assert ocr_docs.score(crumbs + long_truth, long_truth)["number_error"] == 0


def test_photo_report_shows_confidence_and_the_cached_second_run():
    from grading_eval.run_photos import report
    v = {"verdict": "dung", "points": 5, "max": 5, "key": ["B"], "chosen": ["B"], "feedback": "Đúng.", "confidence": "high"}
    result = {"folder": "bo-x", "when": "now", "mode": "rieng", "calls": [{}] * 6, "cost_usd": 0.05, "seconds": 20,
              "analysis": {"state": "graded", "reason": ""}, "verdicts": {"1": v}, "read_model": "gpt-4o-mini",
              "second_run": {"calls": [{}] * 3, "cost_usd": 0.02, "seconds": 9, "cached_keys": 1, "verdicts": {"1": v}}}
    text = report(result)
    assert "| 1 | dung | high |" in text and "Mô hình đọc trang đầu tiên: gpt-4o-mini" in text
    assert "Lần chấm thứ 2 với bộ nhớ đệm đáp án (C3): 3 lượt gọi" in text and "giống lần 1: 1/1" in text


def test_personalisation_measurement_offers_the_topics_found_so_far(monkeypatch):
    import asyncio
    from grading_eval import personalization_eval as p
    from app.services.exam_mistakes import TaggedMistake
    offered = []

    async def tag(analysis, known=None):
        offered.append(list(known or []))
        return [TaggedMistake(id=g.id, topic="Tích phân", error_type="tinh_toan") for g in analysis.grades]

    monkeypatch.setattr(p, "tag_mistakes", tag)
    rows = asyncio.run(p.run())
    assert len(rows) == sum(len(items) for items in p.SCENARIO)
    assert offered[0] == [] and offered[1] == ["Tích phân"]


def test_tutor_measurement_keeps_only_reviewed_questions(tmp_path):
    from grading_eval.tutor_eval import load
    path = tmp_path / "q.csv"
    path.write_text("id,tai_lieu,trang,doan_van,cau_hoi,dap_an,giu\n1,a.pdf,2,x,Hỏi 1?,y,1\n2,a.pdf,3,x,Hỏi 2?,y,0\n"
                    "3,a.pdf,4,x,Hỏi 3?,y,x\n", encoding="utf-8-sig")
    assert [r["id"] for r in load(path, 30)] == ["1", "3"]
    assert [r["id"] for r in load(path, 1)] == ["1"]
