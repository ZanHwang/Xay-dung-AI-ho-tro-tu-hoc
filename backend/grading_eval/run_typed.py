"""Branch A of the grading evaluation: typed answers (no reading step).

For every answer of the set (D:\\WORKSPACE\\do an\\mau-cham-bai\\eval\\typed\\*.json):
- "ai-key" mode (the main one): only the question and the answer are given,
  as a self-learner does (no barem); the pipeline works out the questions and
  makes its own key (analyze_submission on text pages), --repeats times →
  is the planted error named, is a right answer marked down, does the verdict
  stay the same between runs; per-question marks of multiple choice.
- "given" mode (for comparison): graded against the set's own barem, like the
  typed essay page (EssayService._grade_one), --repeats-given times → the
  grading step alone.
Every OpenAI call is counted (model, tokens, seconds) and priced.

Calls the real OpenAI API with the key in backend/.env - ask the owner first.
Writes nothing to the database. Results go OUTSIDE the repo:
    python -m grading_eval.run_typed <set dir> <results dir> [--repeats 3] [--repeats-given 1] [--modes ai-key,given] [--only 01,05]
"""
import argparse
import asyncio
import contextvars
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from app.ai import vision
from app.config import settings
from app.schemas.exam import ObservedChoice, PageReading
from app.services.essay_service import EssayService
from app.ai.stage import AI_STAGE
from app.services.exam_grading import EXAM_OCR_VERSION, analyze_submission
from grading_eval import metrics

# USD per 1M tokens (input, output) - OpenAI price list, 01/12/2026.
# USD per 1M tokens (input, output). gpt-4.1 / gpt-5 rows (G 6.1) were read off
# the pricing pages on 02/12/2026, where sources disagreed - check
# https://developers.openai.com/api/docs/pricing before quoting them in the report.
PRICES = {
    "gpt-4o": (2.50, 10.00), "gpt-4o-mini": (0.15, 0.60), "text-embedding-3-small": (0.02, 0.0),
    "gpt-4.1": (2.00, 8.00), "gpt-4.1-mini": (0.40, 1.60), "gpt-4.1-nano": (0.10, 0.40),
    "gpt-5": (1.25, 10.00), "gpt-5-mini": (0.25, 2.00), "gpt-5-nano": (0.05, 0.40),
}
CALLS: list[dict] = []
# Which grading an OpenAI call belongs to (each grading runs in its own task).
TAG: contextvars.ContextVar[str] = contextvars.ContextVar("eval_tag", default="-")


class Recording:
    """Wraps the shared HTTP client: one record per OpenAI call."""

    def __init__(self, client):
        self.client = client

    async def post(self, url, **kwargs):
        started = time.perf_counter()
        response = await self.client.post(url, **kwargs)
        usage = {}
        try:
            usage = response.json().get("usage") or {}
        except Exception:  # noqa: BLE001 - not JSON: no usage to record
            pass
        CALLS.append({
            "tag": TAG.get(), "stage": AI_STAGE.get(), "model": (kwargs.get("json") or {}).get("model"), "status": response.status_code,
            "in": usage.get("prompt_tokens", 0), "out": usage.get("completion_tokens", 0),
            # G 6.1: gpt-5 / o models think before answering; those tokens are
            # already inside "out" (billed as output) - kept apart to show them
            "reasoning": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0),
            "seconds": round(time.perf_counter() - started, 2),
        })
        return response


def cost_by_stage(calls: list[dict]) -> dict[str, dict]:
    """Calls, tokens and USD of each grading step, most expensive first."""
    stages: dict[str, dict] = {}
    for call in calls:
        row = stages.setdefault(call.get("stage", "-"), {"calls": 0, "in": 0, "out": 0, "reasoning": 0, "usd": 0.0})
        row["calls"] += 1
        row["in"] += call["in"]
        row["out"] += call["out"]
        row["reasoning"] += call.get("reasoning", 0)
        price_in, price_out = PRICES.get(call["model"] or "", (0.0, 0.0))
        row["usd"] += call["in"] * price_in / 1e6 + call["out"] * price_out / 1e6
    for row in stages.values():
        row["usd"] = round(row["usd"], 4)
    return dict(sorted(stages.items(), key=lambda kv: -kv[1]["usd"]))


def cost(calls: list[dict]) -> float:
    total = 0.0
    for call in calls:
        price_in, price_out = PRICES.get(call["model"] or "", (0.0, 0.0))
        total += call["in"] * price_in / 1e6 + call["out"] * price_out / 1e6
    return round(total, 4)


async def grade_given(item: dict, answer: dict) -> dict:
    rubric = [{"criterion": c["tieu_chi"], "max": float(c["diem"])} for c in item["barem"]]
    scores, total, overall, _, correction = await EssayService(None)._grade_one(item["de"], rubric, answer["bai_lam"])
    feedback = "\n".join([overall, *(f"{s['criterion']}: {s['feedback']}" for s in scores)])
    return {"total": total, "criteria": [s["score"] for s in scores],
            "marks": [s["score"] / s["max"] for s in scores], "feedback": feedback, "correction": correction}


