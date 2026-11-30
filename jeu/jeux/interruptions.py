#!/usr/bin/env python3
"""Interrupt timing game ("Chrono d'interruption").

Course sections 3.5, 3.7, 3.8 (fig. 3.3, 3.4, 3.5), Labrosse definitions:
  - interrupt latency  = max time interrupts are masked + time to start the
                         first instruction of the ISR (vector branch)
  - interrupt response = latency + CPU context save + OSIntEnter()
                         (instant where the useful ISR code starts)
  - interrupt recovery = OSIntExit() (scheduler) + context restore + RETI
The latency of the course is a BOUND (worst case: the request arrives right when a
masked section starts); a given occurrence may wait less, or not at all.

Run:  python3 interruptions.py            (game)
      python3 interruptions.py --selftest (logic tests, no window)
      python3 interruptions.py --smoke    (open the window briefly then quit)
"""
import argparse
import random
import re
import sys
from dataclasses import dataclass, replace

# ======================================================================
# Logic (no tkinter here)
# ======================================================================


def fmt(x):
    """French number formatting: 12.5 -> '12,5', 12.0 -> '12'."""
    x = round(x, 3)
    if abs(x - round(x)) < 1e-9:
        return str(int(round(x)))
    return ("%g" % x).replace(".", ",")


def parse_number(text):
    """Parse a number typed by the user (accepts ',' as decimal separator)."""
    text = text.strip().replace(",", ".").replace("µs", "").replace("us", "").strip()
    return float(text)


def course_budget(mask=12.0, vector=0.5, save_enter=3.0, isr=6.0, exit_restore=4.0):
    """Course example (3.8): returns (latency, response, woken task start)."""
    latency = mask + vector
    response = latency + save_enter
    start = response + isr + exit_restore
    return latency, response, start


WOKEN_NAME = {"higher": "A", "lower": "C", "none": None}


@dataclass
class IntParams:
    mask: float        # max duration interrupts stay masked (length of a masked section)
    vector: float      # branch to the interrupt vector
    save_ctx: float    # CPU context save
    os_enter: float    # OSIntEnter() (preemptive kernel only)
    isr: float         # useful ISR code
    os_exit: float     # OSIntExit() + scheduler (preemptive kernel only)
    restore: float     # context restore + RETI
    preemptive: bool = True
    b_yield: float = 0.0   # B still runs this long after resuming before it blocks / yields
    woken: str = "higher"  # ISR makes ready: 'higher' (A > B), 'lower' (C < B) or 'none'
    it_at: float = 0.0     # time since the masked section started when the IT arrives
    #                        (0 = worst case; >= mask: the section is already over)

    # ---- bounds (definitions of the course) ----
    def latency(self):
        """Maximum (guaranteed) interrupt latency."""
        return self.mask + self.vector

    def max_response(self):
        return self.latency() + self.save_ctx + (self.os_enter if self.preemptive else 0.0)

    # ---- this occurrence ----
    def wait(self):
        """Time this request waits for the masked section to end."""
        return max(0.0, self.mask - self.it_at)

    def occ_latency(self):
        return self.wait() + self.vector

    def response(self):
        return self.occ_latency() + self.save_ctx + (self.os_enter if self.preemptive else 0.0)

    def recovery(self):
        return (self.os_exit if self.preemptive else 0.0) + self.restore

    def isr_end(self):
        return self.response() + self.isr

    def return_time(self):
        """Instant where the interrupt return is complete (a task starts / resumes)."""
        return self.isr_end() + self.recovery()

    def woken_name(self):
        return WOKEN_NAME[self.woken]

    def task_after_return(self):
        """Which task runs right after the interrupt return."""
        return "A" if (self.preemptive and self.woken == "higher") else "B"

    def woken_start(self):
        """Start date of the task made ready by the ISR (None if it woke nobody)."""
        if self.woken == "none":
            return None
        if self.task_after_return() == self.woken_name():
            return self.return_time()
        return self.return_time() + self.b_yield

    def intervals(self):
        """Correct [start, end] of the three characteristic times (this occurrence)."""
        return {
            "latence": (0.0, self.occ_latency()),
            "réponse": (0.0, self.response()),
            "retour": (self.isr_end(), self.return_time()),
        }

    def segments(self):
        """Timeline: list of (key, label, start, end, color). t=0 is the IT request."""
        st = -self.it_at
        segs = [("B0", "tâche B", st - 4.0, st, "#7fb3e6"),
                ("mask", "IT masquées", st, st + self.mask, "#c9c9c9")]
        if st + self.mask < 0:
            segs.append(("Bm", "tâche B", st + self.mask, 0.0, "#7fb3e6"))
        t = self.wait()
        steps = [("vector", "vecteur", self.vector, "#e0a35a"),
                 ("save", "sauv. ctx", self.save_ctx, "#f4d35e")]
        if self.preemptive:
            steps.append(("enter", "OSIntEnter", self.os_enter, "#ee964b"))
        steps.append(("isr", "code utile ISR", self.isr, "#e85d75"))
        if self.preemptive:
            steps.append(("exit", "OSIntExit (ordo.)", self.os_exit, "#ee964b"))
        steps.append(("restore", "rest. ctx + RETI", self.restore, "#f4d35e"))
        for key, label, d, col in steps:
            segs.append((key, label, t, t + d, col))
            t += d
        if self.task_after_return() == "A":
            segs.append(("A", "tâche A", t, t + 5.0, "#7ad37a"))
        elif self.woken == "none":
            segs.append(("B1", "tâche B (reprend)", t, t + 5.0, "#7fb3e6"))
        else:
            w = self.woken_name()
            segs.append(("B1", "tâche B (jusqu'à céder)", t, t + self.b_yield, "#7fb3e6"))
            t += self.b_yield
            segs.append((w, "tâche %s" % w, t, t + 5.0, "#7ad37a" if w == "A" else "#b5a3e0"))
        return segs

    def boundaries(self):
        pts = set()
        for _, _, s, e, _ in self.segments():
            pts.add(round(s, 3))
            pts.add(round(e, 3))
        return sorted(pts)


def _half(rng, lo, hi):
    return rng.randint(int(lo * 2), int(hi * 2)) / 2.0


def random_params(preemptive, rng=random, woken=None, it_at=0.0):
    if woken is None:
        woken = rng.choice(["higher", "higher", "lower", "none"] if preemptive
                           else ["higher", "higher", "none"])
    return IntParams(mask=_half(rng, 2, 14), vector=rng.choice([0.5, 1.0]),
                     save_ctx=_half(rng, 1, 3), os_enter=_half(rng, 0.5, 1.5),
                     isr=_half(rng, 2, 9), os_exit=_half(rng, 1, 3), restore=_half(rng, 1, 2),
                     preemptive=preemptive, b_yield=float(rng.randint(3, 12)), woken=woken,
                     it_at=it_at)


def course_params():
    """Course example split into separate steps (save+enter = 3, exit+restore = 4)."""
    return IntParams(mask=12, vector=0.5, save_ctx=2, os_enter=1, isr=6,
                     os_exit=2.5, restore=1.5, preemptive=True)


def woken_sentence(p):
    return {"higher": "L'ISR rend prête la tâche A, PLUS prioritaire que B.",
            "lower": "L'ISR rend prête la tâche C, MOINS prioritaire que B.",
            "none": "L'ISR ne réveille AUCUNE tâche (simple acquittement)."}[p.woken]


def who_explanation(p):
    if not p.preemptive:
        return ("En non préemptif, l'ISR revient TOUJOURS à la tâche interrompue (pas "
                "d'ordonnanceur) : B repart%s." % (
                    ", et A attend que B rende la main" if p.woken == "higher" else ""))
    if p.woken == "higher":
        return ("En préemptif, la sortie d'ISR (OSIntExit) appelle l'ordonnanceur : A, plus "
                "prioritaire, démarre dès la fin du retour d'IT.")
    if p.woken == "lower":
        return ("OSIntExit() appelle quand même l'ordonnanceur (son coût est payé), mais C est "
                "MOINS prioritaire que B : retour à B. C attendra que B se bloque ou cède.")
    return ("OSIntExit() passe quand même par l'ordonnanceur (son coût est payé), qui ne trouve "
            "personne de plus prioritaire que B : retour à B. La tâche de repos ne tourne que si "
            "rien d'autre n'est prêt.")


def who_options(p):
    if p.woken == "higher":
        opts = [("La tâche A (réveillée)", "A"), ("La tâche B (interrompue)", "B")]
    elif p.woken == "lower":
        opts = [("La tâche C (réveillée)", "C"), ("La tâche B (interrompue)", "B")]
    else:
        opts = [("La tâche B (interrompue)", "B"), ("La tâche de repos (idle)", "idle")]
    return opts


def describe(p, combined=False):
    """French description of the timing parameters."""
    lines = ["IT masquées au plus %s µs" % fmt(p.mask),
             "branchement vecteur %s µs" % fmt(p.vector)]
    if combined:
        lines += ["sauvegarde du contexte + OSIntEnter() %s µs" % fmt(p.save_ctx + p.os_enter),
                  "code utile de l'ISR %s µs" % fmt(p.isr),
                  "OSIntExit() + restauration %s µs" % fmt(p.os_exit + p.restore)]
        return " ; ".join(lines) + "."
    lines.append("sauvegarde du contexte %s µs" % fmt(p.save_ctx))
    if p.preemptive:
        lines.append("OSIntEnter() %s µs" % fmt(p.os_enter))
    lines.append("code utile de l'ISR %s µs" % fmt(p.isr))
    if p.preemptive:
        lines.append("OSIntExit() + ordonnanceur %s µs" % fmt(p.os_exit))
    lines.append("restauration + RETI %s µs" % fmt(p.restore))
    return " ; ".join(lines) + "."


