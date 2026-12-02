"""Hybrid search (H9, 02/12/2026; method and measurement: research/rag_eval):
BM25 keyword ranking over a user's chunks, merged with the vector ranking by
Reciprocal Rank Fusion. BM25 finds exact terms (a formula name, a code, a
rare word) an embedding can miss; RRF needs no score scaling between the two."""
import math
import re
import time
import unicodedata
from collections import Counter

_MARKER = re.compile(r"\[trang \d+\]")
_WORD = re.compile(r"\w+")
# B7: syllables too common to tell chunks apart (Vietnamese function words).
COMMON = frozenset("""
và của là có các những một được cho trong với không này đó thì mà để khi từ ra vào lên cũng như theo về bị rằng
nào gì sao hãy em tôi bạn ở đã sẽ đang rất hay hoặc nên nếu vì do bởi tại trên dưới sau trước giữa nhau
""".split())
CACHE_SECONDS = 300
CACHE_SIZE = 32


def tokenize(text: str, drop_common: bool = False) -> list[str]:
    """Lowercase syllables (Vietnamese words are syllables split by spaces);
    drop_common leaves out the COMMON ones."""
    text = _MARKER.sub(" ", unicodedata.normalize("NFC", text).lower())
    words = _WORD.findall(text)
    return [w for w in words if w not in COMMON] if drop_common else words


class BM25:
    """Okapi BM25 (k1 = 1.5, b = 0.75)."""

    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.lengths = [len(doc) for doc in docs]
        self.avgdl = sum(self.lengths) / len(docs) if docs else 0.0
        self.counts = [Counter(doc) for doc in docs]
        df = Counter(term for counts in self.counts for term in counts)
        n = len(docs)
        self.idf = {term: math.log((n - f + 0.5) / (f + 0.5) + 1) for term, f in df.items()}

    def scores(self, query: list[str]) -> list[float]:
        out = [0.0] * len(self.counts)
        if not self.avgdl:
            return out
        terms = [term for term in set(query) if term in self.idf]
        for index, counts in enumerate(self.counts):
            norm = self.k1 * (1 - self.b + self.b * self.lengths[index] / self.avgdl)
            for term in terms:
                tf = counts.get(term, 0)
                if tf:
                    out[index] += self.idf[term] * tf * (self.k1 + 1) / (tf + norm)
        return out


def rrf_merge(rankings: list[list[str]], k: int = 60) -> list[str]:
    """Reciprocal Rank Fusion of rankings of ids (best first): each id scores
    the sum of 1 / (k + rank); best total first, ties in first-seen order."""
    totals: dict[str, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, 1):
            totals[item] = totals.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(totals, key=lambda item: -totals[item])


class KeywordIndex:
    """BM25 over a set of chunks, kept a few minutes per user / document set
    (documents change rarely; a new one shows up within CACHE_SECONDS)."""

    _cache: dict[tuple, tuple[float, "KeywordIndex"]] = {}

    def __init__(self, chunks: list[dict]):
        self.chunks = chunks
        self.bm25 = BM25([tokenize(chunk["content"], drop_common=True) for chunk in chunks])

    def ranking(self, query: str, limit: int) -> list[dict]:
        scores = self.bm25.scores(tokenize(query, drop_common=True))
        order = sorted((i for i, score in enumerate(scores) if score > 0), key=lambda i: (-scores[i], i))
        return [self.chunks[i] for i in order[:limit]]

    @classmethod
    async def of(cls, key: tuple, load) -> "KeywordIndex":
        now = time.monotonic()
        cached = cls._cache.get(key)
        if cached and now - cached[0] < CACHE_SECONDS:
            return cached[1]
        index = cls(await load())
        if len(cls._cache) >= CACHE_SIZE:
            cls._cache.pop(min(cls._cache, key=lambda k: cls._cache[k][0]))
        cls._cache[key] = (now, index)
        return index
