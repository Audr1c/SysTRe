#!/usr/bin/env python3
"""La course au compteur: race condition on cpt++ (course section 4.1, fig. 4.1).

Two (or three) tasks run cpt++ compiled into three micro-instructions:
    r0 <- cpt ; r0++ ; cpt <- r0
Each task has its own r0 (saved with its context), cpt is shared.
The player picks the interleaving and tries to lose an increment, then
protects the critical section with a semaphore or by masking interrupts
(section 4.2) and sees that losing an increment becomes impossible.

Run:  python3 course_cpt.py            (game)
      python3 course_cpt.py --selftest (logic tests, no window)
      python3 course_cpt.py --smoke    (play a few steps, panel and double-click included,
                                        then quit; --hold=MS keeps the window open)
"""
import copy
import random
import re
import sys

from ui_common import _TOKEN, Coverage, RichText

# ======================================================================
# Logic (no tkinter here)
# ======================================================================

INIT_CPT = 5
TASK_NAMES = {2: ["H", "B"], 3: ["H", "M", "B"]}
TASK_PRIO = {"H": "priorité haute", "M": "priorité moyenne", "B": "priorité basse"}
LABELS = {
    "load": "r0 ← cpt", "inc": "r0++", "store": "cpt ← r0",
    "take": "semTake", "give": "semGive", "mask": "intLock", "unmask": "intUnlock",
}


def build_program(protection, n_incs):
    """Micro-instructions of one task for n_incs executions of cpt++."""
    body = ["load", "inc", "store"]
    if protection == "sem":
        body = ["take"] + body + ["give"]
    elif protection == "mask":
        body = ["mask"] + body + ["unmask"]
    return body * n_incs


class RaceSim:
    """Interleaving simulator: the caller chooses which task executes next."""

    def __init__(self, n_tasks=2, n_incs=1, protection="none", init=INIT_CPT):
        self.names = list(TASK_NAMES[n_tasks])
        # number of cpt++ per task (an int: the same for every task)
        self.incs = list(n_incs) if isinstance(n_incs, (list, tuple)) else [n_incs] * n_tasks
        self.n_incs = n_incs
        self.protection = protection
        self.init = init
        self.programs = [build_program(protection, k) for k in self.incs]
        self.program = self.programs[0]
        self.cpt = init
        self.regs = [None] * n_tasks
        self.pcs = [0] * n_tasks
        self.sem = 1              # mutual exclusion semaphore, created full
        self.sem_holder = None
        self.sem_queue = []
        self.masked_by = None
        self.history = []

    @property
    def n_tasks(self):
        return len(self.names)

    def expected(self):
        return self.init + sum(self.incs)

    def lost(self):
        return self.expected() - self.cpt

    def finished(self, i):
        return self.pcs[i] >= len(self.programs[i])

    def done(self):
        return all(self.finished(i) for i in range(self.n_tasks))

    def blocked(self, i):
        return i in self.sem_queue

    def next_instr(self, i):
        return None if self.finished(i) else self.programs[i][self.pcs[i]]

    def in_critical_section(self, i):
        """True if task i is between r0 <- cpt and cpt <- r0 (r0 is a stale copy)."""
        k = self.pcs[i]
        if self.finished(i) or k == 0:
            return False
        return self.programs[i][k - 1] in ("load", "inc")

    def can_run(self, i):
        """(ok, reason): may task i execute its next micro-instruction now?"""
        n = self.names[i]
        if self.finished(i):
            return False, f"{n} a terminé ses incrémentations."
        if self.blocked(i):
            holder = self.names[self.sem_holder] if self.sem_holder is not None else "?"
            return False, (f"{n} est bloquée sur semTake : le sémaphore est détenu par {holder}. "
                           f"Elle ne repartira qu'au semGive de {holder}.")
        if self.masked_by is not None and self.masked_by != i:
            m = self.names[self.masked_by]
            return False, (f"Interruptions masquées par {m} (intLock) : plus de tick ni d'IT, "
                           f"donc aucune préemption possible avant intUnlock().")
        return True, ""

    def runnable(self):
        return [i for i in range(self.n_tasks) if self.can_run(i)[0]]

    def step(self, i):
        """Execute the next micro-instruction of task i; returns a short text."""
        ok, why = self.can_run(i)
        if not ok:
            raise ValueError(why)
        kind = self.programs[i][self.pcs[i]]
        blocked = False
        if kind == "load":
            self.regs[i] = self.cpt
            text = f"r0 ← cpt\n(={self.cpt})"
        elif kind == "inc":
            self.regs[i] += 1
            text = f"r0++\n(={self.regs[i]})"
        elif kind == "store":
            self.cpt = self.regs[i]
            text = f"cpt ← r0\n(={self.cpt})"
        elif kind == "take":
            if self.sem > 0:
                self.sem -= 1
                self.sem_holder = i
                text = "semTake\nobtenu"
            else:
                self.sem_queue.append(i)
                blocked = True
                text = "semTake\nBLOQUÉE"
        elif kind == "give":
            if self.sem_queue:
                j = self.sem_queue.pop(0)
                self.sem_holder = j
                self.pcs[j] += 1          # j's pending semTake completes
                text = f"semGive\n→ {self.names[j]}"
            else:
                self.sem += 1
                self.sem_holder = None
                text = "semGive"
        elif kind == "mask":
            self.masked_by = i
            text = "intLock\nIT off"
        else:  # unmask
            self.masked_by = None
            text = "intUnlock\nIT on"
        if not blocked:
            self.pcs[i] += 1
        self.history.append(dict(task=i, kind=kind, text=text, cpt=self.cpt, blocked=blocked))
        return text

    def key(self):
        return (self.cpt, tuple(self.regs), tuple(self.pcs), self.sem, self.sem_holder,
                tuple(self.sem_queue), self.masked_by)


