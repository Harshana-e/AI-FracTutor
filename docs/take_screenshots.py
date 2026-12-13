"""Scripted UI walkthrough that saves screenshots (run under xvfb-run)."""
import os, subprocess, sys, time
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import tkinter as tk
from fractutor.app import FracTutorApp, LoginDialog
from fractutor.learner_model import LearnerStore
from fractutor.ontology_service import OntologyService

OUT = os.path.join(os.path.dirname(__file__), "screenshots")
os.makedirs(OUT, exist_ok=True)
store = LearnerStore("/tmp/ft_shots/learners.json")
kb = OntologyService()
root = tk.Tk(); root.geometry("1280x800+0+0")

def snap(name, wait=0.6):
    t = time.time()
    while time.time() - t < wait:
        root.update(); time.sleep(0.05)
    subprocess.run(["import", "-window", "root", "-crop", "1280x800+0+0", os.path.join(OUT, name)], check=True)
    print("saved", name)

# login dialog
dlg = LoginDialog(root, store); dlg.var.set("Amaya"); dlg.geometry("+380+260")
snap("01_login.png"); dlg.result = "Amaya"; dlg.destroy()

app = FracTutorApp(root, kb, store.load("Amaya"), store)
snap("02_first_question.png")
def answer(text):
    app.entry.delete(0, "end"); app.entry.insert(0, text); app.submit()
def solve_current():
    answer(app.rec.exercise.answer)
from fractutor.diagnosis import RULES
from fractutor.fraction_utils import fmt
n = 0
while app.ped.concept_state(app.learner, "AddSubtractUnlikeDenominators") == "locked" and n < 60:
    solve_current(); app.next_question(); n += 1   # tutor-chosen path, all correct
print("questions to unlock:", n)
app.choose_focus("AddSubtractUnlikeDenominators")
ex = app.rec.exercise
answer(fmt(RULES["DENOMINATOR_ONLY"](ex)))
app.show_hint()
snap("03_misconception_feedback.png")
app.ask_ai(); snap("04_fracbot_offline.png", wait=1.2)
app.focus = None
for _ in range(8):
    app.next_question(); solve_current()
app.choose_focus("ComparingFractions")
for _ in range(6):
    e = app.rec.exercise
    b = RULES["WHOLE_NUMBER_BIAS"](e)
    if b != e.answer:
        answer(b); break
    solve_current(); app.choose_focus("ComparingFractions")
app.focus = None
app.next_question()
snap("05_why_this_question.png")
app.nb.select(app.tab_dash); app.refresh_all(); snap("06_dashboard.png")
app.run_reasoner(); snap("07_reasoner.png", wait=4)
app.nb.select(app.tab_map); snap("08_concept_map.png", wait=1)
app.nb.select(app.tab_onto)
app.tv_onto.item(app.tv_onto.get_children()[0], open=True)
for iid in app.tv_onto.get_children(app.tv_onto.get_children()[0]):
    if "LearningConcept" in app.tv_onto.item(iid, "text"):
        app.tv_onto.item(iid, open=True)
        for sub in app.tv_onto.get_children(iid):
            if "KeystoneConcept" in app.tv_onto.item(sub, "text"):
                app.tv_onto.item(sub, open=True)
                kids = app.tv_onto.get_children(sub)
                if kids: app.tv_onto.selection_set(kids[-1]); app.tv_onto.see(kids[-1])
snap("09_ontology_explorer.png", wait=1)
root.destroy()
