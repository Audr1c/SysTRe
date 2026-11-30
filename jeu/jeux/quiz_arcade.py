#!/usr/bin/env python3
"""Arcade-style revision quiz for the SysTRe course (chapters 1 to 8).

Modes: Sprint, Survie, Revoir mes erreurs, one question from the coverage
panel, and "DS blanc": a timed draw shaped like the real DS (part I shared
resources and deadlock, part II scheduling, part III course questions), scored
per part, each mistake pointing to the game that trains it.

Usage:
    python3 quiz_arcade.py            # launch the game
    python3 quiz_arcade.py --selftest # check the bank and the logic (and the GUI if a display exists)

Pure standard library (tkinter). All UI text is in French.
"""

import json
import os
import random
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import questions as qbank  # noqa: E402
from ui_common import _TOKEN, Coverage, RichText  # noqa: E402

ERRORS_PATH = os.path.join(HERE, ".erreurs.json")

SPRINT_LENGTH = 10
SURVIVAL_LIVES = 3
REVIEW_MAX = 15
REVIEW_EXIT_STREAK = 2
TIMER_SECONDS = 20
CHAPTER_NAMES = {
    1: "Introduction",
    2: "Architectures",
    3: "Noyau temps réel",
    4: "Synchro & interblocage",
    5: "Mémoire & choix RTOS",
    6: "Linux temps réel",
    7: "Ordonnancement",
    8: "Ressources partagées",
}

# DS blanc: proportions of the real DS (2020-2021, 1 h): part I = shared resources
# and deadlock (ch. 4, protocols of ch. 8), part II = scheduling (ch. 7, with
# computations), part III = short course questions (Linux 6.4 to 6.8 first).
DS_PARTS = [
    ("I", "Partie I · Ressources partagées et interblocage", [("ch4", 4), ("ch8", 2)]),
    ("II", "Partie II · Ordonnancement", [("gen7", 2), ("ch7", 3)]),
    ("III", "Partie III · Questions de cours", [("ch6rt", 3), ("ch6", 1)]),
]
DS_SECONDS = 15 * 60


def game_for(chap):
    """Game that trains the notion of a course section (French text), or None."""
    parts = chap.split(".")
    major = int(parts[0])
    minor = int(parts[1]) if len(parts) > 1 else 0
    if major == 4:
        if minor <= 2:
            return "ds_vxworks.py (Lis le code comme au DS) ou course_cpt.py"
        if minor <= 4:
            return "semaphores.py (Le bon sémaphore)"
        return "ds_vxworks.py (Lis le code comme au DS) et interblocage.py"
    if major == 6:
        return "linux_sched.py (Qui tourne ?)" if minor <= 3 else None
    if major == 7:
        return "chrono_ordo.py (Construis le chronogramme)"
    if major == 8:
        return "ressources_ordo.py (Qui bloque qui ?)"
    return None


# ---------------------------------------------------------------------------
# Persistence of mistakes (simple spaced repetition)
# ---------------------------------------------------------------------------

class ErrorStore:
    """Mistakes saved as {question_id: {"weight", "streak", "misses", "chap"}}.

    A missed question gains weight (comes back more often). In review mode,
    two correct answers in a row remove it from the store.
    """

    def __init__(self, path):
        self.path = path
        self.data = {}
        self.load()

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                raw = json.load(f)
            self.data = raw if isinstance(raw, dict) else {}
        except (OSError, ValueError):
            self.data = {}

    def save(self):
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        except OSError:
            pass  # never crash the game because of the save file

    def weight(self, qid):
        entry = self.data.get(qid)
        return entry["weight"] if entry else 0

    def record_miss(self, question):
        entry = self.data.setdefault(question["id"], {"weight": 0, "streak": 0, "misses": 0,
                                                      "chap": question["chap"]})
        entry["weight"] = min(entry["weight"] + 2, 8)
        entry["streak"] = 0
        entry["misses"] += 1
        self.save()

    def record_hit(self, question, review):
        entry = self.data.get(question["id"])
        if entry is None:
            return False
        removed = False
        if review:
            entry["streak"] += 1
            if entry["streak"] >= REVIEW_EXIT_STREAK:
                del self.data[question["id"]]
                removed = True
        else:
            entry["weight"] = max(1, entry["weight"] - 1)
        self.save()
        return removed

    def ids(self):
        return list(self.data.keys())


# ---------------------------------------------------------------------------
# Game logic (no GUI here, so it can be tested headless)
# ---------------------------------------------------------------------------

