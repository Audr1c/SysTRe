#!/usr/bin/env python3
"""Le graphe d'allocation: deadlock detection game (course section 4.5, fig. 4.4).

A sequence of events ("A prend SPI", "J demande MEM", ...) is played; the
bipartite allocation graph is drawn (tasks = circles, resources = rectangles,
resource -> task = allocated, task -> resource = waiting). Before the events,
the player says whether the acquisition plans CAN deadlock (for some
interleaving); then, at given instants, whether there IS a deadlock now and,
if so, clicks the nodes of the cycle. For a deadlocked scenario, the player
then picks which Coffman condition to break and how; a re-simulation with a
global acquisition order shows that the deadlock disappears.

Random scenarios mix: 2-4 tasks, 3-5 resources, 1-3 resources per task,
crossed acquisition orders that do not deadlock in the drawn interleaving,
guard locks (crossed order that can never deadlock), long waiting chains
without a cycle, tasks that release then re-take a resource, and useless
steps after the deadlock.

Run:  python3 interblocage.py            (game)
      python3 interblocage.py --selftest (logic tests, no window)
      python3 interblocage.py --smoke    (play a scenario and the coverage panel, then
                                          quit; --hold=MS keeps the window open)
"""
import math
import random
import re
import sys
from collections import deque

from ui_common import Coverage, RichText

# ======================================================================
# Logic (no tkinter here)
# ======================================================================


def tnode(t):
    return "T:" + t


def rnode(r):
    return "R:" + r


def is_release(step):
    """A plan step is a resource name (acquire) or '-NAME' (release NAME)."""
    return step.startswith("-")


def step_text(step):
    return f"libère {step[1:]}" if is_release(step) else step


class Alloc:
    """Single-instance resources; a task waits for at most one resource."""

    def __init__(self, tasks, resources):
        self.tasks = list(tasks)
        self.resources = list(resources)
        self.holder = {r: None for r in resources}
        self.waiting = {t: None for t in tasks}
        self.queue = {r: [] for r in resources}

    def copy(self):
        c = Alloc(self.tasks, self.resources)
        c.holder = dict(self.holder)
        c.waiting = dict(self.waiting)
        c.queue = {r: list(q) for r, q in self.queue.items()}
        return c

    def held_by(self, t):
        return [r for r in self.resources if self.holder[r] == t]

    def request(self, t, r):
        """Returns (text, granted)."""
        if self.holder[r] is None:
            self.holder[r] = t
            return f"{t} prend {r}", True
        self.waiting[t] = r
        self.queue[r].append(t)
        return f"{t} demande {r}", False

    def release(self, r):
        """Free r; hand it to the first waiting task. Returns that task or None."""
        self.holder[r] = None
        if self.queue[r]:
            u = self.queue[r].pop(0)
            self.holder[r] = u
            self.waiting[u] = None
            return u
        return None

    def release_all(self, t):
        """Release every resource held by t; returns (text, [granted tasks])."""
        rel = self.held_by(t)
        granted, extra = [], []
        for r in rel:
            u = self.release(r)
            if u:
                granted.append(u)
                extra.append(f"{r} attribuée à {u}")
        text = f"{t} termine et libère {' et '.join(rel)}" if rel else f"{t} termine"
        if extra:
            text += " → " + ", ".join(extra)
        return text, granted

    def successor(self, node):
        kind, name = node.split(":", 1)
        if kind == "T":
            r = self.waiting[name]
            return rnode(r) if r else None
        h = self.holder[name]
        return tnode(h) if h else None

    def edges(self):
        """(src, dst, kind) with kind 'alloc' (R->T) or 'wait' (T->R)."""
        out = [(rnode(r), tnode(t), "alloc") for r, t in self.holder.items() if t]
        out += [(tnode(t), rnode(r), "wait") for t, r in self.waiting.items() if r]
        return out

    def n_waiting(self):
        return sum(1 for r in self.waiting.values() if r)


def find_cycle(alloc):
    """Nodes of a cycle (list, in order, starting with a task) or []."""
    for t in alloc.tasks:
        path, seen = [], {}
        node = tnode(t)
        while node is not None and node not in seen:
            seen[node] = len(path)
            path.append(node)
            node = alloc.successor(node)
        if node is not None:
            cyc = path[seen[node]:]
            k = next(i for i, n in enumerate(cyc) if n.startswith("T:"))
            return cyc[k:] + cyc[:k]
    return []


def is_cycle(alloc, nodes):
    """True if the set of nodes is exactly one cycle of the graph (any cycle,
    there may be several disjoint ones)."""
    nodes = set(nodes)
    if not nodes:
        return False
    start = next(iter(nodes))
    seen, node = [], start
    while node in nodes and node not in seen:
        seen.append(node)
        node = alloc.successor(node)
    return node == start and set(seen) == nodes


def longest_wait_chain(alloc):
    """Number of waiting tasks in the longest chain T -> R -> T -> ... (no cycle)."""
    best = 0
    for t in alloc.tasks:
        n, node, seen = 0, tnode(t), set()
        while node is not None and node not in seen:
            seen.add(node)
            if node.startswith("T:") and alloc.waiting[node[2:]]:
                n += 1
            node = alloc.successor(node)
        best = max(best, n)
    return best


def find_cycle_from(alloc, nodes):
    """The cycle through the given nodes, ordered from one of its tasks (or [])."""
    tasks = sorted(n for n in nodes if n.startswith("T:"))
    if not tasks or not is_cycle(alloc, nodes):
        return []
    out, node = [], tasks[0]
    while node not in out:
        out.append(node)
        node = alloc.successor(node)
    return out


def describe_cycle(cyc):
    """'A →MEM→ J →SD→ M →SPI→ A' like the caption of fig. 4.4."""
    out = cyc[0][2:]
    for i in range(1, len(cyc), 2):
        nxt = cyc[(i + 1) % len(cyc)]
        out += f" →{cyc[i][2:]}→ {nxt[2:]}"
    return out


def explain_no_cycle(alloc):
    """Why there is no deadlock: each waiting chain ends on a task that waits for nothing."""
    parts = []
    for t in alloc.tasks:
        if alloc.waiting[t]:
            chain, node = [t], alloc.successor(tnode(t))
            while node is not None:
                chain.append(node[2:])
                node = alloc.successor(node)
            end = chain[-1]
            parts.append(" → ".join(chain) + f" : {end} n'attend rien, elle avancera et libérera ses ressources")
    if not parts:
        return "Aucune tâche n'attend : pas d'arc tâche → ressource, donc pas de cycle."
    return "Pas de cycle. " + " ; ".join(parts) + "."


class PlanRun:
    """Each task runs its plan: acquire a resource (keeping the previous ones:
    hold and wait) or release one ('-R'), then releases everything it holds."""

    def __init__(self, plans, resources):
        self.plans = {t: list(p) for t, p in plans.items()}
        self.alloc = Alloc(list(plans), resources)
        self.progress = {t: 0 for t in plans}
        self.done = set()

    def copy(self):
        c = PlanRun.__new__(PlanRun)
        c.plans = self.plans
        c.alloc = self.alloc.copy()
        c.progress = dict(self.progress)
        c.done = set(self.done)
        return c

    def key(self):
        a = self.alloc
        return (tuple(self.progress[t] for t in a.tasks), tuple(a.holder[r] for r in a.resources),
                tuple(a.waiting[t] for t in a.tasks), tuple(tuple(a.queue[r]) for r in a.resources),
                tuple(sorted(self.done)))

    def can_act(self, t):
        return t not in self.done and self.alloc.waiting[t] is None

    def actable(self):
        return [t for t in self.alloc.tasks if self.can_act(t)]

    def act(self, t):
        if not self.can_act(t):
            raise ValueError(f"{t} ne peut pas agir")
        plan = self.plans[t]
        if self.progress[t] < len(plan):
            step = plan[self.progress[t]]
            if is_release(step):
                r = step[1:]
                u = self.alloc.release(r)
                self.progress[t] += 1
                text = f"{t} libère {r}"
                if u:
                    self.progress[u] += 1
                    text += f" → {r} attribuée à {u}"
                return text
            text, ok = self.alloc.request(t, step)
            if ok:
                self.progress[t] += 1
            return text
        text, granted = self.alloc.release_all(t)
        for u in granted:
            self.progress[u] += 1
        self.done.add(t)
        return text

    def all_done(self):
        return len(self.done) == len(self.plans)


