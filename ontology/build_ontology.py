"""Builds the FracTutor domain ontology (fractutor.owl).

The ontology was designed in Protégé and this script is the reproducible,
version-controlled record of its content: running it regenerates the OWL 2
(RDF/XML) file that Protégé opens directly.  Keeping the knowledge base as
code makes reviewing changes (git diff) and re-building after edits easy.

    python ontology/build_ontology.py
"""
from __future__ import annotations

import os
import sys

from owlready2 import (AllDifferent, AllDisjoint, ConstrainedDatatype, DataProperty,
                       FunctionalProperty, Imp, ObjectProperty, Thing, TransitiveProperty,
                       get_ontology, locstr)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fractutor.fraction_utils import solve  # noqa: E402

IRI = "http://www.semanticweb.org/fractutor/ontology"
OUT = os.path.join(os.path.dirname(__file__), "fractutor.owl")

# ---------------------------------------------------------------------------
# Knowledge acquired from the KS3 programme of study, textbooks and the
# fraction-misconception literature (see report, Section 4.3).
# ---------------------------------------------------------------------------
CONCEPTS = [
    # id, category, label, order, description, direct prerequisites
    ("FractionNotation", "RepresentationConcept", "Fraction notation", 1,
     "A fraction a/b describes a whole split into b equal parts, of which a are taken. "
     "The denominator (bottom) names the size of the parts; the numerator (top) counts them.", []),
    ("EquivalentFractions", "RepresentationConcept", "Equivalent fractions", 2,
     "Multiplying or dividing the numerator and the denominator by the same non-zero number "
     "gives an equivalent fraction with the same value, e.g. 3/4 = 9/12.", ["FractionNotation"]),
    ("SimplifyingFractions", "ConversionConcept", "Simplifying fractions", 3,
     "A fraction is in its simplest form when the numerator and denominator share no common "
     "factor other than 1. Divide both by their highest common factor (HCF).", ["EquivalentFractions"]),
    ("ComparingFractions", "ComparisonConcept", "Comparing fractions", 4,
     "To compare fractions, rewrite them with a common denominator (or as decimals) and compare "
     "the numerators. A larger denominator means smaller parts.", ["EquivalentFractions"]),
    ("AddSubtractLikeDenominators", "AdditiveOperationConcept", "Adding & subtracting (same denominator)", 5,
     "When denominators are equal the parts are the same size, so add or subtract the numerators "
     "and keep the denominator: 1/5 + 2/5 = 3/5.", ["FractionNotation"]),
    ("AddSubtractUnlikeDenominators", "AdditiveOperationConcept", "Adding & subtracting (different denominators)", 6,
     "Convert both fractions to equivalent fractions with a common denominator (ideally the lowest "
     "common multiple), then add or subtract the numerators.",
     ["AddSubtractLikeDenominators", "EquivalentFractions"]),
    ("MixedNumbers", "ConversionConcept", "Mixed numbers & improper fractions", 7,
     "An improper fraction (numerator ≥ denominator) can be written as a mixed number: "
     "7/3 = 2 1/3. To go back, multiply the whole number by the denominator and add the numerator.",
     ["FractionNotation"]),
    ("MultiplyingFractions", "MultiplicativeOperationConcept", "Multiplying fractions", 8,
     "Multiply numerator by numerator and denominator by denominator, then simplify: "
     "2/3 × 3/4 = 6/12 = 1/2. A whole number k can be written as k/1.", ["SimplifyingFractions"]),
    ("DividingFractions", "MultiplicativeOperationConcept", "Dividing fractions", 9,
     "Dividing by a fraction is the same as multiplying by its reciprocal: keep the first fraction, "
     "change ÷ to ×, flip the second fraction (KCF).", ["MultiplyingFractions"]),
]

