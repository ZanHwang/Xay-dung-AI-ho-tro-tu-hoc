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
# Variant measured against plain BM25 (same list as app/ai/hybrid.py): syllables too common to tell chunks apart (Vietnamese function words).
COMMON = frozenset("""
và của là có các những một được cho trong với không này đó thì mà để khi từ ra vào lên cũng như theo về bị rằng
nào gì sao hãy em tôi bạn ở đã sẽ đang rất hay hoặc nên nếu vì do bởi tại trên dưới sau trước giữa nhau
""".split())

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
    text = unicodedata.normalize("NFC", text).lower()
    text = _MARKER.sub(" ", text)
    return _WORD.findall(text)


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
        self.n = len(docs)
        self.lengths = np.array([len(d) for d in docs], dtype=float)
        self.avgdl = float(self.lengths.mean()) if self.n else 0.0
        self.counts = [Counter(d) for d in docs]
        df = Counter(t for c in self.counts for t in c)
        self.idf = {t: math.log((self.n - f + 0.5) / (f + 0.5) + 1) for t, f in df.items()}
        return self

    def scores(self, query: list[str]) -> np.ndarray:
        """ĐỨC VIẾT (xem docstring của lớp). numpy array of N scores."""
        out = np.zeros(self.n)
        if not self.n or not self.avgdl:
            return out
        norm = self.k1 * (1 - self.b + self.b * self.lengths / self.avgdl)
        for term in set(query):
            idf = self.idf.get(term)
            if idf is None:
                continue
            tf = np.array([c.get(term, 0) for c in self.counts], dtype=float)
            out += idf * tf * (self.k1 + 1) / (tf + norm)
        return out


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
    totals: dict[int, float] = {}
    for ranking in rankings:
        for rank, doc in enumerate(ranking, 1):
            totals[doc] = totals.get(doc, 0.0) + 1.0 / (k + rank)
    return [doc for doc, _ in sorted(totals.items(), key=lambda item: (-item[1], item[0]))[:limit]]


def tokenize_content(text: str) -> list[str]:
    """tokenize without the COMMON syllables (the app's BM25 since B7)."""
    return [word for word in tokenize(text) if word not in COMMON]
