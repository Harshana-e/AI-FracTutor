"""Learner model (BKT) and adaptive pedagogical decisions."""
from fractutor.learner_model import MASTERY_THRESHOLD, LearnerState, LearnerStore, bkt_update
from fractutor.pedagogy import Pedagogy


def test_bkt_moves_in_right_direction():
    assert bkt_update(0.5, True) > 0.5
    assert bkt_update(0.5, False) < 0.5
    assert 0 < bkt_update(0.01, False) < 1 and 0 < bkt_update(0.99, True) <= 1


def test_hint_weakens_evidence():
    s1, s2 = LearnerState("a"), LearnerState("b")
    s1.record("Ex01", "FractionNotation", "3/8", "correct", 0, [], [])
    s2.record("Ex01", "FractionNotation", "3/8", "correct", 2, [], [])
    assert s1.p("FractionNotation") > s2.p("FractionNotation")


def test_new_learner_starts_with_foundation(kb):
    rec = Pedagogy(kb).next_exercise(LearnerState("new"))
    assert rec.concept == "FractionNotation" and rec.exercise.difficulty == 1
    assert any("foundation" in r for r in rec.reasons)


def test_locked_focus_is_explained_and_redirected(kb):
    rec = Pedagogy(kb).next_exercise(LearnerState("x"), focus="DividingFractions")
    assert rec.concept == "FractionNotation"
    assert any("locked" in r for r in rec.reasons)


def test_misconception_triggers_remediation(kb):
    ped, s = Pedagogy(kb), LearnerState("r")
    for c in ("FractionNotation", "EquivalentFractions"):
        s.mastery[c] = 0.99
    s.record("Ex14", "ComparingFractions", "<", "incorrect", 0, ["WholeNumberBias"], ["WholeNumberBias"])
    rec = ped.next_exercise(s)
    assert rec.concept == "EquivalentFractions"   # remediatedBy link in the ontology
    assert any("misconception" in r for r in rec.reasons)


def test_misconception_clears_after_correct_streak():
    s = LearnerState("c")
    s.record("Ex17", "AddSubtractLikeDenominators", "3/10", "incorrect", 0, ["AddAcross"], ["AddAcross"])
    assert "AddAcross" in s.active_misconceptions
    for e in ("Ex18", "Ex19"):
        s.record(e, "AddSubtractLikeDenominators", "x", "correct", 0, [], ["AddAcross"])
    assert "AddAcross" not in s.active_misconceptions and s.misconceptions["AddAcross"] == 1


def test_difficulty_rises_with_mastery(kb):
    ped = Pedagogy(kb)
    assert [ped.target_difficulty(p) for p in (0.2, 0.6, 0.9)] == [1, 2, 3]


def test_worked_solutions_for_every_exercise(kb):
    ped = Pedagogy(kb)
    for ex in kb.exercises.values():
        sol = ped.worked_solution(ex)
        assert ex.answer.split()[-1] in sol or ex.answer in sol, ex.id


def test_persistence_roundtrip(tmp_path):
    store = LearnerStore(str(tmp_path / "l.json"))
    s = LearnerState("Kiri")
    s.record("Ex01", "FractionNotation", "3/8", "correct", 0, [], [])
    store.save(s)
    s2 = store.load("Kiri")
    assert s2.p("FractionNotation") == s.p("FractionNotation") and len(s2.attempts) == 1
    store.delete("Kiri")
    assert "Kiri" not in store.nicknames()


def test_full_course_completes(kb):
    """A learner who always answers correctly eventually masters every concept."""
    ped, s = Pedagogy(kb), LearnerState("ace")
    for _ in range(200):
        rec = ped.next_exercise(s)
        if rec.finished:
            break
        ex = rec.exercise
        s.record(ex.id, ex.concept, ex.answer, "correct", 0, [], ex.misconceptions)
    assert rec.finished and all(s.p(c) >= MASTERY_THRESHOLD for c in kb.concepts)
