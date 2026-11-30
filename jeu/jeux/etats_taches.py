#!/usr/bin/env python3
"""Les états µC/OS-II: task state diagram game (course sections 3.3 to 3.5,
fig. 3.1 and 3.3).

Mode 1: a token sits on one state of the DORMANT / READY / RUNNING / WAITING /
ISR diagram; an event (system call, preemption, interrupt...) is given and the
player clicks the arrival state.
Mode 2: two tasks H (high priority) and B (low priority), preemptive or
non-preemptive kernel; after an event the player clicks the state of BOTH
tasks, then validates (checked task by task).

Every case of both modes is enumerated with a stable id; a side panel
(ui_common.Coverage) shows which ones were done, right or wrong, and a
double-click replays one. The random draw favours cases never done or failed.

Run:  python3 etats_taches.py            (game)
      python3 etats_taches.py --selftest (logic tests, no window)
      python3 etats_taches.py --smoke    (drive both modes and the panel in a real window, then quit)
      python3 etats_taches.py --smoke --shot DIR   (same, and save screenshots in DIR)
"""
import random
import re
import sys

# ======================================================================
# Logic (no tkinter here)
# ======================================================================

STATES = ["DORMANT", "READY", "RUNNING", "WAITING", "ISR"]
TASK_STATES = STATES[:4]          # states a task can be in once the ISR is over (mode 2)

# Transitions of fig. 3.1: (from, to) -> system calls shown on the arrow.
ARROWS = {
    ("DORMANT", "READY"): "OSTaskCreate()",
    ("READY", "RUNNING"): "OSStart()\nOSIntExit()\nOS_TASK_SW()",
    ("RUNNING", "READY"): "préemption",
    ("RUNNING", "WAITING"): "OSSemPend()\nOSQPend()\nOSTimeDly()\nOSTaskSuspend()",
    ("WAITING", "READY"): "OSSemPost()\nOSQPost()\nOSTimeTick()\nOSTaskResume()",
    ("RUNNING", "ISR"): "interruption",
    ("ISR", "RUNNING"): "OSIntExit()",
    ("ISR", "READY"): "OSIntExit()",
    ("READY", "DORMANT"): "OSTaskDel()",
    ("WAITING", "DORMANT"): "OSTaskDel()",
    ("RUNNING", "DORMANT"): "OSTaskDel()",
}

_COLOR_WORDS = re.compile(r"(?<![\w{|])(DORMANT|READY|RUNNING|WAITING|ISR|H|B)(?![\w|}])")


def colorize(text):
    """Wrap every state name and task name (H, B) in RichText colour markup."""
    return _COLOR_WORDS.sub(lambda m: "{%s|%s}" % (m.group(1), m.group(1)), text)


# ---------- mode 1: one task, every valid (state, event) pair of fig. 3.1 ----------

def _m1(key, frm, short, text, to, *rules):
    return {"id": f"m1:{frm}:{key}", "mode": 1, "key": key, "frm": frm, "short": short,
            "text": text, "to": to, "rules": list(rules),
            "group": f"Mode 1 · depuis {frm}",
            "hidden": f"{frm} + {short}", "full": f"{frm} + {short} → {to}"}