def run_schedule(plans, resources, schedule):
    """Play a schedule; returns [(text, alloc snapshot)]."""
    pr = PlanRun(plans, resources)
    out = []
    for t in schedule:
        out.append((pr.act(t), pr.alloc.copy()))
    return out


def run_round_robin(plans, resources, order=None, limit=80):
    """Automatic round robin; returns (events, deadlocked)."""
    pr = PlanRun(plans, resources)
    order = list(dict.fromkeys(list(order or []) + list(plans)))
    out, i = [], 0
    while not pr.all_done() and len(out) < limit:
        if not any(pr.can_act(t) for t in order):
            return out, True
        t = None
        for d in range(len(order)):
            cand = order[(i + d) % len(order)]
            if pr.can_act(cand):
                t = cand
                i = (order.index(cand) + 1) % len(order)
                break
        out.append((pr.act(t), pr.alloc.copy()))
    return out, False


def explore_plans(plans, resources):
    """Every interleaving of the plans. Returns (can_deadlock, witness schedule
    (shortest one reaching a cycle, or None), number of states)."""
    start = PlanRun(plans, resources)
    parent = {start.key(): None}
    q = deque([start])
    while q:
        pr = q.popleft()
        k = pr.key()
        if find_cycle(pr.alloc):
            sched = []
            while parent[k] is not None:
                k, t = parent[k]
                sched.append(t)
            return True, sched[::-1], len(parent)
        for t in pr.actable():
            c = pr.copy()
            c.act(t)
            ck = c.key()
            if ck not in parent:
                parent[ck] = (k, t)
                q.append(c)
    return False, None, len(parent)


def order_edges(plans):
    """Acquisition-order graph: (a, b, task) when task requests b while holding a."""
    out = []
    for t, plan in plans.items():
        held = []
        for step in plan:
            if is_release(step):
                if step[1:] in held:
                    held.remove(step[1:])
            else:
                out += [(a, step, t) for a in held]
                held.append(step)
    return out


def order_cycle(plans):
    """A cycle of resources in the acquisition-order graph (crossed orders), or []."""
    succ = {}
    for a, b, _ in order_edges(plans):
        succ.setdefault(a, set()).add(b)
    color = {}

    def dfs(u, path):
        color[u] = 1
        path.append(u)
        for v in sorted(succ.get(u, ())):
            if color.get(v) == 1:
                return path[path.index(v):]
            if v not in color:
                c = dfs(v, path)
                if c:
                    return c
        color[u] = 2
        path.pop()
        return []

    for u in sorted(succ):
        if u not in color:
            c = dfs(u, [])
            if c:
                return c
    return []


def explain_potential(plans, resources):
    """(can_deadlock, explanation) for « cet ordre d'acquisition PEUT-il interbloquer ? »."""
    can, witness, n = explore_plans(plans, resources)
    cyc = order_cycle(plans)
    if can:
        ev = run_schedule(plans, resources, witness)
        steps = ", ".join(t for t, _ in ev)
        return True, ("Oui : les ordres d'acquisition se croisent (" + " → ".join(cyc + cyc[:1]) +
                      ") et un entrelacement mène au cycle, par exemple : " + steps + ".")
    if cyc:
        return False, ("Non, piège : les ordres se croisent (" + " → ".join(cyc + cyc[:1]) +
                       "), condition NÉCESSAIRE de l'attente circulaire, mais aucun des "
                       f"{n} états atteignables ne contient de cycle (par exemple une ressource "
                       "« garde » prise d'abord par toutes ces tâches les sérialise).")
    return False, ("Non : toutes les tâches respectent un même ordre d'acquisition, l'attente "
                   "circulaire est impossible quel que soit l'entrelacement.")


def apply_global_order(plans, order):
    """Acquire every needed resource following the global order, release at the end."""
    rank = {r: k for k, r in enumerate(order)}
    return {t: sorted(dict.fromkeys(s for s in p if not is_release(s)), key=rank.__getitem__)
            for t, p in plans.items()}


def plans_text(plans):
    return " ; ".join(f"{t} : {' puis '.join(step_text(s) for s in p)}" for t, p in plans.items())


def course_scenarios():
    res = ["SPI", "MEM", "SD"]
    plans = {"A": ["SPI", "MEM"], "J": ["MEM", "SD"], "M": ["SD", "SPI"]}
    phil = [f"P{i}" for i in range(1, 6)]
    sticks = [f"b{i}" for i in range(1, 6)]
    phil_plans = {p: [sticks[i], sticks[(i + 1) % 5]] for i, p in enumerate(phil)}
    return [
        dict(key="fig44_1", title="Scénario 1 du cours (fig. 4.4)", layout="rows", resources=res, plans=plans,
             schedule=["A", "J", "M", "A", "J", "M"], order=res, kind="course",
             story=("A (acquisition) utilise le bus SPI puis la mémoire partagée MEM ; J (journalisation) "
                    "MEM puis la carte SD ; M (mise à jour) SD puis SPI. Chacune garde la première "
                    "ressource pendant qu'elle demande la seconde."),
             order_text="toujours SPI avant MEM avant SD"),
        dict(key="fig44_2", title="Scénario 2 du cours (fig. 4.4)", layout="rows", resources=res, plans=plans,
             schedule=["A", "A", "J", "M", "M"], order=res, kind="course",
             story="Mêmes tâches, autre entrelacement.", order_text="toujours SPI avant MEM avant SD"),
        dict(key="philo", title="Le dîner des philosophes (4.5.3)", layout="ring", resources=sticks, plans=phil_plans,
             schedule=phil + phil, order=sticks, kind="course",
             story=("5 philosophes, 5 baguettes (b1…b5), une entre chaque paire de voisins ; il faut les "
                    "deux baguettes voisines pour manger. Chacun prend d'abord la baguette de gauche."),
             order_text="numéroter les baguettes et prendre toujours la plus petite d'abord"),
    ]


RES_POOL = ["SPI", "MEM", "SD", "UART", "CAN", "I2C"]
DEAD_KINDS = ["circular", "circular", "retake", "random"]
SAFE_KINDS = ["trap", "trap", "gate", "chain", "ordered", "retake"]


def _random_plan(rng, res, kmin=1, kmax=3):
    return rng.sample(res, rng.randint(kmin, min(kmax, len(res))))


