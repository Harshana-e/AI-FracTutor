"""Parsing, formatting and arithmetic helpers for learner answers.

Learners type answers such as "3/4", "2 1/3", "2", "<" or "=".  Everything is
converted to Python's exact ``Fraction`` type so that answers are compared
mathematically rather than as text.
"""
from __future__ import annotations

import re
from fractions import Fraction
from math import gcd
from typing import Optional, Tuple

_MIXED = re.compile(r"^\s*(-?\d+)\s+(\d+)\s*/\s*(\d+)\s*$")
_FRAC = re.compile(r"^\s*(-?\d+)\s*/\s*(-?\d+)\s*$")
_INT = re.compile(r"^\s*(-?\d+)\s*$")
COMPARATORS = {"<", ">", "="}
OPERATION_SYMBOLS = {"add": "+", "sub": "−", "mul": "×", "div": "÷"}


class ParsedAnswer:
    """A learner answer after parsing.

    ``value`` holds the exact numeric value (or None for comparison symbols);
    ``num``/``den`` keep the form the learner actually typed so we can check
    whether it was simplified; ``symbol`` holds <, > or =.
    """

    def __init__(self, value=None, num=None, den=None, whole=None, symbol=None, raw=""):
        self.value, self.num, self.den = value, num, den
        self.whole, self.symbol, self.raw = whole, symbol, raw

    @property
    def is_simplest(self) -> bool:
        if self.den is None or self.num is None:
            return True
        return gcd(abs(self.num), abs(self.den)) == 1


def parse_answer(text: str) -> Optional[ParsedAnswer]:
    """Parse any learner answer; returns None if the input is not understood."""
    if text is None:
        return None
    raw = text.strip()
    if raw in COMPARATORS:
        return ParsedAnswer(symbol=raw, raw=raw)
    m = _MIXED.match(raw)
    if m:
        w, n, d = (int(g) for g in m.groups())
        if d == 0:
            return None
        sign = -1 if w < 0 else 1
        return ParsedAnswer(value=Fraction(w) + sign * Fraction(n, d), num=n, den=d, whole=w, raw=raw)
    m = _FRAC.match(raw)
    if m:
        n, d = int(m.group(1)), int(m.group(2))
        if d == 0:
            return None
        return ParsedAnswer(value=Fraction(n, d), num=n, den=d, raw=raw)
    m = _INT.match(raw)
    if m:
        n = int(m.group(1))
        return ParsedAnswer(value=Fraction(n), num=n, den=1, raw=raw)
    return None


def parse_fraction(text: str) -> Fraction:
    """Parse '3/4', '2 1/3' or '5' into a Fraction (raises ValueError)."""
    parsed = parse_answer(text)
    if parsed is None or parsed.value is None:
        raise ValueError(f"Not a number or fraction: {text!r}")
    return parsed.value


def fmt(value) -> str:
    """Format a Fraction as 'n/d' (or an integer when d == 1)."""
    value = Fraction(value)
    return str(value.numerator) if value.denominator == 1 else f"{value.numerator}/{value.denominator}"


def fmt_mixed(value) -> str:
    """Format an improper fraction as a mixed number, e.g. 7/3 -> '2 1/3'."""
    value = Fraction(value)
    if value.denominator == 1:
        return str(value.numerator)
    whole, rem = divmod(abs(value.numerator), value.denominator)
    sign = "-" if value < 0 else ""
    return f"{sign}{rem}/{value.denominator}" if whole == 0 else f"{sign}{whole} {rem}/{value.denominator}"


def split_raw(text: str) -> Tuple[int, int]:
    """Return the literal (numerator, denominator) of a stored 'a/b' string."""
    m = _FRAC.match(text)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = _INT.match(text)
    if m:
        return int(m.group(1)), 1
    raise ValueError(text)


def split_mixed(text: str) -> Tuple[int, int, int]:
    """Return (whole, numerator, denominator) of a stored mixed number '2 1/4'."""
    m = _MIXED.match(text)
    if not m:
        raise ValueError(text)
    w, n, d = (int(g) for g in m.groups())
    return w, n, d


def compare_symbol(a: Fraction, b: Fraction) -> str:
    return "<" if a < b else ">" if a > b else "="


def solve(operation: str, a: str, b: str = "") -> str:
    """Compute the canonical correct answer for an exercise.

    This is the single source of truth used to validate the answers stored
    in the ontology (see tests/test_ontology.py).
    """
    if operation == "identify":
        return a
    if operation == "equivalent":
        return str(int(parse_fraction(a) * int(b)))
    if operation in ("simplify", "to_improper"):
        return fmt(parse_fraction(a))
    if operation == "compare":
        return compare_symbol(parse_fraction(a), parse_fraction(b))
    if operation == "to_mixed":
        return fmt_mixed(parse_fraction(a))
    fa, fb = parse_fraction(a), parse_fraction(b)
    return fmt({"add": fa + fb, "sub": fa - fb, "mul": fa * fb, "div": fa / fb}[operation])