M1_CASES = [
    _m1("create", "DORMANT", "OSTaskCreate()",
        "Une autre tâche appelle OSTaskCreate() pour créer cette tâche.", "READY",
        "OSTaskCreate() : DORMANT → READY.",
        "Prête ne veut pas dire élue : l'ordonnanceur choisit ensuite."),
    _m1("start", "READY", "OSStart()",
        "OSStart() démarre le multitâche ; cette tâche est la plus prioritaire des prêtes.", "RUNNING",
        "OSStart() lance la tâche prête la plus prioritaire."),
    _m1("tasksw", "READY", "OS_TASK_SW()",
        "La tâche en cours se bloque ; l'ordonnanceur élit cette tâche (OS_TASK_SW()).", "RUNNING",
        "OS_TASK_SW() = changement de contexte vers la tâche élue."),
    _m1("intexit", "READY", "OSIntExit()",
        "Fin d'une ISR, noyau préemptif : OSIntExit() appelle l'ordonnanceur.\n"
        "Cette tâche est la plus prioritaire des prêtes.", "RUNNING",
        "Préemptif : à la sortie d'ISR, OSIntExit() appelle l'ordonnanceur.",
        "La tâche prête la plus prioritaire passe RUNNING."),
    _m1("del", "READY", "OSTaskDel()",
        "Une autre tâche appelle OSTaskDel() sur cette tâche.", "DORMANT",
        "OSTaskDel() : la tâche redevient DORMANT.",
        "Pas d'état « terminé » sous µC/OS-II."),
    _m1("sempend0", "RUNNING", "OSSemPend() (sém. = 0)",
        "La tâche appelle OSSemPend() sur un sémaphore qui vaut 0.", "WAITING",
        "Sémaphore à 0 : la tâche se bloque jusqu'à un OSSemPost()."),
    _m1("sempend3", "RUNNING", "OSSemPend() (sém. = 3)",
        "La tâche appelle OSSemPend() sur un sémaphore qui vaut 3.", "RUNNING",
        "Piège : sémaphore > 0 → il est décrémenté (3 → 2), retour immédiat.",
        "La tâche ne se bloque pas."),
    _m1("qpend", "RUNNING", "OSQPend() (file vide)",
        "La tâche appelle OSQPend() sur une file de messages vide.", "WAITING",
        "File vide : la tâche attend un message (OSQPost())."),
    _m1("timedly", "RUNNING", "OSTimeDly(10)",
        "La tâche appelle OSTimeDly(10).", "WAITING",
        "OSTimeDly(10) : attente de 10 ticks.",
        "C'est OSTimeTick() qui la réveillera."),
    _m1("suspend", "RUNNING", "OSTaskSuspend(SELF)",
        "La tâche appelle OSTaskSuspend(OS_PRIO_SELF).", "WAITING",
        "OSTaskSuspend() : attente jusqu'à un OSTaskResume()."),
    _m1("sempost_none", "RUNNING", "OSSemPost() (nul n'attend)",
        "La tâche fait OSSemPost() ; aucune tâche n'attend ce sémaphore.", "RUNNING",
        "Piège : personne n'attend → le compteur passe de 0 à 1.",
        "Aucune tâche ne devient prête : rien ne change."),
    _m1("preempt", "RUNNING", "préemption",
        "Noyau préemptif : la tâche fait OSSemPost() et réveille une tâche plus prioritaire.", "READY",
        "Préemptif : la plus prioritaire des prêtes prend le CPU tout de suite.",
        "La tâche préemptée reste prête : READY, pas WAITING."),
    _m1("irq", "RUNNING", "interruption",
        "Une interruption matérielle survient (IT non masquées).", "ISR",
        "L'IT suspend la tâche en cours pour exécuter l'ISR."),
    _m1("del_self", "RUNNING", "OSTaskDel(SELF)",
        "La tâche appelle OSTaskDel(OS_PRIO_SELF).", "DORMANT",
        "OSTaskDel() : la tâche redevient DORMANT.",
        "Pas d'état « terminé » sous µC/OS-II."),
    _m1("sempost", "WAITING", "OSSemPost()",
        "Une autre tâche fait OSSemPost() sur le sémaphore attendu.", "READY",
        "OSSemPost() réveille la tâche → READY.",
        "Pas RUNNING directement : l'ordonnanceur décide."),
    _m1("qpost", "WAITING", "OSQPost()",
        "Une ISR fait OSQPost() dans la file attendue.", "READY",
        "OSQPost() dépose le message et réveille la tâche → READY."),
    _m1("tick", "WAITING", "OSTimeTick() (délai écoulé)",
        "La tâche est dans OSTimeDly() ; ce tick est le dernier du délai : OSTimeTick().", "READY",
        "OSTimeTick() décompte les délais ; à 0 → READY.",
        "Pas RUNNING directement : l'ordonnanceur décide."),
    _m1("tick_early", "WAITING", "OSTimeTick() (reste 4 ticks)",
        "La tâche est dans OSTimeDly() ; il reste 4 ticks. Un tick arrive : OSTimeTick().", "WAITING",
        "Piège : OSTimeTick() décompte (4 → 3) mais le délai n'est pas fini.",
        "La tâche reste WAITING."),
    _m1("resume", "WAITING", "OSTaskResume()",
        "Une autre tâche appelle OSTaskResume() sur cette tâche suspendue.", "READY",
        "OSTaskResume() lève la suspension → READY."),
    _m1("del", "WAITING", "OSTaskDel()",
        "Une autre tâche appelle OSTaskDel() sur cette tâche.", "DORMANT",
        "OSTaskDel() → DORMANT, même depuis WAITING."),
    _m1("intexit_same", "ISR", "OSIntExit() (rien de + prio.)",
        "Fin de l'ISR : OSIntExit() ; aucune tâche plus prioritaire n'est prête.", "RUNNING",
        "Rien de plus prioritaire : retour à la tâche interrompue."),
    _m1("intexit_pre", "ISR", "OSIntExit() (préempt., + prio. prête)",
        "Noyau préemptif. L'ISR a rendu prête une tâche plus prioritaire, puis OSIntExit().", "READY",
        "Préemptif : OSIntExit() appelle l'ordonnanceur, la plus prioritaire démarre.",
        "La tâche interrompue passe READY (fig. 3.3b)."),
    _m1("intexit_nonpre", "ISR", "OSIntExit() (non préempt., + prio. prête)",
        "Noyau NON préemptif. L'ISR a rendu prête une tâche plus prioritaire, puis OSIntExit().",
        "RUNNING",
        "Non préemptif : l'ISR revient toujours à la tâche interrompue.",
        "La plus prioritaire attend qu'elle rende la main (fig. 3.3a)."),
]


def transition(state, key):
    """Arrival state of event `key` from `state` (ValueError if not applicable)."""
    case = CASE_BY_ID.get(f"m1:{state}:{key}")
    if case is None:
        raise ValueError(f"{key} ne s'applique pas depuis {state}")
    return case["to"]


# ---------- mode 2: two tasks H > B ----------
PRIO = {"H": 2, "B": 1}
OTHER = {"H": "B", "B": "H"}
ABBR = {"DORMANT": "DORM", "READY": "READY", "RUNNING": "RUN", "WAITING": "WAIT"}


def running(states):
    return next((t for t in ("H", "B") if states[t] == "RUNNING"), None)


def elect(states):
    ready = [t for t in ("H", "B") if states[t] in ("READY", "RUNNING")]
    return max(ready, key=PRIO.get) if ready else None


