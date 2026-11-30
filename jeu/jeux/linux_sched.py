#!/usr/bin/env python3
"""Linux scheduling game ("Qui tourne ?").

Course sections 6.1 and 6.3:
  - classes: SCHED_FIFO / SCHED_RR (static priority 1..99, 99 = highest)
    > SCHED_OTHER (priority 0, fair sharing with nice -20..+19) > SCHED_IDLE;
  - SCHED_FIFO: a thread preempted by a higher priority one STAYS AT THE HEAD
    of its level's queue; a thread that blocks then becomes ready again goes to
    the TAIL; sched_setscheduler / sched_setparam put it back at the HEAD;
  - SCHED_RR: same, plus at most one quantum, then tail of its level;
  - sched_rt_runtime_us = 950000: RT threads get at most 950 ms per second;
  - table 6.2 (Blaess): 1000 µs timer interval, [min, max] per configuration.

Run:  python3 linux_sched.py             (game)
      python3 linux_sched.py --selftest  (logic tests, no window)
      python3 linux_sched.py --smoke     (open the window briefly then quit)
"""
import argparse
import random
import re
import sys
from dataclasses import dataclass

# ======================================================================
# Logic
# ======================================================================

SHARE = "partage"   # answer token: several SCHED_OTHER threads share the CPU fairly
EQUAL = "égal"      # answer token: all ready SCHED_OTHER threads get the same CPU share
NICES = (-20, -10, -5, 0, 5, 10, 19)


@dataclass
class Thread:
    name: str
    policy: str      # 'FIFO', 'RR', 'OTHER', 'IDLE'
    prio: int = 0    # 1..99 for FIFO/RR, 0 otherwise
    nice: int = 0

    def level(self):
        if self.policy in ("FIFO", "RR"):
            return ("RT", self.prio)
        return (self.policy,)

    def label(self):
        if self.policy in ("FIFO", "RR"):
            return "SCHED_%s %d" % (self.policy, self.prio)
        if self.policy == "OTHER":
            return "OTHER, nice %+d" % self.nice
        return "SCHED_IDLE"


def level_name(level):
    if level[0] == "RT":
        return "temps réel prio %d" % level[1]
    return {"OTHER": "SCHED_OTHER", "IDLE": "SCHED_IDLE"}[level[0]]


def level_rank(level):
    """Bigger = more urgent. RT levels above OTHER above IDLE."""
    if level[0] == "RT":
        return 100 + level[1]
    return {"OTHER": 1, "IDLE": 0}[level[0]]


class LinuxSched:
    def __init__(self, threads, blocked=()):
        self.th = {t.name: t for t in threads}
        self.queues = {}            # level -> list of names (head first)
        self.blocked = []
        for t in threads:
            if t.name in blocked:
                self.blocked.append(t.name)
            else:
                self.queues.setdefault(t.level(), []).append(t.name)

    def copy(self):
        c = LinuxSched([])
        c.th = {n: Thread(t.name, t.policy, t.prio, t.nice) for n, t in self.th.items()}
        c.queues = {k: list(v) for k, v in self.queues.items()}
        c.blocked = list(self.blocked)
        return c

    def levels(self):
        """All levels that exist (even empty), most urgent first."""
        lv = set(self.queues) | {t.level() for t in self.th.values()}
        return sorted(lv, key=level_rank, reverse=True)

    def queue(self, level):
        return self.queues.get(level, [])

    def running(self):
        """Name of the running thread, SHARE, or None."""
        for lv in self.levels():
            q = self.queue(lv)
            if not q:
                continue
            if lv[0] == "OTHER" and len(q) > 1:
                return SHARE
            return q[0]
        return None

    def _remove(self, name):
        for q in self.queues.values():
            if name in q:
                q.remove(name)

    def is_ready(self, name):
        return name not in self.blocked

    # ---- events ----
    def block(self, name):
        self._remove(name)
        self.blocked.append(name)

    def wake(self, name):
        self.blocked.remove(name)
        self.queues.setdefault(self.th[name].level(), []).append(name)   # TAIL

    def quantum_expired(self, name):
        """RR: end of quantum -> tail of its level. FIFO: no time slicing."""
        t = self.th[name]
        if t.policy == "RR":
            q = self.queues[t.level()]
            q.remove(name)
            q.append(name)

    def sched_yield(self, name):
        q = self.queues[self.th[name].level()]
        q.remove(name)
        q.append(name)

    def setscheduler(self, name, policy, prio):
        """sched_setscheduler / sched_setparam: back at the HEAD of its (new) level."""
        ready = self.is_ready(name)
        if ready:
            self._remove(name)
        t = self.th[name]
        t.policy, t.prio = policy, prio
        if ready:
            self.queues.setdefault(t.level(), []).insert(0, name)

    def ready_rt(self):
        return [n for n, t in self.th.items() if t.policy in ("FIFO", "RR") and self.is_ready(n)]

    def ready_of(self, policy):
        return [n for n, t in self.th.items() if t.policy == policy and self.is_ready(n)]


def favored_other(s):
    """Qualitative CFS/EEVDF model of nice among the ready SCHED_OTHER threads.

    Returns the set of names that get the largest CPU share (lowest nice), or {EQUAL}
    when every ready SCHED_OTHER thread has the same nice (equal shares).
    """
    ready = s.ready_of("OTHER")
    if not ready:
        return set()
    best = min(s.th[n].nice for n in ready)
    top = {n for n in ready if s.th[n].nice == best}
    if len(ready) > 1 and len(top) == len(ready):
        return {EQUAL}
    return top


def nice_explanation(s):
    ready = sorted(s.ready_of("OTHER"), key=lambda n: s.th[n].nice)
    fav = favored_other(s)
    parts = ", ".join("%s (nice %+d)" % (n, s.th[n].nice) for n in ready)
    if fav == {EQUAL}:
        msg = "Même nice pour %s : parts de CPU égales. " % parts
    else:
        msg = ("Parmi %s, le plus petit nice est le plus favorisé : %s reçoit la plus grande part "
               "de CPU, sans pour autant priver les autres (partage pondéré, pas de priorité "
               "stricte). " % (parts, " / ".join(sorted(fav))))
    msg += "Rappel : nice −20 = le plus favorable, +19 = le moins favorable."
    if s.ready_of("IDLE"):
        msg += (" %s (SCHED_IDLE) passe derrière, comme si son nice était au-delà de +19."
                % "/".join(s.ready_of("IDLE")))
    return msg


def explain_running(s):
    """Why s.running() is the running thread (targeted remarks)."""
    run = s.running()
    if run is None:
        return "Aucun thread prêt."
    if run == SHARE:
        return ("Aucun thread temps réel prêt : les SCHED_OTHER prêts se partagent le CPU "
                "(CFS/EEVDF, pondéré par nice). " + nice_explanation(s))
    t = s.th[run]
    if t.policy == "IDLE":
        return ("Rien d'autre n'est prêt : SCHED_IDLE ne tourne que lorsqu'aucun thread temps "
                "réel ni SCHED_OTHER n'est prêt.")
    if t.policy == "OTHER":
        msg = "%s est le seul SCHED_OTHER prêt et aucun thread temps réel n'est prêt." % run
        if s.ready_of("IDLE"):
            msg += " Le SCHED_IDLE passe toujours après, même face à un nice +19."
        return msg
    msg = "%s (%s) est en TÊTE du niveau temps réel le plus prioritaire non vide." % (
        run, t.label())
    lower = [n for n in s.ready_rt() if s.th[n].prio < t.prio]
    other_pol = [n for n in lower if s.th[n].policy != t.policy]
    if other_pol:
        n2 = max(other_pol, key=lambda n: s.th[n].prio)
        msg += (" Un %s prio %d passe devant un %s prio %d (%s) : la politique ne fixe PAS "
                "l'ordre entre niveaux, seule la priorité 1..99 compte." % (
                    t.policy, t.prio, s.th[n2].policy, s.th[n2].prio, n2))
    q = s.queue(t.level())
    if len({s.th[n].policy for n in q}) > 1:
        msg += (" FIFO et RR de même priorité partagent la MÊME file : seul un RR est soumis "
                "au quantum ; un FIFO en tête garde le CPU.")
    if s.ready_of("OTHER"):
        msg += (" Tout thread temps réel préempte tout SCHED_OTHER, quel que soit son nice "
                "(même −20).")
    return msg