MISCONCEPTIONS = [
    # id, label, rule, related concept, remediated by, feedback
    ("NotationReversed", "Numerator and denominator reversed", "NOTATION_REVERSED", "FractionNotation",
     "FractionNotation",
     "It looks as if the numerator and denominator have swapped places. The denominator (bottom) is the "
     "total number of equal parts; the numerator (top) is how many parts we are talking about."),
    ("PartToPartConfusion", "Part-to-part instead of part-to-whole", "PART_TO_PART", "FractionNotation",
     "FractionNotation",
     "You compared one part with the other part. A fraction compares a part with the WHOLE, so the "
     "denominator must be the total number of items."),
    ("AdditiveEquivalence", "Adding instead of multiplying for equivalence", "ADDITIVE_EQUIVALENCE",
     "EquivalentFractions", "EquivalentFractions",
     "It seems you added the same amount to the top and bottom. Equivalent fractions come from "
     "MULTIPLYING (or dividing) both by the same number."),
    ("NotFullySimplified", "Fraction not fully simplified", "NOT_SIMPLIFIED", "SimplifyingFractions",
     "SimplifyingFractions",
     "Your fraction is equivalent but not in its simplest form. Look for the highest common factor "
     "of the numerator and denominator and divide both by it."),
    ("WholeNumberBias", "Whole-number bias when comparing", "WHOLE_NUMBER_BIAS", "ComparingFractions",
     "EquivalentFractions",
     "Bigger numbers in a fraction do not always mean a bigger fraction. Rewrite both fractions with "
     "a common denominator before comparing."),
    ("AddAcross", "Adding numerators and denominators", "ADD_ACROSS", "AddSubtractLikeDenominators",
     "AddSubtractLikeDenominators",
     "You combined the denominators as well as the numerators. The denominator tells us the SIZE of "
     "the parts and stays the same once the parts match - only the numerators are added or subtracted."),
    ("DenominatorOnlyConversion", "Changing denominators without numerators", "DENOMINATOR_ONLY",
     "AddSubtractUnlikeDenominators", "EquivalentFractions",
     "You found a common denominator but did not change the numerators to match. Whatever you "
     "multiply the denominator by, you must multiply the numerator by as well."),
    ("MixedAddWhole", "Whole number added to numerator", "MIXED_ADD_WHOLE", "MixedNumbers", "MixedNumbers",
     "Each whole contains 'denominator' parts, so multiply the whole number by the denominator first, "
     "then add the numerator."),
    ("CrossMultiplication", "Cross-multiplying when multiplying", "CROSS_MULTIPLY", "MultiplyingFractions",
     "MultiplyingFractions",
     "When multiplying fractions we multiply straight across (top × top, bottom × bottom), not diagonally."),
    ("MultiplyWholeBoth", "Whole number multiplies numerator and denominator", "MULTIPLY_WHOLE_BOTH",
     "MultiplyingFractions", "MultiplyingFractions",
     "Multiplying both the numerator and denominator by the same number gives an EQUIVALENT fraction, "
     "not a bigger one. Write the whole number as k/1 and multiply straight across."),
    ("InvertFirstFraction", "Inverting the wrong fraction", "INVERT_FIRST", "DividingFractions",
     "DividingFractions",
     "You flipped the first fraction. Keep the first fraction, Change ÷ to ×, and Flip the SECOND one."),
    ("NoInversion", "Multiplying without inverting", "NO_INVERSION", "DividingFractions", "DividingFractions",
     "It looks like you multiplied instead of dividing. Dividing by a fraction means multiplying by its "
     "reciprocal - flip the second fraction first."),
]

OP_MISCONCEPTIONS = {
    "identify": ["NotationReversed", "PartToPartConfusion"],
    "equivalent": ["AdditiveEquivalence"],
    "simplify": ["NotFullySimplified"],
    "compare": ["WholeNumberBias"],
    "add_like": ["AddAcross"], "sub_like": ["AddAcross"],
    "add_unlike": ["AddAcross", "DenominatorOnlyConversion"],
    "sub_unlike": ["AddAcross", "DenominatorOnlyConversion"],
    "to_mixed": [], "to_improper": ["MixedAddWhole"],
    "mul": ["CrossMultiplication"], "mul_whole": ["CrossMultiplication", "MultiplyWholeBoth"],
    "div": ["InvertFirstFraction", "NoInversion"],
}