def explore_outcomes(n_tasks, n_incs, protection, init=INIT_CPT, witness=False):
    """Set of final cpt values over every legal interleaving (None = deadlock).
    With witness=True, returns {final value: one interleaving reaching it}."""
    finals, seen = {}, set()
    stack = [(RaceSim(n_tasks, n_incs, protection, init), [])]
    while stack:
        s, path = stack.pop()
        s.history = []
        k = s.key()
        if k in seen:
            continue
        seen.add(k)
        if s.done():
            finals.setdefault(s.cpt, path)
            continue
        runnable = s.runnable()
        if not runnable:
            finals.setdefault(None, path)
        for i in runnable:
            c = copy.deepcopy(s)
            c.step(i)
            stack.append((c, path + [i]))
    return finals if witness else set(finals)


def replay(n_tasks, n_incs, protection, order, init=INIT_CPT):
    """Run a given interleaving (list of task indices); returns the simulator."""
    s = RaceSim(n_tasks, n_incs, protection, init)
    for i in order:
        s.step(i)
    return s


def describe_order(sim_names, programs, order):
    """['B: r0 ← cpt', 'H: r0 ← cpt', ...] for an interleaving of task indices."""
    pcs = [0] * len(programs)
    out = []
    for i in order:
        out.append(f"{sim_names[i]} : {LABELS[programs[i][pcs[i]]]}")
        pcs[i] += 1
    return out


def random_interleaving(rng, incs, lossy=True):
    """Random shuffle of the micro-instructions (3 per cpt++) of each task,
    biased towards a preemption inside a critical section when lossy."""
    n = len(incs)
    while True:
        bag = [i for i in range(n) for _ in range(3 * incs[i])]
        rng.shuffle(bag)
        s = RaceSim(n, list(incs), "none")
        for i in bag:
            s.step(i)
        if not lossy or s.lost() > 0 or rng.random() < 0.25:
            return bag


QUESTION_KINDS = ("imposed", "imposed", "minimum", "lost", "play")
_OUTCOMES = {}


def make_random_level(rng, kind=None):
    """Random challenge: imposed interleaving to evaluate, minimum final value,
    number of increments lost at worst, or reach a target value."""
    kind = kind or rng.choice(QUESTION_KINDS)
    n = rng.choice([2, 2, 3])
    incs = [rng.randint(1, 3) for _ in range(n)] if n == 2 else [rng.randint(1, 2) for _ in range(n)]
    init = rng.randint(0, 20)
    names = TASK_NAMES[n]
    who = ", ".join(f"{names[i]} fait {k} × cpt++" for i, k in enumerate(incs))
    exp = init + sum(incs)
    lv = dict(kind=kind, n_tasks=n, n_incs=incs, prot="none", init=init)
    if kind == "imposed":
        order = random_interleaving(rng, incs)
        sim = replay(n, incs, "none", order, init)
        lv.update(title="Entrelacement imposé : quelle valeur finale ?", order=order, answer=sim.cpt,
                  intro=(f"cpt vaut {init} au départ ; {who} (attendu sans perte : {exp}). L'ordonnanceur "
                         f"impose l'entrelacement ci-dessous (chaque tâche a son propre r0). "
                         f"Quelle est la valeur finale de cpt ?"),
                  explain=(f"cpt = {sim.cpt} : {sim.lost()} incrémentation(s) perdue(s). Chaque fois "
                           f"qu'une tâche écrit (cpt ← r0) une valeur lue AVANT l'écriture d'une autre "
                           f"tâche, le travail de l'autre est écrasé."))
        return lv
    key = (n, tuple(incs))
    if key not in _OUTCOMES:
        _OUTCOMES[key] = explore_outcomes(n, incs, "none", 0, witness=True)
    # outcomes only shift with the initial value
    outs = {(v + init if v is not None else None): w for v, w in _OUTCOMES[key].items()}
    lo = min(v for v in outs if v is not None)
    if kind in ("minimum", "lost"):
        wit = outs[lo]
        steps = describe_order(names, [build_program("none", k) for k in incs], wit)
        lv["order"] = wit
        if kind == "minimum":
            lv.update(title="Pire cas : valeur finale minimale ?", answer=lo,
                      intro=(f"cpt vaut {init} au départ ; {who}. Sans protection, quelle est la PLUS "
                             f"PETITE valeur finale possible de cpt, tous entrelacements confondus ?"))
        else:
            lv.update(title="Pire cas : combien d'incrémentations perdues au maximum ?", answer=exp - lo,
                      intro=(f"cpt vaut {init} au départ ; {who} (attendu : {exp}). Au pire, combien "
                             f"d'incrémentations peuvent être perdues ?"))
        rule = ("Une tâche lit cpt, se fait préempter pendant que les autres font tout leur travail, "
                "puis écrit sa vieille valeur + 1 : elle efface tout. ")
        if min(incs) >= 2:
            rule += ("Avec au moins 2 cpt++ par tâche, on ne descend pas sous « valeur initiale + 2 » : "
                     "la dernière écriture vient d'une tâche qui a lu après au moins une écriture.")
        else:
            rule += "Avec une tâche qui ne fait qu'un cpt++, on peut tout effacer sauf son incrément."
        lv["explain"] = (f"Minimum = {lo} (perte maximale : {exp - lo}). {rule} Exemple d'entrelacement : "
                         + " ; ".join(steps) + ".")
        return lv
    reach = sorted(v for v in outs if v is not None and v < exp)
    target = rng.choice(reach)
    lv.update(title=f"Défi : finis avec cpt = {target}", kind="play", target=target,
              min_lost=None, answer=target,
              intro=(f"cpt vaut {init} au départ ; {who} (attendu : {exp}). Choisis l'entrelacement "
                     f"pour finir avec cpt = {target} exactement (clic sur une tâche, Espace = avancer, "
                     f"P = préempter)."),
              win=f"Bravo, cpt = {target} : {exp - target} incrémentation(s) perdue(s), comme demandé.",
              fail=(f"Raté, il fallait {target}. Rappel : une écriture cpt ← r0 d'une valeur lue avant "
                    f"les écritures des autres efface leur travail."))
    return lv


