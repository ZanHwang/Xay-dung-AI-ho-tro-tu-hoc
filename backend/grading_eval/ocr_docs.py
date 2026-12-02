"""How well the vision model reads a document page (the app's OCR of scanned
PDF pages, app/ai/vision.ocr_page).

The truth needs no typing: pages of PDFs that DO have a text layer are
rendered to images exactly as the app renders a scanned page
(document_processor.render_page_png), read by the model with the app's own
OCR prompt, and the reading is compared with the page's text layer:
- number error rate: share of the page's numbers not read exactly;
- line omission rate: share of the page's lines missing from the reading.
LaTeX in the reading ($, \\frac{a}{b}, \\cdot ...) is turned into plain text
first so a formula is not counted wrong for its notation.

Calls the real OpenAI API (backend/.env) - ask the owner first. Writes
nothing to the database. Results go OUTSIDE the repo:
    python -m grading_eval.ocr_docs <pdf dir> <results dir> [--pages 10] [--models gpt-4o-mini,gpt-4o] [--dpi 150,200]
"""
import argparse
import asyncio
import json
import random
import re
import statistics
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

import pymupdf

from app.ai import vision
from app.ai.document_processor import render_page_png
from app.config import settings
from grading_eval import metrics
from grading_eval.run_typed import CALLS, TAG, Recording, cost

MIN_CHARS = 400   # a page with less text says little
MIN_NUMBERS = 15  # pages rich in numbers / formulas are the point
MIN_LINE = 15     # line omission is counted on prose lines: a PDF text layer cuts formulas into crumbs
REFERENCE_MARKS = ("ISBN", "doi:", "http", "Truy cập", "Bản gốc lưu trữ", "Retrieved")

_LATEX = [
    (re.compile(r"\\[dt]?frac\{([^{}]*)\}\{([^{}]*)\}"), r"\1/\2"),
    (re.compile(r"\\sqrt\{([^{}]*)\}"), r"√\1"),
    (re.compile(r"\^\{([^{}]*)\}"), r"\1"),
    (re.compile(r"_\{([^{}]*)\}"), r"\1"),
    (re.compile(r"\\(cdot|times)"), " · "),
    (re.compile(r"\\(left|right|displaystyle|mathrm|text|operatorname)"), ""),
    (re.compile(r"\\([A-Za-z]+)"), r"\1"),
]


def plain(reading: str) -> str:
    """The model's reading with LaTeX markup removed (a figure line keeps its
    words: numbers it reads off a chart are not lost)."""
    lines = []
    for line in reading.splitlines():
        line = line.replace(vision.FIGURE_LINE, "")
        for pattern, repl in _LATEX:
            line = pattern.sub(repl, line)
        lines.append(line.replace("$", "").replace("{", "").replace("}", "").replace("^", "").replace("~", " "))
    return "\n".join(lines)


def is_reference_page(text: str) -> bool:
    """A bibliography / links page: its numbers are years and page counts."""
    return sum(text.count(mark) for mark in REFERENCE_MARKS) >= 3


_CITATION = re.compile(r"\[\d+\]")


def normal(text: str) -> str:
    """NFKC (math italic letters of a PDF text layer, 𝑥 𝑎, become x a) and
    no citation markers "[12]" (they are not content to read)."""
    return _CITATION.sub("", unicodedata.normalize("NFKC", text))


def prose(text: str) -> str:
    """The text layer's lines of at least MIN_LINE characters: running text
    and whole formulas, not the crumbs of a chart's axis labels or of a
    fraction cut over several lines (a reader cannot be asked to copy those)."""
    return "\n".join(line for line in text.splitlines() if len(line.strip()) >= MIN_LINE)


OLD_CAP = 4000  # the first run kept only this many characters of a reading