def _kernel(p):
    return "PRÉEMPTIF" if p.preemptive else "NON PRÉEMPTIF"


def _chain(p):
    """Detailed computation of this occurrence, as a French sentence."""
    w = fmt(p.wait())
    txt = "attente du démasquage %s µs, latence %s + %s = %s ; réponse %s + %s%s = %s ; " % (
        w, w, fmt(p.vector), fmt(p.occ_latency()), fmt(p.occ_latency()), fmt(p.save_ctx),
        (" + " + fmt(p.os_enter)) if p.preemptive else "", fmt(p.response()))
    txt += "fin ISR %s + %s = %s ; retour %s%s = %s, d'où fin du retour à %s µs" % (
        fmt(p.response()), fmt(p.isr), fmt(p.isr_end()),
        (fmt(p.os_exit) + " + ") if p.preemptive else "", fmt(p.restore), fmt(p.recovery()),
        fmt(p.return_time()))
    ws = p.woken_start()
    if ws is not None and ws != p.return_time():
        txt += " ; B reprend puis cède %s µs plus tard : %s démarre à %s µs" % (
            fmt(p.b_yield), p.woken_name(), fmt(ws))
    return txt + "."


def Q(kind, text, answer, expl, options=None):
    return {"kind": kind, "text": text, "answer": answer, "expl": expl, "options": options}


CALC_VARIANTS = ("start", "occurrence", "missing", "compare", "budget")


def _start_questions(p):
    qs = [Q("who", "Juste après le retour d'interruption, quelle tâche s'exécute ?",
            p.task_after_return(), who_explanation(p), who_options(p))]
    if p.task_after_return() == "A":
        qs.append(Q("num", "Date de démarrage de A (µs après la requête) ?", p.return_time(),
                    _chain(p)))
    else:
        qs.append(Q("num", "Date à laquelle B reprend le processeur (µs après la requête) ?",
                    p.return_time(), _chain(p) + (" Même sans changement de tâche, le retour "
                                                  "paie OSIntExit()." if p.preemptive else "")))
        if p.woken != "none":
            w = p.woken_name()
            qs.append(Q("num", "Date de démarrage de %s (µs après la requête) ?" % w,
                        p.woken_start(), "%s attend que B rende la main : %s + %s = %s µs." % (
                            w, fmt(p.return_time()), fmt(p.b_yield), fmt(p.woken_start()))))
    return qs


def make_calc_round(preemptive, rng=random, variant=None, sub=None):
    """One round of the 'compute' mode.

    Returns a dict: variant, sub, prm, prm2 (or None), intro (French), questions.
    """
    variant = variant or rng.choice(("start", "start") + CALC_VARIANTS[1:])
    prm2 = None
    if variant == "start":
        p = random_params(preemptive, rng)
        intro = "Noyau %s. La tâche B tourne ; une IT arrive (t = 0). " % _kernel(p) + \
            describe(p) + " " + woken_sentence(p)
        if p.woken_start() is not None and p.woken_start() != p.return_time():
            intro += " B rendra la main %s µs après avoir repris le processeur." % fmt(p.b_yield)
        qs = _start_questions(p)
    elif variant == "occurrence":
        sub = sub or rng.choice(["mid", "mid", "after"])
        p = random_params(preemptive, rng, woken="higher")
        p.mask = max(p.mask, 3.0)
        p.it_at = _half(rng, 0.5, p.mask - 0.5) if sub == "mid" else p.mask + _half(rng, 0.5, 5)
        where = ("la section masquée a commencé %s µs AVANT la requête" % fmt(p.it_at)
                 if sub == "mid" else "la dernière section masquée s'est terminée %s µs AVANT "
                 "la requête (IT démasquées)" % fmt(p.it_at - p.mask))
        intro = ("Noyau %s. Les sections critiques masquent les IT au plus %s µs. Cette fois, "
                 "%s. " % (_kernel(p), fmt(p.mask), where)) + describe(p)
        meas = ("Mesure de cette occurrence : attente %s µs (au lieu de %s au pire) + vecteur "
                "%s = %s µs. " % (fmt(p.wait()), fmt(p.mask), fmt(p.vector),
                                   fmt(p.occ_latency())))
        bound = ("La latence garantie reste la BORNE %s + %s = %s µs : pire cas, requête arrivée "
                 "pile au début d'une section masquée. Une mesure est toujours ≤ la borne ; on "
                 "dimensionne sur la borne." % (fmt(p.mask), fmt(p.vector), fmt(p.latency())))
        qs = [Q("num", "Latence de CETTE occurrence (requête → 1re instruction de l'ISR), en µs ?",
                p.occ_latency(), meas + bound),
              Q("num", "Latence d'interruption MAXIMALE garantie par ce noyau (µs) ?",
                p.latency(), bound)]
        if rng.random() < 0.5:
            qs.append(Q("num", "Pour cette occurrence, date de début du code utile de l'ISR ?",
                        p.response(), _chain(p) + " (borne : réponse max %s µs.)" %
                        fmt(p.max_response())))
    elif variant == "missing":
        p = random_params(preemptive, rng, woken="higher")
        terms = [("mask", "durée max de masquage des IT"), ("vector", "branchement vecteur"),
                 ("save_ctx", "sauvegarde du contexte"), ("isr", "code utile de l'ISR"),
                 ("restore", "restauration + RETI")]
        if p.preemptive:
            terms += [("os_enter", "OSIntEnter()"), ("os_exit", "OSIntExit() + ordonnanceur")]
        else:
            terms += [("b_yield", "temps que B tourne encore avant de rendre la main")]
        key, lab = rng.choice(terms)
        total = p.woken_start()
        known = describe(p).rstrip(".").split(" ; ")
        hide = {"mask": "IT masquées", "vector": "branchement", "save_ctx": "sauvegarde",
                "isr": "code utile", "restore": "restauration", "os_enter": "OSIntEnter",
                "os_exit": "OSIntExit", "b_yield": None}[key]
        known = [x for x in known if not (hide and x.startswith(hide))]
        if not p.preemptive and key != "b_yield":
            known.append("B rend la main %s µs après avoir repris" % fmt(p.b_yield))
        intro = ("Noyau %s. Terme manquant ! On sait : %s. L'ISR réveille A (plus prioritaire "
                 "que B) et, au pire, A démarre %s µs après la requête." % (
                     _kernel(p), " ; ".join(known), fmt(total)))
        qs = [Q("num", "Que vaut « %s » (µs) ?" % lab, getattr(p, key),
                "%s = %s − (somme des autres termes) = %s µs. Détail : %s" % (
                    lab, fmt(total), fmt(getattr(p, key)), _chain(p))),
              Q("num", "Et la latence d'interruption (µs) ?", p.latency(),
                "Latence = masquage max + vecteur = %s + %s = %s µs." % (
                    fmt(p.mask), fmt(p.vector), fmt(p.latency())))]
    elif variant == "compare":
        p = random_params(True, rng, woken="higher")
        prm2 = replace(p, preemptive=False)
        d = prm2.woken_start() - p.woken_start()
        intro = ("Même jeu de valeurs, deux noyaux. " + describe(p) + " L'ISR réveille A, plus "
                 "prioritaire que B. En non préemptif, B tourne encore %s µs après avoir repris "
                 "avant de rendre la main." % fmt(p.b_yield))
        qs = [Q("who", "Noyau NON préemptif : quelle tâche s'exécute juste après le retour d'IT ?",
                "B", who_explanation(prm2), who_options(prm2)),
              Q("num", "Noyau PRÉEMPTIF : date de démarrage de A (µs) ?", p.woken_start(),
                _chain(p)),
              Q("num", "Noyau NON PRÉEMPTIF : date de démarrage de A (µs) ?",
                prm2.woken_start(),
                _chain(prm2) + " Écart avec le préemptif : %s µs (on économise OSIntEnter + "
                "OSIntExit = %s µs, mais on attend le reste de B, %s µs)." % (
                    fmt(d), fmt(p.os_enter + p.os_exit), fmt(p.b_yield)))]
    else:   # course budget 12 / 0.5 / 3 / 6 / 4
        p = course_params()
        sub = sub or rng.choice(["direct", "inverse", "isr"])
        if sub == "inverse":
            target = rng.choice([20.5, 22.0, 23.5, 30.5])
            p.mask = target - 13.5
            intro = ("Budget du cours, noyau préemptif : vecteur 0,5 µs ; sauvegarde + "
                     "OSIntEnter 3 µs ; ISR 6 µs ; OSIntExit + restauration 4 µs. On exige que "
                     "la tâche réveillée (plus prioritaire) démarre au plus %s µs après "
                     "l'événement." % fmt(target))
            qs = [Q("num", "Durée MAXIMALE de masquage des IT autorisée (µs) ?", p.mask,
                    "%s − 0,5 − 3 − 6 − 4 = %s µs. Le masquage est le terme dominant : c'est lui "
                    "qu'un RTOS réduit en priorité." % (fmt(target), fmt(p.mask))),
                  Q("num", "Latence d'interruption correspondante (µs) ?", p.latency(),
                    "%s + 0,5 = %s µs." % (fmt(p.mask), fmt(p.latency())))]
        else:
            if sub == "isr":
                p.isr = rng.choice([2.0, 3.5, 4.0, 10.0])
            lat, resp, start = course_budget(isr=p.isr)
            intro = "Budget du cours, noyau préemptif : " + describe(p, combined=True) + \
                " L'ISR réveille une tâche plus prioritaire que celle interrompue."
            qs = [Q("num", "Latence d'interruption (µs) ?", lat, "12 + 0,5 = 12,5 µs."),
                  Q("num", "Temps de réponse : début du code utile de l'ISR (µs) ?", resp,
                    "12,5 + 3 = 15,5 µs."),
                  Q("num", "Date de démarrage de la tâche réveillée (µs) ?", start,
                    "15,5 + %s + 4 = %s µs." % (fmt(p.isr), fmt(start)))]
    return {"variant": variant, "sub": sub, "prm": p, "prm2": prm2, "intro": intro,
            "questions": qs}