# Banner texts use the RichText markup of ui_common: {H|H} = name in the colour of
# task H on the drawing, **bold**, "- " = bullet. win/fail are the bullets shown
# under the verdict line built by the UI.
LEVELS = [
    dict(key="perte1", title="Défi 1 : perds une incrémentation !", n_tasks=2, n_incs=1, prot="none",
         min_lost=1, short="B lit, H fait tout son cpt++, B écrit → 6",
         intro=("**Objectif : finir avec** {cpt|cpt} **= 6** au lieu de 7 (perdre une incrémentation).\n"
                "- cpt++ = 3 micro-instructions ; chaque tâche a son propre r0 (sauvé dans son contexte)."),
         win=("- {H|H} et {B|B} ont lu cpt = 5 dans leur r0, puis chacune a écrit 6 (fig. 4.1).\n"
              "- cpt++ n'est pas atomique : c'est une **section critique** (§4.1)."),
         fail=("- Tu as exécuté les cpt++ l'un après l'autre.\n"
               "- Indice (fig. 4.1) : {B|B} fait r0 ← cpt, préempte, {H|H} fait tout son cpt++, "
               "puis {B|B} termine.")),
    dict(key="sem", title="Défi 2 : protège avec un sémaphore", n_tasks=2, n_incs=1, prot="sem",
         min_lost=None, short="la tâche préemptée bloque sur semTake → 7",
         intro=("**Essaie encore de perdre une incrémentation** : préempte au milieu de la section critique.\n"
                "- cpt++ est encadré par semTake / semGive ({sem|sémaphore} d'exclusion mutuelle)."),
         win=("- La tâche qui préempte au milieu de la section critique **bloque sur semTake** : "
              "l'autre termine.\n"
              "- Méthode la plus fine : seules les tâches qui veulent la ressource attendent (tab. 4.1).\n"
              "- Inutilisable dans une ISR : une ISR ne peut pas attendre (§4.2).")),
    dict(key="mask", title="Défi 3 : protège par masquage des interruptions", n_tasks=2, n_incs=1,
         prot="mask", min_lost=None, short="IT masquées : aucune préemption → 7",
         intro=("**Essaie de préempter pendant que les interruptions sont masquées.**\n"
                "- {mask|intLock()} avant cpt++, {mask|intUnlock()} après."),
         win=("- Sans interruption, ni tick ni IT : **pas de préemption**.\n"
              "- Seule méthode possible avec une ISR, mais la latence d'interruption de tout le "
              "système augmente.\n"
              "- Réservée aux sections de quelques instructions (tab. 4.1, §4.2).")),
    dict(key="trois", title="Niveau 2 : trois tâches", n_tasks=3, n_incs=1, prot="none", min_lost=2,
         short="les 3 lisent avant la 1re écriture → 6",
         intro="**Objectif : perdre DEUX incrémentations** (finir avec {cpt|cpt} = 6 au lieu de 8).",
         win=("- Les trois tâches ont lu la même valeur avant la première écriture.\n"
              "- Plus il y a de tâches, plus une section critique non protégée fait de dégâts (§4.1)."),
         fail=("- Pas assez de dégâts.\n"
               "- Indice : fais lire cpt (r0 ← cpt) aux trois tâches avant la première écriture.")),
    dict(key="trois_cpt", title="Niveau 2 bis : trois cpt++ chacune", n_tasks=2, n_incs=3, prot="none",
         min_lost=3, short="B lit tôt, H fait 3 cpt++, B écrit → ≤ 8",
         intro=("**Objectif : finir avec** {cpt|cpt} **≤ 8** au lieu de 11 (au moins 3 incrémentations perdues).\n"
                "- {H|H} et {B|B} font chacune 3 fois cpt++."),
         win=("- Une tâche préemptée longtemps entre lecture et écriture écrase avec une vieille valeur "
              "tout le travail fait par l'autre entre-temps (§4.1)."),
         fail=("- Pas assez.\n"
               "- Indice : {B|B} lit cpt, {H|H} fait plusieurs cpt++ complets, puis {B|B} écrit sa "
               "vieille valeur.")),
]


# ---------------- coverage cases (stable ids) ----------------

RANDOM_CASES = [
    ("imposed", "Entrelacement imposé : cpt final ?", "rejouer en comptant les écrasements"),
    ("minimum", "Pire cas : cpt final minimal ?", "init + 1 (une tâche à 1 cpt++), sinon init + 2"),
    ("lost", "Pire cas : incréments perdus au max ?", "total − 1, ou total − 2 si ≥ 2 cpt++ chacune"),
    ("play", "Atteindre une valeur cible de cpt", "lire tôt, écrire tard"),
]


def case_list():
    """Every case of the game: each course challenge, each kind of random challenge."""
    items = []
    for lv in LEVELS:
        num = lv["title"].split(" :")[0]
        items.append(dict(id="cours:" + lv["key"], group="Défis du cours", hidden=lv["title"],
                          full=f"{num} : {lv['short']}"))
    for kind, q, a in RANDOM_CASES:
        items.append(dict(id="alea:" + kind, group="Défis aléatoires", hidden=q, full=f"{q} → {a}"))
    return items


def case_of(lv):
    return "cours:" + lv["key"] if "key" in lv else "alea:" + lv["kind"]


def level_for(case_id, rng):
    """A fresh challenge of the given case (the course one, or a random draw of that kind)."""
    kind, name = case_id.split(":", 1)
    if kind == "cours":
        return dict(next(lv for lv in LEVELS if lv["key"] == name))
    return make_random_level(rng, name)


def pick_case(rng, items, status):
    """Draw a case id: never done or failed ones weigh 4; a done random kind weighs 1
    and a done course challenge is not drawn again."""
    ids = [it["id"] for it in items]
    weights = [(0 if i.startswith("cours:") else 1) if status.get(i) == "ok" else 4 for i in ids]
    return rng.choices(ids, weights)[0]


def check_markup(markup, palette=None):
    """Self-test helper: the banner markup renders without leftover braces and
    only uses colour keys of the palette."""
    palette = palette or PALETTE
    for m in _TOKEN.finditer(markup):
        key = m.group(1)
        assert key is None or key.startswith("#") or key in palette, (key, markup)
    for m in _TOKEN.finditer(markup):
        assert m.group(3) is None or "{" not in m.group(3), ("markup nested in bold", markup)
    plain = _TOKEN.sub("", markup)
    assert "{" not in plain and "}" not in plain and "**" not in plain, markup


