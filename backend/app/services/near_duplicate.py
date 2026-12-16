"""G 5.1: two quiz questions that ask the same thing in slightly different
words. Exact-text checks let "Đơn vị của lực là gì?" and "Lực có đơn vị là
gì?" both through.

Similarity is the Jaccard index of the two questions' sets of word pairs
(two neighbouring syllables, lower case, punctuation dropped): single
syllables ("là", "của", "gì") are shared by almost every Vietnamese question,
pairs much less. A question counts as a repeat only when it is that similar
AND its correct answer is the same (normalised text) - the same stem with a
different answer ("... lớn nhất?" / "... nhỏ nhất?") is a different question.
"""
import re
import unicodedata
from typing import Iterable, Optional

# Chosen on the 24 calibration pairs in tests/near_duplicate_pairs.py
# (02/12/2026): repeats scored 0.30-0.76, different questions on the same
# topic 0.08-0.76 - wording alone cannot tell them apart ("tỉ lệ thuận" /
# "tỉ lệ nghịch"), the answer can. With the answer check: 0.3 caught 12/12
# repeats and flagged 0/12 different ones (0.7 would catch 3/12).
THRESHOLD = 0.3

_WORD = re.compile(r"\w+", re.UNICODE)
# In an answer a minus sign counts ("x = -1" is not "x = 1"); a dash between
# two letters is a hyphen ("Phan-xi-păng") and is dropped like punctuation.
_MINUS = r"(?<![^\W\d_])[-\u2212\u2013]|[-\u2212\u2013](?![^\W\d_])"
_ANSWER_TOKEN = re.compile(rf"\w+|{_MINUS}", re.UNICODE)


def _words(text: str) -> list[str]:
    return _WORD.findall(unicodedata.normalize("NFC", text).casefold())


def word_pairs(text: str) -> set[tuple[str, ...]]:
    words = _words(text)
    if len(words) < 2:
        return {tuple(words)} if words else set()
    return {(a, b) for a, b in zip(words, words[1:])}


def similarity(a: str, b: str) -> float:
    left, right = word_pairs(a), word_pairs(b)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _answer_key(text: str) -> list[str]:
    tokens = _ANSWER_TOKEN.findall(unicodedata.normalize("NFC", text).casefold())
    return ["-" if token in "\u2212\u2013" else token for token in tokens]


def same_answer(a: Optional[str], b: Optional[str]) -> bool:
    """An unknown answer (None) never matches: wording alone is not enough
    (see THRESHOLD)."""
    if a is None or b is None:
        return False
    return _answer_key(a) == _answer_key(b)


def is_repeat(question: str, answer: Optional[str], earlier: Iterable[tuple[str, Optional[str]]],
              threshold: float = THRESHOLD) -> bool:
    """True when `question` (with correct answer `answer`) repeats one of the
    `earlier` (question, answer) pairs."""
    for text, their_answer in earlier:
        if similarity(question, text) >= threshold and same_answer(answer, their_answer):
            return True
    return False
