"""Drafting the question set: several passages per page, shared across documents."""
import random

from rag_eval.make_questions import PASSAGE_CHARS, passages_of, share

SENTENCE = "Gia tốc là đại lượng vật lý đặc trưng cho sự thay đổi của vận tốc theo thời gian. "


def test_a_long_page_gives_several_passages_that_do_not_overlap():
    page = SENTENCE * 40  # about 3 300 characters
    for seed in range(20):
        passages = passages_of(page, random.Random(seed), 3)
        assert 2 <= len(passages) <= 3
        spans = []
        for passage in passages:
            start = page.find(passage, spans[-1][1] if spans else 0)
            assert start >= 0
            spans.append((start, start + len(passage)))
        assert all(a[1] <= b[0] for a, b in zip(spans, spans[1:]))
        # one near the end of the page may be shorter, never below half (as before)
        assert all(len(passage) >= PASSAGE_CHARS // 2 for passage in passages)


def test_a_short_page_gives_one_passage():
    page = SENTENCE * 6  # about 500 characters
    assert len(passages_of(page, random.Random(1), 3)) == 1


def test_short_documents_leave_their_share_to_long_ones():
    quota = share(30, {"ngan.pdf": 3, "vua.pdf": 10, "dai.pdf": 60})
    assert quota == {"ngan.pdf": 3, "vua.pdf": 10, "dai.pdf": 17}
    assert share(200, {"a.pdf": 5, "b.pdf": 7}) == {"a.pdf": 5, "b.pdf": 7}  # never more than there is