EXERCISES = [
    # id, concept, difficulty, operation, misconception-key, A, B, question text
    ("Ex01", "FractionNotation", 1, "identify", "identify", "3/8", "",
     "A pizza is cut into 8 equal slices and 3 slices are eaten. What fraction of the pizza is eaten?"),
    ("Ex02", "FractionNotation", 1, "identify", "identify", "2/5", "",
     "A chocolate bar has 5 equal pieces and 2 of them are shaded. What fraction is shaded?"),
    ("Ex03", "FractionNotation", 2, "identify", "identify", "7/12", "",
     "There are 12 pupils in a group and 7 of them walk to school. What fraction of the group walks to school?"),
    ("Ex04", "FractionNotation", 3, "identify", "identify", "4/9", "",
     "A bag holds 4 red counters and 5 blue counters. What fraction of all the counters are red?"),
    ("Ex05", "EquivalentFractions", 1, "equivalent", "equivalent", "1/2", "4",
     "Complete the equivalent fraction: 1/2 = ?/4. Type the missing numerator."),
    ("Ex06", "EquivalentFractions", 1, "equivalent", "equivalent", "2/3", "9",
     "Complete the equivalent fraction: 2/3 = ?/9. Type the missing numerator."),
    ("Ex07", "EquivalentFractions", 2, "equivalent", "equivalent", "3/4", "12",
     "Complete the equivalent fraction: 3/4 = ?/12. Type the missing numerator."),
    ("Ex08", "EquivalentFractions", 3, "equivalent", "equivalent", "5/6", "24",
     "Complete the equivalent fraction: 5/6 = ?/24. Type the missing numerator."),
    ("Ex09", "SimplifyingFractions", 1, "simplify", "simplify", "2/4", "",
     "Write 2/4 in its simplest form."),
    ("Ex10", "SimplifyingFractions", 2, "simplify", "simplify", "6/8", "",
     "Write 6/8 in its simplest form."),
    ("Ex11", "SimplifyingFractions", 2, "simplify", "simplify", "12/18", "",
     "Write 12/18 in its simplest form."),
    ("Ex12", "SimplifyingFractions", 3, "simplify", "simplify", "24/36", "",
     "Write 24/36 in its simplest form."),
    ("Ex13", "ComparingFractions", 1, "compare", "compare", "1/4", "3/4",
     "Which symbol makes this true? 1/4  ?  3/4   (type <, > or =)"),
    ("Ex14", "ComparingFractions", 2, "compare", "compare", "1/3", "1/5",
     "Which symbol makes this true? 1/3  ?  1/5   (type <, > or =)"),
    ("Ex15", "ComparingFractions", 2, "compare", "compare", "2/3", "4/6",
     "Which symbol makes this true? 2/3  ?  4/6   (type <, > or =)"),
    ("Ex16", "ComparingFractions", 3, "compare", "compare", "4/7", "3/5",
     "Which symbol makes this true? 4/7  ?  3/5   (type <, > or =)"),
    ("Ex17", "AddSubtractLikeDenominators", 1, "add", "add_like", "1/5", "2/5", "Calculate 1/5 + 2/5."),
    ("Ex18", "AddSubtractLikeDenominators", 1, "sub", "sub_like", "5/7", "2/7", "Calculate 5/7 − 2/7."),
    ("Ex19", "AddSubtractLikeDenominators", 2, "add", "add_like", "3/8", "3/8",
     "Calculate 3/8 + 3/8. Give your answer in its simplest form."),
    ("Ex20", "AddSubtractLikeDenominators", 3, "sub", "sub_like", "7/9", "1/9",
     "Calculate 7/9 − 1/9. Give your answer in its simplest form."),
    ("Ex21", "AddSubtractUnlikeDenominators", 1, "add", "add_unlike", "1/2", "1/4", "Calculate 1/2 + 1/4."),
    ("Ex22", "AddSubtractUnlikeDenominators", 2, "add", "add_unlike", "2/3", "1/4", "Calculate 2/3 + 1/4."),
    ("Ex23", "AddSubtractUnlikeDenominators", 2, "sub", "sub_unlike", "3/4", "1/3", "Calculate 3/4 − 1/3."),
    ("Ex24", "AddSubtractUnlikeDenominators", 3, "add", "add_unlike", "5/6", "3/8",
     "Calculate 5/6 + 3/8. You may give an improper fraction or a mixed number."),
    ("Ex25", "MixedNumbers", 1, "to_mixed", "to_mixed", "7/3", "",
     "Write 7/3 as a mixed number (e.g. type 1 2/5)."),
    ("Ex26", "MixedNumbers", 2, "to_improper", "to_improper", "2 1/4", "",
     "Write 2 1/4 as an improper fraction."),
    ("Ex27", "MixedNumbers", 2, "to_mixed", "to_mixed", "11/4", "",
     "Write 11/4 as a mixed number (e.g. type 1 2/5)."),
    ("Ex28", "MixedNumbers", 3, "to_improper", "to_improper", "3 2/5", "",
     "Write 3 2/5 as an improper fraction."),
    ("Ex29", "MultiplyingFractions", 1, "mul", "mul", "1/2", "1/3", "Calculate 1/2 × 1/3."),
    ("Ex30", "MultiplyingFractions", 2, "mul", "mul", "2/3", "3/4",
     "Calculate 2/3 × 3/4. Give your answer in its simplest form."),
    ("Ex31", "MultiplyingFractions", 2, "mul", "mul_whole", "3/5", "2", "Calculate 3/5 × 2."),
    ("Ex32", "MultiplyingFractions", 3, "mul", "mul", "4/9", "3/8",
     "Calculate 4/9 × 3/8. Give your answer in its simplest form."),
    ("Ex33", "DividingFractions", 1, "div", "div", "1/2", "1/4", "Calculate 1/2 ÷ 1/4."),
    ("Ex34", "DividingFractions", 2, "div", "div", "2/3", "1/6", "Calculate 2/3 ÷ 1/6."),
    ("Ex35", "DividingFractions", 2, "div", "div", "3/4", "2/5", "Calculate 3/4 ÷ 2/5."),
    ("Ex36", "DividingFractions", 3, "div", "div", "5/6", "10/9",
     "Calculate 5/6 ÷ 10/9. Give your answer in its simplest form."),
]

