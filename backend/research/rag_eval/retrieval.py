"""Search methods compared by the evaluation.

- vector_scores (cosine similarity of embeddings) - what the app does today.
- BM25 (keyword search) - ĐỨC VIẾT.
- rrf_merge (hybrid: merge two rankings) - ĐỨC VIẾT.
"""
import math
import re
import unicodedata
from collections import Counter

import numpy as np

_MARKER = re.compile(r"\[trang \d+\]")
_WORD = re.compile(r"\w+")


def tokenize(text: str) -> list[str]:
    """ĐỨC VIẾT. Text → list of lowercase syllables (Vietnamese words are
    made of syllables separated by spaces; each syllable is one token).

    1. Normalize with unicodedata.normalize("NFC", ...) and lowercase.
    2. Remove page markers "[trang N]".
    3. Keep every run of letters/digits (regex \\w+), in order; drop the rest.
    Example: "[Trang 4] Định luật II Newton: F = m.a" →
             ["định", "luật", "ii", "newton", "f", "m", "a"]
    """
    # TODO(ĐỨC): viết phần thân hàm theo docstring ở trên, rồi xoá dòng raise bên dưới.
    raise NotImplementedError("ĐỨC viết: tokenize")


class BM25:
    """ĐỨC VIẾT. Okapi BM25 over tokenized chunks.

    fit(docs): docs is a list of token lists (one per chunk). Remember
      N = number of docs, avgdl = mean length, the term counts of each doc,
      and for each term: df = number of docs containing it,
      idf = ln((N - df + 0.5) / (df + 0.5) + 1).
    scores(query): one score per doc (numpy array, length N). For each
      DISTINCT query term t that is known:
        score += idf(t) * tf * (k1 + 1) / (tf + k1 * (1 - b + b * len(doc) / avgdl))
      where tf = count of t in the doc (0 → adds nothing).
      Unknown terms add nothing; an empty query gives all zeros.
    """

    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b

    def fit(self, docs: list[list[str]]) -> "BM25":
        """ĐỨC VIẾT (xem docstring của lớp). Set self.n, self.avgdl,
        self.idf (dict term -> idf) and whatever scores() needs; return self."""
        # TODO(ĐỨC): viết phần thân hàm theo docstring ở trên, rồi xoá dòng raise bên dưới.
        raise NotImplementedError("ĐỨC viết: fit")

    def scores(self, query: list[str]) -> np.ndarray:
        """ĐỨC VIẾT (xem docstring của lớp). numpy array of N scores."""
        # TODO(ĐỨC): viết phần thân hàm theo docstring ở trên, rồi xoá dòng raise bên dưới.
        raise NotImplementedError("ĐỨC viết: scores")


def vector_scores(query_vector: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    """Cosine similarity of one query vector with every row of matrix."""
    q = query_vector / (np.linalg.norm(query_vector) or 1.0)
    norms = np.linalg.norm(matrix, axis=1)
    norms[norms == 0] = 1.0
    return (matrix @ q) / norms


def top_k(scores: np.ndarray, k: int) -> list[int]:
    """Indices of the k best scores, best first (ties: lower index first)."""
    order = np.lexsort((np.arange(len(scores)), -scores))
    return [int(i) for i in order[:k]]


def rrf_merge(rankings: list[list[int]], k: int = 60, limit: int = 8) -> list[int]:
    """ĐỨC VIẾT. Reciprocal Rank Fusion: merge several rankings of doc ids.

    Each ranking is a list of doc ids, best first. A doc gets
    sum over rankings of 1 / (k + rank), rank counted from 1 in that ranking
    (a ranking that does not contain the doc adds nothing).
    Return the `limit` doc ids with the highest total, best first;
    equal totals: smaller doc id first.
    Example: rrf_merge([[3, 1], [1, 2]], k=60) → [1, 3, 2]
    """
    # TODO(ĐỨC): viết phần thân hàm theo docstring ở trên, rồi xoá dòng raise bên dưới.
    raise NotImplementedError("ĐỨC viết: rrf_merge")