class QuizEngine:
    MODES = ("sprint", "survie", "revoir", "seule", "ds")

    def __init__(self, errors, rng=None, cover=None):
        """cover(qid) -> "ok" | "ko" | None: coverage status, used to favour the
        questions never answered or failed in the normal draw."""
        self.errors = errors
        self.rng = rng or random.Random()
        self.cover = cover
        self.templates = {}
        for q in qbank.STATIC_QUESTIONS:
            d = dict(q)
            d["id"] = qbank._qid(q["q"])
            self.templates[d["id"]] = ("static", d)
        for g in qbank.GENERATORS:
            self.templates[g["key"]] = ("gen", g)
        self.mode = None
        self.current = None

    # -- helpers ---------------------------------------------------------
    def _chap(self, qid):
        kind, t = self.templates[qid]
        return int(t["chap"].split(".")[0])

    def _in_pool(self, qid, pool):
        kind, t = self.templates[qid]
        chap = t["chap"]
        major = int(chap.split(".")[0])
        minor = int(chap.split(".")[1]) if "." in chap else 0
        if pool == "gen7":
            return kind == "gen" and major == 7
        if pool == "ch6rt":
            return major == 6 and minor >= 4
        return major == int(pool[2:])

    def ds_draw(self):
        """Question ids of a DS blanc, part by part, and their part."""
        chosen, part_of = [], {}
        for part, _, pools in DS_PARTS:
            for pool, k in pools:
                ids = [i for i in self.templates if i not in part_of and self._in_pool(i, pool)]
                for qid in self._weighted_order(ids)[:k]:
                    chosen.append(qid)
                    part_of[qid] = part
        return chosen, part_of

    def _make(self, qid):
        kind, t = self.templates[qid]
        if kind == "gen":
            return qbank.instantiate_generator(t, self.rng)
        return dict(t)

    def _weighted_order(self, ids):
        """Weighted shuffle: questions with mistakes come first more often."""
        def key(qid):
            w = 1 + 3 * self.errors.weight(qid)
            if self.cover is not None and self.cover(qid) != "ok":
                w += 3
            return self.rng.random() ** (1.0 / w)
        return sorted(ids, key=key, reverse=True)

    def pool_ids(self, chapters, mode):
        chapters = set(chapters)
        if mode == "revoir":
            ids = [i for i in self.errors.ids() if i in self.templates]
        else:
            ids = list(self.templates)
        return [i for i in ids if self._chap(i) in chapters]

    # -- session ---------------------------------------------------------
    def case_ids(self):
        """Every question of the bank (stable ids), sorted by chapter, bank order inside."""
        ids = list(self.templates)
        return sorted(ids, key=lambda i: (self._chap(i), ids.index(i)))

    def start(self, mode, chapters, timed=False, only=None):
        """only: question id for the "seule" mode (one question, from the coverage panel)."""
        if mode not in self.MODES:
            raise ValueError(mode)
        self.mode = mode
        self.timed = timed
        self.part_of = {}
        if mode == "seule":
            ids = [only] if only in self.templates else []
            chapters = [self._chap(i) for i in ids]
        elif mode == "ds":
            ids, self.part_of = self.ds_draw()
            chapters = [self._chap(i) for i in ids]
        self.chapters = sorted(set(chapters))
        if mode not in ("seule", "ds"):
            ids = self.pool_ids(self.chapters, mode)
        if not ids:
            return False
        self.all_ids = ids
        order = list(ids) if mode == "ds" else self._weighted_order(ids)
        if mode == "sprint":
            order = order[:SPRINT_LENGTH]
        elif mode == "revoir":
            order = order[:REVIEW_MAX]
        self.queue = order
        self.total = len(order) if mode != "survie" else None
        self.index = 0
        self.score = 0
        self.combo = 0
        self.best_combo = 0
        self.lives = SURVIVAL_LIVES if mode == "survie" else None
        self.good = 0
        self.answered = 0
        self.removed = 0
        self.per_chap = {}  # chap -> [good, total]
        self.per_part = {p: [0, 0] for p, _, _ in DS_PARTS} if mode == "ds" else {}
        self.missed = []    # (question, chosen index) of the wrong answers
        self.unanswered = 0
        self.current = None
        return True

    def skip_rest(self):
        """DS blanc out of time: the remaining questions count as missed (not stored as errors)."""
        pending = self.queue[self.index:]
        if self.current is not None and not self.current_answered:
            pending = [self.current["id"]] + pending      # shown but not answered
        for qid in pending:
            part = self.part_of.get(qid)
            if part:
                self.per_part[part][1] += 1
            self.unanswered += 1
        self.index = len(self.queue)
        self.current = None

    def next_question(self):
        """Return the next question, or None when the session is over."""
        if self.is_over():
            self.current = None
            return None
        if self.mode == "survie" and self.index >= len(self.queue):
            self.queue = self._weighted_order(self.all_ids)
            self.index = 0
        qid = self.queue[self.index]
        self.index += 1
        self.current = self._make(qid)
        self.current_answered = False
        return self.current

    def answer(self, choice, time_left=None):
        """Grade the answer (choice = index, or -1 for a timeout).

        Returns a dict with the outcome, used by the GUI for feedback.
        """
        q = self.current
        self.current_answered = True
        right = qbank.correct_index(q)
        ok = choice == right
        self.answered += 1
        stats = self.per_chap.setdefault(qbank.chapter_of(q), [0, 0])
        stats[1] += 1
        part = self.part_of.get(q["id"])
        if part:
            self.per_part[part][1] += 1
            if ok:
                self.per_part[part][0] += 1
        if not ok:
            self.missed.append((q, choice))
        gained = 0
        removed = False
        if ok:
            self.good += 1
            stats[0] += 1
            self.combo += 1
            self.best_combo = max(self.best_combo, self.combo)
            gained = 100 + 20 * min(self.combo - 1, 10)
            if self.timed and time_left:
                gained += int(5 * time_left)
            self.score += gained
            removed = self.errors.record_hit(q, review=(self.mode == "revoir"))
            if removed:
                self.removed += 1
        else:
            self.combo = 0
            if self.lives is not None:
                self.lives -= 1
            self.errors.record_miss(q)
        return {"ok": ok, "right": right, "gained": gained, "combo": self.combo,
                "removed": removed, "explication": q["explication"]}

    def is_over(self):
        if self.mode == "survie":
            return self.lives <= 0
        return self.index >= len(self.queue)

    def progress(self):
        """Fraction in [0, 1] for the progress bar."""
        if self.mode == "survie":
            return self.lives / SURVIVAL_LIVES
        return self.index / max(1, len(self.queue))

    def weak_chapters(self):
        """Chapters sorted from weakest to strongest: [(chap, good, total)]."""
        rows = [(c, g, t) for c, (g, t) in self.per_chap.items()]
        rows.sort(key=lambda r: (r[1] / r[2], -r[2]))
        return rows


# ---------------------------------------------------------------------------
# Coverage cases: every question of the bank, grouped by chapter
# ---------------------------------------------------------------------------