@dataclass
class Event:
    kind: str     # block, wake, quantum, yield, setsched
    target: str
    policy: str = ""
    prio: int = 0

    def apply(self, s):
        if self.kind == "block":
            s.block(self.target)
        elif self.kind == "wake":
            s.wake(self.target)
        elif self.kind == "quantum":
            s.quantum_expired(self.target)
        elif self.kind == "yield":
            s.sched_yield(self.target)
        elif self.kind == "setsched":
            s.setscheduler(self.target, self.policy, self.prio)

    def text(self, s):
        t = self.target
        return {
            "block": "%s se bloque (attente d'un sémaphore / d'une E/S)." % t,
            "wake": "%s est réveillé (son E/S est terminée)." % t,
            "quantum": "Fin du quantum de %s." % t,
            "yield": "%s appelle sched_yield()." % t,
            "setsched": "sched_setscheduler(%s, SCHED_%s, %d)." % (t, self.policy, self.prio),
        }[self.kind]

    def explain(self, before, after):
        t = self.target
        lv = after.th[t].level()
        r0 = before.running()
        r1 = after.running()
        q = after.queue(lv)
        if self.kind == "block":
            msg = "%s quitte sa file (bloqué). Le plus prioritaire des prêts prend le CPU." % t
            if r1 == SHARE:
                msg += (" Plus AUCUN thread temps réel prêt : les SCHED_OTHER se partagent le "
                        "CPU, pondérés par leur nice.")
            elif r1 and after.th[r1].policy == "IDLE":
                msg += " Plus rien d'autre de prêt : le SCHED_IDLE tourne enfin."
            return msg
        if self.kind == "wake":
            msg = ("Un thread qui redevient prêt est placé en FIN de file de son niveau (%s). " %
                   level_name(lv))
            if r0 and r0 != SHARE and level_rank(lv) > level_rank(before.th[r0].level()):
                msg += ("%s, plus prioritaire, préempte %s" % (t, r0))
                if before.th[r0].policy in ("FIFO", "RR"):
                    msg += ", qui RESTE EN TÊTE de la file de son niveau."
                else:
                    msg += " : un thread temps réel préempte tout SCHED_OTHER, quel que soit son nice."
            elif r0 == SHARE and lv[0] == "RT":
                msg += ("%s, temps réel, préempte TOUS les SCHED_OTHER, quel que soit leur nice "
                        "(même −20)." % t)
            elif r0 and r0 != SHARE and lv == before.th[r0].level():
                msg += ("Même priorité que %s : pas de préemption, %s attend derrière lui "
                        "(peu importe FIFO ou RR)." % (r0, t))
            return msg
        if self.kind == "quantum":
            if before.th[t].policy == "RR":
                if len(q) == 1:
                    return ("SCHED_RR : %s est seul à son niveau ; il repasse en fin de sa file "
                            "(vide) et repart pour un nouveau quantum." % t)
                msg = ("SCHED_RR : au bout d'un quantum, %s passe en fin de file de son niveau "
                       "(tourniquet entre threads de MÊME priorité)." % t)
                if after.th[q[0]].policy == "FIFO":
                    msg += (" Il passe derrière %s, un FIFO de même priorité, qui prend le CPU et "
                            "le GARDE (pas de quantum pour un FIFO) jusqu'à se bloquer ou céder."
                            % q[0])
                return msg
            return ("%s est en SCHED_FIFO : pas de quantum, il garde le CPU (même si des RR "
                    "attendent à sa priorité)." % t)
        if self.kind == "yield":
            return ("sched_yield() : %s cède le CPU sans se bloquer et passe en fin de file de "
                    "son niveau, derrière les autres threads de même priorité quelle que soit "
                    "leur politique." % t)
        msg = ("Attention (piège du cours) : sched_setscheduler / sched_setparam REPLACE le "
               "thread EN TÊTE de la file de son niveau (%s)." % level_name(lv))
        if r1 == t and r0 != t:
            msg += " Il devient donc le thread élu."
        return msg


def _rt_levels(kind, rng):
    """List of RT levels (most urgent first), each a list of policies (head first)."""
    one_or_two = lambda pol: rng.choice([[pol], [pol, pol]])
    if kind == "fifo_above":
        return [one_or_two("FIFO"), ["RR", "RR"]]
    if kind == "rr_above":
        return [["RR", "RR"], one_or_two("FIFO")]
    if kind == "mixed":
        lvl = rng.choice([["FIFO", "RR"], ["RR", "FIFO"], ["RR", "FIFO", "RR"],
                          ["FIFO", "RR", "RR"]])
        other = rng.choice([[], ["FIFO"], ["RR"], ["RR", "RR"]])
        lv = [lvl, other] if rng.random() < 0.5 else [other, lvl]
        return [x for x in lv if x]
    if kind == "three":
        sizes = rng.choice([[1, 2, 1], [2, 1, 1], [1, 1, 2], [1, 2, 2], [2, 1, 2], [1, 1, 1]])
        return [[rng.choice(("FIFO", "RR")) for _ in range(k)] for k in sizes]
    return [[rng.choice(("FIFO", "RR"))]]           # "single": one lonely RT thread


RT_KINDS = ("fifo_above", "rr_above", "mixed", "three", "single")


def random_threads(rng=random):
    kind = rng.choice(RT_KINDS)
    levels = _rt_levels(kind, rng)
    prios = sorted(rng.sample(range(1, 100), len(levels)), reverse=True)
    n_rt = sum(len(x) for x in levels)
    n_other = rng.choice([1, 2, 2, 3])
    idle = rng.random() < 0.4
    names = ["T%d" % i for i in range(1, n_rt + n_other + idle + 1)]
    rng.shuffle(names)
    ths = []
    for pols, p in zip(levels, prios):
        for pol in pols:
            ths.append(Thread(names.pop(), pol, p))
    if n_other > 1 and rng.random() < 0.25:
        nices = [rng.choice(NICES)] * n_other              # equal shares
    else:
        nices = rng.sample(NICES, n_other)
    if kind == "single" and -20 not in nices:
        nices[0] = -20         # RT prio 1..99 still beats nice -20
    for nc in nices:
        ths.append(Thread(names.pop(), "OTHER", 0, nc))
    if idle:
        ths.append(Thread(names.pop(), "IDLE"))
    rt = [t.name for t in ths if t.policy in ("FIFO", "RR")]
    r = rng.random()
    if n_rt == 1:
        blocked = rt if r < 0.5 else []
    elif r < 0.25:
        blocked = rng.sample(rt, n_rt - 1)                  # one block away from "all RT blocked"
    elif r < 0.35:
        blocked = []
    else:
        blocked = rng.sample(rt, rng.randint(1, min(2, n_rt - 1)))
    return ths, blocked


def config_features(ths):
    """Pedagogical features of a thread set (used to check the generator)."""
    rt = [t for t in ths if t.policy in ("FIFO", "RR")]
    lv = {}
    for t in rt:
        lv.setdefault(t.prio, set()).add(t.policy)
    f = set()
    fifo = [t.prio for t in rt if t.policy == "FIFO"]
    rr = [t.prio for t in rt if t.policy == "RR"]
    if fifo and rr and max(rr) > min(fifo):
        f.add("rr_above_fifo")
    if fifo and rr and max(fifo) > min(rr):
        f.add("fifo_above_rr")
    if any(len(p) == 2 for p in lv.values()):
        f.add("mixed_level")
    counts = [sum(1 for t in rt if t.prio == p) for p in lv]
    if 1 in counts:
        f.add("single_thread_level")
    if len(lv) >= 3:
        f.add("three_levels")
    nices = [t.nice for t in ths if t.policy == "OTHER"]
    if len(set(nices)) >= 2:
        f.add("nice_varied")
    if len(nices) >= 2 and len(set(nices)) == 1:
        f.add("nice_equal")
    return f