HINTS = {  # two progressive hints per concept: conceptual then procedural
    "FractionNotation": ["How many equal parts make the whole? That number goes on the bottom.",
                         "Write (parts we want) / (total number of equal parts)."],
    "EquivalentFractions": ["What did the denominator get multiplied by?",
                            "Multiply the numerator by the SAME number as the denominator."],
    "SimplifyingFractions": ["Is there a number that divides both the top and the bottom?",
                             "Find the highest common factor (HCF) and divide both numbers by it."],
    "ComparingFractions": ["Can you write both fractions with the same denominator?",
                           "Use a common denominator (e.g. multiply the two denominators), then compare numerators."],
    "AddSubtractLikeDenominators": ["The parts are the same size - does the denominator need to change?",
                                    "Add/subtract the numerators only, keep the denominator, then simplify."],
    "AddSubtractUnlikeDenominators": ["You can only add parts of the same size. What is a common denominator?",
                                      "Find the LCM of the denominators, convert BOTH fractions, then add the numerators."],
    "MixedNumbers": ["How many times does the denominator go into the numerator (or how many parts are in each whole)?",
                     "Improper→mixed: divide, the remainder is the new numerator. Mixed→improper: whole × denominator + numerator."],
    "MultiplyingFractions": ["Fractions are multiplied straight across.",
                             "Numerator × numerator over denominator × denominator; write whole numbers as k/1; simplify."],
    "DividingFractions": ["Remember KCF: Keep, Change, Flip.",
                          "Keep the first fraction, change ÷ to ×, flip the second fraction, then multiply and simplify."],
}

