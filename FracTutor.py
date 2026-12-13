"""FracTutor - An Ontology-Driven Intelligent Tutoring System for Fraction Arithmetic.

Single-file standalone application bundling all domain, diagnosis, learner-model,
pedagogical, LLM-helper, and Tkinter interface modules (COM7032M).

Run with:
    python3 FracTutor.py  [--learner NICKNAME] [--no-reasoner]
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import re
import threading
import time
import tkinter as tk
import urllib.request
from dataclasses import asdict, dataclass, field
from fractions import Fraction
from math import gcd, lcm
from pathlib import Path
from tkinter import messagebox, ttk
from types import SimpleNamespace
from typing import Callable, Dict, List, Optional, Tuple

from owlready2 import World, destroy_entity, sync_reasoner_hermit


# ==============================================================================
# 1. FRACTION UTILITIES (fraction_utils.py)
# ==============================================================================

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
    """Compute the canonical correct answer for an exercise."""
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


# ==============================================================================
# 2. ONTOLOGY SERVICE (ontology_service.py)
# ==============================================================================

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_FLAT_OWL = os.path.join(_SCRIPT_DIR, "fractutor.owl")
_NESTED_OWL = os.path.join(_SCRIPT_DIR, "ontology", "fractutor.owl")
DEFAULT_OWL = _FLAT_OWL if os.path.exists(_FLAT_OWL) else _NESTED_OWL

NS = "http://www.semanticweb.org/fractutor/ontology#"
PREFIX = f"PREFIX ft: <{NS}>\nPREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>\n"


@dataclass
class Concept:
    id: str
    label: str
    description: str
    order: int
    category: str
    direct_prereqs: List[str] = field(default_factory=list)
    all_prereqs: List[str] = field(default_factory=list)
    inferred_types: List[str] = field(default_factory=list)
    hints: List[str] = field(default_factory=list)
    worked_example: str = ""


@dataclass
class Exercise:
    id: str
    concept: str
    difficulty: int
    operation: str
    a: str
    b: str
    question: str
    answer: str
    misconceptions: List[str] = field(default_factory=list)
    inferred_types: List[str] = field(default_factory=list)


@dataclass
class Misconception:
    id: str
    label: str
    rule: str
    feedback: str
    related: List[str] = field(default_factory=list)
    remediated_by: List[str] = field(default_factory=list)


def _short(iri) -> str:
    s = str(getattr(iri, "iri", iri))
    return s.split("#")[-1]


class OntologyService:
    def __init__(self, owl_path: str = DEFAULT_OWL, use_reasoner: bool = True):
        self.owl_path = os.path.abspath(owl_path)
        if not os.path.exists(self.owl_path):
            raise FileNotFoundError(f"Ontology file not found: {self.owl_path}\n"
                                    "Put fractutor.owl next to FracTutor.py (or inside an 'ontology' folder).")
        self.world = World()
        self.onto = self.world.get_ontology(Path(self.owl_path).as_uri()).load()
        self._lock = threading.Lock()
        self.reasoner_status = "not run"
        if use_reasoner:
            try:
                with self.onto:
                    sync_reasoner_hermit(self.world, infer_property_values=True, debug=0)
                self.reasoner_status = "HermiT reasoning completed (classification + SWRL)"
            except Exception as exc:  # Java missing, etc.
                self.reasoner_status = f"Reasoner unavailable - Python fallback in use ({type(exc).__name__})"
        self.concepts: Dict[str, Concept] = {}
        self.exercises: Dict[str, Exercise] = {}
        self.misconceptions: Dict[str, Misconception] = {}
        self._load()

    # ------------------------------------------------------------------ SPARQL
    def sparql(self, query: str):
        return list(self.world.sparql(PREFIX + query))

    def _types(self, ind) -> List[str]:
        return sorted({_short(c) for c in ind.is_a if hasattr(c, "iri")})

    def _load(self) -> None:
        for ind, label, desc, order in self.sparql("""
            SELECT ?c ?label ?desc ?order WHERE {
                ?c ft:curriculumOrder ?order ; ft:displayName ?label ; ft:description ?desc .
            } ORDER BY ?order"""):
            cats = [t for t in self._types(ind) if t.endswith("Concept") and t not in
                    ("LearningConcept", "KeystoneConcept", "AdvancedConcept")]
            self.concepts[ind.name] = Concept(ind.name, label, desc, int(order),
                                              cats[0] if cats else "LearningConcept",
                                              inferred_types=self._types(ind))
        for c, p in self.sparql("SELECT ?c ?p WHERE { ?c ft:hasDirectPrerequisite ?p . }"):
            self.concepts[c.name].direct_prereqs.append(p.name)
        for c, text, level in self.sparql("""
            SELECT ?c ?t ?l WHERE { ?c ft:hasHint ?h . ?h ft:hintText ?t ; ft:hintLevel ?l . } ORDER BY ?l"""):
            self.concepts[c.name].hints.append(text)
        for c, text in self.sparql("SELECT ?c ?t WHERE { ?c ft:hasWorkedExample ?w . ?w ft:explanationText ?t . }"):
            self.concepts[c.name].worked_example = text
        # transitive closure: asserted direct links + whatever the reasoner inferred
        inferred = {}
        for c, p in self.sparql("SELECT ?c ?p WHERE { ?c ft:hasPrerequisite ?p . }"):
            inferred.setdefault(c.name, set()).add(p.name)
        for cid, concept in self.concepts.items():
            concept.all_prereqs = sorted(self._closure(cid) | inferred.get(cid, set()),
                                         key=lambda x: self.concepts[x].order)

        for m, label, rule, fb in self.sparql("""
            SELECT ?m ?label ?rule ?fb WHERE {
                ?m ft:diagnosticRule ?rule ; ft:displayName ?label ; ft:feedbackText ?fb . }"""):
            self.misconceptions[m.name] = Misconception(m.name, label, rule, fb)
        for m, c in self.sparql("SELECT ?m ?c WHERE { ?m ft:relatedToConcept ?c . }"):
            self.misconceptions[m.name].related.append(c.name)
        for m, c in self.sparql("SELECT ?m ?c WHERE { ?m ft:remediatedBy ?c . }"):
            self.misconceptions[m.name].remediated_by.append(c.name)

        for e, c, d, op, a, q, ans in self.sparql("""
            SELECT ?e ?c ?d ?op ?a ?q ?ans WHERE {
                ?e ft:assessesConcept ?c ; ft:difficultyLevel ?d ; ft:operationType ?op ;
                   ft:operandA ?a ; ft:questionText ?q ; ft:correctAnswer ?ans . }"""):
            ind = e
            b = ind.operandB or ""
            self.exercises[e.name] = Exercise(e.name, c.name, int(d), op, a, b, q, ans,
                                              inferred_types=self._types(ind))
        for e, m in self.sparql("SELECT ?e ?m WHERE { ?e ft:targetsMisconception ?m . }"):
            self.exercises[e.name].misconceptions.append(m.name)

    def _closure(self, cid: str, seen: Optional[set] = None) -> set:
        seen = set() if seen is None else seen
        for p in self.concepts[cid].direct_prereqs:
            if p not in seen:
                seen.add(p)
                self._closure(p, seen)
        return seen

    # ------------------------------------------------------------------ queries
    def concepts_in_order(self) -> List[Concept]:
        return sorted(self.concepts.values(), key=lambda c: c.order)

    def exercises_for(self, concept_id: str) -> List[Exercise]:
        return sorted((e for e in self.exercises.values() if e.concept == concept_id),
                      key=lambda e: (e.difficulty, e.id))

    def instances_of(self, class_name: str) -> List[str]:
        cls = getattr(self.onto, class_name, None)
        return sorted(i.name for i in cls.instances()) if cls is not None else []

    def class_tree(self):
        """Return {class: [subclasses]} for the ontology explorer."""
        tree = {}
        for cls in self.onto.classes():
            parents = [p.name for p in cls.is_a if hasattr(p, "name") and p in set(self.onto.classes())]
            tree.setdefault(parents[0] if parents else "Thing", []).append(cls.name)
        return {k: sorted(v) for k, v in tree.items()}

    # ------------------------------------------------------------------ live learner reasoning
    def reason_about_learner(self, nickname: str, misconceptions: List[str], mastered: List[str]) -> dict:
        """Assert a learner's state as OWL individuals, run HermiT + SWRL, read back inferences.

        The temporary individual is destroyed afterwards so learner data is not
        written into the shared domain ontology (privacy by design).
        """
        with self._lock:
            onto = self.onto
            safe = "Learner_" + "".join(ch for ch in nickname if ch.isalnum())[:30]
            with onto:
                learner = onto.Learner(safe)
                try:
                    learner.holdsMisconception = [onto[m] for m in misconceptions if onto[m] is not None]
                    learner.hasMastered = [onto[c] for c in mastered if onto[c] is not None]
                    try:
                        sync_reasoner_hermit(self.world, infer_property_values=True, debug=0)
                        ok = True
                    except Exception:
                        ok = False
                    result = {
                        "reasoner_ok": ok,
                        "needs_review": sorted(c.name for c in learner.needsReview),
                        "recommended": sorted(e.name for e in learner.recommendedExercise),
                        "classes": self._types(learner),
                    }
                finally:
                    destroy_entity(learner)
            return result


# ==============================================================================
# 3. MISCONCEPTION DIAGNOSIS (diagnosis.py)
# ==============================================================================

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
    if ex.operation == "add":
        return _safe(a + c, b + d)
    # like denominators: b - d would be 0, so the learner who "combines" denominators adds them instead
    return _safe(a - c, b + d if b == d else b - d)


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
            if parsed.whole is not None and parsed.num >= parsed.den:
                return Diagnosis("format", ex.answer,
                                 nudge="Right value, but in a mixed number the fraction part must be smaller "
                                       "than its denominator (write 2 1/3, not 1 4/3).")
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
                if not parsed.is_simplest:
                    nudge = f"Correct value! Remember to simplify: {ex.answer}."
                    # a non-simplified answer to the whole-number multiplication may be the buggy one
                    if ex.operation == "mul" and parsed.whole is None:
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


# ==============================================================================
# 4. LEARNER MODEL & BAYESIAN KNOWLEDGE TRACING (learner_model.py)
# ==============================================================================

P_INIT, P_LEARN, P_GUESS, P_SLIP = 0.20, 0.10, 0.20, 0.10
P_GUESS_WITH_HINT = 0.45      # a correct answer after hints is weaker evidence
MASTERY_THRESHOLD = 0.95
MISCONCEPTION_CLEAR_STREAK = 2


def bkt_update(p_l: float, correct: bool, p_guess: float = P_GUESS, p_slip: float = P_SLIP,
               p_learn: float = P_LEARN) -> float:
    """One BKT step: Bayesian posterior given the observation, then the learning transition."""
    if correct:
        posterior = p_l * (1 - p_slip) / (p_l * (1 - p_slip) + (1 - p_l) * p_guess)
    else:
        posterior = p_l * p_slip / (p_l * p_slip + (1 - p_l) * (1 - p_guess))
    return posterior + (1 - posterior) * p_learn


@dataclass
class Attempt:
    exercise: str
    concept: str
    answer: str
    status: str
    hints_used: int
    misconceptions: List[str]
    timestamp: float


@dataclass
class LearnerState:
    nickname: str
    mastery: Dict[str, float] = field(default_factory=dict)
    misconceptions: Dict[str, int] = field(default_factory=dict)        # id -> times detected
    active_misconceptions: Dict[str, int] = field(default_factory=dict)  # id -> correct streak since
    attempts: List[Attempt] = field(default_factory=list)
    xp: int = 0
    streak: int = 0
    best_streak: int = 0
    badges: List[str] = field(default_factory=list)

    # ---------------------------------------------------------------- mastery
    def p(self, concept: str) -> float:
        return self.mastery.get(concept, P_INIT)

    def is_mastered(self, concept: str) -> bool:
        return self.p(concept) >= MASTERY_THRESHOLD

    def mastered_concepts(self) -> List[str]:
        return [c for c, v in self.mastery.items() if v >= MASTERY_THRESHOLD]

    def record(self, exercise: str, concept: str, answer: str, status: str, hints_used: int,
               misconceptions: List[str], targeted: List[str], concept_label: str = "") -> List[str]:
        """Update the model after an attempt. Returns any newly earned badges."""
        new_badges: List[str] = []
        self.attempts.append(Attempt(exercise, concept, answer, status, hints_used, misconceptions, time.time()))
        if status not in ("correct", "incorrect"):
            return new_badges
        correct = status == "correct"
        was_mastered = self.is_mastered(concept)
        guess = P_GUESS_WITH_HINT if (correct and hints_used) else P_GUESS
        self.mastery[concept] = round(bkt_update(self.p(concept), correct, p_guess=guess), 4)

        if correct:
            self.xp += 10 + (5 if hints_used == 0 else 0)
            self.streak += 1
            self.best_streak = max(self.best_streak, self.streak)
            # evidence against misconceptions this exercise could have revealed
            for m in targeted:
                if m in self.active_misconceptions:
                    self.active_misconceptions[m] += 1
                    if self.active_misconceptions[m] >= MISCONCEPTION_CLEAR_STREAK:
                        del self.active_misconceptions[m]
                        new_badges.append(f"Misconception fixed: {m}")
        else:
            self.streak = 0
            for m in misconceptions:
                self.misconceptions[m] = self.misconceptions.get(m, 0) + 1
                self.active_misconceptions[m] = 0

        if not was_mastered and self.is_mastered(concept):
            new_badges.append(f"Mastered: {concept_label or concept}")
        if self.streak in (5, 10, 20):
            new_badges.append(f"Streak x{self.streak}")
        for b in new_badges:
            if b not in self.badges:
                self.badges.append(b)
        return new_badges

    def accuracy(self) -> float:
        graded = [a for a in self.attempts if a.status in ("correct", "incorrect")]
        return sum(a.status == "correct" for a in graded) / len(graded) if graded else 0.0


class LearnerStore:
    """JSON persistence. Only a nickname and learning data are stored - no personal identifiers."""

    def __init__(self, path: str):
        self.path = path
        os.makedirs(os.path.dirname(path), exist_ok=True)

    def _read(self) -> dict:
        if not os.path.exists(self.path):
            return {}
        try:
            with open(self.path, encoding="utf-8") as fh:
                return json.load(fh)
        except (json.JSONDecodeError, OSError):
            return {}

    def nicknames(self) -> List[str]:
        return sorted(self._read().keys())

    def load(self, nickname: str) -> LearnerState:
        raw = self._read().get(nickname)
        if not raw:
            return LearnerState(nickname)
        raw["attempts"] = [Attempt(**a) for a in raw.get("attempts", [])]
        return LearnerState(**raw)

    def save(self, state: LearnerState) -> None:
        data = self._read()
        data[state.nickname] = asdict(state)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1)
        os.replace(tmp, self.path)

    def delete(self, nickname: str) -> None:
        data = self._read()
        data.pop(nickname, None)
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1)


# ==============================================================================
# 5. GROUNDED GENERATIVE AI HELPER (llm_helper.py)
# ==============================================================================

API_URL = "https://api.anthropic.com/v1/messages"
MODEL = os.environ.get("FRACTUTOR_LLM_MODEL", "claude-sonnet-4-6")

SYSTEM_PROMPT = (
    "You are FracBot, a patient maths tutor for 11-14 year olds learning fractions. "
    "Use UK spelling, at most 90 words, simple language and one guiding question. "
    "NEVER state the final answer. Base your explanation only on the curriculum notes provided. "
    "If the learner writes anything unsafe or personal, gently steer back to fractions."
)


def is_online() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def build_prompt(question: str, learner_answer: str, concept_label: str, concept_desc: str,
                 worked_example: str, misconception_feedback: List[str], learner_message: str = "") -> str:
    mis = " ".join(misconception_feedback) or "None detected."
    return (f"Curriculum concept: {concept_label}\nConcept notes: {concept_desc}\n"
            f"Worked example (different numbers): {worked_example}\n"
            f"Exercise: {question}\nLearner's last answer: {learner_answer or '(none yet)'}\n"
            f"Diagnosed misconception feedback: {mis}\n"
            f"Learner's question: {learner_message or 'Can you help me understand this?'}")


def offline_explanation(concept_label: str, concept_desc: str, worked_example: str,
                        misconception_feedback: List[str]) -> str:
    parts = [f"Let's think about {concept_label.lower()}.", concept_desc]
    if misconception_feedback:
        parts.append("About your last answer: " + misconception_feedback[0])
    parts.append("Here is a similar example: " + worked_example)
    parts.append("Now try the same steps with the numbers in your question - what is your first step?")
    return "  ".join(parts)


def ask(prompt: str, timeout: float = 20.0) -> Optional[str]:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return None
    body = json.dumps({"model": MODEL, "max_tokens": 300, "system": SYSTEM_PROMPT,
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request(API_URL, data=body, method="POST", headers={
        "content-type": "application/json", "x-api-key": key, "anthropic-version": "2023-06-01"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode())
        return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text").strip()
    except Exception:
        return None


llm_helper = SimpleNamespace(
    API_URL=API_URL,
    MODEL=MODEL,
    SYSTEM_PROMPT=SYSTEM_PROMPT,
    is_online=is_online,
    build_prompt=build_prompt,
    offline_explanation=offline_explanation,
    ask=ask,
)


# ==============================================================================
# 6. PEDAGOGICAL ENGINE & EXPLAINABILITY (pedagogy.py)
# ==============================================================================

@dataclass
class Recommendation:
    exercise: Optional[Exercise]
    concept: Optional[str]
    reasons: List[str]
    finished: bool = False


class Pedagogy:
    def __init__(self, kb: OntologyService):
        self.kb = kb

    # ------------------------------------------------------------- concept states
    def concept_state(self, learner: LearnerState, cid: str) -> str:
        if learner.is_mastered(cid):
            return "mastered"
        if all(learner.is_mastered(p) for p in self.kb.concepts[cid].all_prereqs):
            return "ready"
        return "locked"

    def ready_concepts(self, learner: LearnerState) -> List[str]:
        return [c.id for c in self.kb.concepts_in_order() if self.concept_state(learner, c.id) == "ready"]

    def review_concepts(self, learner: LearnerState) -> List[str]:
        """Concepts that remediate the learner's active misconceptions (mirrors SWRL rule R1)."""
        out: List[str] = []
        for m in learner.active_misconceptions:
            mis = self.kb.misconceptions.get(m)
            if mis:
                out.extend(c for c in mis.remediated_by if c not in out)
        return out

    @staticmethod
    def target_difficulty(p: float) -> int:
        return 1 if p < 0.45 else 2 if p < 0.70 else 3

    # ------------------------------------------------------------- selection
    def next_exercise(self, learner: LearnerState, focus: Optional[str] = None,
                      last_exercise: Optional[str] = None) -> Recommendation:
        reasons: List[str] = []
        concept: Optional[str] = None
        lab = lambda c: self.kb.concepts[c].label  # noqa: E731

        if focus and self.concept_state(learner, focus) != "locked":
            concept = focus
            reasons.append(f"You chose to practise “{lab(focus)}”.")
        elif focus:
            missing = [lab(p) for p in self.kb.concepts[focus].all_prereqs if not learner.is_mastered(p)]
            reasons.append(f"“{lab(focus)}” is locked: first master {', '.join(missing)} "
                           "(prerequisites inferred from the ontology).")

        if concept is None:
            review = [c for c in self.review_concepts(learner) if self.concept_state(learner, c) != "locked"]
            if review:
                concept = review[0]
                mis = [self.kb.misconceptions[m].label for m in learner.active_misconceptions
                       if concept in self.kb.misconceptions[m].remediated_by]
                reasons.append(f"Reviewing “{lab(concept)}” because of a recent misconception: "
                               f"{'; '.join(mis)}.")
        if concept is None:
            ready = self.ready_concepts(learner)
            if not ready:
                return Recommendation(None, None, ["Every concept is mastered - brilliant work!"], finished=True)
            concept = ready[0]
            prereqs = self.kb.concepts[concept].all_prereqs
            if prereqs:
                reasons.append(f"“{lab(concept)}” is unlocked: all its prerequisites "
                               f"({', '.join(lab(p) for p in prereqs)}) are mastered.")
            else:
                reasons.append(f"“{lab(concept)}” is a foundation concept with no prerequisites.")

        p = learner.p(concept)
        target = self.target_difficulty(p)
        reasons.append(f"Your estimated mastery is {p:.0%} (goal {MASTERY_THRESHOLD:.0%}), "
                       f"so a level-{target} question was chosen.")
        ex = self._pick(learner, concept, target, last_exercise)
        if learner.active_misconceptions and ex.misconceptions:
            overlap = [self.kb.misconceptions[m].label for m in ex.misconceptions
                       if m in learner.active_misconceptions]
            if overlap:
                reasons.append(f"This question can check whether you have overcome: {', '.join(overlap)}.")
        return Recommendation(ex, concept, reasons)

    def _pick(self, learner: LearnerState, concept: str, target: int, last: Optional[str]) -> Exercise:
        pool = self.kb.exercises_for(concept)
        counts = {}
        for a in learner.attempts:
            counts[a.exercise] = counts.get(a.exercise, 0) + 1
        # prefer: not the previous item, target difficulty, then least practised
        pool_sorted = sorted(pool, key=lambda e: (e.id == last, abs(e.difficulty - target),
                                                   counts.get(e.id, 0), e.id))
        return pool_sorted[0]

    # ------------------------------------------------------------- hints & solutions
    def hint(self, ex: Exercise, level: int) -> str:
        concept = self.kb.concepts[ex.concept]
        if level <= len(concept.hints):
            return concept.hints[level - 1]
        return "Worked solution:  " + self.worked_solution(ex)

    def worked_solution(self, ex: Exercise) -> str:
        op, a, b = ex.operation, ex.a, ex.b
        if op == "identify":
            n, d = split_raw(a)
            return f"There are {d} parts in total (denominator) and {n} we want (numerator): {a}."
        if op == "equivalent":
            n, d = split_raw(a)
            k = int(b) // d
            return f"{d} × {k} = {b}, so multiply the numerator by {k} too: {n} × {k} = {n * k}."
        if op == "simplify":
            n, d = split_raw(a)
            g = gcd(n, d)
            return f"HCF({n}, {d}) = {g}.  {n} ÷ {g} = {n // g},  {d} ÷ {g} = {d // g}  →  {ex.answer}."
        if op == "compare":
            (n1, d1), (n2, d2) = split_raw(a), split_raw(b)
            cd = d1 * d2 // gcd(d1, d2)
            x, y = n1 * cd // d1, n2 * cd // d2
            return f"Common denominator {cd}: {a} = {x}/{cd}, {b} = {y}/{cd}.  {x} vs {y}  →  {a} {ex.answer} {b}."
        if op == "to_mixed":
            n, d = split_raw(a)
            q, r = divmod(n, d)
            return f"{n} ÷ {d} = {q} remainder {r}, so {a} = {fmt_mixed(parse_fraction(a))}."
        if op == "to_improper":
            w, n, d = split_mixed(a)
            return f"{w} × {d} + {n} = {w * d + n}, so {a} = {w * d + n}/{d}."
        (n1, d1), (n2, d2) = split_raw(a), split_raw(b)
        sym = OPERATION_SYMBOLS[op]
        if op in ("add", "sub"):
            m = lcm(d1, d2)
            x, y = n1 * m // d1, n2 * m // d2
            res = x + y if op == "add" else x - y
            pre = "" if d1 == d2 else f"LCM({d1}, {d2}) = {m}: {a} = {x}/{m}, {b} = {y}/{m}.  "
            return f"{pre}{x}/{m} {sym} {y}/{m} = {res}/{m} = {ex.answer}."
        if op == "mul":
            return f"({n1} × {n2}) / ({d1} × {d2}) = {n1 * n2}/{d1 * d2} = {ex.answer}."
        return (f"Keep {a}, change ÷ to ×, flip {b} to {d2}/{n2}:  {a} × {d2}/{n2} = "
                f"{n1 * d2}/{d1 * n2} = {ex.answer}.")

    def feedback_for(self, misconception_ids: List[str]) -> List[str]:
        return [self.kb.misconceptions[m].feedback for m in misconception_ids if m in self.kb.misconceptions]

    def generic_feedback(self, ex: Exercise) -> str:
        return (f"Not quite. {self.kb.concepts[ex.concept].description}  "
                "Try again, or ask for a hint.")


