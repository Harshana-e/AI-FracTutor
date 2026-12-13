"""Answer checking and buggy-rule misconception diagnosis."""
import pytest
from fractutor.diagnosis import check_answer

CASES = [
    ("Ex01", "8/3", "incorrect", ["NotationReversed"]),
    ("Ex04", "4/5", "incorrect", ["PartToPartConfusion"]),
    ("Ex07", "11", "incorrect", ["AdditiveEquivalence"]),
    ("Ex11", "6/9", "incorrect", ["NotFullySimplified"]),
    ("Ex14", "<", "incorrect", ["WholeNumberBias"]),
    ("Ex16", ">", "incorrect", ["WholeNumberBias"]),
    ("Ex17", "3/10", "incorrect", ["AddAcross"]),
    ("Ex22", "3/7", "incorrect", ["AddAcross"]),
    ("Ex22", "3/12", "incorrect", ["DenominatorOnlyConversion"]),
    ("Ex26", "3/4", "incorrect", ["MixedAddWhole"]),
    ("Ex29", "3/2", "incorrect", ["CrossMultiplication"]),
    ("Ex31", "6/10", "incorrect", ["MultiplyWholeBoth"]),
    ("Ex33", "1/2", "incorrect", ["InvertFirstFraction"]),
    ("Ex33", "1/8", "incorrect", ["NoInversion"]),
    ("Ex22", "5/12", "incorrect", []),          # wrong, but no known pattern
]


@pytest.mark.parametrize("eid,ans,status,mis", CASES)
def test_misconception_detection(kb, eid, ans, status, mis):
    d = check_answer(kb.exercises[eid], ans, kb.misconceptions)
    assert d.status == status and sorted(d.misconceptions) == sorted(mis)


@pytest.mark.parametrize("eid,ans", [("Ex24", "29/24"), ("Ex24", "1 5/24"), ("Ex19", "3/4"), ("Ex19", "6/8"),
                                     ("Ex33", "2"), ("Ex33", "2/1"), ("Ex15", "="), ("Ex25", "2 1/3"),
                                     ("Ex05", " 2 "), ("Ex31", "1 1/5")])
def test_equivalent_correct_forms_accepted(kb, eid, ans):
    assert check_answer(kb.exercises[eid], ans, kb.misconceptions).is_correct


def test_unsimplified_answer_gets_nudge(kb):
    d = check_answer(kb.exercises["Ex19"], "6/8", kb.misconceptions)
    assert d.is_correct and "simplify" in d.nudge.lower()


@pytest.mark.parametrize("ans", ["", "abc", "3/0", "1//2", "three"])
def test_invalid_input_is_rejected_gracefully(kb, ans):
    assert check_answer(kb.exercises["Ex17"], ans, kb.misconceptions).status == "invalid"


def test_right_value_wrong_format_not_penalised(kb):
    assert check_answer(kb.exercises["Ex25"], "7/3", kb.misconceptions).status == "format"
    assert check_answer(kb.exercises["Ex26"], "2 1/4", kb.misconceptions).status == "format"


def test_buggy_rules_never_flag_correct_answers(kb):
    for ex in kb.exercises.values():
        d = check_answer(ex, ex.answer, kb.misconceptions)
        assert d.is_correct and not d.misconceptions, ex.id