WORKED_EXAMPLES = {
    "FractionNotation": "A cake is cut into 6 equal pieces and 5 are eaten. Total parts = 6 (denominator), "
                        "parts eaten = 5 (numerator), so 5/6 was eaten.",
    "EquivalentFractions": "2/5 = ?/15. 5 × 3 = 15, so multiply the numerator by 3 as well: 2 × 3 = 6, giving 6/15.",
    "SimplifyingFractions": "Simplify 18/24. HCF(18, 24) = 6. 18 ÷ 6 = 3 and 24 ÷ 6 = 4, so 18/24 = 3/4.",
    "ComparingFractions": "Compare 2/3 and 3/5. Common denominator 15: 2/3 = 10/15, 3/5 = 9/15. 10 > 9 so 2/3 > 3/5.",
    "AddSubtractLikeDenominators": "2/9 + 4/9 = (2 + 4)/9 = 6/9 = 2/3.",
    "AddSubtractUnlikeDenominators": "1/3 + 1/4: LCM(3, 4) = 12. 1/3 = 4/12, 1/4 = 3/12. 4/12 + 3/12 = 7/12.",
    "MixedNumbers": "13/5: 13 ÷ 5 = 2 remainder 3, so 13/5 = 2 3/5. Back again: 2 × 5 + 3 = 13, giving 13/5.",
    "MultiplyingFractions": "3/4 × 2/5 = (3 × 2)/(4 × 5) = 6/20 = 3/10.",
    "DividingFractions": "3/5 ÷ 1/2 = 3/5 × 2/1 = 6/5 = 1 1/5.",
}


