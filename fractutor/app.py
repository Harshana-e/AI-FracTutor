"""FracTutor desktop user interface (Tkinter).

Run with:  python run.py            (or)  python -m fractutor.app
"""
from __future__ import annotations

import argparse
import os
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Dict, List, Optional

from . import llm_helper
from .diagnosis import check_answer
from .learner_model import MASTERY_THRESHOLD, LearnerState, LearnerStore
from .ontology_service import OntologyService
from .pedagogy import Pedagogy, Recommendation

BASE = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATA_FILE = os.path.join(BASE, "data", "learners.json")

# colour palette (WCAG AA contrast against white)
C_BG, C_PANEL, C_ACCENT, C_TEXT = "#F4F6FB", "#FFFFFF", "#3B4CCA", "#1F2430"
C_OK, C_BAD, C_WARN, C_MUTED = "#1E7B45", "#B3261E", "#8A5A00", "#5F6577"
STATE_COL = {"mastered": "#2E9E5B", "ready": "#3B4CCA", "locked": "#A0A6B5"}
STATE_ICON = {"mastered": "✓", "ready": "▶", "locked": "⊘"}
FONT = "DejaVu Sans"


class LoginDialog(tk.Toplevel):
    def __init__(self, master, store: LearnerStore):
        super().__init__(master)
        self.title("Welcome to FracTutor")
        self.configure(bg=C_PANEL, padx=24, pady=20)
        self.resizable(False, False)
        self.result: Optional[str] = None
        tk.Label(self, text="FracTutor", font=(FONT, 22, "bold"), fg=C_ACCENT, bg=C_PANEL).pack(anchor="w")
        tk.Label(self, text="Your fractions coach. Pick your nickname or create a new one.",
                 font=(FONT, 11), bg=C_PANEL, fg=C_TEXT).pack(anchor="w", pady=(2, 12))
        self.var = tk.StringVar()
        names = store.nicknames()
        self.combo = ttk.Combobox(self, textvariable=self.var, values=names, font=(FONT, 12), width=28)
        self.combo.pack(anchor="w")
        if names:
            self.combo.current(0)
        tk.Label(self, text="Use a nickname only - please don't type your real full name.\n"
                            "Progress is stored on this computer and can be deleted at any time.",
                 font=(FONT, 9), bg=C_PANEL, fg=C_MUTED, justify="left").pack(anchor="w", pady=(8, 12))
        ttk.Button(self, text="Start learning", command=self._ok).pack(anchor="e")
        self.combo.bind("<Return>", lambda e: self._ok())
        self.combo.focus_set()
        self.transient(master)
        self.grab_set()

    def _ok(self):
        name = self.var.get().strip()
        if not name:
            messagebox.showwarning("FracTutor", "Please enter a nickname.", parent=self)
            return
        self.result = name[:30]
        self.destroy()