def schedule_after(states, event, preemptive):
    """states: {'H': st, 'B': st} with at most one RUNNING; event: (kind, target).
    Returns (new_states, rules) where rules are short course rules (plain text)."""
    st = dict(states)
    run = running(st)
    kind, target = event

    def reschedule():
        for t in st:
            if st[t] == "RUNNING":
                st[t] = "READY"
        e = elect(st)
        if e:
            st[e] = "RUNNING"
        return e

    if kind in ("block", "delete_self"):
        if kind == "block":
            st[target] = "WAITING"
            rules = [f"Sémaphore à 0 : {target} se bloque → WAITING."]
        else:
            st[target] = "DORMANT"
            rules = [f"Tâche supprimée → DORMANT (pas d'état « terminé »)."]
        new = reschedule()
        rules.append("Le CPU est libre : l'ordonnanceur élit la prête la plus prioritaire.")
        rules.append(f"→ {new} passe RUNNING." if new else
                     "Aucune tâche prête : c'est la tâche idle (OSTaskIdle) qui tourne.")
        return st, rules
    if kind == "isr_nothing":
        return st, ["L'ISR ne rend aucune tâche prête.",
                    "OSIntExit() revient à la tâche interrompue : rien ne change."]
    if kind == "del_other":
        st[target] = "DORMANT"
        return st, [f"OSTaskDel() : {target} redevient DORMANT.",
                    f"{run} n'a pas rendu le CPU : elle continue."]
    # the target becomes READY: created, or woken by the running task or by an ISR
    how = {"create": f"OSTaskCreate() : {target} passe DORMANT → READY.",
           "wake_task": f"OSSemPost() réveille {target} : WAITING → READY.",
           "wake_isr": f"L'ISR réveille {target} : WAITING → READY.",
           "tick": f"OSTimeTick() termine le délai : {target} WAITING → READY."}[kind]
    st[target] = "READY"
    rules = [how]
    by_isr = kind in ("wake_isr", "tick")
    if run is None:
        new = reschedule()
        return st, rules + [f"Aucune tâche ne tournait (idle) : {new} est élue."]
    if PRIO[target] > PRIO[run]:
        if preemptive:
            reschedule()
            rules.append("Préemptif : l'ordonnanceur est appelé "
                         + ("à la sortie de l'ISR (OSIntExit)." if by_isr else
                            "dès qu'une tâche devient prête."))
            rules.append(f"{target}, plus prioritaire, passe RUNNING ; {run} → READY.")
        else:
            rules.append("Non préemptif : " + ("l'ISR revient à la tâche interrompue (fig. 3.3a)."
                                              if by_isr else f"{run} garde le CPU jusqu'à le rendre."))
            rules.append(f"{target} reste READY en attendant.")
    else:
        rules.append(f"{target} est moins prioritaire : {run} continue.")
    return st, rules


_M2_EVENTS = {   # kind -> (short label for the list, sentence for the banner)
    "block": ("{t} : OSSemPend() (sém. 0)", "{t} appelle OSSemPend() sur un sémaphore à 0."),
    "delete_self": ("{t} : OSTaskDel(SELF)", "{t} appelle OSTaskDel(OS_PRIO_SELF)."),
    "isr_nothing": ("IT qui ne réveille personne",
                    "Une interruption survient ; l'ISR acquitte l'IT sans réveiller personne,\n"
                    "puis OSIntExit()."),
    "del_other": ("{r} : OSTaskDel({t})", "{r} appelle OSTaskDel() sur {t}."),
    "wake_task": ("{r} : OSSemPost() réveille {t}", "{r} fait OSSemPost() sur le sémaphore attendu par {t}."),
    "wake_isr": ("ISR : OSSemPost() réveille {t}",
                 "Une interruption survient ; l'ISR fait OSSemPost() sur le sémaphore attendu par {t},\n"
                 "puis OSIntExit()."),
    "tick": ("tick : fin du OSTimeDly() de {t}",
             "Interruption tick : OSTimeTick() termine le OSTimeDly() de {t}, puis OSIntExit()."),
    "create": ("{r} : OSTaskCreate({t})", "{r} appelle OSTaskCreate() pour créer {t}."),
}


def _m2(pre, states, kind, target):
    run = running(states)
    short, text = (s.format(t=target, r=run) for s in _M2_EVENTS[kind])
    new, rules = schedule_after(states, (kind, target), pre)
    kern = "P" if pre else "NP"
    after = f"H {ABBR[new['H']]} · B {ABBR[new['B']]}"
    return {"id": f"m2:{kern}:H={states['H']}:B={states['B']}:{kind}", "mode": 2,
            "preemptive": pre, "states": dict(states), "event": (kind, target),
            "text": text, "short": short, "after": new, "rules": rules,
            "group": f"Mode 2 · {'préemptif' if pre else 'NON préemptif'} · "
                     f"H {ABBR[states['H']]}, B {ABBR[states['B']]}",
            "hidden": short, "full": f"{short} → {after}"}


def m2_cases():
    """Every consistent (preemptive?, who runs, state of the other, event)."""
    out = []
    for pre in (True, False):
        for run in ("H", "B"):
            other = OTHER[run]
            for ost in ("READY", "WAITING", "DORMANT"):
                if pre and run == "B" and ost == "READY":
                    continue        # preemptive: H cannot stay READY while B runs
                states = {run: "RUNNING", other: ost}
                evs = [("block", run), ("delete_self", run), ("isr_nothing", None)]
                if ost in ("READY", "WAITING"):
                    evs.append(("del_other", other))
                if ost == "WAITING":
                    evs += [("wake_task", other), ("wake_isr", other), ("tick", other)]
                if ost == "DORMANT":
                    evs.append(("create", other))
                out += [_m2(pre, states, k, t) for k, t in evs]
    return out


M2_CASES = m2_cases()
ALL_CASES = M1_CASES + M2_CASES
CASE_BY_ID = {c["id"]: c for c in ALL_CASES}


# ---------- weighted draw: never done > failed > done ----------
WEIGHT = {None: 6, "ko": 4, "ok": 1}