def _make_plans(rng, kind):
    """Plans for a scenario kind; returns (tasks, resources, plans, tags)."""
    n = rng.randint(2, 4)
    m = rng.randint(3, 5)
    if kind == "chain":
        n = rng.randint(3, 4)
        m = rng.randint(max(3, n), 5)
    tasks = [f"T{i + 1}" for i in range(n)]
    res = rng.sample(RES_POOL, m)
    plans, tags = {}, set()
    if kind in ("circular", "trap"):
        L = rng.randint(2, min(n, m))
        ring_t, ring_r = rng.sample(tasks, L), rng.sample(res, L)
        for i, t in enumerate(ring_t):
            p = [ring_r[i], ring_r[(i + 1) % L]]
            spare = [r for r in res if r not in p]
            if spare and rng.random() < 0.3:
                p.insert(rng.choice([0, 2]), rng.choice(spare))
            plans[t] = p
    elif kind == "gate":
        g, a, b = rng.sample(res, 3)
        t1, t2 = rng.sample(tasks, 2)
        plans[t1], plans[t2] = [g, a, b], [g, b, a]
        tags.add("gate")
    elif kind == "chain":
        chain = tasks[:]
        rng.shuffle(chain)
        rr = rng.sample(res, len(chain))
        for i, t in enumerate(chain[:-1]):
            plans[t] = [rr[i], rr[i + 1]]
        last = [rr[-1]] + [r for r in res if r not in rr][:rng.randint(0, 1)]
        plans[chain[-1]] = last
        tags.add("chain")
    elif kind == "ordered":
        rank = {r: k for k, r in enumerate(res)}
        for t in tasks:
            plans[t] = sorted(_random_plan(rng, res), key=rank.__getitem__)
    for t in tasks:
        if t not in plans:
            if kind in ("chain", "gate", "ordered"):
                # keep the extra tasks consistent with a global order
                rank = {r: k for k, r in enumerate(res)}
                plans[t] = sorted(_random_plan(rng, res, 1, 2), key=rank.__getitem__)
                if kind == "gate":
                    g = plans[next(iter(plans))][0]
                    plans[t] = [r for r in plans[t] if r != g] or [g]
            else:
                plans[t] = _random_plan(rng, res)
    if kind == "retake" or (kind in ("random", "circular") and rng.random() < 0.25):
        cands = [t for t in tasks if 2 <= len(plans[t]) <= 3]
        if cands:
            t = rng.choice(cands)
            p = plans[t]
            # take x, release x, take y (and z), take x again while holding y
            plans[t] = [p[0], "-" + p[0]] + p[1:] + [p[0]]
            tags.add("retake")
    plans = {t: plans[t] for t in tasks}
    return tasks, res, plans, tags


def _walk(rng, plans, res, stop_on_cycle, max_len):
    pr = PlanRun(plans, res)
    sched, first_cycle = [], None
    while not pr.all_done() and len(sched) < max_len:
        act = pr.actable()
        if not act:
            break
        if stop_on_cycle and first_cycle is not None:
            break
        sched.append(rng.choice(act))
        pr.act(sched[-1])
        if first_cycle is None and find_cycle(pr.alloc):
            first_cycle = len(sched) - 1
    return sched, first_cycle, pr


def _chain_schedule(rng, plans, res):
    """Build the chain T1 -> R -> T2 -> R -> ... -> Tk (which progresses)."""
    chain_tasks = [t for t, p in plans.items() if len(p) == 2]
    # order the chain: the task holding the resource someone else wants comes later
    first_of = {p[0]: t for t, p in plans.items()}
    start = next(t for t in chain_tasks if plans[t][0] not in
                 [p[1] for p in plans.values() if len(p) > 1])
    order, t = [start], start
    while len(plans[t]) > 1 and plans[t][1] in first_of and first_of[plans[t][1]] not in order:
        t = first_of[plans[t][1]]
        order.append(t)
    sched = order[::-1] + order[:-1]          # everyone takes its first resource, then requests
    pr = PlanRun(plans, res)
    for t in sched:
        pr.act(t)
    ask = len(sched) - 1
    return sched, ask


def random_scenario(rng, want_dead=None):
    """Random scenario, deadlocked with probability 1/2 at the last question."""
    if want_dead is None:
        want_dead = rng.random() < 0.5
    want_extra = want_dead and rng.random() < 0.35
    for _ in range(2000):
        kind = rng.choice(DEAD_KINDS if want_dead else SAFE_KINDS)
        tasks, res, plans, tags = _make_plans(rng, kind)
        can, witness, _ = explore_plans(plans, res)
        cyc = order_cycle(plans)
        if want_dead and not can:
            continue
        if kind == "trap" and not can:
            continue
        if kind == "gate" and (can or not cyc):
            continue
        extra = 0
        ask = None
        if kind == "chain":
            if can:
                continue
            sched, ask = _chain_schedule(rng, plans, res)
            pr = PlanRun(plans, res)
            for t in sched:
                pr.act(t)
            if longest_wait_chain(pr.alloc) < 2:
                continue
            # sometimes keep going after the chain instant
            if rng.random() < 0.5:
                pr2 = PlanRun(plans, res)
                for t in sched:
                    pr2.act(t)
                for _ in range(rng.randint(1, 4)):
                    if not pr2.actable():
                        break
                    t = rng.choice(pr2.actable())
                    pr2.act(t)
                    sched.append(t)
        elif want_dead:
            for _ in range(40):
                sched, fc, pr = _walk(rng, plans, res, True, 14)
                if fc is not None:
                    break
            else:
                sched, fc = list(witness), len(witness) - 1
                pr = PlanRun(plans, res)
                for t in sched:
                    pr.act(t)
            # useless steps: the tasks outside the cycle keep going
            if want_extra:
                if not pr.actable():
                    continue          # nobody left to act: draw another scenario
                for _ in range(rng.randint(1, 3)):
                    if not pr.actable():
                        break
                    t = rng.choice(pr.actable())
                    pr.act(t)
                    sched.append(t)
                    extra += 1
            ask = fc
        else:
            ok = False
            for _ in range(40):
                L = rng.randint(4, 14)
                sched, fc, pr = _walk(rng, plans, res, True, L)
                if fc is None and len(sched) >= 4:
                    ok = True
                    break
            if not ok:
                continue
        if len(sched) < 4:
            continue
        if extra:
            tags.add("extra")
        # question instants: the last event, sometimes an earlier one too
        last = len(sched) - 1
        ask_at = {last}
        if ask is not None and ask != last:
            ask_at.add(ask if not want_dead else max(1, ask - rng.randint(1, 2)))
        if rng.random() < 0.5 and last >= 3:
            ask_at.add(rng.randint(2, last - 1))
        if want_dead:
            # never ask at an instant after the cycle except the last one
            ev = run_schedule(plans, res, sched)
            first = next(i for i, (_, a) in enumerate(ev) if find_cycle(a))
            ask_at = {i for i in ask_at if i < first or i == last}
        ask_at = sorted(ask_at)
        rank = {r: k for k, r in enumerate(res)}
        order = sorted(res, key=rank.__getitem__)
        if kind == "trap":
            tags.add("trap")
        return dict(title="Scénario aléatoire", layout="rows", resources=res, plans=plans,
                    schedule=sched, order=order, ask_at=ask_at, kind=kind, tags=tags,
                    story="Plans (ressources à un exemplaire) — " + plans_text(plans),
                    order_text="toujours " + " avant ".join(order))
    raise RuntimeError("no scenario found")


COFFMAN = [
    ("excl", "1. Exclusion mutuelle"),
    ("hold", "2. Détention et attente"),
    ("nopre", "3. Pas de préemption"),
    ("circ", "4. Attente circulaire"),
]
METHODS = [
    ("order", "Imposer un ordre global d'acquisition"),
    ("atonce", "Acquérir toutes les ressources d'un coup"),
    ("timeout", "semTake(s, timeout), relâcher et recommencer"),
    ("ceiling", "Protocole à plafond de priorité (OCPP/ICPP)"),
    ("prio", "Donner une priorité plus haute à une tâche"),
]
GOOD_PAIRS = {("circ", "order"), ("hold", "atonce"), ("nopre", "timeout")}