# ---------------- nested interrupts (fig. 3.4) ----------------

@dataclass
class Irq:
    name: str
    prio: int      # higher = more urgent
    arrival: int   # µs
    dur: int       # µs of ISR code


MASKED = "masquées"   # timeline piece: the task runs with interrupts masked


def simulate_nested(irqs, mask_until=0):
    """Priority-nested ISRs (integer µs). Returns (timeline, finish_order).

    timeline: list of (name | 'tâche' | MASKED, start, end) contiguous pieces.
    Until mask_until the task runs with interrupts masked: requests stay pending.
    A new IRQ more urgent than the running ISR preempts it; a less urgent one
    stays pending until all more urgent ISRs are done.
    """
    remaining = {q.name: q.dur for q in irqs}
    t = 0
    order = []
    timeline = []
    horizon = max(q.arrival for q in irqs) + sum(q.dur for q in irqs) + mask_until + 2
    while t < horizon and len(order) < len(irqs):
        ready = [q for q in irqs if q.arrival <= t and remaining[q.name] > 0]
        if t < mask_until:
            cur = MASKED
        else:
            cur = max(ready, key=lambda q: q.prio).name if ready else "tâche"
        if timeline and timeline[-1][0] == cur and timeline[-1][2] == t:
            timeline[-1] = (cur, timeline[-1][1], t + 1)
        else:
            timeline.append((cur, t, t + 1))
        if cur in remaining:
            remaining[cur] -= 1
            if remaining[cur] == 0:
                order.append(cur)
        t += 1
    timeline.append(("tâche", t, t + 3))
    return timeline, order


def isr_starts(timeline):
    starts = {}
    for name, s, _ in timeline:
        starts.setdefault(name, s)
    return starts


def nested_features(irqs, mask_until=0):
    tl, _ = simulate_nested(irqs, mask_until)
    st = isr_starts(tl)
    f = set()
    if any(sum(1 for n, _, _ in tl if n == q.name) >= 2 for q in irqs):
        f.add("preempts")
    if any(st[q.name] > q.arrival and q.arrival >= mask_until for q in irqs):
        f.add("waits")
    if sum(1 for q in irqs if q.arrival < mask_until) >= 2:
        f.add("masked2")
    return f


def random_nested(rng=random):
    """Returns (irqs, mask_until). Names IT 1..3 follow arrival order."""
    kind = rng.choice(["nest", "wait", "masked", "random"])
    mask = 0
    if kind == "nest":          # fig. 3.4: increasing priorities, each interrupts the previous
        a1 = rng.randint(1, 3)
        d1, d2 = rng.randint(6, 9), rng.randint(4, 7)
        a2 = a1 + rng.randint(1, 3)
        a3 = a2 + rng.randint(1, 2)
        spec = [(1, a1, d1), (2, a2, d2), (3, a3, rng.randint(2, 5))]
    elif kind == "wait":        # a less urgent IT arrives during a more urgent ISR
        a1, d1 = rng.randint(1, 3), rng.randint(5, 8)
        a2 = a1 + rng.randint(1, d1 - 1)
        p2 = rng.choice([1, 2])
        a3 = a2 + rng.randint(1, 6)
        spec = [(3, a1, d1), (p2, a2, rng.randint(2, 5)), (3 - p2, a3, rng.randint(2, 6))]
    elif kind == "masked":      # two IT arrive while the task masks interrupts
        mask = rng.randint(5, 8)
        a1, a2 = sorted(rng.sample(range(1, mask), 2))
        a3 = rng.choice([x for x in range(1, 15) if x not in (a1, a2)])
        prios = [1, 2, 3]
        rng.shuffle(prios)
        spec = [(prios[0], a1, rng.randint(2, 5)), (prios[1], a2, rng.randint(2, 5)),
                (prios[2], a3, rng.randint(2, 5))]
    else:
        prios = [1, 2, 3]
        rng.shuffle(prios)
        arr = rng.sample(range(1, 12), 3)
        spec = [(prios[i], arr[i], rng.randint(3, 8)) for i in range(3)]
    spec.sort(key=lambda x: x[1])
    irqs = [Irq("IT %d" % (i + 1), pr, a, d) for i, (pr, a, d) in enumerate(spec)]
    return irqs, mask


def nested_question(irqs, mask_until=0):
    """Numeric follow-up: (text, answer, explanation)."""
    tl, order = simulate_nested(irqs, mask_until)
    st = isr_starts(tl)
    q = max(irqs, key=lambda q: (st[q.name] - q.arrival, q.prio))
    delay = st[q.name] - q.arrival
    if delay > 0:
        if q.arrival < mask_until:
            why = ("les IT sont masquées jusqu'à %d µs ; au démasquage, les IT en attente sont "
                   "servies par PRIORITÉ, pas par ordre d'arrivée" % mask_until)
        else:
            why = ("une ISR plus prioritaire est en cours : une IT moins prioritaire n'interrompt "
                   "pas, elle reste en attente")
        return ("À quelle date (µs) l'ISR de %s commence-t-elle ?" % q.name, st[q.name],
                "%s arrive à %d µs mais ne démarre qu'à %d µs (%d µs d'attente) : %s." % (
                    q.name, q.arrival, st[q.name], delay, why))
    last = tl[-2][2]
    return ("À quelle date (µs) la tâche interrompue reprend-elle ?", last,
            "Toutes les ISR doivent finir avant que la tâche reprenne : %d µs." % last)


# ======================================================================
# Self-test
# ======================================================================

def _close(a, b):
    return abs(a - b) < 1e-9