def weighted_pick(cases, status, rng, prefer=None, exclude=None):
    """Random case, favouring those never done or failed; `prefer(case)` triples a weight
    (mode 1: continue from the current state); `exclude` avoids an immediate repeat."""
    pool = [c for c in cases if c["id"] != exclude] or list(cases)
    weights = [WEIGHT.get(status.get(c["id"]), 6) * (3 if prefer and prefer(c) else 1) for c in pool]
    return rng.choices(pool, weights=weights)[0]


def explanation(ok_marks, answer, rules):
    """Markup: line 1 = ✔/✘ + answer, then short rule bullets (states/tasks coloured)."""
    lines = [ok_marks + " " + colorize(answer)] + ["- " + colorize(r) for r in rules]
    return "\n".join(lines)


# ======================================================================
# Self-test
# ======================================================================

def selftest():
    # --- mode 1 ---
    assert transition("DORMANT", "create") == "READY"
    assert transition("RUNNING", "sempend0") == "WAITING"
    assert transition("RUNNING", "sempend3") == "RUNNING"
    assert transition("WAITING", "tick") == "READY"
    assert transition("WAITING", "tick_early") == "WAITING"
    assert transition("RUNNING", "irq") == "ISR"
    assert transition("ISR", "intexit_same") == "RUNNING"
    assert transition("ISR", "intexit_pre") == "READY"
    assert transition("ISR", "intexit_nonpre") == "RUNNING"     # fig. 3.3a
    for s in ("READY", "RUNNING", "WAITING"):                    # deleted task -> DORMANT
        assert any(c["to"] == "DORMANT" and "OSTaskDel" in c["short"] for c in M1_CASES if c["frm"] == s)
    try:
        transition("READY", "timedly")
        raise AssertionError("READY cannot call OSTimeDly")
    except ValueError:
        pass
    for c in M1_CASES:
        assert c["frm"] in STATES and c["to"] in STATES and c["rules"], c["id"]
        assert c["frm"] == c["to"] or (c["frm"], c["to"]) in ARROWS, c["id"]
        assert c["to"] not in c["hidden"].split("+", 1)[1], c["id"]       # anti-spoiler
    # every arrow of fig. 3.1 and every call written on it is covered
    assert {(c["frm"], c["to"]) for c in M1_CASES if c["frm"] != c["to"]} == set(ARROWS)
    for (a, b), calls in ARROWS.items():
        for call in calls.split("\n"):
            name = call.rstrip("()")
            assert any(c["frm"] == a and c["to"] == b and name in (c["short"] + c["text"])
                       for c in M1_CASES), (a, b, call)
    for s in STATES:
        assert any(c["frm"] == s for c in M1_CASES), s

    # --- mode 2 ---
    st = {"H": "WAITING", "B": "RUNNING"}
    new, why = schedule_after(st, ("wake_isr", "H"), preemptive=False)
    assert new == {"H": "READY", "B": "RUNNING"} and "Non préemptif" in why[1]
    new, _ = schedule_after(st, ("wake_isr", "H"), preemptive=True)
    assert new == {"H": "RUNNING", "B": "READY"}
    assert schedule_after({"H": "RUNNING", "B": "READY"}, ("block", "H"), True)[0] == \
        {"H": "WAITING", "B": "RUNNING"}
    assert running(schedule_after({"H": "RUNNING", "B": "WAITING"}, ("block", "H"), True)[0]) is None
    assert schedule_after({"H": "DORMANT", "B": "RUNNING"}, ("create", "H"), True)[0]["H"] == "RUNNING"
    assert schedule_after({"H": "DORMANT", "B": "RUNNING"}, ("create", "H"), False)[0]["B"] == "RUNNING"
    assert schedule_after({"H": "RUNNING", "B": "WAITING"}, ("tick", "B"), True)[0]["H"] == "RUNNING"
    assert schedule_after({"H": "READY", "B": "RUNNING"}, ("block", "B"), False)[0]["H"] == "RUNNING"
    assert schedule_after({"H": "RUNNING", "B": "READY"}, ("delete_self", "H"), True)[0] == \
        {"H": "DORMANT", "B": "RUNNING"}
    assert schedule_after({"H": "RUNNING", "B": "WAITING"}, ("del_other", "B"), True)[0] == \
        {"H": "RUNNING", "B": "DORMANT"}

    # --- enumeration: complete, unique ids, consistent answers ---
    ids = [c["id"] for c in ALL_CASES]
    assert len(ids) == len(set(ids)), "duplicate ids"
    assert len(M1_CASES) == 23 and len(M2_CASES) == 56, (len(M1_CASES), len(M2_CASES))
    combos = {(c["preemptive"], c["states"]["H"], c["states"]["B"]) for c in M2_CASES}
    assert len(combos) == 11
    for c in M2_CASES:
        before, new, pre = c["states"], c["after"], c["preemptive"]
        assert sum(v == "RUNNING" for v in before.values()) == 1, c["id"]
        assert sum(v == "RUNNING" for v in new.values()) <= 1, c["id"]
        assert set(new.values()) <= set(TASK_STATES), c["id"]
        if pre:            # preemptive invariant: the running task is the best ready one
            assert running(new) == elect(new), c["id"]
            assert running(before) == elect(before), c["id"]
        else:              # non-preemptive: the running task keeps the CPU unless it gives it up
            if c["event"][0] not in ("block", "delete_self"):
                assert running(new) == running(before), c["id"]
        assert "→" not in c["hidden"] and c["full"].startswith(c["hidden"]) and c["rules"], c["id"]
    for c in ALL_CASES:
        assert c["group"] and c["hidden"] and c["full"] != c["hidden"], c["id"]
    assert CASE_BY_ID["m2:NP:H=WAITING:B=RUNNING:wake_isr"]["after"] == {"H": "READY", "B": "RUNNING"}
    assert CASE_BY_ID["m2:P:H=WAITING:B=RUNNING:wake_isr"]["after"] == {"H": "RUNNING", "B": "READY"}

    # --- markup ---
    assert colorize("H passe RUNNING, B → READY") == "{H|H} passe {RUNNING|RUNNING}, {B|B} → {READY|READY}"
    assert colorize("OSTaskDel(OS_PRIO_SELF) : l'ISR") == "OSTaskDel(OS_PRIO_SELF) : l'{ISR|ISR}"
    assert colorize("{H|H}") == "{H|H}"
    ex = explanation("✔", "Réponse : WAITING", ["a", "b"]).split("\n")
    assert len(ex) == 3 and ex[1].startswith("- ")

    # --- weighted draw favours never-done / failed cases ---
    rng = random.Random(1)
    status = {c["id"]: "ok" for c in M1_CASES[::2]}
    status.update({c["id"]: "ko" for c in M1_CASES[1::4]})
    hits = {"ok": 0, "ko": 0, None: 0}
    for _ in range(6000):
        hits[status.get(weighted_pick(M1_CASES, status, rng)["id"])] += 1
    n = {k: sum(1 for c in M1_CASES if status.get(c["id"]) == k) for k in hits}
    per = {k: hits[k] / n[k] for k in hits}
    assert per[None] > per["ko"] > 2 * per["ok"], per
    assert all(weighted_pick(M1_CASES, {}, rng, exclude="m1:DORMANT:create")["id"] != "m1:DORMANT:create"
               for _ in range(200))
    print(f"etats_taches selftest OK ({len(M1_CASES)} + {len(M2_CASES)} cas)")
    return 0


