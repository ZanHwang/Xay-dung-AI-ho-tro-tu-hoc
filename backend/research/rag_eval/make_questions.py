"""Step 1: draft the question set from the PDFs in rag_eval/data/docs/.

    python -m rag_eval.make_questions --n 120

For random passages of random pages, gpt-4o-mini writes one question whose
answer is in that passage. Output: rag_eval/data/questions.csv (opens in
Excel). A PERSON then reviews every row (column giu = 1 keep / 0 drop) and
rewrites about one third of the questions in their own words (viet_lai = 1),
so the set is not just copied sentences. Cost: about 0.02 USD for 120.
"""
import argparse
import csv
import random
import re

from rag_eval.openai_client import chat_json, cost_report
from rag_eval.pdf_text import pdf_pages
from common.env import RESEARCH_DIR

DATA = RESEARCH_DIR / "rag_eval" / "data"
PASSAGE_CHARS = 600
MIN_PAGE_CHARS = 400
COLUMNS = ["id", "tai_lieu", "trang", "doan_van", "cau_hoi", "dap_an", "giu", "viet_lai", "ghi_chu"]

PROMPT = """Bạn soạn câu hỏi ôn tập cho học sinh từ một đoạn trong tài liệu học.
Dựa DUY NHẤT vào đoạn văn dưới đây, viết 1 câu hỏi tiếng Việt mà câu trả lời nằm trong đoạn.
- Câu hỏi phải hiểu được khi không nhìn đoạn văn: nêu rõ đối tượng, KHÔNG viết "theo đoạn văn", "ở trên", "tác giả".
- Không chép nguyên một câu của đoạn văn thành câu hỏi.
- Nếu đoạn văn là mục lục, tiêu đề rời rạc, chỉ có bài tập hoặc không đủ nội dung để hỏi, trả {{"bo_qua": true}}.
Trả JSON: {{"cau_hoi": "...", "dap_an": "câu trả lời ngắn"}}

Đoạn văn:
\"\"\"{passage}\"\"\"
"""


def passage_of(text: str, rng: random.Random) -> str:
    """About PASSAGE_CHARS characters starting at a random sentence."""
    text = re.sub(r"\s+", " ", text).strip()
    starts = [0] + [m.end() for m in re.finditer(r"[.!?…]\s", text)]
    starts = [s for s in starts if s < max(1, len(text) - PASSAGE_CHARS // 2)] or [0]
    start = rng.choice(starts)
    end = start + PASSAGE_CHARS
    stop = re.search(r"[.!?…](\s|$)", text[end:])
    return text[start:end + (stop.end() if stop else 0)].strip()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=120, help="số câu muốn có (sinh dư 30% để bỏ bớt)")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    docs = sorted((DATA / "docs").glob("*.pdf"))
    if not docs:
        raise SystemExit(f"Chưa có PDF trong {DATA / 'docs'}")
    rng = random.Random(args.seed)
    pages = {doc.name: [p for p in pdf_pages(doc) if len(p[1]) >= MIN_PAGE_CHARS] for doc in docs}
    wanted = int(args.n * 1.3)
    per_doc = -(-wanted // len(docs))
    rows = []
    for doc in docs:
        candidates = pages[doc.name]
        if not candidates:
            print(f"! {doc.name}: không có trang nào có chữ (PDF dạng ảnh?) - bỏ qua")
            continue
        for number, text in rng.sample(candidates, min(per_doc, len(candidates))):
            passage = passage_of(text, rng)
            answer = chat_json(PROMPT.format(passage=passage))
            if answer.get("bo_qua") or not answer.get("cau_hoi"):
                continue
            rows.append({
                "id": len(rows) + 1, "tai_lieu": doc.name, "trang": number, "doan_van": passage,
                "cau_hoi": answer["cau_hoi"].strip(), "dap_an": str(answer.get("dap_an", "")).strip(),
                "giu": "", "viet_lai": "", "ghi_chu": "",
            })
            print(f"  {len(rows)}: {doc.name} trang {number}")
    out = DATA / "questions.csv"
    if out.exists():
        out = DATA / "questions-moi.csv"
        print(f"! questions.csv đã có (có thể bạn đã duyệt) - ghi sang {out.name}")
    with out.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Đã ghi {len(rows)} câu vào {out}")
    print(cost_report())


if __name__ == "__main__":
    main()
