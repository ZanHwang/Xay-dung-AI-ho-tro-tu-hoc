"""Check an AI-worked multiple-choice answer with SymPy (02/12/2026).

While solving, the AI may also write the answer as a SymPy expression and the
value of each option the same way. Here they are computed again, numerically:
the options equal to the answer must be exactly the AI's key. The AI's text
comes from a learner's paper, so it is NEVER evaluated as Python: it must use
only numbers, a few variable letters and a short list of maths functions."""
import asyncio
import re

import sympy
from sympy.parsing.sympy_parser import parse_expr

MAX_LENGTH = 300
SECONDS = 3.0
TOLERANCE = 1e-6
ZERO_NOISE = 1e-12

_FUNCTIONS = {
    "sqrt": sympy.sqrt, "exp": sympy.exp, "log": sympy.log, "ln": sympy.log,
    "sin": sympy.sin, "cos": sympy.cos, "tan": sympy.tan, "cot": sympy.cot,
    "asin": sympy.asin, "acos": sympy.acos, "atan": sympy.atan, "Abs": sympy.Abs, "abs": sympy.Abs,
    "Integral": sympy.Integral, "integrate": sympy.Integral, "Rational": sympy.Rational,
    "pi": sympy.pi, "E": sympy.E, "oo": sympy.oo, "factorial": sympy.factorial, "binomial": sympy.binomial,
}
_SYMBOLS = {name: sympy.Symbol(name) for name in ("x", "y", "z", "t", "u", "v", "n")}
_ALLOWED = set(_FUNCTIONS) | set(_SYMBOLS)
_CHARACTERS = re.compile(r"[0-9A-Za-z_+\-*/^().,\s]*")
_NAMES = re.compile(r"[A-Za-z_]\w*")


def _value(text: str) -> complex | None:
    """The number an expression stands for, or None when it is not allowed
    or not a number."""
    text = text.strip()
    if not text or len(text) > MAX_LENGTH or "__" in text or not _CHARACTERS.fullmatch(text):
        return None
    if any(name not in _ALLOWED for name in _NAMES.findall(text)):
        return None
    try:
        expr = parse_expr(text.replace("^", "**"), local_dict={**_FUNCTIONS, **_SYMBOLS},
                          global_dict={"__builtins__": {}, "Integer": sympy.Integer, "Float": sympy.Float,
                                       "Symbol": sympy.Symbol, "Rational": sympy.Rational})
        number = complex(sympy.N(expr, 15))
    except Exception:  # noqa: BLE001 - anything wrong: no conclusion
        return None
    if number != number or abs(number) == float("inf"):
        return None
    return number


def _same(a: complex, b: complex) -> bool:
    """Relative, so that 1.661e-24 and 9.109e-31 differ. Next to a zero there
    is no size to compare with: only rounding noise counts as zero."""
    if min(abs(a), abs(b)) < 1e-100:
        return abs(a - b) <= ZERO_NOISE
    return abs(a - b) <= TOLERANCE * max(abs(a), abs(b))


def _rounds_to(target: complex, text: str) -> bool:
    """The target rounds to this decimal number as written ("771", "2.67")."""
    text = text.strip()
    if not re.fullmatch(r"-?\d+(?:\.\d+)?", text):
        return False
    half_unit = 0.5 * 10 ** -len(text.partition(".")[2])
    return abs(target - float(text)) <= half_unit * (1 + 1e-9)


def matching_options(answer: str, options: dict[str, str], rounded: bool = False) -> set[str] | None:
    """Letters whose value equals the answer; None when nothing can be said
    (the answer or any option is not a number SymPy can compute). `rounded`:
    the question asks for a rounded result, so 770.7 is the same as 771."""
    target = _value(answer)
    if target is None or not options:
        return None
    values = {letter: _value(text) for letter, text in options.items()}
    if any(value is None for value in values.values()):
        return None
    return {letter for letter, value in values.items() if _same(value, target) or (rounded and _rounds_to(target, options[letter]))}


async def check(answer: str, options: dict[str, str], rounded: bool = False) -> set[str] | None:
    """matching_options, given SECONDS at most (a hard integral must not hold
    a grading up: no conclusion then)."""
    try:
        return await asyncio.wait_for(asyncio.to_thread(matching_options, answer, options, rounded), SECONDS)
    except asyncio.TimeoutError:
        return None