# ======================================================================
# Self-test
# ======================================================================

def selftest():
    # Fig. 4.1: B reads 5, H does a whole cpt++, B finishes -> 6 instead of 7.
    s = replay(2, 1, "none", [1, 0, 0, 0, 1, 1])
    assert s.done() and s.cpt == 6 and s.lost() == 1, s.cpt
    # Sequential run -> correct result.
    assert replay(2, 1, "none", [0, 0, 0, 1, 1, 1]).cpt == 7
    assert explore_outcomes(2, 1, "none") == {6, 7}
    # Protection makes losing impossible, and never deadlocks.
    assert explore_outcomes(2, 1, "sem") == {7}
    assert explore_outcomes(2, 1, "mask") == {7}
    assert explore_outcomes(3, 1, "sem") == {8}
    # Blocking on semTake: B takes, H preempts and blocks, B gives -> H wakes up.
    s = RaceSim(2, 1, "sem")
    s.step(1)
    s.step(1)                    # B: take, load
    s.step(0)                    # H: take -> blocked
    assert s.blocked(0) and not s.can_run(0)[0]
    s.step(1); s.step(1); s.step(1)  # B: inc, store, give -> H unblocked
    assert not s.blocked(0) and s.sem_holder == 0
    # Masking forbids preemption.
    s = RaceSim(2, 1, "mask")
    s.step(1)
    assert not s.can_run(0)[0] and "masquées" in s.can_run(0)[1]
    # Level goals are reachable.
    for lv in LEVELS:
        outs = explore_outcomes(lv["n_tasks"], lv["n_incs"], lv["prot"])
        exp = INIT_CPT + len(TASK_NAMES[lv["n_tasks"]]) * lv["n_incs"]
        if lv["min_lost"]:
            assert exp - min(outs) >= lv["min_lost"], (lv["title"], outs)
        else:
            assert outs == {exp}, (lv["title"], outs)
    assert min(explore_outcomes(3, 1, "none")) == 6
    assert min(explore_outcomes(2, 3, "none")) == 7
    # random initial value and per-task number of increments
    assert replay(2, 1, "none", [1, 0, 0, 0, 1, 1], init=12).cpt == 13
    s = RaceSim(2, [1, 3], "none", init=0)
    assert s.expected() == 4 and len(s.programs[1]) == 9
    assert min(explore_outcomes(2, [1, 3], "none", 0)) == 1        # B's 3 increments erased
    assert min(explore_outcomes(2, [2, 2], "none", 0)) == 2
    assert explore_outcomes(2, [1, 2], "sem", 3) == {6}
    wit = explore_outcomes(2, [1, 3], "none", 0, witness=True)
    assert replay(2, [1, 3], "none", wit[1], init=0).cpt == 1
    assert describe_order(["H", "B"], [build_program("none", 1)] * 2, [1, 0])[0] == "B : r0 ← cpt"
    # 1000 random levels: every kind, varied parameters, answers consistent
    rng = random.Random(3)
    kinds, inits, incs, mins, lossy, imposed = set(), set(), set(), set(), 0, 0
    for _ in range(1000):
        lv = make_random_level(rng)
        kinds.add(lv["kind"])
        inits.add(lv["init"])
        incs.add(tuple(lv["n_incs"]))
        exp = lv["init"] + sum(lv["n_incs"])
        if lv["kind"] == "imposed":
            imposed += 1
            sim = replay(lv["n_tasks"], lv["n_incs"], "none", lv["order"], lv["init"])
            assert sim.done() and sim.cpt == lv["answer"]
            lossy += sim.lost() > 0
        elif lv["kind"] in ("minimum", "lost"):
            sim = replay(lv["n_tasks"], lv["n_incs"], "none", lv["order"], lv["init"])
            lo = exp - lv["answer"] if lv["kind"] == "lost" else lv["answer"]
            assert sim.done() and sim.cpt == lo
            # course rule: init + 1 if a task does a single cpt++, otherwise init + 2
            assert lo - lv["init"] == (1 if min(lv["n_incs"]) == 1 else 2), lv
            mins.add(lo - lv["init"])
        else:
            assert lv["target"] < exp and lv["target"] in explore_outcomes(
                lv["n_tasks"], lv["n_incs"], "none", lv["init"])
    assert kinds == {"imposed", "minimum", "lost", "play"}, kinds
    assert len(inits) == 21 and len(incs) >= 12 and mins == {1, 2}, (len(inits), incs, mins)
    assert 0.6 * imposed < lossy < imposed, (lossy, imposed)
    # coverage: every case enumerated once, drawable, banners well formed
    items = case_list()
    ids = [it["id"] for it in items]
    assert len(ids) == len(set(ids)) == len(LEVELS) + len(RANDOM_CASES), ids
    assert all(it["hidden"] and it["full"] and it["group"] for it in items)
    rng = random.Random(11)
    for cid in ids:
        for _ in range(5):
            lv = level_for(cid, rng)
            assert case_of(lv) == cid, (cid, lv.get("kind"))
            for markup in ui_texts(lv).values():
                check_markup(markup)
    for lv in LEVELS:
        for k in ("intro", "win", "fail"):
            check_markup(lv.get(k, ""))
    # the normal draw favours the cases never done or failed
    status = {i: "ok" for i in ids}
    status["alea:lost"] = "ko"
    draws = [pick_case(rng, items, status) for _ in range(600)]
    assert draws.count("alea:lost") > 0.45 * len(draws), draws.count("alea:lost")
    assert not any(d.startswith("cours:") for d in draws)
    status["alea:lost"] = "ok"
    status.pop("cours:mask")
    draws = [pick_case(rng, items, status) for _ in range(600)]
    assert draws.count("cours:mask") > 0.4 * len(draws)
    assert set(pick_case(rng, items, {}) for _ in range(800)) == set(ids)
    # persistence of the coverage (throwaway file)
    import tempfile
    from pathlib import Path
    cov = Coverage("course_cpt", items, lambda i: None)
    cov.path = Path(tempfile.mkdtemp()) / "cov.json"
    cov.status = {}
    cov.record("alea:play", False)
    cov.record("cours:sem", True)
    cov2 = Coverage("course_cpt", items, lambda i: None)
    cov2.path = cov.path
    cov2._load()
    assert cov2.status == {"alea:play": "ko", "cours:sem": "ok"} and len(cov2.todo()) == len(ids) - 1
    print("course_cpt selftest OK")
    return 0


