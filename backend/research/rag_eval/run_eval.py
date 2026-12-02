"""Step 2: compare the search methods on the reviewed question set.

    python -m rag_eval.run_eval

Reads rag_eval/data/docs/*.pdf and the rows of rag_eval/data/questions.csv
with giu = 1. For every way of chunking × embedding size × search method,
each question is searched among the chunks of ALL documents (as the app's
chat does); a retrieved chunk is right when it is from the question's
document and covers the question's page.
Writes rag_eval/results/ket-qua.md, ket-qua.csv, chi-tiet.csv.
Cost: embeddings only, about 0.1 USD the first time, then from the cache.
"""
import argparse
import csv
import statistics

import numpy as np

from common.env import RESEARCH_DIR
from rag_eval.chunking import (
    chunk_chars, chunk_like_app, chunk_sentences, page_sentences, pages_of, strip_repeated_lines,
)
from rag_eval.metrics import hit_at_k, reciprocal_rank
from rag_eval.openai_client import cost_report, embed, shorten
from rag_eval.pdf_text import document_text, pdf_pages
from rag_eval.rerank import rerank_ids
from rag_eval.retrieval import BM25, rrf_merge, tokenize, tokenize_content, top_k, vector_scores

DATA = RESEARCH_DIR / "rag_eval" / "data"
RESULTS = RESEARCH_DIR / "rag_eval" / "results"
CHUNKERS = {
    "ký tự 500/100 (app hiện tại)": lambda text: chunk_chars(text, 500, 100),
    "ký tự 1000/200": lambda text: chunk_chars(text, 1000, 200),
    "câu ~1000": lambda text: chunk_sentences(page_sentences(text), 1000, 1),
}
# G 1.1 / 1.4 / 1.6: the same document text with running headers / footers
# removed ("bỏ dòng lặp"), the app's sentence chunker, and the document name
# in front of each chunk for its embedding only ("+ tên tài liệu").
CLEAN_CHUNKERS = {
    "ký tự 500/100 + bỏ dòng lặp": (lambda text: chunk_chars(text, 500, 100), False),
    "câu ~500 (app) + bỏ dòng lặp": (lambda text: chunk_like_app(text, 500), False),
    "câu ~1000 (app) + bỏ dòng lặp": (lambda text: chunk_like_app(text, 1000), False),
    "câu ~1000 (app) + bỏ dòng lặp + tên tài liệu": (lambda text: chunk_like_app(text, 1000), True),
}
DIMS = (768, 1536)
POOL = 50  # candidates of each method that the hybrid merges
KS = (1, 3, 5, 8)


