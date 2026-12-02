"""Personalisation from grading (report 3.5 / 4.6, measurement D3): does
"Lỗi hay gặp" point at the right topic and the right kind of mistake?

    venv\Scripts\python -m grading_eval.personalization_eval <results-dir>

A made-up learner (SCENARIO, no real data) hands in 4 papers over time; each
missed question has a known true topic and kind of mistake. The app's own
tagger (app.services.exam_mistakes.tag_mistakes, gpt-4o-mini) tags each
paper, offered the topics found so far (as in the app). Measured:
- kind of mistake right: tags equal to the true kind;
- topic names per true topic: 1 = the same topic always gets the same name
  (what lets the counts add up);
- the most frequent topic is the true weakest one.
Cost: ~0.002 USD (4 calls of gpt-4o-mini).
"""
import asyncio
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from app.schemas.exam import AnalysisOut, Question, QuestionGrade
from app.services.exam_mistakes import tag_mistakes

# (question, feedback, correction, true topic, true kind) per missed question, paper by paper
SCENARIO = [
    [("Tính diện tích hình phẳng giới hạn bởi y = x^2 - 2x và trục Ox.", "Bài làm lấy tích phân không có trị tuyệt đối nên ra -4/3.",
      "Diện tích là tích phân của |x^2 - 2x| từ 0 đến 2, bằng 4/3.", "tich_phan", "khai_niem"),
     ("Giải phương trình 2x + 3 = 11.", "Chuyển vế sai dấu: 2x = 14.", "2x = 8 nên x = 4.", "phuong_trinh", "tinh_toan")],
    [("Tính diện tích hình phẳng giữa y = x và y = x^2.", "Tính đúng cận nhưng nhân sai: 1/2 - 1/3 = 1/5.", "1/2 - 1/3 = 1/6.", "tich_phan", "tinh_toan"),
     ("Tính thể tích khối tròn xoay khi quay y = sin x (0 ≤ x ≤ π) quanh Ox.", "Quên nhân π.", "V = π ∫ sin^2 x dx = π^2/2.", "tich_phan", "thieu_buoc")],
    [("Tính ∫ từ 0 đến 1 của 2x dx.", "Kết quả 2: quên chia 2 khi lấy nguyên hàm.", "Nguyên hàm x^2, kết quả 1.", "tich_phan", "tinh_toan"),
     ("Tìm đạo hàm của y = x^3.", "Viết y' = x^2.", "y' = 3x^2.", "dao_ham", "khai_niem")],
    [("Diện tích hình phẳng giới hạn bởi y = 2^x, y = 1, x = 0, x = 2.", "Đọc nhầm đề thành y = 2x.", "Đề là y = 2^x; S = 3/ln2 - 2.", "tich_phan", "doc_de")],
]
WEAKEST = "tich_phan"


def paper(items) -> AnalysisOut:
    questions, grades = [], []
    for index, (prompt, feedback, correction, _, _) in enumerate(items, 1):
        questions.append(Question(id=str(index), prompt=prompt, max_points=Decimal(5)))
        grades.append(QuestionGrade(id=str(index), points=Decimal(0), max_points=Decimal(5), feedback=feedback,
                                    correction=correction, source="ai"))
    return AnalysisOut(questions=questions, grades=grades)


async def run() -> list[dict]:
    known: Counter = Counter()
    rows = []
    for number, items in enumerate(SCENARIO, 1):
        tagged = {t.id: t for t in await tag_mistakes(paper(items), [name for name, _ in known.most_common()])}
        for index, (_, _, _, topic, kind) in enumerate(items, 1):
            t = tagged.get(str(index))
            rows.append({"bai": number, "cau": index, "chu_de_that": topic, "loai_that": kind,
                         "chu_de_ai": t.topic if t else None, "loai_ai": t.error_type if t else None})
            if t:
                known[t.topic] += 1
    return rows


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    rows = asyncio.run(run())
    tagged = [r for r in rows if r["chu_de_ai"]]
    names = defaultdict(set)
    for r in tagged:
        names[r["chu_de_that"]].add(r["chu_de_ai"])
    top = Counter(r["chu_de_ai"] for r in tagged).most_common(1)
    top_right = bool(top) and top[0][0] in names[WEAKEST]
    lines = [f"# Cá nhân hoá — kịch bản người học giả ({datetime.now():%d/%m/%Y %H:%M})", "",
             f"- Câu được gắn nhãn: {len(tagged)}/{len(rows)}",
             f"- Loại lỗi đúng: {sum(r['loai_ai'] == r['loai_that'] for r in tagged)}/{len(tagged)}",
             "- Số tên chủ đề cho mỗi chủ đề thật (1 = luôn cùng tên): "
             + ", ".join(f"{k} {len(v)}" for k, v in names.items()),
             f"- Chủ đề hay sai nhất do app chỉ ra: {top[0][0] if top else '–'} → {'đúng' if top_right else 'sai'} "
             f"(chủ đề yếu thật: {WEAKEST})", "",
             "| Bài | Câu | Chủ đề thật | Loại thật | Chủ đề AI | Loại AI |", "|---|---|---|---|---|---|"]
    lines += [f"| {r['bai']} | {r['cau']} | {r['chu_de_that']} | {r['loai_that']} | {r['chu_de_ai']} | {r['loai_ai']} |" for r in rows]
    out = Path(sys.argv[1]) / f"{datetime.now():%Y%m%d-%H%M}-ca-nhan-hoa"
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"-> {out}")


if __name__ == "__main__":
    main()
