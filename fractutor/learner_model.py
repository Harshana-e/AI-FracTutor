"""Learner model: Bayesian Knowledge Tracing + misconception log + gamification.

Bayesian Knowledge Tracing (Corbett and Anderson, 1994) keeps, for every
concept, the probability P(L) that the learner has mastered it, updating it
after each observed answer with four parameters (prior, learn, guess, slip).
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field
from typing import Dict, List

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
