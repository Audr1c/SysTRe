#!/usr/bin/env python3
"""Scheduling chronogram game ("Construis le chronogramme").

Course chapter 7 (sections 7.2 to 7.5), TD 7 and the DS 2020-2021 (part II):
  - periodic task tau_i (Phi_i, T_i, C_i, D_i); U = sum Ci/Ti; H = lcm(Ti); with phases the study
    interval is [0, max Phi + 2H] (7.2);
  - RM: fixed priority, shorter period first; Liu & Layland bound n(2^(1/n) - 1), 1 for
    harmonic periods; the test is only SUFFICIENT ("does not conclude" != "not schedulable") (7.3.1);
  - DM: fixed priority, shorter relative deadline first (7.3.2);
  - EDF: earliest absolute deadline (7.3.3); LST: least laxity L = d - t - Crest (7.3.4);
  - polling / deferrable servers and background service of aperiodic tasks (7.5.2).

Tie rules (shown in the game, DS convention "sauf indication contraire"):
  - RM / DM: equal T (or D) -> the smaller index wins;
  - EDF / LST: the running job is KEPT when it is among the best; otherwise the smaller index;
  - LST: laxities are recomputed at every integer tick, and at every release / completion;
  - two jobs of the same task: the older one first; a late job finishes its execution.

Levels: 1 RM (warm-up), 2 RM above the bound, 3 EDF vs RM, 4 DM with D < T and phases, 5 LST,
6 aperiodic servers, 7 "Mode DS" (exercise II of the DS 2020-2021).

Run:  python3 chrono_ordo.py             (game)
      python3 chrono_ordo.py --selftest  (logic tests, no window)
      python3 chrono_ordo.py --smoke     (drive every level's callbacks in a real window, then quit)
"""
import argparse
import random
import re
import sys
from dataclasses import dataclass, field
from fractions import Fraction as F
from math import gcd

# ======================================================================
# Numbers
# ======================================================================

INF = F(10 ** 9)


def frac(x):
    if isinstance(x, F):
        return x
    if isinstance(x, float):
        return F(str(x))
    if isinstance(x, str):
        s = x.strip().replace(",", ".").replace(" ", "").replace("−", "-")
        if "/" in s:
            a, b = s.split("/", 1)
            return F(a) / F(b)
        return F(s)
    return F(x)


def parse_num(s):
    """Student entry -> Fraction, or None if unreadable ("2,5", "0.958", "23/24")."""
    try:
        return frac(s)
    except (ValueError, ZeroDivisionError):
        return None


def fmt(x, digits=3):
    """French decimal: exact when it terminates within `digits` decimals, else rounded."""
    if isinstance(x, float):
        return ("%.*f" % (digits, x)).replace(".", ",")
    x = frac(x)
    if x.denominator == 1:
        return str(x.numerator)
    for d in range(1, digits + 1):
        if (x * 10 ** d).denominator == 1:
            return ("%.*f" % (d, float(x))).replace(".", ",")
    return ("%.*f" % (digits, float(x))).replace(".", ",")


def lcm_int(a, b):
    return a * b // gcd(a, b)


def hyperperiod(periods):
    """lcm of (possibly fractional) periods: lcm(numerators) / gcd(denominators)."""
    n, d = 1, 0
    for p in periods:
        p = frac(p)
        n, d = lcm_int(n, p.numerator), gcd(d, p.denominator)
    return F(n, d)


# ======================================================================
# Task model (7.2)
# ======================================================================

@dataclass(frozen=True)
class Task:
    i: int
    T: F
    C: F
    D: F
    phi: F = F(0)

    @property
    def name(self):
        return "τ%d" % self.i


def task(i, T, C, D=None, phi=0):
    T = frac(T)
    return Task(i, T, frac(C), T if D is None else frac(D), frac(phi))


def utilization(tasks):
    return sum((t.C / t.T for t in tasks), F(0))


def density(tasks):
    return sum((t.C / min(t.D, t.T) for t in tasks), F(0))


def is_harmonic(tasks):
    ps = sorted(t.T for t in tasks)
    return all((ps[j] / ps[i]).denominator == 1 for i in range(len(ps)) for j in range(i + 1, len(ps)))


def ll_bound(n):
    return n * (2 ** (1 / n) - 1)


def applicable_bound(tasks):
    """Bound of the Liu & Layland test for D = T: 1 for harmonic periods (7.3.1)."""
    return 1.0 if is_harmonic(tasks) else ll_bound(len(tasks))


def has_phases(tasks):
    return any(t.phi != 0 for t in tasks)


def constrained(tasks):
    return any(t.D != t.T for t in tasks)


def hyper(tasks):
    return hyperperiod([t.T for t in tasks])


def study_end(tasks):
    """[0, H] with zero phases, [0, max Phi + 2H] otherwise (7.2)."""
    H = hyper(tasks)
    return H if not has_phases(tasks) else max(t.phi for t in tasks) + 2 * H


# ======================================================================
# Exact preemptive simulator (RM / DM / EDF / LST, servers)
# ======================================================================

@dataclass(frozen=True)
class Server:
    kind: str            # "polling" | "deferrable" | "background"
    T: F = None
    C: F = None


@dataclass(frozen=True)
class Aperiodic:
    name: str
    arrival: F
    C: F


@dataclass(eq=False)
class Job:
    key: object          # task index (int), or "S" for the server / background pseudo job
    k: int
    r: F
    d: F
    C: F
    rem: F
    finish: F = None
    missed: bool = False
    tag: str = ""        # server: name of the aperiodic being served

    @property
    def label(self):
        if self.key == "S":
            return "τS"
        return "τ%d,%d" % (self.key, self.k)


@dataclass
class Decision:
    t: F
    ready: list          # [(job, value)]
    chosen: object       # Job or None
    prev: object         # job running just before t (or None)
    tie: bool
    rule: str            # "idle" | "only" | "prio" | "keep" | "index"
    extra: dict = field(default_factory=dict)
    top: tuple = ()      # task keys sharing the best value
    rems: tuple = ()     # remaining execution time of each ready job at t (same order)

    def rule_matters(self):
        """A tie where the tie rule decides: 'keep' against a smaller index, or 'index'."""
        if not self.tie:
            return False
        if self.rule == "index":
            return True
        return self.rule == "keep" and self.chosen.key != min(
            k for k in self.top if k != "S")


@dataclass
class Segment:
    s: F
    e: F
    key: object
    job: object
    tag: str = ""


@dataclass
class Sim:
    algo: str
    tasks: list
    t_end: F
    segs: list
    jobs: list
    decisions: list
    lax: dict            # integer tick -> [(job, L)]   (LST only)
    misses: list         # jobs that missed their deadline
    ap_finish: dict      # aperiodic name -> finish time
    wakes: list          # server wake-up (replenishment) instants
    server: object = None
    aperiodics: tuple = ()

    def ok(self):
        return not self.misses

    def decision_at(self, t):
        best = None
        for d in self.decisions:
            if d.t <= t:
                best = d
            else:
                break
        return best

    def key_at(self, t):
        for s in self.segs:
            if s.s <= t < s.e:
                return s.key
        return None

    def preemptions(self):
        """Segment ends where the job is not finished (2 for RM on TD 7 ex. 1, at t=4 and t=8)."""
        n = 0
        for s in self.segs:
            if s.key == "S" or s.job is None:
                continue
            if s.job.finish is None or s.job.finish > s.e:
                if s.e < self.t_end:
                    n += 1
        return n

    def blocks(self):
        return len(self.segs)


def prio_value(algo, job, t, byi, server):
    if job.key == "S":
        return INF if server.kind == "background" else server.T
    tk = byi[job.key]
    if algo == "RM":
        return tk.T
    if algo == "DM":
        return tk.D
    if algo == "EDF":
        return job.d
    return job.d - t - job.rem          # LST: laxity


def choose(algo, cands, t, prev, byi, server):
    if not cands:
        return None, [], False, "idle", ()
    vals = [(j, prio_value(algo, j, t, byi, server)) for j in cands]
    best = min(v for _, v in vals)
    top = [j for j, v in vals if v == best]
    tie = len({j.key for j in top}) >= 2

    def order(j):
        return (0 if j.key == "S" else j.key, j.k)
    if len(cands) == 1:
        return cands[0], vals, False, "only", ()
    keys = tuple(sorted({j.key for j in top}, key=lambda k: (k != "S", k if k != "S" else 0)))
    if algo in ("EDF", "LST") and prev is not None and prev in top:
        return prev, vals, tie, ("keep" if tie else "prio"), keys
    chosen = min(top, key=order)
    return chosen, vals, tie, ("index" if tie else "prio"), keys