# ======================================================================
# User interface (tkinter)
# ======================================================================

BG = "#fdfdfd"
PANEL = "#eef1f6"
INK = "#222"
OK_FG = "#1e8449"
KO_FG = "#c0392b"
TASK_COLORS = {"H": "#e74c3c", "M": "#27ae60", "B": "#2980b9"}
CPT_COLOR = "#d35400"
SEM_COLOR = "#1f618d"
MASK_COLOR = "#c0392b"
# colour keys of the banner markup: same colours as on the drawing
PALETTE = dict(TASK_COLORS, cpt=CPT_COLOR, sem=SEM_COLOR, mask=MASK_COLOR)
F_TITLE = ("Helvetica", 20, "bold")
F_TEXT = ("Helvetica", 13)
F_BIG = ("Helvetica", 26, "bold")
F_MED = ("Helvetica", 15, "bold")
F_BTN = ("Helvetica", 13, "bold")
F_SMALL = ("Helvetica", 11)
CANVAS_W, CANVAS_H = 920, 530
LIST_W = 36                      # coverage list width (characters)
SHORT = {"load": "lit", "inc": "r0++", "store": "écrit", "take": "Take", "give": "Give",
         "mask": "Lock", "unmask": "Unlock"}
_NAME = re.compile(r"\b([HMB])\b")


def tag(name):
    return "{%s|%s}" % (name, name)


def colorize(text):
    """Plain simulator text -> markup with every task name in its colour."""
    return _NAME.sub(lambda m: tag(m.group(1)), text)


def verdict(ok, head, bullets=""):
    """First line '✔ head' / '✘ head' in green / red, then the course bullets."""
    line = "{%s|%s %s}" % (OK_FG if ok else KO_FG, "✔" if ok else "✘", head)
    return line + ("\n" + bullets if bullets else "")


def ui_texts(lv):
    """Banner markup of a challenge: intro, answer, explanation (question kinds),
    win / fail bullets (play kinds). Course challenges carry theirs; random ones
    are built from their data, only with what the drawing does not show."""
    if "key" in lv:
        return dict(intro=lv["intro"], win=lv.get("win", ""), fail=lv.get("fail", ""))
    names = TASK_NAMES[lv["n_tasks"]]
    incs = lv["n_incs"]
    who = " · ".join(f"{tag(n)} : {k} × cpt++" for n, k in zip(names, incs))
    exp = lv["init"] + sum(incs)
    kind = lv["kind"]
    erase = ("- Une tâche qui écrit (cpt ← r0) une valeur lue AVANT l'écriture d'une autre efface "
             "le travail de l'autre (§4.1).")
    if kind == "imposed":
        steps = describe_order(names, [build_program("none", k) for k in incs], lv["order"])
        # no-break spaces keep each step on one line
        order = "   ".join(f"**{k + 1}.**\u00a0" + colorize(t).replace(" ", "\u00a0")
                           for k, t in enumerate(steps))
        lost = exp - lv["answer"]
        return dict(intro=(f"**Quelle est la valeur finale de** {tag('cpt')} **?** L'ordonnanceur impose cet "
                           f"ordre :\n{order}\n- {who}"),
                    answer=f"cpt = {lv['answer']}",
                    explain=(f"- {lost} incrémentation(s) perdue(s) : {exp} attendu sans perte.\n{erase}\n"
                             f"- L'entrelacement est rejoué sur le schéma."))
    if kind in ("minimum", "lost"):
        q = ("**Pire cas : plus petite valeur finale possible de** {cpt|cpt} **?**" if kind == "minimum" else
             "**Pire cas : combien d'incrémentations perdues au maximum ?**")
        rule = ("- Avec ≥ 2 cpt++ par tâche, pas moins de init + 2 : la dernière écriture vient d'une tâche "
                "qui a lu après au moins une écriture." if min(incs) >= 2 else
                "- Une tâche ne fait qu'un cpt++ : elle peut tout effacer sauf son propre incrément "
                "(init + 1).")
        return dict(intro=f"{q} (sans protection, tous entrelacements confondus)\n- {who}",
                    answer=(f"minimum = {lv['answer']}" if kind == "minimum" else
                            f"{lv['answer']} incrémentation(s) perdue(s) au pire"),
                    explain=("- Pire cas : une tâche lit cpt, est préemptée pendant que les autres font "
                             "tout leur travail, puis écrit sa vieille valeur + 1 (§4.1).\n" + rule +
                             "\n- Un entrelacement du pire cas est rejoué sur le schéma."))
    target = lv["target"]
    return dict(intro=f"**Objectif : finir avec** {tag('cpt')} **= {target}** ({exp} attendu sans perte).\n- {who}",
                win=f"- {exp - target} incrémentation(s) perdue(s), comme demandé (§4.1).",
                fail=f"- Il fallait {target}.\n{erase}")