def selftest():
    lat, resp, start = course_budget(12, 0.5, 3, 6, 4)
    assert _close(lat, 12.5) and _close(resp, 15.5) and _close(start, 25.5), (lat, resp, start)
    p = course_params()
    assert _close(p.latency(), 12.5) and _close(p.occ_latency(), 12.5)
    assert _close(p.response(), 15.5) and _close(p.recovery(), 4.0)
    assert _close(p.woken_start(), 25.5) and p.task_after_return() == "A"
    assert p.intervals()["retour"] == (21.5, 25.5)
    # non-preemptive: no OSIntEnter/OSIntExit, A waits for B to yield
    q = IntParams(12, 0.5, 2, 1, 6, 2.5, 1.5, preemptive=False, b_yield=7)
    assert _close(q.response(), 14.5) and _close(q.recovery(), 1.5)
    assert q.task_after_return() == "B"
    assert _close(q.woken_start(), 14.5 + 6 + 1.5 + 7)
    # preemptive, ISR wakes a LOWER priority task: OSIntExit still paid, back to B
    lo = replace(course_params(), woken="lower", b_yield=5)
    assert lo.task_after_return() == "B" and _close(lo.return_time(), 25.5)
    assert _close(lo.woken_start(), 30.5) and "MOINS prioritaire" in who_explanation(lo)
    assert lo.segments()[-1][0] == "C" and lo.segments()[-2][0] == "B1"
    # preemptive, ISR wakes nobody: back to B, recovery still includes OSIntExit
    no = replace(course_params(), woken="none")
    assert no.task_after_return() == "B" and no.woken_start() is None
    assert _close(no.recovery(), 4.0) and _close(no.return_time(), 25.5)
    # occurrence in the middle of a masked section: latency < max latency
    mid = replace(course_params(), it_at=5)
    assert _close(mid.wait(), 7) and _close(mid.occ_latency(), 7.5) and _close(mid.latency(), 12.5)
    assert mid.occ_latency() < mid.latency() and _close(mid.response(), 10.5)
    assert mid.segments()[1] == ("mask", "IT masquées", -5, 7, "#c9c9c9")
    aft = replace(course_params(), it_at=15)
    assert _close(aft.wait(), 0) and _close(aft.occ_latency(), 0.5)
    assert [s[0] for s in aft.segments()[:4]] == ["B0", "mask", "Bm", "vector"]
    # compare preemptive / non-preemptive on the same values
    cr = make_calc_round(True, random.Random(3), variant="compare")
    pp, pn = cr["prm"], cr["prm2"]
    assert _close(pn.woken_start() - pp.woken_start(), pp.b_yield - pp.os_enter - pp.os_exit)
    # missing term: the answer is consistent with the announced total
    rng = random.Random(7)
    for _ in range(200):
        r = make_calc_round(rng.random() < 0.5, rng, variant="missing")
        qq = r["questions"][0]
        key = next(k for k in ("mask", "vector", "save_ctx", "isr", "restore", "os_enter",
                               "os_exit", "b_yield") if _close(getattr(r["prm"], k), qq["answer"]))
        assert key
    # course budget sub-variants
    b = make_calc_round(True, rng, variant="budget", sub="direct")
    assert [x["answer"] for x in b["questions"]] == [12.5, 15.5, 25.5]
    b = make_calc_round(True, rng, variant="budget", sub="inverse")
    assert _close(b["prm"].woken_start(), b["prm"].mask + 13.5)
    b = make_calc_round(True, rng, variant="budget", sub="isr")
    assert _close(b["questions"][2]["answer"], b["prm"].woken_start())
    # timelines are contiguous
    for prm in (p, q, lo, no, mid, aft):
        segs = prm.segments()
        for a, c in zip(segs, segs[1:]):
            assert _close(a[3], c[2]), (a, c)
    # fig. 3.4: increasing priorities, each interrupts the previous one
    tl, order = simulate_nested([Irq("IT 1", 1, 0, 10), Irq("IT 2", 2, 2, 6), Irq("IT 3", 3, 4, 2)])
    assert order == ["IT 3", "IT 2", "IT 1"], order
    # a less urgent IRQ arriving during a more urgent ISR waits
    irqs = [Irq("IT 1", 3, 1, 5), Irq("IT 2", 1, 2, 2), Irq("IT 3", 2, 3, 2)]
    tl, order = simulate_nested(irqs)
    assert order == ["IT 1", "IT 3", "IT 2"], order
    assert isr_starts(tl)["IT 2"] == 8 and "waits" in nested_features(irqs)
    txt, ans, expl = nested_question(irqs)
    assert "IT 2" in txt and ans == 8 and "attente" in expl
    # two IRQs while interrupts are masked: served by priority at unmasking
    irqs = [Irq("IT 1", 1, 1, 3), Irq("IT 2", 3, 3, 2), Irq("IT 3", 2, 12, 2)]
    tl, order = simulate_nested(irqs, mask_until=6)
    st = isr_starts(tl)
    assert tl[0] == (MASKED, 0, 6) and st["IT 2"] == 6 and st["IT 1"] == 8, tl
    assert order == ["IT 2", "IT 1", "IT 3"] and "masked2" in nested_features(irqs, 6)
    assert fmt(25.5) == "25,5" and fmt(16.0) == "16" and parse_number("25,5") == 25.5
    # ---- generators: every new case shows up in 1000 draws ----
    rng = random.Random(1)
    seen = set()
    for _ in range(1000):
        pre = rng.random() < 0.6
        pr = random_params(pre, rng)
        seen.add(("woken", pre, pr.woken, pr.task_after_return()))
        r = make_calc_round(pre, rng)
        seen.add(("variant", r["variant"], r["sub"]))
        rp = r["prm"]
        if r["variant"] == "occurrence":
            assert rp.occ_latency() <= rp.latency()
            seen.add(("occ", rp.it_at < rp.mask))
        for qq in r["questions"]:
            assert qq["text"] and qq["expl"] and qq["answer"] is not None
            if qq["kind"] == "who":
                assert qq["answer"] in [k for _, k in qq["options"]]
        for prm in (rp, r["prm2"]):
            if prm is not None:
                segs = prm.segments()
                assert all(_close(a[3], c[2]) for a, c in zip(segs, segs[1:]))
        irqs, m = random_nested(rng)
        _, o = simulate_nested(irqs, m)
        assert len(o) == 3
        seen |= {("nested", f) for f in nested_features(irqs, m)}
        assert nested_question(irqs, m)[1] > 0
    need = {("woken", True, "higher", "A"), ("woken", True, "lower", "B"),
            ("woken", True, "none", "B"), ("woken", False, "higher", "B"),
            ("variant", "start", None), ("variant", "compare", None),
            ("variant", "missing", None), ("occ", True), ("occ", False),
            ("variant", "budget", "direct"), ("variant", "budget", "inverse"),
            ("variant", "budget", "isr"), ("nested", "preempts"), ("nested", "waits"),
            ("nested", "masked2")}
    assert need <= seen, need - seen
    print("interruptions.py selftest: OK")
    return True


# ======================================================================
# Coverage cases (stable ids, see ui_common.Coverage)
# ======================================================================

KERNELS = {True: "pre", False: "np"}
KERNEL_TXT = {True: "préempt.", False: "non préempt."}
WOKEN_OK = {True: ("higher", "lower", "none"), False: ("higher", "none")}
TARGET_IDS = {"latence": "latence", "réponse": "reponse", "retour": "retour"}
NESTED_CATS = ("nest", "waits", "masked", "simple")
NESTED_TXT = {"nest": "imbrication", "waits": "IT moins prio. en attente",
              "masked": "IT pendant un masquage", "simple": "sans chevauchement"}


def nested_category(irqs, mask_until):
    if mask_until:
        return "masked"
    f = nested_features(irqs, mask_until)
    if "waits" in f:
        return "waits"
    return "nest" if "preempts" in f else "simple"


def _delimit_full(name, pre):
    return {"latence": "masquage max + vecteur",
            "réponse": "latence + sauvegarde" + (" + OSIntEnter" if pre else ""),
            "retour": ("OSIntExit + " if pre else "") + "restauration + RETI"}[name]


START_TXT = {"higher": ("ISR réveille A (> B)", {True: "A, dès la fin du retour",
                                                  False: "B reprend ; A quand B cède"}),
             "lower": ("ISR réveille C (< B)", {True: "B reprend ; C quand B cède"}),
             "none": ("ISR ne réveille personne", {True: "B reprend (OSIntExit payé)",
                                                    False: "B reprend"})}


def coverage_items():
    items = []
    for pre in (True, False):
        for name in ("latence", "réponse", "retour"):
            h = "%s : délimiter la %s" % (KERNEL_TXT[pre], name)
            items.append({"id": "delimit/%s/%s" % (KERNELS[pre], TARGET_IDS[name]),
                          "group": "① Délimiter", "hidden": h,
                          "full": "%s → %s" % (h, _delimit_full(name, pre))})
    g = "② Calculer"
    for pre in (True, False):
        for w in WOKEN_OK[pre]:
            h = "%s : %s" % (KERNEL_TXT[pre], START_TXT[w][0])
            items.append({"id": "calc/start/%s/%s" % (KERNELS[pre], w), "group": g, "hidden": h,
                          "full": "%s → %s" % (h, START_TXT[w][1][pre])})
    for sub, h, f in (("mid", "IT au milieu du masquage", "latence mesurée < borne"),
                      ("after", "IT après le masquage", "latence = vecteur seul")):
        for pre in (True, False):
            hh = "%s · %s" % (h, KERNEL_TXT[pre])
            items.append({"id": "calc/occurrence/%s/%s" % (sub, KERNELS[pre]), "group": g,
                          "hidden": hh, "full": "%s → %s ; borne inchangée" % (hh, f)})
    for pre in (True, False):
        hh = "terme manquant · %s" % KERNEL_TXT[pre]
        items.append({"id": "calc/missing/%s" % KERNELS[pre], "group": g, "hidden": hh,
                      "full": hh + " → total − somme des autres"})
    items.append({"id": "calc/compare", "group": g, "hidden": "mêmes valeurs : préempt. vs non",
                  "full": "préemptif vs non → non préemptif : A attend que B cède"})
    for sub, h, f in (("direct", "budget du cours 12/0,5/3/6/4", "12,5 / 15,5 / 25,5 µs"),
                      ("inverse", "budget du cours : masquage max ?", "échéance − 13,5"),
                      ("isr", "budget du cours, ISR modifiée", "15,5 + ISR + 4")):
        items.append({"id": "calc/budget/" + sub, "group": g, "hidden": h,
                      "full": "%s → %s" % (h, f)})
    for cat in NESTED_CATS:
        g = "③ " + NESTED_TXT[cat]
        items.append({"id": "nested/%s/order" % cat, "group": g, "hidden": "ordre de fin des ISR",
                      "full": "ordre de fin → " + ("par priorité au démasquage" if cat == "masked"
                                                   else "inverse de l'imbrication")})
        items.append({"id": "nested/%s/date" % cat, "group": g,
                      "hidden": "date de début / de reprise",
                      "full": "date → attente des ISR plus prioritaires"})
    return items


def round_specs(mode):
    """Every kind of round of a mode: list of (spec, case ids touched by the round)."""
    out = []
    if mode == "delimit":
        for pre in (True, False):
            for w in WOKEN_OK[pre]:
                out.append(((pre, w), ["delimit/%s/%s" % (KERNELS[pre], t)
                                       for t in TARGET_IDS.values()]))
    elif mode == "calc":
        for pre in (True, False):
            for w in WOKEN_OK[pre]:
                out.append((("start", None, pre, w), ["calc/start/%s/%s" % (KERNELS[pre], w)]))
            for sub in ("mid", "after"):
                out.append((("occurrence", sub, pre, None),
                            ["calc/occurrence/%s/%s" % (sub, KERNELS[pre])]))
            out.append((("missing", None, pre, None), ["calc/missing/" + KERNELS[pre]]))
        out.append((("compare", None, None, None), ["calc/compare"]))
        for sub in ("direct", "inverse", "isr"):
            out.append((("budget", sub, None, None), ["calc/budget/" + sub]))
    else:
        out = [((cat,), ["nested/%s/order" % cat, "nested/%s/date" % cat]) for cat in NESTED_CATS]
    return out


