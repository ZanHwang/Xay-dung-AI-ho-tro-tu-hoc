"""Test nghiệm thu phần ĐỨC VIẾT. Chạy: python -m pytest rag_eval/tests/test_duc.py
Đạt hết (không còn FAILED) = làm đúng. KHÔNG sửa file này."""
import math

import numpy as np
import pytest

from rag_eval.chunking import chunk_sentences, pages_of
from rag_eval.metrics import hit_at_k, reciprocal_rank
from rag_eval.retrieval import BM25, rrf_merge, tokenize


# ---- tokenize ---------------------------------------------------------------

def test_tokenize_example():
    assert tokenize("[Trang 4] Định luật II Newton: F = m.a") == ["định", "luật", "ii", "newton", "f", "m", "a"]


def test_tokenize_keeps_numbers_and_unicode_forms_alike():
    decomposed = "Hoà tan 25,5 gam"  # "Hoà" written with a combining accent
    assert tokenize(decomposed) == tokenize("Hoà tan 25,5 gam") == ["hoà", "tan", "25", "5", "gam"]


def test_tokenize_empty():
    assert tokenize("  ...  [Trang 12]  ") == []


# ---- BM25 -------------------------------------------------------------------

DOCS = [["quang", "hợp", "tạo", "chất", "hữu", "cơ"], ["hô", "hấp", "tế", "bào"], ["quang", "hợp", "quang", "hợp", "lá"]]


def test_bm25_idf_and_length():
    bm25 = BM25().fit(DOCS)
    assert bm25.n == 3
    assert bm25.avgdl == pytest.approx(5.0)
    assert bm25.idf["quang"] == pytest.approx(math.log((3 - 2 + 0.5) / (2 + 0.5) + 1))
    assert bm25.idf["tế"] == pytest.approx(math.log((3 - 1 + 0.5) / (1 + 0.5) + 1))


def test_bm25_scores_by_hand():
    bm25 = BM25(k1=1.5, b=0.75).fit(DOCS)
    scores = bm25.scores(["quang", "hợp", "quang"])  # repeated query term counts once
    idf = math.log((3 - 2 + 0.5) / (2 + 0.5) + 1)

    def term(tf, length):
        return idf * tf * 2.5 / (tf + 1.5 * (1 - 0.75 + 0.75 * length / 5.0))

    assert isinstance(scores, np.ndarray) and scores.shape == (3,)
    assert scores[0] == pytest.approx(2 * term(1, 6))
    assert scores[1] == pytest.approx(0.0)
    assert scores[2] == pytest.approx(2 * term(2, 5))
    assert scores[2] > scores[0]


def test_bm25_unknown_and_empty_query():
    bm25 = BM25().fit(DOCS)
    assert list(bm25.scores(["không", "có"])) == [0.0, 0.0, 0.0]
    assert list(bm25.scores([])) == [0.0, 0.0, 0.0]


# ---- RRF --------------------------------------------------------------------

def test_rrf_example():
    assert rrf_merge([[3, 1], [1, 2]], k=60) == [1, 3, 2]


def test_rrf_ties_and_limit():
    # 5 and 7 each appear once at rank 1 -> same total -> smaller id first
    assert rrf_merge([[7], [5]], k=60) == [5, 7]
    # 1 and 4: 1/61 + 1/64 each (tie -> 1 first); 2 and 3: 1/62 + 1/63, a little less
    assert rrf_merge([[1, 2, 3, 4], [4, 3, 2, 1]], k=60, limit=3) == [1, 4, 2]


def test_rrf_value():
    # doc 9: rank 2 in the first ranking only; doc 8: rank 1 and rank 3
    merged = rrf_merge([[8, 9], [0, 1, 8]], k=10, limit=10)
    assert merged[0] == 8  # 1/11 + 1/13 > 1/11 (doc 0) > 1/12 (doc 9)
    assert merged.index(0) < merged.index(9)


# ---- metrics ----------------------------------------------------------------

def test_hit_at_k():
    pages = [{2}, {5, 6}]
    assert hit_at_k(pages, 6, 1) == 0.0
    assert hit_at_k(pages, 6, 2) == 1.0
    assert hit_at_k(pages, 6, 8) == 1.0
    assert hit_at_k([], 6, 3) == 0.0


def test_reciprocal_rank():
    assert reciprocal_rank([{2}, {5, 6}, {6}], 6) == 0.5
    assert reciprocal_rank([{6}], 6) == 1.0
    assert reciprocal_rank([{1}, set()], 6) == 0.0


# ---- chunk_sentences ----------------------------------------------------------

def test_chunk_sentences_example_page_change():
    chunks = chunk_sentences([(3, "A."), (3, "B."), (4, "C.")], target=100, overlap=0)
    assert chunks == ["[Trang 3]\nA. B. [Trang 4] C."]
    assert pages_of(chunks[0]) == {3, 4}


def test_chunk_sentences_target_and_overlap():
    items = [(1, "a" * 40), (1, "b" * 40), (1, "c" * 40), (2, "d" * 40)]
    # 40 + 1 + 40 = 81 <= 90; adding a third would be 122 > 90
    chunks = chunk_sentences(items, target=90, overlap=1)
    assert chunks == [
        "[Trang 1]\n" + "a" * 40 + " " + "b" * 40,
        "[Trang 1]\n" + "b" * 40 + " " + "c" * 40,
        "[Trang 1]\n" + "c" * 40 + " [Trang 2] " + "d" * 40,
    ]


def test_chunk_sentences_no_overlap_and_long_sentence():
    items = [(1, "x" * 300), (1, "y" * 10), (2, "z" * 10)]
    chunks = chunk_sentences(items, target=100, overlap=0)
    assert chunks == ["[Trang 1]\n" + "x" * 300, "[Trang 1]\n" + "y" * 10 + " [Trang 2] " + "z" * 10]


def test_chunk_sentences_never_only_repeats():
    items = [(1, "s" * 10) for _ in range(5)]
    chunks = chunk_sentences(items, target=1000, overlap=2)
    assert len(chunks) == 1
    assert chunk_sentences([], target=100) == []
