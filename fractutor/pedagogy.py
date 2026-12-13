"""Pedagogical module: adaptive path planning, question selection, explanations.

Decisions are made from ontology knowledge (prerequisites, misconception
remediation links, exercise difficulty) combined with the learner model, and
every decision is returned together with a human-readable explanation so the
learner can see *why* a question was chosen (explainable AI / open learner model).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from .fraction_utils import OPERATION_SYMBOLS, fmt, fmt_mixed, parse_fraction, split_mixed, split_raw
from .learner_model import MASTERY_THRESHOLD, LearnerState
from .ontology_service import Exercise, OntologyService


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
            from math import gcd
            g = gcd(n, d)
            return f"HCF({n}, {d}) = {g}.  {n} ÷ {g} = {n // g},  {d} ÷ {g} = {d // g}  →  {ex.answer}."
        if op == "compare":
            (n1, d1), (n2, d2) = split_raw(a), split_raw(b)
            cd = d1 * d2 // __import__("math").gcd(d1, d2)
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
            from math import lcm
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


__all__ = ["Pedagogy", "Recommendation", "fmt"]