def simulate(tasks, algo, t_end, server=None, aperiodics=(), tick=F(1)):
    t_end = frac(t_end)
    byi = {tk.i: tk for tk in tasks}
    nxt = {tk.i: tk.phi for tk in tasks}
    kc = {tk.i: 0 for tk in tasks}
    jobs, ready = [], []
    aps = sorted(aperiodics, key=lambda a: a.arrival)
    ai = 0
    aq = []                       # waiting aperiodic requests: [name, rem]
    ap_finish = {}
    budget = F(0)
    repl = F(0) if server is not None and server.kind in ("polling", "deferrable") else None
    sjob = Job("S", 0, F(0), INF, F(0), F(0)) if server is not None else None
    prev, t = None, F(0)
    segs, decisions, lax, misses, wakes = [], [], {}, [], []
    while t < t_end:
        for tk in tasks:
            while nxt[tk.i] <= t:
                kc[tk.i] += 1
                j = Job(tk.i, kc[tk.i], nxt[tk.i], nxt[tk.i] + tk.D, tk.C, tk.C)
                jobs.append(j)
                ready.append(j)
                nxt[tk.i] += tk.T
        while ai < len(aps) and aps[ai].arrival <= t:
            aq.append([aps[ai].name, aps[ai].C])
            ai += 1
        lost = False
        if repl is not None and repl <= t:
            wakes.append(repl)
            if server.kind == "deferrable" or aq:
                budget = server.C
            else:
                lost = True
                budget = F(0)
            repl += server.T
        for j in ready:
            if not j.missed and j.d <= t:
                j.missed = True
                misses.append(j)
        cands = sorted(ready, key=lambda j: (j.key, j.k))
        if sjob is not None and aq and (server.kind == "background" or budget > 0):
            sjob.rem = aq[0][1] if server.kind == "background" else min(budget, aq[0][1])
            sjob.tag = aq[0][0]
            cands.append(sjob)
        if algo == "LST" and (t / tick).denominator == 1:
            lax[t] = [(j, j.d - t - j.rem) for j in sorted(ready, key=lambda j: (j.key, j.k))]
        chosen, vals, tie, rule, top = choose(algo, cands, t, prev, byi, server)
        extra = {}
        if sjob is not None:
            extra = {"budget": budget, "queue": [a[0] for a in aq], "lost": lost}
        decisions.append(Decision(t, vals, chosen, prev, tie, rule, extra, top,
                                  tuple(j.rem for j, _ in vals)))
        ev = [t_end] + list(nxt.values())
        if ai < len(aps):
            ev.append(aps[ai].arrival)
        if repl is not None:
            ev.append(repl)
        ev += [j.d for j in ready if j.d > t and not j.missed]
        if algo == "LST":
            ev.append((t // tick + 1) * tick)
        if chosen is not None:
            ev.append(t + chosen.rem)
        tn = min(e for e in ev if e > t)
        if chosen is not None:
            dt = tn - t
            if chosen is sjob:
                head = aq[0]
                head[1] -= dt
                if server.kind != "background":
                    budget -= dt
                tag = head[0]
                if segs and segs[-1].key == "S" and segs[-1].e == t and segs[-1].tag == tag:
                    segs[-1].e = tn
                else:
                    segs.append(Segment(t, tn, "S", None, tag))
                if head[1] == 0:
                    ap_finish[head[0]] = tn
                    aq.pop(0)
                    if server.kind == "polling" and not aq:
                        budget = F(0)       # queue empty: the polling server loses its budget
            else:
                chosen.rem -= dt
                if segs and segs[-1].job is chosen and segs[-1].e == t:
                    segs[-1].e = tn
                else:
                    segs.append(Segment(t, tn, chosen.key, chosen))
                if chosen.rem == 0:
                    chosen.finish = tn
                    ready.remove(chosen)
        prev = chosen
        t = tn
    for j in ready:
        if not j.missed and j.d <= t_end:
            j.missed = True
            misses.append(j)
    return Sim(algo, list(tasks), t_end, segs, jobs, decisions, lax, misses, ap_finish, wakes,
               server, tuple(aperiodics))


def schedulable(tasks, algo):
    return simulate(tasks, algo, study_end(tasks)).ok()


# ----------------------------------------------------------------------
# Grid (what the student fills in)
# ----------------------------------------------------------------------

def n_cells(t0, t1, g):
    n = (frac(t1) - frac(t0)) / frac(g)
    assert n.denominator == 1, (t0, t1, g)
    return int(n)


def grid_answer(sim, t0, t1, g):
    t0, g = frac(t0), frac(g)
    return [sim.key_at(t0 + (k + F(1, 2)) * g) for k in range(n_cells(t0, t1, g))]


def aligned(sim, t0, t1, g):
    t0, t1, g = frac(t0), frac(t1), frac(g)
    for s in sim.segs:
        for x in (s.s, s.e):
            if t0 <= x <= t1 and ((x - t0) / g).denominator != 1:
                return False
    return True


def granularity(tasks, extra=()):
    """0.5 when a value is x.5 (as in the DS), 1 otherwise; finer when the course needs it."""
    vals = [v for t in tasks for v in (t.T, t.C, t.D, t.phi)] + [frac(v) for v in extra]
    def fits(g):
        return all((v / g).denominator == 1 for v in vals)
    if fits(F(1)):
        return F(1)
    if fits(F(5, 2)):                   # fig. 7.3 (62,5 ; 82,5): steps of 2,5
        return F(5, 2)
    for g in (F(1, 2), F(1, 4), F(1, 10)):
        if fits(g):
            return g
    return F(1, 10)


# ======================================================================
# Texts (French, markup of ui_common.RichText)
# ======================================================================

ALGO_RULE = {
    "RM": "RM : priorité fixe, la plus courte période d'abord (§7.3.1)",
    "DM": "DM : priorité fixe, la plus courte échéance relative D d'abord (§7.3.2)",
    "EDF": "EDF : l'échéance absolue d la plus proche (§7.3.3)",
    "LST": "LST : la plus petite laxité L = d − t − Crest (§7.3.4)",
}
TIE_RULE = {
    "RM": "Périodes égales : plus petit indice. Un job en retard finit son exécution",
    "DM": "Échéances D égales : plus petit indice. Un job en retard finit son exécution",
    "EDF": "Égalité d'échéances : on garde la tâche en cours, sinon plus petit indice",
    "LST": "Laxités recalculées à chaque tick entier (et à chaque fin/activation) ; égalité : "
           "on garde la tâche en cours, sinon plus petit indice",
}
VALUE_NAME = {"RM": "T", "DM": "D", "EDF": "d", "LST": "L"}
SERVER_TXT = {"polling": "serveur par scrutation", "deferrable": "serveur ajournable",
              "background": "tâche de fond"}


def task_text(t, show_D=False, show_phi=False):
    parts = []
    if show_phi:
        parts.append("Φ=%s" % fmt(t.phi))
    parts += ["T=%s" % fmt(t.T), "C=%s" % fmt(t.C)]
    if show_D:
        parts.append("D=%s" % fmt(t.D))
    return "%s (%s)" % (t.name, " ; ".join(parts))


def job_name(job, ready_jobs):
    if job.key == "S":
        return "τS"
    same = [j for j in ready_jobs if j.key == job.key]
    return job.label if len(same) > 1 else "τ%d" % job.key


def decision_lines(sim, dec, cell_t=None, student_key=None):
    """Explain one decision: ready jobs with their key value, elected job, and why."""
    algo = sim.algo
    jobs = [j for j, _ in dec.ready]
    items = []
    for (j, v), rem in zip(dec.ready, dec.rems):
        if j.key == "S":
            ex = dec.extra
            if sim.server.kind == "background":
                txt = "{τS|fond} (file : %s)" % ", ".join(ex.get("queue", []))
            else:
                txt = "{τS|τS} (T=%s, budget %s, file : %s)" % (fmt(sim.server.T), fmt(
                    ex.get("budget", 0)), ", ".join(ex.get("queue", [])) or "vide")
        else:
            nm = job_name(j, jobs)
            bits = ["%s=%s" % (VALUE_NAME[algo], fmt(v))]
            if algo == "LST":
                bits = ["L=%s−%s−%s=%s" % (fmt(j.d), fmt(dec.t), fmt(rem), fmt(v))]
            if j is dec.prev:
                bits.append("en cours")
            if j.missed or j.d <= dec.t:
                bits.append("en retard")
            txt = "{τ%d|%s} (%s)" % (j.key, nm, ", ".join(bits))
        items.append(txt)
    if sim.server is not None and all(j.key != "S" for j in jobs):
        ex = dec.extra
        if not ex.get("queue"):
            items.append("{τS|τS} (file vide%s)" % (" : budget perdu" if ex.get("lost") else ""))
        else:
            why = ("budget perdu jusqu'au prochain réveil" if sim.server.kind == "polling"
                   else "budget épuisé")
            items.append("{τS|τS} (%s, file : %s)" % (why, ", ".join(ex["queue"])))
    head = "À **t=%s**" % fmt(dec.t)
    if cell_t is not None and dec.t < cell_t:
        head = "Dernière décision avant t=%s : à **t=%s**" % (fmt(cell_t), fmt(dec.t))
    lines = []
    if dec.chosen is None:
        lines.append("- %s : %saucune tâche prête → processeur libre" % (
            head, ", ".join(items) + " ; " if items else ""))
    else:
        c = dec.chosen
        cn = "{τS|τS}" if c.key == "S" else "{τ%d|%s}" % (c.key, job_name(c, jobs))
        why = {"only": "seule tâche prête", "prio": {"RM": "période la plus courte",
                                                    "DM": "échéance D la plus courte",
                                                    "EDF": "échéance la plus proche",
                                                    "LST": "laxité la plus faible"}[algo],
               "keep": "égalité : on garde la tâche en cours",
               "index": "égalité : plus petit indice"}[dec.rule]
        if c.key == "S" and dec.rule == "prio":
            why = "serveur le plus prioritaire" if algo in ("RM", "DM") else why
        verb = "continue" if c is dec.prev else "est élue"
        lines.append("- %s : %s" % (head, ", ".join(items)))
        lines.append("- → sous %s, %s %s (%s)" % (algo, cn, verb, why))
    if student_key is not None and cell_t is not None and student_key != "S":
        if all(j.key != student_key for j in jobs):
            lines.append("- {τ%d|τ%d} n'a aucun job prêt à t=%s" % (
                student_key, student_key, fmt(cell_t)))
    return lines


def first_divergence(sim, t0, g, answer, student):
    """Index of the first wrong cell, or None."""
    for k, (a, s) in enumerate(zip(answer, student)):
        if a != s:
            return k
    return None


# ======================================================================
# Course and TD examples
# ======================================================================

def ex_tasks(spec):
    return [task(i + 1, *s) for i, s in enumerate(spec)]


COURSE_SYSTEMS = {
    # name: (tasks, comment)
    "cours-7.2": ex_tasks([(4, 1), (5, 2), (20, 5)]),
    "cours-7.4": ex_tasks([(2, "0.9"), (5, "2.3")]),
    "cours-7.5": ex_tasks([(4, 1), (6, 2), (8, 3)]),
    "cours-7.3": [task(1, 50, 25, 100, 50), task(2, "62.5", 10, 20), task(3, 125, 25, 50)],
    "cours-7.6": ex_tasks([(3, 1), (5, "1.5"), (7, "1.25"), (9, "0.5"), (10, 1)]),
    "cours-ex4": ex_tasks([(4, "1.5"), (3, 1), (6, "1.5")]),
    "cours-ex5": [task(1, 10, 3, 10), task(2, 15, 4, 6), task(3, 20, 4, 17)],
    "td7-ex1": ex_tasks([(6, "2.5"), (4, 2), (12, "0.5")]),
    "td7-ex2": [task(1, 8, 2, 8), task(2, 12, 4, 5), task(3, 24, 8, 22)],
    "ds": ex_tasks([(3, "0.5"), (4, 2), (6, 1)]),
}
SERVER_SYSTEMS = {
    # name: (tasks, (Ts, Cs), aperiodics, horizon)
    "cours-7.8": ([task(1, "3.5", "1.5", None, 2), task(2, "6.5", "0.5")], (3, 1),
                  [Aperiodic("A1", F("2.8"), F("1.7"))], 14),
    "td7-A": ([task(1, 6, 2), task(2, 12, 3)], (4, 1),
              [Aperiodic("A1", F(1), F(2)), Aperiodic("A2", F("9.5"), F(1))], 16),
    "cours-ex6": ([task(1, 4, 1), task(2, 8, 2)], (5, 1),
                  [Aperiodic("A1", F(1), F("1.5")), Aperiodic("A2", F("11.5"), F("0.5"))], 20),
}


def server_sim(name, kind, algo="RM"):
    tasks, (Ts, Cs), aps, horizon = SERVER_SYSTEMS[name]
    srv = Server(kind, frac(Ts), frac(Cs)) if kind != "background" else Server(kind)
    return simulate(tasks, algo, horizon, srv, aps)


def server_rank(name):
    """RM rank of the server among the tasks: 'haute' / 'intermédiaire' / 'basse'."""
    tasks, (Ts, _), _, _ = SERVER_SYSTEMS[name]
    below = sum(1 for t in tasks if t.T < Ts)
    return "haute" if below == 0 else ("basse" if below == len(tasks) else "intermédiaire")


# ======================================================================
# Random generators (levels 1-5)
# ======================================================================

PERIODS = (2, 3, 4, 5, 6, 8, 10, 12, 15, 16, 20, 24)
MAX_CELLS = 48


def _period_sets(n, hmax):
    from itertools import combinations_with_replacement
    out = []
    for ps in combinations_with_replacement(PERIODS, n):
        if hyperperiod(ps) <= hmax and len(set(ps)) >= max(2, n - 1):
            out.append(ps)
    return out


_PSETS = {}


def period_sets(n, hmax):
    if (n, hmax) not in _PSETS:
        sets = _period_sets(n, hmax)
        harm = [p for p in sets if is_harmonic([task(1, x, 1) for x in p])]
        _PSETS[(n, hmax)] = ([p for p in sets if p not in harm], harm)
    return _PSETS[(n, hmax)]


def draw_periods(rng, n, hmax, harmonic):
    nonh, harm = period_sets(n, hmax)
    pool = harm if harmonic and harm else nonh
    dup = rng.random() < 0.12          # equal periods (RM tie -> smaller index) now and then
    sub = [p for p in pool if (len(set(p)) < len(p)) == dup] or pool
    ps = list(rng.choice(sub))
    rng.shuffle(ps)              # the index does NOT follow the priority order
    return ps


def draw_tasks(rng, n, half, harmonic, u_lo, u_hi, constrained_d=False, phases=False):
    """Random task set; C multiple of 0.5 (half=True) or 1; U in ]u_lo, u_hi]."""
    step = F(1, 2) if half else F(1)
    hmax = 24 if half else 30
    if phases:
        hmax = 15
    for _ in range(400):
        ps = draw_periods(rng, n, hmax, harmonic)
        cs = []
        for T in ps:
            kmax = int(F(T) * F(3, 4) / step)
            cs.append(step * rng.randint(1, max(1, kmax)))
        if half and all(c.denominator == 1 for c in cs):
            continue
        ts = [task(i + 1, T, c) for i, (T, c) in enumerate(zip(ps, cs))]
        if constrained_d:
            ts2 = []
            for t in ts:
                lo = int(t.C) if t.C.denominator == 1 else int(t.C) + 1
                lo = max(lo, 1)
                D = rng.randint(lo, int(t.T)) if rng.random() < 0.75 else int(t.T)
                ts2.append(task(t.i, t.T, t.C, D))
            ts = ts2
            if not constrained(ts):
                continue
        if phases:
            ts = [task(t.i, t.T, t.C, t.D, rng.choice((0, 0, 1, 2, 3))) for t in ts]
            if not has_phases(ts):
                continue
        u = utilization(ts)
        if u_lo < u <= u_hi:
            return ts
    return None


def rm_order(tasks):
    return [t.i for t in sorted(tasks, key=lambda t: (t.T, t.i))]


def dm_order(tasks):
    return [t.i for t in sorted(tasks, key=lambda t: (t.D, t.i))]


def edf_trap(sim_edf, tasks):
    """Some instant where EDF runs a job while a job of a SHORTER period task is ready."""
    byi = {t.i: t for t in tasks}
    for d in sim_edf.decisions:
        if d.chosen is None or d.chosen.key == "S":
            continue
        if any(j.key != d.chosen.key and byi[j.key].T < byi[d.chosen.key].T for j, _ in d.ready):
            return True
    return False


def relevant_tie(sim):
    return any(d.rule_matters() for d in sim.decisions if d.chosen is not None)


def same_schedule(a, b):
    return [(s.s, s.e, s.key) for s in a.segs] == [(s.s, s.e, s.key) for s in b.segs]


RANDOM_CATS = {
    1: ("sous", "harm", "dessus"),
    2: ("ok", "ko", "surcharge"),
    3: ("rmko", "ok", "surcharge"),
    4: ("rmko", "ok", "dmko"),
    5: ("egalite", "ok", "surcharge"),
}
CAT_TXT = {
    (1, "sous"): "U sous la borne", (1, "harm"): "périodes harmoniques (borne 1)",
    (1, "dessus"): "U au-dessus de la borne", (2, "ok"): "RM tient malgré U > borne",
    (2, "ko"): "RM échoue", (2, "surcharge"): "U > 1", (3, "rmko"): "RM échoue, EDF tient",
    (3, "ok"): "RM et EDF tiennent, tracés différents", (3, "surcharge"): "U > 1 : les deux échouent",
    (4, "rmko"): "RM échoue, DM tient", (4, "ok"): "RM et DM tiennent", (4, "dmko"): "DM échoue",
    (5, "egalite"): "égalité de laxités qui compte", (5, "ok"): "LST tient",
    (5, "surcharge"): "U > 1 : LST échoue",
}


def random_system(level, cat, rng=random):
    """Rejection sampling of a task set of the given level and category."""
    for _ in range(3000):
        n = rng.choice((2, 3, 3, 3)) if level != 4 else rng.choice((2, 3, 3))
        half = rng.random() < 0.5
        if level == 1:
            harm = cat == "harm"
            lo, hi = {"sous": (0.3, ll_bound(n)), "harm": (ll_bound(n), 1.0),
                      "dessus": (ll_bound(n), 1.0)}[cat]
            ts = draw_tasks(rng, n, half, harm, F(lo), F(hi))
            if ts is None:
                continue
            if cat == "sous" and is_harmonic(ts) or cat == "dessus" and is_harmonic(ts):
                continue
            if cat == "sous" and float(utilization(ts)) > ll_bound(n):
                continue
            return ts
        if level == 2:
            harm = cat == "surcharge" and rng.random() < 0.3
            lo, hi = (F(1), F(23, 20)) if cat == "surcharge" else (F(ll_bound(n)), F(1))
            ts = draw_tasks(rng, n, half, harm, lo, hi)
            if ts is None or (cat != "surcharge" and is_harmonic(ts)):
                continue
            ok = schedulable(ts, "RM")
            if (cat == "ok") == ok or cat == "surcharge":
                return ts
            continue
        if level == 3:
            lo, hi = (F(1), F(23, 20)) if cat == "surcharge" else (F(7, 10), F(1))
            ts = draw_tasks(rng, n, half, rng.random() < 0.1, lo, hi)
            if ts is None:
                continue
            H = hyper(ts)
            rm, edf = simulate(ts, "RM", H), simulate(ts, "EDF", H)
            if cat == "rmko" and not rm.ok() and edf.ok():
                return ts
            if cat == "ok" and rm.ok() and not same_schedule(rm, edf):
                return ts
            if cat == "surcharge":
                return ts
            continue
        if level == 4:
            phases = rng.random() < 0.5
            ts = draw_tasks(rng, n, False, rng.random() < 0.1, F(1, 2), F(1),
                            constrained_d=True, phases=phases)
            if ts is None or rm_order(ts) == dm_order(ts) and cat != "dmko":
                continue
            if n_cells(0, study_end(ts), 1) > MAX_CELLS:
                continue
            rm, dm = schedulable(ts, "RM"), schedulable(ts, "DM")
            if (cat == "rmko" and not rm and dm) or (cat == "ok" and rm and dm) or (
                    cat == "dmko" and not dm):
                return ts
            continue
        if level == 5:
            lo, hi = (F(1), F(23, 20)) if cat == "surcharge" else (F(7, 10), F(1))
            ts = draw_tasks(rng, n, half, rng.random() < 0.1, lo, hi)
            if ts is None:
                continue
            sim = simulate(ts, "LST", hyper(ts))
            if cat == "surcharge":
                return ts
            if sim.ok() and (cat == "egalite") == relevant_tie(sim):
                return ts
            continue
    raise RuntimeError("no random system for level %d / %s" % (level, cat))


# ======================================================================
# Exercises = sequences of steps
# ======================================================================

@dataclass
class Step:
    kind: str                # "num" | "mcq" | "multi" | "grid" | "lax"
    group: str               # coverage id suffix (several steps may share it)
    prompt: list
    data: dict = field(default_factory=dict)


@dataclass
class Exercise:
    id: str
    level: int
    title: str
    tasks: list
    steps: list
    show_D: bool = False
    show_phi: bool = False
    server: str = None       # SERVER_SYSTEMS key
    note: str = ""

    def cov_ids(self):
        out = []
        for s in self.steps:
            cid = self.id + "/" + s.group
            if cid not in out:
                out.append(cid)
        return out


def u_formula(tasks):
    return " + ".join("%s/%s" % (fmt(t.C), fmt(t.T)) for t in tasks)


def bound_text(tasks):
    n = len(tasks)
    if is_harmonic(tasks):
        return "périodes harmoniques (%s) : la borne devient **1** (§7.3.1)" % " | ".join(
            fmt(p) for p in sorted({t.T for t in tasks}))
    return "n=%d : U_RM(%d) = %d(2^(1/%d) − 1) = **%s** (§7.3.1)" % (n, n, n, n, fmt(ll_bound(n)))


RM_CONCL = [("ok", "ordonnançable : U ≤ borne (test suffisant vérifié)"),
            ("nc", "le test ne conclut pas : il faut le chronogramme (ou RTA)"),
            ("ko_b", "non ordonnançable : U > borne"),
            ("ko_1", "non ordonnançable : U > 1")]
DYN_CONCL = [("ok", "ordonnançable : U ≤ 1 et D = T (test exact)"),
             ("nc", "le test ne conclut pas : il faut le chronogramme"),
             ("ko_1", "non ordonnançable : U > 1")]
DM_CONCL = [("a", "Liu-Layland ne s'applique pas (D ≠ T) ; Δ ≤ 1 → EDF ordonnance"),
            ("b", "Liu-Layland ne s'applique pas (D ≠ T) ; Δ > 1 → aucun test simple ne conclut"),
            ("c", "U ≤ U_RM(n) → RM ordonnance"),
            ("d", "U > 1 → non ordonnançable, quel que soit l'algorithme")]


def rm_conclusion(tasks):
    u = float(utilization(tasks))
    if u > 1 + 1e-12:
        return "ko_1"
    return "ok" if u <= applicable_bound(tasks) + 1e-12 else "nc"


def dyn_conclusion(tasks):
    return "ko_1" if utilization(tasks) > 1 else "ok"


def dm_conclusion(tasks):
    if utilization(tasks) > 1:
        return "d"
    return "a" if density(tasks) <= 1 else "b"


def test_steps(tasks, algos, dm_mode=False, ask_H=True):
    U = utilization(tasks)
    st = [Step("num", "tests", ["Calcule l'**utilisation** U du système."], {
        "entries": [("U =", U, F(6, 1000))],
        "bullets": ["U = Σ Ci/Ti = %s = **%s** (§7.2)" % (u_formula(tasks), fmt(U))]})]
    if dm_mode:
        dl = density(tasks)
        st.append(Step("num", "tests", ["Calcule la **densité** Δ = Σ Ci / min(Di, Ti)."], {
            "entries": [("Δ =", dl, F(6, 1000))],
            "bullets": ["Δ = %s = **%s** (§7.3.2)" % (" + ".join(
                "%s/%s" % (fmt(t.C), fmt(min(t.D, t.T))) for t in tasks), fmt(dl))]}))
        good = dm_conclusion(tasks)
        st.append(Step("mcq", "tests", ["Que concluent les tests, **sans tracer** ?"], {
            "options": DM_CONCL, "good": good,
            "bullets": ["Liu-Layland suppose D = T : ici une tâche a D < T (§7.3.1)",
                        "Δ ≤ 1 est suffisant pour EDF ; U ≤ 1 reste nécessaire (§7.3.3)"]}))
    else:
        b = applicable_bound(tasks)
        st.append(Step("num", "tests", ["Quelle **borne** de Liu et Layland s'applique "
                                        "(n(2^(1/n) − 1), ou cas particulier) ?"], {
            "entries": [("borne =", F(b).limit_denominator(10 ** 6), F(6, 1000))],
            "bullets": [bound_text(tasks)]}))
        for algo in algos:
            if algo == "RM":
                good = rm_conclusion(tasks)
                opts = RM_CONCL
                bl = ["U = %s, borne = %s" % (fmt(U), fmt(b)),
                      "Le test est suffisant : « ne conclut pas » ≠ « non ordonnançable » (§7.4)"]
            else:
                good = dyn_conclusion(tasks)
                opts = DYN_CONCL
                bl = ["%s optimal : ordonnançable ⇔ U ≤ 1 quand D = T (§7.3.3, §7.3.4)" % algo]
            st.append(Step("mcq", "tests", ["Conclusion pour **%s**, sans tracer ?" % algo], {
                "options": opts, "good": good, "bullets": bl}))
    if ask_H:
        H = hyper(tasks)
        ent = [("H =", H, F(0))]
        bl = ["H = ppcm(%s) = **%s** (§7.2)" % (", ".join(fmt(t.T) for t in tasks), fmt(H))]
        pr = ["Calcule l'**hyperpériode** H = ppcm(Ti)."]
        if has_phases(tasks):
            ent.append(("fin de l'étude =", study_end(tasks), F(0)))
            pr = ["Calcule H = ppcm(Ti) et la **fin de l'intervalle d'étude** (phases non nulles)."]
            bl.append("Avec des phases : [0 ; max Φ + 2H] = [0 ; %s + 2×%s] (§7.2)" % (
                fmt(max(t.phi for t in tasks)), fmt(H)))
        st.append(Step("num", "tests", pr, {"entries": ent, "bullets": bl}))
    return st


def grid_step(tasks, algo, t0, t1, g, label=None, server=None, sim=None, extra_end=None):
    if sim is None:
        sim = simulate(tasks, algo, max(frac(t1), frac(extra_end or 0), study_end(tasks)))
    rows = [t.i for t in tasks] + (["S"] if server else [])
    return Step("grid", "grille-" + (label or algo), [], {
        "algo": algo, "sim": sim, "t0": frac(t0), "t1": frac(t1), "g": frac(g), "rows": rows,
        "label": label or algo, "server": server})


def lax_instants(sim, count=3, exclude=(F(0),), t1=None):
    """Interesting LST decision instants: ties, then preemptions, then differences from EDF."""
    edf = simulate(sim.tasks, "EDF", sim.t_end)
    scored = []
    for d in sim.decisions:
        if d.chosen is None or len(d.ready) < 2 or d.t in exclude:
            continue
        if t1 is not None and d.t >= t1:
            continue
        sc = 1
        if d.rule_matters():
            sc += 3
        elif d.tie:
            sc += 1
        if d.prev is not None and d.prev is not d.chosen and d.prev.finish != d.t:
            sc += 2
        ed = edf.decision_at(d.t)
        if ed is not None and ed.chosen is not None and ed.chosen.key != d.chosen.key:
            sc += 2
        scored.append((sc, d.t, d))
    scored.sort(key=lambda x: (-x[0], x[1]))
    chosen = sorted(scored[:count], key=lambda x: x[1])
    return [d for _, _, d in chosen]


def lax_step(sim, dec, group="laxites"):
    jobs = [j for j, _ in dec.ready]
    ent = [("L(%s) =" % job_name(j, jobs), v, F(1, 1000)) for j, v in dec.ready]
    prompt = ["Laxités à **t=%s** (L = d − t − Crest) des jobs prêts :" % fmt(dec.t)]
    return Step("lax", group, prompt, {"entries": ent, "sim": sim, "dec": dec})


def lax0_step(sim):
    dec = sim.decisions[0]
    st = lax_step(sim, dec, "laxites-t0")
    st.prompt = ["Avant de tracer : **laxités à t=0** (L = d − t − Crest) ?"]
    return st


# ---- builders ----

def build_course(ex_id):
    lvl = int(ex_id[1])
    name = ex_id.split("/", 1)[1]
    if lvl == 2:
        ts = COURSE_SYSTEMS[name]
        title = {"cours-7.2": "Exemple du cours, fig. 7.2",
                 "cours-7.5": "Exemple du cours, fig. 7.5 (RM)"}[name]
        H = hyper(ts)
        return Exercise(ex_id, 2, title, ts, test_steps(ts, ["RM"]) + [
            grid_step(ts, "RM", 0, H, granularity(ts))])
    if lvl == 3:
        ts = COURSE_SYSTEMS[name]
        if name == "cours-7.4":
            g, t1 = F(1, 10), F(5)
            note = "grille sur [0 ; 5] par pas de 0,1 (le premier job de τ2)"
        else:
            g, t1 = granularity(ts), hyper(ts)
            note = ""
        title = {"cours-7.4": "Exemple du cours, fig. 7.4", "td7-ex1": "TD 7, exercice 1"}[name]
        return Exercise(ex_id, 3, title, ts, test_steps(ts, ["RM", "EDF"]) + [
            grid_step(ts, "RM", 0, t1, g), grid_step(ts, "EDF", 0, t1, g)], note=note)
    if lvl == 4:
        ts = COURSE_SYSTEMS[name]
        title = {"cours-7.3": "Exemple du cours, fig. 7.3", "td7-ex2": "TD 7, exercice 2",
                 "cours-ex5": "Cours, exercice 5"}[name]
        t1 = {"cours-7.3": F(125), "td7-ex2": F(24), "cours-ex5": F(30)}[name]
        g = granularity(ts)
        note = "grille sur [0 ; 125] par pas de 2,5" if name == "cours-7.3" else ""
        return Exercise(ex_id, 4, title, ts, test_steps(ts, [], dm_mode=True) + [
            grid_step(ts, "RM", 0, t1, g), grid_step(ts, "DM", 0, t1, g)],
            show_D=True, show_phi=has_phases(ts), note=note)
    if lvl == 5:
        ts = COURSE_SYSTEMS[name]
        title = {"cours-7.5": "Exemple du cours, fig. 7.5 (LST)", "td7-ex1": "TD 7, exercice 1",
                 "cours-ex4": "Cours, exercice 4"}[name]
        return lst_exercise(ex_id, title, ts)
    raise KeyError(ex_id)


def lst_exercise(ex_id, title, ts, level=5):
    H = hyper(ts)
    g = granularity(ts)
    sim = simulate(ts, "LST", H)
    steps = test_steps(ts, ["LST"]) + [lax0_step(sim), grid_step(ts, "LST", 0, H, g, sim=sim)]
    steps += [lax_step(sim, d) for d in lax_instants(sim)]
    return Exercise(ex_id, level, title, ts, steps)


def build_random(level, cat, rng=random):
    ts = random_system(level, cat, rng)
    ex_id = "n%d/tirage-%s" % (level, cat)
    title = "Tirage aléatoire"
    H = hyper(ts)
    g = granularity(ts)
    if level in (1, 2):
        return Exercise(ex_id, level, title, ts, test_steps(ts, ["RM"]) + [
            grid_step(ts, "RM", 0, H, g)])
    if level == 3:
        return Exercise(ex_id, level, title, ts, test_steps(ts, ["RM", "EDF"]) + [
            grid_step(ts, "RM", 0, H, g), grid_step(ts, "EDF", 0, H, g)])
    if level == 4:
        t1 = study_end(ts)
        return Exercise(ex_id, level, title, ts, test_steps(ts, [], dm_mode=True) + [
            grid_step(ts, "RM", 0, t1, g), grid_step(ts, "DM", 0, t1, g)],
            show_D=True, show_phi=has_phases(ts))
    return lst_exercise(ex_id, title, ts, level)


SERVER_PRIO_OPTS = [("haute", "la plus haute (plus petite période)"),
                    ("intermédiaire", "intermédiaire"), ("basse", "la plus basse")]


def build_server(ex_id):
    name = ex_id.split("/", 1)[1]
    tasks, (Ts, Cs), aps, horizon = SERVER_SYSTEMS[name]
    prio = Step("mcq", "priorite", ["Quelle **priorité RM** reçoit le serveur (T_S=%s, C_S=%s) ?"
                                    % (fmt(Ts), fmt(Cs))], {
        "options": SERVER_PRIO_OPTS, "good": server_rank(name),
        "bullets": ["Le serveur est une tâche périodique (T_S ; C_S) classée par RM comme les "
                    "autres (§7.5.2)"]})
    steps = [prio]
    if name == "cours-7.8":
        sp, sd = server_sim(name, "polling"), server_sim(name, "deferrable")
        start_p = min(s.s for s in sp.segs if s.key == "S")
        start_d = min(s.s for s in sd.segs if s.key == "S")
        run_d = max(s.e - s.s for s in sd.segs if s.key == "S")
        steps.append(Step("num", "scrutation", [
            "**Serveur par scrutation** : quand le service de A1 commence-t-il, et quand A1 "
            "termine-t-elle ?"], {
            "entries": [("début =", start_p, F(0)), ("fin de A1 =", sp.ap_finish["A1"], F(0))],
            "bullets": ["À t=0 la file est vide : budget perdu jusqu'au réveil suivant (§7.5.2)",
                        "Une tâche arrivée juste après le réveil attend une période entière"],
            "chart": ("polling", sp)}))
        steps.append(Step("num", "ajournable", [
            "**Serveur ajournable** : début du service, fin de A1, et durée d'exécution "
            "d'affilée du serveur autour de t=3 ?"], {
            "entries": [("début =", start_d, F(0)), ("fin de A1 =", sd.ap_finish["A1"], F(0)),
                        ("d'affilée =", run_d, F(0))],
            "bullets": ["Le budget est conservé pendant la période : service dès l'arrivée",
                        "Fin de période puis recharge : **double impact**, %s > C_S (§7.5.2)" %
                        fmt(run_d)],
            "chart": ("deferrable", sd)}))
        return Exercise(ex_id, 6, "Exemple du cours, fig. 7.8", tasks, steps, show_phi=True,
                        server=name)
    kinds = ("background", "polling", "deferrable") if name == "td7-A" else ("polling",
                                                                             "deferrable")
    for kind in kinds:
        sim = server_sim(name, kind)
        st = grid_step(tasks, "RM", 0, horizon, F(1, 2), label=kind, server=kind, sim=sim)
        st.group = "grille-" + {"background": "fond", "polling": "scrutation",
                                "deferrable": "ajournable"}[kind]
        steps.append(st)
    if name == "td7-A":
        fp, fb = server_sim(name, "polling").ap_finish, server_sim(name, "background").ap_finish
        steps.append(Step("mcq", "comparaison", [
            "Le **serveur par scrutation** fait-il mieux que la **tâche de fond** ici ?"], {
            "options": [("pire", "non : pareil pour A1, et pire pour A2"),
                        ("mieux", "oui pour A1 et A2, il est plus prioritaire"),
                        ("egal", "exactement pareil pour les deux")],
            "good": "pire" if fp["A2"] > fb["A2"] and fp["A1"] == fb["A1"] else "?",
            "bullets": ["A1 : fin %s (fond) contre %s (scrutation) ; A2 : %s contre %s" % (
                fmt(fb["A1"]), fmt(fp["A1"]), fmt(fb["A2"]), fmt(fp["A2"])),
                "La scrutation ne sert qu'aux réveils, et dans la limite du budget (§7.5.2)"]}))
    title = {"td7-A": "TD 7, exercice 3 (partie A)", "cours-ex6": "Cours, exercice 6"}[name]
    return Exercise(ex_id, 6, title, tasks, steps, server=name)


def ds_args(rm, lst):
    """(valid, text) arguments for "RM or LST?"; the instance-specific one is computed."""
    return [
        (rm.ok(), "RM tient toutes les échéances sur [0;12] : le chronogramme le prouve, "
                  "malgré U > U_RM(3)"),
        (True, "Priorités fixes : implantation triviale dans un RTOS, aucun recalcul en ligne"),
        (True, "LST recalcule les laxités à chaque tick et doit connaître le temps restant "
               "de chaque job (surcoût)"),
        (True, "En général, LST multiplie les préemptions quand deux laxités sont voisines "
               "(thrashing)"),
        (True, "En surcharge, RM sert toujours les plus prioritaires ; un algorithme dynamique "
               "peut provoquer un effet domino"),
        (False, "LST est optimal, donc toujours préférable"),
        (False, "U > U_RM(3) : RM n'est pas ordonnançable"),
        (rm.preemptions() < lst.preemptions(),
         "Sur ce tracé [0;12], RM fait moins de préemptions que LST"),
    ]


def build_ds():
    ts = COURSE_SYSTEMS["ds"]
    rm, lst = simulate(ts, "RM", 12), simulate(ts, "LST", 12)
    args = ds_args(rm, lst)
    steps = test_steps(ts, ["RM", "LST"], ask_H=False)
    steps += [grid_step(ts, "RM", 0, 12, F(1, 2), sim=rm), grid_step(ts, "LST", 0, 12, F(1, 2),
                                                                       sim=lst)]
    steps += [lax_step(lst, d) for d in lax_instants(lst, count=4, exclude=())]
    steps.append(Step("mcq", "choix", ["**RM ou LST** pour ce système ?"], {
        "options": [("RM", "RM"), ("LST", "LST")], "good": "RM" if rm.ok() else "LST",
        "bullets": ["Les deux tiennent les échéances : on prend le plus simple et le plus "
                    "prévisible (§7.3.5, tab. 7.1)",
                    "Préemptions sur [0;12] : RM %d, LST %d" % (rm.preemptions(),
                                                                lst.preemptions())]}))
    steps.append(Step("multi", "arguments", ["Coche **tous** les arguments valables :"], {
        "options": [txt for _, txt in args], "good": {k for k, (ok, _) in enumerate(args) if ok},
        "bullets": ["« Le test ne conclut pas » ≠ « non ordonnançable » (§7.4)",
                    "LST : recalcul à chaque tick, préemptions nombreuses en général (§7.3.4)",
                    "Ici pourtant : RM %d préemptions, LST %d — une mesure n'est pas une règle" % (
                        rm.preemptions(), lst.preemptions())]}))
    return Exercise("ds/ds-2020-2021", 7, "DS 2020-2021, exercice II", ts, steps)


LEVELS = 7
LEVEL_NAMES = {1: "RM", 2: "RM au-dessus de la borne", 3: "EDF contre RM", 4: "DM, D < T, phases",
               5: "LST et laxités", 6: "serveurs apériodiques", 7: "Mode DS"}
NOVELTY = {
    1: "Échauffement : RM — calcule U, compare à la bonne borne, puis remplis le chronogramme.",
    2: "Nouveau : U au-dessus de la borne — le test ne conclut pas, seul le chronogramme tranche.",
    3: "Nouveau : EDF contre RM sur le même système — sous EDF, la courte période n'est pas "
       "toujours prioritaire.",
    4: "Nouveau : échéances D < T et phases — DM classe par D, et Liu-Layland ne s'applique plus.",
    5: "Nouveau : LST — L = d − t − Crest recalculée à chaque tick ; égalité : on garde la tâche "
       "en cours.",
    6: "Nouveau : apériodiques — scrutation (budget perdu si la file est vide) contre ajournable "
       "(double impact).",
    7: "Mode DS 2020-2021 : l'exercice II exact — RM puis LST sur [0;12], puis « RM ou LST ? ».",
}
PLAYLIST = {
    1: ["n1/tirage", "n1/tirage"],
    2: ["n2/cours-7.2", "n2/cours-7.5", "n2/tirage"],
    3: ["n3/cours-7.4", "n3/td7-ex1", "n3/tirage"],
    4: ["n4/cours-7.3", "n4/td7-ex2", "n4/cours-ex5", "n4/tirage"],
    5: ["n5/cours-7.5", "n5/td7-ex1", "n5/cours-ex4", "n5/tirage"],
    6: ["n6/cours-7.8", "n6/td7-A", "n6/cours-ex6"],
    7: ["ds/ds-2020-2021"],
}
COURSE_IDS = [e for lv in range(2, 6) for e in PLAYLIST[lv] if "tirage" not in e]
SERVER_IDS = PLAYLIST[6]


def build_exercise(ex_id, rng=random):
    """ex_id: course id, 'nX/tirage-<cat>', or 'nX/tirage' (category picked by the caller)."""
    if ex_id.startswith("ds/"):
        return build_ds()
    if ex_id in SERVER_IDS:
        return build_server(ex_id)
    if "/tirage-" in ex_id:
        lvl, cat = int(ex_id[1]), ex_id.split("tirage-", 1)[1]
        return build_random(lvl, cat, rng)
    return build_course(ex_id)


def all_exercise_ids():
    out = []
    for lv in range(1, LEVELS + 1):
        for e in PLAYLIST[lv]:
            if e.endswith("/tirage"):
                for c in RANDOM_CATS[lv]:
                    x = "%s-%s" % (e, c)
                    if x not in out:
                        out.append(x)
            elif e not in out:
                out.append(e)
    return out


GROUP_TXT = {"tests": "tests U/borne/H", "laxites-t0": "laxités à t=0",
             "laxites": "laxités aux décisions", "priorite": "priorité du serveur",
             "scrutation": "scrutation : début, fin de A1", "comparaison": "scrutation ou fond ?",
             "ajournable": "ajournable : fin de A1, double impact", "choix": "RM ou LST ?",
             "arguments": "arguments du choix", "grille-fond": "chrono tâche de fond",
             "grille-scrutation": "chrono scrutation", "grille-ajournable": "chrono ajournable"}
EX_SHORT = {"cours-7.2": "fig. 7.2", "cours-7.4": "fig. 7.4", "cours-7.5": "fig. 7.5",
            "cours-7.3": "fig. 7.3", "cours-7.8": "fig. 7.8", "cours-ex4": "cours ex. 4",
            "cours-ex5": "cours ex. 5", "cours-ex6": "cours ex. 6", "td7-ex1": "TD7 ex. 1",
            "td7-ex2": "TD7 ex. 2", "td7-A": "TD7 ex. 3A", "ds-2020-2021": "DS 2020-21"}
FULL_TXT = {
    "n2/cours-7.2": "U=0,9 > 0,780, RM tient (τ3 finit à 15)",
    "n2/cours-7.5": "RM : τ3 manque t=8",
    "n3/cours-7.4": "RM de justesse (τ2 finit à 5) ; EDF garde τ2 à t=4",
    "n3/td7-ex1": "RM : τ1 manque t=6 ; EDF sans préemption",
    "n4/cours-7.3": "RM échoue (82,5), DM tient",
    "n4/td7-ex2": "RM : τ2 manque t=5 ; DM : R3 = 22",
    "n4/cours-ex5": "RM : R2 = 7 > 6 ; DM tient",
    "n5/cours-7.5": "L1=3, L2=4, L3=5 à t=0",
    "n5/td7-ex1": "LST préempte à t=8",
    "n5/cours-ex4": "égalités à t=3 et t=9",
    "n6/cours-7.8": "fin 6,7 (scrutation) / 6,5 (ajournable)",
    "n6/td7-A": "A1 : 9 / 9 / 5 ; A2 : 10,5 / 13 / 10,5",
    "n6/cours-ex6": "A1 : 10,5 / 5,5 ; A2 : 15,5 / 12",
    "ds/ds-2020-2021": "RM tient : on garde RM",
}


def coverage_items(rng=None):
    rng = rng or random.Random(7)
    items = []
    for ex_id in all_exercise_ids():
        ex = build_exercise(ex_id, rng)
        lvl = ex.level
        base = ex_id.split("/", 1)[1]
        if base.startswith("tirage-"):
            cat = base.split("-", 1)[1]
            k = RANDOM_CATS[lvl].index(cat) + 1
            hid_ex = "tirage %s" % "ABC"[k - 1]
            full_ex = "tirage %s (%s)" % ("ABC"[k - 1], CAT_TXT[(lvl, cat)])
        else:
            hid_ex = EX_SHORT[base]
            full_ex = "%s : %s" % (EX_SHORT[base], FULL_TXT.get(ex_id, ""))
        for cid in ex.cov_ids():
            grp = cid.rsplit("/", 1)[1]
            gt = GROUP_TXT.get(grp) or "chrono " + grp.split("-", 1)[1]
            items.append({"id": cid, "group": "Niveau %d — %s" % (lvl, LEVEL_NAMES[lvl]),
                          "hidden": "%s · %s" % (gt, hid_ex),
                          "full": "%s · %s" % (gt, full_ex)})
    return items


def exercise_of_case(case_id):
    ex_id, grp = case_id.rsplit("/", 1)
    return ex_id, grp


def favored(options, todo_ids, prefix, rng=random, bias=0.85):
    """Pick a category, favouring the ones whose cases are never seen or failed."""
    todo = [o for o in options if any(t.startswith(prefix + o + "/") for t in todo_ids)]
    if todo and rng.random() < bias:
        return rng.choice(todo)
    return rng.choice(options)


# ----------------------------------------------------------------------
# What is visible before an answer (anti-spoiler check)
# ----------------------------------------------------------------------

def card_lines(ex):
    lines = [task_text(t, ex.show_D, ex.show_phi) for t in ex.tasks]
    if ex.server:
        _, (Ts, Cs), aps, horizon = SERVER_SYSTEMS[ex.server]
        lines.append("serveur τS : T_S=%s, C_S=%s" % (fmt(Ts), fmt(Cs)))
        lines += ["%s : arrivée t=%s, durée %s" % (a.name, fmt(a.arrival), fmt(a.C)) for a in aps]
    if ex.note:
        lines.append(ex.note)
    return lines


SPOILER_RE = re.compile(r"\bU\s*=\s*\d|\bH\s*=\s*\d|U_RM\(\d\)\s*=|Δ\s*=\s*\d|ppcm\([^)]*\)\s*=|"
                        r"\bL\d*\s*=\s*-?\d|laxit\w*\s*[:=]\s*-?\d")


def visible_before(ex, k):
    """Texts on screen before step k is answered: cards + prompts of steps 0..k."""
    txt = list(card_lines(ex))
    for s in ex.steps[:k + 1]:
        txt += s.prompt
        if s.kind == "grid":
            txt += [grid_prompt(ex, s)]
        if s.kind in ("num", "lax"):
            txt += [lab for lab, _, _ in s.data["entries"]]
        if s.kind in ("mcq",):
            txt += [o for _, o in s.data["options"]]
        if s.kind == "multi":
            txt += s.data["options"]
    return txt


def grid_prompt(ex, step):
    d = step.data
    if d.get("server"):
        what = {"background": "apériodiques en tâche de fond",
                "polling": "serveur par scrutation", "deferrable": "serveur ajournable"}[
            d["server"]]
        head = "**Chronogramme RM, %s**, sur [%s ; %s]" % (what, fmt(d["t0"]), fmt(d["t1"]))
        rules = ["- La ligne τS montre quand le serveur (ou la tâche de fond) exécute A1 / A2",
                 "- " + {"background": "Fond : les apériodiques n'utilisent que le temps libre",
                         "polling": "Scrutation : file vide au réveil → budget perdu ; budget "
                                    "perdu aussi dès que la file se vide",
                         "deferrable": "Ajournable : budget conservé dans la période, rechargé "
                                       "(sans cumul) à chaque réveil"}[d["server"]]]
    else:
        head = "**Chronogramme %s** sur [%s ; %s] — une case = %s" % (
            d["algo"], fmt(d["t0"]), fmt(d["t1"]), fmt(d["g"]))
        rules = ["- " + ALGO_RULE[d["algo"]], "- " + TIE_RULE[d["algo"]]]
    return "\n".join([head, "- Clique ou glisse sur une ligne : qui s'exécute dans chaque tranche ?"]
                     + rules)


# ======================================================================
# Self-test (no window)
# ======================================================================

def segs_of(sim):
    return [(s.s, s.e, s.key) for s in sim.segs]


def S(*vals):
    return [(frac(a), frac(b), k) for a, b, k in vals]


def lax_rows(sim, t1):
    """Laxity sequence of each task at integer ticks in [0, t1[ (as on fig. 7.5 / 10.2)."""
    rows = {}
    for t in sorted(sim.lax):
        if t >= t1:
            continue
        for j, L in sim.lax[t]:
            rows.setdefault(j.key, []).append(L)
    return rows


def selftest():
    # --- numbers ---
    assert fmt(F(23, 24)) == "0,958" and fmt(F(5, 2)) == "2,5" and fmt(F(9, 10)) == "0,9"
    assert parse_num("2,5") == F(5, 2) and parse_num("23/24") == F(23, 24)
    assert parse_num("abc") is None
    assert hyperperiod([50, "62.5", 125]) == 250 and hyperperiod([6, 4, 12]) == 12
    assert fmt(ll_bound(3)) == "0,780" and fmt(ll_bound(2)) == "0,828" and fmt(ll_bound(4)) == "0,757"

    # --- fig. 7.2: RM, U = 0,9 > 0,780, tau3 ends at 15 ---
    ts = COURSE_SYSTEMS["cours-7.2"]
    assert utilization(ts) == F(9, 10) and rm_conclusion(ts) == "nc" and hyper(ts) == 20
    sim = simulate(ts, "RM", 20)
    assert sim.ok()
    j3 = [j for j in sim.jobs if j.key == 3][0]
    assert j3.finish == 15, j3.finish

    # --- fig. 7.4: RM tau2 ends exactly at 5; EDF keeps tau2 at t=4 ---
    ts = COURSE_SYSTEMS["cours-7.4"]
    assert utilization(ts) == F(91, 100)
    rm, edf = simulate(ts, "RM", 10), simulate(ts, "EDF", 10)
    assert rm.ok() and edf.ok()
    assert [j for j in rm.jobs if j.key == 2][0].finish == 5
    d4 = edf.decision_at(F(4))
    assert d4.t == 4 and d4.chosen.key == 2 and d4.prev.key == 2
    assert rm.decision_at(F(4)).chosen.key == 1
    assert segs_of(edf)[:5] == S((0, "0.9", 1), ("0.9", 2, 2), (2, "2.9", 1), ("2.9", "4.1", 2),
                                 ("4.1", 5, 1))
    assert aligned(rm, 0, 5, F(1, 10)) and aligned(edf, 0, 5, F(1, 10))

    # --- fig. 7.5: RM misses tau3 at 8 (2 units of 3); EDF and LST hold on H = 24 ---
    ts = COURSE_SYSTEMS["cours-7.5"]
    assert hyper(ts) == 24 and fmt(utilization(ts)) == "0,958"
    rm = simulate(ts, "RM", 24)
    miss = [j for j in rm.misses if j.key == 3]
    assert miss and miss[0].d == 8 and miss[0].finish > 8
    assert segs_of(rm)[:6] == S((0, 1, 1), (1, 3, 2), (3, 4, 3), (4, 5, 1), (5, 6, 3), (6, 8, 2))
    assert simulate(ts, "EDF", 24).ok()
    lst = simulate(ts, "LST", 24)
    assert lst.ok()
    assert [(j.key, L) for j, L in lst.lax[F(0)]] == [(1, 3), (2, 4), (3, 5)]
    rows = lax_rows(lst, 24)
    assert rows[1] == [3, 3, 2, 1, 3, 2, 3, 2, 3, 3, 2], rows[1]
    assert rows[2] == [4, 3, 3, 4, 3, 3, 4, 3, 2, 2, 4, 3, 3], rows[2]
    assert rows[3] == [5, 4, 3, 2, 2, 2, 5, 4, 3, 3, 3, 5, 4, 4, 4, 3, 2, 1], rows[3]

    # --- fig. 7.3: RM fails (tau2 waits until 75, deadline 82,5), DM holds on [0, 550] ---
    ts = COURSE_SYSTEMS["cours-7.3"]
    assert utilization(ts) == F(86, 100) and density(ts) == F(3, 2) and dm_conclusion(ts) == "b"
    assert hyper(ts) == 250 and study_end(ts) == 550
    rm = simulate(ts, "RM", study_end(ts))
    m = [j for j in rm.misses if j.key == 2]
    assert m and m[0].d == F(165, 2)
    j22 = [j for j in rm.jobs if j.key == 2 and j.k == 2][0]
    assert [s.s for s in rm.segs if s.job is j22][0] == 75
    assert simulate(ts, "DM", study_end(ts)).ok()
    assert dm_order(ts) == [2, 3, 1] and rm_order(ts) == [1, 2, 3]
    assert granularity(ts) == F(5, 2) and n_cells(0, 125, F(5, 2)) == 50

    # --- fig. 7.6: RM, tau4 ends exactly at 9, tau5 misses at 10 without any CPU ---
    ts = COURSE_SYSTEMS["cours-7.6"]
    rm = simulate(ts, "RM", 10)
    assert [j for j in rm.jobs if j.key == 4][0].finish == 9
    j5 = [j for j in rm.jobs if j.key == 5][0]
    assert j5.missed and j5.rem == 1

    # --- fig. 7.8: polling ends A1 at 6,7, deferrable at 6,5 (1,2 in a row: double impact) ---
    sp, sd = server_sim("cours-7.8", "polling"), server_sim("cours-7.8", "deferrable")
    assert sp.ap_finish["A1"] == F("6.7") and sd.ap_finish["A1"] == F("6.5")
    assert [(s.s, s.e) for s in sp.segs if s.key == "S"] == [(3, 4), (6, F("6.7"))]
    assert [(s.s, s.e) for s in sd.segs if s.key == "S"] == [(F("2.8"), 4), (6, F("6.5"))]
    assert sp.ok() and sd.ok() and server_rank("cours-7.8") == "haute"

    # --- TD 7 ex. 1 ---
    ts = COURSE_SYSTEMS["td7-ex1"]
    assert utilization(ts) == F(23, 24) and hyper(ts) == 12 and rm_conclusion(ts) == "nc"
    rm, edf, lst = simulate(ts, "RM", 12), simulate(ts, "EDF", 12), simulate(ts, "LST", 12)
    assert segs_of(rm) == S((0, 2, 2), (2, 4, 1), (4, 6, 2), (6, "6.5", 1), ("6.5", 8, 1),
                            (8, 10, 2), (10, 11, 1), (11, "11.5", 3))
    assert [j.d for j in rm.misses] == [6] and rm.misses[0].finish == F("6.5")
    assert segs_of(edf) == S((0, 2, 2), (2, "4.5", 1), ("4.5", "6.5", 2), ("6.5", 9, 1),
                             (9, 11, 2), (11, "11.5", 3))
    assert edf.ok() and lst.ok()
    assert [(j.key, L) for j, L in lst.lax[F(0)]] == [(1, F("3.5")), (2, 2), (3, F("11.5"))]
    assert segs_of(lst)[:3] == segs_of(edf)[:3] and lst.segs[3].s == 6.5 and lst.segs[3].e == 8
    d8 = lst.decision_at(F(8))
    assert d8.t == 8 and d8.chosen.key == 2 and d8.prev.key == 1
    assert {j.key: v for j, v in d8.ready} == {1: 3, 2: 2, 3: F("3.5")}
    d9 = lst.decision_at(F(9))
    assert d9.t == 9 and d9.rule == "keep" and d9.chosen.key == 2
    assert edf.decision_at(F(8)).rule == "keep" and edf.decision_at(F(8)).chosen.key == 1
    assert (rm.preemptions(), edf.preemptions(), lst.preemptions()) == (2, 0, 1)

    # --- TD 7 ex. 2: RM tau2,1 misses at 5 (3 of 4 units), DM trace, R3 = 22 ---
    ts = COURSE_SYSTEMS["td7-ex2"]
    rm, dm = simulate(ts, "RM", 24), simulate(ts, "DM", 24)
    j21 = [j for j in rm.jobs if j.key == 2][0]
    assert j21.missed and j21.d == 5
    assert sum(min(s.e, 5) - s.s for s in rm.segs if s.job is j21 and s.s < 5) == 3
    assert segs_of(dm) == S((0, 4, 2), (4, 6, 1), (6, 8, 3), (8, 10, 1), (10, 12, 3), (12, 16, 2),
                            (16, 18, 1), (18, 22, 3)) and dm.ok()
    assert fmt(density(ts)) == "1,414" and dm_conclusion(ts) == "b"

    # --- course ex. 5: DM, first jobs of tau1 at 7 and tau3 at 14 ---
    ts = COURSE_SYSTEMS["cours-ex5"]
    dm = simulate(ts, "DM", 60)
    assert dm.ok() and not schedulable(ts, "RM")
    assert [j for j in dm.jobs if j.key == 1][0].finish == 7
    assert [j for j in dm.jobs if j.key == 3][0].finish == 14
    assert rm_conclusion(ts) == "ok" and dm_conclusion(ts) == "b"   # the trap: D != T

    # --- course ex. 4: LST laxities of fig. 10.2 and decision table ---
    ts = COURSE_SYSTEMS["cours-ex4"]
    lst, edf = simulate(ts, "LST", 12), simulate(ts, "EDF", 12)
    rows = lax_rows(lst, 12)
    h = F(1, 2)
    assert rows[1] == [5 * h, 3 * h, 3 * h, 5 * h, 3 * h, 3 * h, 5 * h, 5 * h, 3 * h, h], rows[1]
    assert rows[2] == [2, 2, 1, 2, 3 * h, 2], rows[2]
    assert rows[3] == [9 * h, 7 * h, 5 * h, 2, 9 * h, 7 * h, 3, 2, 1], rows[3]
    d3 = lst.decision_at(F(3))
    assert d3.t == 3 and d3.rule == "keep" and d3.chosen.key == 3
    d9 = lst.decision_at(F(9))
    assert d9.rule == "index" and d9.chosen.key == 2
    d25 = lst.decision_at(F("2.5"))
    assert d25.t == F("2.5") and [(j.key, v) for j, v in d25.ready] == [(3, 2)]
    assert (edf.blocks(), lst.blocks()) == (9, 11)
    assert not simulate(ts, "RM", 12).ok()

    # --- TD 7 ex. 3 part A: finish times of A1 / A2 (background, polling, deferrable) ---
    fins = {k: server_sim("td7-A", k).ap_finish for k in ("background", "polling", "deferrable")}
    assert fins["background"] == {"A1": 9, "A2": F("10.5")}
    assert fins["polling"] == {"A1": 9, "A2": 13}
    assert fins["deferrable"] == {"A1": 5, "A2": F("10.5")}
    assert server_rank("td7-A") == "haute"
    # course ex. 6
    assert server_sim("cours-ex6", "polling").ap_finish == {"A1": F("10.5"), "A2": F("15.5")}
    assert server_sim("cours-ex6", "deferrable").ap_finish == {"A1": F("5.5"), "A2": 12}
    assert server_rank("cours-ex6") == "intermédiaire"

    # --- DS 2020-2021 part II ---
    ts = COURSE_SYSTEMS["ds"]
    assert utilization(ts) == F(5, 6) and rm_conclusion(ts) == "nc" and dyn_conclusion(ts) == "ok"
    rm, lst = simulate(ts, "RM", 12), simulate(ts, "LST", 12)
    assert rm.ok() and lst.ok() and granularity(ts) == F(1, 2)
    assert segs_of(rm)[:5] == S((0, "0.5", 1), ("0.5", "2.5", 2), ("2.5", 3, 3), (3, "3.5", 1),
                                ("3.5", 4, 3))
    assert (rm.preemptions(), lst.preemptions()) == (2, 1)   # here RM preempts MORE
    ds = build_ds()
    assert ds.steps[-2].data["good"] == "RM"

    # --- every exercise: grids aligned, at most MAX_CELLS (+ course exceptions), answers hidden ---
    rng = random.Random(1)
    for ex_id in all_exercise_ids():
        ex = build_exercise(ex_id, rng)
        check_exercise(ex)

    selftest_generators()
    print("chrono_ordo selftest OK")


def check_exercise(ex):
    for k, st in enumerate(ex.steps):
        if st.kind == "grid":
            d = st.data
            assert aligned(d["sim"], d["t0"], d["t1"], d["g"]), (ex.id, st.group)
            assert n_cells(d["t0"], d["t1"], d["g"]) <= 50, (ex.id, n_cells(d["t0"], d["t1"], d["g"]))
            assert len(grid_answer(d["sim"], d["t0"], d["t1"], d["g"])) == n_cells(
                d["t0"], d["t1"], d["g"])
        vis = " | ".join(visible_before(ex, k))
        m = SPOILER_RE.search(vis)
        assert m is None, (ex.id, k, m.group(0), vis)
        if st.kind in ("num", "lax"):
            for _, ans, _ in st.data["entries"]:
                a = fmt(ans)
                if len(a) >= 4 and "," in a:        # derived decimals (U, bound, density)
                    data = set(re.findall(r"\d+(?:,\d+)?", " ".join(card_lines(ex))))
                    assert a in data or a not in vis, (ex.id, k, a)
        if st.kind == "grid" and k > 0:
            # the grid (whose end often equals H) only appears after the H question
            assert not any(s.kind == "num" and s.group == "tests" for s in ex.steps[k + 1:])
        if st.kind == "mcq":
            assert st.data["good"] in [o for o, _ in st.data["options"]], (ex.id, st.group)


def selftest_generators(n=1000):
    rng = random.Random(2026)
    stats = {}
    for level in range(1, 6):
        for i in range(n):
            cat = RANDOM_CATS[level][i % 3]
            ts = random_system(level, cat, rng)
            s = stats.setdefault(level, {"harm": 0, "nonidx": 0, "Hmax": 0, "concl": {}, "ok": 0,
                                         "ko": 0, "tie": 0, "trap": 0, "phase": 0, "diff": 0,
                                         "eqT": 0, "half": 0})
            H = hyper(ts)
            s["harm"] += is_harmonic(ts)
            order = dm_order(ts) if level == 4 else rm_order(ts)
            s["nonidx"] += order != sorted(order)
            s["Hmax"] += H == max(t.T for t in ts)
            s["eqT"] += len({t.T for t in ts}) < len(ts)
            s["half"] += granularity(ts) == F(1, 2)
            concl = dm_conclusion(ts) if level == 4 else rm_conclusion(ts)
            s["concl"][concl] = s["concl"].get(concl, 0) + 1
            algo = {1: "RM", 2: "RM", 3: "EDF", 4: "DM", 5: "LST"}[level]
            end = study_end(ts)
            sim = simulate(ts, algo, end)
            s["ok" if sim.ok() else "ko"] += 1
            assert n_cells(0, end, granularity(ts)) <= MAX_CELLS, (level, ts)
            assert aligned(sim, 0, end, granularity(ts))
            if level == 3:
                s["tie"] += relevant_tie(sim)
                s["trap"] += edf_trap(sim, ts)
                s["diff"] += not same_schedule(sim, simulate(ts, "RM", end))
            if level == 5:
                s["tie"] += relevant_tie(sim)
                s["diff"] += not same_schedule(sim, simulate(ts, "EDF", end))
            if level == 4:
                s["phase"] += has_phases(ts)
                assert constrained(ts)
            # category really holds
            if level == 1 and cat == "sous":
                assert float(utilization(ts)) <= ll_bound(len(ts)) and not is_harmonic(ts)
            if level == 1 and cat == "harm":
                assert is_harmonic(ts) and rm_conclusion(ts) == "ok"
            if level == 2 and cat == "ok":
                assert sim.ok() and rm_conclusion(ts) == "nc"
            if level == 2 and cat == "ko":
                assert not sim.ok() and utilization(ts) <= 1
            if level == 3 and cat == "rmko":
                assert sim.ok() and not schedulable(ts, "RM")
            if level == 4 and cat == "rmko":
                assert sim.ok() and not schedulable(ts, "RM")
            if level == 5 and cat == "egalite":
                assert relevant_tie(sim)
            if cat == "surcharge":
                assert utilization(ts) > 1 and not sim.ok()
    for level, s in stats.items():
        frac_h = s["harm"] / n
        assert frac_h <= 0.40, (level, frac_h)
        assert s["nonidx"] >= 0.3 * n, (level, s["nonidx"])     # index != priority order
        assert s["Hmax"] <= 0.7 * n, (level, s["Hmax"])         # H is often not max T
        assert len(s["concl"]) >= 2, (level, s["concl"])        # conclusion not guessable
        if level >= 2:
            assert s["ok"] >= 0.2 * n and s["ko"] >= 0.2 * n, (level, s["ok"], s["ko"])
    assert 0.05 * n <= stats[1]["harm"] <= 0.45 * n, stats[1]["harm"]
    assert stats[1]["concl"].get("nc", 0) >= 0.2 * n
    assert stats[3]["tie"] >= 0.1 * n and stats[3]["trap"] >= 0.5 * n, stats[3]
    assert stats[5]["tie"] >= 0.3 * n and stats[5]["diff"] >= 0.3 * n, stats[5]
    assert 0.3 * n <= stats[4]["phase"] <= 0.7 * n
    assert all(s["eqT"] > 0 for s in stats.values()), [s["eqT"] for s in stats.values()]
    assert all(0.2 * n <= s["half"] for lv, s in stats.items() if lv != 4)
    print("generators over %d draws per level:" % n)
    for level, s in stats.items():
        print("  level %d: harmonic %d, index!=prio %d, H=maxT %d, equal T %d, x,5 %d, ok %d, "
              "ko %d, conclusions %s, ties %d, EDF trap %d, phases %d, differs %d" % (
                  level, s["harm"], s["nonidx"], s["Hmax"], s["eqT"], s["half"], s["ok"], s["ko"],
                  s["concl"], s["tie"], s["trap"], s["phase"], s["diff"]))


def selftest_coverage():
    items = coverage_items()
    ids = [it["id"] for it in items]
    assert len(ids) == len(set(ids)), "duplicate coverage ids"
    assert coverage_items(random.Random(99)) == items or [i["id"] for i in coverage_items(
        random.Random(99))] == ids, "unstable ids"
    for it in items:
        assert not SPOILER_RE.search(it["hidden"]), it
        for v in FULL_TXT.values():
            assert v not in it["hidden"], it
    for cid in ids:                     # every case can be replayed exactly
        ex_id, grp = exercise_of_case(cid)
        ex = build_exercise(ex_id, random.Random(3))
        assert ex.id == ex_id and any(s.group == grp for s in ex.steps), cid
    print("chrono_ordo coverage OK: %d cases" % len(ids))




# ======================================================================
# User interface (tkinter)
# ======================================================================

from ui_common import SANS

FONT = (SANS, 13)
FONT_B = (SANS, 13, "bold")
FONT_BIG = (SANS, 16, "bold")
FONT_S = (SANS, 11)
FONT_SB = (SANS, 11, "bold")
FONT_XS = (SANS, 9)
FONT_XSB = (SANS, 9, "bold")
BG = "#1f2430"
FG = "#f0f0f0"
ACCENT = "#ffd166"
PAPER = "#fbfbf7"
TASK_COLORS = {"τ1": "#e76f51", "τ2": "#2a9d8f", "τ3": "#e9c46a", "τ4": "#9b5de5",
               "τ5": "#8ab17d", "τS": "#457b9d", "A1": "#457b9d", "A2": "#457b9d"}
LAX_COLOR = "#1f5fbf"
MISS_COLOR = "#d00000"


def color_of(key):
    if key is None:
        return "#eeeeee"
    name = key if isinstance(key, str) and not key == "S" else ("τS" if key == "S" else "τ%d" % key)
    if name.startswith("τ") and "," in name:
        name = name.split(",")[0]
    return TASK_COLORS.get(name, "#cccccc")


def _is_light(color):
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return 0.299 * r + 0.587 * g + 0.114 * b > 160


def make_banner(parent, **kw):
    """RichText on paper colour; light colours are painted as a chip so they stay readable."""
    from ui_common import RichText

    class ColorText(RichText):
        def _color_tag(self, key):
            color = key if key.startswith("#") else color_of(key)
            if not _is_light(color):
                return super()._color_tag(color)
            name = "chip_" + color.lstrip("#")
            self.tag_configure(name, background=color, foreground="#2c3e50")
            return name

        def set(self, markup, fg=None):
            # ui_common workaround: the height is computed once, from the logical lines when the
            # widget is not mapped yet, so wrapped lines can be cut. Re-fit after layout.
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
    banner = ColorText(parent, font=FONT, bg=PAPER, width=60, **kw)
    banner.bind("<Configure>", banner.refit)
    return banner


def fix_panel(cov, list_chars=36):
    """ui_common workaround: the "double-clic" hint is packed side=bottom AFTER the list
    (side=left), so it lands to the right of the list and widens the panel. Re-pack it."""
    import tkinter as tk
    hints = [w for w in cov.body.winfo_children()
             if isinstance(w, tk.Label) and w is not cov.summary]
    if hints:
        hints[-1].pack(side="bottom", before=cov.listbox)
    cov.listbox.config(width=list_chars, height=22)


def colorize(text):
    """Task names (τ1, τ2,3, τS, A1) in the colour of their blocks on the chronogram."""
    def sub(m):
        return "{%s|%s}" % (m.group(1).split(",")[0], m.group(1))
    return re.sub(r"(?<![{|\w])(τ\d(?:,\d+)?|τS|A\d)(?![\w|}])", sub, text)


@dataclass
class Row:
    key: object
    title: str
    sub: str
    sim: object = None


class App:
    W = 900
    X0, X1 = 128, 888
    RH = 58

    def __init__(self, root, rng=random):
        import tkinter as tk
        from ui_common import Coverage
        self.tk = tk
        self.root = root
        self.rng = rng
        root.title("Construis le chronogramme — SysTRe chapitre 7")
        root.configure(bg=BG)
        self.score = self.total = 0
        self.level = 1
        self.pi = 0
        self.ex = None
        self.si = 0
        self.group_ok = {}
        self.student = []
        self.geom = None
        self.revealed = []          # LST laxities already answered: [(t, [(job, L)])]
        self.answered = False
        self.cov = Coverage("chrono_ordo", coverage_items(), self.play_case)
        panel = self.cov.build(root)
        fix_panel(self.cov)
        panel.pack(side="right", fill="y")

        bar = tk.Frame(root, bg=BG)
        bar.pack(fill="x", padx=10, pady=4)
        self.level_lbl = tk.Label(bar, font=FONT_B, bg=BG, fg=FG)
        self.level_lbl.pack(side="left", padx=4)
        self.level_btns = {}
        for k in range(1, LEVELS + 1):
            b = self._button(bar, str(k), lambda k=k: self.goto(k), font=FONT_SB)
            b.pack(side="left", padx=1)
            self.level_btns[k] = b
        self._button(bar, "Rejouer", self.replay, color="#3a7d44").pack(side="right", padx=3)
        self.score_lbl = tk.Label(bar, font=(SANS, 12, "bold"), bg=BG, fg=ACCENT)
        self.score_lbl.pack(side="right", padx=6)
        self.novelty = tk.Label(root, font=FONT_SB, bg=BG, fg=ACCENT, anchor="w", justify="left",
                                wraplength=self.W)
        self.novelty.pack(fill="x", padx=12)
        self.prompt = make_banner(root, max_lines=6)
        self.prompt.pack(fill="x", padx=10, pady=(2, 0))
        self.canvas = tk.Canvas(root, width=self.W, height=200, bg=PAPER, highlightthickness=0)
        self.canvas.pack(padx=10, pady=4)
        self.canvas.bind("<Button-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.controls = tk.Frame(root, bg=BG)
        self.controls.pack(fill="x", padx=10, pady=2)
        sp = tk.Frame(self.controls, bg=BG, width=1, height=1)
        sp.spacer = True
        sp.pack(side="left")
        self.feedback = make_banner(root, max_lines=8)
        self.feedback.pack(fill="x", padx=10, pady=(3, 6))
        self.start_level()

    # ---------- helpers ----------
    def _button(self, parent, text, cmd, color="#3b4a6b", font=FONT_B, **kw):
        fg = "#1f2430" if _is_light(color) else "white"
        return self.tk.Button(parent, text=text, command=cmd, font=font, bg=color, fg=fg,
                              activebackground="#556", activeforeground="white", relief="flat",
                              padx=7, pady=3, **kw)

    def clear_controls(self):
        for w in self.controls.winfo_children():
            if not getattr(w, "spacer", False):
                w.destroy()

    def update_score(self):
        self.score_lbl.config(text="Score : %d / %d" % (self.score, self.total))
        self.level_lbl.config(text="Niveau %d/%d — %s" % (self.level, LEVELS,
                                                          LEVEL_NAMES[self.level]))
        for k, b in self.level_btns.items():
            b.config(bg="#c9184a" if k == self.level else "#3b4a6b")

    def ask(self, *lines):
        self.prompt.set("\n".join(lines))

    def say(self, ok, answer, bullets=()):
        head = "{#1e8449|✔ Bravo !}" if ok else "{#c0392b|✘ Réponse :} " + answer
        if ok and answer:
            head += " " + answer
        lines = [head] + [b if b.startswith("- ") else "- " + b for b in bullets]
        self.feedback.set("\n".join(colorize(x) for x in lines))

    def mark(self, ok, answer, bullets=()):
        """Score + coverage of the step's group (recorded at the group's last step)."""
        self.total += 1
        self.score += 1 if ok else 0
        self.answered = True
        step = self.ex.steps[self.si]
        g = step.group
        self.group_ok[g] = self.group_ok.get(g, True) and ok
        if all(s.group != g for s in self.ex.steps[self.si + 1:]):
            self.cov.record(self.ex.id + "/" + g, self.group_ok[g])
        self.say(ok, answer, bullets)
        self.update_score()
        self.after_answer()

    def warn(self, text):
        self.feedback.set("{#c0392b|%s}" % text)

    # ---------- navigation ----------
    def replay(self):
        self.score = self.total = 0
        self.start_level()

    def goto(self, lvl):
        self.level = lvl
        self.start_level()

    def start_level(self):
        self.pi = 0
        self.novelty.config(text=NOVELTY[self.level])
        self.start_exercise()

    def resolve(self, ex_id):
        if ex_id.endswith("/tirage"):
            cat = favored(RANDOM_CATS[self.level], self.cov.todo(), ex_id + "-", self.rng)
            return "%s-%s" % (ex_id, cat)
        return ex_id

    def start_exercise(self, ex_id=None, jump=None):
        ex_id = ex_id or self.resolve(PLAYLIST[self.level][self.pi])
        self.ex = build_exercise(ex_id, self.rng)
        self.si = 0
        if jump is not None:
            self.si = next(k for k, s in enumerate(self.ex.steps) if s.group == jump)
        self.group_ok = {}
        self.revealed = []
        self.update_score()
        self.run_step()

    def play_case(self, case_id):
        """Coverage panel: replay exactly this case (a fresh draw of its category if random)."""
        ex_id, grp = exercise_of_case(case_id)
        self.level = int(ex_id[1]) if ex_id[0] == "n" else 7
        base = ex_id.rsplit("-", 1)[0] if "/tirage-" in ex_id else ex_id
        pl = PLAYLIST[self.level]
        self.pi = pl.index(base) if base in pl else 0
        self.novelty.config(text=NOVELTY[self.level])
        self.start_exercise(ex_id, jump=grp)

    def next_step(self):
        if self.si + 1 < len(self.ex.steps):
            self.si += 1
            self.run_step()
            return
        self.pi += 1
        if self.pi < len(PLAYLIST[self.level]):
            self.start_exercise()
        else:
            self.level_done()

    def level_done(self):
        self.clear_controls()
        lines = ["🏁 **Niveau %d terminé — score %d / %d.**" % (self.level, self.score, self.total)]
        if self.level < LEVELS:
            self._button(self.controls, "Niveau suivant ▶", lambda: self.goto(self.level + 1),
                         color="#3a7d44").pack(side="left", padx=4)
        if self.level <= 5:
            self._button(self.controls, "Nouveau tirage", self.new_draw).pack(side="left", padx=4)
            lines.append("- « Nouveau tirage » : un autre système aléatoire de ce niveau")
        lines.append("- Double-clic dans la couverture pour rejouer un cas précis")
        self.ask(*lines)

    def new_draw(self):
        self.pi = len(PLAYLIST[self.level]) - 1
        self.start_exercise()

    def after_answer(self):
        self.clear_controls()
        last = self.si + 1 >= len(self.ex.steps)
        txt = "Suite ▶"
        if last:
            txt = "Exercice suivant ▶" if self.pi + 1 < len(PLAYLIST[self.level]) else "Fin du niveau ▶"
        self._button(self.controls, txt, self.next_step, color="#3a7d44").pack(side="left", padx=4)

    # ---------- steps ----------
    def step(self):
        return self.ex.steps[self.si]

    def header(self):
        n = len(self.ex.steps)
        return "**%s** — étape %d/%d" % (self.ex.title, self.si + 1, n)

    def run_step(self):
        st = self.step()
        self.answered = False
        self.clear_controls()
        self.feedback.set("")
        self.geom = None
        if st.kind == "grid":
            self.ask(self.header(), colorize(grid_prompt(self.ex, st)))
            self.start_grid(st)
            return
        if st.kind == "lax" and st.group == "laxites":
            self.draw_chart(self.lax_rows(st.data["sim"]), 0, st.data["sim"].t_end,
                            granularity(self.ex.tasks), lax=self.revealed)
        elif st.group in ("choix", "arguments"):
            self.draw_ds_chart()
        else:
            self.draw_cards()
        self.ask(self.header(), *[colorize(p) for p in st.prompt])
        if st.kind in ("num", "lax"):
            self.ask_entries(st)
        elif st.kind == "mcq":
            self.ask_mcq(st)
        elif st.kind == "multi":
            self.ask_multi(st)

    def ask_entries(self, st):
        tk = self.tk
        self.entries = []
        for lab, _, _ in st.data["entries"]:
            tk.Label(self.controls, text=lab, font=FONT_B, bg=BG, fg=ACCENT).pack(
                side="left", padx=(8, 2))
            e = tk.Entry(self.controls, font=FONT_BIG, width=6)
            e.pack(side="left", padx=2)
            e.bind("<Return>", lambda *_: self.check_entries())
            self.entries.append(e)
        self.entries[0].focus_set()
        self._button(self.controls, "Valider", self.check_entries).pack(side="left", padx=8)

    def check_entries(self):
        if self.answered:
            return
        st = self.step()
        vals = [parse_num(e.get()) for e in self.entries]
        if any(v is None for v in vals):
            self.warn("Entre des nombres (virgule ou point, fraction acceptée : 23/24).")
            return
        oks = [abs(v - frac(ans)) <= tol for v, (_, ans, tol) in zip(vals, st.data["entries"])]
        ok = all(oks)
        sol = ", ".join("%s %s" % (lab.rstrip(" ="), fmt(ans)) if not lab.endswith("=")
                        else "%s %s" % (lab, fmt(ans)) for lab, ans, _ in st.data["entries"])
        if st.kind == "lax":
            bullets = self.lax_bullets(st)
            self.revealed.append((st.data["dec"].t, list(st.data["dec"].ready)))
            if st.group == "laxites":
                last_lax = all(s.kind != "lax" for s in self.ex.steps[self.si + 1:])
                lax = self.full_lax(st.data["sim"]) if last_lax else self.revealed
                self.draw_chart(self.lax_rows(st.data["sim"]), 0, st.data["sim"].t_end,
                                granularity(self.ex.tasks), lax=lax)
        else:
            bullets = list(st.data.get("bullets", []))
        if "chart" in st.data:
            kind, sim = st.data["chart"]
            self.draw_chart(self.server_rows(sim, kind), 0, sim.t_end, F(1, 2), title=(
                "Correction : " + SERVER_TXT[kind]))
        self.mark(ok, "" if ok else sol, bullets)

    def lax_bullets(self, st):
        dec, sim = st.data["dec"], st.data["sim"]
        out = decision_lines(sim, dec)
        out.append("Le job en cours garde sa laxité ; celle des jobs en attente baisse de 1 par "
                   "unité de temps (§7.3.4)")
        return [x[2:] if x.startswith("- ") else x for x in out]

    def ask_mcq(self, st):
        tk = self.tk
        fr = tk.Frame(self.controls, bg=BG)
        fr.pack(side="left", fill="x", expand=True)
        for k, (key, txt) in enumerate(st.data["options"]):
            b = self._button(fr, txt, lambda key=key: self.answer_mcq(key), font=FONT_S,
                             wraplength=420, justify="left", anchor="w")
            b.grid(row=k // 2, column=k % 2, sticky="we", padx=3, pady=2)
        fr.columnconfigure(0, weight=1)
        fr.columnconfigure(1, weight=1)

    def answer_mcq(self, key):
        if self.answered:
            return
        st = self.step()
        good = st.data["good"]
        gtxt = dict(st.data["options"])[good]
        self.mark(key == good, "" if key == good else gtxt, st.data.get("bullets", []))

    def ask_multi(self, st):
        tk = self.tk
        fr = tk.Frame(self.controls, bg=BG)
        fr.pack(side="left", fill="x", expand=True)
        self.multi_vars = []
        for k, txt in enumerate(st.data["options"]):
            v = tk.BooleanVar(value=False)
            cb = tk.Checkbutton(fr, text="%s) %s" % ("abcdefghij"[k], txt), variable=v,
                                font=FONT_S, bg=BG, fg=FG, selectcolor="#3b4a6b", anchor="w",
                                justify="left", wraplength=420, activebackground=BG,
                                activeforeground=FG)
            cb.grid(row=k // 2, column=k % 2, sticky="w", padx=3)
            self.multi_vars.append(v)
        self._button(self.controls, "Valider", self.check_multi).pack(side="left", padx=8)

    def check_multi(self):
        if self.answered:
            return
        st = self.step()
        got = {k for k, v in enumerate(self.multi_vars) if v.get()}
        good = st.data["good"]
        ok = got == good
        sol = "cocher " + ", ".join("abcdefghij"[k] for k in sorted(good))
        bad = sorted(got ^ good)
        bl = list(st.data.get("bullets", []))
        if bad and not ok:
            bl.insert(0, "Erreurs sur : " + ", ".join("abcdefghij"[k] for k in bad))
        self.mark(ok, "" if ok else sol, bl)

    # ---------- grid ----------
    def rows_for(self, st):
        d = st.data
        rows = []
        for t in self.ex.tasks:
            rows.append(Row(t.i, t.name, self.sub_text(t), d["sim"]))
        if d.get("server"):
            _, (Ts, Cs), _, _ = SERVER_SYSTEMS[self.ex.server]
            sub = "fond" if d["server"] == "background" else "(%s ; %s)" % (fmt(Ts), fmt(Cs))
            rows.append(Row("S", "τS", sub, d["sim"]))
        return rows

    def sub_text(self, t):
        bits = []
        if self.ex.show_phi and t.phi:
            bits.append("Φ=%s" % fmt(t.phi))
        bits += ["T=%s" % fmt(t.T), "C=%s" % fmt(t.C)]
        if self.ex.show_D and t.D != t.T:
            bits.append("D=%s" % fmt(t.D))
        return " ".join(bits)

    def lax_rows(self, sim):
        return [Row(t.i, t.name, self.sub_text(t), sim) for t in self.ex.tasks]

    def server_rows(self, sim, kind):
        _, (Ts, Cs), _, _ = SERVER_SYSTEMS[self.ex.server]
        sub = "fond" if kind == "background" else "(%s ; %s)" % (fmt(Ts), fmt(Cs))
        return [Row(t.i, t.name, self.sub_text(t), sim) for t in self.ex.tasks] + [
            Row("S", "τS", sub, sim)]

    def full_lax(self, sim):
        out = [(t, lst) for t, lst in sorted(sim.lax.items()) if lst]
        seen = {t for t, _ in out}
        out += [(t, l) for t, l in self.revealed if t not in seen]
        return out

    def start_grid(self, st):
        d = st.data
        self.student = [None] * n_cells(d["t0"], d["t1"], d["g"])
        self.grid_rows = self.rows_for(st)
        self.draw_chart(self.grid_rows, d["t0"], d["t1"], d["g"], student=self.student,
                        input_mode=True)
        self._button(self.controls, "Valider le chronogramme", self.check_grid,
                     color="#3a7d44").pack(side="left", padx=4)
        self._button(self.controls, "Effacer", self.clear_grid).pack(side="left", padx=4)
        self.tk.Label(self.controls, text="clic = tâche / case vide ; glisser = peindre",
                      font=FONT_S, bg=BG, fg=FG).pack(side="left", padx=8)

    def clear_grid(self):
        if self.answered:
            return
        self.student = [None] * len(self.student)
        self.redraw_input()

    def redraw_input(self):
        d = self.step().data
        self.draw_chart(self.grid_rows, d["t0"], d["t1"], d["g"], student=self.student,
                        input_mode=True)

    def cell_at(self, x, y):
        if not self.geom or not self.geom.get("input"):
            return None
        g = self.geom
        if not (g["x0"] <= x < g["x1"]):
            return None
        for r, (top, bot) in enumerate(g["strips"]):
            if top - 6 <= y <= bot + 6:
                k = int((x - g["x0"]) / g["cw"])
                if 0 <= k < len(self.student):
                    return r, k
        return None

    def on_press(self, ev):
        hit = self.cell_at(ev.x, ev.y)
        if hit is None or self.answered:
            self.paint = None
            return
        r, k = hit
        key = self.grid_rows[r].key
        self.paint = (r, None if self.student[k] == key else key)
        self.student[k] = self.paint[1]
        self.redraw_input()

    def on_drag(self, ev):
        if getattr(self, "paint", None) is None or self.answered:
            return
        hit = self.cell_at(ev.x, ev.y)
        if hit is None:
            return
        r, k = hit
        val = self.paint[1]
        if r != self.paint[0]:
            return
        if val is None and self.student[k] != self.grid_rows[r].key:
            return
        if self.student[k] != val:
            self.student[k] = val
            self.redraw_input()

    def set_cell(self, k, key):
        """Used by --smoke: same effect as a click."""
        self.student[k] = key

    def check_grid(self):
        if self.answered:
            return
        st = self.step()
        d = st.data
        sim = d["sim"]
        answer = grid_answer(sim, d["t0"], d["t1"], d["g"])
        wrong = [k for k, (a, s) in enumerate(zip(answer, self.student)) if a != s]
        self.draw_chart(self.grid_rows, d["t0"], d["t1"], d["g"], student=list(self.student),
                        answer=answer, title="Correction %s" % (
                            d["algo"] if not d.get("server") else SERVER_TXT[d["server"]]))
        bullets = []
        if wrong:
            k = wrong[0]
            t = d["t0"] + k * d["g"]
            dec = sim.decision_at(t)
            bullets += [x[2:] for x in decision_lines(sim, dec, cell_t=t,
                                                      student_key=self.student[k])]
        bullets += self.outcome_bullets(st)
        ans = "%d case%s fausse%s sur %d (encadrées en rouge)" % (
            len(wrong), "s" if len(wrong) > 1 else "", "s" if len(wrong) > 1 else "", len(answer))
        self.mark(not wrong, "" if not wrong else ans, bullets[:6])

    def outcome_bullets(self, st):
        d = st.data
        sim = d["sim"]
        out = []
        if d.get("server"):
            fins = ", ".join("%s finit à %s" % (n, fmt(t)) for n, t in sorted(sim.ap_finish.items()))
            out.append(fins + " (§7.5.2)")
            return out
        miss = [j for j in sim.misses if j.d <= d["t1"]]
        if miss:
            j = miss[0]
            done = j.C - j.rem if j.finish is None else None
            got = sum(min(s.e, j.d) - s.s for s in sim.segs if s.job is j and s.s < j.d)
            out.append("%s manque son échéance à t=%s (%s sur %s reçus) : croix rouge" % (
                job_name(j, [j]) if False else j.label, fmt(j.d), fmt(got), fmt(j.C)))
        elif sim.ok():
            out.append("Aucune échéance manquée : %s ordonnance ce système" % d["algo"])
        else:
            out.append("Aucune échéance manquée sur la grille (mais un échec plus loin)")
        if d["algo"] == "EDF" and edf_trap(sim, self.ex.tasks):
            out.append("Sous EDF, la courte période n'est pas toujours prioritaire (§7.3.3)")
        out.append(ALGO_RULE[d["algo"]])
        return out

    # ---------- drawing ----------
    def draw_cards(self):
        c = self.canvas
        c.delete("all")
        ex = self.ex
        cols = ["Tâche"] + (["Φ"] if ex.show_phi else []) + ["T", "C"] + (["D"] if ex.show_D else [])
        xs = [150 + 110 * k for k in range(len(cols))]
        y = 22
        for x, h in zip(xs, cols):
            c.create_text(x, y, text=h, font=FONT_B, fill="#2c3e50")
        for t in ex.tasks:
            y += 34
            vals = [t.name] + ([fmt(t.phi)] if ex.show_phi else []) + [fmt(t.T), fmt(t.C)] + (
                [fmt(t.D)] if ex.show_D else [])
            c.create_rectangle(xs[0] - 34, y - 13, xs[0] + 34, y + 13, fill=color_of(t.i),
                               outline="")
            for k, (x, v) in enumerate(zip(xs, vals)):
                c.create_text(x, y, text=v, font=FONT_B if k == 0 else FONT,
                              fill="white" if k == 0 and not _is_light(color_of(t.i)) else "#2c3e50")
        extra = card_lines(ex)[len(ex.tasks):]
        for line in extra:
            y += 28
            c.create_text(xs[0] - 34, y, text=line, font=FONT, anchor="w", fill="#2c3e50")
        c.config(height=y + 24)

    def draw_ds_chart(self):
        ts = self.ex.tasks
        rm, lst = simulate(ts, "RM", 12), simulate(ts, "LST", 12)
        rows = []
        for t in ts:
            rows.append(Row(t.i, "%s RM" % t.name, self.sub_text(t), rm))
            rows.append(Row(t.i, "%s LST" % t.name, "", lst))
        self.draw_chart(rows, 0, 12, F(1, 2), lax=self.full_lax(lst), lax_sim=lst,
                        title="DS 2020-2021 : RM et LST", row_h=44)

    def draw_chart(self, rows, t0, t1, g, student=None, answer=None, input_mode=False, lax=None,
                   title=None, row_h=None, lax_sim=None):
        """Rows of a chronogram. input_mode: empty cells to click; otherwise the simulated
        segments; with student+answer: the correction (wrong cells framed in red)."""
        c = self.canvas
        c.delete("all")
        t0, t1, g = frac(t0), frac(t1), frac(g)
        RH = row_h or self.RH
        top = 22 if title else 8
        x0, x1 = self.X0, self.X1
        ncell = n_cells(t0, t1, g)
        cw = (x1 - x0) / ncell
        span = float(t1 - t0)

        def X(t):
            return x0 + float(frac(t) - t0) / span * (x1 - x0)
        if title:
            c.create_text(x0, 10, text=title, font=FONT_SB, anchor="w", fill="#2c3e50")
        strips = []
        wrong = set()
        if student is not None and answer is not None:
            wrong = {k for k, (a, s) in enumerate(zip(answer, student)) if a != s}
        for r, row in enumerate(rows):
            ytop = top + r * RH + 18
            ybot = ytop + 24
            strips.append((ytop, ybot))
            col = color_of(row.key)
            c.create_text(8, ytop + 2, text=row.title, font=FONT_B, anchor="w", fill=col if not
                          _is_light(col) else "#b8860b")
            if row.sub:
                c.create_text(8, ytop + 13, text=row.sub, font=FONT_XS, anchor="nw", fill="#444",
                              width=x0 - 14)
            c.create_line(x0, ybot, x1 + 4, ybot, fill="#2c3e50")
            sim = row.sim
            # cells
            if ncell <= 60:
                for k in range(ncell):
                    xa = x0 + k * cw
                    c.create_rectangle(xa, ytop, xa + cw, ybot, outline="#e3e3e3")
            if input_mode:
                for k, v in enumerate(student or []):
                    if v == row.key:
                        xa = x0 + k * cw
                        c.create_rectangle(xa + 1, ytop + 1, xa + cw - 1, ybot - 1, fill=col,
                                           outline="#555")
            elif sim is not None:
                for s in sim.segs:
                    if s.key != row.key or s.e <= t0 or s.s >= t1:
                        continue
                    c.create_rectangle(X(max(s.s, t0)), ytop + 2, X(min(s.e, t1)), ybot - 1,
                                       fill=col, outline="#333")
                    if s.key == "S" and s.tag and X(min(s.e, t1)) - X(max(s.s, t0)) > 18:
                        c.create_text((X(max(s.s, t0)) + X(min(s.e, t1))) / 2, ytop + 13,
                                      text=s.tag, font=FONT_XSB, fill="white")
                if student is not None:
                    for k, v in enumerate(student):
                        if v == row.key:
                            xa = x0 + k * cw
                            c.create_rectangle(xa + 1, ybot + 2, xa + cw - 1, ybot + 7, fill=col,
                                               outline="")
            if student is not None and answer is not None:
                for k in wrong:
                    if answer[k] == row.key or student[k] == row.key:
                        xa = x0 + k * cw
                        c.create_rectangle(xa, ytop - 1, xa + cw, ybot + 8, outline=MISS_COLOR,
                                           width=2)
            if sim is None:
                continue
            # activations, deadlines D != T, misses
            if row.key == "S":
                if sim.server is not None and sim.server.kind != "background":
                    for w in sim.wakes:
                        if t0 <= w <= t1:
                            c.create_line(X(w), ybot, X(w), ytop - 12, arrow="last", width=2)
                for a in sim.aperiodics:
                    if t0 <= a.arrival <= t1:
                        c.create_line(X(a.arrival), ybot, X(a.arrival), ytop - 12, arrow="last",
                                      width=2, fill="#1f5fbf")
                        c.create_text(X(a.arrival) + 3, ytop - 12, text=a.name, anchor="w",
                                      font=FONT_XSB, fill="#1f5fbf")
                continue
            tk_ = next(t for t in sim.tasks if t.i == row.key)
            r = tk_.phi
            while r <= t1:
                if r >= t0:
                    c.create_line(X(r), ybot, X(r), ytop - 12, arrow="last", width=2)
                if tk_.D != tk_.T and t0 <= r + tk_.D <= t1:
                    c.create_line(X(r + tk_.D), ytop - 12, X(r + tk_.D), ytop, arrow="last",
                                  width=2, fill=MISS_COLOR)
                r += tk_.T
            for j in sim.jobs:
                if j.key != row.key:
                    continue
                if j.missed and not input_mode and t0 <= j.d <= t1:
                    xm, ym = X(j.d), (ytop + ybot) / 2
                    c.create_line(xm - 7, ym - 7, xm + 7, ym + 7, width=3, fill=MISS_COLOR)
                    c.create_line(xm - 7, ym + 7, xm + 7, ym - 7, width=3, fill=MISS_COLOR)
            if lax and (lax_sim is None or row.sim is lax_sim):
                for t, lst in lax:
                    for j, L in lst:
                        if j.key == row.key and t0 <= t < t1:
                            c.create_text(X(t) + 2, ytop - 4, text=fmt(L), anchor="sw",
                                          font=FONT_XSB, fill=LAX_COLOR)
        # axis
        ya = top + len(rows) * RH + 14
        c.create_line(x0, ya, x1 + 8, ya, arrow="last")
        c.create_text(x1 + 10, ya - 8, text="t", font=FONT_S)
        step = g
        for cand in (g, F(1, 2), F(1), F(2), F(5, 2), F(5), F(10), F(25, 2), F(25), F(50)):
            if cand >= g and ((cand / g).denominator == 1) and (t1 - t0) / cand <= 26:
                step = cand
                break
        t = t0
        while t <= t1:
            c.create_line(X(t), ya - 3, X(t), ya + 3)
            c.create_text(X(t), ya + 11, text=fmt(t), font=FONT_XS)
            t += step
        if student is not None and answer is not None and wrong:
            k = min(wrong)
            xa = x0 + k * cw
            c.create_polygon(xa, ya - 2, xa + cw, ya - 2, xa + cw / 2, ya - 10, fill=MISS_COLOR)
        c.config(height=ya + 22)
        self.geom = {"x0": x0, "x1": x1, "cw": cw, "strips": strips, "input": input_mode}

    # ---------- smoke helpers ----------
    def auto_answer(self, correct=True):
        st = self.step()
        if st.kind in ("num", "lax"):
            for e, (_, ans, _) in zip(self.entries, st.data["entries"]):
                e.delete(0, "end")
                e.insert(0, fmt(ans if correct else frac(ans) + 1))
            self.check_entries()
        elif st.kind == "mcq":
            good = st.data["good"]
            other = [k for k, _ in st.data["options"] if k != good][0]
            self.answer_mcq(good if correct else other)
        elif st.kind == "multi":
            for k, v in enumerate(self.multi_vars):
                v.set((k in st.data["good"]) == correct or (not correct and k > 0))
            self.check_multi()
        elif st.kind == "grid":
            d = st.data
            ans = grid_answer(d["sim"], d["t0"], d["t1"], d["g"])
            for k, v in enumerate(ans):
                self.set_cell(k, v)
            if not correct:
                k = len(ans) // 2
                keys = [r.key for r in self.grid_rows]
                self.set_cell(k, keys[(keys.index(ans[k]) + 1) % len(keys)] if ans[k] in keys
                              else keys[0])
            self.check_grid()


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


def canvas_text(app):
    return " ".join(app.canvas.itemcget(i, "text") for i in app.canvas.find_all()
                    if app.canvas.type(i) == "text")


def smoke(root, app, shot=None):
    import tempfile
    from pathlib import Path
    errors = []
    root.report_callback_exception = lambda exc, val, tb: errors.append(repr(val))
    app.cov.path = Path(tempfile.mkdtemp()) / "cov.json"   # never touch the player's progress
    app.cov.status = {}
    sizes = []
    shots = {}

    def measure():
        root.update()
        sizes.append((root.winfo_reqwidth(), root.winfo_reqheight()))

    def check_hidden():
        st = app.step()
        if st.kind != "grid" and st.group in ("tests", "laxites-t0", "priorite"):
            txt = canvas_text(app) + " " + app.prompt.get("1.0", "end")
            assert not SPOILER_RE.search(txt), (app.ex.id, txt)
            if st.group == "tests":
                assert "t" not in canvas_text(app).split(), "grid shown before H"

    def play_level(level, wrong_first=True, shot_at=None):
        app.goto(level)
        n_ex = len(PLAYLIST[level])
        done_ex = 0
        while True:
            check_hidden()
            st = app.step()
            wrong = wrong_first and app.si == 0 or (st.kind == "grid" and app.si % 2 == 1)
            app.auto_answer(correct=not wrong)
            measure()
            if shot_at and shot_at(app, st) and shot_at not in shots:
                shots[shot_at] = True
                if shot:
                    screenshot(root, shot.replace(".png", "_n%d_%s.png" % (level, st.group)))
            last_step = app.si + 1 >= len(app.ex.steps)
            app.next_step()
            if last_step:
                done_ex += 1
                if done_ex >= n_ex:
                    break
        assert app.prompt.get("1.0", "end").startswith("🏁"), app.prompt.get("1.0", "end")

    root.update()
    shot_rules = {
        2: lambda a, s: s.kind == "grid",
        3: lambda a, s: s.kind == "grid" and s.data["algo"] == "EDF",
        4: lambda a, s: s.kind == "grid" and s.data["algo"] == "DM",
        5: lambda a, s: s.kind == "lax" and s.group == "laxites" and all(
            x.kind != "lax" for x in a.ex.steps[a.si + 1:]),
        6: lambda a, s: s.kind == "grid" and s.data.get("server") == "deferrable",
        7: lambda a, s: s.group == "arguments",
    }
    for level in range(1, LEVELS + 1):
        play_level(level, shot_at=shot_rules.get(level))
    # the EDF trap of fig. 7.4 answered wrongly (tau1 at t=4), and the cards of a test step
    app.goto(3)
    while not (app.step().kind == "grid" and app.step().data["algo"] == "EDF"):
        app.auto_answer(True)
        app.next_step()
    d = app.step().data
    for k, v in enumerate(grid_answer(d["sim"], d["t0"], d["t1"], d["g"])):
        app.set_cell(k, v)
    app.set_cell(40, 1)
    app.check_grid()
    assert "t=4" in app.feedback.get("1.0", "end"), app.feedback.get("1.0", "end")
    measure()
    if shot:
        screenshot(root, shot.replace(".png", "_n3_piege_EDF.png"))
    app.goto(4)
    measure()
    if shot:
        screenshot(root, shot.replace(".png", "_n4_tests.png"))
    # a grid in the middle of input, as it looks before answering
    app.goto(7)
    while app.step().kind != "grid":
        app.auto_answer(True)
        app.next_step()
    for k in range(0, 9):
        app.set_cell(k, (1, 2, 2, 2, 2, 3, 1, 3, None)[k])
    app.redraw_input()
    measure()
    if shot:
        screenshot(root, shot.replace(".png", "_n7_saisie.png"))
    # coverage panel: double-click on every case, then answer the replayed group
    app.cov._toggle()
    root.update()
    for row, cid in enumerate(list(app.cov._row_ids)):
        if cid is None:
            continue
        app.cov.listbox.selection_clear(0, "end")
        app.cov.listbox.selection_set(row)
        app.cov._clicked()
        grp = cid.rsplit("/", 1)[1]
        assert app.ex.id == cid.rsplit("/", 1)[0] and app.step().group == grp, (cid, app.ex.id)
        check_hidden()
        while True:
            app.auto_answer(True)
            if app.si + 1 >= len(app.ex.steps) or app.ex.steps[app.si + 1].group != grp:
                break
            app.next_step()
        assert app.cov.status.get(cid) == "ok", (cid, app.cov.status.get(cid))
    measure()
    if shot:
        screenshot(root, shot.replace(".png", "_couverture.png"))
    assert not app.cov.todo(), app.cov.todo()
    app.cov.reset()
    app.cov._pick_random_todo()
    app.cov._toggle()
    root.update()
    w = max(s[0] for s in sizes)
    h = max(s[1] for s in sizes)
    assert w <= 1280, w
    assert h <= 800, h
    print("chrono_ordo.py smoke: %s, max width %d px, max height %d px" % (
        "OK" if not errors else "ERRORS %s" % errors, w, h))
    root.destroy()
    return not errors


def main():
    ap = argparse.ArgumentParser(description="Construis le chronogramme (SysTRe chap. 7)")
    ap.add_argument("--selftest", action="store_true", help="test the logic without a window")
    ap.add_argument("--smoke", action="store_true", help="drive the window briefly then quit")
    ap.add_argument("--shot", help="with --smoke: save screenshots to this file name (+ suffixes)")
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