def score(truth: str, reading: str | None, capped: bool = False) -> dict:
    """number error and word omission of one reading against the page's
    prose. A reading cut when it was stored cannot be scored (None)."""
    target = prose(normal(truth))
    if not reading or (capped and len(reading) >= OLD_CAP):
        return {"number_error": None, "word_omission": None, "numbers": len(metrics.numbers(target))}
    read = normal(plain(reading))
    return {"number_error": metrics.number_error_rate(target, read),
            "word_omission": metrics.word_omission_rate(target, read),
            "numbers": len(metrics.numbers(target))}


def pick_pages(folder: Path, count: int, seed: int) -> list[tuple[Path, int, str]]:
    """(pdf, page number from 1, text layer) of `count` number-rich pages,
    spread over the PDFs."""
    per_file = []
    for pdf in sorted(folder.glob("*.pdf")):
        with pymupdf.open(pdf) as doc:
            pages = [(pdf, i + 1, page.get_text()) for i, page in enumerate(doc)]
        per_file.append([(pdf, n, normal(t)) for pdf, n, t in pages
                         if len(t.strip()) >= MIN_CHARS and len(metrics.numbers(normal(t))) >= MIN_NUMBERS
                         and not is_reference_page(t)])
    per_file = [group for group in per_file if group]
    rng = random.Random(seed)
    chosen = []
    for i in range(count):
        candidates = [p for p in per_file[i % len(per_file)] if p not in chosen] if per_file else []
        if not candidates:
            candidates = [p for group in per_file for p in group if p not in chosen]
        if not candidates:
            break
        chosen.append(rng.choice(candidates))
    return chosen


async def read_page(pdf: Path, page: int, model: str, dpi: int) -> tuple[str | None, float]:
    png = render_page_png(pdf.read_bytes(), page, dpi)
    started = time.perf_counter()
    text = await vision._call(vision.OCR_PROMPT, png, max_tokens=vision.OCR_TOKENS, raise_account_errors=True, model=model)
    return text, time.perf_counter() - started


async def run(pages, models: list[str], dpis: list[int]) -> list[dict]:
    limiter = asyncio.Semaphore(3)
    rows = []

    async def one(pdf, number, truth, model, dpi):
        async with limiter:
            TAG.set(f"{pdf.name}/{number}/{model}/{dpi}")
            try:
                text, seconds = await read_page(pdf, number, model, dpi)
                error = None if text else "không đọc được"
            except Exception as exc:  # noqa: BLE001 - a failed reading is a result too
                text, seconds, error = None, 0.0, f"{type(exc).__name__}: {str(exc)[:160]}"
            rows.append({"pdf": pdf.name, "page": number, "model": model, "dpi": dpi, "error": error,
                         "seconds": round(seconds, 1), **score(truth, text), "reading": text or ""})

    await asyncio.gather(*(one(pdf, n, t, m, d) for pdf, n, t in pages for m in models for d in dpis))
    return sorted(rows, key=lambda r: (r["model"], r["dpi"], r["pdf"], r["page"]))


def _pct(value) -> str:
    return "–" if value is None else f"{round(100 * value, 1)}%".replace(".", ",")