def judge_condition(cond):
    """(ok, explanation) for the Coffman condition the player wants to break."""
    if cond == "excl":
        return False, ("Impossible à casser ici : SPI, MEM ou une baguette ne se partagent pas ; "
                       "supprimer le sémaphore d'exclusion corromprait les données.")
    return True, {"hold": "Oui : casser la détention et l'attente.",
                  "nopre": "Oui : autoriser la préemption des ressources.",
                  "circ": "Oui, c'est la solution la plus utilisée et celle attendue au DS."}[cond]


def judge_method(cond, method):
    if (cond, method) in GOOD_PAIRS:
        notes = {"order": "Ordre global : « modifier deux lignes de code ».",
                 "atonce": "Ou n'en détenir qu'une à la fois (fusionner deux sémaphores en un seul).",
                 "timeout": "Attention au risque de livelock (tout le monde relâche et recommence)."}
        return True, "Bien vu. " + notes[method]
    if method == "ceiling":
        return True, ("Valide aussi : le protocole à plafond de priorité rend l'interblocage impossible "
                      "sur monoprocesseur (chapitre 8), même si ce n'est pas la façon directe de casser "
                      "cette condition.")
    if method == "prio":
        return False, "Changer une priorité ne change rien : le cycle d'attente reste possible."
    good = {"circ": "ordre global", "hold": "tout acquérir d'un coup", "nopre": "délai maximal (timeout)"}
    return False, f"Ça ne casse pas cette condition. Pour elle, le cours propose : {good[cond]}."


# ---------------- coverage cases (stable ids) ----------------

# (case id, group, question, answer, test on a random scenario or None)
CASES = [
    ("cours:fig44_1", "Scénarios du cours", "Fig. 4.4, scénario 1 : interblocage ?", "oui, cycle A-J-M", None),
    ("cours:fig44_2", "Scénarios du cours", "Fig. 4.4, scénario 2 : interblocage ?", "non, A n'attend rien", None),
    ("cours:philo", "Scénarios du cours", "Dîner des philosophes : interblocage ?", "oui, cycle des 5", None),
    ("alea:dead", "Scénarios aléatoires", "Interblocage : trouve le cycle", "suivre tâche → ressource → tâche",
     lambda sc: sc_dead(sc)),
    ("alea:trap", "Scénarios aléatoires", "Piège : ordres croisés, entrelacement sûr",
     "condition nécessaire ≠ interblocage", lambda sc: sc["kind"] == "trap"),
    ("alea:gate", "Scénarios aléatoires", "Verrou de garde", "la garde sérialise : jamais de cycle",
     lambda sc: "gate" in sc["tags"]),
    ("alea:chain", "Scénarios aléatoires", "Longue chaîne d'attente", "finit sur une tâche libre : pas de cycle",
     lambda sc: sc["kind"] == "chain"),
    ("alea:ordered", "Scénarios aléatoires", "Même ordre d'acquisition partout", "pas d'attente circulaire",
     lambda sc: sc["kind"] == "ordered"),
    ("alea:retake", "Scénarios aléatoires", "Libère puis reprend une ressource",
     "reprendre en détenant une autre = ordre croisé", lambda sc: "retake" in sc["tags"]),
    ("q:potential", "Questions", "« Ces plans PEUVENT-ils interbloquer ? »",
     "ordre croisé ET un entrelacement qui boucle", lambda sc: True),
    ("q:mid", "Questions", "Question en cours d'exécution", "le graphe à CET instant",
     lambda sc: len(sc["ask_at"]) > 1),
    ("q:coffman", "Questions", "Défi Coffman : quelle condition casser ?", "attente circulaire → ordre global",
     lambda sc: sc_dead(sc)),
]


def sc_dead(sc):
    """True if the scenario ends deadlocked at its last question."""
    ev = run_schedule(sc["plans"], sc["resources"], sc["schedule"])
    ask_at = sc.get("ask_at") or list(range(len(ev)))
    return bool(find_cycle(ev[ask_at[-1]][1]))


def case_list():
    return [dict(id=cid, group=g, hidden=q, full=f"{q} → {a}") for cid, g, q, a, _ in CASES]


def scenario_for(case_id, rng, tries=400):
    """A scenario of the given case: the course one, or a random draw of that type."""
    cid, _, _, _, test = next(c for c in CASES if c[0] == case_id)
    if test is None:
        return next(dict(sc) for sc in course_scenarios() if "cours:" + sc["key"] == cid)
    want = True if case_id in ("alea:dead", "q:coffman") else (
        False if case_id in ("alea:trap", "alea:gate", "alea:chain", "alea:ordered") else None)
    for _ in range(tries):
        sc = random_scenario(rng, want)
        if test(sc):
            return sc
    raise RuntimeError(f"no scenario for {case_id}")


def scenario_cases(sc):
    """Case ids whose answer is the reading of this scenario's graph."""
    if "key" in sc:
        return ["cours:" + sc["key"]]
    out = ["alea:dead" if sc_dead(sc) else "alea:" + sc["kind"]]
    if "retake" in sc["tags"] and "alea:retake" not in out:
        out.append("alea:retake")
    return out


def pick_case(rng, items, status):
    """Draw a case id: never done or failed ones weigh 4; a done random kind weighs 1
    and a done course scenario is not drawn again."""
    ids = [it["id"] for it in items]
    weights = [(0 if i.startswith("cours:") else 1) if status.get(i) == "ok" else 4 for i in ids]
    return rng.choices(ids, weights)[0]


# ======================================================================
# Self-test
# ======================================================================

def scenario_stats(sc):
    """Facts about a scenario used by the self-test."""
    ev = run_schedule(sc["plans"], sc["resources"], sc["schedule"])
    ask_at = sc.get("ask_at") or list(range(len(ev)))
    dead_final = bool(find_cycle(ev[ask_at[-1]][1]))
    can, _, _ = explore_plans(sc["plans"], sc["resources"])
    first = next((i for i, (_, a) in enumerate(ev) if find_cycle(a)), None)
    chain = max(longest_wait_chain(ev[i][1]) for i in ask_at if not find_cycle(ev[i][1])) \
        if any(not find_cycle(ev[i][1]) for i in ask_at) else 0
    return dict(dead=dead_final, can=can, first=first, n_events=len(ev), ask_at=ask_at,
                chain=chain, crossed=bool(order_cycle(sc["plans"])))


