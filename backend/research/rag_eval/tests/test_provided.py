"""Tests of the parts written for you (they pass from the start)."""
import csv

import numpy as np
import pymupdf

from rag_eval import run_eval
from rag_eval.chunking import chunk_chars, page_sentences, pages_of
from rag_eval.openai_client import shorten
from rag_eval.pdf_text import document_text, pdf_pages
from rag_eval.retrieval import top_k, vector_scores


def test_chunk_chars_like_the_app():
    text = "[Trang 1]\n" + "a" * 600 + "\n[Trang 2]\n" + "b" * 300
    chunks = chunk_chars(text, 500, 100)
    assert chunks[0].startswith("[Trang 1]")
    assert chunks[1].startswith("[Trang 1]\n")  # starts mid page 1 -> gets its marker
    assert 2 in pages_of(chunks[-1])


def test_page_sentences():
    text = "[Trang 2]\nQuang hợp tạo chất hữu cơ. Nó\ncần ánh sáng!\n\nTiêu đề\n[Trang 3]\nHô hấp: giải phóng năng lượng."
    assert page_sentences(text) == [
        (2, "Quang hợp tạo chất hữu cơ."), (2, "Nó cần ánh sáng!"), (2, "Tiêu đề"),
        (3, "Hô hấp:"), (3, "giải phóng năng lượng."),
    ]


def test_vector_helpers():
    matrix = np.array([[1.0, 0.0], [0.0, 2.0], [1.0, 1.0]])
    scores = vector_scores(np.array([0.0, 1.0]), matrix)
    assert top_k(scores, 2) == [1, 2]
    short = shorten(np.array([[3.0, 4.0, 9.0]]), 2)
    assert np.allclose(short, [[0.6, 0.8]])


def _pdf(path, pages):
    doc = pymupdf.open()
    for text in pages:
        doc.new_page().insert_text((72, 72), text, fontsize=11)
    doc.save(path)


def test_pdf_text(tmp_path):
    _pdf(tmp_path / "a.pdf", ["Trang mot co noi dung du dai de doc " * 3, "x"])
    pages = pdf_pages(tmp_path / "a.pdf")
    assert [n for n, _ in pages] == [1]  # page 2 has too little text
    assert document_text(pages).startswith("[Trang 1]\n")


def test_run_eval_end_to_end_without_openai(tmp_path, monkeypatch, capsys):
    docs = tmp_path / "docs"
    docs.mkdir()
    _pdf(docs / "sinh.pdf", ["Quang hop tao ra chat huu co va giai phong khi oxi. " * 3,
                             "Ho hap te bao phan giai glucozo tao nang luong ATP. " * 3])
    with (tmp_path / "questions.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["id", "tai_lieu", "trang", "cau_hoi", "giu", "viet_lai"])
        writer.writeheader()
        writer.writerow({"id": 1, "tai_lieu": "sinh.pdf", "trang": 2, "cau_hoi": "Ho hap te bao tao ra gi?", "giu": "1", "viet_lai": ""})
        writer.writerow({"id": 2, "tai_lieu": "sinh.pdf", "trang": 1, "cau_hoi": "Quang hop giai phong khi gi?", "giu": "1", "viet_lai": "1"})
        writer.writerow({"id": 3, "tai_lieu": "sinh.pdf", "trang": 1, "cau_hoi": "bo", "giu": "0", "viet_lai": ""})

    def fake_embed(texts):
        # bag of letters: similar texts -> similar vectors, no API call
        out = np.zeros((len(texts), 1536), dtype=np.float32)
        for i, text in enumerate(texts):
            for ch in text.lower():
                out[i, ord(ch) % 1536] += 1
        return out

    monkeypatch.setattr(run_eval, "DATA", tmp_path)
    monkeypatch.setattr(run_eval, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(run_eval, "embed", fake_embed)
    monkeypatch.setattr("sys.argv", ["run_eval"])
    run_eval.main()
    report = (tmp_path / "results" / "ket-qua.md").read_text(encoding="utf-8")
    assert "BM25" in report and "lai (RRF)" in report and "câu ~1000" in report
    assert "chỉ câu viết lại" in report
    with (tmp_path / "results" / "ket-qua.csv").open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    bm25 = [r for r in rows if r["cách tìm"] == "BM25" and r["nhóm câu"] == "tất cả"]
    # one row per way of chunking (the G variants included)
    assert len(bm25) == len(run_eval.CHUNKERS) + len(run_eval.CLEAN_CHUNKERS) and all(r["n"] == "2" for r in bm25)
    assert "câu ~1000 (app) + bỏ dòng lặp + tên tài liệu" in report
    assert float(bm25[0]["hit@8"]) == 1.0  # two pages only: every page is found within 8
