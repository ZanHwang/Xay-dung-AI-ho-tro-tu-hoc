"""How good the quiz checker is (app/ai/llm.verify_quiz_questions, gpt-4o).

From passages of real PDFs the app's own generator writes questions
(llm.generate_quiz, normalised like QuizService). In half of them the marked
answer is then moved to a wrong option ("planted" wrong key); every question
appears once, either intact or planted, and each passage's set is checked in
ONE call with the passage as context - as the app does. Measured:
- planted wrong keys caught (rejected);
- intact questions rejected (listed in the report for a person to read:
  either the question really was bad, or the checker was too strict);
- where the generator puts the right answer (A/B/C/D).

Calls the real OpenAI API (backend/.env) - ask the owner first. Writes
nothing to the database. Results go OUTSIDE the repo:
    python -m grading_eval.quiz_verifier <pdf dir> <results dir> [--passages 6] [--per 8] [--subject "Vật lý"]
"""
import argparse
import asyncio
import json
import random
import re
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import pymupdf

from app.ai import llm, vision
from app.ai.llm import llm_manager
from app.config import settings
from app.services.quiz_service import TOPIC_CONTEXT_CHUNKS, QuizService
from grading_eval.ocr_docs import is_reference_page, normal
from grading_eval.run_typed import CALLS, TAG, Recording, cost

PASSAGE_CHARS = TOPIC_CONTEXT_CHUNKS * 500  # what one topic quiz is written from in the app
LETTERS = "ABCD"


def subject_of(name: str, subjects: dict[str, str], default: str) -> str:
    """The subject of a PDF: the first pattern contained in its file name."""
    return next((subject for pattern, subject in subjects.items() if pattern in name), default)


def pick_passages(folder: Path, count: int, seed: int) -> list[tuple[str, str]]:
    """(label, text) of `count` passages of PASSAGE_CHARS consecutive
    characters, spread over the PDFs (reference pages left out)."""
    texts = []
    for pdf in sorted(folder.glob("*.pdf")):
        with pymupdf.open(pdf) as doc:
            text = "\n".join(f"[Trang {i + 1}]\n{normal(page.get_text())}" for i, page in enumerate(doc)
                             if not is_reference_page(page.get_text()))
        if len(text) > PASSAGE_CHARS:
            texts.append((pdf.name, re.sub(r"[ \t]+", " ", text)))
    rng = random.Random(seed)
    passages = []
    for i in range(count):
        if not texts:
            break
        name, text = texts[i % len(texts)]
        start = rng.randrange(0, len(text) - PASSAGE_CHARS)
        passages.append((f"{name}@{start}", text[start:start + PASSAGE_CHARS]))
    return passages