def load_questions() -> list[dict]:
    with (DATA / "questions.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = [r for r in csv.DictReader(f) if str(r.get("giu", "")).strip().lower() in ("1", "x", "co", "có")]
    if not rows:
        raise SystemExit("questions.csv chưa có câu nào giu = 1. Duyệt bộ câu hỏi trước.")
    for row in rows:
        row["trang"] = int(row["trang"])
        row["viet_lai"] = str(row.get("viet_lai", "")).strip() in ("1", "x")
    return rows


def evaluate(rankings: list[list[int]], chunk_docs: list[str], chunk_pages: list[set[int]], questions: list[dict]) -> list[dict]:
    out = []
    for question, ranking in zip(questions, rankings):
        pages = [chunk_pages[i] if chunk_docs[i] == question["tai_lieu"] else set() for i in ranking]
        row = {f"hit@{k}": hit_at_k(pages, question["trang"], k) for k in KS}
        row["rr"] = reciprocal_rank(pages, question["trang"])
        out.append(row)
    return out


def summary(rows: list[dict]) -> dict:
    data = {f"hit@{k}": statistics.fmean(r[f"hit@{k}"] for r in rows) for k in KS}
    data["MRR"] = statistics.fmean(r["rr"] for r in rows)
    return data


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--k", type=int, default=8, help="số đoạn lấy về (app: 8)")
    parser.add_argument("--rerank-dim", type=int, default=0,
                        help="thêm 'lai + rerank' (gpt-4o-mini xếp lại 12 ứng viên) ở số chiều này; 0 = không (tốn ~0,0003 USD/câu/cách chia)")
    args = parser.parse_args()
    questions = load_questions()
    docs = sorted((DATA / "docs").glob("*.pdf"))
    pages = {doc.name: pdf_pages(doc) for doc in docs}
    texts = {name: document_text(p) for name, p in pages.items()}
    clean_texts = {name: document_text(strip_repeated_lines(p)) for name, p in pages.items()}
    print(f"{len(questions)} câu hỏi, {len(docs)} tài liệu")
    question_vectors = embed([q["cau_hoi"] for q in questions])
    table, detail = [], []
    variants = [(name, chunker, texts, False) for name, chunker in CHUNKERS.items()]
    variants += [(name, chunker, clean_texts, title) for name, (chunker, title) in CLEAN_CHUNKERS.items()]
    for chunker_name, chunker, source, with_title in variants:
        chunks, chunk_docs = [], []
        for name, text in source.items():
            for chunk in chunker(text):
                chunks.append(chunk)
                chunk_docs.append(name)
        chunk_pages = [pages_of(c) for c in chunks]
        print(f"- {chunker_name}: {len(chunks)} đoạn")
        bm25 = BM25().fit([tokenize(c) for c in chunks])
        bm25_rankings = [top_k(bm25.scores(tokenize(q["cau_hoi"])), POOL) for q in questions]
        full = embed([f"{doc}\n{c}" for doc, c in zip(chunk_docs, chunks)] if with_title else chunks)
        common = BM25().fit([tokenize_content(c) for c in chunks])
        common_rankings = [top_k(common.scores(tokenize_content(q["cau_hoi"])), POOL) for q in questions]
        runs = {("BM25", "-"): bm25_rankings, ("BM25 bỏ từ phổ biến", "-"): common_rankings}
        for dim in DIMS:
            matrix = shorten(full, dim)
            queries = shorten(question_vectors, dim)
            vector_rankings = [top_k(vector_scores(queries[i], matrix), POOL) for i in range(len(questions))]
            runs[("vector", dim)] = vector_rankings
            runs[("lai (RRF)", dim)] = [rrf_merge([v, b], limit=POOL) for v, b in zip(vector_rankings, bm25_rankings)]
            runs[("lai bỏ từ phổ biến", dim)] = [rrf_merge([v, b], limit=POOL) for v, b in zip(vector_rankings, common_rankings)]
            if dim == args.rerank_dim:
                runs[("lai + rerank", dim)] = [
                    rerank_ids(q["cau_hoi"], hybrid[:12], chunks) + hybrid[12:]
                    for q, hybrid in zip(questions, runs[("lai bỏ từ phổ biến", dim)])
                ]
        for (method, dim), rankings in runs.items():
            rows = evaluate([r[:args.k] for r in rankings], chunk_docs, chunk_pages, questions)
            for subset, picked in (("tất cả", rows), ("chỉ câu viết lại", [r for r, q in zip(rows, questions) if q["viet_lai"]])):
                if picked:
                    table.append({"chia đoạn": chunker_name, "cách tìm": method, "số chiều": dim,
                                  "nhóm câu": subset, "n": len(picked), **summary(picked)})
            for question, row in zip(questions, rows):
                detail.append({"id": question["id"], "chia đoạn": chunker_name, "cách tìm": method, "số chiều": dim, **row})
    RESULTS.mkdir(parents=True, exist_ok=True)
    columns = list(table[0].keys())
    with (RESULTS / "ket-qua.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(table)
    with (RESULTS / "chi-tiet.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(detail[0].keys()))
        writer.writeheader()
        writer.writerows(detail)
    lines = [f"# Kết quả đánh giá tìm kiếm (k = {args.k})", "",
             f"{len(questions)} câu hỏi ({sum(q['viet_lai'] for q in questions)} câu viết lại), {len(docs)} tài liệu.", "",
             "| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    for row in table:
        lines.append("| " + " | ".join(f"{v:.3f}" if isinstance(v, float) else str(v) for v in row.values()) + " |")
    lines += ["", cost_report()]
    (RESULTS / "ket-qua.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