def selftest():
    sc = course_scenarios()
    s1, s2, phil = sc
    ev1 = run_schedule(s1["plans"], s1["resources"], s1["schedule"])
    texts = [t for t, _ in ev1]
    assert texts == ["A prend SPI", "J prend MEM", "M prend SD",
                     "A demande MEM", "J demande SD", "M demande SPI"], texts
    assert all(not find_cycle(a) for _, a in ev1[:-1])
    cyc = find_cycle(ev1[-1][1])
    assert set(cyc) == {"T:A", "R:MEM", "T:J", "R:SD", "T:M", "R:SPI"}, cyc
    assert describe_cycle(cyc) == "A →MEM→ J →SD→ M →SPI→ A", describe_cycle(cyc)
    assert is_cycle(ev1[-1][1], cyc) and not is_cycle(ev1[-1][1], cyc[:4])

    ev2 = run_schedule(s2["plans"], s2["resources"], s2["schedule"])
    assert [t for t, _ in ev2] == ["A prend SPI", "A prend MEM", "J demande MEM",
                                   "M prend SD", "M demande SPI"]
    assert all(not find_cycle(a) for _, a in ev2)
    assert "A n'attend rien" in explain_no_cycle(ev2[-1][1])
    # scenario 2 does not deadlock, but its plans CAN (condition nécessaire != interblocage)
    can, why = explain_potential(s2["plans"], s2["resources"])
    assert can and "Oui" in why
    assert longest_wait_chain(ev2[-1][1]) == 1      # J -> MEM -> A and M -> SPI -> A

    evp = run_schedule(phil["plans"], phil["resources"], phil["schedule"])
    assert len(find_cycle(evp[-1][1])) == 10 and not find_cycle(evp[-2][1])

    # same deadlock with automatic round robin, gone with the global order
    _, dead = run_round_robin(s1["plans"], s1["resources"])
    assert dead
    fixed = apply_global_order(s1["plans"], s1["order"])
    assert fixed["M"] == ["SPI", "SD"]
    assert not explore_plans(fixed, s1["resources"])[0]
    ev, dead = run_round_robin(fixed, s1["resources"])
    assert not dead and all(not find_cycle(a) for _, a in ev)
    _, dead = run_round_robin(phil["plans"], phil["resources"])
    assert dead
    _, dead = run_round_robin(apply_global_order(phil["plans"], phil["order"]), phil["resources"])
    assert not dead

    # guard lock: crossed orders, yet no deadlock is possible
    gate = {"T1": ["G", "A", "B"], "T2": ["G", "B", "A"]}
    assert order_cycle(gate) and not explore_plans(gate, ["G", "A", "B"])[0]
    can, why = explain_potential(gate, ["G", "A", "B"])
    assert not can and "piège" in why
    # release then re-take: T1 holds B while it takes A again -> crossed with T2
    rt = {"T1": ["A", "-A", "B", "A"], "T2": ["A", "B"]}
    assert order_cycle(rt) and explore_plans(rt, ["A", "B"])[0]
    ev = run_schedule(rt, ["A", "B"], ["T1", "T1", "T1", "T2", "T2", "T1"])
    assert ev[1][0] == "T1 libère A" and find_cycle(ev[-1][1]), [t for t, _ in ev]
    assert apply_global_order(rt, ["A", "B"])["T1"] == ["A", "B"]
    # a released resource goes to the first waiting task
    ev = run_schedule({"T1": ["A", "-A"], "T2": ["A"]}, ["A"], ["T1", "T2", "T1"])
    assert ev[-1][0] == "T1 libère A → A attribuée à T2"
    # two disjoint cycles: any of them is accepted
    a = Alloc(["T1", "T2", "T3", "T4"], ["A", "B", "C", "D"])
    for t, r in [("T1", "A"), ("T2", "B"), ("T3", "C"), ("T4", "D")]:
        a.request(t, r)
    for t, r in [("T1", "B"), ("T2", "A"), ("T3", "D"), ("T4", "C")]:
        a.request(t, r)
    assert is_cycle(a, {"T:T3", "R:D", "T:T4", "R:C"}) and is_cycle(a, {"T:T1", "R:B", "T:T2", "R:A"})
    assert not is_cycle(a, {"T:T1", "R:B", "T:T2", "R:A", "T:T3"})

    # 1000 random draws: variety, balance and traps
    rng = random.Random(1)
    stats = dict(dead=0, trap=0, gate=0, chain=0, retake=0, extra=0, mid_question=0,
                 dead_mid_no=0)
    ntasks, nres, sizes = set(), set(), set()
    for _ in range(1000):
        r = random_scenario(rng)
        st = scenario_stats(r)
        ntasks.add(len(r["plans"]))
        nres.add(len(r["resources"]))
        sizes |= {len(set(s for s in p if not is_release(s))) for p in r["plans"].values()}
        stats["dead"] += st["dead"]
        if st["dead"]:
            assert st["can"]
            # all asked instants before the last one are free of cycles
            assert all(i < st["first"] for i in st["ask_at"][:-1])
            if st["ask_at"][-1] > st["first"]:
                stats["extra"] += 1
            if len(st["ask_at"]) > 1:
                stats["dead_mid_no"] += 1
        else:
            assert all(not find_cycle(a) for _, a in run_schedule(r["plans"], r["resources"],
                                                                   r["schedule"]))
            if st["can"]:
                stats["trap"] += 1
            if st["chain"] >= 2:
                stats["chain"] += 1
        if "gate" in r["tags"]:
            stats["gate"] += 1
            assert st["crossed"] and not st["can"]
        if "retake" in r["tags"]:
            stats["retake"] += 1
        if len(st["ask_at"]) > 1 or st["ask_at"][-1] < st["n_events"] - 1:
            stats["mid_question"] += 1
        # the global order always removes the deadlock
        ev, dead = run_round_robin(apply_global_order(r["plans"], r["order"]), r["resources"],
                                   r["schedule"])
        assert not dead
        assert not explore_plans(apply_global_order(r["plans"], r["order"]), r["resources"])[0]
    assert ntasks == {2, 3, 4} and nres == {3, 4, 5} and sizes == {1, 2, 3}, (ntasks, nres, sizes)
    assert 430 <= stats["dead"] <= 570, stats
    for k, lo in [("trap", 120), ("gate", 40), ("chain", 60), ("retake", 60), ("extra", 100),
                  ("mid_question", 200), ("dead_mid_no", 100)]:
        assert stats[k] >= lo, (k, stats)

    assert not judge_condition("excl")[0] and judge_condition("circ")[0]
    assert judge_method("circ", "order")[0] and not judge_method("circ", "timeout")[0]
    assert judge_method("hold", "ceiling")[0] and not judge_method("nopre", "prio")[0]
    # coverage: every case enumerated once and drawable
    items = case_list()
    ids = [it["id"] for it in items]
    assert len(ids) == len(set(ids)) == len(CASES), ids
    rng = random.Random(17)
    for cid in ids:
        for _ in range(3):
            sc = scenario_for(cid, rng)
            if cid.startswith(("cours:", "alea:")):
                assert cid in scenario_cases(sc), (cid, scenario_cases(sc))
            elif cid == "q:mid":
                assert len(sc["ask_at"]) > 1
            elif cid == "q:coffman":
                assert sc_dead(sc)
            assert set(scenario_cases(sc)) <= set(ids)
    assert [sc_dead(sc) for sc in course_scenarios()] == [True, False, True]
    # banner helpers
    assert color_event("A demande MEM") == "A {wait|demande} MEM"
    assert color_event("T1 libère A → A attribuée à T2") == "T1 {alloc|libère} A → A {alloc|attribuée à} T2"
    ev2 = run_schedule(s2["plans"], s2["resources"], s2["schedule"])
    assert no_cycle_bullets(ev2[-1][1]).count("\n- ") == 1
    # the normal draw favours the cases never done or failed
    status = {i: "ok" for i in ids}
    status["alea:gate"] = "ko"
    draws = [pick_case(rng, items, status) for _ in range(600)]
    assert draws.count("alea:gate") > 0.25 * len(draws), draws.count("alea:gate")
    assert not any(d.startswith("cours:") for d in draws)
    assert set(pick_case(rng, items, {}) for _ in range(1000)) == set(ids)
    print("interblocage selftest OK", stats)
    return 0


# ======================================================================
# User interface (tkinter)
# ======================================================================