class RaceApp:
    def __init__(self, root, cover_path=None):
        import tkinter as tk
        self.tk = tk
        self.root = root
        root.title("La course au compteur (SysTRe 4.1)")
        root.configure(bg=BG)
        self.cases = case_list()
        self.cov = Coverage("course_cpt", self.cases, self.pick_case)
        if cover_path:
            self.cov.path = cover_path
            self.cov._load()
        panel = self.cov.build(root)
        fit_panel(self.cov, LIST_W)
        panel.pack(side="right", fill="y")
        main = tk.Frame(root, bg=BG)
        main.pack(side="left", fill="both", expand=True)
        self.title = tk.Label(main, font=F_TITLE, bg=BG, fg=INK)
        self.title.pack(pady=(8, 0))
        self.intro = Banner(main, palette=PALETTE, font=F_TEXT, bg=BG, fg="#333", width=60, max_lines=6)
        self.intro.pack(fill="x", padx=10)
        self.canvas = tk.Canvas(main, width=CANVAS_W, height=CANVAS_H, bg=BG, highlightthickness=0)
        self.canvas.pack(padx=10, pady=2)
        self.qframe = tk.Frame(main, bg=BG)
        self.qframe.pack(padx=12)
        bar = tk.Frame(main, bg=BG)
        bar.pack(pady=4)

        def button(text, cmd, color):
            b = tk.Button(bar, text=text, command=cmd, font=F_BTN, bg=color, fg="white",
                          activebackground=color, relief="flat", padx=8, pady=3)
            b.pack(side="left", padx=4)
            return b

        self.b_adv = button("Avancer ▶", self.advance, "#27ae60")
        self.b_pre = button("Préempter ⇄", self.preempt, "#d35400")
        self.b_retry = button("Recommencer", self.start_level, "#7f8c8d")
        self.b_next = button("Défi suivant ▶", self.next_level, "#8e44ad")
        self.b_replay = button("Rejouer", self.replay_all, "#2c3e50")
        self.score_lbl = tk.Label(bar, font=F_MED, bg=BG, fg=INK)
        self.score_lbl.pack(side="left", padx=12)
        tk.Label(main, text="Clic sur une tâche = elle prend le processeur et avance · Espace = avancer · "
                 "P = préempter", font=F_SMALL, bg=BG, fg="#777").pack()
        self.msg = Banner(main, palette=PALETTE, font=F_TEXT, bg=BG, fg=INK, width=60, max_lines=7)
        self.msg.pack(fill="x", padx=10, pady=(2, 8))
        root.bind("<space>", lambda e: self.advance())
        root.bind("<p>", lambda e: self.preempt())
        root.bind("<P>", lambda e: self.preempt())
        self.replay_all()

    # ---------- game flow ----------
    def replay_all(self):
        self.cancel_anim()
        self.levels = [dict(lv) for lv in LEVELS]     # course levels first, then random ones
        self.rng = random.Random()
        self.level_idx = 0
        self.visited = 1
        self.score = 0
        self.passed = set()
        self.start_level()

    def pick_case(self, case_id):
        """Coverage panel: play this case now (a fresh draw for a random kind)."""
        self.cancel_anim()
        self.levels.insert(self.level_idx + 1, level_for(case_id, self.rng))
        self.level_idx += 1
        self.visited = max(self.visited, self.level_idx + 1)
        self.start_level()

    def start_level(self):
        self.cancel_anim()
        lv = self.levels[self.level_idx]
        self.lv = lv
        self.texts = ui_texts(lv)
        self.recorded = False
        self.sim = RaceSim(lv["n_tasks"], lv["n_incs"], lv["prot"], lv.get("init", INIT_CPT))
        self.current = self.sim.n_tasks - 1      # B starts, as in fig. 4.1
        self.over = False
        self.refused = 0
        self.question = lv.get("kind") in ("imposed", "minimum", "lost")
        if "key" in lv:
            k = next(i for i, x in enumerate(LEVELS) if x["key"] == lv["key"])
            where = f"(défi du cours {k + 1}/{len(LEVELS)})"
        else:
            where = "(défi aléatoire)"
        self.title.config(text=f"{lv['title']}   {where}")
        self.intro.set(self.texts["intro"])
        for w in self.qframe.winfo_children():
            w.destroy()
        if self.question:
            self.over = True                       # no manual stepping before the answer
            self.tk.Label(self.qframe, text="Ta réponse :", font=F_MED, bg=BG).pack(side="left")
            self.entry = self.tk.Entry(self.qframe, font=F_MED, width=6)
            self.entry.pack(side="left", padx=6)
            self.entry.bind("<Return>", lambda e: self.answer_question())
            self.entry.focus_set()
            self.tk.Button(self.qframe, text="Valider", font=F_BTN, bg="#27ae60", fg="white",
                           relief="flat", command=self.answer_question).pack(side="left")
            self.say("Réponds, puis l'entrelacement sera rejoué pas à pas.")
        else:
            self.say(f"{tag(self.sim.names[self.current])} est élue. À toi de jouer !")
        self.b_next.config(state="disabled")
        self.update_score()
        self.redraw()

    def record(self, ok):
        if not self.recorded:
            self.recorded = True
            self.cov.record(case_of(self.lv), ok)

    def answer_question(self):
        if not self.question or self.over is not True or getattr(self, "anim_id", None):
            return
        try:
            v = int(self.entry.get().strip())
        except ValueError:
            self.say("{%s|Entre un nombre entier.}" % KO_FG)
            return
        lv = self.lv
        ok = v == lv["answer"]
        if ok and self.level_idx not in self.passed:
            self.passed.add(self.level_idx)
            self.score += 1
        self.record(ok)
        self.question = False
        for w in self.qframe.winfo_children():
            w.destroy()
        t = self.texts
        head = ("Exact : " + t["answer"]) if ok else f"Réponse : {t['answer']} (tu as dit {v})"
        self.say(verdict(ok, head, t["explain"]))
        self.update_score()
        self.anim_order = list(lv["order"])
        self.anim_id = self.root.after(400, self.anim_step)

    def anim_step(self):
        self.anim_id = None
        if not self.anim_order:
            self.b_next.config(state="normal")
            return
        i = self.anim_order.pop(0)
        self.current = i
        self.sim.step(i)
        self.redraw()
        self.anim_id = self.root.after(350, self.anim_step)

    def cancel_anim(self):
        if getattr(self, "anim_id", None):
            self.root.after_cancel(self.anim_id)
        self.anim_id = None

    def next_level(self):
        self.level_idx += 1
        if self.level_idx >= len(self.levels):
            # favour the cases never done or failed
            self.levels.append(level_for(pick_case(self.rng, self.cases, self.cov.status), self.rng))
        self.visited = max(self.visited, self.level_idx + 1)
        self.start_level()

    def update_score(self):
        self.score_lbl.config(text=f"Score : {self.score} / {self.visited}")

    def say(self, markup, color=INK):
        self.msg.set(markup, fg=color)

    def switch_to_next_runnable(self, reason_prefix=""):
        sim = self.sim
        n = sim.n_tasks
        for d in range(1, n + 1):
            j = (self.current + d) % n
            if sim.can_run(j)[0]:
                self.current = j
                return True
        return False

    def advance(self):
        if self.over:
            return
        sim = self.sim
        ok, why = sim.can_run(self.current)
        if not ok:
            self.say("{%s|Impossible.} %s\n- Préempte (P) ou clique une autre tâche."
                     % (KO_FG, colorize(why)))
            return
        name = sim.names[self.current]
        sim.step(self.current)
        last = sim.history[-1]
        if last["blocked"]:
            self.switch_to_next_runnable()
            self.say(f"{tag(name)} **bloque sur semTake** ({{sem|sémaphore}} à 0) : l'ordonnanceur élit "
                     f"{tag(sim.names[self.current])}, qui détient le sémaphore.")
        elif sim.done():
            self.end_level()
        elif sim.finished(self.current):
            self.switch_to_next_runnable()
            self.say(f"{tag(name)} a fini ; {tag(sim.names[self.current])} est élue.")
        else:
            self.say(f"{tag(name)} : {last['text'].replace(chr(10), ' ')}")
        self.redraw()

    def preempt(self, target=None):
        if self.over:
            return False
        sim = self.sim
        if sim.masked_by is not None and sim.masked_by == self.current:
            self.refused += 1
            self.say("{%s|Préemption refusée.}\n- %s"
                     % (KO_FG, colorize(sim.can_run((self.current + 1) % sim.n_tasks)[1])))
            return False
        if target is None:
            old = self.current
            if not self.switch_to_next_runnable() or self.current == old:
                self.say("{%s|Aucune autre tâche ne peut s'exécuter.}" % KO_FG)
                return False
        else:
            ok, why = sim.can_run(target)
            if not ok:
                self.refused += 1
                self.say("{%s|Impossible.} %s" % (KO_FG, colorize(why)))
                return False
            self.current = target
        self.say(f"Préemption : {tag(sim.names[self.current])} prend le processeur.\n"
                 f"- Les registres de l'autre tâche (r0 compris) sont sauvés dans son contexte.")
        self.redraw()
        return True

    def click_task(self, i):
        if self.over:
            return
        if i == self.current:
            self.advance()
        elif self.preempt(i):
            self.advance()

    def end_level(self):
        self.over = True
        sim, lv, t = self.sim, self.lv, self.texts
        exp, lost = sim.expected(), sim.lost()
        if "target" in lv:
            success = sim.cpt == lv["target"]
            head = (f"cpt = {sim.cpt} : objectif atteint." if success else
                    f"cpt = {sim.cpt} : raté.")
        elif lv["min_lost"]:
            success = lost >= lv["min_lost"]
            head = (f"cpt = {sim.cpt} au lieu de {exp} : {lost} incrémentation(s) perdue(s)." if success
                    else f"cpt = {sim.cpt} : seulement {lost} incrémentation(s) perdue(s).")
        else:
            success = True
            extra = f" ({self.refused} préemption(s) refusée(s))" if self.refused else ""
            head = f"cpt = {sim.cpt} = {exp} : aucune incrémentation perdue{extra}."
        if success and self.level_idx not in self.passed:
            self.passed.add(self.level_idx)
            self.score += 1
        self.record(success)
        text = verdict(success, head, t["win"] if success else t["fail"])
        if self.level_idx + 1 == len(LEVELS) and "key" in lv:
            text += (f"\n**Fin des défis du cours : score {self.score}/{len(LEVELS)}.** « Défi suivant » "
                     f"= défis aléatoires (jamais faits ou ratés d'abord).")
        self.say(text)
        self.b_next.config(state="normal")
        self.update_score()

    # ---------- drawing ----------
    def redraw(self):
        c, sim = self.canvas, self.sim
        c.delete("all")
        row_h = 86
        y0 = 4
        n_prog = max(len(p) for p in sim.programs)
        for i, name in enumerate(sim.names):
            y = y0 + i * row_h
            tg = f"task{i}"
            done, blocked = sim.finished(i), sim.blocked(i)
            elected = (i == self.current and not self.over)
            fill = "#f8d7d7" if blocked else ("#e3e3e3" if done else PANEL)
            c.create_rectangle(8, y, CANVAS_W - 8, y + row_h - 8, fill=fill,
                               outline="#f1c40f" if elected else "#c8ccd4",
                               width=5 if elected else 1, tags=tg)
            c.create_oval(18, y + 9, 78, y + 69, fill=TASK_COLORS[name], outline="", tags=tg)
            c.create_text(48, y + 39, text=name, font=F_BIG, fill="white", tags=tg)
            status = ("BLOQUÉE" if blocked else "terminée" if done else
                      "élue (running)" if elected else "prête")
            scol = "#c0392b" if blocked else "#27ae60" if elected else "#555"
            c.create_text(90, y + 24, anchor="w", text=TASK_PRIO[name], font=F_SMALL, fill="#555", tags=tg)
            c.create_text(90, y + 50, anchor="w", text=status, font=("Helvetica", 13, "bold"),
                          fill=scol, tags=tg)
            reg = sim.regs[i]
            c.create_rectangle(215, y + 14, 325, y + 64, fill="white", outline="#888", tags=tg)
            c.create_text(270, y + 39, text=f"r0 = {'—' if reg is None else reg}", font=F_MED,
                          fill=TASK_COLORS[name], tags=tg)
            x0 = 340
            bw = min(110, (CANVAS_W - 16 - x0) / n_prog)
            for k, kind in enumerate(sim.programs[i]):
                x = x0 + k * bw
                if k < sim.pcs[i]:
                    f, tcol = "#a9dfbf", "#1e5631"
                elif k == sim.pcs[i]:
                    f, tcol = ("#f8c471" if elected else "#fdebd0"), INK
                else:
                    f, tcol = "white", "#999"
                c.create_rectangle(x + 2, y + 18, x + bw - 2, y + 60, fill=f, outline="#bbb", tags=tg)
                fs = 13 if bw >= 95 else 11 if bw >= 70 else 9
                label = LABELS[kind] if bw >= 58 else SHORT[kind]
                c.create_text(x + bw / 2, y + 39, text=label, font=("Helvetica", fs, "bold"),
                              fill=tcol, tags=tg)
            c.tag_bind(tg, "<Button-1>", lambda e, i=i: self.click_task(i))

        # shared state
        ys = y0 + sim.n_tasks * row_h + 4
        c.create_rectangle(8, ys, 330, ys + 76, fill="#fff5e6", outline="#e67e22", width=3)
        c.create_text(170, ys + 28, text=f"cpt = {sim.cpt}", font=F_BIG, fill=CPT_COLOR)
        c.create_text(170, ys + 60, text=f"(partagé ; attendu à la fin : {sim.expected()})",
                      font=F_SMALL, fill="#555")
        if sim.protection == "sem":
            holder = sim.names[sim.sem_holder] if sim.sem_holder is not None else "personne"
            queue = ", ".join(sim.names[j] for j in sim.sem_queue) or "vide"
            c.create_rectangle(350, ys, 760, ys + 76, fill="#eaf2fb", outline="#2980b9", width=3)
            c.create_text(555, ys + 26, text=f"sémaphore = {sim.sem}   (détenu par : {holder})",
                          font=F_MED, fill=SEM_COLOR)
            c.create_text(555, ys + 56, text=f"file d'attente : {queue}", font=F_TEXT,
                          fill="#c0392b" if sim.sem_queue else "#555")
        elif sim.protection == "mask":
            masked = sim.masked_by is not None
            txt = (f"IT MASQUÉES par {sim.names[sim.masked_by]} : pas de préemption"
                   if masked else "Interruptions autorisées")
            c.create_rectangle(350, ys, 860, ys + 76, fill="#fdecea" if masked else "#e9f7ef",
                               outline="#c0392b" if masked else "#27ae60", width=3)
            c.create_text(605, ys + 38, text=txt, font=F_MED, fill=MASK_COLOR if masked else "#1e8449")
        else:
            c.create_text(350, ys + 38, anchor="w", font=F_TEXT, fill="#555",
                          text="Aucune protection : section critique non protégée.")

        # timeline (frise)
        yf = ys + 92
        c.create_text(10, yf, anchor="w", text="Frise : ordre réel d'exécution", font=F_MED, fill=INK)
        total = sum(len(p) for p in sim.programs) + sim.n_tasks
        x0 = 70
        cw = min(100, (CANVAS_W - x0 - 10) / max(total, 1))
        lane_h = 40
        for i, name in enumerate(sim.names):
            yl = yf + 18 + i * lane_h
            c.create_text(35, yl + lane_h / 2, text=name, font=F_MED, fill=TASK_COLORS[name])
            c.create_line(x0, yl + lane_h, CANVAS_W - 10, yl + lane_h, fill="#ddd")
        ycpt = yf + 18 + sim.n_tasks * lane_h
        c.config(height=min(CANVAS_H, ycpt + 34))      # no empty band with two tasks
        c.create_text(35, ycpt + 15, text="cpt", font=F_MED, fill=CPT_COLOR)
        fs = 10 if cw >= 70 else 8
        for s, h in enumerate(sim.history):
            x = x0 + s * cw
            yl = yf + 18 + h["task"] * lane_h
            col = TASK_COLORS[sim.names[h["task"]]]
            c.create_rectangle(x + 1, yl + 2, x + cw - 1, yl + lane_h - 2,
                               fill="#f5b7b1" if h["blocked"] else "white", outline=col, width=2)
            text = h["text"]
            if cw < 52:                     # narrow cells: short label + value
                text = SHORT[h["kind"]] + ("\n" + text.split("\n")[1] if "(=" in text else "")
            c.create_text(x + cw / 2, yl + lane_h / 2, text=text, font=("Helvetica", fs), fill=INK)
            c.create_text(x + cw / 2, ycpt + 15, text=str(h["cpt"]), font=("Helvetica", 12, "bold"),
                          fill=CPT_COLOR if h["kind"] == "store" else "#aaa")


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


