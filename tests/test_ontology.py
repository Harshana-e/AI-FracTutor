"""Ontology integrity and reasoning tests."""
from fractutor.fraction_utils import solve


def test_reasoner_ran_and_counts(kb):
    assert "HermiT" in kb.reasoner_status
    assert len(kb.concepts) == 9 and len(kb.exercises) == 36 and len(kb.misconceptions) == 12


def test_every_stored_answer_matches_solver(kb):
    for ex in kb.exercises.values():
        assert ex.answer == solve(ex.operation, ex.a, ex.b), ex.id


def test_each_concept_has_exercises_at_all_levels(kb):
    for cid in kb.concepts:
        levels = {e.difficulty for e in kb.exercises_for(cid)}
        assert levels == {1, 2, 3}, cid


def test_concepts_have_hints_and_worked_examples(kb):
    for c in kb.concepts.values():
        assert len(c.hints) == 2 and c.worked_example and c.description


def test_transitive_prerequisites_inferred(kb):
    assert set(kb.concepts["DividingFractions"].all_prereqs) == {
        "FractionNotation", "EquivalentFractions", "SimplifyingFractions", "MultiplyingFractions"}
    assert kb.concepts["FractionNotation"].all_prereqs == []


def test_prerequisite_graph_is_acyclic(kb):
    for cid, c in kb.concepts.items():
        assert cid not in c.all_prereqs


def test_defined_classes_classified_by_reasoner(kb):
    assert set(kb.instances_of("KeystoneConcept")) == {"FractionNotation", "EquivalentFractions"}
    assert "DividingFractions" in kb.instances_of("AdvancedConcept")
    assert "FractionNotation" not in kb.instances_of("AdvancedConcept")
    assert len(kb.instances_of("ChallengeExercise")) == 9
    assert len(kb.instances_of("IntroductoryExercise")) == 12
    # to_mixed items target no misconception, so they are not DiagnosticExercises
    assert "Ex25" not in kb.instances_of("DiagnosticExercise")
    assert len(kb.instances_of("DiagnosticExercise")) == 34


def test_every_misconception_is_targeted_and_remediated(kb):
    targeted = {m for e in kb.exercises.values() for m in e.misconceptions}
    assert targeted == set(kb.misconceptions)
    for m in kb.misconceptions.values():
        assert m.remediated_by and m.related and m.feedback


def test_swrl_rules_infer_review_and_recommendations(kb):
    res = kb.reason_about_learner("tester", ["WholeNumberBias"], ["FractionNotation"])
    assert res["reasoner_ok"]
    assert res["needs_review"] == ["EquivalentFractions"]
    assert set(res["recommended"]) == {"Ex05", "Ex06"}
    assert "LearnerNeedingRemediation" in res["classes"]
    # temporary individual must be removed (privacy: no learner data left in the ontology)
    assert kb.onto["Learner_tester"] is None


def test_learner_without_misconceptions_gets_no_review(kb):
    res = kb.reason_about_learner("clean", [], [])
    assert res["needs_review"] == [] and res["recommended"] == []