def random_event(s, rng=random):
    """Pick an applicable, interesting event for state s."""
    run = s.running()
    cands = []
    if s.blocked:
        cands += [Event("wake", n) for n in s.blocked] * 2
    if run and run != SHARE and s.th[run].policy in ("FIFO", "RR"):
        t = s.th[run]
        cands += [Event("block", run)] * 2
        cands += [Event("quantum", run)] * (3 if t.policy == "RR" else 1)
        if len(s.queue(t.level())) > 1:
            cands.append(Event("yield", run))
    rt_prios = sorted({t.prio for t in s.th.values() if t.policy in ("FIFO", "RR")})
    for n, t in s.th.items():
        if t.policy not in ("FIFO", "RR") or not s.is_ready(n):
            continue
        q = s.queue(t.level())
        if len(q) > 1 and q[0] != n:
            cands.append(Event("setsched", n, t.policy, t.prio))
            cands.append(Event("setsched", n, "RR" if t.policy == "FIFO" else "FIFO", t.prio))
        others = [p for p in rt_prios if p != t.prio]
        if others and rng.random() < 0.3:
            cands.append(Event("setsched", n, t.policy, rng.choice(others)))
    if not cands:
        cands = [Event("wake", n) for n in s.blocked] or [Event("block", run)]
    return rng.choice(cands)


# ---------------- sched_rt_runtime_us ----------------

RT_RUNTIME_DEFAULT = 950000
RT_PERIOD = 1000000


def non_rt_time_us(runtime_us=RT_RUNTIME_DEFAULT, period_us=RT_PERIOD):
    """CPU time per period left to non real-time tasks if an RT task loops forever."""
    return period_us - runtime_us


def make_rt_questions(rng=random):
    x = rng.choice([900000, 800000, 990000, 700000])
    qs = [
        ("num", "Valeur par défaut de /proc/sys/kernel/sched_rt_runtime_us (en µs) ?",
         RT_RUNTIME_DEFAULT, "Par défaut 950000 µs sur une période de 1 s : les tâches "
         "SCHED_FIFO/RR ne consomment au plus que 950 ms par seconde."),
        ("num", "Une boucle infinie SCHED_FIFO 99 tourne sur un CPU (réglage par défaut). "
         "Combien de ms par seconde restent aux tâches SCHED_OTHER ?",
         non_rt_time_us() / 1000, "1 s − 950 ms = 50 ms : Linux réserve 5 % du temps aux "
         "tâches non temps réel."),
        ("num", "On règle sched_rt_runtime_us = %d (période 1 s). Quel POURCENTAGE du temps "
         "reste garanti aux tâches non temps réel ?" % x, non_rt_time_us(x) / 10000,
         "(1 000 000 − %d) / 1 000 000 = %g %%." % (x, non_rt_time_us(x) / 10000)),
        ("mcq", "Pourquoi ce garde-fou de 950 000 µs ?",
         ["Éviter qu'une boucle infinie à priorité 99 gèle la machine",
          "Accélérer les tâches temps réel", "Réduire la gigue des tâches SCHED_FIFO",
          "Laisser du temps à l'ISR du tick"],
         "C'est une protection contre une boucle infinie à priorité 99 qui gèlerait la "
         "machine…"),
        ("mcq", "Quel est le revers de ce garde-fou pour une application temps réel ?",
         ["C'est une source de gigue si on l'ignore",
          "Il désactive SCHED_RR", "Il interdit les priorités > 50",
          "Il force le passage en SCHED_OTHER"],
         "…mais c'est aussi une source de gigue si on l'ignore : la tâche RT peut être "
         "suspendue 50 ms à la fin de chaque seconde."),
    ]
    rng.shuffle(qs)
    return qs[:4]


# ---------------- table 6.2 (Blaess) ----------------

TABLE_62 = [
    ("Temps partagé, sans charge", 251, 1764, 999, 32),
    ("Temps partagé, avec charge", 346, 4234, 1001, 78),
    ("SCHED_FIFO 99, sans charge", 987, 1013, 999, 1),
    ("SCHED_FIFO 99, avec charge", 951, 1048, 1000, 5),
]


def worst_delay(k):
    """Worst lateness of configuration k of table 6.2 (max - nominal 1000 µs)."""
    return TABLE_62[k][2] - 1000


def make_histo_questions(rng=random):
    """Follow-up questions on table 6.2, same format as make_rt_questions."""
    names = [r[0] for r in TABLE_62]
    best = min(range(4), key=worst_delay)
    worst = max(range(4), key=worst_delay)

    def cfg_options(good):
        return [names[good]] + [n for i, n in enumerate(names) if i != good]
    k = rng.randrange(4)
    qs = [
        ("mcq", "Laquelle a le MEILLEUR pire cas (plus petit retard maximal) ?", cfg_options(best),
         "%s : max %d µs, soit +%d µs seulement. C'est le pire cas qu'on garantit, pas la "
         "moyenne." % (names[best], TABLE_62[best][2], worst_delay(best))),
        ("mcq", "Laquelle a le PIRE pire cas ?", cfg_options(worst),
         "%s : max %d µs, soit +%d µs de retard pour un timer de 1000 µs." % (
             names[worst], TABLE_62[worst][2], worst_delay(worst))),
        ("num", "« %s » : pire retard (max − 1000) en µs ?" % names[k], worst_delay(k),
         "max = %d µs, donc %d − 1000 = %d µs." % (TABLE_62[k][2], TABLE_62[k][2],
                                                  worst_delay(k))),
        ("mcq", "Pourquoi la moyenne ne suffit-elle pas à juger ces configurations ?",
         ["Elle vaut ≈ 1000 µs partout : seul le maximum (pire cas) distingue le temps réel",
          "Elle est faussée par le tick du noyau", "Elle n'est valable qu'en SCHED_OTHER",
          "Elle dépend de sched_rt_runtime_us"],
         "Les quatre moyennes valent 999 à 1001 µs. Pour du temps réel strict, seule la valeur "
         "maximale compte : une moyenne parfaite avec un pire cas de +3234 µs est inacceptable."),
        ("mcq", "Effet de la charge sur SCHED_FIFO 99 ?",
         ["Le pire retard passe de +13 à +48 µs : il reste borné et petit",
          "Le pire retard dépasse 3000 µs", "La moyenne passe à 1500 µs",
          "Aucun effet : min et max sont identiques"],
         "SCHED_FIFO 99 : [987, 1013] sans charge, [951, 1048] avec charge. En temps partagé, "
         "la charge fait exploser le max (1764 → 4234 µs)."),
    ]
    rng.shuffle(qs)
    return qs[:3]


# ======================================================================
# Self-test
# ======================================================================

