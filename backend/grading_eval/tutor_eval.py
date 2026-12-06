"""Quality and speed of the AI tutor (report 4.4 and 4.9), through the real app.

    venv\\Scripts\\python -m grading_eval.tutor_eval <base-url> <subject-id> <questions.csv> <results-dir> [--n 30]

The account comes from the environment (TUHOC_EMAIL, TUHOC_PASSWORD) - use a
test account: each question opens a new conversation in it. The documents of
questions.csv (research/rag_eval/data/questions.csv: tai_lieu, trang,
doan_van, cau_hoi, dap_an, giu) must be uploaded to that subject first.

For every kept question (giu = 1): ask it in document mode, time the answer,
and record the cited pages. gpt-4o-mini (OPENAI_API_KEY of backend/.env)
then judges the answer against the passage the question was written from:
dung / mot_phan / sai. Writes report.md (accuracy, citation of the right
page, seconds: mean / median / slowest) and result.json. Cost: the app's
answers (on the server) + ~0.0005 USD a judgement here.
"""
import argparse
import csv
import json
import os
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx

from app.config import settings

JUDGE = """Chấm câu trả lời của gia sư AI cho một câu hỏi, dựa trên đoạn tài liệu gốc và đáp án ngắn.
dung: trả lời đúng ý chính của đáp án, không có thông tin sai; mot_phan: đúng một phần hoặc thiếu ý chính;
sai: sai, lạc đề hoặc nói không tìm thấy. Trả JSON {"ket_luan": "dung|mot_phan|sai", "ly_do": "một câu"}.
Đoạn tài liệu: %s
Câu hỏi: %s
Đáp án ngắn: %s
Câu trả lời của gia sư AI: %s"""


def load(path: Path, n: int) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = [r for r in csv.DictReader(f) if str(r.get("giu", "")).strip().lower() in ("1", "x", "co", "có")]
    return rows[:n]


def judge(passage: str, question: str, expected: str, answer: str) -> dict:
    response = httpx.post(
        "https://api.openai.com/v1/chat/completions", timeout=60,
        headers={"Authorization": f"Bearer {settings.openai_api_key}"},
        json={"model": "gpt-4o-mini", "temperature": 0, "response_format": {"type": "json_object"},
              "messages": [{"role": "user", "content": JUDGE % (passage[:2500], question, expected, answer[:4000])}]},
    )
    response.raise_for_status()
    data = response.json()
    verdict = json.loads(data["choices"][0]["message"]["content"])
    usage = data.get("usage", {})
    verdict["usd"] = usage.get("prompt_tokens", 0) * 0.15e-6 + usage.get("completion_tokens", 0) * 0.6e-6
    return verdict


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("base_url")
    parser.add_argument("subject_id")
    parser.add_argument("questions", type=Path)
    parser.add_argument("results_dir", type=Path)
    parser.add_argument("--n", type=int, default=30)
    args = parser.parse_args()
    email, password = os.environ.get("TUHOC_EMAIL"), os.environ.get("TUHOC_PASSWORD")
    if not email or not password or not settings.openai_api_key:
        raise SystemExit("Cần TUHOC_EMAIL, TUHOC_PASSWORD (tài khoản thử) và OPENAI_API_KEY (backend/.env).")
    api = args.base_url.rstrip("/") + "/api"
    with httpx.Client(timeout=180) as client:
        token = client.post(f"{api}/auth/login", data={"username": email, "password": password}).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        rows = []
        for question in load(args.questions, args.n):
            # A dropped connection is retried once after a pause, then counted
            # as a server error - one hiccup must not end the whole run.
            response, attempts = None, 0
            while response is None and attempts < 2:
                attempts += 1
                started = time.perf_counter()
                try:
                    response = client.post(f"{api}/conversations/chat", headers=headers, json={
                        "content": question["cau_hoi"], "mode": "rag", "subject_id": args.subject_id})
                except httpx.TransportError as exc:
                    print(f"{question['id']}: lỗi kết nối lần {attempts} ({type(exc).__name__})", flush=True)
                    time.sleep(15)
            seconds = round(time.perf_counter() - started, 2)
            if response is None or response.status_code != 200:
                rows.append({"id": question["id"], "error": response.status_code if response else "ngat-ket-noi",
                             "seconds": seconds, "lan_thu": attempts})
                continue
            body = response.json()
            answer = body["message"]["content"]
            cited = {(s.get("document_name"), str(s.get("page"))) for s in body.get("sources") or []}
            right_page = (question["tai_lieu"], str(question["trang"])) in cited
            verdict = judge(question["doan_van"], question["cau_hoi"], question["dap_an"], answer)
            rows.append({"id": question["id"], "seconds": seconds, "ket_luan": verdict.get("ket_luan"),
                         "ly_do": verdict.get("ly_do", ""), "trich_dung_trang": right_page,
                         "cau_hoi": question["cau_hoi"], "tra_loi": answer, "judge_usd": verdict["usd"]})
            print(f"{question['id']}: {verdict.get('ket_luan')} · trang {'đúng' if right_page else 'sai'} · {seconds} s", flush=True)
    done = [r for r in rows if "error" not in r]
    times = [r["seconds"] for r in rows]
    count = {k: sum(r["ket_luan"] == k for r in done) for k in ("dung", "mot_phan", "sai")}
    lines = [f"# Gia sư AI — {len(rows)} câu ({datetime.now():%d/%m/%Y %H:%M})", "",
             f"- Đúng: {count['dung']}/{len(done)}, đúng một phần: {count['mot_phan']}, sai: {count['sai']}",
             f"- Trích đúng trang của đoạn gốc: {sum(r['trich_dung_trang'] for r in done)}/{len(done)}",
             f"- Thời gian trả lời (giây): trung bình {statistics.fmean(times):.1f}, trung vị {statistics.median(times):.1f}, "
             f"chậm nhất {max(times):.1f}" if times else "- Không có câu nào",
             f"- Lỗi máy chủ: {len(rows) - len(done)}",
             f"- Chi phí chấm (gpt-4o-mini): {sum(r['judge_usd'] for r in done):.4f} USD", "",
             "**Hoàng kiểm lại tay 10 câu** (cột Kiểm tay) để biết AI chấm có tin được không.", "",
             "| id | Kết luận AI chấm | Trích đúng trang | Giây | Lý do | Kiểm tay |", "|---|---|---|---|---|---|"]
    lines += [f"| {r['id']} | {r['ket_luan']} | {'✓' if r['trich_dung_trang'] else '✗'} | {r['seconds']} | "
              f"{r['ly_do'].replace('|', '/')} |  |" for r in done]
    out = args.results_dir / f"{datetime.now():%Y%m%d-%H%M}-gia-su-ai"
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[:8]))
    print(f"-> {out}")


if __name__ == "__main__":
    main()
