"""Simulated-learner evaluation of FracTutor's adaptive policy.

Compares the adaptive tutor (BKT + ontology prerequisites + misconception
remediation) with a fixed worksheet that presents the 36 exercises in
curriculum order (and repeats them).  Simulated pupils follow a standard
knowledge-tracing generative model with individual parameters; this is an
*illustrative* evaluation of the pedagogical logic, not a substitute for a
classroom study (see report Section 4.8).

    python simulate.py            -> prints a summary and writes docs/simulation.json
"""
from __future__ import annotations

import json
import os
import random
import statistics as st

from fractutor.diagnosis import RULES, check_answer
from fractutor.fraction_utils import fmt
from fractutor.learner_model import LearnerState
from fractutor.ontology_service import OntologyService
from fractutor.pedagogy import Pedagogy

MAX_Q = 150


class SimPupil:
    def __init__(self, kb, rng):
        self.kb, self.rng = kb, rng
        self.learn = rng.uniform(0.10, 0.35)
        self.guess = rng.uniform(0.10, 0.25)
        self.slip = rng.uniform(0.05, 0.15)
        self.known = {c: False for c in kb.concepts}
        self.known["FractionNotation"] = rng.random() < 0.5         # some pupils arrive knowing the basics
        self.mis = set(rng.sample(sorted(kb.misconceptions), 2))     # two misconceptions each

    def answer(self, ex) -> str:
        if self.known[ex.concept] and self.rng.random() > self.slip:
            return ex.answer
        held = [m for m in ex.misconceptions if m in self.mis]
        if held and self.rng.random() < 0.7:
            pred = RULES[self.kb.misconceptions[held[0]].rule](ex)
            if isinstance(pred, str):
                return pred
            if isinstance(pred, tuple):
                return f"{pred[1]}/{pred[2]}"
            if pred is not None:
                return fmt(pred)
        if self.rng.random() < self.guess:
            return ex.answer
        return "999/1000"

    def learn_from(self, ex, targeted_feedback: bool, diagnosed):
        prereqs_ok = all(self.known[p] for p in self.kb.concepts[ex.concept].direct_prereqs)
        rate = self.learn if prereqs_ok else self.learn * 0.2
        blocked = any(m in self.mis for m in ex.misconceptions)
        if blocked:
            rate *= 0.3
        if not self.known[ex.concept] and self.rng.random() < rate:
            self.known[ex.concept] = True
        for m in diagnosed:
            if m in self.mis and self.rng.random() < (0.5 if targeted_feedback else 0.1):
                self.mis.discard(m)

    def n_known(self) -> int:
        return sum(self.known.values())


def run(policy: str, kb, seed: int):
    rng = random.Random(seed)
    pupil, ped, model = SimPupil(kb, rng), Pedagogy(kb), LearnerState("sim")
    worksheet = [e for c in kb.concepts_in_order() for e in kb.exercises_for(c.id)]
    curve, finished_at, last = [], None, None
    for q in range(MAX_Q):
        if policy == "adaptive":
            rec = ped.next_exercise(model, last_exercise=last)
            if rec.finished:
                curve += [pupil.n_known()] * (MAX_Q - q)
                finished_at = q
                break
            ex = rec.exercise
        else:
            ex = worksheet[q % len(worksheet)]
        last = ex.id
        ans = pupil.answer(ex)
        d = check_answer(ex, ans, kb.misconceptions)
        status = "correct" if d.is_correct else "incorrect"
        model.record(ex.id, ex.concept, ans, status, 0, d.misconceptions, ex.misconceptions)
        pupil.learn_from(ex, targeted_feedback=(policy == "adaptive"), diagnosed=d.misconceptions)
        curve.append(pupil.n_known())
    false_mastery = sum(1 for c in kb.concepts if model.is_mastered(c) and not pupil.known[c])
    tutor_mastered = sum(1 for c in kb.concepts if model.is_mastered(c))
    return {"curve": curve, "finished_at": finished_at, "false_mastery": false_mastery,
            "tutor_mastered": tutor_mastered, "all_known": pupil.n_known() == len(kb.concepts),
            "mis_left": len(pupil.mis)}


def main(n=300):
    kb = OntologyService(use_reasoner=False)
    out = {}
    for policy in ("adaptive", "worksheet"):
        runs = [run(policy, kb, seed) for seed in range(n)]
        curve = [st.mean(r["curve"][i] for r in runs) for i in range(MAX_Q)]
        fin = [r["finished_at"] for r in runs if r["finished_at"] is not None]
        out[policy] = {
            "mean_known_after_36": round(curve[35], 2), "mean_known_after_72": round(curve[71], 2),
            "mean_known_after_150": round(curve[-1], 2),
            "pct_all_known_150": round(100 * st.mean(r["all_known"] for r in runs), 1),
            "mean_misconceptions_left": round(st.mean(r["mis_left"] for r in runs), 2),
            "pct_finished": round(100 * len(fin) / n, 1),
            "median_questions_to_finish": st.median(fin) if fin else None,
            "false_mastery_per_learner": round(st.mean(r["false_mastery"] for r in runs), 3),
            "curve": [round(v, 3) for v in curve],
        }
    os.makedirs("docs", exist_ok=True)
    with open("docs/simulation.json", "w") as fh:
        json.dump(out, fh, indent=1)
    for p, r in out.items():
        print(p, {k: v for k, v in r.items() if k != "curve"})


if __name__ == "__main__":
    main()