BG = "#fdfdfd"
INK = "#222"
OK_FG = "#1e8449"
KO_FG = "#c0392b"
F_TITLE = ("Helvetica", 19, "bold")
F_TEXT = ("Helvetica", 13)
F_MED = ("Helvetica", 13, "bold")
F_BIG = ("Helvetica", 17, "bold")
F_EVENT = ("Helvetica", 14)
C_ALLOC = "#2471a3"
C_WAIT = "#c0392b"
C_CYCLE = "#e67e22"
# colour keys of the banners: the same colours as the arcs of the graph
PALETTE = {"alloc": C_ALLOC, "wait": C_WAIT, "cyc": C_CYCLE}
CANVAS_W, CANVAS_H = 600, 470
SIDE_W = 320
LIST_W = 36                      # coverage list width (characters)
TASK_R = 30
COURSE_STORY = {
    "fig44_1": ("A (acquisition), J (journalisation) et M (mise à jour) : chacune **garde** sa première "
                "ressource pendant qu'elle **demande** la seconde."),
    "fig44_2": "Mêmes tâches et mêmes plans qu'au scénario 1, **autre entrelacement**.",
    "philo": ("5 philosophes, 5 baguettes (une entre deux voisins) : chacun prend d'abord la baguette "
              "de gauche, puis celle de droite."),
}
_VERB = re.compile(r"\b(prend|demande|libère|attribuée à|termine)\b")


def color_event(text):
    """'A prend SPI' -> verb in the colour of the arc it creates (allocated / waiting)."""
    def sub(m):
        w = m.group(1)
        return "{%s|%s}" % ("wait" if w == "demande" else "alloc", w)
    return _VERB.sub(sub, text)


def verdict(ok, head, bullets=""):
    line = "{%s|%s %s}" % (OK_FG if ok else KO_FG, "✔" if ok else "✘", head)
    return line + ("\n" + bullets if bullets else "")


def no_cycle_bullets(alloc):
    """explain_no_cycle() as one bullet per waiting chain."""
    text = explain_no_cycle(alloc)
    if text.startswith("Pas de cycle. "):
        text = text[len("Pas de cycle. "):].rstrip(".")
        return "\n".join("- " + part for part in text.split(" ; "))
    return "- " + text


def cycle_markup(cyc):
    return "{cyc|%s}" % describe_cycle(cyc)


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