# ======================================================================
# User interface (tkinter)
# ======================================================================

BG = "#fdfdfd"
INK = "#222"
F_TITLE = ("Helvetica", 21, "bold")
F_TEXT = ("Helvetica", 14)
F_MED = ("Helvetica", 15, "bold")
F_STATE = ("Helvetica", 17, "bold")
F_ARROW = ("Helvetica", 10)
STATE_COLORS = {"DORMANT": "#95a5a6", "READY": "#f39c12", "RUNNING": "#27ae60",
                "WAITING": "#c0392b", "ISR": "#8e44ad"}
TASK_COLORS = {"H": "#e74c3c", "B": "#2980b9"}
TEXT_PALETTE = {**{"DORMANT": "#7f8c8d", "READY": "#d68910"}, **{k: v for k, v in STATE_COLORS.items()
                                                                 if k not in ("DORMANT", "READY")},
                **TASK_COLORS}          # slightly darker DORMANT / READY for legibility on light bg
OK_C, KO_C = "#1e8449", "#c0392b"
POS = {"DORMANT": (110, 270), "READY": (430, 270), "RUNNING": (820, 270),
       "WAITING": (625, 80), "ISR": (820, 470)}
CANVAS_W, CANVAS_H = 960, 540
ROW_Y = {"avant": 40, "après": 270}
BOX_X0, BOX_DX = 200, 185


