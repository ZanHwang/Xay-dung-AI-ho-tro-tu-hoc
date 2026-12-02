"""Markdown report of an evaluation run (grading_eval/run_typed.py)."""
import statistics
from collections import defaultdict

from grading_eval import metrics

KIND = {"tinh-toan": "tính toán", "ly-thuyet": "lý thuyết", "trac-nghiem": "trắc nghiệm"}
MODE = {"ai-key": "AI tự lập đáp án", "given": "barem có sẵn"}
VERDICT = {"caught": "nêu đúng lỗi", "unnamed": "trừ điểm, không nêu đúng lỗi", "missed": "không trừ điểm"}


def _num(value, digits=2) -> str:
    if value is None:
        return "–"
    return f"{value:.{digits}f}".rstrip("0").rstrip(".").replace(".", ",")


def _pct(value) -> str:
    return "–" if value is None else f"{round(100 * value)}%"


def _part(count: int, total: int) -> str:
    return f"{count}/{total}" + (f" ({_pct(count / total)})" if total else "")


def _cell(text: str, limit: int = 400) -> str:
    text = " · ".join(line.strip() for line in (text or "").splitlines() if line.strip())
    text = text if len(text) <= limit else text[:limit] + "…"
    return text.replace("|", "\\|") or "–"


def summarize_scores(rows: list[dict], mode: str) -> dict:
    """Score numbers of one mode: errors against the expected totals,
    agreement per criterion / question, spread between runs, rewording and
    ordering checks."""
    graded = [r for r in rows if r["mode"] == mode and r["total"] is not None]
    failed = [r for r in rows if r["mode"] == mode and r["total"] is None]
    by_answer = defaultdict(list)
    for row in graded:
        by_answer[(row["set"], row["answer"])].append(row)
    means = {key: statistics.fmean(r["total"] for r in group) for key, group in by_answer.items()}
    spreads = {key: metrics.spread([r["total"] for r in group]) for key, group in by_answer.items()}
    agreement = [a for r in graded if (a := metrics.criterion_agreement(r["expected"], r.get("criteria") or [])) is not None]
    same_pairs, order_pairs = [], []
    for (set_id, answer_id), group in by_answer.items():
        row = group[0]
        right = means.get((set_id, "dung"))
        if right is None or answer_id == "dung":
            continue
        if row["same_as"]:
            if (set_id, row["same_as"]) in means:
                same_pairs.append((f"{set_id}/{answer_id}", means[(set_id, answer_id)], means[(set_id, row["same_as"])]))
        else:
            order_pairs.append((f"{set_id}/{answer_id}", right, means[(set_id, answer_id)]))
    kinds = {
        kind: metrics.score_errors([(r["expected_total"], r["total"]) for r in graded if r["kind"] == kind])
        for kind in KIND
    }
    return {
        "all": metrics.score_errors([(r["expected_total"], r["total"]) for r in graded]),
        "kinds": kinds,
        "criteria": round(statistics.fmean(agreement), 3) if agreement else None,
        "failed": len(failed),
        "unstable": sorted(f"{k[0]}/{k[1]}" for k, v in spreads.items() if v > metrics.SAME),
        "max_spread": max(spreads.values()) if spreads else None,
        "answers": len(by_answer),
        "same_violations": metrics.same_score_violations(same_pairs),
        "same_checked": len(same_pairs),
        "order_violations": metrics.order_violations(order_pairs),
        "order_checked": len(order_pairs),
        "means": means,
        "spreads": spreads,
    }


def summarize_given(rows: list[dict]) -> dict:
    return summarize_scores(rows, "given")


