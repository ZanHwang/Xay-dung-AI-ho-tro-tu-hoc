"""Retrieval measures. A question has one gold page; the search returns
chunks in rank order, each covering a set of pages (chunking.pages_of)."""


def hit_at_k(retrieved_pages: list[set[int]], gold_page: int, k: int) -> float:
    """ĐỨC VIẾT. 1.0 if one of the first k retrieved chunks covers
    gold_page, else 0.0. k larger than the list: look at the whole list.
    Example: hit_at_k([{2}, {5, 6}], 6, 1) → 0.0; hit_at_k([{2}, {5, 6}], 6, 2) → 1.0
    """
    if k <= 0:
        raise ValueError("k must be positive")
    return float(any(gold_page in pages for pages in retrieved_pages[:k]))


def reciprocal_rank(retrieved_pages: list[set[int]], gold_page: int) -> float:
    """ĐỨC VIẾT. 1 / (position of the first chunk covering gold_page),
    positions counted from 1; 0.0 when no chunk covers it.
    Example: reciprocal_rank([{2}, {5, 6}, {6}], 6) → 0.5
    MRR = mean of reciprocal_rank over all questions."""
    for position, pages in enumerate(retrieved_pages, start=1):
        if gold_page in pages:
            return 1.0 / position
    return 0.0
