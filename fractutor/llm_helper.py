"""Optional Generative-AI tutor ("Ask FracBot").

When an ANTHROPIC_API_KEY environment variable is present the tutor sends a
*grounded* prompt - the exercise, the learner's answer, the concept
description and any misconception retrieved from the ontology - to a large
language model and asks for a short, Socratic explanation that must not give
the final answer away.  Grounding the LLM in ontology content reduces
hallucination and keeps it aligned with the curriculum.

Without a key (or if the request fails) an offline explanation is composed
from the same ontology content, so the feature never blocks the learner.
"""
from __future__ import annotations

import json
import os
import urllib.request
from typing import List, Optional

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