def spec_kernel(spec):
    """Kernel imposed by a spec (None: any kernel)."""
    if len(spec) == 2:
        return spec[0]
    if len(spec) == 4:
        return spec[2]
    return None


def spec_for_case(case_id, rng=random):
    for mode in ("delimit", "calc", "nested"):
        opts = [s for s, ids in round_specs(mode) if case_id in ids]
        if opts:
            return mode, rng.choice(opts)
    raise KeyError(case_id)


def favored(options, todo, rng=random, bias=0.85):
    """options: list of (value, case ids). Prefer a value touching a case not done yet / failed."""
    todo = set(todo)
    fresh = [v for v, ids in options if todo & set(ids)]
    if fresh and rng.random() < bias:
        return rng.choice(fresh)
    return rng.choice([v for v, _ in options])


def build_round(mode, spec, preemptive=True, rng=random):
    """Draw a round of the given spec with the existing generators (rejection, no bias)."""
    if mode == "delimit":
        return random_params(spec[0], rng, woken=spec[1])
    if mode == "calc":
        variant, sub, pre, woken = spec
        pre = preemptive if pre is None else pre
        for _ in range(500):
            r = make_calc_round(pre, rng, variant=variant, sub=sub)
            if woken is None or r["prm"].woken == woken:
                return r
        raise RuntimeError(spec)
    for _ in range(20000):
        irqs, mask = random_nested(rng)
        if nested_category(irqs, mask) == spec[0]:
            return irqs, mask
    raise RuntimeError(spec)


def selftest_coverage():
    items = coverage_items()
    ids = [it["id"] for it in items]
    assert len(ids) == len(set(ids)) == 29, len(ids)
    assert all(it["hidden"] and it["full"] and it["group"] for it in items)
    touched = set()
    for mode in ("delimit", "calc", "nested"):
        for _, cids in round_specs(mode):
            assert set(cids) <= set(ids), cids
            touched |= set(cids)
    assert touched == set(ids)
    rng = random.Random(3)
    for cid in ids:                       # every case can be drawn and is really what it says
        mode, spec = spec_for_case(cid, rng)
        for _ in range(5):
            r = build_round(mode, spec, rng=rng)
            if mode == "delimit":
                assert r.preemptive == spec[0] and r.woken == spec[1]
            elif mode == "calc":
                assert r["variant"] == spec[0] and (spec[1] is None or r["sub"] == spec[1])
                if spec[2] is not None and spec[0] != "compare":
                    assert r["prm"].preemptive == spec[2]
                if spec[3]:
                    assert r["prm"].woken == spec[3]
                if spec[0] == "occurrence":
                    assert (r["prm"].it_at < r["prm"].mask) == (spec[1] == "mid")
            else:
                assert nested_category(*r) == spec[0]
    for mode in ("delimit", "calc", "nested"):   # the normal draw favours cases not done yet
        opts = round_specs(mode)
        target = opts[-1][1][0]
        hits = sum(target in dict(opts)[favored(opts, {target}, rng)] for _ in range(1000))
        assert hits > 700, (mode, hits)
    # banners: colour markup is well formed and the chain line matches the numbers
    p = course_params()
    assert "25,5" in chain_line(p) and colorize("tâche A et OSIntExit()").count("{") == 2
    for _ in range(200):
        r = make_calc_round(rng.random() < 0.5, rng)
        for q in r["questions"]:
            for line in calc_bullets(q, [r["prm"], r["prm2"]]) + intro_lines(r["intro"]):
                assert line.count("{") == line.count("}") and "Détail" not in line, line
    print("interruptions.py coverage selftest: OK (%d cases)" % len(ids))


# ======================================================================
# Text banners: colour code of the drawings reused in the text
# ======================================================================

SEG_COLORS = {"mask": "#c9c9c9", "vector": "#e0a35a", "save": "#f4d35e", "enter": "#ee964b",
              "isr": "#e85d75", "exit": "#ee964b", "restore": "#f4d35e"}
PAL = dict(SEG_COLORS, **{"A": "#7ad37a", "B": "#7fb3e6", "C": "#b5a3e0",
                          "latence": "#2a9d8f", "réponse": "#264653", "retour": "#2a9d8f",
                          "IT 1": "#f4a261", "IT 2": "#e76f51", "IT 3": "#d62828",
                          "req": "#d62828"})
_TERMS = [
    (r"\bIT masquées|\bmasquage(?: max)?(?: des IT)?|\bsections? (?:critiques?|masquées?)", "mask"),
    (r"\bbranchement(?: (?:au |du )?vecteur)?|\bvecteur", "vector"),
    (r"\bsauvegarde(?: du contexte)?(?: \+ OSIntEnter\(\))?|\bsauv\. ctx", "save"),
    (r"OSIntEnter(?:\(\))?", "enter"),
    (r"code utile(?: de l'ISR)?", "isr"),
    (r"OSIntExit(?:\(\))?(?: \+ ordonnanceur| / ordonnanceur)?", "exit"),
    (r"\brestauration(?: du contexte)?(?: \+ RETI)?|instruction de retour d'IT", "restore"),
    (r"\bIT [123]\b", None),
    (r"(?<![\w'’])(?:tâche )?[ABC](?![\w'’])", None),
    (r"(?i:\blatence\b|\bréponse\b|\bretour\b)", None),
]
_TERM_RE = re.compile("|".join("(%s)" % r for r, _ in _TERMS))


def colorize(text):
    """Wrap every course term of a plain text in the colour markup of its drawing."""
    def sub(m):
        k = m.lastindex - 1
        word = m.group(0)
        key = _TERMS[k][1]
        if key is None:
            key = word[-1] if k == 8 else (word if k == 7 else word.lower())
        return "{%s|%s}" % (key, word)
    return _TERM_RE.sub(sub, text)


def split_sentences(text):
    parts = re.split(r"(?<=[.!?])\s+(?=[A-ZÀ-ÖØ-Þ«(])", text.strip())
    return [p.strip() for p in parts if p.strip()]


def to_lines(text, bullet=True):
    out = []
    for s in split_sentences(text):
        s = s.strip()
        if s in ("Détail :", ""):
            continue
        if s.endswith(".") and not s.endswith("..."):
            s = s[:-1]
        s = " · ".join(x.strip() for x in s.split(" ; "))
        out.append(("- " if bullet else "") + colorize(s))
    return out


def intro_lines(intro):
    """Question banner data: one short line per sentence, lists as ' · ' (short sentences
    are joined to the next one to keep the banner low)."""
    out = []
    for line in to_lines(intro, bullet=False):
        if out and len(re.sub(r"\{[^|{}]+\|([^{}]*)\}", r"\1", out[-1])) < 40:
            out[-1] += " · " + line
        else:
            out.append(line)
    return out


def chain_line(p):
    """Compact computation of one occurrence (replaces the long chain sentence)."""
    s = "{latence|latence} %s + %s = %s → {réponse|réponse} +%s%s = %s → fin du {isr|code utile} " \
        "+%s = %s → fin du {retour|retour} +%s%s = **%s µs**" % (
            fmt(p.wait()), fmt(p.vector), fmt(p.occ_latency()), fmt(p.save_ctx),
            (" +" + fmt(p.os_enter)) if p.preemptive else "", fmt(p.response()), fmt(p.isr),
            fmt(p.isr_end()), (fmt(p.os_exit) + " +") if p.preemptive else "", fmt(p.restore),
            fmt(p.return_time()))
    ws = p.woken_start()
    if ws is not None and ws != p.return_time():
        s += " → {%s|%s} à **%s µs** ({B|B} cède %s µs après)" % (
            p.woken_name(), p.woken_name(), fmt(ws), fmt(p.b_yield))
    return s


def calc_bullets(q, prms):
    expl, chain = q["expl"], None
    for p in prms:
        if p is not None and _chain(p) in expl:
            expl, chain = expl.replace(_chain(p), " "), p
    lines = to_lines(expl)
    if chain is not None:
        lines.append("- " + chain_line(chain))
    if lines:
        lines[0] += " (Labrosse, §3.7–3.8)"
    return lines


# ======================================================================
# GUI
# ======================================================================

from ui_common import SANS

FONT = (SANS, 13)
FONT_B = (SANS, 13, "bold")
FONT_BIG = (SANS, 17, "bold")
FONT_S = (SANS, 11)
BG = "#1f2430"
FG = "#f0f0f0"
OK = "#5fd068"
BAD = "#ff6b6b"
ACCENT = "#ffd166"
PAPER = "#fbfbf7"

DEFS = {
    "latence": "latence = durée MAX de masquage des IT + branchement vecteur (1re instruction de "
               "l'ISR)",
    "réponse": "réponse = latence + sauvegarde du contexte + OSIntEnter() : début du code utile "
               "de l'ISR (non préemptif : pas d'OSIntEnter)",
    "retour": "retour = OSIntExit() / ordonnanceur + restauration du contexte + RETI (non "
              "préemptif : pas d'ordonnanceur)",
}