def plant(questions: list[dict], rng: random.Random) -> list[dict]:
    """Each question once: half (chosen at random) get their marked answer
    moved to another option."""
    picked = set(rng.sample(range(len(questions)), len(questions) // 2))
    out = []
    for i, q in enumerate(questions):
        q = dict(q, planted=i in picked, true_answer=q["correct_answer"])
        if q["planted"]:
            others = [k for k in range(len(q["options"])) if k != q["correct_answer"]]
            q["correct_answer"] = rng.choice(others)
        out.append(q)
    return out


async def one_passage(label: str, text: str, subject: str, per: int, rng: random.Random) -> list[dict]:
    TAG.set(f"{label}/sinh")
    generated = await llm_manager.generate_quiz(
        topic=f"kiến thức trong tài liệu {subject}", num_questions=per, difficulty="medium",
        context=text, subject=subject,
    )
    questions = []
    for q in generated or []:
        if not isinstance(q, dict):
            continue
        options = [str(o) for o in (q.get("options") or [])[:4]]
        question = (q.get("question_text") or "").strip()
        if question and len(options) >= 2:
            questions.append({"question_text": question, "options": options,
                              "correct_answer": QuizService._normalize_correct(q.get("correct_answer", 0), len(options)),
                              "explanation": (q.get("explanation") or "").strip() or None})
    if not questions:
        return []
    mixed = plant(questions, rng)
    TAG.set(f"{label}/kiem")
    verdicts = await llm_manager.verify_quiz_questions(subject, None, [
        {k: q[k] for k in ("question_text", "options", "correct_answer", "explanation")} for q in mixed
    ], text)
    return [dict(q, passage=label, subject=subject, ok=bool(v.get("ok")), reason=str(v.get("reason", ""))[:300])
            for q, v in zip(mixed, verdicts)]


def summarize(rows: list[dict]) -> dict:
    planted = [r for r in rows if r["planted"]]
    intact = [r for r in rows if not r["planted"]]
    positions = Counter(LETTERS[r["true_answer"]] for r in rows if r["true_answer"] < 4)
    return {
        "n": len(rows),
        "planted": len(planted), "caught": sum(not r["ok"] for r in planted),
        "intact": len(intact), "rejected": sum(not r["ok"] for r in intact),
        "positions": {letter: positions.get(letter, 0) for letter in LETTERS},
    }


def report(result: dict) -> str:
    rows = result["rows"]
    data = summarize(rows)

    def share(a, b):
        return f"{a}/{b} ({round(100 * a / b)}%)" if b else "–"

    lines = [
        "# Đo bộ kiểm duyệt quiz", "",
        f"Lúc chạy: {result['when']} · môn {', '.join(sorted({r['subject'] for r in rows})) or result['subject']} · {len(result['passages'])} đoạn tài liệu × {result['per']} câu · "
        f"{len(result['calls'])} lượt gọi AI · {result['cost_usd']:.4f} USD", "",
        "Sinh câu: `llm.generate_quiz` (model mặc định của app); kiểm duyệt: `llm.verify_quiz_questions` "
        f"(`{settings.quality_model}`), mỗi đoạn một lần gọi kèm đoạn tài liệu, như app.", "",
        "| Chỉ số | Giá trị |", "|---|---|",
        f"| Câu bị cài sai đáp án mà bộ kiểm duyệt bắt được | {share(data['caught'], data['planted'])} |",
        f"| Câu nguyên vẹn bị bộ kiểm duyệt loại | {share(data['rejected'], data['intact'])} |",
        "| Vị trí đáp án đúng do AI sinh (A / B / C / D) | " + " / ".join(str(data["positions"][x]) for x in LETTERS) + " |",
        "", "## Câu nguyên vẹn bị loại (người đọc lại: câu sai thật hay bộ kiểm duyệt quá khắt khe?)", "",
    ]
    for r in rows:
        if not r["planted"] and not r["ok"]:
            options = " · ".join(f"{LETTERS[i]}. {o}" for i, o in enumerate(r["options"]))
            lines.append(f"- **{r['question_text']}** {options} — đáp án AI đánh dấu: {LETTERS[r['true_answer']]}. "
                         f"Lý do loại: {r['reason']}")
    lines += ["", "## Câu cài sai đáp án mà bộ kiểm duyệt cho qua", ""]
    for r in rows:
        if r["planted"] and r["ok"]:
            lines.append(f"- **{r['question_text']}** — đáp án đúng {LETTERS[r['true_answer']]}, "
                         f"đã đổi thành {LETTERS[r['correct_answer']]}")
    return "\n".join(lines) + "\n"


async def run(passages, subject: str, per: int, seed: int, subjects: dict[str, str] | None = None) -> list[dict]:
    rng = random.Random(seed)
    limiter = asyncio.Semaphore(3)
    seeds = [rng.randrange(10**9) for _ in passages]

    async def guarded(label, text, s):
        async with limiter:
            return await one_passage(label, text, subject_of(label, subjects or {}, subject), per, random.Random(s))

    parts = await asyncio.gather(*(guarded(label, text, s) for (label, text), s in zip(passages, seeds)))
    return [row for part in parts for row in part]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf_dir")
    parser.add_argument("results_dir")
    parser.add_argument("--passages", type=int, default=6)
    parser.add_argument("--per", type=int, default=8)
    parser.add_argument("--subject", default="Vật lý", help="môn của PDF không khớp --subjects")
    parser.add_argument("--subjects", default="", help='môn theo tên file, ví dụ "newton=Vật lý,bac-hai=Toán"')
    parser.add_argument("--seed", type=int, default=5)
    args = parser.parse_args()
    if not settings.openai_api_key:
        raise SystemExit("OPENAI_API_KEY is not set (backend/.env).")
    passages = pick_passages(Path(args.pdf_dir), args.passages, args.seed)
    if not passages:
        raise SystemExit("Không có PDF nào đủ dài (có lớp chữ chưa?).")
    real_llm, real_vision = llm._http, vision._http
    llm._http = lambda: Recording(real_llm())
    vision._http = lambda: Recording(real_vision())
    started = time.perf_counter()
    subjects = dict(item.split("=", 1) for item in args.subjects.split(",") if "=" in item)
    rows = asyncio.run(run(passages, args.subject, args.per, args.seed, subjects))
    result = {"when": datetime.now().isoformat(timespec="seconds"), "subject": args.subject, "per": args.per,
              "passages": [label for label, _ in passages], "seconds": round(time.perf_counter() - started, 1),
              "cost_usd": cost(CALLS), "rows": rows, "calls": CALLS}
    out = Path(args.results_dir) / f"{datetime.now():%Y%m%d-%H%M}-quiz-verifier"
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "report.md").write_text(report(result), encoding="utf-8")
    print(report(result))
    print(f"-> {out}")


if __name__ == "__main__":
    main()
