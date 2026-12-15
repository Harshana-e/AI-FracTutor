# FracTutor – an ontology-driven Intelligent Tutoring System for fractions

COM7032M Artificial Intelligence Concepts – ITS prototype. Domain: fraction arithmetic for
Key Stage 3 learners (ages 11–14).

## What is in this folder

| Path | Contents |
|---|---|
| `ontology/fractutor.owl` | The domain ontology (OWL 2, RDF/XML). Open it in **Protégé 5.6+**. |
| `ontology/build_ontology.py` | Reproducible source of the ontology content (regenerates the .owl). |
| `fractutor/` | Python application: ontology service, diagnosis, learner model, pedagogy, LLM helper, Tkinter UI. |
| `tests/` | 53 automated tests (pytest) – ontology integrity, reasoning, diagnosis, pedagogy. |
| `simulate.py` | Simulated-learner evaluation (adaptive policy vs fixed worksheet). |
| `docs/` | Screenshots, figures and the screenshot/walkthrough script. |

## Requirements

* Python 3.10+ with Tkinter (Windows/macOS installers include it; on Ubuntu `sudo apt install python3-tk`)
* Java 8+ on the PATH (used by the HermiT reasoner bundled with Owlready2). Without Java the
tutor still runs and falls back to Python-side reasoning.

```bash
pip install -r requirements.txt
python run.py                      # opens the login window
python run.py --learner NICKNAME      # skip the login window
python -m pytest -q tests          # run the test suite
python simulate.py                 # re-run the simulation study
```

## Optional Generative-AI tutor (FracBot)

Set an API key before starting the app to let FracBot call a large language model with a
prompt grounded in ontology content:

```bash
export ANTHROPIC_API_KEY=...                 # Windows PowerShell: $env:ANTHROPIC_API_KEY="..."
export FRACTUTOR_LLM_MODEL=claude-sonnet-4-6 # optional, model name of your choice
```

Without a key, FracBot answers in offline mode using the concept description, worked example
and misconception feedback stored in the ontology.

## Opening the ontology in Protégé

1. File ▸ Open ▸ `ontology/fractutor.owl`.
2. Reasoner ▸ HermiT ▸ Start reasoner. Inferred classes (KeystoneConcept, AdvancedConcept,

   ChallengeExercise, DiagnosticExercise …) appear in the *Inferred* class hierarchy.
3. Select individual `DemoLearner` to see the SWRL inferences `needsReview` and

   `recommendedExercise` (Window ▸ Tabs ▸ SWRLTab shows the two rules).
4. If you edit the ontology in Protégé, save as RDF/XML. If you edit `build_ontology.py`

   instead, run `python ontology/build_ontology.py` to regenerate the file.

## Privacy

Only a nickname and learning data are stored, locally, in `data/learners.json`. The
“Delete my data” button removes a learner's record. Learner facts asserted for live
reasoning are removed from the ontology immediately afterwards.
