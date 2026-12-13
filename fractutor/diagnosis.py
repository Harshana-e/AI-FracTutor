"""Answer checking and misconception diagnosis ("buggy-rule" model).

Each misconception in the ontology carries a ``diagnosticRule`` code.  This
module maps every code to a function that reproduces the *wrong* answer a
learner holding that misconception would give.  When a learner's answer
matches a buggy prediction (and differs from the correct answer) the tutor
has strong evidence for that misconception and can give targeted feedback.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from math import lcm
from typing import Callable, Dict, List, Optional

from .fraction_utils import ParsedAnswer, compare_symbol, parse_answer, parse_fraction, split_mixed, split_raw
from .ontology_service import Exercise, Misconception

Predictor = Callable[[Exercise], Optional[object]]


def _safe(n: int, d: int) -> Optional[Fraction]:
    return None if d == 0 else Fraction(n, d)


def _notation_reversed(ex):
    if ex.operation != "identify":
        return None
    a, b = split_raw(ex.a)
    return _safe(b, a)


def _part_to_part(ex):
    if ex.operation != "identify":
        return None
    a, b = split_raw(ex.a)
    return _safe(a, b - a)


def _additive_equivalence(ex):
    if ex.operation != "equivalent":
        return None
    a, b = split_raw(ex.a)
    return Fraction(a + (int(ex.b) - b))  # learner answers the numerator only


def _whole_number_bias(ex):
    if ex.operation != "compare":
        return None
    (a, b), (c, d) = split_raw(ex.a), split_raw(ex.b)
    return compare_symbol(Fraction(a + b), Fraction(c + d))  # "bigger numbers, bigger fraction"


def _add_across(ex):
    if ex.operation not in ("add", "sub"):
        return None
    (a, b), (c, d) = split_raw(ex.a), split_raw(ex.b)
    return _safe(a + c, b + d) if ex.operation == "add" else _safe(a - c, b - d)


def _denominator_only(ex):
    if ex.operation not in ("add", "sub"):
        return None
    (a, b), (c, d) = split_raw(ex.a), split_raw(ex.b)
    if b == d:
        return None
    m = lcm(b, d)
    return _safe(a + c if ex.operation == "add" else a - c, m)


def _mixed_add_whole(ex):
    if ex.operation != "to_improper":
        return None
    w, n, d = split_mixed(ex.a)
    return _safe(w + n, d)


def _cross_multiply(ex):
    if ex.operation != "mul":
        return None
    (a, b), (c, d) = split_raw(ex.a), split_raw(ex.b)
    return _safe(a * d, b * c)


def _multiply_whole_both(ex):
    if ex.operation != "mul":
        return None
    (a, b), (c, d) = split_raw(ex.a), split_raw(ex.b)
    if d != 1:
        return None
    return ("RAW", a * c, b * c)  # equivalent value - must be recognised from the typed form


def _invert_first(ex):
    if ex.operation != "div":
        return None
    (a, b), (c, d) = split_raw(ex.a), split_raw(ex.b)
    return _safe(b * c, a * d)


def _no_inversion(ex):
    if ex.operation != "div":
        return None
    (a, b), (c, d) = split_raw(ex.a), split_raw(ex.b)
    return _safe(a * c, b * d)


RULES: Dict[str, Predictor] = {
    "NOTATION_REVERSED": _notation_reversed,
    "PART_TO_PART": _part_to_part,
    "ADDITIVE_EQUIVALENCE": _additive_equivalence,
    "WHOLE_NUMBER_BIAS": _whole_number_bias,
    "ADD_ACROSS": _add_across,
    "DENOMINATOR_ONLY": _denominator_only,
    "MIXED_ADD_WHOLE": _mixed_add_whole,
    "CROSS_MULTIPLY": _cross_multiply,
    "MULTIPLY_WHOLE_BOTH": _multiply_whole_both,
    "INVERT_FIRST": _invert_first,
    "NO_INVERSION": _no_inversion,
    "NOT_SIMPLIFIED": lambda ex: None,  # handled structurally in check_answer
}


@dataclass
class Diagnosis:
    status: str                      # "correct" | "incorrect" | "invalid" | "format"
    correct_answer: str
    misconceptions: List[str] = field(default_factory=list)
    nudge: str = ""                  # extra advice for correct-but-improvable answers

    @property
    def is_correct(self) -> bool:
        return self.status == "correct"


def _matches(pred, parsed: ParsedAnswer) -> bool:
    if pred is None:
        return False
    if isinstance(pred, str):
        return parsed.symbol == pred
    if isinstance(pred, tuple) and pred[0] == "RAW":
        return parsed.num == pred[1] and parsed.den == pred[2]
    return parsed.value is not None and parsed.value == pred


def check_answer(ex: Exercise, text: str, misconceptions: Dict[str, Misconception]) -> Diagnosis:
    parsed = parse_answer(text)
    if parsed is None:
        hint = "<, > or =" if ex.operation == "compare" else "a whole number, a fraction like 3/4 or a mixed number like 2 1/3"
        return Diagnosis("invalid", ex.answer, nudge=f"I couldn't read that answer. Please type {hint}.")

    # ---------- correctness ----------
    correct = False
    nudge = ""
    if ex.operation == "compare":
        correct = parsed.symbol == ex.answer
    elif parsed.symbol is None:
        target = parse_fraction(ex.answer)
        if parsed.value == target:
            if ex.operation == "simplify" and not parsed.is_simplest:
                correct = False
            elif ex.operation == "to_mixed" and parsed.whole is None and target.denominator != 1:
                return Diagnosis("format", ex.answer,
                                 nudge="That is the right value, but the question asks for a mixed number such as 2 1/3.")
            elif ex.operation == "to_improper" and parsed.whole is not None:
                return Diagnosis("format", ex.answer,
                                 nudge="Right value, but please write it as an improper fraction (e.g. 9/4).")
            else:
                correct = True
                if not parsed.is_simplest and parsed.whole is None:
                    nudge = f"Correct value! Remember to simplify: {ex.answer}."
                    # a non-simplified answer to the whole-number multiplication may be the buggy one
                    if ex.operation == "mul":
                        pred = _multiply_whole_both(ex)
                        if _matches(pred, parsed):
                            correct = False
                            nudge = ""
    if correct:
        return Diagnosis("correct", ex.answer, nudge=nudge)

    # ---------- diagnosis ----------
    found: List[str] = []
    for mid in ex.misconceptions:
        mis = misconceptions.get(mid)
        if mis is None:
            continue
        if mis.rule == "NOT_SIMPLIFIED":
            if parsed.value is not None and parsed.value == parse_fraction(ex.answer) and not parsed.is_simplest:
                found.append(mid)
            continue
        fn = RULES.get(mis.rule)
        if fn and _matches(fn(ex), parsed):
            found.append(mid)
    return Diagnosis("incorrect", ex.answer, misconceptions=found, nudge=nudge)