class DeadlockApp:
    def __init__(self, root, cover_path=None):
        import tkinter as tk
        self.tk = tk
        self.root = root
        root.title("Le graphe d'allocation (SysTRe 4.5)")
        root.configure(bg=BG)
        self.cases = case_list()
        self.cov = Coverage("interblocage", self.cases, self.pick_case)
        if cover_path:
            self.cov.path = cover_path
            self.cov._load()
        panel = self.cov.build(root)
        fit_panel(self.cov, LIST_W)
        panel.pack(side="right", fill="y")
        outer = tk.Frame(root, bg=BG)
        outer.pack(side="left", fill="both", expand=True)
        self.title = tk.Label(outer, font=F_TITLE, bg=BG, fg=INK)
        self.title.pack(pady=(6, 0))
        self.story = Banner(outer, palette=PALETTE, font=F_TEXT, bg=BG, fg="#333", width=50, max_lines=3)
        self.story.pack(fill="x", padx=10)
        main = tk.Frame(outer, bg=BG)
        main.pack(padx=8, pady=4, anchor="n")
        self.canvas = tk.Canvas(main, width=CANVAS_W, height=CANVAS_H, bg="white",
                                highlightthickness=1, highlightbackground="#ccc")
        self.canvas.pack(side="left", anchor="n")
        side = tk.Frame(main, bg=BG, width=SIDE_W)
        side.pack(side="left", fill="y", padx=(8, 0))
        side.pack_propagate(False)
        self.event_lbl = Banner(side, palette=PALETTE, font=F_EVENT, bg="#fff5e6", fg="#7e3c00",
                                width=10, max_lines=3)
        self.event_lbl.pack(fill="x")
        self.events_box = Banner(side, palette=PALETTE, font=("Helvetica", 12), bg=BG, fg="#444",
                                 width=10, max_lines=16)
        self.events_box.pack(fill="x", pady=2)
        self.action = tk.Frame(side, bg=BG)
        self.action.pack(fill="x", pady=2)
        bar = tk.Frame(outer, bg=BG)
        bar.pack(pady=4)
        self.b_next = tk.Button(bar, text="Scénario suivant ▶", font=F_MED, bg="#8e44ad", fg="white",
                                relief="flat", command=self.next_scenario, padx=8)
        self.b_next.pack(side="left", padx=5)
        tk.Button(bar, text="Rejouer", font=F_MED, bg="#2c3e50", fg="white", relief="flat",
                  command=self.replay_all, padx=8).pack(side="left", padx=5)
        self.score_lbl = tk.Label(bar, font=F_MED, bg=BG, fg=INK)
        self.score_lbl.pack(side="left", padx=12)
        self.feedback = Banner(outer, palette=PALETTE, font=F_TEXT, bg="#fbfbf3", fg=INK, width=50,
                               max_lines=6)
        self.feedback.pack(fill="x", padx=10, pady=(0, 8))
        self.rng = random.Random()
        self.after_id = None
        self.replay_all()

    # ---------- flow ----------
    def replay_all(self):
        self.scenarios = course_scenarios()
        self.idx = 0
        self.score = 0
        self.total = 0
        self.load()

    def pick_case(self, case_id):
        """Coverage panel: play this case now (a fresh draw of that type for a random one)."""
        self.scenarios.insert(self.idx + 1, scenario_for(case_id, self.rng))
        self.idx += 1
        self.load()

    def next_scenario(self):
        self.idx += 1
        if self.idx >= len(self.scenarios):
            # favour the cases never done or failed
            self.scenarios.append(scenario_for(pick_case(self.rng, self.cases, self.cov.status), self.rng))
        self.load()

    def say(self, markup):
        self.feedback.set(markup)

    def load(self):
        self.cancel_anim()
        self.sc = self.scenarios[self.idx]
        self.events = run_schedule(self.sc["plans"], self.sc["resources"], self.sc["schedule"])
        self.ask_at = self.sc.get("ask_at") or list(range(len(self.events)))
        self.cp = 0
        self.step = 0
        self.selected = set()
        self.reveal = []
        self.cycle_mode = False
        self.sc_ok = True                 # every reading of the graph right so far
        self.sc_recorded = False
        self.coffman_ok = True
        self.mid_ok = True                # intermediate instants all read right so far
        where = "(cours)" if "key" in self.sc else "(aléatoire)"
        self.title.config(text=f"{self.sc['title']}   {where}")
        self.story.set(COURSE_STORY.get(self.sc.get("key"),
                       "Ressources à **un exemplaire** : chaque tâche suit son plan et garde ce qu'elle "
                       "a pris (détention et attente)."))
        self.say("")
        self.layout()
        self.ask_potential()

    def plans_markup(self):
        return "**Plans :**\n" + "\n".join(
            f"- {t} : {' puis '.join(step_text(s) for s in p)}" for t, p in self.sc["plans"].items())

    def ask_potential(self):
        """« Cet ordre d'acquisition PEUT-il interbloquer ? » before any event."""
        self.alloc = Alloc(list(self.sc["plans"]), self.sc["resources"])
        self.redraw()
        self.event_lbl.set("Avant de dérouler : regarde **seulement les plans**.")
        self.events_box.set(self.plans_markup())
        self.clear_action()
        self.question("Ces plans PEUVENT-ils interbloquer (pour au moins un entrelacement) ?")
        self.add_button("Oui, un entrelacement peut interbloquer", lambda: self.answer_potential(True),
                        "#c0392b")
        self.add_button("Non, impossible quel que soit l'entrelacement",
                        lambda: self.answer_potential(False), "#27ae60")
        self.update_score()

    def question(self, text):
        self.tk.Label(self.action, text=text, font=F_MED, bg=BG, wraplength=SIDE_W - 10,
                      justify="left").pack(anchor="w")

    def answer_potential(self, says_can):
        can, why = explain_potential(self.sc["plans"], self.sc["resources"])
        self.potential = (can, why)
        self.total += 1
        ok = says_can == can
        if ok:
            self.score += 1
        self.cov.record("q:potential", ok)
        self.update_score()
        head = "Oui, ces plans peuvent interbloquer." if can else "Non, ils ne peuvent pas interbloquer."
        body = why.split(" : ", 1)[1] if " : " in why else why
        self.say(verdict(ok, ("Exact : " if ok else "Réponse : ") + head,
                         "- " + body[0].upper() + body[1:] +
                         "\n- Attente circulaire possible ⇔ ordres d'acquisition croisés ET un "
                         "entrelacement qui ferme le cycle (§4.5).\n"
                         "- Reste à voir ce que donne **cet** entrelacement-ci."))
        self.clear_action()
        self.add_button("Dérouler le scénario ▶", self.start_events, "#2980b9")

    def start_events(self):
        self.say("")
        self.show_event()

    def update_score(self):
        self.score_lbl.config(text=f"Score : {self.score} / {self.total}")

    def clear_action(self):
        for w in self.action.winfo_children():
            w.destroy()

    def add_button(self, text, cmd, color, parent=None):
        b = self.tk.Button(parent or self.action, text=text, command=cmd, font=F_MED, bg=color, fg="white",
                           activebackground=color, relief="flat", padx=6, pady=3, wraplength=SIDE_W - 30)
        b.pack(fill="x", pady=2)
        return b

    def show_event(self):
        prev = self.ask_at[self.cp - 1] if self.cp else -1
        self.step = self.ask_at[self.cp]
        text, alloc = self.events[self.step]
        self.alloc = alloc
        jump = self.step - prev
        head = f"**Événement {self.step + 1}/{len(self.events)} :** {color_event(text)}"
        if jump > 1:
            head += f"\n({jump} événements d'un coup, voir la liste)"
        self.event_lbl.set(head)
        done = [f"{i + 1}. {color_event(t)}" for i, (t, _) in enumerate(self.events[:self.step + 1])]
        self.events_box.set("\n".join(done[-15:]))
        self.selected, self.reveal = set(), []
        self.redraw()
        self.clear_action()
        self.question("Interblocage maintenant ?")
        self.add_button("Oui, interblocage", lambda: self.answer(True), "#c0392b")
        self.add_button("Non, pas d'interblocage", lambda: self.answer(False), "#27ae60")
        self.update_score()

    def end_reading(self):
        """The graph questions of the scenario are over: record its case(s)."""
        if not self.sc_recorded:
            self.sc_recorded = True
            for cid in scenario_cases(self.sc):
                self.cov.record(cid, self.sc_ok)

    def answer(self, says_dead):
        cyc = find_cycle(self.alloc)
        dead = bool(cyc)
        self.total += 1
        right = says_dead == dead
        self.sc_ok &= right
        if self.cp + 1 < len(self.ask_at) and self.mid_ok:
            self.mid_ok = right           # one wrong reading in the scenario is enough
            self.cov.record("q:mid", right)
        if right:
            self.score += 1
            if dead:
                self.say(verdict(True, "Oui, interblocage.",
                                 "- Clique maintenant les nœuds d'un cycle (tâches ET ressources), puis "
                                 "« Valider le cycle »."))
                self.update_score()
                self.ask_cycle()
                return
            self.say(verdict(True, "Exact : pas d'interblocage.", no_cycle_bullets(self.alloc)))
        else:
            if dead:
                self.reveal = cyc
                self.say(verdict(False, "Réponse : interblocage, cycle " + describe_cycle(cyc) + ".",
                                 "- Suis les flèches : tâche {wait|attend} ressource, {alloc|allouée à} "
                                 "tâche… on revient au départ (en orange).\n"
                                 "- Ressources à UN exemplaire : cycle ⇔ interblocage (§4.5)."))
                self.redraw()
                self.update_score()
                self.end_reading()
                self.after_deadlock()
                return
            self.say(verdict(False, "Réponse : pas d'interblocage.", no_cycle_bullets(self.alloc)))
        self.update_score()
        self.clear_action()
        if self.cp + 1 < len(self.ask_at):
            self.add_button("Suite ▶", self.next_event, "#2980b9")
        else:
            self.end_reading()
            end = "**Fin du scénario : pas d'interblocage.**"
            can = getattr(self, "potential", (False, ""))[0]
            if can:
                end += ("\n- Pourtant ces plans PEUVENT interbloquer avec un autre entrelacement : "
                        "ordre croisé = condition nécessaire, pas un interblocage effectif.")
            if self.step + 1 < len(self.events):
                end += "\n- Question posée en cours d'exécution : les tâches n'ont pas toutes fini."
            box = Banner(self.action, palette=PALETTE, font=F_TEXT, bg=BG, fg=OK_FG, width=10, max_lines=8)
            box.pack(fill="x")
            box.set(end)

    def next_event(self):
        self.cp += 1
        self.say("")
        self.show_event()

    def ask_cycle(self):
        self.clear_action()
        self.cycle_mode = True
        self.add_button("Valider le cycle", self.check_cycle, "#d35400")

    def click_node(self, node):
        if not getattr(self, "cycle_mode", False):
            return
        self.selected ^= {node}
        self.redraw()

    def check_cycle(self):
        cyc = find_cycle(self.alloc)
        self.cycle_mode = False
        self.total += 1
        self.reveal = cyc
        ok = is_cycle(self.alloc, self.selected)
        self.sc_ok &= ok
        if ok:
            self.score += 1
            cyc = find_cycle_from(self.alloc, self.selected) or cyc
            self.reveal = cyc
            self.say(verdict(True, "Exact : " + describe_cycle(cyc) + ".",
                             "- Attente circulaire : chacune attend une ressource détenue par la suivante.\n"
                             "- Ressources à UN exemplaire : cycle ⇔ interblocage (§4.5)."))
        else:
            self.say(verdict(False, "Réponse : " + describe_cycle(cyc) + " (en orange).",
                             "- On suit les flèches : tâche {wait|attend} ressource, ressource "
                             "{alloc|allouée à} tâche, … jusqu'à revenir au départ."))
        self.update_score()
        self.redraw()
        self.end_reading()
        self.after_deadlock()

    # ---------- Coffman challenge ----------
    def after_deadlock(self):
        self.clear_action()
        self.question("Mini-défi : quelle condition de Coffman casser ?")
        for key, label in COFFMAN:
            self.add_button(label, lambda k=key: self.pick_condition(k), "#5d6d7e")

    def coffman_miss(self):
        if self.coffman_ok:
            self.coffman_ok = False
            self.cov.record("q:coffman", False)

    def pick_condition(self, cond):
        ok, why = judge_condition(cond)
        self.total += 1
        if ok:
            self.score += 1
        else:
            self.coffman_miss()
        self.update_score()
        self.say(verdict(ok, "Bonne condition." if ok else "Pas celle-là.", "- " + why))
        if not ok:
            return
        self.cond = cond
        self.clear_action()
        self.question("Comment ?")
        for key, label in METHODS:
            self.add_button(label, lambda k=key: self.pick_method(k), "#7d3c98")

    def pick_method(self, method):
        ok, why = judge_method(self.cond, method)
        self.total += 1
        if ok:
            self.score += 1
        else:
            self.coffman_miss()
        self.update_score()
        self.say(verdict(ok, "Bien vu." if ok else "Non.",
                         "- " + why.replace("Bien vu. ", "") + "\n- Conditions de Coffman : casser UNE "
                         "des quatre suffit (§4.5)."))
        if not ok:
            return
        if self.coffman_ok:
            self.cov.record("q:coffman", True)
        self.clear_action()
        self.add_button(f"Re-simuler avec l'ordre global ({self.sc['order_text']})", self.resimulate,
                        "#16a085")

    def resimulate(self):
        plans = apply_global_order(self.sc["plans"], self.sc["order"])
        order = list(dict.fromkeys(self.sc["schedule"] + list(plans)))
        self.re_events, self.re_dead = run_round_robin(plans, self.sc["resources"], order)
        self.re_pos = 0
        self.reveal, self.selected = [], set()
        self.clear_action()
        self.say("**Nouveaux plans (ordre global) :**\n" + "\n".join(
            f"- {t} : {' puis '.join(p)}" for t, p in plans.items()))
        self.anim_step()

    def anim_step(self):
        self.after_id = None
        if self.re_pos >= len(self.re_events):
            self.event_lbl.set(verdict(not self.re_dead, "Plus d'interblocage : toutes les tâches "
                                       "terminent." if not self.re_dead else "Encore un interblocage ?!"))
            return
        text, alloc = self.re_events[self.re_pos]
        self.re_pos += 1
        self.alloc = alloc
        self.event_lbl.set(f"**Re-simulation {self.re_pos}/{len(self.re_events)} :** {color_event(text)}")
        lines = [f"{i + 1}. {color_event(t)}" for i, (t, _) in enumerate(self.re_events[:self.re_pos])]
        self.events_box.set("\n".join(lines[-15:]))
        self.redraw()
        self.after_id = self.root.after(900, self.anim_step)

    def cancel_anim(self):
        if self.after_id is not None:
            self.root.after_cancel(self.after_id)
            self.after_id = None

    # ---------- drawing ----------
    def layout(self):
        sc = self.sc
        tasks, res = list(sc["plans"]), sc["resources"]
        self.pos = {}
        if sc["layout"] == "ring":
            # ellipse: the canvas is wider than tall
            cx, cy = CANVAS_W / 2, (CANVAS_H - 50) / 2 + 28
            rx, ry = CANVAS_W / 2 - TASK_R - 20, (CANVAS_H - 50) / 2 - TASK_R - 4
            n = len(tasks)
            for i, t in enumerate(tasks):
                a = -math.pi / 2 + 2 * math.pi * i / n
                self.pos[tnode(t)] = (cx + rx * math.cos(a), cy + ry * math.sin(a))
            for i, r in enumerate(res):
                a = -math.pi / 2 + 2 * math.pi * (i + 0.5) / n
                self.pos[rnode(r)] = (cx + 0.5 * rx * math.cos(a), cy + 0.5 * ry * math.sin(a))
        else:
            for i, r in enumerate(res):
                self.pos[rnode(r)] = (CANVAS_W * (i + 1) / (len(res) + 1), 105)
            for i, t in enumerate(tasks):
                self.pos[tnode(t)] = (CANVAS_W * (i + 1) / (len(tasks) + 1), 350)

    def redraw(self):
        c = self.canvas
        c.delete("all")
        cyc = set(self.reveal)
        for src, dst, kind in self.alloc.edges():
            (x1, y1), (x2, y2) = self.pos[src], self.pos[dst]
            d = math.hypot(x2 - x1, y2 - y1) or 1
            ux, uy = (x2 - x1) / d, (y2 - y1) / d
            s1 = TASK_R + 2 if src.startswith("T:") else 26
            s2 = TASK_R + 4 if dst.startswith("T:") else 26
            in_cyc = src in cyc and dst in cyc
            c.create_line(x1 + ux * s1, y1 + uy * s1, x2 - ux * s2, y2 - uy * s2,
                          arrow="last", arrowshape=(16, 20, 7), width=5 if in_cyc else 3,
                          fill=C_CYCLE if in_cyc else (C_ALLOC if kind == "alloc" else C_WAIT),
                          dash=() if kind == "alloc" else (8, 5))
        for node, (x, y) in self.pos.items():
            name = node[2:]
            sel = node in self.selected
            fill = "#f5b7b1" if node in cyc else ("#fff59d" if sel else "white")
            outline = "#f1c40f" if sel else INK
            tg = "n_" + node.replace(":", "_")
            if node.startswith("T:"):
                c.create_oval(x - TASK_R, y - TASK_R, x + TASK_R, y + TASK_R, fill=fill, outline=outline,
                              width=5 if sel else 2, tags=tg)
            else:
                c.create_rectangle(x - 40, y - 22, x + 40, y + 22, fill=fill, outline=outline,
                                   width=5 if sel else 2, tags=tg)
            c.create_text(x, y, text=name, font=F_BIG, fill=INK, tags=tg)
            c.tag_bind(tg, "<Button-1>", lambda e, n=node: self.click_node(n))
        y = CANVAS_H - 18
        c.create_line(10, y, 50, y, arrow="last", width=3, fill=C_ALLOC)
        c.create_text(56, y, anchor="w", text="ressource → tâche : allouée à", font=("Helvetica", 12),
                      fill=C_ALLOC)
        c.create_line(300, y, 340, y, arrow="last", width=3, fill=C_WAIT, dash=(8, 5))
        c.create_text(346, y, anchor="w", text="tâche → ressource : attend", font=("Helvetica", 12),
                      fill=C_WAIT)
        c.create_text(10, 16, anchor="w", text="○ tâche    □ ressource (1 exemplaire : cycle ⇔ "
                      "interblocage)", font=("Helvetica", 12), fill="#777")