class FracTutorApp:
    def __init__(self, root: tk.Tk, kb: OntologyService, learner: LearnerState, store: LearnerStore):
        self.root, self.kb, self.learner, self.store = root, kb, learner, store
        self.ped = Pedagogy(kb)
        self.rec: Optional[Recommendation] = None
        self.hints_used = 0
        self.last_answer = ""
        self.last_misconceptions: List[str] = []
        self.answered = False
        self.focus: Optional[str] = None
        self._ui_queue: "queue.Queue" = queue.Queue()   # background threads -> Tk main thread
        self._build_style()
        self._build_layout()
        self.refresh_all()
        self.next_question()
        self._poll_queue()

    def _poll_queue(self):
        while not self._ui_queue.empty():
            self._ui_queue.get_nowait()()
        self.root.after(100, self._poll_queue)

    # ------------------------------------------------------------------ layout
    def _build_style(self):
        self.root.configure(bg=C_BG)
        st = ttk.Style(self.root)
        st.theme_use("clam")
        st.configure(".", font=(FONT, 10), background=C_BG, foreground=C_TEXT)
        st.configure("TNotebook", background=C_BG, borderwidth=0)
        st.configure("TNotebook.Tab", padding=(16, 8), font=(FONT, 10, "bold"))
        st.map("TNotebook.Tab", background=[("selected", C_PANEL)], foreground=[("selected", C_ACCENT)])
        st.configure("Accent.TButton", font=(FONT, 11, "bold"), foreground="white", background=C_ACCENT,
                     padding=(14, 8))
        st.map("Accent.TButton", background=[("active", "#2D3BA3"), ("disabled", "#9AA3E6")])
        st.configure("TButton", padding=(12, 7), font=(FONT, 10))
        st.configure("Treeview", rowheight=24, font=(FONT, 10))
        st.configure("Treeview.Heading", font=(FONT, 10, "bold"))
        for state, col in STATE_COL.items():
            st.configure(f"{state}.Horizontal.TProgressbar", troughcolor="#E3E6EF", background=col,
                         thickness=8, borderwidth=0)

    def _build_layout(self):
        # header
        hdr = tk.Frame(self.root, bg=C_ACCENT, padx=16, pady=10)
        hdr.pack(fill="x")
        tk.Label(hdr, text="FracTutor", font=(FONT, 18, "bold"), fg="white", bg=C_ACCENT).pack(side="left")
        tk.Label(hdr, text="  ontology-driven fractions tutor", font=(FONT, 10), fg="#D7DBFF",
                 bg=C_ACCENT).pack(side="left", pady=(6, 0))
        self.lbl_stats = tk.Label(hdr, font=(FONT, 11, "bold"), fg="white", bg=C_ACCENT)
        self.lbl_stats.pack(side="right")

        body = tk.Frame(self.root, bg=C_BG)
        body.pack(fill="both", expand=True, padx=12, pady=12)

        # left: learning path
        side = tk.Frame(body, bg=C_PANEL, padx=12, pady=12, width=300, highlightthickness=1,
                        highlightbackground="#E1E4EC")
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        tk.Label(side, text="Your learning path", font=(FONT, 12, "bold"), bg=C_PANEL, fg=C_TEXT).pack(anchor="w")
        tk.Label(side, text="Click a topic to practise it", font=(FONT, 9), bg=C_PANEL, fg=C_MUTED).pack(anchor="w")
        self.path_frame = tk.Frame(side, bg=C_PANEL)
        self.path_frame.pack(fill="x", pady=(8, 0))
        self.path_rows: Dict[str, tuple] = {}
        for c in self.kb.concepts_in_order():
            row = tk.Frame(self.path_frame, bg=C_PANEL, pady=4, cursor="hand2")
            row.pack(fill="x")
            icon = tk.Label(row, width=2, font=(FONT, 11, "bold"), bg=C_PANEL)
            icon.grid(row=0, column=0, rowspan=2, sticky="n")
            name = tk.Label(row, text=c.label, font=(FONT, 9), bg=C_PANEL, anchor="w", wraplength=230,
                            justify="left")
            name.grid(row=0, column=1, sticky="w")
            bar = ttk.Progressbar(row, length=230, maximum=1.0)
            bar.grid(row=1, column=1, sticky="w", pady=(2, 0))
            for w in (row, icon, name):
                w.bind("<Button-1>", lambda e, cid=c.id: self.choose_focus(cid))
            self.path_rows[c.id] = (icon, name, bar)
        tk.Label(side, text="✓ mastered   ▶ ready   ⊘ locked", font=(FONT, 9), bg=C_PANEL,
                 fg=C_MUTED).pack(anchor="w", pady=(10, 0))
        ttk.Button(side, text="Let the tutor choose", command=lambda: self.choose_focus(None)).pack(
            anchor="w", pady=(8, 0))

        # right: notebook
        self.nb = ttk.Notebook(body)
        self.nb.pack(side="left", fill="both", expand=True, padx=(12, 0))
        self.tab_learn = tk.Frame(self.nb, bg=C_PANEL, padx=20, pady=16)
        self.tab_dash = tk.Frame(self.nb, bg=C_PANEL, padx=20, pady=16)
        self.tab_map = tk.Frame(self.nb, bg=C_PANEL, padx=10, pady=10)
        self.tab_onto = tk.Frame(self.nb, bg=C_PANEL, padx=10, pady=10)
        self.nb.add(self.tab_learn, text="  Learn  ")
        self.nb.add(self.tab_dash, text="  Progress dashboard  ")
        self.nb.add(self.tab_map, text="  Concept map  ")
        self.nb.add(self.tab_onto, text="  Ontology explorer  ")
        self._build_learn_tab()
        self._build_dashboard_tab()
        self._build_map_tab()
        self._build_onto_tab()
        self.nb.bind("<<NotebookTabChanged>>", lambda e: self.root.after(60, self.refresh_all))

    def _build_learn_tab(self):
        t = self.tab_learn
        top = tk.Frame(t, bg=C_PANEL)
        top.pack(fill="x")
        self.lbl_concept = tk.Label(top, font=(FONT, 11, "bold"), fg=C_ACCENT, bg=C_PANEL)
        self.lbl_concept.pack(side="left")
        self.lbl_level = tk.Label(top, font=(FONT, 11), fg=C_WARN, bg=C_PANEL)
        self.lbl_level.pack(side="right")
        card = tk.Frame(t, bg="#EEF0FB", padx=18, pady=18)
        card.pack(fill="x", pady=(8, 10))
        self.lbl_question = tk.Label(card, font=(FONT, 15), bg="#EEF0FB", fg=C_TEXT, wraplength=760,
                                     justify="left", anchor="w")
        self.lbl_question.pack(fill="x")

        row = tk.Frame(t, bg=C_PANEL)
        row.pack(fill="x")
        tk.Label(row, text="Your answer:", font=(FONT, 11), bg=C_PANEL).pack(side="left")
        self.entry = ttk.Entry(row, font=(FONT, 14), width=14)
        self.entry.pack(side="left", padx=8)
        self.entry.bind("<Return>", lambda e: self.submit() if not self.answered else self.next_question())
        self.btn_submit = ttk.Button(row, text="Check answer", style="Accent.TButton", command=self.submit)
        self.btn_submit.pack(side="left", padx=4)
        ttk.Button(row, text="Hint", command=self.show_hint).pack(side="left", padx=4)
        ttk.Button(row, text="Ask FracBot (AI)", command=self.ask_ai).pack(side="left", padx=4)
        self.btn_next = ttk.Button(row, text="Next question →", command=self.next_question)
        self.btn_next.pack(side="right")
        tk.Label(t, text="Type fractions like 3/4, mixed numbers like 2 1/3, whole numbers, or <  >  =",
                 font=(FONT, 9), fg=C_MUTED, bg=C_PANEL).pack(anchor="w", pady=(4, 8))

        tk.Label(t, text="Feedback", font=(FONT, 11, "bold"), bg=C_PANEL).pack(anchor="w")
        self.txt_feedback = tk.Text(t, height=8, wrap="word", font=(FONT, 11), relief="flat", bg="#FAFAFC",
                                    padx=10, pady=8, highlightthickness=1, highlightbackground="#E1E4EC")
        self.txt_feedback.pack(fill="x")
        for tag, col in (("ok", C_OK), ("bad", C_BAD), ("warn", C_WARN), ("ai", "#5B2A86"), ("muted", C_MUTED)):
            self.txt_feedback.tag_configure(tag, foreground=col)
        self.txt_feedback.tag_configure("bold", font=(FONT, 11, "bold"))

        why = tk.LabelFrame(t, text=" Why this question?  (explainable recommendation) ", font=(FONT, 10, "bold"),
                            bg=C_PANEL, fg=C_TEXT, padx=10, pady=6)
        why.pack(fill="x", pady=(12, 0))
        self.lbl_why = tk.Label(why, font=(FONT, 10), bg=C_PANEL, fg=C_TEXT, justify="left", anchor="w",
                                wraplength=780)
        self.lbl_why.pack(fill="x")

    def _build_dashboard_tab(self):
        t = self.tab_dash
        self.lbl_dash_stats = tk.Label(t, font=(FONT, 11), bg=C_PANEL, fg=C_TEXT, justify="left")
        self.lbl_dash_stats.pack(anchor="w")
        self.cv_mastery = tk.Canvas(t, height=300, bg=C_PANEL, highlightthickness=0)
        self.cv_mastery.pack(fill="x", pady=(6, 6))
        low = tk.Frame(t, bg=C_PANEL)
        low.pack(fill="both", expand=True)
        left = tk.Frame(low, bg=C_PANEL)
        left.pack(side="left", fill="both", expand=True)
        tk.Label(left, text="Misconceptions detected", font=(FONT, 11, "bold"), bg=C_PANEL).pack(anchor="w")
        self.tv_mis = ttk.Treeview(left, columns=("times", "status"), height=6)
        self.tv_mis.heading("#0", text="Misconception")
        self.tv_mis.heading("times", text="Seen")
        self.tv_mis.heading("status", text="Status")
        self.tv_mis.column("#0", width=250)
        self.tv_mis.column("times", width=50, anchor="center")
        self.tv_mis.column("status", width=140, anchor="center")
        self.tv_mis.pack(fill="both", expand=True)
        right = tk.Frame(low, bg=C_PANEL, padx=12)
        right.pack(side="left", fill="both", expand=True)
        tk.Label(right, text="Semantic reasoning on your profile", font=(FONT, 11, "bold"),
                 bg=C_PANEL).pack(anchor="w")
        ttk.Button(right, text="Run HermiT + SWRL rules", command=self.run_reasoner).pack(anchor="w", pady=4)
        self.txt_reason = tk.Text(right, height=7, wrap="word", font=(FONT, 9), relief="flat", bg="#FAFAFC",
                                  highlightthickness=1, highlightbackground="#E1E4EC", padx=8, pady=6)
        self.txt_reason.pack(fill="both", expand=True)
        bot = tk.Frame(t, bg=C_PANEL)
        bot.pack(fill="x", pady=(8, 0))
        self.lbl_badges = tk.Label(bot, font=(FONT, 10), bg=C_PANEL, fg=C_OK, justify="left",
                                   wraplength=700, anchor="w")
        self.lbl_badges.pack(side="left", fill="x", expand=True)
        ttk.Button(bot, text="Delete my data", command=self.delete_data).pack(side="right")

    def _build_map_tab(self):
        tk.Label(self.tab_map, text="Prerequisite map inferred from the ontology (arrows point to what each "
                                    "topic unlocks)", font=(FONT, 10), bg=C_PANEL, fg=C_MUTED).pack(anchor="w")
        self.cv_map = tk.Canvas(self.tab_map, bg=C_PANEL, highlightthickness=0)
        self.cv_map.pack(fill="both", expand=True)
        self.cv_map.bind("<Configure>", lambda e: self.draw_map())

    def _build_onto_tab(self):
        t = self.tab_onto
        tk.Label(t, text=f"Reasoner: {self.kb.reasoner_status}", font=(FONT, 10), bg=C_PANEL,
                 fg=C_OK if "HermiT" in self.kb.reasoner_status else C_WARN).pack(anchor="w")
        pane = tk.PanedWindow(t, orient="horizontal", bg=C_PANEL, sashwidth=6)
        pane.pack(fill="both", expand=True, pady=(6, 0))
        self.tv_onto = ttk.Treeview(pane)
        self.tv_onto.heading("#0", text="Classes ▸ individuals (asserted + inferred)")
        pane.add(self.tv_onto, width=360)
        self.txt_onto = tk.Text(pane, wrap="word", font=("DejaVu Sans Mono", 10), relief="flat", bg="#FAFAFC",
                                padx=10, pady=8)
        pane.add(self.txt_onto)
        tree = self.kb.class_tree()

        def add(parent_iid, cls):
            iid = self.tv_onto.insert(parent_iid, "end", text=f"◆ {cls}", open=cls in ("Thing", "LearningConcept"))
            for sub in tree.get(cls, []):
                add(iid, sub)
            for ind in self.kb.instances_of(cls) if cls != "Thing" else []:
                direct = self._is_direct_instance(ind, cls, tree)
                if direct:
                    self.tv_onto.insert(iid, "end", iid=f"{cls}/{ind}", text=f"   • {ind}")
        add("", "Thing")
        self.tv_onto.bind("<<TreeviewSelect>>", self.show_individual)

    def _is_direct_instance(self, ind, cls, tree) -> bool:
        subs = tree.get(cls, [])
        # show defined-class membership too (inferred), but avoid repeating under every ancestor
        defined = {"KeystoneConcept", "AdvancedConcept", "IntroductoryExercise", "ChallengeExercise",
                   "DiagnosticExercise", "OperationExercise", "LearnerNeedingRemediation"}
        if cls in defined:
            return True
        return not any(ind in self.kb.instances_of(s) for s in subs if s not in defined)

    # ------------------------------------------------------------------ actions
    def choose_focus(self, cid: Optional[str]):
        self.focus = cid
        self.nb.select(self.tab_learn)
        self.next_question()

    def next_question(self):
        last = self.rec.exercise.id if self.rec and self.rec.exercise else None
        self.rec = self.ped.next_exercise(self.learner, focus=self.focus, last_exercise=last)
        if self.focus and self.rec.concept != self.focus:
            self.focus = None  # locked focus falls back to the tutor's choice
        self.hints_used, self.answered, self.last_answer, self.last_misconceptions = 0, False, "", []
        self.entry.state(["!disabled"])
        self.btn_submit.state(["!disabled"])
        self.entry.delete(0, "end")
        self.txt_feedback.delete("1.0", "end")
        if self.rec.finished:
            self.lbl_question.config(text="You have mastered every fraction topic in FracTutor!")
            self.lbl_concept.config(text="All done")
            self.lbl_level.config(text="")
            self.btn_submit.state(["disabled"])
        else:
            ex = self.rec.exercise
            self.lbl_concept.config(text=self.kb.concepts[ex.concept].label)
            self.lbl_level.config(text="Level " + "★" * ex.difficulty + "☆" * (3 - ex.difficulty))
            self.lbl_question.config(text=ex.question)
            self._fb("Take your time. Use Hint if you get stuck.\n", "muted")
        self.lbl_why.config(text="\n".join("• " + r for r in self.rec.reasons))
        self.entry.focus_set()
        self.refresh_all()

    def _fb(self, text: str, tag: str = "", clear: bool = False):
        if clear:
            self.txt_feedback.delete("1.0", "end")
        self.txt_feedback.insert("end", text, tag)
        self.txt_feedback.see("end")

    def submit(self):
        if not self.rec or not self.rec.exercise or self.answered:
            return
        ex = self.rec.exercise
        text = self.entry.get()
        d = check_answer(ex, text, self.kb.misconceptions)
        self.last_answer = text
        if d.status in ("invalid", "format"):
            self._fb(d.nudge + "\n", "warn", clear=True)
            return
        badges = self.learner.record(ex.id, ex.concept, text, d.status, self.hints_used, d.misconceptions,
                                     ex.misconceptions, self.kb.concepts[ex.concept].label)
        self.store.save(self.learner)
        self.last_misconceptions = d.misconceptions
        if d.is_correct:
            self.answered = True
            self.entry.state(["disabled"])
            self.btn_submit.state(["disabled"])
            self._fb("✓ Correct!  ", "ok", clear=True)
            self.txt_feedback.insert("end", f"+{10 + (5 if self.hints_used == 0 else 0)} XP\n", "bold")
            if d.nudge:
                self._fb(d.nudge + "\n", "warn")
            self._fb("Solution: " + self.ped.worked_solution(ex) + "\n", "muted")
        else:
            self._fb("✗ Not quite - have another go.\n", "bad", clear=True)
            if d.misconceptions:
                for m in d.misconceptions:
                    mis = self.kb.misconceptions[m]
                    self._fb(f"Diagnosed: {mis.label}. ", "bold")
                    self._fb(mis.feedback + "\n")
                self._fb("FracTutor will add some review of this idea to your path.\n", "muted")
            else:
                self._fb(self.ped.generic_feedback(ex) + "\n")
            self.entry.select_range(0, "end")
        for b in badges:
            self._fb(f"★ New badge - {b}\n", "ok")
        self.refresh_all()

    def show_hint(self):
        if not self.rec or not self.rec.exercise:
            return
        self.hints_used += 1
        self._fb(f"Hint {self.hints_used}: {self.ped.hint(self.rec.exercise, self.hints_used)}\n", "warn")

    def ask_ai(self):
        if not self.rec or not self.rec.exercise:
            return
        ex = self.rec.exercise
        c = self.kb.concepts[ex.concept]
        fb = self.ped.feedback_for(self.last_misconceptions)
        self._fb("FracBot is thinking…\n", "muted")

        def work():
            reply = None
            if llm_helper.is_online():
                reply = llm_helper.ask(llm_helper.build_prompt(ex.question, self.last_answer, c.label,
                                                               c.description, c.worked_example, fb))
            source = "FracBot (LLM, grounded in ontology)" if reply else "FracBot (offline, from ontology)"
            reply = reply or llm_helper.offline_explanation(c.label, c.description, c.worked_example, fb)
            self._ui_queue.put(lambda: self._fb(f"{source}: {reply}\n", "ai"))
        threading.Thread(target=work, daemon=True).start()

    def run_reasoner(self):
        self.txt_reason.delete("1.0", "end")
        self.txt_reason.insert("end", "Asserting your profile as OWL individuals and running HermiT…\n")

        def work():
            res = self.kb.reason_about_learner(self.learner.nickname, list(self.learner.active_misconceptions),
                                               self.learner.mastered_concepts())
            self._ui_queue.put(lambda: self._show_reasoning(res))
        threading.Thread(target=work, daemon=True).start()

    def _show_reasoning(self, res: dict):
        lab = lambda c: self.kb.concepts[c].label if c in self.kb.concepts else c  # noqa: E731
        t = self.txt_reason
        t.delete("1.0", "end")
        if not res["reasoner_ok"]:
            t.insert("end", "Reasoner unavailable (is Java installed?). The tutor still uses its Python rules.\n")
            return
        t.insert("end", f"Inferred classes: {', '.join(res['classes']) or 'Learner'}\n")
        t.insert("end", "needsReview (SWRL R1): " + (", ".join(lab(c) for c in res["needs_review"]) or "none")
                 + "\n")
        t.insert("end", "recommendedExercise (SWRL R2): " + (", ".join(res["recommended"]) or "none") + "\n")
        if not res["needs_review"]:
            t.insert("end", "No active misconceptions - nothing to remediate.\n")

    def delete_data(self):
        if messagebox.askyesno("Delete data", f"Delete all saved progress for '{self.learner.nickname}'?"):
            self.store.delete(self.learner.nickname)
            self.learner = LearnerState(self.learner.nickname)
            self.next_question()

    # ------------------------------------------------------------------ refresh/drawing
    def refresh_all(self):
        L = self.learner
        self.lbl_stats.config(text=f"👤 {L.nickname}     ⭐ {L.xp} XP     🔥 streak {L.streak}")
        for cid, (icon, name, bar) in self.path_rows.items():
            state = self.ped.concept_state(L, cid)
            icon.config(text=STATE_ICON[state], fg=STATE_COL[state])
            current = self.rec and self.rec.concept == cid
            name.config(fg=C_TEXT if state != "locked" else C_MUTED,
                        font=(FONT, 9, "bold") if current else (FONT, 9))
            bar.config(style=f"{state}.Horizontal.TProgressbar", value=L.p(cid))
        self.draw_dashboard()
        self.draw_map()

    def draw_dashboard(self):
        L = self.learner
        graded = [a for a in L.attempts if a.status in ("correct", "incorrect")]
        self.lbl_dash_stats.config(
            text=f"Questions answered: {len(graded)}     Accuracy: {L.accuracy():.0%}     "
                 f"Concepts mastered: {len(L.mastered_concepts())}/{len(self.kb.concepts)}     "
                 f"XP: {L.xp}     Best streak: {L.best_streak}")
        cv = self.cv_mastery
        cv.delete("all")
        w = max(cv.winfo_width(), 820)
        x0, bw = 330, w - 380
        cv.create_text(0, 10, text="Estimated mastery (Bayesian Knowledge Tracing)", anchor="w",
                       font=(FONT, 11, "bold"), fill=C_TEXT)
        for i, c in enumerate(self.kb.concepts_in_order()):
            y = 36 + i * 29
            p = L.p(c.id)
            state = self.ped.concept_state(L, c.id)
            cv.create_text(x0 - 10, y + 9, text=c.label, anchor="e", font=(FONT, 9), fill=C_TEXT)
            cv.create_rectangle(x0, y, x0 + bw, y + 18, fill="#E9EBF2", outline="")
            cv.create_rectangle(x0, y, x0 + bw * p, y + 18, fill=STATE_COL[state], outline="")
            cv.create_text(x0 + bw + 8, y + 9, text=f"{p:.0%}", anchor="w", font=(FONT, 9, "bold"), fill=C_TEXT)
        tx = x0 + bw * MASTERY_THRESHOLD
        cv.create_line(tx, 30, tx, 36 + len(self.kb.concepts) * 29, dash=(4, 3), fill=C_BAD)
        cv.create_text(tx, 30, text=f"mastery {MASTERY_THRESHOLD:.0%}", anchor="s", font=(FONT, 8), fill=C_BAD)
        self.tv_mis.delete(*self.tv_mis.get_children())
        for m, n in sorted(L.misconceptions.items(), key=lambda kv: -kv[1]):
            status = "active (review)" if m in L.active_misconceptions else "resolved ✓"
            self.tv_mis.insert("", "end", text=self.kb.misconceptions[m].label, values=(n, status))
        self.lbl_badges.config(text="Badges: " + ("   ★ ".join([""] + L.badges) if L.badges else "none yet - keep going!"))

    def _depths(self) -> Dict[str, int]:
        memo: Dict[str, int] = {}

        def depth(cid):
            if cid not in memo:
                ps = self.kb.concepts[cid].direct_prereqs
                memo[cid] = 0 if not ps else 1 + max(depth(p) for p in ps)
            return memo[cid]
        for c in self.kb.concepts:
            depth(c)
        return memo

    def draw_map(self):
        cv = self.cv_map
        cv.delete("all")
        W, H = max(cv.winfo_width(), 800), max(cv.winfo_height(), 500)
        depths = self._depths()
        cols: Dict[int, List[str]] = {}
        for c in self.kb.concepts_in_order():
            cols.setdefault(depths[c.id], []).append(c.id)
        ncol = max(cols) + 1
        pos = {}
        bw, bh = 150, 62
        for d, ids in cols.items():
            x = 30 + d * (W - 60 - bw) / max(ncol - 1, 1)
            for i, cid in enumerate(ids):
                y = (i + 1) * H / (len(ids) + 1) - bh / 2
                pos[cid] = (x, y)
        for cid, c in self.kb.concepts.items():
            for p in c.direct_prereqs:
                x1, y1 = pos[p]
                x2, y2 = pos[cid]
                cv.create_line(x1 + bw, y1 + bh / 2, x2, y2 + bh / 2, arrow="last", fill="#9AA0B4", width=2,
                               smooth=True)
        for cid, (x, y) in pos.items():
            state = self.ped.concept_state(self.learner, cid)
            col = STATE_COL[state]
            current = self.rec and self.rec.concept == cid
            cv.create_rectangle(x, y, x + bw, y + bh, fill="white", outline=col, width=4 if current else 2)
            cv.create_rectangle(x, y + bh - 7, x + bw * self.learner.p(cid), y + bh, fill=col, outline="")
            cv.create_text(x + bw / 2, y + 24, text=f"{STATE_ICON[state]} {self.kb.concepts[cid].label}",
                           width=bw - 10, font=(FONT, 9, "bold"), fill=C_TEXT, justify="center")
            types = [t for t in self.kb.concepts[cid].inferred_types if t in ("KeystoneConcept", "AdvancedConcept")]
            if types:
                cv.create_text(x + bw / 2, y + bh + 9, text=" · ".join(types), font=(FONT, 7), fill=C_MUTED)

    def show_individual(self, _event=None):
        sel = self.tv_onto.selection()
        if not sel or "/" not in sel[0]:
            return
        name = sel[0].split("/", 1)[1]
        ind = self.kb.onto[name]
        lines = [f"Individual: {name}", f"Types: {', '.join(self.kb._types(ind))}", ""]
        for prop in ind.get_properties():
            vals = prop[ind]
            vals = [getattr(v, "name", v) for v in vals]
            lines.append(f"{prop.name}:")
            for v in vals:
                lines.append(f"    {v}")
        if name in self.kb.concepts:
            lines += ["", "All prerequisites (transitive, inferred):",
                      "    " + (", ".join(self.kb.concepts[name].all_prereqs) or "none")]
        self.txt_onto.delete("1.0", "end")
        self.txt_onto.insert("end", "\n".join(lines))


def main(argv=None):
    ap = argparse.ArgumentParser(description="FracTutor - ontology-driven fractions tutor")
    ap.add_argument("--learner", help="nickname (skips the login dialog)")
    ap.add_argument("--no-reasoner", action="store_true", help="skip HermiT at start-up")
    args = ap.parse_args(argv)

    root = tk.Tk()
    root.title("FracTutor - Intelligent Tutoring System for Fractions")
    root.geometry("1280x800")
    root.minsize(1100, 720)
    splash = tk.Label(root, text="Loading ontology and running the HermiT reasoner…", font=(FONT, 14),
                      bg=C_BG, fg=C_TEXT)
    splash.pack(expand=True, fill="both")
    root.update()
    kb = OntologyService(use_reasoner=not args.no_reasoner)
    store = LearnerStore(DATA_FILE)
    splash.destroy()
    name = args.learner
    if not name:
        dlg = LoginDialog(root, store)
        root.wait_window(dlg)
        name = dlg.result
        if not name:
            root.destroy()
            return
    FracTutorApp(root, kb, store.load(name), store)
    root.mainloop()


if __name__ == "__main__":
    main()