def report(result: dict) -> str:
    rows, calls = result["rows"], result["calls"]
    lines = [
        "# Đo đọc ảnh trang tài liệu (OCR)", "",
        f"Lúc chạy: {result['when']} · {len({(r['pdf'], r['page']) for r in rows})} trang · {len(calls)} lượt gọi AI · "
        f"{result['cost_usd']:.4f} USD · {result['seconds']:.0f} giây".replace(".", ",", 1), "",
        "Bản đúng = lớp chữ của chính trang PDF (bỏ trang tham khảo), chỉ các dòng ≥ "
        f"{MIN_LINE} ký tự (bỏ nhãn trục biểu đồ, mảnh phân số vụn); ảnh trang chụp như app chụp trang scan; prompt đọc trang "
        "của app. \"Chữ bị sót\" so theo chuỗi từ, không phụ thuộc chỗ xuống dòng.", "",
        "| Mô hình | DPI | Tỉ lệ sai số (TB) | Tỉ lệ chữ bị sót (TB) | Trang tệ nhất (sai số) | Giây / trang | USD / trang | Không tính được |",
        "|---|---|---|---|---|---|---|---|",
    ]
    groups = {}
    for row in rows:
        groups.setdefault((row["model"], row["dpi"]), []).append(row)
    for (model, dpi), group in sorted(groups.items()):
        ok = [r for r in group if r["number_error"] is not None]
        tagged = [c for c in calls if c["tag"].endswith(f"/{model}/{dpi}")]
        lines.append(
            f"| `{model}` | {dpi} | {_pct(statistics.fmean(r['number_error'] for r in ok) if ok else None)} | "
            f"{_pct(statistics.fmean(r['word_omission'] for r in ok) if ok else None)} | "
            f"{_pct(max((r['number_error'] for r in ok), default=None))} | "
            f"{statistics.fmean(r['seconds'] for r in ok):.1f} | {cost(tagged) / max(len(group), 1):.4f} | {len(group) - len(ok)} |"
            if ok else f"| `{model}` | {dpi} | – | – | – | – | – | {len(group)} |"
        )
    lines += ["", "## Từng trang", "", "| Trang | Số con số | Mô hình | DPI | Sai số | Chữ bị sót |", "|---|---|---|---|---|---|"]
    for row in rows:
        note = f" ({row['error']})" if row["error"] else (" (bản đọc bị cắt khi lưu - không tính)" if row["number_error"] is None else "")
        lines.append(f"| {row['pdf']} tr.{row['page']} | {row['numbers']} | `{row['model']}` | {row['dpi']} | "
                     f"{_pct(row['number_error'])} | {_pct(row['word_omission'])}{note} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf_dir", nargs="?")
    parser.add_argument("results_dir", nargs="?")
    parser.add_argument("--pages", type=int, default=10)
    parser.add_argument("--models", default="gpt-4o-mini,gpt-4o")
    parser.add_argument("--dpi", default="150,200")
    parser.add_argument("--seed", type=int, default=3)
    parser.add_argument("--rescore", help="result.json of an earlier run: score it again, no AI call")
    args = parser.parse_args()
    if args.rescore:
        path = Path(args.rescore)
        result = json.loads(path.read_text(encoding="utf-8"))
        capped = not result.get("full_readings")
        for row in result["rows"]:
            row.pop("line_omission", None)
            row.update(score(result["truth"][f"{row['pdf']}/{row['page']}"], row["reading"], capped))
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        (path.parent / "report.md").write_text(report(result), encoding="utf-8")
        print(report(result))
        return
    if not (args.pdf_dir and args.results_dir):
        parser.error("cần pdf_dir và results_dir (hoặc --rescore)")
    if not settings.openai_api_key:
        raise SystemExit("OPENAI_API_KEY is not set (backend/.env).")
    pages = pick_pages(Path(args.pdf_dir), args.pages, args.seed)
    if not pages:
        raise SystemExit("Không có trang nào đủ chữ và số (PDF có lớp chữ chưa?).")
    real_http = vision._http
    vision._http = lambda: Recording(real_http())
    started = time.perf_counter()
    rows = asyncio.run(run(pages, args.models.split(","), [int(d) for d in args.dpi.split(",")]))
    result = {"when": datetime.now().isoformat(timespec="seconds"), "seconds": round(time.perf_counter() - started, 1),
              "cost_usd": cost(CALLS), "rows": rows, "calls": CALLS, "full_readings": True,
              "truth": {f"{p.name}/{n}": t for p, n, t in pages}}
    out = Path(args.results_dir) / f"{datetime.now():%Y%m%d-%H%M}-ocr"
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "report.md").write_text(report(result), encoding="utf-8")
    print(report(result))
    print(f"-> {out}")


if __name__ == "__main__":
    main()
