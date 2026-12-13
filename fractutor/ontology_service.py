"""Ontology access layer.

Loads fractutor.owl with Owlready2, runs the HermiT DL reasoner (which also
executes the SWRL rules) and exposes the knowledge base to the rest of the
application through SPARQL queries and small dataclasses.

If Java/HermiT is unavailable the service still works: it falls back to a
pure-Python transitive closure so that the tutor degrades gracefully instead
of crashing (reported via ``reasoner_status``).
"""
from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from owlready2 import World, sync_reasoner_hermit

DEFAULT_OWL = os.path.join(os.path.dirname(__file__), "..", "ontology", "fractutor.owl")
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
        self.world = World()
        self.onto = self.world.get_ontology("file://" + self.owl_path).load()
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
        from owlready2 import destroy_entity
        with self._lock:
            onto = self.onto
            safe = "Learner_" + "".join(ch for ch in nickname if ch.isalnum())[:30]
            with onto:
                learner = onto.Learner(safe)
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
                destroy_entity(learner)
            return result