def selftest():
    # FIFO: preempted thread stays at the head of its level
    A, B, H = Thread("A", "FIFO", 50), Thread("B", "FIFO", 50), Thread("H", "FIFO", 80)
    s = LinuxSched([A, B, H], blocked=["H"])
    assert s.running() == "A" and s.queue(("RT", 50)) == ["A", "B"]
    s.wake("H")
    assert s.running() == "H" and s.queue(("RT", 50)) == ["A", "B"]
    s.block("H")
    assert s.running() == "A"
    # block then wake -> tail
    s.block("A")
    assert s.running() == "B"
    s.wake("A")
    assert s.queue(("RT", 50)) == ["B", "A"] and s.running() == "B"
    # sched_setscheduler puts it back at the head
    s.setscheduler("A", "FIFO", 50)
    assert s.queue(("RT", 50)) == ["A", "B"] and s.running() == "A"
    # change of priority: head of the new level
    s.setscheduler("B", "FIFO", 90)
    assert s.running() == "B" and s.queue(("RT", 90)) == ["B"]
    # RR quantum -> tail ; FIFO quantum -> nothing
    r = LinuxSched([Thread("R1", "RR", 30), Thread("R2", "RR", 30)])
    r.quantum_expired("R1")
    assert r.queue(("RT", 30)) == ["R2", "R1"] and r.running() == "R2"
    f = LinuxSched([Thread("F1", "FIFO", 30), Thread("F2", "FIFO", 30)])
    f.quantum_expired("F1")
    assert f.running() == "F1"
    f.sched_yield("F1")
    assert f.running() == "F2"
    # classes: RT > OTHER > IDLE ; several OTHER share the CPU
    c = LinuxSched([Thread("O1", "OTHER"), Thread("O2", "OTHER", nice=10),
                    Thread("I", "IDLE"), Thread("R", "RR", 1)], blocked=["R"])
    assert c.running() == SHARE
    c.wake("R")
    assert c.running() == "R"
    c.block("R"), c.block("O1"), c.block("O2")
    assert c.running() == "I"
    # ---- FIFO and RR at the SAME priority share one queue ----
    m = LinuxSched([Thread("R", "RR", 50), Thread("F", "FIFO", 50)])
    assert m.running() == "R" and m.queue(("RT", 50)) == ["R", "F"]
    e = Event("quantum", "R")
    before = m.copy()
    e.apply(m)
    assert m.queue(("RT", 50)) == ["F", "R"] and m.running() == "F"      # FIFO now runs
    assert "derrière F" in e.explain(before, m)
    m.quantum_expired("F")                                              # FIFO keeps the CPU
    assert m.running() == "F" and m.queue(("RT", 50)) == ["F", "R"]
    m.sched_yield("F")                                                  # yield: behind the RR
    assert m.running() == "R"
    # a FIFO of the same priority waking up does NOT preempt the RR
    m2 = LinuxSched([Thread("R", "RR", 50), Thread("F", "FIFO", 50)], blocked=["F"])
    e = Event("wake", "F")
    before = m2.copy()
    e.apply(m2)
    assert m2.running() == "R" and "pas de préemption" in e.explain(before, m2)
    # ---- RR prio 60 above FIFO prio 40: priority decides, not the policy ----
    x = LinuxSched([Thread("F", "FIFO", 40), Thread("R", "RR", 60)], blocked=["R"])
    assert x.running() == "F"
    e = Event("wake", "R")
    before = x.copy()
    e.apply(x)
    assert x.running() == "R" and x.queue(("RT", 40)) == ["F"]
    assert "RESTE EN TÊTE" in e.explain(before, x)
    assert "seule la priorité" in explain_running(x)
    x.quantum_expired("R")                        # alone at its level: keeps the CPU
    assert x.running() == "R"
    # sched_setscheduler: policy change at same prio -> head of the level
    y = LinuxSched([Thread("A", "RR", 30), Thread("B", "FIFO", 30)])
    y.setscheduler("B", "RR", 30)
    assert y.queue(("RT", 30)) == ["B", "A"] and y.running() == "B"
    # ---- all RT blocked -> SCHED_OTHER share, weighted by nice ----
    o = LinuxSched([Thread("R", "FIFO", 10), Thread("O1", "OTHER", nice=-20),
                    Thread("O2", "OTHER", nice=19), Thread("I", "IDLE")])
    assert o.running() == "R" and "même −20" in explain_running(o)
    e = Event("block", "R")
    before = o.copy()
    e.apply(o)
    assert o.running() == SHARE and "AUCUN thread temps réel" in e.explain(before, o)
    assert favored_other(o) == {"O1"} and "SCHED_IDLE" in nice_explanation(o)
    o.th["O2"].nice = -20
    assert favored_other(o) == {EQUAL}
    o.block("O1")
    assert o.running() == "O2" and favored_other(o) == {"O2"}
    e = Event("wake", "R")
    before = o.copy()
    e.apply(o)
    assert o.running() == "R" and "quel que soit son nice" in e.explain(before, o)
    # ---- generators: every new kind of configuration shows up in 1000 draws ----
    rng = random.Random(1)
    seen = set()
    shares = nices_q = rr_quantum_to_fifo = rr_over_fifo_run = 0
    for _ in range(1000):
        ths, bl = random_threads(rng)
        seen |= config_features(ths)
        s = LinuxSched(ths, bl)
        for _ in range(EVENTS_PER_ROUND):
            e = random_event(s, rng)
            before = s.copy()
            e.apply(s)
            assert e.explain(before, s) and explain_running(s)
            names = sum(s.queues.values(), []) + s.blocked
            assert sorted(names) == sorted(s.th), names
            assert s.running() is not None
            if s.running() == SHARE:
                shares += 1
                fav = favored_other(s)
                assert fav and (fav == {EQUAL} or fav <= set(s.ready_of("OTHER")))
                nices_q += fav != {EQUAL}
            r = s.running()
            if e.kind == "quantum" and before.th[e.target].policy == "RR" and r != SHARE and \
                    s.th[r].policy == "FIFO" and s.th[r].prio == s.th[e.target].prio:
                rr_quantum_to_fifo += 1
            if r != SHARE and s.th[r].policy == "RR" and any(
                    s.th[n].policy == "FIFO" and s.th[n].prio < s.th[r].prio
                    for n in s.ready_rt()):
                rr_over_fifo_run += 1
    need = {"rr_above_fifo", "fifo_above_rr", "mixed_level", "single_thread_level",
            "three_levels", "nice_varied", "nice_equal"}
    assert need <= seen, need - seen
    assert shares > 50 and nices_q > 20 and rr_quantum_to_fifo > 5 and rr_over_fifo_run > 50, \
        (shares, nices_q, rr_quantum_to_fifo, rr_over_fifo_run)
    # ---- histogram follow-up questions ----
    assert worst_delay(2) == 13 and min(range(4), key=worst_delay) == 2
    assert max(range(4), key=worst_delay) == 1
    kinds = set()
    for _ in range(200):
        for q in make_histo_questions(rng):
            kinds.add(q[1][:20])
            assert q[0] in ("num", "mcq")
    assert len(kinds) >= 5, kinds
    assert non_rt_time_us() == 50000 and non_rt_time_us() / 1000 == 50
    assert [r[1:3] for r in TABLE_62] == [(251, 1764), (346, 4234), (987, 1013), (951, 1048)]
    assert TABLE_62[3][2] - 1000 == 48 and TABLE_62[1][2] - 1000 == 3234
    print("linux_sched.py selftest: OK")
    return True


# ======================================================================
# Coverage cases (stable ids, see ui_common.Coverage)
# ======================================================================

EVENTS_PER_ROUND = 6
FAMILY_TXT = {"fifo_above": "FIFO au-dessus de RR", "rr_above": "RR au-dessus de FIFO",
              "mixed": "FIFO et RR au même niveau", "three": "trois niveaux temps réel",
              "single": "un seul thread temps réel"}
EVENT_KINDS = ("block", "wake", "quantum", "yield", "setsched")
EVENT_TXT = {"block": ("blocage", "le plus prioritaire des prêts"),
             "wake": ("réveil", "fin de file ; préempte s'il est plus prioritaire"),
             "quantum": ("fin de quantum", "RR : fin de file ; FIFO : rien"),
             "yield": ("sched_yield()", "fin de file de son niveau"),
             "setsched": ("sched_setscheduler()", "TÊTE de file de son niveau")}
QUESTION_IDS = [("Valeur par défaut", "rt/defaut"), ("Une boucle infinie", "rt/reste"),
                ("On règle", "rt/pourcentage"), ("Pourquoi ce garde-fou", "rt/pourquoi"),
                ("Quel est le revers", "rt/revers"), ("Laquelle a le MEILLEUR", "histo/meilleur"),
                ("Laquelle a le PIRE", "histo/pire"), ("«", "histo/retard"),
                ("Pourquoi la moyenne", "histo/moyenne"), ("Effet de la charge", "histo/charge")]
QUESTION_TXT = {
    "rt/defaut": ("valeur par défaut de sched_rt_runtime_us ?", "950000 µs"),
    "rt/reste": ("boucle infinie FIFO 99 : ms restant à OTHER ?", "50 ms par seconde"),
    "rt/pourcentage": ("autre réglage : % garanti au non-RT ?", "(période − runtime) / période"),
    "rt/pourquoi": ("pourquoi ce garde-fou ?", "éviter qu'une boucle RT gèle la machine"),
    "rt/revers": ("revers du garde-fou ?", "source de gigue si on l'ignore"),
    "histo/meilleur": ("meilleur pire cas ?", "SCHED_FIFO 99, sans charge (+13 µs)"),
    "histo/pire": ("pire pire cas ?", "temps partagé, avec charge (+3234 µs)"),
    "histo/retard": ("pire retard d'une configuration ?", "max − 1000"),
    "histo/moyenne": ("pourquoi la moyenne ne suffit pas ?", "≈ 1000 partout : seul le max compte"),
    "histo/charge": ("effet de la charge sur FIFO 99 ?", "+13 → +48 µs, reste borné"),
}