# ==============================================================================
# 7. DESKTOP USER INTERFACE & ENTRY POINT (app.py & run.py)
# ==============================================================================

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(BASE, "data", "learners.json")

# colour palette (WCAG AA contrast against white)
C_BG, C_PANEL, C_ACCENT, C_TEXT = "#F4F6FB", "#FFFFFF", "#3B4CCA", "#1F2430"
C_OK, C_BAD, C_WARN, C_MUTED = "#1E7B45", "#B3261E", "#8A5A00", "#5F6577"
STATE_COL = {"mastered": "#2E9E5B", "ready": "#3B4CCA", "locked": "#A0A6B5"}
STATE_ICON = {"mastered": "✓", "ready": "▶", "locked": "⊘"}
FONT = "DejaVu Sans"


class LoginDialog(tk.Toplevel):
    def __init__(self, master, store: LearnerStore):
        super().__init__(master)
        self.title("Welcome to FracTutor")
        self.configure(bg=C_PANEL, padx=24, pady=20)
        self.resizable(False, False)
        self.result: Optional[str] = None
        tk.Label(self, text="FracTutor", font=(FONT, 22, "bold"), fg=C_ACCENT, bg=C_PANEL).pack(anchor="w")
        tk.Label(self, text="Your fractions coach. Pick your nickname or create a new one.",
                 font=(FONT, 11), bg=C_PANEL, fg=C_TEXT).pack(anchor="w", pady=(2, 12))
        self.var = tk.StringVar()
        names = store.nicknames()
        self.combo = ttk.Combobox(self, textvariable=self.var, values=names, font=(FONT, 12), width=28)
        self.combo.pack(anchor="w")
        if names:
            self.combo.current(0)
        tk.Label(self, text="Use a nickname only - please don't type your real full name.\n"
                            "Progress is stored on this computer and can be deleted at any time.",
                 font=(FONT, 9), bg=C_PANEL, fg=C_MUTED, justify="left").pack(anchor="w", pady=(8, 12))
        ttk.Button(self, text="Start learning", command=self._ok).pack(anchor="e")
        self.combo.bind("<Return>", lambda e: self._ok())
        self.combo.focus_set()
        self.transient(master)
        self.grab_set()

    def _ok(self):
        name = self.var.get().strip()
        if not name:
            messagebox.showwarning("FracTutor", "Please enter a nickname.", parent=self)
            return
        self.result = name[:30]
        self.destroy()