ROUNDS = 5


def _is_light(color):
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return 0.299 * r + 0.587 * g + 0.114 * b > 160


def make_banner(parent, **kw):
    """RichText on paper colour; light colours are painted as a chip so they stay readable."""
    from ui_common import RichText

    class ColorText(RichText):
        def _color_tag(self, key):
            color = key if key.startswith("#") else self.palette.get(key, "#2c3e50")
            if not _is_light(color):
                return super()._color_tag(key)
            name = "chip_" + color.lstrip("#")
            self.tag_configure(name, background=color, foreground="#2c3e50")
            return name

        def set(self, markup, fg=None):
            # ui_common bug workaround: the height is computed once, from the logical lines
            # when the widget is not mapped yet, and never again when its width changes, so
            # the last wrapped lines can be cut. Re-fit after layout and on every resize.
            super().set(markup, fg)
            self.after_idle(self.refit)

        def refit(self, _ev=None):
            if not self.winfo_exists() or self.winfo_width() <= 1:
                return
            n = self.count("1.0", "end-1c", "displaylines")
            n = (n[0] if isinstance(n, tuple) else n or 0) + 1
            n = max(1, min(self.max_lines, n))
            if int(self.cget("height")) != n:
                self.config(height=n)
    banner = ColorText(parent, palette=PAL, font=FONT, bg=PAPER, width=60, **kw)
    banner.bind("<Configure>", banner.refit)
    return banner


def fix_panel(cov, list_chars=34):
    """Work around a ui_common layout bug: the "double-clic" hint is packed side=bottom AFTER
    the list (side=left), so it lands to the right of the list and widens the panel by ~150 px.
    Re-pack it before the list so it takes the bottom strip."""
    import tkinter as tk
    hints = [w for w in cov.body.winfo_children()
             if isinstance(w, tk.Label) and w is not cov.summary]
    if hints:
        hints[-1].pack(side="bottom", before=cov.listbox)
    cov.listbox.config(width=list_chars)