def config_family(ths):
    """Family of an RT configuration (the kind of random_threads, read back from the threads)."""
    rt = [t for t in ths if t.policy in ("FIFO", "RR")]
    levels = {}
    for t in rt:
        levels.setdefault(t.prio, []).append(t.policy)
    if len(rt) == 1:
        return "single"
    if len(levels) >= 3:
        return "three"
    if any(len(set(p)) > 1 for p in levels.values()):
        return "mixed"
    return "fifo_above" if levels[max(levels)][0] == "FIFO" else "rr_above"


def sched_ids():
    return [(fam, k) for fam in FAMILY_TXT for k in EVENT_KINDS
            if not (fam == "single" and k in ("yield", "setsched"))]


def question_id(q):
    for prefix, qid in QUESTION_IDS:
        if q[1].startswith(prefix):
            return qid
    raise KeyError(q[1])


def coverage_items():
    items = []
    for fam, k in sched_ids():
        h = "%s : qui tourne ?" % EVENT_TXT[k][0]
        items.append({"id": "sched/%s/%s" % (fam, k), "group": "① " + FAMILY_TXT[fam],
                      "hidden": h, "full": "%s → %s" % (EVENT_TXT[k][0], EVENT_TXT[k][1])})
    g = "① nice (partage SCHED_OTHER)"
    items.append({"id": "nice/unequal", "group": g, "hidden": "nice différents : qui a le plus ?",
                  "full": "nice différents → le plus petit nice"})
    items.append({"id": "nice/equal", "group": g, "hidden": "nice égaux : qui a le plus ?",
                  "full": "nice égaux → parts égales"})
    for qid, (h, f) in QUESTION_TXT.items():
        if qid == "histo/meilleur":
            items.append({"id": "histo/assign", "group": "③ Histogramme Blaess",
                          "hidden": "associer les 4 barres aux configurations",
                          "full": "barres → la plage [min, max] les distingue"})
        items.append({"id": qid, "group": "② 950 000 µs" if qid.startswith("rt") else
                      "③ Histogramme Blaess", "hidden": h, "full": "%s → %s" % (h, f)})
    return items


def _copy_threads(ths):
    return [Thread(t.name, t.policy, t.prio, t.nice) for t in ths]


def nice_id(after):
    return "nice/" + ("equal" if favored_other(after) == {EQUAL} else "unequal")


def event_ids(fam, before, e):
    """Case ids asked when event e happens in state before (configuration family fam)."""
    after = before.copy()
    e.apply(after)
    ids = ["sched/%s/%s" % (fam, e.kind)]
    if after.running() == SHARE:
        ids.append(nice_id(after))
    return ids


def favored(options, todo, rng=random, bias=0.85):
    """options: list of (value, case ids). Prefer a value touching a case not done yet / failed."""
    todo = set(todo)
    fresh = [v for v, ids in options if todo & set(ids)]
    if fresh and rng.random() < bias:
        return rng.choice(fresh)
    return rng.choice([v for v, _ in options])


def threads_of_family(fam, rng=random):
    for _ in range(5000):
        ths, bl = random_threads(rng)
        if config_family(ths) == fam:
            return ths, bl
    raise RuntimeError(fam)


def pick_event(s, fam, todo, rng=random):
    cands = [random_event(s, rng) for _ in range(12)]
    return favored([(e, event_ids(fam, s, e)) for e in cands], todo, rng)


def plan_scenario(case_id, rng=random, tries=3000):
    """Threads + list of events whose LAST event asks case_id (sched/... or nice/...)."""
    for _ in range(tries):
        if case_id.startswith("sched/"):
            ths, bl = threads_of_family(case_id.split("/")[1], rng)
        else:
            ths, bl = random_threads(rng)
        fam = config_family(ths)
        s = LinuxSched(_copy_threads(ths), bl)
        evs = []
        for _ in range(EVENTS_PER_ROUND):
            e = random_event(s, rng)
            ids = event_ids(fam, s, e)
            e.apply(s)
            evs.append(e)
            if case_id in ids:
                return ths, bl, evs
    raise RuntimeError(case_id)


def pick_questions(gen, todo, force=None, rng=random, draws=8):
    """A question series from gen, preferring cases not done; force: this case first."""
    todo = set(todo)
    best = None
    for _ in range(300 if force else draws):
        qs = gen(rng)
        ids = [question_id(q) for q in qs]
        if force and force not in ids:
            continue
        score = sum(i in todo for i in ids)
        if best is None or score > best[0]:
            best = (score, qs)
        if force:
            break
    qs = list(best[1])
    qs.sort(key=lambda q: (question_id(q) != force, question_id(q) not in todo))
    return qs


def selftest_coverage():
    items = coverage_items()
    ids = [it["id"] for it in items]
    assert len(ids) == len(set(ids)) == 36, len(ids)
    assert all(it["hidden"] and it["full"] and it["group"] for it in items)
    rng = random.Random(4)
    for _ in range(300):                  # the family read back matches the generator's kind
        ths, _ = random_threads(rng)
        assert config_family(ths) in FAMILY_TXT
    for cid in ids:                       # every case can be drawn
        if cid.startswith(("sched/", "nice/")):
            ths, bl, evs = plan_scenario(cid, rng)
            s = LinuxSched(_copy_threads(ths), bl)
            for e in evs[:-1]:
                e.apply(s)
            assert cid in event_ids(config_family(ths), s, evs[-1]), cid
        elif cid != "histo/assign":
            gen = make_rt_questions if cid.startswith("rt/") else make_histo_questions
            qs = pick_questions(gen, set(), force=cid, rng=rng)
            assert question_id(qs[0]) == cid
    seen = set()
    for _ in range(300):
        seen |= {question_id(q) for q in make_rt_questions(rng) + make_histo_questions(rng)}
    assert seen == {i for i in ids if i.startswith(("rt/", "histo/")) and i != "histo/assign"}
    # the normal draw favours cases not done yet
    opts = [(f, ["sched/%s/%s" % (f, k) for k in EVENT_KINDS]) for f in FAMILY_TXT]
    hits = sum(favored(opts, {"sched/three/yield"}, rng) == "three" for _ in range(1000))
    assert hits > 800, hits
    ths, bl = threads_of_family("mixed", rng)
    s = LinuxSched(ths, bl)
    kinds = [pick_event(s, "mixed", {"sched/mixed/wake"}, rng).kind for _ in range(300)]
    if any(e.kind == "wake" for e in [random_event(s, rng) for _ in range(50)]):
        assert kinds.count("wake") > 200, kinds.count("wake")
    qs = pick_questions(make_rt_questions, {"rt/revers"}, rng=rng)
    assert question_id(qs[0]) == "rt/revers"
    print("linux_sched.py coverage selftest: OK (%d cases)" % len(ids))


# ======================================================================
# GUI
# ======================================================================

from ui_common import SANS, MONO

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
POL_COLORS = {"FIFO": "#e76f51", "RR": "#f4a261", "OTHER": "#2a9d8f", "IDLE": "#9aa5b1"}
_TERMS = [(r"\bSCHED_FIFO\b|\bFIFO\b", "FIFO"), (r"\bSCHED_RR\b|\bRR\b", "RR"),
          (r"\bSCHED_OTHER\b|\bOTHER\b", "OTHER"), (r"\bSCHED_IDLE\b", "IDLE"),
          (r"\bT\d+\b", None)]
_TERM_RE = re.compile("|".join("(%s)" % r for r, _ in _TERMS))


def colorize(text):
    """Colour policies and thread names like the cards of the drawing."""
    def sub(m):
        key = _TERMS[m.lastindex - 1][1] or m.group(0)
        return "{%s|%s}" % (key, m.group(0))
    return _TERM_RE.sub(sub, text)


def split_sentences(text):
    parts = re.split(r"(?<=[.!?…])\s+(?=[A-ZÀ-ÖØ-Þ«(])", text.strip())
    return [p.strip() for p in parts if p.strip()]


