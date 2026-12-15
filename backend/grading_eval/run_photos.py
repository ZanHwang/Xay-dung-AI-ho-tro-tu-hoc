"""Grade photographed work exactly as the app does, and compare it with the truth.

One folder = one submission:
- de/ + bai-lam/   : question paper and answers photographed apart;
- lam-tren-de/     : work done on the question paper itself, sent in the
                     app's one "ảnh có cả đề và bài làm" field (combined).
Optional files in the folder:
- ban-dung.json  {"cau": {"1": "dung"|"sai"|"trong"|null, ...}, "khoa": {"8": "D", ...}}
  (null = not counted); the AI's verdict on each question is compared with it.
- ban-chep.txt   exact transcription of the handwriting: the reading of the
  answer pages is compared with it (number error, word omission).
No answer key is given to the app: it works out its own, as a self-learner's
submission. Calls the real OpenAI API (backend/.env) - ask the owner first.
    python -m grading_eval.run_photos <folder> <results dir> [--label x]
"""
import argparse
import asyncio
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from app.ai import vision
from app.config import settings
from app.schemas.exam import PageReading
from app.services.exam_grading import analyze_submission
from app.services.exam_grading import KEY_CACHE
from app.services.exam_uploads import ExamUpload, file_format, render_uploads
from grading_eval import metrics
from grading_eval.run_typed import CALLS, Recording, cost, cost_by_stage

IMAGES = (".jpg", ".jpeg", ".png", ".pdf")


def uploads_of(folder: Path) -> tuple[str, list[ExamUpload]]:
    def files(sub):
        return sorted(p for p in (folder / sub).glob("*") if p.suffix.lower() in IMAGES) if (folder / sub).is_dir() else []

    def upload(role, path):
        data = path.read_bytes()
        return ExamUpload(role, path.name, file_format(data)[1], data)

    on_paper = files("lam-tren-de") or (files(".") if not files("de") and not files("bai-lam") else [])
    if on_paper:
        return "lam-tren-de", [upload("combined", p) for p in on_paper]
    exam, answer = files("de"), files("bai-lam")
    if not exam or not answer:
        raise SystemExit(f"{folder}: cần de/ + bai-lam/ hoặc lam-tren-de/")
    return "rieng", [upload("exam", p) for p in exam] + [upload("answer", p) for p in answer]


class MemoryKeyCache:
    """The shared answer-key cache (C3) kept in memory for one measurement."""

    def __init__(self):
        self.keys = {}

    async def get(self, fingerprints):
        return {f: self.keys[f] for f in fingerprints if f in self.keys}

    async def put(self, keys):
        self.keys.update(keys)


def verdicts(analysis) -> dict[str, dict]:
    """The AI's verdict per question id: dung (full marks), sai, trong (blank)."""
    answers = {a.id: a for a in analysis.answers}
    out = {}
    for grade in analysis.grades:
        answer = answers.get(grade.id)
        blank = answer is not None and answer.status == "blank"
        verdict = "dung" if grade.points >= grade.max_points else ("trong" if blank else "sai")
        out[str(grade.id)] = {"verdict": verdict, "points": float(grade.points), "max": float(grade.max_points),
                              "key": grade.correct_options, "chosen": answer.selected_options if answer else [],
                              "feedback": grade.feedback[:300], "confidence": grade.confidence,
                              "confidence_notes": grade.confidence_notes}
    return out


def compare(truth: dict, got: dict) -> dict:
    """Right/wrong agreement on the counted questions (blank counts as wrong)."""
    rows = []
    for qid, expected in truth.get("cau", {}).items():
        if expected is None:
            continue
        ai = got.get(qid, {}).get("verdict")
        rows.append({"cau": qid, "nguoi_cham": expected, "ai": ai or "không chấm",
                     "khop": ai is not None and (ai == "dung") == (expected == "dung"),
                     "khoa_dung": truth.get("khoa", {}).get(qid), "khoa_ai": got.get(qid, {}).get("key")})
    agree = sum(r["khop"] for r in rows)
    return {"rows": rows, "agree": agree, "n": len(rows)}