class StatesApp:
    def __init__(self, root, coverage_path=None):
        import tkinter as tk
        from ui_common import Coverage, RichText
        self.tk = tk
        self.root = root
        root.title("Les états µC/OS-II (SysTRe 3.3 à 3.5)")
        root.configure(bg=BG)
        self.cov = Coverage("etats_taches", ALL_CASES, on_pick=self.play_case)
        if coverage_path is not None:
            self.cov.path = coverage_path
            self.cov.status = {}
        self.cov.build(root).pack(side="right", fill="y")
        self.cov.listbox.config(width=52)       # room for the longest labels with their answer
        main = tk.Frame(root, bg=BG)
        main.pack(side="left", fill="both", expand=True)
        top = tk.Frame(main, bg=BG)
        top.pack(pady=(8, 2))
        self.title = tk.Label(top, font=F_TITLE, bg=BG, fg=INK)
        self.title.pack(side="left", padx=10)
        for text, mode, color in (("Mode 1 : une tâche", 1, "#2980b9"),
                                  ("Mode 2 : H et B (préemptif ?)", 2, "#d35400")):
            tk.Button(top, text=text, font=F_MED, bg=color, fg="white", relief="flat",
                      command=lambda m=mode: self.start(m), padx=8).pack(side="left", padx=4)
        self.help_var = tk.BooleanVar(value=False)
        self.help_btn = tk.Checkbutton(top, text="aide : afficher les appels", variable=self.help_var,
                                       font=F_TEXT, bg=BG, command=self.redraw)
        self.help_btn.pack(side="left", padx=8)
        self.question = RichText(main, palette=TEXT_PALETTE, font=("Helvetica", 16), bg="#fff5e6",
                                 fg="#5d4037", width=80, max_lines=4)
        self.question.pack(fill="x", padx=10)
        self.canvas = tk.Canvas(main, width=CANVAS_W, height=CANVAS_H, bg="white", highlightthickness=0)
        self.canvas.pack(padx=10, pady=4)
        self.answers = tk.Frame(main, bg=BG)
        self.answers.pack()
        self.feedback = RichText(main, palette=TEXT_PALETTE, font=F_TEXT, bg=BG, fg="#2c3e50",
                                 width=80, max_lines=5)
        self.feedback.pack(fill="x", padx=10)
        bar = tk.Frame(main, bg=BG)
        bar.pack(pady=6)
        self.b_next = tk.Button(bar, text="Suivant ▶ (Entrée)", font=F_MED, bg="#2980b9", fg="white",
                                relief="flat", command=self.next_question, padx=8)
        self.b_next.pack(side="left", padx=5)
        tk.Button(bar, text="Rejouer", font=F_MED, bg="#2c3e50", fg="white", relief="flat",
                  command=lambda: self.start(self.mode), padx=8).pack(side="left", padx=5)
        self.score_lbl = tk.Label(bar, font=F_MED, bg=BG, fg=INK)
        self.score_lbl.pack(side="left", padx=12)
        root.bind("<Return>", self.on_return)
        self.rng = random.Random()
        self.case = None
        self.start(1)

    # ---------- flow ----------
    def start(self, mode, first=None):
        self.mode = mode
        self.score, self.count, self.n_questions = 0, 0, 12 if mode == 1 else 10
        self.state = "DORMANT"
        self.case = None
        self.title.config(text="Les états µC/OS-II" + (" (fig. 3.1)" if mode == 1 else " (fig. 3.3)"))
        if mode == 1:
            self.help_btn.pack(side="left", padx=8)
        else:
            self.help_btn.pack_forget()
        self.next_question(force=True, case_id=first)

    def play_case(self, case_id):
        """Coverage panel: replay exactly this case (new round if the mode changes or the round is over)."""
        case = CASE_BY_ID[case_id]
        if case["mode"] != self.mode or self.count >= self.n_questions:
            self.start(case["mode"], first=case_id)
        else:
            self.next_question(force=True, case_id=case_id)

    def on_return(self, _ev=None):
        if self.mode == 2 and not self.answered and self.count < self.n_questions:
            self.validate()
        else:
            self.next_question()

    def update_score(self):
        self.score_lbl.config(text=f"Score : {self.score} / {self.count}   "
                                   f"(question {min(self.count + (0 if self.answered else 1), self.n_questions)}"
                                   f"/{self.n_questions})")

    def next_question(self, force=False, case_id=None):
        if not force and not getattr(self, "answered", False):
            return
        for w in self.answers.winfo_children():
            w.destroy()
        self.feedback.set("")
        self.answered = False
        self.taken = None
        self.picks = {"H": None, "B": None}
        if self.count >= self.n_questions:
            self.end_round()
            return
        last = self.case["id"] if self.case else None
        if case_id is not None:
            self.case = CASE_BY_ID[case_id]
        elif self.mode == 1:
            self.case = weighted_pick(M1_CASES, self.cov.status, self.rng,
                                      prefer=lambda c: c["frm"] == self.state, exclude=last)
        else:
            self.case = weighted_pick(M2_CASES, self.cov.status, self.rng, exclude=last)
        c = self.case
        if self.mode == 1:
            self.state = c["frm"]
            self.question.set(f"**Événement :** {colorize(c['text'])}\n"
                              f"→ Clique l'état d'arrivée de la tâche T.")
        else:
            self.question.set(f"**Événement :** {colorize(c['text'])}\n"
                              + colorize("→ Clique l'état de H et celui de B juste après, puis Valide."))
            self.b_valid = self.tk.Button(self.answers, text="Valider (Entrée)", font=F_MED, bg="#7f8c8d",
                                          fg="white", relief="flat", padx=14, state="disabled",
                                          command=self.validate)
            self.b_valid.pack(side="left", padx=8)
        self.update_score()
        self.redraw()

    def end_round(self):
        pct = self.score / max(self.count, 1)
        mood = "Excellent !" if pct >= 0.9 else "Bien !" if pct >= 0.7 else "À retravailler : relis 3.3 et 3.5."
        ok, ko, todo = self.cov.counts()
        self.question.set(f"**Fin de la manche : {self.score}/{self.count}.** {mood}\n"
                          f"- Couverture : {ok} cas réussis, {ko} ratés, {todo} jamais vus.\n"
                          f"- « Rejouer », change de mode, ou choisis un cas dans le panneau Couverture.")
        self.answered = False
        self.update_score()
        self.redraw()

    def click_state(self, s):
        if self.mode != 1 or self.answered or self.count >= self.n_questions:
            return
        c = self.case
        self.answered = True
        self.count += 1
        ok = s == c["to"]
        self.score += ok
        mark = f"{{{OK_C}|✔}}" if ok else f"{{{KO_C}|✘}}"
        head = f"Bonne réponse : {c['to']}" if ok else f"Réponse : {c['to']} (pas {s})"
        self.feedback.set(explanation(mark, head, c["rules"]))
        self.cov.record(c["id"], ok)
        self.taken = (c["frm"], c["to"]) if c["frm"] != c["to"] else None
        self.state = c["to"]
        self.update_score()
        self.redraw()

    def pick_state(self, task, s):
        """Mode 2: the player chooses the state of `task` after the event."""
        if self.mode != 2 or self.answered or self.count >= self.n_questions:
            return
        self.picks[task] = s
        if all(self.picks.values()):
            self.b_valid.config(state="normal", bg="#27ae60")
        self.redraw()

    def validate(self):
        if self.mode != 2 or self.answered or not all(self.picks.values()):
            return
        c = self.case
        self.answered = True
        self.count += 1
        good = {t: self.picks[t] == c["after"][t] for t in ("H", "B")}
        ok = all(good.values())
        self.score += ok
        parts = []
        for t in ("H", "B"):
            mark = f"{{{OK_C}|✔}}" if good[t] else f"{{{KO_C}|✘}}"
            extra = "" if good[t] else f" (pas {self.picks[t]})"
            parts.append(f"{mark} {colorize(t + ' : ' + c['after'][t] + extra)}")
        line1 = "     ".join(parts)
        if running(c["after"]) is None:
            line1 += "   (aucune tâche prête : idle)"
        self.feedback.set(line1 + "\n" + "\n".join("- " + colorize(r) for r in c["rules"]))
        self.cov.record(c["id"], ok)
        self.b_valid.config(state="disabled", bg="#7f8c8d")
        self.update_score()
        self.redraw()

    # ---------- drawing ----------
    def redraw(self):
        self.canvas.delete("all")
        if self.mode == 1:
            self.draw_diagram()
        else:
            self.draw_two_tasks()

    def box(self, s, x, y, w, h, tag=None, active=False, outline=None, dash=None):
        self.canvas.create_rectangle(x - w, y - h, x + w, y + h, fill=STATE_COLORS[s] if active else "white",
                                     outline=outline or STATE_COLORS[s], width=4, tags=tag, dash=dash)
        self.canvas.create_text(x, y, text=s, font=F_STATE, fill="white" if active else STATE_COLORS[s],
                                tags=tag)

    def draw_diagram(self):
        c = self.canvas
        help_on = self.help_var.get()
        offsets = {("READY", "RUNNING"): -28, ("RUNNING", "READY"): 28,
                   ("RUNNING", "ISR"): -28, ("ISR", "RUNNING"): 28}
        for (a, b), label in ARROWS.items():
            (x1, y1), (x2, y2) = POS[a], POS[b]
            hot = self.taken == (a, b)
            col = "#e67e22" if hot else "#7f8c8d"
            wd = 5 if hot else 2
            anc = "center"
            if (a, b) == ("READY", "DORMANT"):
                pts = (x1 - 40, y1 + 34, (x1 + x2) / 2, y1 + 90, x2 + 40, y2 + 34)
                lx, ly = (x1 + x2) / 2, y1 + 104
            elif (a, b) == ("RUNNING", "DORMANT"):
                pts = (x1 - 30, y1 + 34, 450, 420, x2 + 10, y2 + 34)
                lx, ly = 380, 412
            elif (a, b) == ("WAITING", "DORMANT"):
                pts = (x1 - 95, y1, 250, 90, x2 + 10, y2 - 34)
                lx, ly = 300, 70
            elif (a, b) == ("ISR", "READY"):
                pts = (x1 - 95, y1, 520, 470, x2 + 20, y2 + 34)
                lx, ly = 650, 488
            else:
                d = offsets.get((a, b), 0)
                if y1 == y2:
                    sx = 1 if x2 > x1 else -1
                    pts = (x1 + sx * 95, y1 + d, x2 - sx * 95, y2 + d)
                    lx, ly = (x1 + x2) / 2, y1 + d + (-6 if d < 0 else 6)
                    anc = "s" if d < 0 else "n"        # multi-line label fully above / below
                elif x1 == x2:
                    sy = 1 if y2 > y1 else -1
                    pts = (x1 + d, y1 + sy * 34, x2 + d, y2 - sy * 34)
                    lx, ly = x1 + d + (-50 if d < 0 else 50), (y1 + y2) / 2
                else:
                    pts = (x1 + (40 if x2 > x1 else -40), y1 - 34 if y2 < y1 else y1 + 34,
                           x2 + (-40 if x2 > x1 else 40), y2 + 34 if y2 < y1 else y2 - 34)
                    lx, ly = (x1 + x2) / 2 + (-100 if x2 > x1 else 100), (y1 + y2) / 2
            c.create_line(*pts, smooth=True, arrow="last", arrowshape=(14, 17, 6), fill=col, width=wd)
            if help_on or hot:
                c.create_text(lx, ly, text=label.replace("\n", "  ") if len(pts) == 6 else label,
                              font=("Helvetica", 11, "bold") if hot else F_ARROW,
                              fill="#d35400" if hot else "#555", justify="center", anchor=anc)
        for s, (x, y) in POS.items():
            tag = "st_" + s
            self.box(s, x, y, 95, 34, tag=tag, active=(s == self.state))
            c.tag_bind(tag, "<Button-1>", lambda e, s=s: self.click_state(s))
        x, y = POS[self.state]
        c.create_oval(x + 70, y - 52, x + 100, y - 22, fill="#f1c40f", outline=INK, width=2)
        c.create_text(x + 85, y - 37, text="T", font=("Helvetica", 12, "bold"))
        c.create_text(10, CANVAS_H - 22, anchor="w", font=("Helvetica", 11), fill="#777", width=690,
                      text="Une seule tâche RUNNING ; l'ordonnanceur est invoqué dès qu'une tâche entre "
                           "dans READY ; pas d'état « terminé » : OSTaskDel() → DORMANT.")

    def draw_two_tasks(self):
        c = self.canvas
        if self.count >= self.n_questions and not self.answered:
            c.create_text(CANVAS_W / 2, CANVAS_H / 2, text="Manche terminée", font=F_TITLE, fill="#555")
            return
        case = self.case
        kern = "noyau PRÉEMPTIF" if case["preemptive"] else "noyau NON PRÉEMPTIF"
        c.create_text(CANVAS_W - 20, ROW_Y["avant"], anchor="e", text=kern, font=F_TITLE,
                      fill="#1e8449" if case["preemptive"] else "#c0392b")
        for label in ("avant", "après"):
            y0 = ROW_Y[label]
            title = ("Avant l'événement" if label == "avant" else
                     "Après l'événement" + ("" if self.answered else " : clique un état par tâche"))
            c.create_text(20, y0, anchor="w", text=title, font=F_MED, fill=INK)
            for i, t in enumerate(("H", "B")):
                y = y0 + 60 + i * 85
                c.create_oval(20, y - 30, 80, y + 30, fill=TASK_COLORS[t], outline="")
                c.create_text(50, y, text=t, font=F_TITLE, fill="white")
                c.create_text(50, y + 40, text="prio haute" if t == "H" else "prio basse",
                              font=("Helvetica", 9), fill=TASK_COLORS[t])
                for k, s in enumerate(TASK_STATES):
                    x = BOX_X0 + k * BOX_DX
                    if label == "avant":
                        self.box(s, x, y, 82, 28, active=(case["states"][t] == s))
                        continue
                    tag = f"pick_{t}_{s}"
                    pick = self.picks[t]
                    if not self.answered:
                        self.box(s, x, y, 82, 28, tag=tag, active=(pick == s))
                        c.tag_bind(tag, "<Button-1>", lambda e, t=t, s=s: self.pick_state(t, s))
                    else:
                        truth = case["after"][t]
                        self.box(s, x, y, 82, 28, active=(truth == s))
                        if pick == s and pick != truth:      # the player's wrong choice
                            c.create_rectangle(x - 86, y - 32, x + 86, y + 32, outline=KO_C, width=3,
                                               dash=(6, 4))
                if label == "après" and self.answered:
                    ok = self.picks[t] == case["after"][t]
                    c.create_text(BOX_X0 + 4 * BOX_DX - 40, y, text="✔" if ok else "✘", font=F_TITLE,
                                  fill=OK_C if ok else KO_C)
        c.create_line(CANVAS_W / 2, ROW_Y["avant"] + 195, CANVAS_W / 2, ROW_Y["après"] - 18, arrow="last",
                      width=3, fill="#7f8c8d", arrowshape=(12, 14, 5))
        c.create_text(CANVAS_W - 20, CANVAS_H - 30, anchor="e", font=("Helvetica", 11), fill="#777",
                      width=CANVAS_W - 40, justify="right",
                      text="Préemptif : dès qu'une tâche plus prioritaire est prête, elle obtient le processeur.\n"
                           "Non préemptif : la tâche en cours garde le CPU jusqu'à ce qu'elle le rende.")