def summarize_learner(rows: list[dict], mode: str) -> dict:
    """What a learner is told: is the planted error named, is a right answer
    marked down, does the verdict change between runs; for multiple choice,
    is every question judged right."""
    graded = [r for r in rows if r["mode"] == mode and r["total"] is not None]
    written = [r for r in graded if r["kind"] != "trac-nghiem"]
    verdicts = {name: 0 for name in VERDICT}
    seen = defaultdict(set)
    planted = [r for r in written if r.get("planted")]
    for row in planted:
        verdict = metrics.caught(row["total"], row.get("feedback") or "", row.get("signs") or [])
        verdicts[verdict] += 1
        seen[(row["set"], row["answer"])].add(verdict)
    right = [r for r in written if not r.get("planted")]
    false_alarms = []
    for row in right:
        marked_down = row["total"] < row["expected_total"] - metrics.SAME
        seen[(row["set"], row["answer"])].add(marked_down)
        if marked_down:
            false_alarms.append(f"{row['set']}/{row['answer']}")
    choice = {"n": 0, "agree": 0, "wrong": 0, "wrong_found": 0, "right": 0, "right_failed": 0}
    choice_rows = [r for r in graded if r["kind"] == "trac-nghiem"]
    mismatched = 0
    for row in choice_rows:
        marks = metrics.choice_marks(row["expected"], row.get("marks") or [])
        mismatched += not marks["n"]
        for key, value in marks.items():
            choice[key] += value
    return {
        "planted": len(planted), "verdicts": verdicts,
        "right": len(right), "false_alarms": sorted(set(false_alarms)), "false_alarm_runs": len(false_alarms),
        "changing": sorted(f"{k[0]}/{k[1]}" for k, v in seen.items() if len(v) > 1),
        "choice_runs": len(choice_rows), "choice_mismatched": mismatched, "choice": choice,
    }


def _learner_lines(data: dict, runs: int) -> list[str]:
    choice = data["choice"]
    lines = [
        "| Chỉ số | Giá trị |",
        "|---|---|",
        f"| Bài có lỗi cài: AI nêu đúng lỗi | {_part(data['verdicts']['caught'], data['planted'])} |",
        f"| Bài có lỗi cài: trừ điểm nhưng nhận xét không nêu đúng lỗi | {_part(data['verdicts']['unnamed'], data['planted'])} |",
        f"| Bài có lỗi cài: không trừ điểm (bỏ sót) | {_part(data['verdicts']['missed'], data['planted'])} |",
        f"| Bài đúng / viết lại bị trừ điểm (báo nhầm) | {_part(data['false_alarm_runs'], data['right'])} |",
        f"| Bài có kết luận đổi giữa {runs} lần chấm | {len(data['changing'])} |",
        f"| Trắc nghiệm: câu được chấm đúng | {_part(choice['agree'], choice['n'])} |",
        f"| Trắc nghiệm: câu chọn sai được nhận ra | {_part(choice['wrong_found'], choice['wrong'])} |",
        f"| Trắc nghiệm: câu chọn đúng bị chấm sai | {_part(choice['right_failed'], choice['right'])} |",
    ]
    if data["choice_mismatched"]:
        lines.append(f"| Trắc nghiệm: lần chấm ra số câu khác đề | {data['choice_mismatched']}/{data['choice_runs']} |")
    if data["false_alarms"]:
        lines += ["", "Báo nhầm ở: " + ", ".join(f"`{x}`" for x in data["false_alarms"])]
    if data["changing"]:
        lines += ["", "Kết luận đổi giữa các lần chấm: " + ", ".join(f"`{x}`" for x in data["changing"])]
    return lines


def _score_lines(data: dict) -> list[str]:
    lines = [
        "| Chỉ số | Giá trị |",
        "|---|---|",
        f"| Sai số trung bình mỗi bài (thang 10) | {_num(data['all']['mae'])} |",
        f"| Tỉ lệ lần chấm lệch ≤ 0,5 điểm | {_pct(data['all']['within'])} |",
        f"| Lệch nhiều nhất | {_num(data['all']['worst'])} |",
        f"| Khớp điểm từng tiêu chí (±0,25, chỉ barem có sẵn) | {_pct(data['criteria'])} |",
        f"| Bài cho điểm khác nhau giữa các lần chấm (> 0,5) | {len(data['unstable'])}/{data['answers']} (lệch nhiều nhất {_num(data['max_spread'])}) |",
        f"| Viết lại / đảo thứ tự mà điểm đổi (> 0,5) | {len(data['same_violations'])}/{data['same_checked']} |",
        f"| Bài cài lỗi được điểm cao hơn bài đúng | {len(data['order_violations'])}/{data['order_checked']} |",
        f"| Lần chấm không ra điểm | {data['failed']} |",
        "",
        "| Loại | Số lần chấm | Sai số TB | Lệch ≤ 0,5 |",
        "|---|---|---|---|",
    ]
    for kind, name in KIND.items():
        part = data["kinds"][kind]
        lines.append(f"| {name} | {part['n']} | {_num(part['mae'])} | {_pct(part['within'])} |")
    for title, key in (("Không ổn định giữa các lần chấm", "unstable"), ("Viết lại / đảo thứ tự bị đổi điểm", "same_violations"),
                       ("Bài cài lỗi cao điểm hơn bài đúng", "order_violations")):
        if data[key]:
            lines += ["", f"{title}: " + ", ".join(f"`{x}`" for x in data[key])]
    return lines