def report(result: dict) -> str:
    a = result["analysis"]
    lines = [f"# Chấm ảnh như app — {result['folder']}", "",
             f"Lúc chạy: {result['when']} · kiểu nộp: {result['mode']} · trạng thái: **{a['state']}** · "
             f"{len(result['calls'])} lượt gọi AI · {result['cost_usd']:.4f} USD · {result['seconds']:.0f} giây", "",
             "Model: " + " · ".join(f"{k} {v}" for k, v in (result.get("models") or {}).items()), ""]
    if a.get("reason"):
        lines += [f"Lý do của app: {a['reason']}", ""]
    if result.get("by_stage"):
        total = result["cost_usd"] or 1
        lines += ["## Chi phí theo bước", "",
                  "| Bước | Lượt gọi | Token vào | Token ra (gồm suy luận) | Token suy luận | USD | Tỉ lệ |",
                  "|---|---|---|---|---|---|---|"]
        for name, s in result["by_stage"].items():
            lines.append(f"| {name} | {s['calls']} | {s['in']} | {s['out']} | {s.get('reasoning', 0)} | "
                         f"{s['usd']:.4f} | {s['usd'] / total:.0%} |")
        lines.append("")
    if a.get("total") is not None:
        lines += [f"Điểm app cho: {a['total']} / {a['max_total']}", ""]
    if result.get("comparison"):
        c = result["comparison"]
        lines += [f"## So với người chấm: khớp {c['agree']}/{c['n']} câu", "",
                  "| Câu | Người chấm | AI | Khớp | Đáp án biết được | Đáp án AI lập |", "|---|---|---|---|---|---|"]
        for r in c["rows"]:
            lines.append(f"| {r['cau']} | {r['nguoi_cham']} | {r['ai']} | {'✓' if r['khop'] else '✗'} | "
                         f"{r['khoa_dung'] or '–'} | {', '.join(r['khoa_ai'] or []) or '–'} |")
        lines.append("")
    if result.get("reading"):
        r = result["reading"]
        lines += [f"## Đọc chữ viết tay (so với ban-chep.txt): sai số {r['number_error']}, chữ bị sót {r['word_omission']}", ""]
    if result.get("second_run"):
        s = result["second_run"]
        same = sum(1 for qid, v in s["verdicts"].items() if result["verdicts"].get(qid, {}).get("verdict") == v["verdict"])
        lines += [f"## Lần chấm thứ 2 với bộ nhớ đệm đáp án (C3): {len(s['calls'])} lượt gọi, {s['cost_usd']:.4f} USD, "
                  f"{s['seconds']:.0f} giây; {s['cached_keys']} đáp án trong bộ nhớ; kết luận giống lần 1: {same}/{len(s['verdicts'])} câu", ""]
    lines += [f"Mô hình đọc trang đầu tiên: {result.get('read_model', '?')}", ""]
    lines += ["## AI chấm từng câu", "", "| Câu | Kết luận | Chắc chắn | Đã chọn | Đáp án AI lập | Nhận xét |", "|---|---|---|---|---|---|"]
    for qid, v in sorted(result["verdicts"].items(), key=lambda kv: (len(kv[0]), kv[0])):
        lines.append(f"| {qid} | {v['verdict']} | {v.get('confidence') or '–'} | {', '.join(v['chosen']) or '–'} | "
                     f"{', '.join(v['key']) or '–'} | {v['feedback'].replace('|', '/').replace(chr(10), ' ')[:160]} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("folder")
    parser.add_argument("results_dir")
    parser.add_argument("--label", default="")
    parser.add_argument("--read-model", default=None,
                        help='model that reads each page first (C2), e.g. gpt-4o-mini; "none" = gpt-4o only')
    parser.add_argument("--solve-model", default=None,
                        help="G 6.1: model that solves the paper and checks the key (default EXAM_SOLVE_MODEL / gpt-4o)")
    parser.add_argument("--structure-model", default=None,
                        help="G 6.1: model that turns the page readings into questions (default EXAM_STRUCTURE_MODEL / gpt-4o)")
    parser.add_argument("--sheet-model", default=None,
                        help='plan V: model that reads each photo in one look; "none" = the separate readings as before')
    parser.add_argument("--grade-model", default=None,
                        help="model of every step after the reading (default EXAM_VISION_MODEL)")
    parser.add_argument("--effort", default=None, help="REASONING_EFFORT of gpt-5 and later")
    parser.add_argument("--readings", default=None,
                        help="result.json of an earlier run: grade from its page readings, no photo is read")
    parser.add_argument("--split-pages", action="store_true",
                        help="G 6.3: read a sharp handwritten page as a top and a bottom half")
    parser.add_argument("--twice", action="store_true",
                        help="grade a second time with the answer-key cache filled by the first (C3)")
    args = parser.parse_args()
    if not settings.openai_api_key:
        raise SystemExit("OPENAI_API_KEY is not set (backend/.env).")
    if args.read_model is not None:
        settings.exam_read_model = "" if args.read_model == "none" else args.read_model
    if args.sheet_model is not None:
        settings.exam_sheet_model = "" if args.sheet_model == "none" else args.sheet_model
    if args.grade_model is not None:
        settings.exam_vision_model = args.grade_model
    if args.effort is not None:
        settings.reasoning_effort = args.effort
    readings = None
    if args.readings:
        saved = json.loads(Path(args.readings).read_text(encoding="utf-8"))["analysis"]["pages"]
        readings = [PageReading.model_validate(page) for page in saved]
    if args.split_pages:
        settings.exam_split_pages = True
    if args.solve_model is not None:
        settings.exam_solve_model = args.solve_model
    if args.structure_model is not None:
        settings.exam_structure_model = args.structure_model
    folder = Path(args.folder)
    mode, uploads = uploads_of(folder)
    pages = render_uploads(uploads)
    real_http = vision._http
    vision._http = lambda: Recording(real_http())
    started = time.perf_counter()
    second = {}

    async def grade_all():
        cache = MemoryKeyCache()
        KEY_CACHE.set(cache if args.twice else None)
        first = await analyze_submission(pages, page_readings=readings)
        second["first_calls"] = len(CALLS)
        if args.twice:
            mark, started_again = len(CALLS), time.perf_counter()
            again = await analyze_submission(pages)
            second.update({"seconds": round(time.perf_counter() - started_again, 1), "calls": CALLS[mark:],
                           "cost_usd": cost(CALLS[mark:]), "by_stage": cost_by_stage(CALLS[mark:]),
                           "cached_keys": len(cache.keys), "verdicts": verdicts(again)})
        return first

    try:
        analysis = asyncio.run(grade_all())
    except Exception as exc:  # what a learner would see; keep the calls to find out why
        statuses = [(c.get("stage", "-"), c["status"], c["in"], c["out"]) for c in CALLS]
        raise SystemExit(f"App báo lỗi: {type(exc).__name__}: {getattr(exc, 'detail', exc)}\n"
                         f"{len(CALLS)} lượt gọi, {cost(CALLS):.4f} USD; mã trả về: {statuses}")
    first_calls = CALLS[:second.pop("first_calls", len(CALLS))]
    result = {"when": datetime.now().isoformat(timespec="seconds"), "folder": folder.name, "mode": mode,
              "seconds": round(time.perf_counter() - started, 1), "calls": first_calls, "cost_usd": cost(first_calls),
              "by_stage": cost_by_stage(first_calls),
              "models": {"đọc một lần (V)": f"{settings.exam_sheet_model} + {settings.exam_sheet_check_model}" if settings.exam_sheet_model else "tắt",
                         "đọc trang": settings.exam_read_model or settings.exam_vision_model,
                         "đọc lại / chữ viết tay": settings.exam_vision_model,
                         "lấy đề": settings.exam_structure_model or settings.exam_vision_model,
                         "giải đáp án": settings.exam_solve_model or settings.exam_vision_model,
                         "ghép bài làm": settings.exam_match_model or settings.exam_vision_model,
                         "suy luận (gpt-5/o)": settings.reasoning_effort,
                         "đọc nửa trang (6.3)": "bật" if settings.exam_split_pages else "tắt"}, "analysis": json.loads(analysis.model_dump_json()), "verdicts": verdicts(analysis),
              "read_model": settings.exam_read_model or settings.exam_vision_model}
    if second:
        result["second_run"] = second
    truth_file = folder / "ban-dung.json"
    if truth_file.is_file():
        result["comparison"] = compare(json.loads(truth_file.read_text(encoding="utf-8")), result["verdicts"])
    copy_file = folder / "ban-chep.txt"
    if copy_file.is_file():
        truth = copy_file.read_text(encoding="utf-8")
        read = "\n".join(p.text for p in analysis.pages if p.role == "answer")
        result["reading"] = {"number_error": metrics.number_error_rate(truth, read),
                             "word_omission": metrics.word_omission_rate(truth, read)}
    out = Path(args.results_dir) / f"{datetime.now():%Y%m%d-%H%M}-anh-{args.label or folder.name}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "report.md").write_text(report(result), encoding="utf-8")
    print(report(result))
    print(f"-> {out}")


if __name__ == "__main__":
    main()
