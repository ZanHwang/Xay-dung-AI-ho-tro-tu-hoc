"""Measures for the grading evaluation (docs/thiet-ke-cham-bai.md, section 2).

Pure functions, no AI: they compare what the grader gave with what the
evaluation set expects, and what it read with what the page really says.
Scores are on a 10-point scale throughout.
"""
import re
import statistics
import unicodedata
from collections import Counter
from difflib import SequenceMatcher

CLOSE = 0.5        # a total within this many points counts as agreeing
SAME = 0.5         # two runs / two wordings differing by more than this disagree
LINE_MATCH = 0.8   # a read line this similar to a true line counts as that line


def scale10(points: float, maximum: float) -> float:
    return 10 * points / maximum if maximum else 0.0


def score_errors(pairs: list[tuple[float, float]]) -> dict:
    """pairs of (expected, got) totals on /10 → mean absolute error, share
    within CLOSE, worst error, how many."""
    if not pairs:
        return {"n": 0, "mae": None, "within": None, "worst": None}
    errors = [abs(got - expected) for expected, got in pairs]
    return {
        "n": len(pairs),
        "mae": round(statistics.fmean(errors), 3),
        "within": round(sum(e <= CLOSE for e in errors) / len(errors), 3),
        "worst": round(max(errors), 3),
    }


def criterion_agreement(expected: list[float], got: list[float], tolerance: float = 0.25) -> float | None:
    """Share of criteria where the grader gave the expected points (± tolerance)."""
    if not expected or len(expected) != len(got):
        return None
    return sum(abs(a - b) <= tolerance for a, b in zip(expected, got)) / len(expected)


def spread(runs: list[float]) -> float:
    """Largest minus smallest of the totals of repeated gradings."""
    return round(max(runs) - min(runs), 3) if runs else 0.0


def same_score_violations(pairs: list[tuple[str, float, float]]) -> list[str]:
    """(name, a, b) that should score the same (a rewording, a reordering):
    the names that differ by more than SAME."""
    return [name for name, a, b in pairs if abs(a - b) > SAME]


def order_violations(pairs: list[tuple[str, float, float]]) -> list[str]:
    """(name, fuller, poorer): the fuller answer must not score below the
    poorer one by more than SAME (adding a right idea never lowers a score)."""
    return [name for name, fuller, poorer in pairs if fuller + SAME < poorer]


# ---- what the learner is told ---------------------------------------------

def _said(text: str) -> str:
    """Feedback and signs compared alike: case, dashes, decimal comma, and
    spaces around math symbols ("a = −3" ≡ "a=-3", "37.5" ≡ "37,5")."""
    text = unicodedata.normalize("NFC", text).casefold().replace("−", "-").replace("–", "-")
    text = re.sub(r"(?<=\d)\.(?=\d)", ",", text)
    text = re.sub(r"\s*([=+\-·×*/()±^])\s*", r"\1", text)
    return re.sub(r"\s+", " ", text)


def mentions(feedback: str, signs: list[str]) -> bool:
    """Does the feedback name the planted error (any of its signs)?"""
    said = _said(feedback)
    return any(_said(sign) in said for sign in signs)


def caught(total: float, feedback: str, signs: list[str]) -> str:
    """For an answer with a planted error (total on /10): "caught" (points
    taken and the error named), "unnamed" (points taken, the error not
    named), "missed" (full marks: nothing taken)."""
    if total >= 10 - SAME:
        return "missed"
    return "caught" if mentions(feedback, signs) else "unnamed"


def choice_marks(expected: list[float], got: list[float]) -> dict:
    """Per-question shares (0..1) of a multiple-choice answer: how many
    questions were judged right, wrong choices found, right choices failed."""
    if not expected or len(expected) != len(got):
        return {"n": 0, "agree": 0, "wrong": 0, "wrong_found": 0, "right": 0, "right_failed": 0}
    pairs = list(zip(expected, got))
    return {
        "n": len(pairs),
        "agree": sum(abs(a - b) <= 0.25 for a, b in pairs),
        "wrong": sum(a == 0 for a, _ in pairs),
        "wrong_found": sum(a == 0 and b <= 0.25 for a, b in pairs),
        "right": sum(a > 0 for a, _ in pairs),
        "right_failed": sum(a > 0 and b < a - 0.25 for a, b in pairs),
    }


# ---- reading (OCR) ---------------------------------------------------------

# A number, not a subscript: "v0", "x1", "R2" are names, not values.
_NUMBER = re.compile(r"(?<![^\W\d])[−–-]?\s?(?<![^\W\d])\d+(?:[.,]\d+)?(?:/\d+)?")


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    return text.replace("−", "-").replace("–", "-").replace("\\frac", " frac ")


def numbers(text: str) -> list[str]:
    """The numbers of a text in order, sign and decimal kept ("−3", "9,5", "10/3")."""
    return [re.sub(r"\s", "", m).replace(",", ".") for m in _NUMBER.findall(_plain(text))]


def number_error_rate(truth: str, read: str) -> float | None:
    """Share of the true numbers not read exactly (wrong digit, lost or
    added sign, dropped): 1 − matched / len(truth numbers). Each true number
    is matched with one equal number anywhere in the reading (counted as a
    multiset), so a reader that writes a chart's values in another place
    than the text layer does is not marked wrong for the order."""
    expected, got = numbers(truth), numbers(read)
    if not expected:
        return None
    matched = sum((Counter(expected) & Counter(got)).values())
    return round(1 - matched / len(expected), 3)


def word_omission_rate(truth: str, read: str) -> float | None:
    """Share of the true words (in order) missing from what was read -
    unlike line_omission_rate it does not depend on where lines break."""
    expected = re.findall(r"\w+", _plain(truth).casefold())
    got = re.findall(r"\w+", _plain(read).casefold())
    if not expected:
        return None
    matched = sum(block.size for block in SequenceMatcher(a=expected, b=got, autojunk=False).get_matching_blocks())
    return round(1 - matched / len(expected), 3)


def _lines(text: str) -> list[str]:
    return [re.sub(r"\s+", " ", line).strip().casefold() for line in _plain(text).splitlines() if line.strip()]


def line_omission_rate(truth: str, read: str) -> float | None:
    """Share of the true lines with no similar line in what was read."""
    expected, got = _lines(truth), _lines(read)
    if not expected:
        return None
    missing = sum(
        not any(SequenceMatcher(a=line, b=other, autojunk=False).ratio() >= LINE_MATCH for other in got)
        for line in expected
    )
    return round(missing / len(expected), 3)