def smoke(hold_ms=500):
    """Open the window, play through the coverage panel, check the window size."""
    import tempfile
    import tkinter as tk
    from pathlib import Path
    root = tk.Tk()
    app = RaceApp(root, cover_path=Path(tempfile.mkdtemp()) / "cov.json")
    root.update()
    app.cov._toggle()                         # open the panel
    root.update()
    for i in (1, 0, 0, 0, 1, 1):              # fig. 4.1: lose one increment
        app.click_task(i)
    assert app.over and app.sim.cpt == 6 and app.cov.status["cours:perte1"] == "ok"
    # double-click on the "imposed interleaving" case
    row = app.cov._row_ids.index("alea:imposed")
    app.cov.listbox.selection_clear(0, "end")
    app.cov.listbox.selection_set(row)
    app.cov._clicked()
    assert app.lv["kind"] == "imposed" and app.level_idx == 1
    app.entry.insert(0, str(app.lv["answer"] + 1))
    app.answer_question()
    assert app.cov.status["alea:imposed"] == "ko"
    root.update()
    w, h = root.winfo_width(), root.winfo_height()
    print(f"course_cpt smoke: window {w}x{h} with the panel open")
    assert w <= 1280 and h <= 1040, (w, h)
    root.after(hold_ms, root.destroy)
    root.mainloop()
    return 0


def main():
    import tkinter as tk
    root = tk.Tk()
    RaceApp(root)
    root.mainloop()


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    if "--smoke" in sys.argv:
        hold = next((int(a.split("=")[1]) for a in sys.argv if a.startswith("--hold=")), 500)
        sys.exit(smoke(hold))
    main()