def shorten(text, n):
    text = " ".join(text.split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def case_list(engine):
    """Coverage items {id, group, hidden, full} for every question of the bank."""
    items = []
    for qid in engine.case_ids():
        kind, t = engine.templates[qid]
        chap = engine._chap(qid)
        if kind == "gen":
            q = qbank.instantiate_generator(t, random.Random(0))
            what = "calcul" if q["type"] == "calcul" else "tirage"
            hidden = f"§{q['chap']} {what} : {shorten(q['q'], 50)}"
            full = f"§{q['chap']} {what} : {shorten(q['q'], 30)} → (valeurs tirées au hasard)"
        else:
            ans = t["choix"][qbank.correct_index(t)]
            hidden = f"§{t['chap']} {shorten(t['q'], 60)}"
            full = f"§{t['chap']} {shorten(t['q'], 30)} → {shorten(ans, 40)}"
        items.append(dict(id=qid, group=f"Ch. {chap} — {CHAPTER_NAMES[chap]}", hidden=hidden, full=full))
    return items


_SENT = __import__("re").compile(r"(?<=[.!?])\s+(?=[A-ZÀÂÉÈÊÎÔÙÛÇ«(])")


def as_bullets(text):
    """One short bullet per sentence of an explanation."""
    return "\n".join("- " + part for part in _SENT.split(text.strip()) if part)


def explanation_markup(question, ok):
    """'Réponse : …' line (when wrong) then the explanation as bullets."""
    text = question["explication"]
    if question["type"] == "vf":
        # "Vrai : …" / "Faux. …": the verdict is already given by the answer line
        m = __import__("re").match(r"(Vrai|Faux)\s*[.:,]\s*", text)
        if m and len(text) > m.end():
            text = text[m.end()].upper() + text[m.end() + 1:]
    bullets = as_bullets(text)
    if ok:
        return bullets
    right = question["choix"][qbank.correct_index(question)]
    right = right.replace("{", "(").replace("}", ")").replace("|", "/")
    return "{%s|Réponse : %s}\n%s" % (GOOD, right, bullets)


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------

BG = "#1e1f29"
PANEL = "#2a2c3a"
FG = "#f5f5f5"
MUTED = "#a0a4b8"
GOOD = "#2ecc71"
BAD = "#e74c3c"
GOLD = "#f1c40f"
ANSWER_COLORS = ["#3498db", "#e67e22", "#9b59b6", "#16a085"]
VF_COLORS = ["#27ae60", "#c0392b"]
LIST_W = 36                      # coverage list width (characters)


class Banner(RichText):
    """RichText that re-measures its height when its width changes."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._fit_w = 0
        self.bind("<Configure>", self._fit, add="+")

    def _fit(self, ev):
        if ev.width == self._fit_w:
            return
        self._fit_w = ev.width
        n = self.count("1.0", "end", "displaylines")
        n = n[0] if isinstance(n, tuple) else (n or 1)
        self.config(height=max(1, min(self.max_lines, n)))


def fit_panel(cov, list_w):
    """Narrow the coverage panel (keeps the window under 1280 px).
    Works around a layout quirk of ui_common.Coverage.build: the hint label
    "double-clic = rejouer ce cas" is packed side='bottom' AFTER the list, so it
    lands to the right of the scrollbar and widens the panel by ~150 px."""
    cov.listbox.config(width=list_w)
    for w in cov.body.winfo_children():
        if w.winfo_class() == "Label" and "double-clic" in str(w.cget("text")):
            w.pack_forget()
            w.pack(side="bottom", before=cov.listbox)
        elif w.winfo_class() == "Frame":
            for b in w.winfo_children():
                b.config(font=("Helvetica", 9))


def build_app():
    import tkinter as tk
    from tkinter import font as tkfont

    class QuizApp(tk.Tk):
        def __init__(self, errors_path=ERRORS_PATH, cover_path=None):
            super().__init__()
            self.title("SysTRe Arcade — révision ch. 1 à 8")
            self.configure(bg=BG)
            self.geometry("1240x800")       # room for the coverage panel (≤ 1280 px)
            self.minsize(900, 600)
            self.errors = ErrorStore(errors_path)
            self.engine = QuizEngine(self.errors, cover=lambda qid: self.cov.status.get(qid))
            self.cov = Coverage("quiz_arcade", case_list(self.engine), self.play_single)
            if cover_path:
                self.cov.path = cover_path
                self.cov._load()
            self.single_qid = None
            self.f_title = tkfont.Font(family="Helvetica", size=30, weight="bold")
            self.f_big = tkfont.Font(family="Helvetica", size=22, weight="bold")
            self.f_q = tkfont.Font(family="Helvetica", size=20)
            self.f_btn = tkfont.Font(family="Helvetica", size=17, weight="bold")
            self.f_txt = tkfont.Font(family="Helvetica", size=16)
            self.f_small = tkfont.Font(family="Helvetica", size=13)
            self.f_combo = tkfont.Font(family="Helvetica", size=20, weight="bold")
            self.chap_vars = {c: tk.BooleanVar(value=True) for c in CHAPTER_NAMES}
            self.timed_var = tk.BooleanVar(value=False)
            self.state = "home"
            self.timer_job = None
            self.ds_job = None
            self.ds_deadline = None
            self.anim_jobs = []
            self.time_left = 0
            self.last_mode = "sprint"
            panel = self.cov.build(self)
            fit_panel(self.cov, LIST_W)
            panel.pack(side="right", fill="y")
            self.container = tk.Frame(self, bg=BG)
            self.container.pack(side="left", fill="both", expand=True)
            self.bind("<Key>", self.on_key)
            self.show_home()

        # -- generic helpers --------------------------------------------
        def clear(self):
            self.cancel_jobs()
            for w in self.container.winfo_children():
                w.destroy()

        def cancel_jobs(self):
            if self.timer_job:
                self.after_cancel(self.timer_job)
                self.timer_job = None
            for j in self.anim_jobs:
                try:
                    self.after_cancel(j)
                except tk.TclError:
                    pass
            self.anim_jobs = []

        def later(self, ms, fn):
            self.anim_jobs.append(self.after(ms, fn))

        def stop_ds_timer(self):
            if self.ds_job:
                self.after_cancel(self.ds_job)
                self.ds_job = None

        def ds_remaining(self):
            return max(0, int(round(self.ds_deadline - time.time()))) if self.ds_deadline else 0

        def ds_tick(self):
            """DS blanc: one global countdown for the whole draw."""
            self.ds_job = None
            if self.engine.mode != "ds" or self.state not in ("question", "feedback"):
                return
            left = self.ds_remaining()
            try:
                self.score_lbl.configure(text=f"⏱ {left // 60:02d}:{left % 60:02d}",
                                         fg=BAD if left < 60 else GOLD)
            except tk.TclError:
                pass
            if left <= 0:
                self.engine.skip_rest()
                self.show_end()
                return
            self.ds_job = self.after(1000, self.ds_tick)

        # -- home screen --------------------------------------------------
        def show_home(self, message=""):
            self.stop_ds_timer()
            self.clear()
            self.state = "home"
            c = self.container
            tk.Label(c, text="⚡ SysTRe Arcade ⚡", font=self.f_title, fg=GOLD, bg=BG).pack(pady=(24, 4))
            tk.Label(c, text="Systèmes d'exploitation temps réel — chapitres 1 à 8",
                     font=self.f_txt, fg=MUTED, bg=BG).pack()

            box = tk.Frame(c, bg=PANEL, padx=20, pady=12)
            box.pack(pady=14)
            tk.Label(box, text="Chapitres", font=self.f_big, fg=FG, bg=PANEL).grid(row=0, column=0, columnspan=3, pady=(0, 8))
            for i, (num, name) in enumerate(CHAPTER_NAMES.items()):
                tk.Checkbutton(box, text=f"{num}. {name}", variable=self.chap_vars[num], font=self.f_txt,
                               fg=FG, bg=PANEL, selectcolor=BG, activebackground=PANEL, activeforeground=GOLD,
                               anchor="w").grid(row=1 + i // 3, column=i % 3, sticky="w", padx=10, pady=2)
            row = tk.Frame(box, bg=PANEL)
            row.grid(row=2 + (len(CHAPTER_NAMES) - 1) // 3, column=0, columnspan=3, pady=(8, 0))
            tk.Button(row, text="Tout", font=self.f_small, command=lambda: self.set_all(True)).pack(side="left", padx=4)
            tk.Button(row, text="Aucun", font=self.f_small, command=lambda: self.set_all(False)).pack(side="left", padx=4)
            tk.Checkbutton(row, text=f"Chrono ({TIMER_SECONDS} s / question, bonus de vitesse)",
                           variable=self.timed_var, font=self.f_small, fg=FG, bg=PANEL, selectcolor=BG,
                           activebackground=PANEL).pack(side="left", padx=20)

            modes = tk.Frame(c, bg=BG)
            modes.pack(pady=10)
            n_err = len(self.errors.ids())
            n_ds = sum(k for _, _, pools in DS_PARTS for _, k in pools)
            specs = [
                ("sprint", f"🏃 Sprint\n{SPRINT_LENGTH} questions", "#3498db", "S"),
                ("survie", f"❤ Survie\n{SURVIVAL_LIVES} vies", "#e74c3c", "U"),
                ("revoir", f"🔁 Revoir\nmes erreurs ({n_err})", "#9b59b6", "R"),
                ("ds", f"📝 DS blanc\n{n_ds} q., {DS_SECONDS // 60} min", "#16a085", "D"),
            ]
            for mode, label, color, key in specs:
                tk.Button(modes, text=f"{label}\n[{key}]", font=self.f_btn, bg=color, fg="white",
                          activebackground=color, activeforeground="white", width=12, height=4,
                          relief="flat", command=lambda m=mode: self.start(m)).pack(side="left", padx=8)
            tk.Label(c, text="DS blanc : tous chapitres, proportions du DS (I ressources/interblocage, "
                             "II ordonnancement, III cours), sans correction avant la fin",
                     font=self.f_small, fg=MUTED, bg=BG, wraplength=880).pack()

            tk.Label(c, text=message, font=self.f_txt, fg=BAD, bg=BG).pack(pady=6)
            tk.Label(c, text="Clavier : S / U / R / D pour lancer · 1-4 ou V/F pour répondre · Entrée pour continuer · Échap = accueil",
                     font=self.f_small, fg=MUTED, bg=BG).pack(side="bottom", pady=12)

        def set_all(self, value):
            for v in self.chap_vars.values():
                v.set(value)

        def play_single(self, qid):
            """Coverage panel: ask this question alone."""
            self.single_qid = qid
            self.start("seule")

        def start(self, mode):
            self.stop_ds_timer()
            if mode == "ds":
                self.last_mode = mode
                self.engine.start("ds", [])
                self.ds_deadline = time.time() + DS_SECONDS
                self.show_question()
                self.ds_tick()
                return
            if mode == "seule":
                self.last_mode = mode
                if not self.engine.start("seule", [], timed=self.timed_var.get(), only=self.single_qid):
                    self.show_home("Question introuvable.")
                    return
                self.show_question()
                return
            chapters = [c for c, v in self.chap_vars.items() if v.get()]
            if not chapters:
                self.show_home("Coche au moins un chapitre !")
                return
            self.last_mode = mode
            if not self.engine.start(mode, chapters, timed=self.timed_var.get()):
                if mode == "revoir":
                    self.show_home("Aucune erreur à revoir sur ces chapitres. Bravo ! 🎉")
                else:
                    self.show_home("Aucune question pour ces chapitres.")
                return
            self.show_question()

        # -- question screen ---------------------------------------------
        def show_question(self):
            q = self.engine.next_question()
            if q is None:
                self.show_end()
                return
            self.clear()
            self.state = "question"
            self.answered = False
            e = self.engine
            c = self.container

            top = tk.Frame(c, bg=BG)
            top.pack(fill="x", padx=20, pady=(14, 4))
            if e.mode == "survie":
                left = "❤ " * e.lives + "♡ " * (SURVIVAL_LIVES - e.lives) + f"   question {e.answered + 1}"
            elif e.mode == "ds":
                part = e.part_of.get(q["id"])
                title = next(t for p, t, _ in DS_PARTS if p == part)
                left = f"DS blanc · {title} · question {e.index} / {len(e.queue)}"
            else:
                left = f"Question {e.index} / {len(e.queue)}"
            tk.Label(top, text=left, font=self.f_txt, fg=FG, bg=BG).pack(side="left")
            if e.mode == "ds":
                left_s = self.ds_remaining()
                self.score_lbl = tk.Label(top, text=f"⏱ {left_s // 60:02d}:{left_s % 60:02d}", font=self.f_big,
                                          fg=GOLD, bg=BG)
            else:
                self.score_lbl = tk.Label(top, text=f"Score {e.score}", font=self.f_big, fg=GOLD, bg=BG)
            self.score_lbl.pack(side="right")
            self.combo_lbl = tk.Label(top, text=self.combo_text(), font=self.f_combo, fg=GOOD, bg=BG)
            self.combo_lbl.pack(side="right", padx=30)

            self.bar = tk.Canvas(c, height=12, bg=PANEL, highlightthickness=0)
            self.bar.pack(fill="x", padx=20)
            self.timer_bar = tk.Canvas(c, height=6, bg=BG, highlightthickness=0)
            self.timer_bar.pack(fill="x", padx=20, pady=(4, 0))
            self.update_idletasks()
            self.draw_bar(self.bar, e.progress(), GOLD if e.mode != "survie" else BAD)

            self.card = tk.Frame(c, bg=PANEL, padx=24, pady=18)
            self.card.pack(fill="x", padx=20, pady=12)
            kind = {"qcm": "QCM", "vf": "Vrai / Faux", "calcul": "Calcul"}[q["type"]]
            tk.Label(self.card, text=f"§ {q['chap']} · {kind}", font=self.f_small, fg=MUTED, bg=PANEL).pack(anchor="w")
            self.q_lbl = tk.Label(self.card, text=q["q"], font=self.f_q, fg=FG, bg=PANEL,
                                  wraplength=1000, justify="left")
            self.q_lbl.pack(anchor="w", pady=(6, 0))

            grid = tk.Frame(c, bg=BG)
            grid.pack(fill="x", padx=20)
            self.buttons = []
            colors = VF_COLORS if q["type"] == "vf" else ANSWER_COLORS
            for i, text in enumerate(q["choix"]):
                key = ("V" if i == 0 else "F") if q["type"] == "vf" else str(i + 1)
                b = tk.Button(grid, text=f"{key}.  {text}", font=self.f_btn, bg=colors[i % len(colors)],
                              fg="white", activebackground=colors[i % len(colors)], activeforeground="white",
                              relief="flat", wraplength=400, justify="left", anchor="w", padx=14, pady=12,
                              command=lambda i=i: self.choose(i))
                b.grid(row=i // 2, column=i % 2, sticky="nsew", padx=6, pady=6)
                self.buttons.append(b)
            grid.columnconfigure(0, weight=1, uniform="a")
            grid.columnconfigure(1, weight=1, uniform="a")

            self.feedback = tk.Label(c, text="", font=self.f_big, fg=FG, bg=BG)
            self.feedback.pack(pady=(10, 0))
            self.expl_lbl = Banner(c, font=("Helvetica", 16), fg=FG, bg=BG, width=40, max_lines=8)
            self.expl_lbl.tag_configure("bullet", lmargin1=12, lmargin2=34)
            self.expl_lbl.pack(fill="x", padx=24, pady=4)
            self.hint_lbl = tk.Label(c, text="", font=self.f_small, fg=MUTED, bg=BG)
            self.hint_lbl.pack(pady=4)
            self.bind("<Configure>", self.on_resize)

            if e.timed and e.mode != "ds":
                self.time_left = TIMER_SECONDS
                self.tick_timer()

        def combo_text(self):
            combo = self.engine.combo
            if combo >= 2:
                return f"🔥 x{combo}"
            return ""

        def draw_bar(self, canvas, frac, color):
            canvas.delete("all")
            w = max(canvas.winfo_width(), 1)
            h = int(canvas["height"])
            canvas.create_rectangle(0, 0, int(w * max(0.0, min(1.0, frac))), h, fill=color, width=0)

        def on_resize(self, _event):
            if self.state in ("question", "feedback"):
                w = max(400, self.container.winfo_width() - 90)
                try:
                    self.q_lbl.configure(wraplength=w)
                    for b in self.buttons:
                        b.configure(wraplength=max(250, w // 2 - 40))
                except tk.TclError:
                    pass

        def tick_timer(self):
            if self.state != "question":
                return
            frac = self.time_left / TIMER_SECONDS
            color = GOOD if frac > 0.5 else (GOLD if frac > 0.25 else BAD)
            self.draw_bar(self.timer_bar, frac, color)
            if self.time_left <= 0:
                self.timer_job = None
                self.choose(-1)
                return
            self.time_left = round(self.time_left - 0.1, 1)
            self.timer_job = self.after(100, self.tick_timer)

        def choose(self, i):
            if self.state != "question":
                return
            if self.timer_job:
                self.after_cancel(self.timer_job)
                self.timer_job = None
            self.state = "feedback"
            res = self.engine.answer(i, time_left=self.time_left if self.engine.timed else None)
            self.cov.record(self.engine.current["id"], res["ok"])
            if self.engine.mode == "ds":
                # like the real DS: no correction before the end, just move on
                for k, b in enumerate(self.buttons):
                    b.configure(bg="#44475a" if k != i else "#5d6d7e", activebackground="#44475a")
                self.later(250, self.show_question)
                return
            for k, b in enumerate(self.buttons):
                if k == res["right"]:
                    b.configure(bg=GOOD, activebackground=GOOD, text="✔ " + b["text"])
                elif k == i:
                    b.configure(bg=BAD, activebackground=BAD, text="✘ " + b["text"])
                else:
                    b.configure(bg="#44475a", activebackground="#44475a", fg="#888")
            if res["ok"]:
                msg = f"✔ Bien joué !  +{res['gained']}"
                if res["combo"] >= 3:
                    msg += f"   🔥 Série de {res['combo']} !"
                if res["removed"]:
                    msg += "   (question sortie des erreurs)"
                self.feedback.configure(text=msg, fg=GOOD)
                self.flash(GOOD)
                self.pulse_combo()
            else:
                msg = "⏱ Temps écoulé !" if i == -1 else "✘ Raté !"
                if self.engine.lives is not None:
                    msg += f"   ❤ restantes : {self.engine.lives}"
                self.feedback.configure(text=msg, fg=BAD)
                self.flash(BAD)
            self.score_lbl.configure(text=f"Score {self.engine.score}")
            self.combo_lbl.configure(text=self.combo_text())
            self.expl_lbl.set(explanation_markup(self.engine.current, res["ok"]))
            self.hint_lbl.configure(text="Entrée ↵ pour continuer")
            self.draw_bar(self.bar, self.engine.progress(), GOLD if self.engine.mode != "survie" else BAD)

        def flash(self, color):
            seq = [color, PANEL, color, PANEL]
            for n, col in enumerate(seq):
                self.later(90 * n, lambda col=col: self._set_card(col))

        def _set_card(self, color):
            try:
                self.card.configure(bg=color)
                for w in self.card.winfo_children():
                    w.configure(bg=color)
            except tk.TclError:
                pass

        def pulse_combo(self):
            sizes = [28, 34, 28, 22, 20]
            for n, s in enumerate(sizes):
                self.later(60 * n, lambda s=s: self.f_combo.configure(size=s))

        # -- end screen -----------------------------------------------------
        def show_ds_end(self):
            """DS blanc: score per part of the DS, then each mistake with its answer and game."""
            e = self.engine
            c = self.container
            good = sum(g for g, _ in e.per_part.values())
            total = sum(t for _, t in e.per_part.values())
            ratio = good / max(1, total)
            color = GOOD if ratio >= 0.7 else (GOLD if ratio >= 0.5 else BAD)
            used = DS_SECONDS - self.ds_remaining() if self.ds_deadline else 0
            tk.Label(c, text="📝 DS blanc terminé", font=self.f_title, fg=GOLD, bg=BG).pack(pady=(18, 2))
            tk.Label(c, text=f"{good} / {total}  ·  note ≈ {f"{20 * ratio:.1f}".replace(".", ",")} / 20  ·  temps {used // 60} min "
                             f"{used % 60:02d} s" + (f"  ·  {e.unanswered} sans réponse" if e.unanswered else ""),
                     font=self.f_big, fg=color, bg=BG).pack(pady=4)
            box = tk.Frame(c, bg=PANEL, padx=16, pady=8)
            box.pack(pady=6)
            for part, title, _ in DS_PARTS:
                g, t = e.per_part.get(part, (0, 0))
                r = g / t if t else 0
                col = GOOD if r >= 0.8 else (GOLD if r >= 0.5 else BAD)
                line = tk.Frame(box, bg=PANEL)
                line.pack(fill="x", pady=2)
                tk.Label(line, text=title, font=self.f_txt, fg=FG, bg=PANEL, width=40,
                         anchor="w").pack(side="left")
                bar = tk.Canvas(line, width=200, height=16, bg=BG, highlightthickness=0)
                bar.pack(side="left", padx=6)
                bar.create_rectangle(0, 0, int(200 * r), 16, fill=col, width=0)
                tk.Label(line, text=f"{g}/{t}", font=self.f_txt, fg=col, bg=PANEL).pack(side="left")
            txt = tk.Text(c, height=9, font=("Helvetica", 12), bg=PANEL, fg=FG, wrap="word", relief="flat",
                          padx=10, pady=6)
            txt.tag_configure("bad", foreground=BAD, font=("Helvetica", 12, "bold"))
            txt.tag_configure("good", foreground=GOOD)
            txt.tag_configure("game", foreground="#5dade2")
            if not e.missed and not e.unanswered:
                txt.insert("end", "Aucune erreur : bravo ! 🎯", "good")
            for q, _ in e.missed:
                right = q["choix"][qbank.correct_index(q)]
                txt.insert("end", f"✘ §{q['chap']} ", "bad")
                txt.insert("end", shorten(q["q"], 110) + "\n")
                txt.insert("end", f"   Réponse : {shorten(right, 90)}\n", "good")
                game = game_for(q["chap"])
                txt.insert("end", f"   → à retravailler : {game}\n" if game else
                           f"   → relire le §{q['chap']} du cours\n", "game")
            if e.unanswered:
                txt.insert("end", f"{e.unanswered} question(s) non traitée(s) : temps écoulé.\n", "bad")
            txt.config(state="disabled")
            txt.pack(fill="both", expand=True, padx=20, pady=6)
            btns = tk.Frame(c, bg=BG)
            btns.pack(pady=8)
            tk.Button(btns, text="Nouveau DS blanc [Entrée]", font=self.f_btn, bg="#16a085", fg="white",
                      relief="flat", padx=12, pady=6, command=lambda: self.start("ds")).pack(side="left", padx=8)
            tk.Button(btns, text="Revoir mes erreurs [R]", font=self.f_btn, bg="#9b59b6", fg="white",
                      relief="flat", padx=12, pady=6, command=lambda: self.start("revoir")).pack(side="left", padx=8)
            tk.Button(btns, text="Accueil [Échap]", font=self.f_btn, bg="#44475a", fg="white", relief="flat",
                      padx=12, pady=6, command=self.show_home).pack(side="left", padx=8)

        def show_end(self):
            self.stop_ds_timer()
            self.clear()
            self.state = "end"
            e = self.engine
            c = self.container
            if e.mode == "ds":
                self.show_ds_end()
                return
            ratio = e.good / max(1, e.answered)
            if ratio >= 0.9:
                title, color = "🏆 Excellent !", GOLD
            elif ratio >= 0.7:
                title, color = "👍 Solide !", GOOD
            elif ratio >= 0.5:
                title, color = "💪 En progrès", "#3498db"
            else:
                title, color = "📚 À retravailler", BAD
            tk.Label(c, text=title, font=self.f_title, fg=color, bg=BG).pack(pady=(30, 6))
            tk.Label(c, text=f"Score : {e.score}", font=self.f_title, fg=GOLD, bg=BG).pack()
            tk.Label(c, text=f"{e.good} / {e.answered} bonnes réponses  ·  meilleure série : {e.best_combo}",
                     font=self.f_big, fg=FG, bg=BG).pack(pady=6)
            if e.mode == "revoir":
                tk.Label(c, text=f"{e.removed} question(s) sortie(s) de la liste d'erreurs · "
                                 f"{len(self.errors.ids())} restante(s)",
                         font=self.f_txt, fg=MUTED, bg=BG).pack()

            box = tk.Frame(c, bg=PANEL, padx=20, pady=12)
            box.pack(pady=16)
            tk.Label(box, text="Récap par chapitre (du plus faible au plus fort)", font=self.f_txt,
                     fg=FG, bg=PANEL).pack(anchor="w", pady=(0, 6))
            weak = []
            for chap, good, total in e.weak_chapters():
                r = good / total
                col = GOOD if r >= 0.8 else (GOLD if r >= 0.5 else BAD)
                if r < 0.7:
                    weak.append(chap)
                line = tk.Frame(box, bg=PANEL)
                line.pack(fill="x", pady=2)
                tk.Label(line, text=f"Ch. {chap} — {CHAPTER_NAMES[chap]}", font=self.f_txt, fg=FG, bg=PANEL,
                         width=28, anchor="w").pack(side="left")
                bar = tk.Canvas(line, width=260, height=18, bg=BG, highlightthickness=0)
                bar.pack(side="left", padx=8)
                bar.create_rectangle(0, 0, int(260 * r), 18, fill=col, width=0)
                tk.Label(line, text=f"{good}/{total}", font=self.f_txt, fg=col, bg=PANEL).pack(side="left")
            if weak:
                txt = "À revoir en priorité : " + ", ".join(f"ch. {c_}" for c_ in weak)
            else:
                txt = "Aucun chapitre faible sur cette partie. 🎯"
            tk.Label(c, text=txt, font=self.f_txt, fg=BAD if weak else GOOD, bg=BG).pack()

            btns = tk.Frame(c, bg=BG)
            btns.pack(pady=18)
            tk.Button(btns, text="Rejouer [Entrée]", font=self.f_btn, bg="#3498db", fg="white", relief="flat",
                      padx=16, pady=8, command=lambda: self.start(self.last_mode)).pack(side="left", padx=10)
            tk.Button(btns, text="Revoir mes erreurs [R]", font=self.f_btn, bg="#9b59b6", fg="white", relief="flat",
                      padx=16, pady=8, command=lambda: self.start("revoir")).pack(side="left", padx=10)
            tk.Button(btns, text="Accueil [Échap]", font=self.f_btn, bg="#44475a", fg="white", relief="flat",
                      padx=16, pady=8, command=self.show_home).pack(side="left", padx=10)

        # -- keyboard -------------------------------------------------------
        def on_key(self, event):
            key = (event.keysym or "").lower()
            char = (event.char or "").lower()
            if key == "escape":
                if self.state in ("question", "feedback") and self.engine.mode == "ds":
                    self.engine.skip_rest()
                    self.show_end()
                elif self.state in ("question", "feedback") and self.engine.answered:
                    self.show_end()
                else:
                    self.show_home()
                return
            if self.state == "home":
                mapping = {"s": "sprint", "u": "survie", "r": "revoir", "d": "ds"}
                if char in mapping:
                    self.start(mapping[char])
                elif key in ("return", "kp_enter"):
                    self.start("sprint")
            elif self.state == "question":
                q = self.engine.current
                if q["type"] == "vf" and char in ("v", "f"):
                    self.choose(0 if char == "v" else 1)
                elif char in "1234" and char and int(char) <= len(q["choix"]):
                    self.choose(int(char) - 1)
            elif self.state == "feedback":
                if key in ("return", "kp_enter", "space") and self.engine.mode != "ds":
                    self.show_question()
            elif self.state == "end":
                if key in ("return", "kp_enter"):
                    self.start(self.last_mode)
                elif char == "r":
                    self.start("revoir")

    return QuizApp


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------

def selftest():
    problems = []
    rng = random.Random(1)

    # 1) Question bank checks (generators sampled many times).
    seen_ids = set()
    for q in qbank.STATIC_QUESTIONS:
        for k in ("chap", "type", "q", "choix", "rep", "explication"):
            if k not in q:
                problems.append(f"missing {k}: {q.get('q')}")
        if q["type"] not in ("qcm", "vf"):
            problems.append(f"bad type: {q['q']}")
        if q["type"] == "vf" and q["choix"] != ["Vrai", "Faux"]:
            problems.append(f"bad vf choices: {q['q']}")
        if not (isinstance(q["rep"], int) and 0 <= q["rep"] < len(q["choix"])):
            problems.append(f"bad rep: {q['q']}")
        if len(set(q["choix"])) != len(q["choix"]):
            problems.append(f"duplicate choices: {q['q']}")
        if len(q["choix"]) > 4:
            problems.append(f"too many choices: {q['q']}")
        major = int(q["chap"].split(".")[0])
        if not 1 <= major <= 8 or major not in CHAPTER_NAMES:
            problems.append(f"chapter out of scope: {q['chap']}")
        qid = qbank._qid(q["q"])
        if qid in seen_ids:
            problems.append(f"duplicate question: {q['q']}")
        seen_ids.add(qid)
    for g in qbank.GENERATORS:
        answers = {}
        for _ in range(1000 if g["chap"].startswith(("7", "8")) else 300):
            q = qbank.instantiate_generator(g, rng)
            if len(q["choix"]) != 4 or len(set(q["choix"])) != 4:
                problems.append(f"{g['key']}: choices {q['choix']}")
                break
            try:
                k = qbank.correct_index(q)
            except ValueError as exc:
                problems.append(str(exc))
                break
            if q["type"] not in ("qcm", "calcul") or not q["explication"]:
                problems.append(f"{g['key']}: bad generated question")
                break
            answers[k] = answers.get(k, 0) + 1
            if q["explication"] in q["q"]:
                problems.append(f"{g['key']}: explanation visible in the question")
                break
        if g["chap"].startswith(("7", "8")):
            # no fixed structure: the right answer is not always at the same place
            top = max(answers.values()) / sum(answers.values())
            if len(answers) < 2 or top > 0.75:
                problems.append(f"{g['key']}: answer position too predictable {answers}")
    # course values for the ch. 7 / 8 helpers
    if qbank.rta([(3, 1), (5, 1.5), (7, 1.25), (9, 0.5)], 3) != 9:
        problems.append("rta: course example (R4 = 9) not found")
    if qbank.rta([(15, 4), (10, 3), (20, 4)], 2, limit=17) != 14:
        problems.append("rta: exercise 5 (DM, R3 = 14) not found")
    d_course = [[1, None, 0.5], [None, 1, None], [2, None, None], [None, 3, 2]]
    expect = [(3, 2, 4), (3, 3, 5), (3, 3, 3)]
    for i, (npp, ocpp, pip) in enumerate(expect):
        b, _ = qbank.blocking_bounds(d_course, i)
        if (b["NPP"], b["OCPP"], b["PIP"]) != (npp, ocpp, pip):
            problems.append(f"blocking_bounds course example B{i + 1}: {b}")
    d_td = [[1, None, None], [None, 2, 1], [3, None, 2], [None, 4, 1.5]]
    for i, (npp, ocpp, pip) in enumerate([(4, 3, 3), (4, 4, 7), (4, 4, 4)]):
        b, _ = qbank.blocking_bounds(d_td, i)
        if (b["NPP"], b["OCPP"], b["PIP"]) != (npp, ocpp, pip):
            problems.append(f"blocking_bounds exercise 7 B{i + 1}: {b}")
    qs = qbank.get_questions(rng)
    counts = {}
    for q in qs:
        counts[qbank.chapter_of(q)] = counts.get(qbank.chapter_of(q), 0) + 1
    print(f"[bank] {len(qs)} questions, per chapter: {dict(sorted(counts.items()))}")
    if len(qs) < 150 or any(counts.get(c, 0) < 12 for c in (7, 8)):
        problems.append("bank too small for chapters 7-8")
    for q in qs:
        if q["chap"] >= "6.4" and q["chap"].startswith("6") and "DS 2020" in q["q"]:
            counts.setdefault("ds_cours", 0)
            counts["ds_cours"] += 1
    if counts.get("ds_cours", 0) < 3:
        problems.append("the 3 course questions of the DS 2020-2021 are missing")

    # 2) Engine checks, with a throwaway error file.
    tmpdir = tempfile.mkdtemp(prefix="quiz_selftest_")
    path = os.path.join(tmpdir, "erreurs.json")
    store = ErrorStore(path)
    eng = QuizEngine(store, random.Random(2))
    assert eng.start("sprint", [1, 2, 3, 4, 5, 6], timed=True)
    n = 0
    while (q := eng.next_question()) is not None:
        eng.answer(-1 if n % 2 else qbank.correct_index(q), time_left=10)
        n += 1
    assert n == SPRINT_LENGTH, n
    assert len(store.ids()) == SPRINT_LENGTH // 2, store.ids()
    assert ErrorStore(path).ids() == store.ids(), "errors not persisted"

    assert eng.start("survie", [3])
    steps = 0
    while (q := eng.next_question()) is not None:
        steps += 1
        eng.answer(qbank.correct_index(q) if steps < 50 else -1)
        assert steps < 200
    assert eng.lives == 0 and steps == 52, (eng.lives, steps)  # cycled past the ch.3 pool
    assert eng.best_combo == 49

    assert eng.start("revoir", [1, 2, 3, 4, 5, 6])
    before = len(store.ids())
    for _ in range(REVIEW_EXIT_STREAK + 1):
        if not eng.start("revoir", [1, 2, 3, 4, 5, 6]):
            break
        while (q := eng.next_question()) is not None:
            eng.answer(qbank.correct_index(q))
    assert len(store.ids()) == 0, f"review did not empty the store ({before} before)"
    assert not eng.start("revoir", [1, 2, 3, 4, 5, 6])
    assert not eng.start("sprint", [])
    print("[engine] sprint / survie / revoir / persistence OK")

    # 2a) DS blanc: proportions of the DS, score per part, mistakes point to a game
    n_ds = sum(k for _, _, pools in DS_PARTS for _, k in pools)
    for trial in range(30):
        assert eng.start("ds", [])
        assert len(eng.queue) == n_ds and len(set(eng.queue)) == n_ds
        parts = [eng.part_of[i] for i in eng.queue]
        assert parts == sorted(parts, key=lambda p: [x for x, _, _ in DS_PARTS].index(p)), parts
        chaps = {p: [eng.templates[i][1]["chap"] for i in eng.queue if eng.part_of[i] == p] for p in ("I", "II", "III")}
        assert sum(c.startswith("4") for c in chaps["I"]) == 4 and sum(c.startswith("8") for c in chaps["I"]) == 2
        assert all(c.startswith("7") for c in chaps["II"]) and len(chaps["II"]) == 5
        assert sum(eng.templates[i][0] == "gen" for i in eng.queue if eng.part_of[i] == "II") >= 2
        assert all(c.startswith("6") for c in chaps["III"]) and sum(c >= "6.4" for c in chaps["III"]) >= 3
        k = 0
        while (q := eng.next_question()) is not None:
            eng.answer(qbank.correct_index(q) if k % 3 else (qbank.correct_index(q) + 1) % len(q["choix"]))
            k += 1
            if trial % 2 and k == 9:
                eng.next_question()          # shown, then the time runs out
                eng.skip_rest()
        tot = sum(t for _, t in eng.per_part.values())
        assert tot == n_ds and eng.answered + eng.unanswered == n_ds, (tot, eng.answered, eng.unanswered)
        for q, _ in eng.missed:
            major = qbank.chapter_of(q)
            if major in (4, 7, 8) and not game_for(q["chap"]):
                problems.append(f"no game for §{q['chap']}")
    for chap, game in (("7.3.4", "chrono_ordo.py"), ("8.4.2", "ressources_ordo.py"), ("4.5", "ds_vxworks.py"),
                       ("4.5.1", "interblocage.py")):
        if game not in (game_for(chap) or ""):
            problems.append(f"game_for({chap}) should mention {game}")
    print(f"[ds blanc] {n_ds} questions, parts I/II/III in DS proportions, skip_rest OK")

    # 2b) Coverage: every question is a case (stable id), each can be asked alone,
    #     and the normal draw favours the questions never answered or failed.
    items = case_list(eng)
    ids = [it["id"] for it in items]
    if len(ids) != len(set(ids)) or set(ids) != set(eng.templates):
        problems.append("coverage ids are not the bank ids")
    if [eng._chap(i) for i in ids] != sorted(eng._chap(i) for i in ids):
        problems.append("coverage not grouped by chapter")
    for it in items:
        if not (it["hidden"] and it["full"] and it["group"]):
            problems.append(f"empty coverage label: {it['id']}")
    for qid in ids:
        if not eng.start("seule", [], only=qid):
            problems.append(f"case not playable alone: {qid}")
            continue
        q = eng.next_question()
        if q is None or q["id"] != qid or eng.next_question() is not None:
            problems.append(f"single question mode broken: {qid}")
        for ok in (True, False):
            markup = explanation_markup(q, ok)
            plain = _TOKEN.sub("", markup)
            if "{" in plain or "}" in plain or not markup.split("\n")[-1].startswith("- "):
                problems.append(f"bad explanation markup: {qid}")
    status = {i: "ok" for i in ids}
    target = ids[len(ids) // 2]
    status[target] = None
    biased = QuizEngine(ErrorStore(os.path.join(tmpdir, "e2.json")), random.Random(4),
                        cover=lambda qid: status.get(qid))
    firsts = 0
    for _ in range(300):
        biased.start("sprint", [1, 2, 3, 4, 5, 6])
        firsts += target in biased.queue
    plain_rate = SPRINT_LENGTH / len(ids)
    if firsts / 300 < 2 * plain_rate:
        problems.append(f"draw does not favour uncovered questions ({firsts}/300)")
    print(f"[coverage] {len(ids)} cases, uncovered question drawn in {firsts}/300 sprints "
          f"(uniform: {plain_rate:.0%})")

    # 3) GUI smoke test, only if a display is available.
    gui = "skipped (no display)"
    try:
        import tkinter as tk
        QuizApp = build_app()
        app = QuizApp(errors_path=os.path.join(tmpdir, "gui_erreurs.json"),
                      cover_path=__import__("pathlib").Path(tmpdir) / "gui_cov.json")
    except Exception as exc:  # TclError without display
        gui = f"skipped ({exc.__class__.__name__}: {exc})"
        app = None
    if app is not None:
        app.withdraw()
        app.update()
        for mode in ("sprint", "survie"):
            app.timed_var.set(mode == "sprint")
            app.start(mode)
            for k in range(40):
                app.update()
                if app.state == "end":
                    break
                if app.state == "question":
                    q = app.engine.current
                    app.choose(qbank.correct_index(q) if k % 3 else 0 if qbank.correct_index(q) else 1)
                    app.update()
                    app.show_question()
            assert app.state == "end", app.state
            app.update()
        # DS blanc: answer a few questions, no correction shown, then stop (Échap)
        app.start("ds")
        app.update()
        assert app.state == "question" and app.score_lbl.cget("text").startswith("⏱")
        for _ in range(3):
            app.choose(0)
            app.update()
            assert app.expl_lbl.get("1.0", "end").strip() == "", "DS blanc shows a correction"
            app.show_question()
            app.update()

        class _Key:
            keysym, char = "Escape", ""
        app.on_key(_Key())
        app.update()
        assert app.state == "end" and app.engine.unanswered > 0
        assert app.ds_job is None
        w, h = app.winfo_width(), app.winfo_height()
        assert w <= 1280 and h <= 1040, (w, h)
        app.start("revoir")
        app.update()
        # coverage panel: open it, double-click a question -> asked alone, recorded
        app.cov._toggle()
        app.update()
        row = app.cov._row_ids.index(ids[3])
        app.cov.listbox.selection_clear(0, "end")
        app.cov.listbox.selection_set(row)
        app.cov._clicked()
        app.update()
        assert app.state == "question" and app.engine.current["id"] == ids[3]
        app.choose(qbank.correct_index(app.engine.current))
        app.update()
        assert app.cov.status[ids[3]] == "ok"
        w, h = app.winfo_width(), app.winfo_height()
        assert w <= 1280 and h <= 1040, (w, h)
        app.show_question()
        assert app.state == "end"
        app.show_home()
        app.update()
        app.destroy()
        gui = "OK (screens built and played without mainloop)"
    print(f"[gui] {gui}")

    if problems:
        print("PROBLEMS:")
        for p in problems:
            print("  -", p)
        return 1
    print("SELFTEST OK")
    return 0


def main():
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    QuizApp = build_app()
    QuizApp().mainloop()


if __name__ == "__main__":
    main()