def to_lines(text):
    out = []
    for s in split_sentences(text):
        if s.endswith(".") and not s.endswith("..."):
            s = s[:-1]
        out.append("- " + colorize(s))
    return out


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
    banner = ColorText(parent, palette=POL_COLORS, font=FONT, bg=PAPER, width=60, **kw)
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
    W, H = 900, 400
    CARD_X, CARD_STEP, CARD_W = 228, 133, 124

    def __init__(self, root):
        import tkinter as tk
        from ui_common import Coverage
        self.tk = tk
        self.root = root
        root.title("Qui tourne ? — ordonnancement Linux (SysTRe 6.1 / 6.3)")
        root.configure(bg=BG)
        self.score = self.total = 0
        self.mode = "sched"
        self.anim_job = None
        self.plan = []
        self.force_q = None
        self.cov = Coverage("linux_sched", coverage_items(), self.play_case)
        panel = self.cov.build(root)
        fix_panel(self.cov)
        panel.pack(side="right", fill="y")

        bar = tk.Frame(root, bg=BG)
        bar.pack(fill="x", padx=10, pady=6)
        for txt, m in (("① Qui tourne ?", "sched"), ("② 950 000 µs", "rt"),
                       ("③ Histogramme Blaess", "histo")):
            self._button(bar, txt, lambda m=m: self.set_mode(m)).pack(side="left", padx=3)
        self._button(bar, "Rejouer", self.replay, color="#3a7d44").pack(side="right", padx=3)
        self.score_lbl = tk.Label(bar, font=(SANS, 12, "bold"), bg=BG, fg=ACCENT)
        self.score_lbl.pack(side="right", padx=6)

        self.prompt = make_banner(root, max_lines=5)
        self.prompt.pack(fill="x", padx=10)
        self.canvas = tk.Canvas(root, width=self.W, height=self.H, bg=PAPER, highlightthickness=0)
        self.canvas.pack(padx=10, pady=6)
        self.canvas.bind("<Button-1>", self.on_click)
        self.controls = tk.Frame(root, bg=BG)
        self.controls.pack(fill="x", padx=10)
        self.feedback = make_banner(root, max_lines=6)
        self.feedback.pack(fill="x", padx=10, pady=6)
        self.new_round()

    # ---------- helpers ----------
    def _button(self, parent, text, cmd, color="#3b4a6b", font=FONT_B, **kw):
        fg = "#1f2430" if _is_light(color) else "white"
        return self.tk.Button(parent, text=text, command=cmd, font=font, bg=color, fg=fg,
                              activebackground="#556", activeforeground="white", relief="flat",
                              padx=7, pady=4, **kw)

    def clear_controls(self):
        for w in self.controls.winfo_children():
            w.destroy()

    def update_score(self):
        self.score_lbl.config(text="Score : %d / %d" % (self.score, self.total))

    def ask(self, *lines):
        self.prompt.set("\n".join(lines))

    def say(self, ok, answer, bullets=()):
        head = "{#1e8449|✔ Bravo !}" if ok else "{#c0392b|✘ Réponse :} " + answer
        self.feedback.set("\n".join([head] + list(bullets)))

    def mark(self, ok, answer, bullets=(), case=None):
        """Explanation: line 1 = verdict (and the answer if wrong), then short course bullets."""
        self.total += 1
        self.score += 1 if ok else 0
        self.say(ok, answer, bullets)
        if case:
            self.cov.record(case, ok)
        self.update_score()

    def warn(self, text):
        self.feedback.set("{#c0392b|%s}" % text)

    def sync_palette(self, s):
        """Thread names are written in the colour of their policy card."""
        for banner in (self.prompt, self.feedback):
            banner.palette.update({n: POL_COLORS[t.policy] for n, t in s.th.items()})

    def replay(self):
        self.score = self.total = 0
        self.new_round()

    def set_mode(self, m):
        self.mode = m
        self.plan, self.force_q = [], None
        self.new_round()

    def play_case(self, case_id):
        """Coverage panel: replay a fresh draw of exactly this case."""
        self.plan, self.force_q = [], None
        if case_id.startswith(("sched/", "nice/")):
            self.mode = "sched"
            ths, bl, evs = plan_scenario(case_id)
            self.plan = list(evs)
            self.new_round(start=(ths, bl))
            return
        self.mode = "rt" if case_id.startswith("rt/") else "histo"
        self.force_q = None if case_id == "histo/assign" else case_id
        self.new_round()

    def new_round(self, start=None):
        if self.anim_job:
            self.root.after_cancel(self.anim_job)
            self.anim_job = None
        self.canvas.delete("all")
        self.clear_controls()
        self.feedback.set("")
        self.update_score()
        if self.mode == "sched":
            self.round_sched(start)
        else:
            {"rt": self.round_rt, "histo": self.round_histo}[self.mode]()

    def on_click(self, ev):
        if self.mode == "histo":
            self.histo_click(ev)

    # ======================= mode 1: who runs? =======================
    def round_sched(self, start=None):
        if start is None:
            todo = self.cov.todo()
            fams = [(f, ["sched/%s/%s" % (f, k) for k in EVENT_KINDS]) for f in FAMILY_TXT]
            start = threads_of_family(favored(fams, todo))
            self.plan = []
        ths, blocked = start
        self.family = config_family(ths)
        self.s = LinuxSched(_copy_threads(ths), blocked)
        self.ev_index = 0
        self.positions = {}
        self.draw_state(self.s, animate=False)
        self.next_event()

    def layout(self, s):
        """Target (x, y) of every card + row geometry."""
        rows = s.levels()
        pos = {}
        self.row_y = {}
        y = 30
        for lv in rows:
            self.row_y[lv] = y
            for i, n in enumerate(s.queue(lv)):
                pos[n] = (self.CARD_X + i * self.CARD_STEP, y)
            y += 58
        self.row_y["blocked"] = y + 10
        for i, n in enumerate(s.blocked):
            pos[n] = (self.CARD_X + i * self.CARD_STEP, y + 10)
        return pos

    def draw_state(self, s, animate=True):
        target = self.layout(s)
        c = self.canvas
        c.delete("row")
        for lv, y in self.row_y.items():
            lab = "Bloqués" if lv == "blocked" else level_name(lv)
            c.create_rectangle(10, y - 4, self.W - 10, y + 52, fill="#f1f1ea" if lv != "blocked"
                               else "#e8e2f0", outline="", tags="row")
            c.create_text(18, y + 24, text=lab, anchor="w", font=FONT_S, tags="row")
            if lv != "blocked":
                c.create_text(self.CARD_X - 6, y + 24, text="tête →", anchor="e", font=FONT_S,
                              fill="#888", tags="row")
        c.tag_lower("row")
        run = s.running()
        c.delete("cpu")
        if self.anim_job:
            self.root.after_cancel(self.anim_job)
            self.anim_job = None
        if not animate or not self.positions:
            self.positions = target
            self.draw_cards(s, target, run)
            return
        start = dict(self.positions)
        steps = 12

        def frame(k):
            cur = {}
            for n, (tx, ty) in target.items():
                sx, sy = start.get(n, (tx, ty))
                cur[n] = (sx + (tx - sx) * k / steps, sy + (ty - sy) * k / steps)
            self.draw_cards(s, cur, run if k == steps else None)
            if k < steps:
                self.anim_job = self.root.after(30, lambda: frame(k + 1))
            else:
                self.anim_job = None
                self.positions = target
        frame(1)

    def draw_cards(self, s, pos, run):
        c = self.canvas
        c.delete("card")
        for n, (x, y) in pos.items():
            t = s.th[n]
            is_run = n == run or (run == SHARE and t.policy == "OTHER" and s.is_ready(n))
            c.create_rectangle(x, y, x + self.CARD_W, y + 48, fill=POL_COLORS[t.policy],
                               outline="#ffbf00" if is_run else "#333", width=6 if is_run else 1,
                               tags="card")
            c.create_text(x + self.CARD_W / 2, y + 15, text=n + ("  ▶ CPU" if is_run else ""),
                          font=FONT_B, tags="card")
            c.create_text(x + self.CARD_W / 2, y + 35, text=t.label(), font=FONT_S, tags="card")

    def next_event(self):
        self.clear_controls()
        if self.ev_index >= EVENTS_PER_ROUND and not self.plan:
            self.ask("🏁 **Scénario terminé. Score %d / %d.**" % (self.score, self.total),
                     "Nouveau scénario, autre mode, ou double-clic sur un cas de la couverture.")
            self._button(self.controls, "Nouveau scénario ▶", self.new_round,
                         color="#3a7d44").pack(side="left")
            return
        self.ev_index += 1
        self.event = self.plan.pop(0) if self.plan else pick_event(self.s, self.family,
                                                                   self.cov.todo())
        self.ev_case = "sched/%s/%s" % (self.family, self.event.kind)
        self.ev_ok = True
        self.stage = "running"
        self.after_state = self.s.copy()
        self.event.apply(self.after_state)
        self.sync_palette(self.s)
        self.ev_text = "**Événement %d** : %s" % (self.ev_index, colorize(self.event.text(self.s)))
        self.ask(self.ev_text, "**Question** : qui tourne APRÈS cet événement ?")
        for n in sorted(self.s.th, key=lambda n: int(n[1:])):
            self._button(self.controls, n, lambda n=n: self.a_running(n),
                         color=POL_COLORS[self.after_state.th[n].policy]).pack(side="left", padx=3)
        if any(t.policy == "OTHER" for t in self.s.th.values()):
            self._button(self.controls, "Partage SCHED_OTHER", lambda: self.a_running(SHARE),
                         color=POL_COLORS["OTHER"]).pack(side="left", padx=3)

    def a_running(self, n):
        if self.stage != "running":
            return
        good = self.after_state.running()
        self.sync_palette(self.after_state)
        why = explain_running(self.after_state)
        if good == SHARE:
            why = ("Aucun thread temps réel prêt : les SCHED_OTHER prêts se partagent le CPU "
                   "(CFS/EEVDF, pondéré par nice).")
        run_lines = to_lines(why)
        bullets = (run_lines[:1] + to_lines(self.event.explain(self.s, self.after_state)) +
                   run_lines[1:])[:3]
        bullets[-1] += " (§6.1)"
        ok = n == good
        self.ev_ok = ok
        self.mark(ok, "partage entre les {OTHER|SCHED_OTHER} prêts" if good == SHARE else
                  "{%s|%s}" % (good, good), bullets)
        self.clear_controls()
        if good == SHARE:
            self.ask_nice()
        else:
            self.after_nice()

    def ask_nice(self):
        """Qualitative nice question when several SCHED_OTHER threads share the CPU."""
        self.stage = "nice"
        s = self.after_state
        self.ask(self.ev_text, "**Question** : les {OTHER|SCHED_OTHER} prêts se partagent le "
                 "CPU. Lequel reçoit la PLUS GRANDE part ?")
        for n in sorted(s.ready_of("OTHER")):
            self._button(self.controls, "%s (nice %+d)" % (n, s.th[n].nice),
                         lambda n=n: self.a_nice(n), color=POL_COLORS["OTHER"]).pack(
                side="left", padx=3)
        self._button(self.controls, "Parts égales", lambda: self.a_nice(EQUAL)).pack(
            side="left", padx=3)

    def a_nice(self, n):
        if self.stage != "nice":
            return
        fav = favored_other(self.after_state)
        ans = "parts égales" if fav == {EQUAL} else " / ".join(
            "{%s|%s}" % (x, x) for x in sorted(fav))
        bullets = to_lines(nice_explanation(self.after_state))
        bullets[-1] += " (§6.1)"
        self.mark(n in fav, ans, bullets, nice_id(self.after_state))
        self.clear_controls()
        self.after_nice()

    def after_nice(self):
        lv = self.after_state.th[self.event.target].level()
        q = self.after_state.queue(lv)
        if lv[0] == "RT" and len(q) >= 2:
            self.ask_order(lv, q)
        else:
            self.apply_event()

    def ask_order(self, lv, q):
        self.stage = "order"
        self.order_lv = lv
        self.order_good = list(q)
        self.order_player = []
        self.ask(self.ev_text, "**Question** : ordre de la file « %s » après l'événement ? "
                 "Clique les threads de la TÊTE à la QUEUE." % level_name(lv))
        opts = list(q)
        random.shuffle(opts)
        for n in opts:
            self._button(self.controls, n, lambda n=n: self.a_order(n),
                         color=POL_COLORS[self.after_state.th[n].policy]).pack(side="left", padx=3)
        self.order_lbl = self.tk.Label(self.controls, text="", font=FONT_B, bg=BG, fg=ACCENT)
        self.order_lbl.pack(side="left", padx=10)

    def a_order(self, n):
        if self.stage != "order" or n in self.order_player:
            return
        self.order_player.append(n)
        self.order_lbl.config(text=" → ".join(self.order_player))
        if len(self.order_player) == len(self.order_good):
            ok = self.order_player == self.order_good
            self.ev_ok = self.ev_ok and ok
            bullets = to_lines(self.event.explain(self.s, self.after_state))
            bullets[-1] += " (§6.1)"
            self.mark(ok, "tête → " + " → ".join("{%s|%s}" % (x, x) for x in self.order_good),
                      bullets)
            self.clear_controls()
            self.apply_event()

    def apply_event(self):
        self.stage = "done"
        self.cov.record(self.ev_case, self.ev_ok)
        self.s = self.after_state
        self.draw_state(self.s, animate=True)
        self._button(self.controls, "Événement suivant ▶", self.next_event,
                     color="#3a7d44").pack(side="left")

    # ======================= mode 2: sched_rt_runtime_us =======================
    def round_rt(self):
        self.rt_qs = pick_questions(make_rt_questions, self.cov.todo(), self.force_q)
        self.force_q = None
        self.rt_i = 0
        c = self.canvas
        x0, x1 = 60, 840
        xm = x0 + (x1 - x0) * 0.95
        c.create_rectangle(x0, 150, xm, 230, fill=POL_COLORS["FIFO"], outline="#333")
        c.create_rectangle(xm, 150, x1, 230, fill=POL_COLORS["OTHER"], outline="#333")
        c.create_text((x0 + xm) / 2, 190, text="SCHED_FIFO / SCHED_RR : au plus 950 ms",
                      font=FONT_B)
        c.create_text(xm + 4, 260, text="5 % non temps réel", anchor="e", font=FONT_B,
                      fill=POL_COLORS["OTHER"])
        c.create_text(x0, 120, text="1 seconde  (sched_rt_period_us = 1 000 000)", anchor="w",
                      font=FONT_B)
        c.create_text(self.W / 2, 330, text="/proc/sys/kernel/sched_rt_runtime_us = 950000",
                      font=(MONO, 15, "bold"), fill="#264653")
        # the whole drawing gives the answers: hidden until the end of the series
        c.create_rectangle(30, 95, self.W - 30, 360, fill=PAPER, outline="", tags="cover")
        c.create_text(self.W / 2, 220, text="(le schéma se dévoile à la fin de la série)",
                      font=FONT_S, fill="#888", tags="cover")
        self.ask_rt()

    def ask_rt(self):
        self.clear_controls()
        if self.rt_i >= len(self.rt_qs):
            self.canvas.delete("cover")
            self.ask("🏁 **Série finie : score %d / %d.**" % (self.score, self.total),
                     "« Rejouer », autre mode, ou double-clic sur un cas de la couverture.")
            self._button(self.controls, "Nouvelle série ▶" if self.mode == "rt" else
                         "Rejouer l'histogramme ▶", self.new_round,
                         color="#3a7d44").pack(side="left")
            return
        kind, q, ans, expl = self.rt_qs[self.rt_i]
        self.ask("**Question %d/%d** : %s" % (self.rt_i + 1, len(self.rt_qs), colorize(q)))
        if kind == "num":
            self.entry = self.tk.Entry(self.controls, font=FONT_BIG, width=10)
            self.entry.pack(side="left", padx=6)
            self.entry.focus_set()
            self.entry.bind("<Return>", lambda e: self.a_rt())
            self._button(self.controls, "Valider", self.a_rt).pack(side="left")
        else:
            opts = list(ans)
            random.shuffle(opts)
            for o in opts:
                self._button(self.controls, o, lambda o=o: self.a_rt(o), font=FONT,
                             wraplength=840, justify="left").pack(anchor="w", pady=2)

    def a_rt(self, choice=None):
        kind, q, ans, expl = self.rt_qs[self.rt_i]
        if kind == "num":
            try:
                v = float(self.entry.get().strip().replace(",", ".").replace(" ", "")
                          .replace("%", ""))
            except ValueError:
                self.warn("Entre un nombre.")
                return
            ok = abs(v - ans) <= 1e-6 * max(1, abs(ans))
            answer = "**%g** (tu as dit %g)" % (ans, v)
        else:
            ok = choice == ans[0]
            answer = colorize(ans[0])
        bullets = to_lines(expl)
        bullets[-1] += " (tableau 6.2)" if self.mode == "histo" else " (§6.1)"
        self.mark(ok, answer, bullets, question_id(self.rt_qs[self.rt_i]))
        self.rt_i += 1
        self.clear_controls()
        self._button(self.controls, "Suite ▶", self.ask_rt, color="#3a7d44").pack(side="left")

    # ======================= mode 3: histogram (table 6.2) =======================
    def round_histo(self):
        self.order = list(range(4))
        random.shuffle(self.order)
        self.assign = [None] * 4
        self.sel_bar = 0
        self.histo_done = False
        self.ask("**Tableau 6.2 (Blaess)** : intervalle mesuré entre deux déclenchements d'un "
                 "timer de **1000 µs**.",
                 "**Question** : clique une BARRE, puis la configuration correspondante.")
        self.draw_histo()
        btn_order = list(range(4))
        random.shuffle(btn_order)
        for k in btn_order:
            self._button(self.controls, TABLE_62[k][0], lambda k=k: self.histo_assign(k),
                         color=POL_COLORS["FIFO" if "FIFO" in TABLE_62[k][0] else "OTHER"],
                         font=FONT_S).pack(side="left", padx=3)
        self._button(self.controls, "Vérifier", self.histo_verify, color="#3a7d44").pack(
            side="left", padx=8)

    def hx(self, v):
        return 260 + v * (870 - 260) / 4500

    def draw_histo(self):
        c = self.canvas
        c.delete("all")
        for v in range(0, 4501, 500):
            c.create_line(self.hx(v), 30, self.hx(v), 380, fill="#e4e4e4")
            c.create_text(self.hx(v), 395, text=str(v), font=FONT_S)
        c.create_text(self.hx(2250), 420, text="intervalle mesuré (µs)", font=FONT_S)
        c.create_line(self.hx(1000), 30, self.hx(1000), 380, fill="#264653", dash=(4, 3),
                      width=2)
        c.create_text(self.hx(1000), 20, text="1000 µs", font=FONT_S, fill="#264653")
        for slot, k in enumerate(self.order):
            name, mn, mx, mean, sd = TABLE_62[k]
            y = 50 + slot * 85
            sel = slot == self.sel_bar and not self.histo_done
            c.create_rectangle(10, y - 5, 250, y + 55, fill="#fff3c4" if sel else "#f5f5f0",
                               outline="#ffbf00" if sel else "")
            a = self.assign[slot]
            sub = TABLE_62[a][0] if a is not None else "?"
            col = "#333"
            if self.histo_done:
                col = "#2b9348" if a == k else "#d62828"
                sub = name
            c.create_text(18, y + 12, text="Barre %d" % (slot + 1), anchor="w", font=FONT_B)
            c.create_text(18, y + 36, text=sub, anchor="w", font=FONT_S, fill=col)
            c.create_rectangle(self.hx(mn), y + 10, self.hx(mx), y + 40, fill="#4f8fd6",
                               outline="#333")
            c.create_oval(self.hx(mean) - 5, y + 20, self.hx(mean) + 5, y + 30, fill="#ffbf00")
            if self.histo_done:
                lab = "[%d, %d]  σ = %d" % (mn, mx, sd)
                if mx > 3000:     # long bar: the label goes inside, after the mean dot
                    c.create_text((self.hx(mean) + self.hx(mx)) / 2 + 10, y + 25, text=lab,
                                  font=FONT_S, fill="white")
                else:
                    c.create_text(self.hx(mx) + 8, y + 25, anchor="w", font=FONT_S, text=lab)

    def histo_click(self, ev):
        if self.histo_done:
            return
        slot = int((ev.y - 45) // 85)
        if 0 <= slot < 4:
            self.sel_bar = slot
            self.draw_histo()

    def histo_assign(self, k):
        if self.histo_done:
            return
        self.assign[self.sel_bar] = k
        self.sel_bar = (self.sel_bar + 1) % 4
        self.draw_histo()

    def histo_verify(self):
        if self.histo_done:
            return
        self.histo_done = True
        good = sum(1 for slot, k in enumerate(self.order) if self.assign[slot] == k)
        for slot, k in enumerate(self.order):
            self.total += 1
            self.score += 1 if self.assign[slot] == k else 0
        self.update_score()
        self.cov.record("histo/assign", good == 4)
        self.say(good == 4, "%d / 4 bien placées (la bonne attribution est sur le dessin)" % good,
                 ["- moyenne ≈ 1000 µs partout : seule la PLAGE [min, max], donc le **pire cas**, "
                  "distingue le temps réel (tableau 6.2)",
                  "- {FIFO|SCHED_FIFO 99} sous charge : pire cas **+48 µs** ; temps partagé sous "
                  "charge : **+3234 µs**"])
        self.draw_histo()
        self.clear_controls()
        self.rt_qs = pick_questions(make_histo_questions, self.cov.todo(), self.force_q)
        self.force_q = None
        self.rt_i = 0
        self._button(self.controls, "Questions sur le pire cas ▶", self.ask_rt,
                     color="#3a7d44").pack(side="left")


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

    def answer_event():
        app.a_running(app.after_state.running())
        if app.stage == "nice":
            app.a_nice(next(iter(favored_other(app.after_state))))
        if app.stage == "order":
            for n in app.order_good:
                app.a_order(n)
        assert app.stage == "done"

    def answer_quiz():
        while app.rt_i < len(app.rt_qs):
            app.ask_rt()
            kind, _, ans, _ = app.rt_qs[app.rt_i]
            if kind == "mcq":
                app.a_rt(ans[0])
            else:
                app.entry.insert(0, str(ans))
                app.a_rt()
        app.ask_rt()

    def answer_histo():
        for k in app.order:
            app.histo_assign(k)
        app.histo_verify()
        answer_quiz()

    root.update()
    app.cov._toggle()
    root.update()
    h_seen = []
    for k in range(40):                   # many random scenarios through the real callbacks
        app.set_mode("sched")
        for _ in range(EVENTS_PER_ROUND):
            answer_event()
            if k < 6:
                root.update()
                h_seen.append(root.winfo_reqheight())
            app.next_event()
    for m, f in (("rt", answer_quiz), ("histo", answer_histo)):
        for _ in range(10):
            app.set_mode(m)
            f()
    for row, cid in enumerate(app.cov._row_ids):    # double-click on every case
        if cid is None:
            continue
        app.cov.listbox.selection_clear(0, "end")
        app.cov.listbox.selection_set(row)
        app.cov._clicked()                 # what the <Double-Button-1> binding calls
        if app.mode == "sched":
            while True:
                answer_event()
                if not app.plan:
                    break
                app.next_event()
        elif app.mode == "rt":
            assert question_id(app.rt_qs[0]) == cid
            answer_quiz()
        else:
            answer_histo()
        assert app.cov.status.get(cid) == "ok", cid
    assert not app.cov.todo(), app.cov.todo()
    app.cov.reset()
    app.cov._pick_random_todo()
    app.score = app.total = 99
    app.update_score()
    root.update()
    w = root.winfo_reqwidth()
    assert w <= 1280, w
    assert max(h_seen) <= 800, max(h_seen)
    app.score = app.total = 0
    app.set_mode("sched")
    app.a_running("T99")                  # a wrong answer, to show the explanation layout
    root.update()
    if shot:
        screenshot(root, shot)
    print("linux_sched.py smoke: %s, width %d px, max height %d px" % (
        "OK" if not errors else "ERRORS %s" % errors, w, max(h_seen)))
    root.destroy()
    return not errors


def main():
    ap = argparse.ArgumentParser(description="Qui tourne ? (SysTRe 6.1/6.3)")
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