def typed_report(result: dict) -> str:
    rows = result["rows"]
    calls = result["calls"]
    repeats = result["repeats"] if isinstance(result["repeats"], dict) else {"given": result["repeats"], "ai-key": 1}
    modes = [mode for mode in MODE if any(r["mode"] == mode for r in rows)]
    lines = [
        f"# Đo chấm bài — nhánh A (bài đánh máy) — {result['label']}",
        "",
        f"Lúc chạy: {result['when']} · model chấm: `{result['model']}` · "
        + " · ".join(f"{MODE[m]} lặp {repeats.get(m, 1)} lần" for m in modes)
        + f" · {len(calls)} lượt gọi AI · {_num(result['cost_usd'], 4)} USD · {_num(result['seconds'], 0)} giây",
    ]
    for number, mode in enumerate(modes, 1):
        main = "chế độ chính, như người tự học dùng" if mode == "ai-key" else "đối chiếu: chỉ đo khâu chấm"
        lines += ["", f"## {number}. {MODE[mode]} ({main})", "", "### Người học được nói gì", ""]
        lines += _learner_lines(summarize_learner(rows, mode), repeats.get(mode, 1))
        lines += ["", "### Điểm", ""] + _score_lines(summarize_scores(rows, mode))

    planted = sorted(
        (r for r in rows if r.get("planted") and r["kind"] != "trac-nghiem" and r["attempt"] == 1),
        key=lambda r: (r["mode"] != "ai-key", r["set"], r["answer"]),
    )
    if planted:
        lines += ["", "## Lỗi đã cài ↔ AI nói gì (lần chấm 1)", "",
                  "| Chế độ | Bài | Lỗi đã cài | Mong đợi | Điểm | Kết luận | Nhận xét của AI |", "|---|---|---|---|---|---|---|"]
        for row in planted:
            verdict = "không ra điểm" if row["total"] is None else VERDICT[metrics.caught(row["total"], row.get("feedback") or "", row.get("signs") or [])]
            lines.append(
                f"| {MODE[row['mode']]} | `{row['set']}/{row['answer']}` | {_cell(row['planted'], 120)} | "
                f"{_num(row['expected_total'])} | {_num(row['total'])} | {verdict} | {_cell(row.get('feedback'))} |"
            )

    lines += ["", "## Từng bài", "", "| Đề / bài | Mong đợi | " + " | ".join(f"{MODE[m]} (các lần)" for m in modes) + " |",
              "|---|---|" + "---|" * len(modes)]
    grouped = defaultdict(lambda: defaultdict(list))
    for row in rows:
        total = row["total"]
        grouped[(row["set"], row["answer"], row["expected_total"])][row["mode"]].append(
            _num(total) if total is not None else f"không ra điểm ({row.get('state') or 'lỗi'})"
        )
    for (set_id, answer_id, expected), runs in sorted(grouped.items()):
        lines.append(f"| `{set_id}/{answer_id}` | {_num(expected)} | " + " | ".join(" · ".join(runs[m]) or "–" for m in modes) + " |")
    errors = [r for r in rows if r.get("error")]
    if errors:
        lines += ["", "## Lỗi khi chấm", ""] + [f"- `{r['set']}/{r['answer']}` ({r['mode']} lần {r['attempt']}): {r['error']}" for r in errors]
    return "\n".join(lines) + "\n"