# ======================================================================
# Smoke test: drive every callback in a real window
# ======================================================================

def smoke(root, app, shot_dir=None):
    steps = []

    def shot(name):
        if not shot_dir:
            return
        try:
            from PIL import ImageGrab
            root.update()
            x, y = root.winfo_rootx(), root.winfo_rooty()
            img = ImageGrab.grab(bbox=(x, y, x + root.winfo_width(), y + root.winfo_height()))
            img.save(f"{shot_dir}/{name}.png")
            steps.append(f"shot {name}")
        except Exception as exc:        # screenshot is optional
            steps.append(f"shot {name} failed: {exc}")

    def run():
        cov = app.cov
        # mode 1: right then wrong answer
        c = app.case
        app.click_state(c["to"])
        assert cov.status[c["id"]] == "ok" and app.score == 1
        app.next_question()
        c = app.case
        wrong = next(s for s in STATES if s != c["to"])
        app.click_state(wrong)
        assert cov.status[c["id"]] == "ko" and app.count == 2
        shot("mode1_feedback")
        app.next_question()
        steps.append("mode 1")
        # coverage panel: open, double-click a mode-2 row -> exact case in mode 2
        cov._toggle()
        target = "m2:NP:H=WAITING:B=RUNNING:wake_isr"
        idx = cov._row_ids.index(target)
        cov.listbox.selection_clear(0, "end")
        cov.listbox.selection_set(idx)
        cov._clicked()
        assert app.mode == 2 and app.case["id"] == target
        steps.append("double-click")
        # mode 2: H right, B wrong -> case recorded ko
        app.validate()
        assert not app.answered                      # needs both picks
        app.pick_state("H", "READY")
        app.pick_state("B", "WAITING")
        app.validate()
        assert app.answered and cov.status[target] == "ko" and app.score == 0
        shot("mode2_feedback")
        app.next_question()
        case = app.case
        for t in ("H", "B"):
            app.pick_state(t, case["after"][t])
        app.on_return()
        assert cov.status[case["id"]] == "ok" and app.score == 1
        steps.append("mode 2")
        # random among undone, spoiler off, double-click a mode-1 row while in mode 2
        cov._pick_random_todo()
        assert cov.status.get(app.case["id"]) != "ok"
        cov.spoil_var.set(False)
        cov._spoil_changed()
        assert any("→" in cov.listbox.get(i) for i in range(cov.listbox.size()) if cov._row_ids[i])
        idx = cov._row_ids.index("m1:ISR:intexit_nonpre")
        cov.listbox.selection_clear(0, "end")
        cov.listbox.selection_set(idx)
        cov._clicked()
        assert app.mode == 1 and app.state == "ISR"
        shot("mode1_question_panel")
        app.click_state("RUNNING")
        assert cov.status["m1:ISR:intexit_nonpre"] == "ok"
        # play a whole round to its end
        while app.count < app.n_questions:
            app.next_question(force=True)
            app.click_state(app.case["to"])
        app.next_question()
        assert "Fin de la manche" in app.question.get("1.0", "end")
        steps.append("panel + end of round")
        print("etats_taches smoke OK:", ", ".join(steps), "| couverture", cov.counts())
        root.destroy()

    root.after(400, run)


def main():
    import tkinter as tk
    root = tk.Tk()
    if "--smoke" in sys.argv:
        import tempfile
        from pathlib import Path
        app = StatesApp(root, coverage_path=Path(tempfile.mkdtemp()) / "cov.json")
        shot_dir = sys.argv[sys.argv.index("--shot") + 1] if "--shot" in sys.argv else None
        smoke(root, app, shot_dir)
    else:
        StatesApp(root)
    root.mainloop()


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    main()