def build() -> str:
    onto = get_ontology(IRI + "#")
    with onto:
        # ---------------- class hierarchy ----------------
        class LearningConcept(Thing):
            comment = ["A unit of fraction knowledge that can be taught and assessed (a knowledge component)."]

        class RepresentationConcept(LearningConcept): pass
        class ComparisonConcept(LearningConcept): pass
        class ConversionConcept(LearningConcept): pass
        class OperationConcept(LearningConcept): pass
        class AdditiveOperationConcept(OperationConcept): pass
        class MultiplicativeOperationConcept(OperationConcept): pass

        class Exercise(Thing):
            comment = ["A free-response practice item that assesses exactly one learning concept."]

        class Misconception(Thing):
            comment = ["A systematic, documented error pattern ('buggy rule') in learners' fraction reasoning."]

        class LearningResource(Thing): pass
        class Hint(LearningResource): pass
        class WorkedExample(LearningResource): pass

        class Learner(Thing):
            comment = ["A pupil using the tutor. Only a nickname is stored (data minimisation)."]

        AllDisjoint([LearningConcept, Exercise, Misconception, LearningResource, Learner])
        AllDisjoint([RepresentationConcept, ComparisonConcept, ConversionConcept, OperationConcept])
        AllDisjoint([AdditiveOperationConcept, MultiplicativeOperationConcept])
        AllDisjoint([Hint, WorkedExample])

        # ---------------- object properties ----------------
        class hasPrerequisite(ObjectProperty, TransitiveProperty):
            domain, range = [LearningConcept], [LearningConcept]
            comment = ["Transitive: if C needs B and B needs A then C needs A."]

        class isPrerequisiteOf(ObjectProperty, TransitiveProperty):
            inverse_property = hasPrerequisite

        class hasDirectPrerequisite(hasPrerequisite):
            domain, range = [LearningConcept], [LearningConcept]
            comment = ["Asserted (simple) prerequisite link; a sub-property of the transitive hasPrerequisite."]

        class isDirectPrerequisiteOf(isPrerequisiteOf):
            inverse_property = hasDirectPrerequisite

        class assessesConcept(ObjectProperty, FunctionalProperty):
            domain, range = [Exercise], [LearningConcept]

        class isAssessedBy(ObjectProperty):
            inverse_property = assessesConcept

        class targetsMisconception(ObjectProperty):
            domain, range = [Exercise], [Misconception]
            comment = ["A wrong answer to this exercise can reveal the misconception."]

        class relatedToConcept(ObjectProperty):
            domain, range = [Misconception], [LearningConcept]

        class remediatedBy(ObjectProperty):
            domain, range = [Misconception], [LearningConcept]
            comment = ["The concept that should be revisited to repair the misconception."]

        class hasHint(ObjectProperty):
            domain, range = [LearningConcept], [Hint]

        class hasWorkedExample(ObjectProperty):
            domain, range = [LearningConcept], [WorkedExample]

        class hasMastered(ObjectProperty):
            domain, range = [Learner], [LearningConcept]

        class holdsMisconception(ObjectProperty):
            domain, range = [Learner], [Misconception]

        class needsReview(ObjectProperty):
            domain, range = [Learner], [LearningConcept]
            comment = ["Inferred by SWRL rule R1 from the learner's misconceptions."]

        class recommendedExercise(ObjectProperty):
            domain, range = [Learner], [Exercise]
            comment = ["Inferred by SWRL rule R2."]

        # ---------------- data properties ----------------
        class displayName(DataProperty, FunctionalProperty): range = [str]
        class description(DataProperty, FunctionalProperty): range = [str]
        class curriculumOrder(DataProperty, FunctionalProperty):
            domain, range = [LearningConcept], [int]
        class questionText(DataProperty, FunctionalProperty):
            domain, range = [Exercise], [str]
        class correctAnswer(DataProperty, FunctionalProperty):
            domain, range = [Exercise], [str]
        class difficultyLevel(DataProperty, FunctionalProperty):
            domain, range = [Exercise], [int]
        class operationType(DataProperty, FunctionalProperty):
            domain, range = [Exercise], [str]
        class operandA(DataProperty, FunctionalProperty):
            domain, range = [Exercise], [str]
        class operandB(DataProperty, FunctionalProperty):
            domain, range = [Exercise], [str]
        class diagnosticRule(DataProperty, FunctionalProperty):
            domain, range = [Misconception], [str]
        class feedbackText(DataProperty, FunctionalProperty):
            domain, range = [Misconception], [str]
        class hintText(DataProperty, FunctionalProperty):
            domain, range = [Hint], [str]
        class hintLevel(DataProperty, FunctionalProperty):
            domain, range = [Hint], [int]
        class explanationText(DataProperty, FunctionalProperty):
            domain, range = [WorkedExample], [str]

        # ---------------- axioms / restrictions ----------------
        Exercise.is_a += [assessesConcept.exactly(1, LearningConcept),
                          difficultyLevel.exactly(1, int),
                          questionText.some(str), correctAnswer.some(str)]
        Misconception.is_a += [relatedToConcept.some(LearningConcept),
                               remediatedBy.some(LearningConcept), diagnosticRule.some(str)]
        LearningConcept.is_a += [description.some(str), curriculumOrder.exactly(1, int)]
        OperationConcept.is_a += [hasDirectPrerequisite.some(LearningConcept)]

        # ---------------- defined (equivalent) classes for the reasoner ----------------
        class KeystoneConcept(LearningConcept):
            equivalent_to = [LearningConcept & isDirectPrerequisiteOf.min(2, LearningConcept)]
            comment = ["A concept that directly unlocks two or more others - teach it thoroughly."]

        class AdvancedConcept(LearningConcept):
            equivalent_to = [LearningConcept & hasPrerequisite.some(
                LearningConcept & hasPrerequisite.some(LearningConcept))]
            comment = ["A concept at least two prerequisite steps away from the foundations."]

        class IntroductoryExercise(Exercise):
            equivalent_to = [Exercise & difficultyLevel.some(ConstrainedDatatype(int, max_inclusive=1))]

        class ChallengeExercise(Exercise):
            equivalent_to = [Exercise & difficultyLevel.some(ConstrainedDatatype(int, min_inclusive=3))]

        class DiagnosticExercise(Exercise):
            equivalent_to = [Exercise & targetsMisconception.some(Misconception)]

        class OperationExercise(Exercise):
            equivalent_to = [Exercise & assessesConcept.some(OperationConcept)]

        class LearnerNeedingRemediation(Learner):
            equivalent_to = [Learner & holdsMisconception.some(Misconception)]

        # ---------------- SWRL rules ----------------
        r1 = Imp()
        r1.set_as_rule("Learner(?l), holdsMisconception(?l, ?m), remediatedBy(?m, ?c) -> needsReview(?l, ?c)")
        r1.comment = ["R1: a misconception triggers review of the concept that remediates it."]
        r2 = Imp()
        r2.set_as_rule("Learner(?l), needsReview(?l, ?c), assessesConcept(?e, ?c), "
                       "IntroductoryExercise(?e) -> recommendedExercise(?l, ?e)")
        r2.comment = ["R2: recommend introductory exercises for concepts under review."]

        # ---------------- individuals ----------------
        classes = {c.name: c for c in [RepresentationConcept, ComparisonConcept, ConversionConcept,
                                       AdditiveOperationConcept, MultiplicativeOperationConcept]}
        concept_ind = {}
        for cid, cat, label, order, desc, _ in CONCEPTS:
            ind = classes[cat](cid)
            ind.label = [locstr(label, lang="en")]
            ind.displayName, ind.description, ind.curriculumOrder = label, desc, order
            concept_ind[cid] = ind
        for cid, *_, prereqs in CONCEPTS:
            concept_ind[cid].hasDirectPrerequisite = [concept_ind[p] for p in prereqs]
        AllDifferent(list(concept_ind.values()))

        for cid, hints in HINTS.items():
            for level, text in enumerate(hints, start=1):
                h = Hint(f"Hint_{cid}_{level}")
                h.hintText, h.hintLevel = text, level
                concept_ind[cid].hasHint.append(h)
        for cid, text in WORKED_EXAMPLES.items():
            w = WorkedExample(f"WorkedExample_{cid}")
            w.explanationText = text
            concept_ind[cid].hasWorkedExample = [w]

        mis_ind = {}
        for mid, label, rule, related, remedy, feedback in MISCONCEPTIONS:
            m = Misconception(mid)
            m.label = [locstr(label, lang="en")]
            m.displayName, m.diagnosticRule, m.feedbackText = label, rule, feedback
            m.relatedToConcept = [concept_ind[related]]
            m.remediatedBy = [concept_ind[remedy]]
            mis_ind[mid] = m
        # AddAcross is also relevant to unlike denominators
        mis_ind["AddAcross"].relatedToConcept.append(concept_ind["AddSubtractUnlikeDenominators"])
        AllDifferent(list(mis_ind.values()))

        for eid, cid, diff, op, mkey, a, b, text in EXERCISES:
            e = Exercise(eid)
            e.questionText, e.difficultyLevel, e.operationType = text, diff, op
            e.operandA = a
            if b:
                e.operandB = b
            e.correctAnswer = solve(op, a, b)
            e.assessesConcept = concept_ind[cid]
            e.targetsMisconception = [mis_ind[m] for m in OP_MISCONCEPTIONS[mkey]]

        # a sample learner so the SWRL rules can be demonstrated inside Protégé
        demo = Learner("DemoLearner")
        demo.displayName = "Demo learner (sample individual)"
        demo.holdsMisconception = [mis_ind["AddAcross"]]
        demo.hasMastered = [concept_ind["FractionNotation"]]

    onto.metadata.comment.append(
        "FracTutor ontology - fraction arithmetic for Key Stage 3 learners (COM7032M ITS prototype).")
    onto.save(file=OUT, format="rdfxml")
    return OUT


if __name__ == "__main__":
    print("Saved", build())