class App:
    W, H = 900, 390
    X0, X1 = 40, 850

    def __init__(self, root):
        import tkinter as tk
        from ui_common import Coverage
        self.tk = tk
        self.root = root
        root.title("Chrono d'interruption — SysTRe 3.7/3.8")
        root.configure(bg=BG)
        self.score = 0
        self.total = 0
        self.mode = "delimit"
        self.rounds_done = 0
        self.anim_job = None
        self.cov = Coverage("interruptions", coverage_items(), self.play_case)
        panel = self.cov.build(root)
        fix_panel(self.cov)
        panel.pack(side="right", fill="y")

        bar = tk.Frame(root, bg=BG)
        bar.pack(fill="x", padx=10, pady=6)
        for txt, m in (("① Délimiter", "delimit"), ("② Calculer", "calc"),
                       ("③ Imbriquées", "nested")):
            self._button(bar, txt, lambda m=m: self.set_mode(m)).pack(side="left", padx=3)
        self.preemptive = tk.BooleanVar(value=True)
        tk.Checkbutton(bar, text="Préemptif", variable=self.preemptive, font=FONT_B,
                       bg=BG, fg=ACCENT, selectcolor="#333", activebackground=BG,
                       activeforeground=ACCENT, command=self.new_round).pack(side="left", padx=8)
        self._button(bar, "Rejouer", self.replay, color="#3a7d44").pack(side="right", padx=3)
        self.score_lbl = tk.Label(bar, font=(SANS, 12, "bold"), bg=BG, fg=ACCENT)
        self.score_lbl.pack(side="right", padx=4)

        self.prompt = make_banner(root, max_lines=6)
        self.prompt.pack(fill="x", padx=10)
        self.canvas = tk.Canvas(root, width=self.W, height=self.H, bg=PAPER, highlightthickness=0)
        self.canvas.pack(padx=10, pady=6)
        self.canvas.bind("<Button-1>", self.on_click)
        self.controls = tk.Frame(root, bg=BG)
        self.controls.pack(fill="x", padx=10)
        self.feedback = make_banner(root, max_lines=6)
        self.feedback.pack(fill="x", padx=10, pady=6)
        self.new_round()

    # ---------- small helpers ----------
    def _button(self, parent, text, cmd, color="#3b4a6b"):
        return self.tk.Button(parent, text=text, command=cmd, font=FONT_B, bg=color, fg="white",
                              activebackground="#556", activeforeground="white", relief="flat",
                              padx=7, pady=4)

    def clear_controls(self):
        for w in self.controls.winfo_children():
            w.destroy()

    def update_score(self):
        self.score_lbl.config(text="Score %d/%d · manche %d/%d" % (
            self.score, self.total, min(self.rounds_done + 1, ROUNDS), ROUNDS))

    def ask(self, *lines):
        self.prompt.set("\n".join(lines))

    def mark(self, ok, answer, bullets=(), case=None):
        """Explanation: line 1 = verdict (and the answer if wrong), then short course bullets."""
        self.total += 1
        self.score += 1 if ok else 0
        head = "{#1e8449|✔ Bravo !}" if ok else "{#c0392b|✘ Réponse :} " + answer
        self.feedback.set("\n".join([head] + [b if b.startswith("- ") else "- " + b
                                              for b in bullets]))
        if case:
            self.cov.record(case, ok)
        self.update_score()

    def warn(self, text):
        self.feedback.set("{#c0392b|%s}" % text)

    def replay(self):
        self.score = self.total = self.rounds_done = 0
        self.new_round()

    def set_mode(self, m):
        self.mode = m
        self.new_round()

    def play_case(self, case_id):
        """Coverage panel: replay a fresh draw of exactly this case."""
        self.mode, spec = spec_for_case(case_id)
        if spec_kernel(spec) is not None:
            self.preemptive.set(spec_kernel(spec))
        self.new_round(spec)

    def next_button(self):
        self.rounds_done += 1
        if self.rounds_done >= ROUNDS:
            pct = 100 * self.score // max(1, self.total)
            self.ask("🏁 **Session terminée : %d / %d (%d %%).**" % (self.score, self.total, pct),
                     "« Rejouer », change de mode, ou double-clic sur un cas de la couverture.")
            self.clear_controls()
            self.update_score()
            return
        self._button(self.controls, "Manche suivante ▶", self.new_round,
                     color="#3a7d44").pack(side="left", padx=4)

    # ---------- coordinates ----------
    def setup_scale(self, t_min, t_max):
        self.t_min, self.t_max = t_min, t_max
        self.k = (self.X1 - self.X0) / (t_max - t_min)

    def x(self, t):
        return self.X0 + (t - self.t_min) * self.k

    def t_of(self, x):
        return self.t_min + (x - self.X0) / self.k

    # ---------- drawing ----------
    def draw_timeline(self, prm, upto=None, show_times=True, y=130, h=60):
        c = self.canvas
        segs = prm.segments()
        if upto is None:
            upto = len(segs)
        for i, (key, label, s, e, col) in enumerate(segs[:upto]):
            x0, x1 = self.x(s), self.x(e)
            c.create_rectangle(x0, y, x1, y + h, fill=col, outline="#333", tags="tl")
            if x1 - x0 > 8 * len(label):
                c.create_text((x0 + x1) / 2, y + h / 2, text=label, font=FONT_S, tags="tl")
            else:
                ly = y - 18 if i % 2 == 0 else y + h + 18
                c.create_line((x0 + x1) / 2, y if i % 2 == 0 else y + h, (x0 + x1) / 2,
                              ly + (8 if i % 2 == 0 else -8), fill="#555", tags="tl")
                c.create_text((x0 + x1) / 2, ly, text=label, font=FONT_S, tags="tl")
        c.create_line(self.x(0), y + h + 70, self.x(0), y + h + 2, arrow="last", width=3,
                      fill=PAL["req"], tags="tl")
        c.create_text(self.x(0), y + h + 82, text="requête d'IT (t = 0)", fill=PAL["req"],
                      font=FONT_S, tags="tl")
        if show_times:
            shown = [b for b in prm.boundaries() if b <= segs[upto - 1][3] + 1e-9]
            last = -1e9
            x_zero = self.x(0)
            c.create_text(x_zero, y + h + 40, text="0", font=FONT_S, fill="#333", tags="tl")
            for b in shown:
                xb = self.x(b)
                c.create_line(xb, y + h, xb, y + h + 6, tags="tl")
                if b == 0:
                    last = xb
                elif xb - last > 26 and abs(xb - x_zero) > 26:
                    c.create_text(xb, y + h + 40, text=fmt(b), font=FONT_S, fill="#333",
                                  tags="tl")
                    last = xb
            c.create_text(self.X1 + 26, y + h + 40, text="µs", font=FONT_S, tags="tl")

    def draw_bracket(self, s, e, y, color, label, below=False):
        c = self.canvas
        xs, xe = self.x(s), self.x(e)
        c.create_line(xs, y, xe, y, fill=color, width=4)
        c.create_line(xs, y - 8, xs, y + 8, fill=color, width=4)
        c.create_line(xe, y - 8, xe, y + 8, fill=color, width=4)
        c.create_text(min(max((xs + xe) / 2, 120), self.W - 120), y + 16 if below else y - 14,
                      text=label, fill=color, font=FONT_B)

    # ---------- rounds ----------
    def new_round(self, spec=None):
        if self.anim_job:
            self.root.after_cancel(self.anim_job)
            self.anim_job = None
        self.canvas.delete("all")
        self.clear_controls()
        self.feedback.set("")
        self.clicks = []
        if self.rounds_done >= ROUNDS:
            self.rounds_done = 0
            self.score = self.total = 0
        self.update_score()
        if spec is None:
            pre = self.preemptive.get()
            opts = [o for o in round_specs(self.mode) if spec_kernel(o[0]) in (None, pre)]
            spec = favored(opts, self.cov.todo())
        self.spec = spec
        if self.mode == "delimit":
            self.round_delimit(spec)
        elif self.mode == "calc":
            self.round_calc(spec)
        else:
            self.round_nested(spec)

    # ----- mode 1: delimit latency / response / recovery -----
    def round_delimit(self, spec):
        self.prm = build_round("delimit", spec)
        segs = self.prm.segments()
        self.setup_scale(-4, segs[-1][3])
        self.draw_timeline(self.prm)
        self.targets = ["latence", "réponse", "retour"]
        self.target_y = {"latence": 45, "réponse": 80, "retour": 305}
        self.ask_target()

    def ask_target(self):
        name = self.targets[0]
        k = 4 - len(self.targets)
        self.ask("**Question %d/3** : clique le DÉBUT puis la FIN de la {%s|%s} sur la frise." % (
            k, name, name.upper()),
            "- noyau **%s** ; les clics s'accrochent aux frontières des blocs" % (
                "PRÉEMPTIF" if self.prm.preemptive else "NON PRÉEMPTIF"))
        self.clicks = []

    def on_click(self, ev):
        if self.mode == "delimit" and getattr(self, "targets", None):
            b = min(self.prm.boundaries(), key=lambda t: abs(self.x(t) - ev.x))
            self.clicks.append(b)
            self.canvas.create_line(self.x(b), 100, self.x(b), 220, fill="#f77f00", width=3,
                                    dash=(4, 2), tags="click")
            if len(self.clicks) == 2:
                self.check_target()

    def check_target(self):
        name = self.targets.pop(0)
        s, e = sorted(self.clicks)
        cs, ce = self.prm.intervals()[name]
        ok = abs(s - cs) < 1e-6 and abs(e - ce) < 1e-6
        self.canvas.delete("click")
        y = self.target_y[name]
        if not ok:
            self.draw_bracket(s, e, y + 18 if name != "retour" else y + 30, "#f77f00",
                              "toi : %s µs" % fmt(e - s), below=True)
        self.draw_bracket(cs, ce, y, PAL[name], "%s = %s µs" % (name, fmt(ce - cs)))
        self.mark(ok, "de %s à %s µs, soit **%s µs**" % (fmt(cs), fmt(ce), fmt(ce - cs)),
                  [colorize(DEFS[name]) + " (Labrosse, §3.7)"],
                  "delimit/%s/%s" % (KERNELS[self.prm.preemptive], TARGET_IDS[name]))
        if self.targets:
            self.ask_target()
        else:
            self.targets = None
            self.ask("Manche terminée : lis l'explication puis passe à la suite.")
            self.next_button()

    # ----- mode 2: compute (several kinds of questions) -----
    def round_calc(self, spec):
        self.calc = build_round("calc", spec, self.preemptive.get())
        self.calc_case = dict(round_specs("calc"))[spec][0]
        self.calc_ok = True
        self.prm = p = self.calc["prm"]
        self.calc_i = 0
        prms = [p] + ([self.calc["prm2"]] if self.calc["prm2"] else [])
        self.setup_scale(min(-4, p.segments()[0][2]), max(x.segments()[-1][3] for x in prms))
        before = sum(1 for sg in p.segments() if sg[2] < 0) or 1
        self.draw_timeline(p, upto=max(before, 2), show_times=False)
        self.canvas.create_text(self.W / 2, 310, text="? ? ?  (la suite est cachée)",
                                font=FONT_BIG, fill="#999", tags="hidden")
        self.ask_calc()

    def ask_calc(self):
        self.clear_controls()
        qs = self.calc["questions"]
        if self.calc_i >= len(qs):
            self.canvas.delete("hidden")
            self.ask("Voici la frise complète.", *intro_lines(self.calc["intro"]))
            if self.calc["prm2"]:
                self.show_compare()
            else:
                self.animate(2)
            return
        q = qs[self.calc_i]
        # the timeline is hidden in this mode: every duration of the statement is useful data
        self.ask("**Question %d/%d** : %s" % (self.calc_i + 1, len(qs), colorize(q["text"])),
                 *intro_lines(self.calc["intro"]))
        if q["kind"] == "who":
            opts = list(q["options"])
            random.shuffle(opts)
            for label, key in opts:
                self._button(self.controls, label, lambda k=key: self.answer_calc(k)).pack(
                    side="left", padx=6)
        else:
            self.entry = self.tk.Entry(self.controls, font=FONT_BIG, width=8)
            self.entry.pack(side="left", padx=6)
            self.entry.focus_set()
            self.entry.bind("<Return>", lambda e: self.answer_calc())
            self._button(self.controls, "Valider (µs)", self.answer_calc).pack(side="left", padx=6)

    def answer_calc(self, choice=None):
        q = self.calc["questions"][self.calc_i]
        bullets = calc_bullets(q, [self.calc["prm"], self.calc["prm2"]])
        if q["kind"] == "who":
            ok = choice == q["answer"]
            label = dict((k, l) for l, k in q["options"])[q["answer"]]
            ans = colorize(label)
        else:
            try:
                v = parse_number(self.entry.get())
            except ValueError:
                self.warn("Entre un nombre (ex. 25,5).")
                return
            ok = abs(v - q["answer"]) < 0.01
            ans = "**%s µs** (tu as dit %s)" % (fmt(q["answer"]), fmt(v))
        self.calc_ok = self.calc_ok and ok
        self.calc_i += 1
        last = self.calc_i >= len(self.calc["questions"])
        # one case per round: done only when every question of the round is right
        self.mark(ok, ans, bullets)
        if last:
            self.cov.record(self.calc_case, self.calc_ok)
        self.clear_controls()
        self._button(self.controls, "Voir la frise ▶" if last else "Question suivante ▶",
                     self.ask_calc, color="#3a7d44").pack(side="left", padx=4)

    def animate(self, upto):
        segs = self.prm.segments()
        self.canvas.delete("tl")
        self.draw_timeline(self.prm, upto=upto, show_times=True)
        if upto < len(segs):
            self.anim_job = self.root.after(450, lambda: self.animate(upto + 1))
        else:
            self.anim_job = None
            p = self.prm
            iv = p.intervals()
            if p.it_at > 0:
                self.draw_bracket(0, p.latency(), 24, PAL["req"],
                                  "latence MAX garantie %s" % fmt(p.latency()))
                self.draw_bracket(*iv["latence"], 64, PAL["latence"],
                                  "latence de cette occurrence %s" % fmt(p.occ_latency()))
            else:
                self.draw_bracket(*iv["latence"], 45, PAL["latence"], "latence")
                self.draw_bracket(*iv["réponse"], 80, PAL["réponse"], "réponse")
            self.draw_bracket(*iv["retour"], 305, PAL["retour"], "retour")
            ws = p.woken_start()
            ga, who = (ws, p.woken_name()) if ws is not None else (p.return_time(), "B")
            verb = "reprend" if who == "B" else "démarre"
            self.canvas.create_line(self.x(ga), 100, self.x(ga), 220, fill="#2b9348", width=4)
            self.canvas.create_text(min(self.x(ga), self.W - 110), 368,
                                    text="%s %s : %s µs" % (who, verb, fmt(ga)),
                                    font=FONT_B, fill="#2b9348")
            self.next_button()

    def show_compare(self):
        c = self.canvas
        c.delete("tl")
        for prm, y, lab in ((self.calc["prm"], 60, "préemptif"),
                            (self.calc["prm2"], 228, "non préemptif")):
            self.draw_timeline(prm, show_times=True, y=y, h=45)
            c.create_text(self.X0, y - 30, text="Noyau " + lab, anchor="w", font=FONT_B,
                          fill="#264653", tags="tl")
            ga = prm.woken_start()
            c.create_line(self.x(ga), y - 8, self.x(ga), y + 53, fill="#2b9348", width=4,
                          tags="tl")
            c.create_text(min(self.x(ga) + 6, self.W - 170), y + 62,
                          text="A démarre : %s µs" % fmt(ga),
                          font=FONT_B, fill="#2b9348", anchor="w", tags="tl")
        self.next_button()

    # ----- mode 3: nested interrupts -----
    def round_nested(self, spec):
        self.nest_cat = spec[0]
        self.irqs, self.nest_mask = build_round("nested", spec)
        self.nest_tl, self.nest_order = simulate_nested(self.irqs, self.nest_mask)
        self.player_order = []
        self.nest_stage = "order"
        # priorities are written on the drawing; arrival dates and durations are not
        self.nest_data = ["- {%s|%s} : arrive à **%d µs**, dure **%d µs**" % (
            q.name, q.name, q.arrival, q.dur) for q in self.irqs]
        if self.nest_mask:
            self.nest_data.append("- la tâche masque les IT de **0 à %d µs** (section critique)"
                                  % self.nest_mask)
        self.ask("**Question 1/2** : clique les IT dans l'ORDRE OÙ LEURS ISR SE TERMINENT "
                 "(3 = la plus prioritaire).", *self.nest_data)
        end = self.nest_tl[-1][2]
        self.setup_scale(0, end)
        c = self.canvas
        self.rows = {"tâche": 330, MASKED: 330}
        for q in self.irqs:
            self.rows[q.name] = 330 - 78 * q.prio
        for name, yy in self.rows.items():
            if name == MASKED:
                continue
            lab = name if name == "tâche" else "ISR %s (prio %d)" % (
                name, next(q.prio for q in self.irqs if q.name == name))
            c.create_text(self.X0, yy - 30, text=lab, anchor="w", font=FONT_S, fill="#333")
            c.create_line(self.X0, yy, self.X1, yy, fill="#bbb")
        if self.nest_mask:
            r = c.create_rectangle(self.x(0), 30, self.x(self.nest_mask), 342, fill="#ececec",
                                   outline="#999", dash=(3, 3))
            c.tag_lower(r)
            c.create_text(self.x(self.nest_mask / 2), 40, text="IT masquées", font=FONT_S,
                          fill="#555")
        for q in self.irqs:
            c.create_line(self.x(q.arrival), 372, self.x(q.arrival), 345, arrow="last",
                          width=3, fill=PAL["req"])
            c.create_text(self.x(q.arrival), 382, text=q.name, font=FONT_S, fill=PAL[q.name])
        for q in self.irqs:
            b = self._button(self.controls, q.name, lambda n=q.name: self.pick_nested(n),
                             color=PAL[q.name])
            b.pack(side="left", padx=6)
        self.order_lbl = self.tk.Label(self.controls, text="Ton ordre : ", font=FONT_B, bg=BG,
                                       fg=ACCENT)
        self.order_lbl.pack(side="left", padx=12)

    def pick_nested(self, name):
        if self.nest_stage != "order" or name in self.player_order:
            return
        self.player_order.append(name)
        self.order_lbl.config(text="Ton ordre : " + " → ".join(self.player_order))
        if len(self.player_order) == len(self.irqs):
            ok = self.player_order == self.nest_order
            bullets = ["une IT plus prioritaire suspend l'ISR en cours ; une moins prioritaire "
                       "reste en attente (fig. 3.4)",
                       "les ISR imbriquées finissent dans l'ordre INVERSE de leur imbrication"]
            if self.nest_mask:
                bullets.append("pendant le {mask|masquage}, les requêtes attendent ; au "
                               "démasquage, la plus prioritaire passe d'abord")
            self.mark(ok, " → ".join(colorize(n) for n in self.nest_order), bullets,
                      "nested/%s/order" % self.nest_cat)
            self.clear_controls()
            self.ask_nested_date()

    def ask_nested_date(self):
        self.nest_stage = "date"
        text, self.nest_ans, self.nest_expl = nested_question(self.irqs, self.nest_mask)
        self.ask("**Question 2/2** : " + colorize(text), *self.nest_data)
        self.entry = self.tk.Entry(self.controls, font=FONT_BIG, width=6)
        self.entry.pack(side="left", padx=6)
        self.entry.focus_set()
        self.entry.bind("<Return>", lambda e: self.answer_nested_date())
        self._button(self.controls, "Valider (µs)", self.answer_nested_date).pack(side="left",
                                                                                 padx=6)

    def answer_nested_date(self):
        if self.nest_stage != "date":
            return
        try:
            v = parse_number(self.entry.get())
        except ValueError:
            self.warn("Entre un nombre entier de µs.")
            return
        self.nest_stage = "done"
        bullets = to_lines(self.nest_expl)
        bullets[-1] += " (fig. 3.4)"
        self.mark(abs(v - self.nest_ans) < 0.01, "**%s µs** (tu as dit %s)" % (
            fmt(self.nest_ans), fmt(v)), bullets, "nested/%s/date" % self.nest_cat)
        self.clear_controls()
        self.animate_nested(1)

    def animate_nested(self, upto):
        c = self.canvas
        c.delete("nest")
        colors = {"IT 1": PAL["IT 1"], "IT 2": PAL["IT 2"], "IT 3": PAL["IT 3"],
                  "tâche": "#7fb3e6", MASKED: "#9aa5b1"}
        for name, s, e in self.nest_tl[:upto]:
            yy = self.rows[name]
            c.create_rectangle(self.x(s), yy - 22, self.x(e), yy, fill=colors[name],
                               outline="#333", tags="nest")
        if upto < len(self.nest_tl):
            self.anim_job = self.root.after(400, lambda: self.animate_nested(upto + 1))
        else:
            self.anim_job = None
            st = isr_starts(self.nest_tl)
            for i, n in enumerate(self.nest_order):
                e = max(en for nm, s, en in self.nest_tl if nm == n)
                c.create_text(self.x(e), self.rows[n] - 34, text="fin #%d" % (i + 1),
                              font=FONT_B, fill="#2b9348", tags="nest")
                c.create_text(self.x(st[n]), self.rows[n] + 12, text="début %d" % st[n],
                              font=FONT_S, fill="#264653", tags="nest")
            self.next_button()