def answer_page(answer: dict) -> PageReading:
    """The typed answer as the reading step would give it: multiple-choice
    marks go in choices, like marks read from an answer sheet."""
    choices = [
        ObservedChoice(label=label, selected_options=[letter], letter_only=True)
        for label, letter in (answer.get("chon") or {}).items()
    ]
    return PageReading(role="answer", file="bai.txt", page=1, readable=True, text=answer["bai_lam"],
                       ocr_version=EXAM_OCR_VERSION, choices=choices)


async def grade_ai_key(item: dict, answer: dict) -> dict:
    pages = [
        PageReading(role="exam", file="de.txt", page=1, readable=True, text=item["de"], ocr_version=EXAM_OCR_VERSION),
        answer_page(answer),
    ]
    analysis = await analyze_submission([], page_readings=pages)
    total = None
    if analysis.total is not None and analysis.max_total:
        total = round(metrics.scale10(float(analysis.total), float(analysis.max_total)), 3)
    grades = sorted(analysis.grades, key=lambda g: (len(g.id), g.id))
    feedback = "\n".join(
        line for g in grades
        for line in [f"Câu {g.id}: {g.feedback}", *(f"{c.label}: {c.feedback}" for c in g.criteria)] if line.strip()
    )
    return {"total": total, "state": analysis.state, "reason": analysis.reason[:300],
            "questions": len(analysis.questions),
            "marks": [float(g.points / g.max_points) for g in grades],
            "feedback": feedback, "correction": "\n".join(g.correction for g in grades if g.correction),
            "criteria_labels": [c.label[:120] for g in grades for c in g.criteria]}


async def run(items: list[dict], modes: list[str], repeats: dict[str, int]) -> list[dict]:
    rows = []
    limiter = asyncio.Semaphore(3)

    async def one(item, answer, mode, attempt):
        async with limiter:
            TAG.set(f"{item['id']}/{answer['id']}/{mode}/{attempt}")
            started = time.perf_counter()
            try:
                got = await (grade_given if mode == "given" else grade_ai_key)(item, answer)
                error = None
            except Exception as exc:  # noqa: BLE001 - a failed grading is a result too
                got, error = {"total": None}, f"{type(exc).__name__}: {str(getattr(exc, 'detail', exc))[:200]}"
            rows.append({
                "set": item["id"], "answer": answer["id"], "mode": mode, "attempt": attempt,
                "kind": item["loai"], "expected": answer["diem_mong_doi"], "expected_total": sum(answer["diem_mong_doi"]),
                "same_as": answer.get("giong_diem_voi"), "error": error,
                "planted": answer.get("loi_cai"), "signs": answer.get("dau_hieu") or [],
                "seconds": round(time.perf_counter() - started, 1), **got,
            })

    jobs = [
        one(item, answer, mode, attempt)
        for item in items for answer in item["bai"] for mode in modes
        for attempt in range(1, repeats[mode] + 1)
    ]
    await asyncio.gather(*jobs)
    return rows


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("set_dir")
    parser.add_argument("results_dir")
    parser.add_argument("--repeats", type=int, default=3, help="ai-key gradings of each answer")
    parser.add_argument("--repeats-given", type=int, default=1, help="given-barem gradings of each answer")
    parser.add_argument("--modes", default="ai-key,given")
    parser.add_argument("--only", default="")
    parser.add_argument("--label", default="moc")
    args = parser.parse_args()
    if not settings.openai_api_key:
        raise SystemExit("OPENAI_API_KEY is not set (backend/.env).")
    items = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(args.set_dir).glob("*.json"))]
    if args.only:
        wanted = args.only.split(",")
        items = [item for item in items if any(item["id"].startswith(w) for w in wanted)]
    real_http = vision._http
    vision._http = lambda: Recording(real_http())
    started = time.perf_counter()
    repeats = {"ai-key": args.repeats, "given": args.repeats_given}
    rows = asyncio.run(run(items, args.modes.split(","), repeats))
    out = Path(args.results_dir) / f"{datetime.now():%Y%m%d-%H%M}-{args.label}"
    out.mkdir(parents=True, exist_ok=True)
    result = {
        "when": datetime.now().isoformat(timespec="seconds"), "label": args.label,
        "model": settings.exam_vision_model, "repeats": repeats, "modes": args.modes,
        "seconds": round(time.perf_counter() - started, 1), "cost_usd": cost(CALLS),
        "rows": sorted(rows, key=lambda r: (r["set"], r["answer"], r["mode"], r["attempt"])), "calls": CALLS,
    }
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    from grading_eval.report import typed_report
    (out / "report.md").write_text(typed_report(result), encoding="utf-8")
    print(f"{len(rows)} gradings, {len(CALLS)} AI calls, {result['cost_usd']} USD, {result['seconds']} s -> {out}")


if __name__ == "__main__":
    main()