def smoke(hold_ms=500):
    """Open the window, play a course scenario and a panel pick, check the window size."""
    import tempfile
    import tkinter as tk
    from pathlib import Path
    root = tk.Tk()
    app = DeadlockApp(root, cover_path=Path(tempfile.mkdtemp()) / "cov.json")
    root.update()
    app.cov._toggle()                         # open the panel
    root.update()
    sizes = []
    # fig. 4.4 scenario 1: right answers everywhere, then the Coffman challenge
    app.answer_potential(True)
    app.start_events()
    for k in range(len(app.ask_at)):
        dead = bool(find_cycle(app.alloc))
        app.answer(dead)
        if dead:
            break
        app.next_event()
    app.selected = set(find_cycle(app.alloc))
    app.check_cycle()
    assert app.cov.status["cours:fig44_1"] == "ok" and app.cov.status["q:mid"] == "ok"
    app.pick_condition("circ")
    app.pick_method("order")
    assert app.cov.status["q:coffman"] == "ok"
    root.update()
    sizes.append((root.winfo_width(), root.winfo_height(), "fig44_1"))
    for case in ("cours:philo", "alea:chain"):
        row = app.cov._row_ids.index(case)
        app.cov.listbox.selection_clear(0, "end")
        app.cov.listbox.selection_set(row)
        app.cov._clicked()                    # double-click on the case
        assert case in scenario_cases(app.sc), (case, scenario_cases(app.sc))
        app.answer_potential(False)
        app.start_events()
        root.update()
        sizes.append((root.winfo_width(), root.winfo_height(), case))
    app.answer(False)
    root.update()
    sizes.append((root.winfo_width(), root.winfo_height(), "alea:chain answered"))
    for w, h, case in sizes:
        print(f"interblocage smoke: window {w}x{h} with the panel open ({case})")
        assert w <= 1280 and h <= 1040, (w, h, case)
    root.after(hold_ms, root.destroy)
    root.mainloop()
    return 0


def main():
    import tkinter as tk
    root = tk.Tk()
    DeadlockApp(root)
    root.mainloop()


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    if "--smoke" in sys.argv:
        hold = next((int(a.split("=")[1]) for a in sys.argv if a.startswith("--hold=")), 500)
        sys.exit(smoke(hold))
    main()