def screenshot(root, path):
    """Save a capture of the window (used by --smoke --shot)."""
    try:
        import time
        from PIL import ImageGrab
        root.geometry("+0+0")
        root.attributes("-topmost", True)
        root.lift()
        for _ in range(10):
            root.update()
            time.sleep(0.1)
        x, y = root.winfo_rootx(), root.winfo_rooty()
        ImageGrab.grab(bbox=(x, y, x + root.winfo_width(), y + root.winfo_height())).save(path)
        print("screenshot:", path)
    except Exception as exc:          # no screen grabber: not an error of the game
        print("screenshot skipped:", exc)


def smoke(root, app, shot=None):
    import tempfile
    from pathlib import Path
    errors = []
    root.report_callback_exception = lambda exc, val, tb: errors.append(repr(val))
    app.cov.path = Path(tempfile.mkdtemp()) / "cov.json"   # never touch the player's progress
    app.cov.status = {}
    app.h_seen = []

    class Ev:
        x = 0

    def answer_delimit():
        for name in ("latence", "réponse", "retour"):
            for b in app.prm.intervals()[name]:
                Ev.x = app.x(b)
                app.on_click(Ev)

    def answer_calc_round():
        while app.calc_i < len(app.calc["questions"]):
            app.ask_calc()
            q = app.calc["questions"][app.calc_i]
            if q["kind"] == "who":
                app.answer_calc(q["answer"])
            else:
                app.entry.insert(0, fmt(q["answer"]))
                app.answer_calc()
        app.ask_calc()

    def answer_nested_round():
        for n in app.nest_order:
            app.pick_nested(n)
        app.entry.insert(0, str(app.nest_ans))
        app.answer_nested_date()

    answer = {"delimit": answer_delimit, "calc": answer_calc_round, "nested": answer_nested_round}
    root.update()
    app.cov._toggle()
    root.update()
    for k in range(60):                   # many random rounds through the real callbacks
        app.preemptive.set(k % 3 != 0)
        for m in ("delimit", "calc", "nested"):
            app.rounds_done = 0
            app.set_mode(m)
            answer[m]()
            if k < 8:                     # tallest moments: both banners full
                root.update()
                app.h_seen.append(root.winfo_reqheight())
    for row, cid in enumerate(app.cov._row_ids):    # double-click on every case
        if cid is None:
            continue
        app.cov.listbox.selection_clear(0, "end")
        app.cov.listbox.selection_set(row)
        app.cov._clicked()                 # what the <Double-Button-1> binding calls
        assert cid in dict(round_specs(app.mode))[app.spec], (cid, app.spec)
        app.rounds_done = 0
        answer[app.mode]()
        assert app.cov.status.get(cid) == "ok", cid
    assert not app.cov.todo(), app.cov.todo()
    app.cov.reset()
    app.score = app.total = app.rounds_done = 0
    app.cov._pick_random_todo()
    root.update()
    # final screen: a calc round with a wrong answer, to look at both banners
    app.play_case("calc/start/pre/higher")
    app.answer_calc("B")
    app.score = app.total = 99        # widest score label
    app.update_score()
    root.update()
    w = root.winfo_reqwidth()
    assert w <= 1280, w
    hmax = max(app.h_seen)
    assert hmax <= 800, hmax
    app.score = app.total = 0
    app.update_score()
    if shot:
        screenshot(root, shot)
    print("interruptions.py smoke: %s, width %d px, max height %d px" % (
        "OK" if not errors else "ERRORS %s" % errors, w, hmax))
    root.destroy()
    return not errors


def main():
    ap = argparse.ArgumentParser(description="Chrono d'interruption (SysTRe 3.7/3.8)")
    ap.add_argument("--selftest", action="store_true", help="test the logic without a window")
    ap.add_argument("--smoke", action="store_true", help="drive the window briefly then quit")
    ap.add_argument("--shot", help="with --smoke: save a screenshot to this file")
    args = ap.parse_args()
    if args.selftest:
        selftest()
        selftest_coverage()
        return 0
    import tkinter as tk
    root = tk.Tk()
    app = App(root)
    if args.smoke:
        res = []

        def run():
            try:
                res.append(smoke(root, app, args.shot))
            except Exception:
                import traceback
                traceback.print_exc()
                root.destroy()
        root.after(200, run)
        root.mainloop()
        return 0 if res and res[0] else 1
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