class FracTutorApp:
    def __init__(self, root: tk.Tk, kb: OntologyService, learner: LearnerState, store: LearnerStore):
        self.root, self.kb, self.learner, self.store = root, kb, learner, store
        self.ped = Pedagogy(kb)
        self.rec: Optional[Recommendation] = None
        self.hints_used = 0
        self.last_answer = ""
        self.last_misconceptions: List[str] = []
        self.answered = False
        self.focus: Optional[str] = None
        self._ui_queue: "queue.Queue" = queue.Queue()   # background threads -> Tk main thread
        self._build_style()
        self._build_layout()
        self.refresh_all()
        self.next_question()
        self._poll_queue()

    def _poll_queue(self):
        while not self._ui_queue.empty():
            self._ui_queue.get_nowait()()
        self.root.after(100, self._poll_queue)

    # ------------------------------------------------------------------ layout
    def _build_style(self):
        self.root.configure(bg=C_BG)
        st = ttk.Style(self.root)
        st.theme_use("clam")
        st.configure(".", font=(FONT, 10), background=C_BG, foreground=C_TEXT)
        st.configure("TNotebook", background=C_BG, borderwidth=0)
        st.configure("TNotebook.Tab", padding=(16, 8), font=(FONT, 10, "bold"))
        st.map("TNotebook.Tab", background=[("selected", C_PANEL)], foreground=[("selected", C_ACCENT)])
        st.configure("Accent.TButton", font=(FONT, 11, "bold"), foreground="white", background=C_ACCENT,
                     padding=(14, 8))
        st.map("Accent.TButton", background=[("active", "#2D3BA3"), ("disabled", "#9AA3E6")])
        st.configure("TButton", padding=(12, 7), font=(FONT, 10))
        st.configure("Treeview", rowheight=24, font=(FONT, 10))
        st.configure("Treeview.Heading", font=(FONT, 10, "bold"))
        for state, col in STATE_COL.items():
            st.configure(f"{state}.Horizontal.TProgressbar", troughcolor="#E3E6EF", background=col,
                         thickness=8, borderwidth=0)

    def _build_layout(self):
        # header
        hdr = tk.Frame(self.root, bg=C_ACCENT, padx=16, pady=10)
        hdr.pack(fill="x")
        tk.Label(hdr, text="FracTutor", font=(FONT, 18, "bold"), fg="white", bg=C_ACCENT).pack(side="left")
        tk.Label(hdr, text="  ontology-driven fractions tutor", font=(FONT, 10), fg="#D7DBFF",
                 bg=C_ACCENT).pack(side="left", pady=(6, 0))
        self.lbl_stats = tk.Label(hdr, font=(FONT, 11, "bold"), fg="white", bg=C_ACCENT)
        self.lbl_stats.pack(side="right")

        body = tk.Frame(self.root, bg=C_BG)
        body.pack(fill="both", expand=True, padx=12, pady=12)

        # left: learning path
        side = tk.Frame(body, bg=C_PANEL, padx=12, pady=12, width=300, highlightthickness=1,
                        highlightbackground="#E1E4EC")
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        tk.Label(side, text="Your learning path", font=(FONT, 12, "bold"), bg=C_PANEL, fg=C_TEXT).pack(anchor="w")
        tk.Label(side, text="Click a topic to practise it", font=(FONT, 9), bg=C_PANEL, fg=C_MUTED).pack(anchor="w")
        self.path_frame = tk.Frame(side, bg=C_PANEL)
        self.path_frame.pack(fill="x", pady=(8, 0))
        self.path_rows: Dict[str, tuple] = {}
        for c in self.kb.concepts_in_order():
            row = tk.Frame(self.path_frame, bg=C_PANEL, pady=4, cursor="hand2")
            row.pack(fill="x")
            icon = tk.Label(row, width=2, font=(FONT, 11, "bold"), bg=C_PANEL)
            icon.grid(row=0, column=0, rowspan=2, sticky="n")
            name = tk.Label(row, text=c.label, font=(FONT, 9), bg=C_PANEL, anchor="w", wraplength=230,
                            justify="left")
            name.grid(row=0, column=1, sticky="w")
            bar = ttk.Progressbar(row, length=230, maximum=1.0)
            bar.grid(row=1, column=1, sticky="w", pady=(2, 0))
            for w in (row, icon, name):
                w.bind("<Button-1>", lambda e, cid=c.id: self.choose_focus(cid))
            self.path_rows[c.id] = (icon, name, bar)
        tk.Label(side, text="✓ mastered   ▶ ready   ⊘ locked", font=(FONT, 9), bg=C_PANEL,
                 fg=C_MUTED).pack(anchor="w", pady=(10, 0))
        ttk.Button(side, text="Let the tutor choose", command=lambda: self.choose_focus(None)).pack(
            anchor="w", pady=(8, 0))

        # right: notebook
        self.nb = ttk.Notebook(body)
        self.nb.pack(side="left", fill="both", expand=True, padx=(12, 0))
        self.tab_learn = tk.Frame(self.nb, bg=C_PANEL, padx=20, pady=16)
        self.tab_dash = tk.Frame(self.nb, bg=C_PANEL, padx=20, pady=16)
        self.tab_map = tk.Frame(self.nb, bg=C_PANEL, padx=10, pady=10)
        self.tab_onto = tk.Frame(self.nb, bg=C_PANEL, padx=10, pady=10)
        self.nb.add(self.tab_learn, text="  Learn  ")
        self.nb.add(self.tab_dash, text="  Progress dashboard  ")
        self.nb.add(self.tab_map, text="  Concept map  ")
        self.nb.add(self.tab_onto, text="  Ontology explorer  ")
        self._build_learn_tab()
        self._build_dashboard_tab()
        self._build_map_tab()
        self._build_onto_tab()
        self.nb.bind("<<NotebookTabChanged>>", lambda e: self.root.after(60, self.refresh_all))

    def _build_learn_tab(self):
        t = self.tab_learn
        top = tk.Frame(t, bg=C_PANEL)
        top.pack(fill="x")
        self.lbl_concept = tk.Label(top, font=(FONT, 11, "bold"), fg=C_ACCENT, bg=C_PANEL)
        self.lbl_concept.pack(side="left")
        self.lbl_level = tk.Label(top, font=(FONT, 11), fg=C_WARN, bg=C_PANEL)
        self.lbl_level.pack(side="right")
        card = tk.Frame(t, bg="#EEF0FB", padx=18, pady=18)
        card.pack(fill="x", pady=(8, 10))
        self.lbl_question = tk.Label(card, font=(FONT, 15), bg="#EEF0FB", fg=C_TEXT, wraplength=760,
                                     justify="left", anchor="w")
        self.lbl_question.pack(fill="x")

        row = tk.Frame(t, bg=C_PANEL)
        row.pack(fill="x")
        tk.Label(row, text="Your answer:", font=(FONT, 11), bg=C_PANEL).pack(side="left")
        self.entry = ttk.Entry(row, font=(FONT, 14), width=14)
        self.entry.pack(side="left", padx=8)
        self.entry.bind("<Return>", lambda e: self.submit() if not self.answered else self.next_question())
        self.btn_submit = ttk.Button(row, text="Check answer", style="Accent.TButton", command=self.submit)
        self.btn_submit.pack(side="left", padx=4)
        ttk.Button(row, text="Hint", command=self.show_hint).pack(side="left", padx=4)
        ttk.Button(row, text="Ask FracBot (AI)", command=self.ask_ai).pack(side="left", padx=4)
        self.btn_next = ttk.Button(row, text="Next question →", command=self.next_question)
        self.btn_next.pack(side="right")
        tk.Label(t, text="Type fractions like 3/4, mixed numbers like 2 1/3, whole numbers, or <  >  =",
                 font=(FONT, 9), fg=C_MUTED, bg=C_PANEL).pack(anchor="w", pady=(4, 8))

        tk.Label(t, text="Feedback", font=(FONT, 11, "bold"), bg=C_PANEL).pack(anchor="w")
        self.txt_feedback = tk.Text(t, height=8, wrap="word", font=(FONT, 11), relief="flat", bg="#FAFAFC",
                                    padx=10, pady=8, highlightthickness=1, highlightbackground="#E1E4EC")
        self.txt_feedback.pack(fill="x")
        for tag, col in (("ok", C_OK), ("bad", C_BAD), ("warn", C_WARN), ("ai", "#5B2A86"), ("muted", C_MUTED)):
            self.txt_feedback.tag_configure(tag, foreground=col)
        self.txt_feedback.tag_configure("bold", font=(FONT, 11, "bold"))

        why = tk.LabelFrame(t, text=" Why this question?  (explainable recommendation) ", font=(FONT, 10, "bold"),
                            bg=C_PANEL, fg=C_TEXT, padx=10, pady=6)
        why.pack(fill="x", pady=(12, 0))
        self.lbl_why = tk.Label(why, font=(FONT, 10), bg=C_PANEL, fg=C_TEXT, justify="left", anchor="w",
                                wraplength=780)
        self.lbl_why.pack(fill="x")

    def _build_dashboard_tab(self):
        t = self.tab_dash
        self.lbl_dash_stats = tk.Label(t, font=(FONT, 11), bg=C_PANEL, fg=C_TEXT, justify="left")
        self.lbl_dash_stats.pack(anchor="w")
        self.cv_mastery = tk.Canvas(t, height=300, bg=C_PANEL, highlightthickness=0)
        self.cv_mastery.pack(fill="x", pady=(6, 6))
        low = tk.Frame(t, bg=C_PANEL)
        low.pack(fill="both", expand=True)
        left = tk.Frame(low, bg=C_PANEL)
        left.pack(side="left", fill="both", expand=True)
        tk.Label(left, text="Misconceptions detected", font=(FONT, 11, "bold"), bg=C_PANEL).pack(anchor="w")
        self.tv_mis = ttk.Treeview(left, columns=("times", "status"), height=6)
        self.tv_mis.heading("#0", text="Misconception")
        self.tv_mis.heading("times", text="Seen")
        self.tv_mis.heading("status", text="Status")
        self.tv_mis.column("#0", width=250)
        self.tv_mis.column("times", width=50, anchor="center")
        self.tv_mis.column("status", width=140, anchor="center")
        self.tv_mis.pack(fill="both", expand=True)
        right = tk.Frame(low, bg=C_PANEL, padx=12)
        right.pack(side="left", fill="both", expand=True)
        tk.Label(right, text="Semantic reasoning on your profile", font=(FONT, 11, "bold"),
                 bg=C_PANEL).pack(anchor="w")
        ttk.Button(right, text="Run HermiT + SWRL rules", command=self.run_reasoner).pack(anchor="w", pady=4)
        self.txt_reason = tk.Text(right, height=7, wrap="word", font=(FONT, 9), relief="flat", bg="#FAFAFC",
                                  highlightthickness=1, highlightbackground="#E1E4EC", padx=8, pady=6)
        self.txt_reason.pack(fill="both", expand=True)
        bot = tk.Frame(t, bg=C_PANEL)
        bot.pack(fill="x", pady=(8, 0))
        self.lbl_badges = tk.Label(bot, font=(FONT, 10), bg=C_PANEL, fg=C_OK, justify="left",
                                   wraplength=700, anchor="w")
        self.lbl_badges.pack(side="left", fill="x", expand=True)
        ttk.Button(bot, text="Delete my data", command=self.delete_data).pack(side="right")

    def _build_map_tab(self):
        tk.Label(self.tab_map, text="Prerequisite map inferred from the ontology (arrows point to what each "
                                    "topic unlocks)", font=(FONT, 10), bg=C_PANEL, fg=C_MUTED).pack(anchor="w")
        self.cv_map = tk.Canvas(self.tab_map, bg=C_PANEL, highlightthickness=0)
        self.cv_map.pack(fill="both", expand=True)
        self.cv_map.bind("<Configure>", lambda e: self.draw_map())

    def _build_onto_tab(self):
        t = self.tab_onto
        tk.Label(t, text=f"Reasoner: {self.kb.reasoner_status}", font=(FONT, 10), bg=C_PANEL,
                 fg=C_OK if "HermiT" in self.kb.reasoner_status else C_WARN).pack(anchor="w")
        pane = tk.PanedWindow(t, orient="horizontal", bg=C_PANEL, sashwidth=6)
        pane.pack(fill="both", expand=True, pady=(6, 0))
        self.tv_onto = ttk.Treeview(pane)
        self.tv_onto.heading("#0", text="Classes ▸ individuals (asserted + inferred)")
        pane.add(self.tv_onto, width=360)
        self.txt_onto = tk.Text(pane, wrap="word", font=("DejaVu Sans Mono", 10), relief="flat", bg="#FAFAFC",
                                padx=10, pady=8)
        pane.add(self.txt_onto)
        tree = self.kb.class_tree()

        def add(parent_iid, cls):
            iid = self.tv_onto.insert(parent_iid, "end", text=f"◆ {cls}", open=cls in ("Thing", "LearningConcept"))
            for sub in tree.get(cls, []):
                add(iid, sub)
            for ind in self.kb.instances_of(cls) if cls != "Thing" else []:
                direct = self._is_direct_instance(ind, cls, tree)
                if direct:
                    self.tv_onto.insert(iid, "end", iid=f"{cls}/{ind}", text=f"   • {ind}")
        add("", "Thing")
        self.tv_onto.bind("<<TreeviewSelect>>", self.show_individual)

    def _is_direct_instance(self, ind, cls, tree) -> bool:
        subs = tree.get(cls, [])
        # show defined-class membership too (inferred), but avoid repeating under every ancestor
        defined = {"KeystoneConcept", "AdvancedConcept", "IntroductoryExercise", "ChallengeExercise",
                   "DiagnosticExercise", "OperationExercise", "LearnerNeedingRemediation"}
        if cls in defined:
            return True
        return not any(ind in self.kb.instances_of(s) for s in subs if s not in defined)

    # ------------------------------------------------------------------ actions
    def choose_focus(self, cid: Optional[str]):
        self.focus = cid
        self.nb.select(self.tab_learn)
        self.next_question()

    def next_question(self):
        last = self.rec.exercise.id if self.rec and self.rec.exercise else None
        self.rec = self.ped.next_exercise(self.learner, focus=self.focus, last_exercise=last)
        if self.focus and self.rec.concept != self.focus:
            self.focus = None  # locked focus falls back to the tutor's choice
        self.hints_used, self.answered, self.last_answer, self.last_misconceptions = 0, False, "", []
        self.entry.state(["!disabled"])
        self.btn_submit.state(["!disabled"])
        self.entry.delete(0, "end")
        self.txt_feedback.delete("1.0", "end")
        if self.rec.finished:
            self.lbl_question.config(text="You have mastered every fraction topic in FracTutor!")
            self.lbl_concept.config(text="All done")
            self.lbl_level.config(text="")
            self.btn_submit.state(["disabled"])
        else:
            ex = self.rec.exercise
            self.lbl_concept.config(text=self.kb.concepts[ex.concept].label)
            self.lbl_level.config(text="Level " + "★" * ex.difficulty + "☆" * (3 - ex.difficulty))
            self.lbl_question.config(text=ex.question)
            self._fb("Take your time. Use Hint if you get stuck.\n", "muted")
        self.lbl_why.config(text="\n".join("• " + r for r in self.rec.reasons))
        self.entry.focus_set()
        self.refresh_all()

    def _fb(self, text: str, tag: str = "", clear: bool = False):
        if clear:
            self.txt_feedback.delete("1.0", "end")
        self.txt_feedback.insert("end", text, tag)
        self.txt_feedback.see("end")

    def submit(self):
        if not self.rec or not self.rec.exercise or self.answered:
            return
        ex = self.rec.exercise
        text = self.entry.get()
        d = check_answer(ex, text, self.kb.misconceptions)
        self.last_answer = text
        if d.status in ("invalid", "format"):
            self._fb(d.nudge + "\n", "warn", clear=True)
            return
        badges = self.learner.record(ex.id, ex.concept, text, d.status, self.hints_used, d.misconceptions,
                                     ex.misconceptions, self.kb.concepts[ex.concept].label)
        self.store.save(self.learner)
        self.last_misconceptions = d.misconceptions
        if d.is_correct:
            self.answered = True
            self.entry.state(["disabled"])
            self.btn_submit.state(["disabled"])
            self._fb("✓ Correct!  ", "ok", clear=True)
            self.txt_feedback.insert("end", f"+{10 + (5 if self.hints_used == 0 else 0)} XP\n", "bold")
            if d.nudge:
                self._fb(d.nudge + "\n", "warn")
            self._fb("Solution: " + self.ped.worked_solution(ex) + "\n", "muted")
        else:
            self._fb("✗ Not quite - have another go.\n", "bad", clear=True)
            if d.misconceptions:
                for m in d.misconceptions:
                    mis = self.kb.misconceptions[m]
                    self._fb(f"Diagnosed: {mis.label}. ", "bold")
                    self._fb(mis.feedback + "\n")
                self._fb("FracTutor will add some review of this idea to your path.\n", "muted")
            else:
                self._fb(self.ped.generic_feedback(ex) + "\n")
            self.entry.select_range(0, "end")
        for b in badges:
            self._fb(f"★ New badge - {b}\n", "ok")
        self.refresh_all()

    def show_hint(self):
        if not self.rec or not self.rec.exercise:
            return
        self.hints_used += 1
        self._fb(f"Hint {self.hints_used}: {self.ped.hint(self.rec.exercise, self.hints_used)}\n", "warn")

    def ask_ai(self):
        if not self.rec or not self.rec.exercise:
            return
        ex = self.rec.exercise
        c = self.kb.concepts[ex.concept]
        fb = self.ped.feedback_for(self.last_misconceptions)
        self._fb("FracBot is thinking…\n", "muted")

        def work():
            reply = None
            if llm_helper.is_online():
                reply = llm_helper.ask(llm_helper.build_prompt(ex.question, self.last_answer, c.label,
                                                               c.description, c.worked_example, fb))
            source = "FracBot (LLM, grounded in ontology)" if reply else "FracBot (offline, from ontology)"
            reply = reply or llm_helper.offline_explanation(c.label, c.description, c.worked_example, fb)
            self._ui_queue.put(lambda: self._fb(f"{source}: {reply}\n", "ai"))
        threading.Thread(target=work, daemon=True).start()

    def run_reasoner(self):
        self.txt_reason.delete("1.0", "end")
        self.txt_reason.insert("end", "Asserting your profile as OWL individuals and running HermiT…\n")

        def work():
            try:
                res = self.kb.reason_about_learner(self.learner.nickname, list(self.learner.active_misconceptions),
                                                   self.learner.mastered_concepts())
            except Exception:
                res = {"reasoner_ok": False, "needs_review": [], "recommended": [], "classes": []}
            self._ui_queue.put(lambda: self._show_reasoning(res))
        threading.Thread(target=work, daemon=True).start()

    def _show_reasoning(self, res: dict):
        lab = lambda c: self.kb.concepts[c].label if c in self.kb.concepts else c  # noqa: E731
        t = self.txt_reason
        t.delete("1.0", "end")
        if not res["reasoner_ok"]:
            t.insert("end", "Reasoner unavailable (is Java installed?). The tutor still uses its Python rules.\n")
            return
        t.insert("end", f"Inferred classes: {', '.join(res['classes']) or 'Learner'}\n")
        t.insert("end", "needsReview (SWRL R1): " + (", ".join(lab(c) for c in res["needs_review"]) or "none")
                 + "\n")
        t.insert("end", "recommendedExercise (SWRL R2): " + (", ".join(res["recommended"]) or "none") + "\n")
        if not res["needs_review"]:
            t.insert("end", "No active misconceptions - nothing to remediate.\n")

    def delete_data(self):
        if messagebox.askyesno("Delete data", f"Delete all saved progress for '{self.learner.nickname}'?"):
            self.store.delete(self.learner.nickname)
            self.learner = LearnerState(self.learner.nickname)
            self.next_question()

    # ------------------------------------------------------------------ refresh/drawing
    def refresh_all(self):
        L = self.learner
        self.lbl_stats.config(text=f"👤 {L.nickname}     ⭐ {L.xp} XP     🔥 streak {L.streak}")
        for cid, (icon, name, bar) in self.path_rows.items():
            state = self.ped.concept_state(L, cid)
            icon.config(text=STATE_ICON[state], fg=STATE_COL[state])
            current = self.rec and self.rec.concept == cid
            name.config(fg=C_TEXT if state != "locked" else C_MUTED,
                        font=(FONT, 9, "bold") if current else (FONT, 9))
            bar.config(style=f"{state}.Horizontal.TProgressbar", value=L.p(cid))
        self.draw_dashboard()
        self.draw_map()

    def draw_dashboard(self):
        L = self.learner
        graded = [a for a in L.attempts if a.status in ("correct", "incorrect")]
        self.lbl_dash_stats.config(
            text=f"Questions answered: {len(graded)}     Accuracy: {L.accuracy():.0%}     "
                 f"Concepts mastered: {len(L.mastered_concepts())}/{len(self.kb.concepts)}     "
                 f"XP: {L.xp}     Best streak: {L.best_streak}")
        cv = self.cv_mastery
        cv.delete("all")
        w = max(cv.winfo_width(), 820)
        x0, bw = 330, w - 380
        cv.create_text(0, 10, text="Estimated mastery (Bayesian Knowledge Tracing)", anchor="w",
                       font=(FONT, 11, "bold"), fill=C_TEXT)
        for i, c in enumerate(self.kb.concepts_in_order()):
            y = 36 + i * 29
            p = L.p(c.id)
            state = self.ped.concept_state(L, c.id)
            cv.create_text(x0 - 10, y + 9, text=c.label, anchor="e", font=(FONT, 9), fill=C_TEXT)
            cv.create_rectangle(x0, y, x0 + bw, y + 18, fill="#E9EBF2", outline="")
            cv.create_rectangle(x0, y, x0 + bw * p, y + 18, fill=STATE_COL[state], outline="")
            cv.create_text(x0 + bw + 8, y + 9, text=f"{p:.0%}", anchor="w", font=(FONT, 9, "bold"), fill=C_TEXT)
        tx = x0 + bw * MASTERY_THRESHOLD
        cv.create_line(tx, 30, tx, 36 + len(self.kb.concepts) * 29, dash=(4, 3), fill=C_BAD)
        cv.create_text(tx, 30, text=f"mastery {MASTERY_THRESHOLD:.0%}", anchor="s", font=(FONT, 8), fill=C_BAD)
        self.tv_mis.delete(*self.tv_mis.get_children())
        for m, n in sorted(L.misconceptions.items(), key=lambda kv: -kv[1]):
            status = "active (review)" if m in L.active_misconceptions else "resolved ✓"
            self.tv_mis.insert("", "end", text=self.kb.misconceptions[m].label, values=(n, status))
        self.lbl_badges.config(text="Badges: " + ("   ★ ".join([""] + L.badges) if L.badges else "none yet - keep going!"))

    def _depths(self) -> Dict[str, int]:
        memo: Dict[str, int] = {}

        def depth(cid):
            if cid not in memo:
                ps = self.kb.concepts[cid].direct_prereqs
                memo[cid] = 0 if not ps else 1 + max(depth(p) for p in ps)
            return memo[cid]
        for c in self.kb.concepts:
            depth(c)
        return memo

    def draw_map(self):
        cv = self.cv_map
        cv.delete("all")
        W, H = max(cv.winfo_width(), 800), max(cv.winfo_height(), 500)
        depths = self._depths()
        cols: Dict[int, List[str]] = {}
        for c in self.kb.concepts_in_order():
            cols.setdefault(depths[c.id], []).append(c.id)
        ncol = max(cols) + 1
        pos = {}
        bw, bh = 150, 62
        for d, ids in cols.items():
            x = 30 + d * (W - 60 - bw) / max(ncol - 1, 1)
            for i, cid in enumerate(ids):
                y = (i + 1) * H / (len(ids) + 1) - bh / 2
                pos[cid] = (x, y)
        for cid, c in self.kb.concepts.items():
            for p in c.direct_prereqs:
                x1, y1 = pos[p]
                x2, y2 = pos[cid]
                cv.create_line(x1 + bw, y1 + bh / 2, x2, y2 + bh / 2, arrow="last", fill="#9AA0B4", width=2,
                               smooth=True)
        for cid, (x, y) in pos.items():
            state = self.ped.concept_state(self.learner, cid)
            col = STATE_COL[state]
            current = self.rec and self.rec.concept == cid
            cv.create_rectangle(x, y, x + bw, y + bh, fill="white", outline=col, width=4 if current else 2)
            cv.create_rectangle(x, y + bh - 7, x + bw * self.learner.p(cid), y + bh, fill=col, outline="")
            cv.create_text(x + bw / 2, y + 24, text=f"{STATE_ICON[state]} {self.kb.concepts[cid].label}",
                           width=bw - 10, font=(FONT, 9, "bold"), fill=C_TEXT, justify="center")
            types = [t for t in self.kb.concepts[cid].inferred_types if t in ("KeystoneConcept", "AdvancedConcept")]
            if types:
                cv.create_text(x + bw / 2, y + bh + 9, text=" · ".join(types), font=(FONT, 7), fill=C_MUTED)

    def show_individual(self, _event=None):
        sel = self.tv_onto.selection()
        if not sel or "/" not in sel[0]:
            return
        name = sel[0].split("/", 1)[1]
        ind = self.kb.onto[name]
        lines = [f"Individual: {name}", f"Types: {', '.join(self.kb._types(ind))}", ""]
        for prop in ind.get_properties():
            vals = prop[ind]
            vals = [getattr(v, "name", v) for v in vals]
            lines.append(f"{prop.name}:")
            for v in vals:
                lines.append(f"    {v}")
        if name in self.kb.concepts:
            lines += ["", "All prerequisites (transitive, inferred):",
                      "    " + (", ".join(self.kb.concepts[name].all_prereqs) or "none")]
        self.txt_onto.delete("1.0", "end")
        self.txt_onto.insert("end", "\n".join(lines))


def main(argv=None):
    ap = argparse.ArgumentParser(description="FracTutor - ontology-driven fractions tutor")
    ap.add_argument("--learner", help="nickname (skips the login dialog)")
    ap.add_argument("--no-reasoner", action="store_true", help="skip HermiT at start-up")
    args = ap.parse_args(argv)

    root = tk.Tk()
    root.title("FracTutor - Intelligent Tutoring System for Fractions")
    root.geometry("1280x800")
    root.minsize(1100, 720)
    splash = tk.Label(root, text="Loading ontology and running the HermiT reasoner…", font=(FONT, 14),
                      bg=C_BG, fg=C_TEXT)
    splash.pack(expand=True, fill="both")
    root.update()
    kb = OntologyService(use_reasoner=not args.no_reasoner)
    store = LearnerStore(DATA_FILE)
    splash.destroy()
    name = args.learner
    if not name:
        dlg = LoginDialog(root, store)
        root.wait_window(dlg)
        name = dlg.result
        if not name:
            root.destroy()
            return
    FracTutorApp(root, kb, store.load(name), store)
    root.mainloop()


if __name__ == "__main__":
    main()
