#!/usr/bin/env python3
"""Cyclic executive game ("Construis l'exécutif cyclique").

Course sections 2.1 (fig. 2.2, listing 2.1) and 2.4 (ARINC 653, fig. 2.3), trained the way
TD 2 does it (exercises "Construire un exécutif cyclique" and "Partitions ARINC 653"):
  - major cycle H = lcm of the periods; the timer restarts the table, so f must divide H;
  - a job released at r = k*T with deadline r + D may only run in a frame [j*f; (j+1)*f[
    with j*f >= r and (j+1)*f <= r + D; f does NOT have to divide T;
  - jobs are not split (f >= Cmax) except in the "splitting" level;
  - ARINC 653: partitions run in fixed windows of a major frame; RM inside each window.

Levels: 1 course example, 2 TD exercise (justified elimination of f), 3 non-harmonic periods,
4 tight placement (first-fit fails), 5 splitting, 6 ARINC 653.

Run:  python3 executif.py             (game)
      python3 executif.py --selftest  (logic tests, no window)
      python3 executif.py --smoke     (drive every level's callbacks in a real window, then quit)
"""
import argparse
import random
import re
import sys
from collections import namedtuple
from math import gcd

EPS = 1e-9

# ======================================================================
# Cyclic executive logic
# ======================================================================

Task = namedtuple("Task", "name T C D parent")
Job = namedtuple("Job", "i j r d first last")   # first/last: allowed frame indices


def task(name, T, C, D=None, parent=None):
    return Task(name, T, C, T if D is None else D, parent)


def fmt(x):
    x = round(x, 3)
    if abs(x - round(x)) < 1e-9:
        return str(int(round(x)))
    return ("%g" % x).replace(".", ",")


def ordinal(n):
    return "1er" if n == 1 else "%de" % n


def lcm(a, b):
    return a * b // gcd(a, b)


def lcm_list(values):
    r = 1
    for v in values:
        r = lcm(r, v)
    return r


def divisors(n):
    return [d for d in range(1, n + 1) if n % d == 0]


def major_cycle(tasks):
    return lcm_list(t.T for t in tasks)


def utilization(tasks):
    return sum(t.C / t.T for t in tasks)


def jobs(tasks, f):
    """Every job of the major cycle with the frames it may use: j*f >= r, (j+1)*f <= r + D."""
    H = major_cycle(tasks)
    out = []
    for i, t in enumerate(tasks):
        for j in range(H // t.T):
            r = j * t.T
            d = r + t.D
            out.append(Job(i, j, r, d, -(-r // f), d // f - 1))
    return out


def piece_links(tasks):
    """For split tasks: task index -> index of the previous / next piece of the same parent."""
    prev, nxt = {}, {}
    last = {}
    for i, t in enumerate(tasks):
        if t.parent is None:
            continue
        if t.parent in last:
            prev[i] = last[t.parent]
            nxt[last[t.parent]] = i
        last[t.parent] = i
    return prev, nxt


def window_text(tasks, f, jb):
    t = tasks[jb.i]
    txt = ("le %s job de %s, activé à t = %d, n'a pas de trame qui commence après %d et finit "
           "avant %d" % (ordinal(jb.j + 1), t.name, jb.r, jb.r, jb.d))
    a = jb.first * f
    return txt + " (la première trame qui commence après %d est [%d;%d[, elle finit après %d)" % (
        jb.r, a, a + f, jb.d)


def solve(tasks, f):
    """Backtracking placement. Returns a table (list of frames, each a list of names) or None."""
    H = major_cycle(tasks)
    if f <= 0 or H % f:
        return None
    if max(t.C for t in tasks) > f + EPS:
        return None
    js = jobs(tasks, f)
    if any(jb.first > jb.last for jb in js):
        return None
    nf = H // f
    load = [0.0] * nf
    table = [[] for _ in range(nf)]
    prev, nxt = piece_links(tasks)
    where = {}
    order = sorted(js, key=lambda jb: (jb.last - jb.first, -tasks[jb.i].C, jb.r))
    remaining = [sum(tasks[jb.i].C for jb in order[k:]) for k in range(len(order))] + [0]

    def rec(k):
        if k == len(order):
            return True
        if remaining[k] > nf * f - sum(load) + EPS:
            return False
        jb = order[k]
        C = tasks[jb.i].C
        lo, hi = jb.first, jb.last
        if (prev.get(jb.i), jb.j) in where:
            lo = max(lo, where[(prev[jb.i], jb.j)])
        if (nxt.get(jb.i), jb.j) in where:
            hi = min(hi, where[(nxt[jb.i], jb.j)])
        for fr in range(lo, hi + 1):
            if load[fr] + C <= f + EPS:
                load[fr] += C
                table[fr].append(jb.i)
                where[(jb.i, jb.j)] = fr
                if rec(k + 1):
                    return True
                load[fr] -= C
                table[fr].pop()
                del where[(jb.i, jb.j)]
        return False

    if not rec(0):
        return None
    return [[tasks[i].name for i in sorted(fr)] for fr in table]


def first_fit(tasks, f):
    """Naive greedy: jobs in release order, each in the first frame of its window with room.
    Returns (table, None) or (None, blocking job)."""
    H = major_cycle(tasks)
    nf = H // f
    load = [0.0] * nf
    table = [[] for _ in range(nf)]
    for jb in sorted(jobs(tasks, f), key=lambda jb: (jb.r, jb.i)):
        C = tasks[jb.i].C
        for fr in range(jb.first, jb.last + 1):
            if load[fr] + C <= f + EPS:
                load[fr] += C
                table[fr].append(jb.i)
                break
        else:
            return None, jb
    return [[tasks[i].name for i in sorted(fr)] for fr in table], None


def frame_reasons(tasks, f):
    """All the reasons why f is not a valid minor frame (empty list = valid).
    Reasons: ("H",), ("cmax",), ("window", task index, job index, r, d), ("load",)."""
    H = major_cycle(tasks)
    reasons = []
    if H % f:
        reasons.append(("H",))
    if f < max(t.C for t in tasks) - EPS:
        reasons.append(("cmax",))
    if H % f == 0:
        for jb in jobs(tasks, f):
            if jb.first > jb.last:
                reasons.append(("window", jb.i, jb.j, jb.r, jb.d))
    if not reasons and solve(tasks, f) is None:
        reasons.append(("load",))
    return reasons


def frame_is_valid(tasks, f):
    return not frame_reasons(tasks, f)


def reason_text(tasks, f, reason):
    H = major_cycle(tasks)
    cmax = max(t.C for t in tasks)
    if reason[0] == "H":
        return ("f = %d ne divise pas H = %d : le timer ne pourrait pas redémarrer la table après "
                "un nombre entier de trames." % (f, H))
    if reason[0] == "cmax":
        big = [t.name for t in tasks if t.C > f + EPS]
        return ("f = %d < Cmax = %s : il faudrait découper %s (on ne découpe pas un traitement)."
                % (f, fmt(cmax), ", ".join(big)))
    if reason[0] == "window":
        jb = [j for j in jobs(tasks, f) if (j.i, j.j) == (reason[1], reason[2])][0]
        return "f = %d : %s." % (f, window_text(tasks, f, jb))
    if reason[0] == "load":
        return ("f = %d : chaque job a une trame complète dans sa fenêtre, mais aucune répartition "
                "ne tient : une trame déborde forcément." % f)
    return ""


def valid_text(tasks, f):
    return ("f = %d est valide : elle divise H = %d, f ≥ Cmax = %s, chaque job trouve une trame "
            "complète entre son activation et son échéance, et une table existe." % (
                f, major_cycle(tasks), fmt(max(t.C for t in tasks))))


def reasons_summary(tasks, f):
    rs = frame_reasons(tasks, f)
    if not rs:
        return valid_text(tasks, f)
    out = [reason_text(tasks, f, r) for r in rs if r[0] != "window"]
    win = [r for r in rs if r[0] == "window"]
    if win:
        txt = reason_text(tasks, f, win[0])
        if len(win) > 1:
            txt += " (et %d autre%s job%s dans ce cas)" % (
                len(win) - 1, "s" if len(win) > 2 else "", "s" if len(win) > 2 else "")
        out.append(txt)
    return " ".join(out)


def short_reason(tasks, f):
    rs = frame_reasons(tasks, f)
    if not rs:
        return "valide"
    r = rs[0]
    if r[0] == "H":
        return "ne divise pas H"
    if r[0] == "cmax":
        return "f < Cmax"
    if r[0] == "window":
        return "job de %s à t = %d sans trame" % (tasks[r[1]].name, r[3])
    return "trop chargée"


def check_placement(tasks, f, table):
    """Returns a list of French error messages (empty = correct)."""
    errors = []
    H = major_cycle(tasks)
    nf = H // f
    if len(table) != nf:
        return ["Il faut %d trames (H / f = %d / %d)." % (nf, H, f)]
    idx = {t.name: i for i, t in enumerate(tasks)}
    positions = {t.name: [] for t in tasks}
    for k, fr in enumerate(table):
        used = 0.0
        for p, n in enumerate(fr):
            if n not in idx:
                errors.append("Trame %d : %s n'est pas une tâche de ce niveau." % (k, n))
                continue
            used += tasks[idx[n]].C
            positions[n].append((k, p))
        if used > f + EPS:
            errors.append("Trame %d [%d;%d[ : %s ms > %d → DÉPASSEMENT DE TRAME (faute)." % (
                k, k * f, (k + 1) * f, fmt(used), f))
    js = jobs(tasks, f)
    where = {}
    for i, t in enumerate(tasks):
        pos = positions[t.name]
        used_pos = set()
        for jb in (j for j in js if j.i == i):
            inside = [p for p in pos if jb.first <= p[0] <= jb.last]
            if jb.first > jb.last:
                errors.append("Le %s : f = %d ne convient pas." % (window_text(tasks, f, jb), f))
            elif not inside:
                frames = list(range(jb.first, jb.last + 1))
                errors.append("Le %s job de %s, activé à t = %d, n'est pas placé : il lui faut une "
                              "trame qui commence après %d et finit avant %d (trame%s %s)." % (
                                  ordinal(jb.j + 1), t.name, jb.r, jb.r, jb.d,
                                  "s" if len(frames) > 1 else "",
                                  ", ".join(str(x) for x in frames)))
            elif len(inside) > 1:
                errors.append("Le %s job de %s (fenêtre [%d;%d[) est placé %d fois (trames %s) : "
                              "une seule exécution par job." % (
                                  ordinal(jb.j + 1), t.name, jb.r, jb.d, len(inside),
                                  ", ".join(str(p[0]) for p in inside)))
            else:
                where[(i, jb.j)] = inside[0]
            used_pos.update(inside)
        for p in pos:
            if p not in used_pos:
                errors.append("%s dans la trame %d [%d;%d[ : aucun job de %s n'est activé avant %d "
                              "avec une échéance après %d." % (
                                  t.name, p[0], p[0] * f, (p[0] + 1) * f, t.name, p[0] * f,
                                  (p[0] + 1) * f))
    prev, _ = piece_links(tasks)
    for i, p in prev.items():
        for (a, j), pa in list(where.items()):
            if a == p and (i, j) in where and where[(i, j)] <= pa:
                errors.append("Le morceau %s du %s job doit s'exécuter APRÈS %s (ordre du code "
                              "découpé)." % (tasks[i].name, ordinal(j + 1), tasks[p].name))
    return errors


def make_split(tasks, idx, pieces):
    """Replace task idx by its pieces (names C1, C2, ...), same period and deadline."""
    t = tasks[idx]
    out = list(tasks[:idx])
    out += [task("%s%d" % (t.name, k + 1), t.T, c, t.D, parent=t.name)
            for k, c in enumerate(pieces)]
    return out + list(tasks[idx + 1:])


def split_solution(tasks, f):
    """First 2-piece integer split that admits a table: (task index, pieces, split tasks, table)."""
    for idx, t in enumerate(tasks):
        for a in range(int(t.C) - 1, 0, -1):
            st = make_split(tasks, idx, [a, t.C - a])
            table = solve(st, f)
            if table is not None:
                return idx, [a, t.C - a], st, table
    return None


# ---------------- fixed instances ----------------

def course_tasks():
    """Fig. 2.2: A (4), B (8), C and D (16). Durations chosen for the game."""
    return [task("A", 4, 1.0), task("B", 8, 1.5), task("C", 16, 2.0), task("D", 16, 1.0)]


COURSE_TABLE = [["A", "B"], ["A", "C"], ["A", "B"], ["A", "D"]]   # listing 2.1
COURSE_CANDIDATES = [1, 2, 3, 4, 8, 16]

TD_TASKS = [task("A", 5, 1), task("B", 10, 3), task("C", 20, 4)]
TD_CANDIDATES = [2, 4, 5, 10, 20]
TD_TABLE = [["A", "B"], ["A", "C"], ["A", "B"], ["A"]]
TD_D = task("D", 20, 2)
TD_SPLIT_TASKS = [task("A", 5, 1), task("B", 10, 3), task("C", 20, 5)]
TD_SPLIT_F = 5


# ---------------- generators ----------------

NON_HARMONIC_SETS = [[4, 6], [6, 8, 12], [3, 4, 6], [5, 6, 10], [6, 8], [4, 10], [6, 9],
                     [4, 6, 8], [6, 10], [4, 6, 9]]


def random_nonharmonic(rng=random):
    """Level 3: H != max(T), and the smallest period is NOT a valid frame."""
    for _ in range(5000):
        periods = list(rng.choice(NON_HARMONIC_SETS))
        if len(periods) == 2:
            periods.append(rng.choice(periods))
        periods.sort()
        H = lcm_list(periods)
        if H > 36 or H == max(periods):
            continue
        tasks = [task("ABCDE"[k], T, rng.randint(1, max(1, T // 2))) for k, T in
                 enumerate(periods)]
        if not 0.5 <= utilization(tasks) <= 0.9:
            continue
        valid = [d for d in divisors(H) if d < H and frame_is_valid(tasks, d)]
        if not valid or min(periods) in valid or H // max(valid) > 15:
            continue
        return tasks
    return [task("A", 6, 1), task("B", 8, 2), task("C", 12, 3)]


def frame_candidates(tasks, rng=random):
    """Level 3: a mix of valid and invalid f, each invalid one for a different reason if possible."""
    H = major_cycle(tasks)
    Ts = [t.T for t in tasks]
    cmax = max(t.C for t in tasks)
    divs = [d for d in divisors(H) if d < H]
    valid = [d for d in divs if frame_is_valid(tasks, d)]
    by_kind = {}
    for d in divs:
        rs = frame_reasons(tasks, d)
        if rs:
            by_kind.setdefault(rs[0][0], []).append(d)
    cands = {min(Ts), max(valid)}
    if len(valid) > 1 and rng.random() < 0.5:
        cands.add(rng.choice(valid[:-1]))
    for kind in ("cmax", "window", "load"):
        opts = [d for d in by_kind.get(kind, []) if d not in cands]
        if opts:
            cands.add(rng.choice(opts))
    nondiv = [x for x in range(int(cmax + 0.999), max(Ts) + 1) if H % x]
    if nondiv:
        cands.add(rng.choice(nondiv))
    if max(Ts) not in cands and len(cands) < 6:
        cands.add(max(Ts))
    return sorted(cands)[:7]


def tight_tasks(rng=random):
    """Level 4: U in [0.85; 1], some D < T, first-fit fails but backtracking succeeds."""
    mult_sets = [[1, 2, 4], [1, 2, 2, 4], [1, 2, 4, 4], [2, 2, 4, 4], [1, 3, 3], [2, 3, 6],
                 [1, 2, 2], [2, 4, 4, 4], [1, 2, 3, 6]]
    for _ in range(20000):
        f = rng.choice([4, 5, 6])
        mults = rng.choice(mult_sets)
        tasks = []
        for k, m in enumerate(mults):
            T = f * m
            D = T
            if m >= 2 and rng.random() < 0.45:
                D = rng.randint(f, T - 1)
            tasks.append(task("ABCDE"[k], T, rng.randint(1, f), D))
        if not 0.85 <= utilization(tasks) <= 1 + EPS:
            continue
        if all(t.D == t.T for t in tasks) and rng.random() < 0.6:
            continue
        if first_fit(tasks, f)[0] is not None:
            continue
        if solve(tasks, f) is None:
            continue
        return tasks, f
    return [task("A", 5, 2), task("B", 10, 4, 7), task("C", 20, 5)], 5


def split_obstacle(tasks, f):
    """(names of tasks run in every frame, room left, tasks that do not fit in that room)."""
    every = [t for t in tasks if t.T == f]
    room = f - sum(t.C for t in every)
    return [t.name for t in every], room, [t for t in tasks if t.T > f and t.C > room + EPS]


def no_table_without_split(tasks):
    return all(solve(tasks, d) is None for d in divisors(major_cycle(tasks)))


def random_split_tasks(rng=random):
    """Level 5 variant: no table without splitting for any f, a 2-piece split works at f."""
    mult_sets = [[1, 2, 4], [1, 2, 2], [1, 2, 4, 4], [1, 3, 3], [1, 4, 4], [1, 2, 4, 4]]
    for _ in range(20000):
        f = rng.choice([4, 5, 6])
        mults = rng.choice(mult_sets)
        tasks = [task("ABCDE"[k], f * m, rng.randint(1, f // 2 if m == 1 else f))
                 for k, m in enumerate(mults)]
        if not 0.75 <= utilization(tasks) <= 1 + EPS:
            continue
        if not split_obstacle(tasks, f)[2]:
            continue
        if any(jb.first > jb.last for jb in jobs(tasks, f)):
            continue
        if not no_table_without_split(tasks):
            continue
        if split_solution(tasks, f) is None:
            continue
        return tasks, f
    return list(TD_SPLIT_TASKS), TD_SPLIT_F


# ======================================================================
# ARINC 653 logic
# ======================================================================

PARTS = ("P1", "P2", "P3")

ARINC_TD = {
    "MAF": 20,
    "parts": {"P1": [("τa", 10, 2), ("τb", 20, 3)], "P2": [("τc", 20, 6)],
              "P3": [("τd", 20, 4)]},
    "max_wait": 8, "max_windows": 5,
}


def slots_from_windows(windows, MAF=20):
    s = [None] * MAF
    for a, b, p in windows:
        for t in range(a, b):
            s[t] = p
    return s


INTEGRATOR_TD = slots_from_windows([(0, 7, "P1"), (7, 13, "P2"), (13, 17, "P3")])
CORRIGE_TD = slots_from_windows([(0, 5, "P1"), (5, 10, "P2"), (10, 12, "P1"), (12, 13, "P2"),
                                 (13, 17, "P3")])


def demand(arinc, p):
    return sum(C * arinc["MAF"] // T for _, T, C in arinc["parts"][p])


def integrator_slots(arinc):
    t = 0
    windows = []
    for p in PARTS:
        windows.append((t, t + demand(arinc, p), p))
        t += demand(arinc, p)
    return slots_from_windows(windows, arinc["MAF"])


def simulate(arinc, slots, p):
    """RM inside the windows of partition p over one major frame (1 ms slots).
    Returns (trace: task name per slot or None, misses: list of (name, job, r, d, left, C))."""
    MAF = arinc["MAF"]
    tasks = arinc["parts"][p]
    prio = sorted(range(len(tasks)), key=lambda k: (tasks[k][1], k))
    rank = {k: n for n, k in enumerate(prio)}
    js = []
    for k in prio:
        name, T, C = tasks[k]
        for j in range(MAF // T):
            js.append([k, j, j * T, (j + 1) * T, C])
    trace = [None] * MAF
    for t in range(MAF):
        if slots[t] != p:
            continue
        ready = [jb for jb in js if jb[2] <= t < jb[3] and jb[4] > 0]
        if ready:
            jb = min(ready, key=lambda jb: (rank[jb[0]], jb[2]))
            jb[4] -= 1
            trace[t] = tasks[jb[0]][0]
    misses = [(tasks[k][0], j, r, d, left, tasks[k][2]) for k, j, r, d, left in js if left > 0]
    return trace, misses


def longest_wait(slots, p):
    """Longest cyclic interval without a window of p: (length, start, end)."""
    n = len(slots)
    idx = [i for i, s in enumerate(slots) if s == p]
    if not idx:
        return n, 0, n
    best = (-1, 0, 0)
    for a, b in zip(idx, idx[1:] + [idx[0] + n]):
        gap = b - a - 1
        if gap > best[0]:
            best = (gap, a + 1, b)
    return best


def count_windows(slots):
    """Number of partition windows in the cyclic table (the reserve is not a window)."""
    runs = sum(1 for i, s in enumerate(slots) if s is not None and (i == 0 or slots[i - 1] != s))
    if runs > 1 and slots[0] is not None and slots[0] == slots[-1]:
        runs -= 1
    return runs


def miss_text(arinc, slots, p, miss):
    name, j, r, d, left, C = miss
    have = sum(1 for t in range(r, d) if slots[t] == p)
    return ("%s : le %s job, activé à t = %d, devait finir avant t = %d ; il lui manque %d ms sur "
            "%d (%s n'a que %d ms de fenêtre dans [%d;%d[, partagés par RM)." % (
                name, ordinal(j + 1), r, d, left, C, p, have, r, d))


def check_arinc(arinc, slots):
    """All French errors of a window table (empty = correct)."""
    errs = []
    for p in PARTS:
        for m in simulate(arinc, slots, p)[1]:
            errs.append(miss_text(arinc, slots, p, m))
    gap, a, b = longest_wait(slots, "P1")
    if gap > arinc["max_wait"]:
        errs.append("Un événement pour P1 peut attendre %d ms (de t = %d à t = %d) > %d ms "
                    "autorisées." % (gap, a, b, arinc["max_wait"]))
    nw = count_windows(slots)
    if nw > arinc["max_windows"]:
        errs.append("%d fenêtres > %d autorisées : chaque changement de partition coûte "
                    "(changement de contexte et d'espace mémoire, caches et TLB à recharger)." % (
                        nw, arinc["max_windows"]))
    return errs


def random_table(arinc, rng):
    """Random structured window table: partition budgets cut into a few windows, shuffled."""
    MAF = arinc["MAF"]
    budget = {p: demand(arinc, p) for p in PARTS}
    reserve = MAF - sum(budget.values())
    extra = rng.randint(0, reserve)
    budget["P1"] += extra
    reserve -= extra
    blocks = []
    for p, nmax in (("P1", 4), ("P2", 2), ("P3", 2)):
        n = rng.randint(1, min(nmax, budget[p]))
        cuts = sorted(rng.sample(range(1, budget[p]), n - 1)) if n > 1 else []
        bounds = [0] + cuts + [budget[p]]
        blocks += [(p, bounds[k + 1] - bounds[k]) for k in range(n)]
    for _ in range(30):
        rng.shuffle(blocks)
        if all(blocks[k][0] != blocks[k + 1][0] for k in range(len(blocks) - 1)):
            break
    else:
        return None
    if reserve:
        blocks.insert(rng.randint(0, len(blocks)), (None, reserve))
    slots = []
    for p, n in blocks:
        slots += [p] * n
    return slots


def arinc_bounds(arinc, rng, samples=1500):
    """Bounds (max wait, max windows) met by a found table, which is returned too."""
    feasible = []
    for _ in range(samples):
        s = random_table(arinc, rng)
        if s is None or any(simulate(arinc, s, p)[1] for p in PARTS):
            continue
        feasible.append((count_windows(s), longest_wait(s, "P1")[0], s))
    if not feasible:
        return None
    wmin = min(w for w, _, _ in feasible)
    best = min((x for x in feasible if x[0] <= wmin + 1), key=lambda x: (x[1], x[0]))
    # the extra constraints must bite: some deadline-feasible table has to violate them
    if not any(w > best[0] or g > best[1] for w, g, _ in feasible):
        return None
    return best[1], best[0], best[2]


def random_arinc(rng=random):
    for _ in range(300):
        Ta = rng.choice([10, 10, 5])
        Ca = rng.choice([1, 2] if Ta == 5 else [1, 2, 3])
        arinc = {"MAF": 20, "parts": {
            "P1": [("τa", Ta, Ca), ("τb", 20, rng.randint(2, 4))],
            "P2": [("τc", 20, rng.randint(4, 7))],
            "P3": [("τd", 20, rng.randint(2, 5))]}}
        total = sum(demand(arinc, p) for p in PARTS)
        if not 14 <= total <= 18:
            continue
        if not simulate(arinc, integrator_slots(arinc), "P1")[1]:
            continue
        b = arinc_bounds(arinc, rng)
        if b is None:
            continue
        arinc["max_wait"], arinc["max_windows"], arinc["solution"] = b
        return arinc
    return dict(ARINC_TD, solution=CORRIGE_TD)


# ======================================================================
# Self-test
# ======================================================================

def selftest():
    # course example
    tasks = course_tasks()
    assert major_cycle(tasks) == 16
    assert check_placement(tasks, 4, COURSE_TABLE) == []
    assert frame_is_valid(tasks, 4) and frame_is_valid(tasks, 2)
    assert frame_reasons(tasks, 8)[0][0] == "window"     # A released at 4 needs [4;8[
    assert frame_reasons(tasks, 3)[0] == ("H",)
    assert frame_reasons(tasks, 1)[0] == ("cmax",)
    bad = [["A", "B", "C"], ["A"], ["A", "B"], ["A", "D"]]
    assert any("DÉPASSEMENT" in e for e in check_placement(tasks, 4, bad))

    # TD 2, cyclic executive (a)-(f)
    td = TD_TASKS
    assert major_cycle(td) == 20 and abs(utilization(td) - 0.7) < EPS
    valid = [f for f in TD_CANDIDATES if frame_is_valid(td, f)]
    assert valid == [5], valid
    assert ("cmax",) in frame_reasons(td, 2)
    for f in (4, 10, 20):
        rs = frame_reasons(td, f)
        assert any(r[0] == "window" and r[1] == 0 and r[3] == 5 for r in rs), (f, rs)
        assert all(r[0] == "window" for r in rs)
    assert solve(td, 5) == TD_TABLE, solve(td, 5)
    assert check_placement(td, 5, TD_TABLE) == []
    assert check_placement(td, 5, [["A", "B"], ["A"], ["A", "B"], ["A", "C"]]) == []
    miss = check_placement(td, 5, [["A", "B"], [], ["A", "B", "C"], ["A"]])
    assert any("2e job de A, activé à t = 5" in e for e in miss), miss
    msg = check_placement(td, 4, [[]] * 5)
    assert any("2e job de A, activé à t = 5, n'a pas de trame qui commence après 5 et finit "
               "avant 10" in e for e in msg), msg
    tdd = td + [TD_D]
    loads = [sum(t.C for t in td if t.name in fr) for fr in TD_TABLE]
    assert loads == [4, 5, 4, 1]
    assert [k for k, l in enumerate(loads) if l + TD_D.C <= 5] == [3]
    assert check_placement(tdd, 5, [["A", "B"], ["A", "C"], ["A", "B"], ["A", "D"]]) == []
    # (f) C = 5: no table without splitting, for any f; split 4 + 1 works
    assert no_table_without_split(TD_SPLIT_TASKS)
    names, room, obst = split_obstacle(TD_SPLIT_TASKS, 5)
    assert names == ["A"] and room == 4 and [t.name for t in obst] == ["C"]
    st = make_split(TD_SPLIT_TASKS, 2, [4, 1])
    good = [["A", "B"], ["A", "C1"], ["A", "B"], ["A", "C2"]]
    assert solve(st, 5) is not None
    assert check_placement(st, 5, good) == []
    wrong_order = [["A", "B"], ["A", "C2"], ["A", "B"], ["A", "C1"]]
    assert any("APRÈS" in e for e in check_placement(st, 5, wrong_order))
    assert split_solution(TD_SPLIT_TASKS, 5) is not None

    # generators
    rng = random.Random(1)
    for _ in range(40):
        t = random_nonharmonic(rng)
        H = major_cycle(t)
        assert H != max(x.T for x in t), t
        vf = [d for d in divisors(H) if d < H and frame_is_valid(t, d)]
        assert vf and min(x.T for x in t) not in vf, (t, vf)
        cands = frame_candidates(t, rng)
        assert any(frame_is_valid(t, f) for f in cands) and len(cands) >= 3, (t, cands)
        for f in vf:
            assert check_placement(t, f, solve(t, f)) == []
    for _ in range(15):
        t, f = tight_tasks(rng)
        assert 0.85 - EPS <= utilization(t) <= 1 + EPS
        assert first_fit(t, f)[0] is None and solve(t, f) is not None, t
        assert check_placement(t, f, solve(t, f)) == []
    for _ in range(5):
        t, f = random_split_tasks(rng)
        assert no_table_without_split(t)
        idx, pieces, st, table = split_solution(t, f)
        assert check_placement(st, f, table) == []

    # TD 2, ARINC 653
    a = ARINC_TD
    assert [demand(a, p) for p in PARTS] == [7, 6, 4]
    assert a["MAF"] - sum(demand(a, p) for p in PARTS) == 3
    trace, misses = simulate(a, INTEGRATOR_TD, "P1")
    assert trace[:5] == ["τa", "τa", "τb", "τb", "τb"]
    assert [(m[0], m[1], m[3]) for m in misses] == [("τa", 1, 20)], misses
    assert not simulate(a, INTEGRATOR_TD, "P2")[1] and not simulate(a, INTEGRATOR_TD, "P3")[1]
    assert check_arinc(a, CORRIGE_TD) == []
    assert longest_wait(CORRIGE_TD, "P1") == (8, 12, 20)
    assert count_windows(CORRIGE_TD) == 5
    naive = slots_from_windows([(0, 5, "P1"), (5, 11, "P2"), (11, 15, "P3"), (15, 17, "P1")])
    assert not any(simulate(a, naive, p)[1] for p in PARTS)
    assert any("attendre" in e for e in check_arinc(a, naive))       # wait 10 > 8
    for _ in range(5):
        v = random_arinc(rng)
        assert simulate(v, integrator_slots(v), "P1")[1]
        assert check_arinc(v, v["solution"]) == []
    print("executif.py selftest: OK")
    return True


# ======================================================================
# Coverage cases (stable ids, see ui_common.Coverage)
# ======================================================================

ELIM_KINDS = ("valid", "H", "cmax", "window", "load")
ELIM_TXT = {"valid": "valide", "H": "ne divise pas H", "cmax": "f < Cmax",
            "window": "un job sans trame complète", "load": "trop chargée"}
ARINC_QCM = [
    ("Étape d (i) : P3 contient un pointeur fou et boucle parfois indéfiniment. AVEC ARINC 653, "
     "que voient les commandes de vol (P1) ?",
     ["Rien : la MMU arrête le pointeur par une faute dans P3, et la boucle est préemptée à la "
      "fin de la fenêtre de P3.",
      "Le pointeur fou peut corrompre la pile de τa, mais la boucle est bornée.",
      "P3 garde le processeur : P1 manque ses échéances jusqu'au redémarrage."],
     ["isolation spatiale : la MMU confine P3 dans son espace mémoire (§2.4)",
      "isolation temporelle : la fenêtre fixe de P3 borne sa boucle"]),
    ("Étape d (ii) : mêmes défauts, mais les quatre tâches tournent sous un même RTOS léger (RM), "
     "τd placée avant τb à période égale. Que se passe-t-il ?",
     ["Espace d'adressage commun : le pointeur peut corrompre τa et τb ; τd ne rend jamais la "
      "main, τb et τc ne s'exécutent plus, seule τa (plus prioritaire) survit.",
      "Rien de grave : RM garantit les échéances de τa et τb tant que U < 1.",
      "Tout s'arrête, τa comprise, car τd est la plus prioritaire."],
     ["sans partitions : un seul espace d'adressage, le pointeur fou atteint tout le monde (§2.4)",
      "RM global : τd qui boucle bloque toutes les tâches moins prioritaires qu'elle"]),
]


def coverage_items():
    items = []

    def add(cid, group, hidden, full):
        items.append({"id": cid, "group": group, "hidden": hidden,
                      "full": "%s → %s" % (hidden, full)})
    g = "Niveau 1 — exemple du cours"
    add("L1/H", g, "cycle majeur H", "ppcm(4, 8, 16) = 16")
    add("L1/f", g, "choisir une trame f valide", "f = 2 ou 4")
    add("L1/table", g, "construire la table (f = 4)", "listing 2.1")
    g = "Niveau 2 — TD 2"
    add("L2/UH", g, "(a) U et H", "U = 0,7 ; H = 20")
    for f in TD_CANDIDATES:
        add("L2/elim/f%d" % f, g, "(b-c) f = %d : valide ou pourquoi ?" % f,
            short_reason(TD_TASKS, f))
    add("L2/table", g, "(d) table avec f = 5", "A partout, B une trame sur deux, C seule")
    add("L2/D", g, "(e) où placer D (T=20, C=2) ?", "la seule trame avec 2 ms libres")
    g = "Niveau 3 — périodes non harmoniques"
    add("L3/H", g, "cycle majeur H", "ppcm, pas la plus grande période")
    for k in ELIM_KINDS:
        add("L3/elim/" + k, g, "éliminer un f (cas « %s »)" % ELIM_TXT[k],
            "raison : " + ELIM_TXT[k])
    add("L3/table", g, "construire la table", "jobs les plus contraints d'abord")
    g = "Niveau 4 — placement serré"
    add("L4/H", g, "cycle majeur H", "ppcm des périodes")
    add("L4/table", g, "table serrée (le glouton échoue)", "jobs les plus contraints d'abord")
    g = "Niveau 5 — découpage"
    add("L5/exists", g, "une table sans découpage ?", "non, pour aucun f")
    add("L5/split", g, "découper une tâche", "2 morceaux qui tiennent dans les trames")
    add("L5/table", g, "placer les morceaux", "dans l'ordre, chacun dans sa fenêtre")
    g = "Niveau 6 — ARINC 653"
    add("L6/a", g, "(a) demande de chaque partition", "Σ (MAF / T) × C")
    add("L6/b", g, "(b) table de l'intégrateur : qui rate ?", "τa (trop longue absence de P1)")
    add("L6/c", g, "(c) construire la table de fenêtres", "échéances + attente + nb fenêtres")
    add("L6/wait", g, "attente max d'un événement de P1", "plus long trou sans P1 (cyclique)")
    add("L6/d1", g, "(d-i) défaut de P3 avec ARINC 653", "rien ne se voit dans P1")
    add("L6/d2", g, "(d-ii) même défaut sans partitions", "seule τa survit")
    return items


def elim_kind(tasks, f):
    rs = frame_reasons(tasks, f)
    return rs[0][0] if rs else "valid"


def favored(options, todo, rng=random, bias=0.85):
    """options: list of (value, case ids). Prefer a value touching a case not done yet / failed."""
    todo = set(todo)
    fresh = [v for v, ids in options if todo & set(ids)]
    if fresh and rng.random() < bias:
        return rng.choice(fresh)
    return rng.choice([v for v, _ in options])


def level3_instance(todo, rng=random, force=None, draws=12):
    """(tasks, candidates) of level 3, preferring instances that ask cases not done yet;
    force = an elimination kind that must be among the candidates."""
    opts = []
    for _ in range(400 if force else draws):
        tasks = random_nonharmonic(rng)
        cands = frame_candidates(tasks, rng)
        kinds = {elim_kind(tasks, f) for f in cands}
        if force and force not in kinds:
            continue
        opts.append(((tasks, cands), ["L3/elim/" + k for k in kinds]))
        if force:
            break
    return favored(opts, todo, rng)


def card_texts(tasks, note="", reveal=()):
    """Every text written under the task cards; U and H only once revealed (asked before)."""
    out = []
    shown = []
    if "H" in reveal:
        shown.append("H = %d" % major_cycle(tasks))
    if "U" in reveal:
        shown.append("U = %s" % fmt(utilization(tasks)))
    if shown:
        out.append("   |   ".join(shown))
    out.append(note or "(unités : ms ; un job activé à r = k·T doit finir avant r + D)")
    return out


def selftest_coverage():
    items = coverage_items()
    ids = [it["id"] for it in items]
    assert len(ids) == len(set(ids)) == 29, len(ids)
    assert all(it["hidden"] and it["full"] and it["group"] for it in items)
    rng = random.Random(6)
    for k in ELIM_KINDS:                  # every level-3 elimination case can be drawn
        tasks, cands = level3_instance(set(), rng, force=k)
        assert k in {elim_kind(tasks, f) for f in cands}, k
    hits = 0                              # the normal draw favours cases not done yet
    for _ in range(100):
        tasks, cands = level3_instance({"L3/elim/load"}, rng)
        hits += "load" in {elim_kind(tasks, f) for f in cands}
    assert hits > 70, hits
    # no value asked to the player is written before the answer (student's bug report)
    for tasks in (course_tasks(), TD_TASKS, random_nonharmonic(rng), tight_tasks(rng)[0]):
        before = " ".join(card_texts(tasks, "note"))
        assert "U =" not in before and "H =" not in before, before
        after = " ".join(card_texts(tasks, "", ("U", "H")))
        assert "U = %s" % fmt(utilization(tasks)) in after and "H = " in after
    assert "0,7" not in " ".join(card_texts(TD_TASKS))
    print("executif.py coverage selftest: OK (%d cases)" % len(ids))


# ======================================================================
# GUI
# ======================================================================

from ui_common import SANS, MONO

FONT = (SANS, 13)
FONT_B = (SANS, 13, "bold")
FONT_BIG = (SANS, 17, "bold")
FONT_S = (SANS, 11)
FONT_SB = (SANS, 11, "bold")
FONT_MONO = (MONO, 11)
BG = "#1f2430"
FG = "#f0f0f0"
OK = "#5fd068"
BAD = "#ff6b6b"
ACCENT = "#ffd166"
PAPER = "#fbfbf7"
TASK_COLORS = {"A": "#e76f51", "B": "#2a9d8f", "C": "#e9c46a", "D": "#8ab17d", "E": "#9b5de5",
               "P1": "#d62828", "P2": "#457b9d", "P3": "#f4a261", None: "#eeeeee",
               "τa": "#ff8fa3", "τb": "#c9184a"}
LEVELS = 6
LEVEL_NAMES = {1: "exemple du cours", 2: "exercice du TD 2", 3: "périodes non harmoniques",
               4: "placement serré", 5: "découpage", 6: "ARINC 653"}
NOVELTY = {
    1: "Échauffement : l'exemple du cours, périodes harmoniques (4, 8, 16).",
    2: "Nouveau : chaque job doit trouver une trame complète entre son activation et son "
       "échéance ; élimine chaque f en donnant la raison.",
    3: "Nouveau : périodes non harmoniques — H n'est plus la plus grande période, et la bonne "
       "trame n'est pas la plus petite.",
    4: "Nouveau : placement serré (U ≥ 0,85) et échéances D < T — « chaque job dans la première "
       "trame libre » échoue.",
    5: "Nouveau : aucune table sans découpage n'existe — découpe une tâche en morceaux.",
    6: "Nouveau : ARINC 653 — RM dans les fenêtres de chaque partition, délai d'attente et "
       "nombre de fenêtres bornés.",
}
ELIM_REASONS = [("valid", "valide"), ("H", "ne divise pas H"), ("cmax", "f < Cmax"),
                ("window", "un job sans trame complète…"), ("load", "trop chargée")]
WINDOW_RULE = ("le timer n'interrompt qu'aux DÉBUTS de trame : la liste s'exécute d'un bloc dès "
               "le début (listing 2.1 : while (!frame_tick); puis les appels)")


def color_of(name):
    if name in TASK_COLORS:
        return TASK_COLORS[name]
    return TASK_COLORS.get(name[:1], "#cccccc")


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
    banner = ColorText(parent, font=FONT, bg=PAPER, width=60, **kw)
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


def split_sentences(text):
    parts = re.split(r"(?<=[.!?])\s+(?=[A-ZÀ-ÖØ-Þ«(])", text.strip())
    return [p.strip().rstrip(".") for p in parts if p.strip()]


class App:
    W, H = 900, 330
    X0, X1 = 50, 860

    def __init__(self, root, rng=random):
        import tkinter as tk
        from ui_common import Coverage
        self.tk = tk
        self.root = root
        self.rng = rng
        root.title("Construis l'exécutif cyclique — SysTRe 2.1 / 2.4")
        root.configure(bg=BG)
        self.score = self.total = 0
        self.level = 1
        self.visits = {}
        self.phase = None
        self.tasks = []
        self.ptasks = []
        self.cov = Coverage("executif", coverage_items(), self.play_case)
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

        self.prompt = make_banner(root, max_lines=5)
        self.prompt.pack(fill="x", padx=10, pady=(2, 0))
        self.canvas = tk.Canvas(root, width=self.W, height=self.H, bg=PAPER, highlightthickness=0)
        self.canvas.pack(padx=10, pady=4)
        self.canvas.bind("<Button-1>", self.on_click)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.palette = tk.Frame(root, bg=BG)
        self.palette.pack(fill="x", padx=10)
        self.controls = tk.Frame(root, bg=BG)
        self.controls.pack(fill="x", padx=10, pady=3)
        for fr in (self.palette, self.controls):
            sp = tk.Frame(fr, bg=BG, width=1, height=1)
            sp.spacer = True
            sp.pack(side="left")
        self.feedback = make_banner(root, max_lines=7)
        self.feedback.pack(fill="x", padx=10, pady=(3, 0))
        # small timeline under an explanation (job without a complete frame), hidden otherwise
        self.mini = tk.Canvas(root, width=self.W, height=64, bg=PAPER, highlightthickness=0)
        self.start_level()

    # ---------- helpers ----------
    def _button(self, parent, text, cmd, color="#3b4a6b", font=FONT_B, pady=3, **kw):
        fg = "#1f2430" if _is_light(color) else "white"
        return self.tk.Button(parent, text=text, command=cmd, font=font, bg=color, fg=fg,
                              activebackground="#556", activeforeground="white", relief="flat",
                              padx=7, pady=pady, **kw)

    def clear(self, frame):
        # a 1-px spacer stays in the frame: a Tk frame whose last child is destroyed keeps its
        # old height (no geometry propagation without children)
        for w in frame.winfo_children():
            if not getattr(w, "spacer", False):
                w.destroy()

    def update_score(self):
        self.score_lbl.config(text="Score : %d / %d" % (self.score, self.total))
        self.level_lbl.config(text="Niveau %d/%d — %s" % (self.level, LEVELS,
                                                          LEVEL_NAMES[self.level]))
        for k, b in self.level_btns.items():
            b.config(bg="#c9184a" if k == self.level else "#3b4a6b")

    def names(self):
        return sorted({t.name for t in list(self.tasks) + list(self.ptasks)}, key=len,
                      reverse=True)

    def colorize(self, text):
        """Task / piece / partition names in the colour of their blocks on the drawing."""
        names = self.names() + ["P1", "P2", "P3", "τa", "τb"]
        rx = r"(?<![\w'’])(%s)(?![\w'’])" % "|".join(re.escape(n) for n in names)
        return re.sub(rx, lambda m: "{%s|%s}" % (m.group(1), m.group(1)), text)

    def ask(self, *lines):
        self.prompt.set("\n".join(lines))

    def say(self, ok, answer, bullets=()):
        if ok is None:
            head = "{#b7791f|%s}" % answer
        else:
            head = "{#1e8449|✔ Bravo !}" if ok else "{#c0392b|✘ Réponse :} " + answer
        lines = [head] + [b if b.startswith("- ") else "- " + b for b in bullets]
        self.feedback.set("\n".join(lines))
        self.hide_mini()
        if getattr(self, "pending_frise", None):
            self.show_window_frise(*self.pending_frise)
            self.pending_frise = None

    def warn(self, text):
        self.feedback.set("{#c0392b|%s}" % text)

    def mark(self, ok, answer, bullets=(), case=None):
        """Explanation: line 1 = verdict (and the answer if wrong), then short course bullets."""
        self.total += 1
        self.score += 1 if ok else 0
        self.say(ok, answer, bullets)
        if case:
            self.cov.record(case, ok)
        self.update_score()

    def error_bullets(self, errs, cap=3):
        out = [self.colorize(e.rstrip(".")) for e in errs[:cap]]
        if len(errs) > cap:
            out.append("… et %d autre%s erreur%s" % ((len(errs) - cap,) + ("s", "s") * (
                len(errs) - cap > 1) + ("", "") * (len(errs) - cap == 1)))
        return out

    def replay(self):
        self.score = self.total = 0
        self.visits = {}
        self.goto(1)

    def goto(self, lvl, jump=None):
        self.level = lvl
        self.start_level(jump)

    def play_case(self, case_id):
        """Coverage panel: replay exactly this step (the steps before it are skipped)."""
        parts = case_id.split("/")
        self.goto(int(parts[0][1]), jump="/".join(parts[1:]))

    def next_level_button(self):
        if self.level >= LEVELS:
            self.ask("🏁 **Tous les niveaux sont faits : %d / %d.**" % (self.score, self.total),
                     "« Rejouer » pour recommencer (les niveaux 3 à 6 changent à chaque passage), "
                     "ou double-clic sur un cas de la couverture.")
            return
        self._button(self.controls, "Niveau suivant ▶", lambda: self.goto(self.level + 1),
                     color="#3a7d44").pack(side="left", padx=4)

    def ask_entries(self, labels, callback, button="Valider", width=6):
        self.clear(self.controls)
        entries = []
        for lab in labels:
            self.tk.Label(self.controls, text=lab, font=FONT_B, bg=BG, fg=ACCENT).pack(
                side="left", padx=(8, 2))
            e = self.tk.Entry(self.controls, font=FONT_BIG, width=width)
            e.pack(side="left", padx=2)
            entries.append(e)
        entries[0].focus_set()
        go = lambda *_: callback(*[e.get() for e in entries])
        for e in entries:
            e.bind("<Return>", go)
        self._button(self.controls, button, go).pack(side="left", padx=8)
        self.entries = entries
        return entries

    @staticmethod
    def parse_num(s):
        return float(s.strip().replace(",", "."))

    def start_level(self, jump=None):
        self.canvas.delete("all")
        self.clear(self.palette)
        self.clear(self.controls)
        self.feedback.set("")
        self.hide_mini()
        self.phase = None
        self.ptasks = []
        self.visits[self.level] = self.visits.get(self.level, 0) + 1
        self.first_visit = self.visits[self.level] == 1
        self.novelty.config(text=NOVELTY[self.level])
        self.update_score()
        getattr(self, "start_level%d" % self.level)(jump)

    def draw_task_cards(self, tasks, note="", reveal=()):
        c = self.canvas
        c.delete("all")
        c.config(height=245)              # cards only: keep the window low
        self.card_args = (tasks, note)
        n = len(tasks)
        step = min(230, (self.W - 60) / n)
        w = step - 24
        x0 = (self.W - (n * step - 24)) / 2
        for k, t in enumerate(tasks):
            x = x0 + k * step
            c.create_rectangle(x, 15, x + w, 155, fill=color_of(t.name), outline="#333", width=2)
            c.create_text(x + w / 2, 40, text="Tâche " + t.name, font=FONT_BIG)
            c.create_text(x + w / 2, 77, text="période T = %d" % t.T, font=FONT_B)
            c.create_text(x + w / 2, 105, text="durée C = %s" % fmt(t.C), font=FONT_B)
            c.create_text(x + w / 2, 135, text="échéance D = %d" % t.D if t.D != t.T else
                          "échéance D = T", font=FONT_S)
        # U and H are written only once the player has answered them
        y = 182
        for k, txt in enumerate(card_texts(tasks, note, reveal)):
            c.create_text(self.W / 2, y, text=txt, font=FONT_B if k == 0 and len(
                card_texts(tasks, note, reveal)) > 1 else FONT_S, fill="#264653",
                width=self.W - 60, justify="center")
            y += 34

    def reveal_cards(self, *what):
        self.draw_task_cards(*self.card_args, reveal=what)

    # ---------- mini timeline under an explanation ----------
    def hide_mini(self):
        self.mini.pack_forget()

    def show_window_frise(self, tasks, f, jb):
        """Frame(s) around a job that has no complete frame: release, deadline, frames."""
        m = self.mini
        m.delete("all")
        t = tasks[jb.i]
        col = color_of(t.name)
        a = (jb.r // f) * f
        first = -(-jb.r // f) * f
        b = max(jb.d, first + f)
        b = -(-b // f) * f
        span = max(b - a, 1)
        x = lambda tt: 70 + (tt - a) * (self.W - 140) / span
        for k in range(a, b, f):
            fill, label = "#ffffff", ""
            if k < jb.r < k + f:
                fill, label = "#f8c9c9", "trame lancée à t = %d < %d" % (k, jb.r)
            elif k == first:
                fill, label = "#fde2b8", "finit à %d > échéance %d" % (k + f, jb.d)
            m.create_rectangle(x(k), 22, x(k + f), 44, fill=fill, outline="#264653", width=2)
            m.create_line(x(k), 12, x(k), 22, arrow="last", fill="#264653")
            m.create_text(x(k), 56, text=str(k), font=FONT_S)
            if label:
                m.create_text((x(k) + x(k + f)) / 2, 33, text=label, font=FONT_S)
        m.create_text(x(b), 56, text=str(b), font=FONT_S)
        m.create_line(x(jb.r), 4, x(jb.r), 46, arrow="last", width=3, fill=col)
        m.create_text(x(jb.r) - 5, 9, anchor="e", font=FONT_SB, fill=col,
                      text="%s activé à %d" % (t.name, jb.r))
        m.create_line(x(jb.d), 14, x(jb.d), 50, width=4, fill="#d62828")
        m.create_text(x(jb.d) + 5, 9, anchor="w", font=FONT_SB, fill="#d62828",
                      text="échéance %d" % jb.d)
        m.create_text(6, 33, anchor="w", font=FONT_S, text="f = %d" % f)
        m.pack(fill="x", padx=10, pady=(0, 4), after=self.feedback)

    def reason_bullets(self, tasks, f, show_frise=True):
        """Course bullets of every reason eliminating f (window: why not start mid-frame)."""
        rs = frame_reasons(tasks, f)
        if not rs:
            return [self.colorize(valid_text(tasks, f)) + " (§2.1)"]
        out = [self.colorize(reason_text(tasks, f, r).rstrip(".")) for r in rs
               if r[0] != "window"]
        win = [r for r in rs if r[0] == "window"]
        if win:
            jb = [j for j in jobs(tasks, f) if (j.i, j.j) == (win[0][1], win[0][2])][0]
            name = tasks[jb.i].name
            line = self.colorize("le %s job de %s est activé à t = %d, échéance %d : aucune trame "
                                 "entière dans [%d;%d] (§2.1)" % (ordinal(jb.j + 1), name, jb.r,
                                                                  jb.d, jb.r, jb.d))
            if len(win) > 1:
                line += " — et %d autre%s job%s" % ((len(win) - 1,) + ("s", "s") * (
                    len(win) > 2) + ("", "") * (len(win) == 2))
            out.append(line)
            if jb.r % f:
                k = (jb.r // f) * f
                out.append(WINDOW_RULE)
                out.append(self.colorize("dans [%d;%d[, %s partirait à t = %d, AVANT son activation "
                                         "(%d) : aucun timer pour attendre %d en milieu de trame"
                                         % (k, k + f, name, k, jb.r, jb.r)))
            if show_frise:                # drawn under the explanation by the next say()
                self.pending_frise = (tasks, f, jb)
        return out

    # ---------- shared step: major cycle ----------
    def step_major(self, then):
        self.after_major = then
        self.ask("**Étape 1** : calcule le CYCLE MAJEUR H.",
                 "- le timer redémarre la table toutes les H ms : H = ppcm des périodes (§2.1)")
        self.ask_entries(["H ="], self.submit_major)

    def submit_major(self, s):
        try:
            v = int(s.strip())
        except ValueError:
            self.warn("Entre un entier.")
            return
        H = major_cycle(self.tasks)
        Ts = sorted(set(t.T for t in self.tasks))
        bullets = ["la table rejoue tous les jobs du cycle : H = ppcm des périodes (§2.1)"]
        if H != max(Ts):
            bullets.append("attention : H n'est PAS la plus grande période (%d)" % max(Ts))
        self.mark(v == H, "H = ppcm(%s) = **%d**" % (", ".join(str(p) for p in Ts), H), bullets,
                  "L%d/H" % self.level)
        self.reveal_cards("H", "U")
        self.after_major()

    # ---------- level 1: course example ----------
    def start_level1(self, jump=None):
        self.tasks = course_tasks()
        self.draw_task_cards(self.tasks)
        if jump == "f":
            self.reveal_cards("H", "U")
            self.l1_frame()
        elif jump == "table":
            self.start_placement(self.tasks, 4, self.finish_cyclic)
        else:
            self.step_major(self.l1_frame)

    def l1_frame(self):
        self.clear(self.controls)
        self.ask("**Étape 2** : choisis une TRAME MINEURE f valide.",
                 "- le timer démarre chaque trame ; chaque job doit avoir une trame ENTIÈRE entre "
                 "son activation et son échéance (§2.1)")
        for f in COURSE_CANDIDATES:
            self._button(self.controls, "f = %d" % f, lambda f=f: self.l1_pick(f)).pack(
                side="left", padx=5)

    def l1_pick(self, f):
        ok = frame_is_valid(self.tasks, f)
        valid = [d for d in COURSE_CANDIDATES if frame_is_valid(self.tasks, d)]
        self.mark(ok, "f = " + " ou ".join(map(str, valid)),
                  self.reason_bullets(self.tasks, f, show_frise=False) +
                  ["on continue avec f = 4, comme le listing 2.1 (la plus grande valide)"],
                  "L1/f")
        self.start_placement(self.tasks, 4, self.finish_cyclic)

    # ---------- level 2: TD exercise ----------
    def start_level2(self, jump=None):
        self.tasks = list(TD_TASKS)
        self.draw_task_cards(self.tasks, "TD 2, « Construire un exécutif cyclique » : chaque "
                             "traitement s'exécute une fois par période et finit avant la "
                             "suivante.")
        if jump and jump.startswith("elim"):
            self.reveal_cards("H", "U")
            self.start_elimination(TD_CANDIDATES, self.l2_after_elim)
        elif jump == "table":
            self.reveal_cards("H", "U")
            self.start_placement(self.tasks, 5, self.l2_add_d)
        elif jump == "D":
            self.ptasks, self.f = list(self.tasks), 5
            self.table = [list(fr) for fr in TD_TABLE]
            self.draw_frames()
            self.l2_add_d()
        else:
            self.ask("**Question (a)** : calcule le taux d'utilisation U et le cycle majeur H.")
            self.ask_entries(["U =", "H ="], self.l2_submit_uh)

    def l2_submit_uh(self, su, sh):
        try:
            u, h = self.parse_num(su), int(sh.strip())
        except ValueError:
            self.warn("Entre un nombre pour U (ex. 0,5) et un entier pour H.")
            return
        ok = abs(u - 0.7) < 0.011 and h == 20
        self.mark(ok, "U = **0,7** et H = **20 ms**",
                  ["U = Σ C/T = 1/5 + 3/10 + 4/20 = 0,7 (§2.1)", "H = ppcm(5, 10, 20) = 20 ms"],
                  "L2/UH")
        self.reveal_cards("U", "H")
        self.start_elimination(TD_CANDIDATES, self.l2_after_elim)

    def l2_after_elim(self):
        self.start_placement(self.tasks, 5, self.l2_add_d)

    def l2_add_d(self):
        self.phase = None
        self.clear(self.controls)
        self.clear(self.palette)
        dur = {t.name: t.C for t in self.ptasks}
        loads = [sum(dur[n] for n in fr) for fr in self.table]
        self.ask("**Question (e)** : on ajoute la tâche D (T = 20 ; C = 2). Dans quelle trame la "
                 "places-tu ?", "- charges de ta table : lis-les au-dessus de chaque trame")
        for k in range(len(self.table)):
            self._button(self.controls, "trame %d" % k, lambda k=k: self.l2_answer_d(k)).pack(
                side="left", padx=4)
        self.d_loads = loads

    def l2_answer_d(self, k):
        loads = self.d_loads
        room = [i for i, l in enumerate(loads) if l + TD_D.C <= 5 + EPS]
        ok = k in room
        self.mark(ok, ("trame " + " ou ".join(map(str, room))) if room else "aucune trame",
                  ["charges de ta table : %s ms, pour f = 5" % ", ".join(fmt(l) for l in loads),
                   ("seule%s la trame %s a 2 ms libres" % ("" if len(room) == 1 else "s",
                                                           ", ".join(map(str, room))))
                   if room else "aucune trame n'a 2 ms libres : il faut refaire la table"],
                  "L2/D")
        if room:
            self.table[k if ok else room[0]].append("D")
            self.ptasks = self.ptasks + [TD_D]
            self.draw_frames()
        self.finish_cyclic()

    # ---------- shared step: justified elimination of f ----------
    def start_elimination(self, candidates, then):
        self.clear(self.controls)
        self.elim_then = then
        self.elim_cands = list(candidates)
        self.elim_done = {}
        self.elim_rows = {}
        H = major_cycle(self.tasks)
        self.ask("**Élimine les mauvaises trames** : pour chaque f, « valide » ou la raison qui "
                 "l'élimine.",
                 "- H = **%d**, Cmax = **%s** ; pour un job sans trame, donne sa tâche et son "
                 "instant d'activation" % (H, fmt(max(t.C for t in self.tasks))))
        for f in candidates:
            row = self.tk.Frame(self.controls, bg=BG)
            row.pack(fill="x", pady=1)
            self.tk.Label(row, text="f = %d :" % f, font=FONT_B, bg=BG, fg=ACCENT, width=7).pack(
                side="left")
            for code, lab in ELIM_REASONS:
                cmd = (lambda f=f: self.elim_job_form(f)) if code == "window" else (
                    lambda f=f, code=code: self.answer_elim(f, code))
                self._button(row, lab, cmd, font=FONT_S, pady=1).pack(side="left", padx=2)
            self.elim_rows[f] = row

    def elim_job_form(self, f):
        if f in self.elim_done:
            return
        row = self.elim_rows[f]
        for w in row.winfo_children()[1:]:
            w.destroy()
        var = self.tk.StringVar(value=self.tasks[0].name)
        self.tk.Label(row, text="le job de", font=FONT_S, bg=BG, fg=FG).pack(side="left")
        om = self.tk.OptionMenu(row, var, *[t.name for t in self.tasks])
        om.config(font=FONT_S)
        om.pack(side="left")
        self.tk.Label(row, text="activé à t =", font=FONT_S, bg=BG, fg=FG).pack(side="left")
        e = self.tk.Entry(row, font=FONT_B, width=4)
        e.pack(side="left")
        e.focus_set()
        go = lambda *_: self.answer_elim(f, "window", var.get(), e.get())
        e.bind("<Return>", go)
        self._button(row, "OK", go, font=FONT_S).pack(side="left", padx=4)

    def answer_elim(self, f, code, name=None, t=None):
        if f in self.elim_done:
            return
        rs = frame_reasons(self.tasks, f)
        if code == "valid":
            ok = not rs
        elif code == "window":
            try:
                tv = int(str(t).strip())
            except ValueError:
                self.warn("Indique l'instant d'activation du job (un entier).")
                return
            ok = any(r[0] == "window" and self.tasks[r[1]].name == name and r[3] == tv
                     for r in rs)
        else:
            ok = any(r[0] == code for r in rs)
        self.elim_done[f] = ok
        label = short_reason(self.tasks, f)
        if ok and code == "window":
            label = "job de %s à t = %d sans trame" % (name, tv)
        case = ("L2/elim/f%d" % f) if self.level == 2 else "L3/elim/" + elim_kind(self.tasks, f)
        bullets = self.reason_bullets(self.tasks, f)
        self.mark(ok, "f = %d : %s" % (f, self.colorize(short_reason(self.tasks, f))), bullets,
                  case)
        row = self.elim_rows[f]
        for w in row.winfo_children()[1:]:
            w.destroy()
        self.tk.Label(row, text=("✔ " if ok else "✘ ") + label,
                      font=FONT_SB, bg=BG, fg=OK if ok else BAD).pack(side="left", padx=6)
        if len(self.elim_done) == len(self.elim_cands):
            valid = [d for d in self.elim_cands if frame_is_valid(self.tasks, d)]
            self.elim_f = max(valid)
            more = ("" if len(valid) == 1 else " (la plus grande valide : moins d'interruptions "
                    "du timer)")
            self._button(self.controls, "Placer les tâches avec f = %d%s ▶" % (self.elim_f, more),
                         self.elim_then, color="#3a7d44").pack(anchor="w", pady=4)

    # ---------- level 3: non-harmonic periods ----------
    def start_level3(self, jump=None):
        force = jump.split("/")[1] if jump and jump.startswith("elim") else None
        self.tasks, cands = level3_instance(self.cov.todo(), self.rng, force)
        self.draw_task_cards(self.tasks)
        if force:
            self.reveal_cards("H", "U")
            self.start_elimination(cands, self.l3_after_elim)
        elif jump == "table":
            self.reveal_cards("H", "U")
            self.elim_f = max(d for d in divisors(major_cycle(self.tasks))
                              if d < major_cycle(self.tasks) and frame_is_valid(self.tasks, d))
            self.l3_after_elim()
        else:
            self.step_major(lambda: self.start_elimination(cands, self.l3_after_elim))

    def l3_after_elim(self):
        self.start_placement(self.tasks, self.elim_f, self.finish_cyclic)

    # ---------- level 4: tight placement ----------
    def start_level4(self, jump=None):
        self.tasks, self.f4 = tight_tasks(self.rng)
        self.draw_task_cards(self.tasks)
        if jump == "table":
            self.reveal_cards("H", "U")
            self.l4_place()
        else:
            self.step_major(self.l4_place)

    def l4_place(self):
        self.start_placement(self.tasks, self.f4, self.l4_finish)
        self.ask("**Placement serré** : trame imposée **f = %d** (elle divise H, f ≥ Cmax, chaque "
                 "job a une trame dans sa fenêtre)." % self.f4,
                 "- U = **%s** : très peu de place ; choisis une tâche en bas, puis clique dans "
                 "une trame (clic sur un bloc = le retirer)" % fmt(utilization(self.tasks)))

    def l4_finish(self):
        _, jb = first_fit(self.tasks, self.f4)
        t = self.tasks[jb.i]
        frames = ", ".join(str(k) for k in range(jb.first, jb.last + 1))
        self.finish_cyclic(extra=[
            "**Bilan** : le glouton « chaque job, dans l'ordre des activations, dans la première "
            "trame où il tient » échoue ici.",
            self.colorize("- il bloque sur le %s job de %s (activé à t = %d, échéance %d) : ses "
                          "trames %s sont déjà trop pleines" % (ordinal(jb.j + 1), t.name, jb.r,
                                                                 jb.d, frames)),
            "- il faut placer d'abord les jobs les plus contraints (§2.1)"])

    # ---------- level 5: splitting ----------
    def start_level5(self, jump=None):
        if self.first_visit:
            self.tasks, self.f5 = list(TD_SPLIT_TASKS), TD_SPLIT_F
        else:
            self.tasks, self.f5 = random_split_tasks(self.rng)
        obst = split_obstacle(self.tasks, self.f5)[2][0].name
        self.draw_task_cards(self.tasks, "TD 2, question (f) : la nouvelle version de C dure "
                             "5 ms." if self.first_visit else "Variante de la question (f) du "
                             "TD : %s est devenue longue." % obst, reveal=("H", "U"))
        if jump == "split":
            self.l5_split_form()
            return
        if jump == "table":
            idx, pieces, st, table = split_solution(self.tasks, self.f5)
            self.split_idx, self.split_pieces = idx, pieces
            self.l5_place(st, self.tasks[idx].name)
            return
        self.ask("**Question** : existe-t-il une table SANS découpage, pour une trame f "
                 "quelconque ?", "- H = %d et U = %s < 1" % (major_cycle(self.tasks),
                                                            fmt(utilization(self.tasks))))
        self.clear(self.controls)
        self._button(self.controls, "Oui", lambda: self.l5_answer_exists(True)).pack(
            side="left", padx=4)
        self._button(self.controls, "Non", lambda: self.l5_answer_exists(False)).pack(
            side="left", padx=4)

    def l5_answer_exists(self, yes):
        f = self.f5
        names, room, obst = split_obstacle(self.tasks, f)
        every = sum(t.C for t in self.tasks if t.T == f)
        others = [d for d in divisors(major_cycle(self.tasks)) if d != f]
        self.mark(not yes, "**Non**, pour aucun f", [
            self.colorize("avec f = %d, toute trame contient %s : il y reste au plus %d − %s = %s "
                          "ms, moins que les %s ms de %s" % (
                              f, ", ".join(names), f, fmt(every), fmt(room), fmt(obst[0].C),
                              obst[0].name)),
            "les autres f échouent aussi : %s" % " ; ".join(
                "f = %d %s" % (d, short_reason(self.tasks, d)) for d in others),
            "et pourtant U = %s < 1 : U ≤ 1 ne suffit pas (§2.1)" % fmt(
                utilization(self.tasks))], "L5/exists")
        self.l5_split_form()

    def l5_split_form(self):
        self.clear(self.controls)
        self.ask("**Découpe une tâche** (f = %d) : choisis-la et donne les durées des morceaux, "
                 "dans l'ordre d'exécution (ex. « 3 2 »)." % self.f5)
        var = self.tk.StringVar(value=self.tasks[-1].name)
        self.tk.Label(self.controls, text="tâche", font=FONT_B, bg=BG, fg=ACCENT).pack(side="left")
        om = self.tk.OptionMenu(self.controls, var, *[t.name for t in self.tasks])
        om.config(font=FONT_B)
        om.pack(side="left", padx=4)
        self.tk.Label(self.controls, text="morceaux (ms) :", font=FONT_B, bg=BG, fg=ACCENT).pack(
            side="left")
        e = self.tk.Entry(self.controls, font=FONT_BIG, width=8)
        e.pack(side="left", padx=4)
        e.focus_set()
        go = lambda *_: self.l5_submit_split(var.get(), e.get())
        e.bind("<Return>", go)
        self._button(self.controls, "Découper", go).pack(side="left", padx=6)
        self.split_tried = False

    def l5_submit_split(self, name, s):
        idx = [t.name for t in self.tasks].index(name)
        t = self.tasks[idx]
        try:
            pieces = [self.parse_num(x) for x in s.replace("+", " ").split()]
        except ValueError:
            self.warn("Écris les durées séparées par des espaces, ex. « 3 2 ».")
            return
        if not 2 <= len(pieces) <= 3 or any(p <= 0 for p in pieces):
            self.warn("Il faut 2 ou 3 morceaux de durée > 0.")
            return
        if abs(sum(pieces) - t.C) > EPS:
            self.warn("La somme des morceaux (%s) doit faire C = %s." % (
                fmt(sum(pieces)), fmt(t.C)))
            return
        st = make_split(self.tasks, idx, pieces)
        ok = solve(st, self.f5) is not None
        sol = split_solution(self.tasks, self.f5)
        ans = self.colorize("par ex. %s = %s" % (self.tasks[sol[0]].name, " + ".join(
            fmt(p) for p in sol[1])))
        bullets = ["ce découpage permet une table" if ok else
                   "avec ce découpage, aucune table n'existe encore (un morceau ne tient dans "
                   "aucune trame, ou il ne reste pas de place) : réessaie",
                   "chaque morceau doit tenir dans la place libre d'une trame de sa fenêtre"]
        if not self.split_tried:
            self.split_tried = True
            self.mark(ok, ans, bullets, "L5/split")
        else:
            self.say(ok, ans, bullets)
        if ok:
            self.split_idx, self.split_pieces = idx, pieces
            self.l5_place(st, name)

    def l5_place(self, st, name):
        self.start_placement(st, self.f5, self.l5_finish)
        self.ask(self.colorize("**Place les morceaux** %s : chacun dans la fenêtre du job, et "
                               "dans l'ordre (%s1 avant %s2)." % (
                                   ", ".join(x.name for x in st if x.parent), name, name)),
                 "- choisis une tâche en bas, puis clique dans une trame (clic sur un bloc = le "
                 "retirer)")

    def l5_finish(self):
        t = self.tasks[self.split_idx]
        k = len(self.split_pieces)
        pieces = ", ".join("%s%d" % (t.name, n + 1) for n in range(k))
        self.finish_cyclic(extra=[
            "**Bilan** : prix du découpage pour le programmeur (§2.1)",
            self.colorize("- %s est réécrite à la main en %d fonctions (%s), son état sauvé dans "
                          "des globales entre les morceaux" % (t.name, k, pieces)),
            "- les autres traitements peuvent observer cet état intermédiaire",
            self.colorize("- toute évolution de %s oblige à refaire le découpage et la table"
                          % t.name)])

    # ---------- shared step: placement ----------
    def start_placement(self, ptasks, f, on_done):
        self.clear(self.controls)
        self.ptasks = list(ptasks)
        self.f = f
        self.on_placed = on_done
        self.table = [[] for _ in range(major_cycle(self.ptasks) // f)]
        self.first_check = True
        self.phase = "place"
        self.selected = self.ptasks[0].name
        self.ask("**Placement (f = %d)** : construis la table du cycle majeur." % f,
                 "- choisis une tâche en bas (ses fenêtres s'éclairent), puis CLIQUE dans une "
                 "trame pour y ajouter un job ; clic sur un bloc = le retirer")
        self.draw_palette()
        self._button(self.controls, "Vérifier", self.verify, color="#3a7d44").pack(
            side="left", padx=4)
        self._button(self.controls, "Effacer", self.reset_table).pack(side="left", padx=4)
        self._button(self.controls, "Voir une solution", self.show_solution,
                     color="#7a3b3b").pack(side="left", padx=4)
        self.draw_frames()

    def draw_palette(self):
        self.clear(self.palette)
        H = major_cycle(self.ptasks)
        for t in self.ptasks:
            have = sum(fr.count(t.name) for fr in self.table)
            dl = "" if t.D == t.T else " D=%d" % t.D
            col = color_of(t.name)
            b = self.tk.Button(self.palette, text="%s  T=%d C=%s%s  %d/%d" % (
                t.name, t.T, fmt(t.C), dl, have, H // t.T), font=FONT_SB, bg=col,
                fg="#1f2430" if _is_light(col) else "white",
                relief="sunken" if t.name == self.selected else "raised", bd=4,
                command=lambda n=t.name: self.select(n))
            b.pack(side="left", padx=3, pady=3)

    def select(self, n):
        self.selected = n
        self.redraw()

    def reset_table(self):
        self.table = [[] for _ in self.table]
        self.redraw()

    def redraw(self):
        self.draw_palette()
        self.draw_frames()

    def draw_frames(self):
        c = self.canvas
        c.delete("all")
        c.config(height=self.H)
        f, H = self.f, major_cycle(self.ptasks)
        self.k = (self.X1 - self.X0) / H
        y0, y1 = 95, 175
        dur = {t.name: t.C for t in self.ptasks}
        sel = [t for t in self.ptasks if t.name == getattr(self, "selected", None)]
        sel_i = self.ptasks.index(sel[0]) if sel else None
        sel_jobs = [jb for jb in jobs(self.ptasks, f) if jb.i == sel_i]
        allowed = set()
        for jb in sel_jobs:
            allowed.update(range(jb.first, jb.last + 1))
        self.block_boxes = []
        for i, fr in enumerate(self.table):
            xs = self.X0 + i * f * self.k
            xe = xs + f * self.k
            c.create_rectangle(xs, y0, xe, y1, fill="#fff1b8" if i in allowed else "#ffffff",
                               outline="#264653", width=2)
            c.create_text((xs + xe) / 2, y1 + 14, text="trame %d" % i, font=FONT_S)
            c.create_line(xs, 42, xs, y0, arrow="last", width=2, fill="#264653")
            t = 0.0
            for j, n in enumerate(fr):
                bx0 = xs + t * self.k
                bx1 = bx0 + dur.get(n, 0) * self.k
                over = t + dur.get(n, 0) > f + EPS
                c.create_rectangle(bx0, y0 + 15, bx1, y1 - 15, fill=color_of(n),
                                   outline="#d62828" if over else "#333", width=4 if over else 1)
                c.create_text((bx0 + bx1) / 2, (y0 + y1) / 2, text=n, font=FONT_SB)
                self.block_boxes.append((bx0, bx1, i, j))
                t += dur.get(n, 0)
            used = sum(dur.get(n, 0) for n in fr)
            c.create_text((xs + xe) / 2, y0 - 10, text="%s / %d" % (fmt(used), f), font=FONT_S,
                          fill="#d62828" if used > f + EPS else "#333")
        c.create_line(self.X0 + H * self.k, 42, self.X0 + H * self.k, y0, arrow="last", width=2,
                      fill="#264653")
        for jb in sel_jobs:
            xr, xd = self.X0 + jb.r * self.k, self.X0 + jb.d * self.k
            y = 215 + (jb.j % 2) * 16
            c.create_line(xr, y, xd, y, width=3, fill=color_of(self.selected))
            c.create_line(xr, y + 6, xr, y - 10, arrow="last", width=2)
            c.create_line(xd, y - 6, xd, y + 6, width=3, fill="#d62828")
            c.create_text(xr + 4, y - 8, text="%s, %s job" % (self.selected, ordinal(jb.j + 1)),
                          font=FONT_S, anchor="w")
        c.create_line(self.X0, 255, self.X1 + 15, 255, arrow="last", width=2)
        ticks = set(range(0, H + 1, f))
        for jb in sel_jobs:
            ticks.update((jb.r, min(jb.d, H)))
        for tt in sorted(ticks):
            c.create_line(self.X0 + tt * self.k, 251, self.X0 + tt * self.k, 259)
            c.create_text(self.X0 + tt * self.k, 269, text=str(tt), font=FONT_S,
                          fill="#333" if tt % f == 0 else "#c9184a")
        legend = "H = %d   |   f = %d   |   %d trames" % (H, f, H // f)
        if sel:
            legend += "   |   fenêtres de %s (activation ↑, échéance │ rouge)" % self.selected
        c.create_text(self.W / 2, 292, text=legend, font=FONT_SB, fill="#264653")
        c.create_text(self.W / 2, 24, text="↓ interruptions du timer (début de chaque trame)",
                      font=FONT_S, fill="#264653")

    def place(self, i):
        if 0 <= i < len(self.table):
            self.table[i].append(self.selected)
            self.redraw()

    def on_click(self, ev):
        if self.phase == "place":
            if 110 <= ev.y <= 160:
                for bx0, bx1, i, j in self.block_boxes:
                    if bx0 <= ev.x <= bx1:
                        del self.table[i][j]
                        self.redraw()
                        return
            if 95 <= ev.y <= 175:
                self.place(int((ev.x - self.X0) / (self.f * self.k)))
        elif self.phase == "arinc":
            self.arinc_click(ev, toggle=True)

    def on_drag(self, ev):
        if self.phase == "arinc":
            self.arinc_click(ev, toggle=False)

    def verify(self):
        if self.phase != "place":           # the buttons only exist during a placement
            return
        errs = check_placement(self.ptasks, self.f, self.table)
        ans = "table incorrecte (« Voir une solution » en montre une)"
        bullets = self.error_bullets(errs) if errs else [
            "chaque job dans une trame de sa fenêtre, aucune trame ne déborde (§2.1)"]
        if self.first_check:
            self.first_check = False
            self.mark(not errs, ans, bullets, "L%d/table" % self.level)
        else:
            self.say(not errs, ans, bullets + ([] if errs else
                                               ["(point compté au 1er essai seulement)"]))
        if not errs:
            self.phase = None
            self.on_placed()

    def show_solution(self):
        if self.phase != "place":
            return
        if self.first_check:
            self.first_check = False
            self.total += 1
            self.update_score()
            self.cov.record("L%d/table" % self.level, False)
        table = solve(self.ptasks, self.f)
        if table is None and self.level == 5:
            idx, pieces, st, table = split_solution(self.tasks, self.f)
            self.ptasks, self.split_idx, self.split_pieces = st, idx, pieces
        self.table = table
        self.redraw()
        self.say(None, "Voici une table valide (calculée hors ligne, par backtracking).")
        self.phase = None
        self.on_placed()

    def finish_cyclic(self, extra=None):
        self.phase = None
        self.clear(self.controls)
        self.clear(self.palette)
        rows = ", ".join("{" + ", ".join(fr + ["NULL"]) + "}" for fr in self.table)
        width = max(len(fr) for fr in self.table) + 1
        code = "void (*table[%d][%d])(void) = { %s };" % (len(self.table), width, rows)
        self.canvas.create_text(self.W / 2, 316, text=code, font=FONT_MONO, fill="#6a4c93",
                                width=self.W - 40)
        self.ask(*(extra or ["**Bilan** : table calculée hors ligne, comme le listing 2.1 (§2.1)",
                             "- très prévisible, mais ajouter ou allonger un traitement oblige à "
                             "tout recalculer"]))
        self.next_level_button()

    # ---------- level 6: ARINC 653 ----------
    def start_level6(self, jump=None):
        self.arinc = dict(ARINC_TD, solution=CORRIGE_TD) if self.first_visit else \
            random_arinc(self.rng)
        self.draw_arinc_spec()
        if jump == "b":
            self.arinc_step_b()
        elif jump == "c":
            self.arinc_step_c()
        elif jump in ("wait", "d1", "d2"):
            self.slots = list(self.arinc["solution"])
            self.draw_arinc(self.slots, show_p1=True)
            if jump == "wait":
                self.arinc_ask_wait()
            else:
                self.phase = None
                self.qcm_step = 0 if jump == "d1" else 1
                self.show_qcm()
        else:
            self.ask("**Étape a** : combien de temps processeur chaque partition demande-t-elle "
                     "par trame majeure de **%d ms** ? Que reste-t-il ?" % self.arinc["MAF"],
                     "- demande = Σ (MAF / T) × C sur les tâches de la partition (§2.4)")
            self.ask_entries(["P1 =", "P2 =", "P3 =", "réserve ="], self.arinc_submit_demand,
                             width=4)

    def arinc_task_text(self, p):
        return ", ".join("%s(%d;%d)" % t for t in self.arinc["parts"][p])

    def draw_arinc_spec(self):
        c = self.canvas
        c.delete("all")
        rows = [("P1", "commandes de vol", "maximale"), ("P2", "maintenance", "faible"),
                ("P3", "divertissement en cabine", "nulle")]
        c.config(height=self.H)
        c.create_text(self.W / 2, 45, text="Trame majeure %d ms ; RM dans chaque partition, "
                      "seulement pendant ses fenêtres. Tâches (T;C) en ms." % self.arinc["MAF"],
                      font=FONT_B, width=self.W - 40)
        for k, (p, fn, crit) in enumerate(rows):
            y = 110 + k * 64
            c.create_rectangle(40, y - 26, self.W - 40, y + 26, fill=TASK_COLORS[p],
                               outline="#333")
            c.create_text(80, y, text=p, font=FONT_BIG)
            c.create_text(250, y, text=fn, font=FONT_B)
            c.create_text(520, y, text=self.arinc_task_text(p), font=FONT_B)
            c.create_text(760, y, text="criticité " + crit, font=FONT_S)

    def arinc_submit_demand(self, *vals):
        try:
            v = [int(x.strip()) for x in vals]
        except ValueError:
            self.warn("Entre quatre entiers (ms).")
            return
        a = self.arinc
        dem = [demand(a, p) for p in PARTS]
        res = a["MAF"] - sum(dem)
        bullets = ["{%s|%s} : %s = %d ms" % (p, p, " + ".join(
            "%d×%d" % (a["MAF"] // T, C) for _, T, C in a["parts"][p]), demand(a, p))
            for p in PARTS]
        bullets.append("réserve : %d − %d = %d ms (§2.4)" % (a["MAF"], sum(dem), res))
        self.mark(v == dem + [res], " ; ".join("%s = %d" % (p, d) for p, d in zip(PARTS, dem)) +
                  " ; réserve = %d" % res, bullets, "L6/a")
        self.arinc_step_b()

    def arinc_step_b(self):
        self.slots = integrator_slots(self.arinc)
        self.draw_arinc(self.slots)
        self.ask("**Étape b** : l'intégrateur propose cette table ({P1|P1}, puis {P2|P2}, "
                 "{P3|P3} et la réserve).",
                 self.colorize("- une tâche de P1 (%s) manque son échéance : laquelle, et à "
                               "quel instant ?" % self.arinc_task_text("P1")))
        self.clear(self.controls)
        var = self.tk.StringVar(value=self.arinc["parts"]["P1"][0][0])
        self.tk.Label(self.controls, text="tâche", font=FONT_B, bg=BG, fg=ACCENT).pack(side="left")
        om = self.tk.OptionMenu(self.controls, var, *[t[0] for t in self.arinc["parts"]["P1"]])
        om.config(font=FONT_B)
        om.pack(side="left", padx=4)
        self.tk.Label(self.controls, text="échéance manquée à t =", font=FONT_B, bg=BG,
                      fg=ACCENT).pack(side="left")
        e = self.tk.Entry(self.controls, font=FONT_BIG, width=4)
        e.pack(side="left", padx=4)
        go = lambda *_: self.arinc_answer_miss(var.get(), e.get())
        e.bind("<Return>", go)
        self._button(self.controls, "Valider", go).pack(side="left", padx=6)

    def arinc_answer_miss(self, name, s):
        try:
            t = int(s.strip())
        except ValueError:
            self.warn("Entre un instant entier (ms).")
            return
        trace, misses = simulate(self.arinc, self.slots, "P1")
        ok = any(m[0] == name and m[3] == t for m in misses)
        self.mark(ok, self.colorize("%s, échéance t = %d" % (misses[0][0], misses[0][3])),
                  [self.colorize(miss_text(self.arinc, self.slots, "P1", misses[0]).rstrip(".")),
                   self.colorize("la quantité allouée à P1 suffit, mais elle doit aussi tomber "
                                 "dans CHAQUE période de sa tâche la plus rapide (§2.4)")], "L6/b")
        self.draw_arinc(self.slots, show_p1=True)
        self.clear(self.controls)
        self._button(self.controls, "Étape c : construire ma table ▶", self.arinc_step_c,
                     color="#3a7d44").pack(side="left", padx=4)

    def arinc_step_c(self):
        a = self.arinc
        self.slots = [None] * a["MAF"]
        self.selected = "P1"
        self.phase = "arinc"
        self.first_check = True
        self.ask("**Étape c** : construis ta table de fenêtres (cases de 1 ms ; clic ou glisser).",
                 "- toutes les échéances (RM dans les fenêtres de chaque partition)",
                 "- un événement pour {P1|P1} attend au plus **%d ms** ; au plus **%d fenêtres** "
                 "(changer de partition coûte)" % (a["max_wait"], a["max_windows"]))
        self.draw_arinc_palette()
        self.clear(self.controls)
        self._button(self.controls, "Vérifier", self.arinc_verify, color="#3a7d44").pack(
            side="left", padx=4)
        self._button(self.controls, "Effacer", self.arinc_reset).pack(side="left", padx=4)
        self._button(self.controls, "Voir une solution", self.arinc_show_solution,
                     color="#7a3b3b").pack(side="left", padx=4)
        self.draw_arinc(self.slots)

    def draw_arinc_palette(self):
        self.clear(self.palette)
        for p, lab in (("P1", "P1 commandes de vol"), ("P2", "P2 maintenance"),
                       ("P3", "P3 divertissement"), (None, "Gomme (réserve)")):
            col = TASK_COLORS[p]
            self.tk.Button(self.palette, text=lab, font=FONT_SB, bg=col, bd=4,
                           fg="#1f2430" if _is_light(col) else "white",
                           relief="sunken" if p == self.selected else "raised",
                           command=lambda p=p: self.arinc_select(p)).pack(side="left", padx=4)

    def arinc_select(self, p):
        self.selected = p
        self.draw_arinc_palette()

    def arinc_reset(self):
        self.slots = [None] * self.arinc["MAF"]
        self.draw_arinc(self.slots)

    def draw_arinc(self, slots, show_p1=False, gap=False):
        c = self.canvas
        c.delete("all")
        a = self.arinc
        n = a["MAF"]
        c.config(height=self.H)
        self.cw = (self.X1 - self.X0) / n
        y0, y1 = 110, 170
        for i, p in enumerate(slots):
            x = self.X0 + i * self.cw
            c.create_rectangle(x, y0, x + self.cw, y1, fill=TASK_COLORS[p], outline="#999")
            if p and (i == 0 or slots[i - 1] != p):
                c.create_text(x + 4, (y0 + y1) / 2, text=p, font=FONT_SB, anchor="w")
        for x in (self.X0, self.X0 + n * self.cw):
            c.create_line(x, 60, x, y1 + 10, width=4, fill="#264653")
        for k, (name, T, C) in enumerate(a["parts"]["P1"]):
            for r in range(0, n, T):
                x = self.X0 + r * self.cw + 3 + 10 * k
                c.create_line(x, y0 - 2, x, y0 - 30 - 14 * k, arrow="first", width=2,
                              fill=color_of(name))
                c.create_text(x + 3, y0 - 36 - 14 * k, text=name, font=FONT_S, anchor="w")
        for i in range(0, n + 1):
            c.create_text(self.X0 + i * self.cw, y1 + 18, text=str(i), font=FONT_S)
        c.create_text(self.W / 2, 30, text="trame majeure (rejouée indéfiniment) — flèches : "
                      "activations des tâches de P1", font=FONT_SB)
        if show_p1:
            trace, misses = simulate(a, slots, "P1")
            yt0, yt1 = 215, 255
            c.create_text(self.X0 - 8, (yt0 + yt1) / 2, text="P1", font=FONT_SB, anchor="e")
            for i, nm in enumerate(trace):
                x = self.X0 + i * self.cw
                c.create_rectangle(x, yt0, x + self.cw, yt1, fill=color_of(nm) if nm else
                                   "#f6f6f6", outline="#ccc")
                if nm:
                    c.create_text(x + self.cw / 2, (yt0 + yt1) / 2, text=nm, font=FONT_S)
            for name, j, r, d, left, C in misses:
                x = max(self.X0 + d * self.cw - 6, 330)
                c.create_text(x, yt1 + 18, text="✘ %s%d rate son échéance (t = %d)" % (
                    name, j + 1, d), font=FONT_SB, fill="#d62828", anchor="e")
        if gap:
            g, ga, gb = longest_wait(slots, "P1")
            xa, xb = self.X0 + ga * self.cw, self.X0 + gb * self.cw
            c.create_line(xa, 286, xb, 286, arrow="both", width=3, fill="#6a4c93")
            c.create_text((xa + xb) / 2, 300, text="attente max de P1 : %d ms" % g, font=FONT_SB,
                          fill="#6a4c93")
        counts = "  ".join("%s : %d ms (demande %d)" % (p, slots.count(p), demand(a, p))
                           for p in PARTS)
        c.create_text(self.W / 2, 320, text=counts + "   réserve : %d   |   %d fenêtres" % (
            slots.count(None), count_windows(slots)), font=FONT_SB, fill="#333")

    def arinc_click(self, ev, toggle):
        if not 110 <= ev.y <= 170:
            return
        i = int((ev.x - self.X0) / self.cw)
        if 0 <= i < len(self.slots):
            if toggle and self.slots[i] == self.selected:
                self.slots[i] = None
            else:
                self.slots[i] = self.selected
            self.draw_arinc(self.slots)

    def arinc_verify(self):
        errs = check_arinc(self.arinc, self.slots)
        ans = "table à corriger (« Voir une solution » en montre une)"
        bullets = self.error_bullets(errs) if errs else [
            "échéances, attente de P1 et nombre de fenêtres respectés (§2.4)"]
        if self.first_check:
            self.first_check = False
            self.mark(not errs, ans, bullets, "L6/c")
        else:
            self.say(not errs, ans, bullets + ([] if errs else
                                               ["(point compté au 1er essai seulement)"]))
        self.draw_arinc(self.slots, show_p1=True)
        if not errs:
            self.arinc_ask_wait()

    def arinc_show_solution(self):
        if self.first_check:
            self.first_check = False
            self.total += 1
            self.update_score()
            self.cov.record("L6/c", False)
        self.slots = list(self.arinc["solution"])
        self.say(None, "Voici une table qui respecte toutes les contraintes.")
        self.draw_arinc(self.slots, show_p1=True)
        self.arinc_ask_wait()

    def arinc_ask_wait(self):
        self.phase = None
        self.clear(self.palette)
        self.ask("**Question** : avec cette table, combien de temps au plus un événement destiné "
                 "à {P1|P1} peut-il attendre que sa partition reprenne la main ?",
                 "- pense à la trame majeure suivante (la table est rejouée en boucle)")
        self.ask_entries(["attente max (ms) ="], self.arinc_submit_wait)

    def arinc_submit_wait(self, s):
        try:
            v = int(s.strip())
        except ValueError:
            self.warn("Entre un entier (ms).")
            return
        g, ga, gb = longest_wait(self.slots, "P1")
        self.mark(v == g, "**%d ms** (de t = %d à t = %d)" % (g, ga, gb), [
            "plus long intervalle sans fenêtre de {P1|P1}, en tenant compte du rebouclage",
            "cette attente s'ajoute au temps de réponse de toute tâche de {P1|P1} : prix de "
            "l'ordonnancement hiérarchique (§2.4)"], "L6/wait")
        self.draw_arinc(self.slots, show_p1=True, gap=True)
        self.qcm_step = 0
        self.show_qcm()

    def show_qcm(self):
        q, opts, _ = ARINC_QCM[self.qcm_step]
        head, rest = q.split(" : ", 1)
        self.ask("**%s** : %s" % (head, self.colorize(rest)))
        self.clear(self.controls)
        order = list(range(len(opts)))
        self.rng.shuffle(order)
        for k in order:
            self._button(self.controls, opts[k], lambda k=k: self.answer_qcm(k),
                         font=FONT_S, wraplength=self.W - 20, justify="left").pack(
                fill="x", pady=2)

    def answer_qcm(self, k):
        q, opts, rule = ARINC_QCM[self.qcm_step]
        self.mark(k == 0, self.colorize(opts[0]), [self.colorize(r) for r in rule],
                  "L6/d%d" % (self.qcm_step + 1))
        self.qcm_step += 1
        if self.qcm_step < len(ARINC_QCM):
            self.show_qcm()
        else:
            self.clear(self.controls)
            self.ask("**Bilan** : isolation spatiale (MMU) + isolation temporelle (fenêtres fixes)"
                     " (§2.4)",
                     "- une partition sans criticité ne peut pas faire tomber les commandes de vol")
            self.next_level_button()


# ======================================================================
# Smoke test: drive every level's callbacks in a real window
# ======================================================================

def screenshot(root, path):
    """Save a capture of the window (used by --smoke --shot)."""
    try:
        import time
        from PIL import ImageGrab
        root.geometry("+0+0")
        root.attributes("-topmost", True)
        root.lift()
        for _ in range(12):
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

    class Ev:
        def __init__(self, x, y):
            self.x, self.y = x, y

    def pump():
        root.update()

    def no_spoiler(*hidden):
        """Asked values must not be on the canvas, and the entries start empty."""
        txt = canvas_text(app)
        for h in hidden:
            assert h not in txt, (app.level, h, txt)
        for e in getattr(app, "entries", []):
            if e.winfo_exists():
                assert e.get() == "", "pre-filled entry: %r" % e.get()

    def solve_level_cyclic():
        app.verify()                    # empty table: errors expected
        pump()
        app.show_solution()
        pump()

    def elim_all(right):
        for f in list(app.elim_cands):
            rs = frame_reasons(app.tasks, f)
            if not right:
                app.answer_elim(f, "H")
            elif not rs:
                app.answer_elim(f, "valid")
            elif rs[0][0] == "window":
                app.elim_job_form(f)
                app.answer_elim(f, "window", app.tasks[rs[0][1]].name, str(rs[0][3]))
            else:
                app.answer_elim(f, rs[0][0])
            pump()
        app.elim_then()
        pump()

    def place_right():
        app.table = solve(app.ptasks, app.f)
        app.verify()

    def answer_case(cid):
        """Right answers from the step a double-click jumps to, until the case is recorded."""
        lvl, step = int(cid[1]), cid.split("/", 1)[1]
        if step == "H":
            no_spoiler("H = ", "U = ")
            app.submit_major(str(major_cycle(app.tasks)))
        elif step == "f":
            app.l1_pick(4)
        elif step == "table":
            place_right()
        elif step == "UH":
            no_spoiler("U = ", "H = ", "0,7")
            app.l2_submit_uh("0,7", "20")
        elif step.startswith("elim"):
            elim_all(True)
        elif step == "D":
            room = [i for i, l in enumerate(app.d_loads) if l + 2 <= 5]
            app.l2_answer_d(room[0])
        elif step == "exists":
            app.l5_answer_exists(False)
        elif step == "split":
            idx, pieces, _, _ = split_solution(app.tasks, app.f5)
            app.l5_submit_split(app.tasks[idx].name, " ".join(fmt(p) for p in pieces))
        elif step == "a":
            dem = [demand(app.arinc, p) for p in PARTS]
            app.arinc_submit_demand(*[str(x) for x in dem + [app.arinc["MAF"] - sum(dem)]])
        elif step == "b":
            m = simulate(app.arinc, app.slots, "P1")[1][0]
            app.arinc_answer_miss(m[0], str(m[3]))
        elif step == "c":
            app.slots = list(app.arinc["solution"])
            app.arinc_verify()
        elif step == "wait":
            app.arinc_submit_wait(str(longest_wait(app.slots, "P1")[0]))
        elif step in ("d1", "d2"):
            app.answer_qcm(0)
        pump()

    steps = []
    # level 1 (H must not be on the canvas before the answer)
    steps += [lambda: app.goto(1), lambda: no_spoiler("H = ", "U = "),
              lambda: app.submit_major("16"), lambda: app.l1_pick(8),
              lambda: app.on_click(Ev(200, 150)), lambda: app.on_click(Ev(200, 150)),
              solve_level_cyclic]
    # level 2 (TD): U and H not shown before (a), right answers then the D question
    steps += [lambda: app.goto(2), lambda: no_spoiler("U = ", "H = ", "0,7"),
              lambda: app.l2_submit_uh("0,7", "20"), lambda: elim_all(True),
              lambda: (setattr(app, "table", [list(fr) for fr in TD_TABLE]), app.verify()),
              lambda: app.l2_answer_d(3)]
    # level 3: wrong eliminations, then solution
    steps += [lambda: app.goto(3), lambda: no_spoiler("H = "), lambda: app.submit_major("1"),
              lambda: elim_all(False), solve_level_cyclic]
    # level 4
    steps += [lambda: app.goto(4), lambda: app.submit_major(str(major_cycle(app.tasks))),
              lambda: app.select(app.tasks[-1].name), lambda: app.place(0), solve_level_cyclic]
    # level 5 (TD), then a random variant
    steps += [lambda: app.goto(5), lambda: app.l5_answer_exists(False),
              lambda: app.l5_submit_split("C", "3 3"), lambda: app.l5_submit_split("C", "4 1"),
              lambda: (setattr(app, "table", [["A", "B"], ["A", "C2"], ["A", "B"], ["A", "C1"]]),
                       app.verify()),
              lambda: (setattr(app, "table", [["A", "B"], ["A", "C1"], ["A", "B"], ["A", "C2"]]),
                       app.verify()),
              lambda: app.goto(5), lambda: app.l5_answer_exists(True),
              lambda: app.l5_submit_split(app.tasks[0].name, "x"), solve_level_cyclic]
    # level 6 (TD), then a random variant
    steps += [lambda: app.goto(6), lambda: app.arinc_submit_demand("7", "6", "4", "3"),
              lambda: app.arinc_answer_miss("τa", "20"), app.arinc_step_c,
              lambda: app.arinc_click(Ev(100, 140), True), lambda: app.on_drag(Ev(300, 140)),
              app.arinc_verify,
              lambda: (setattr(app, "slots", list(CORRIGE_TD)), app.arinc_verify()),
              lambda: app.arinc_submit_wait("8"), lambda: app.answer_qcm(0),
              lambda: app.answer_qcm(1),
              lambda: app.goto(6), lambda: app.arinc_submit_demand("1", "2", "3", "4"),
              lambda: app.arinc_answer_miss("τb", "10"), app.arinc_step_c,
              app.arinc_show_solution, lambda: app.arinc_submit_wait("0"),
              lambda: app.answer_qcm(0), lambda: app.answer_qcm(0),
              lambda: print("score before replay: %d / %d" % (app.score, app.total)),
              app.replay]
    for k, st in enumerate(steps):
        try:
            st()
            pump()
        except Exception as exc:          # report and keep going
            import traceback
            traceback.print_exc()
            errors.append("step %d: %r" % (k, exc))
    # coverage panel: open it, double-click every case, answer it, check it is recorded
    app.cov.reset()
    app.cov._toggle()
    pump()
    for row, cid in enumerate(app.cov._row_ids):
        if cid is None:
            continue
        try:
            app.cov.listbox.selection_clear(0, "end")
            app.cov.listbox.selection_set(row)
            app.cov._clicked()             # what the <Double-Button-1> binding calls
            pump()
            answer_case(cid)
            assert app.cov.status.get(cid) == "ok", (cid, app.cov.status.get(cid))
        except Exception as exc:
            import traceback
            traceback.print_exc()
            errors.append("case %s: %r" % (cid, exc))
    if app.cov.todo():
        errors.append("not done: %s" % app.cov.todo())
    app.cov.reset()
    app.cov._pick_random_todo()
    pump()
    # widest moments: elimination rows, a 5-task palette, score 99/99
    app.score = app.total = 99
    widths, heights = [], []
    for lvl, jump in ((2, "elim/f2"), (2, "table"), (2, "D"), (3, "elim/window"), (4, "table"),
                      (6, "c"), (6, "d2"), (1, None), (2, None)):
        app.goto(lvl, jump=jump)
        pump()
        widths.append(root.winfo_reqwidth())
        heights.append(root.winfo_reqheight())
        if jump and jump.startswith("elim"):
            elim_all(False)
            pump()
            heights.append(root.winfo_reqheight())
    app.goto(5, jump="table")
    pump()
    widths.append(root.winfo_reqwidth())
    app.score = app.total = 0
    app.goto(2, jump="elim/f4")      # final screen: an elimination with its small timeline
    pump()
    app.elim_job_form(4)
    app.answer_elim(4, "window", "B", "0")
    pump()
    widths.append(root.winfo_reqwidth())
    w, h = max(widths), max(heights + [root.winfo_reqheight()])
    if w > 1280 or h > 800:
        errors.append("window too big: %d x %d" % (w, h))
    if shot:
        screenshot(root, shot)
    print("executif.py smoke: %d steps, %d cases, %d x %d px, %s" % (
        len(steps), len(app.cov.items), w, h, "OK" if not errors else "ERRORS: %s" % errors))
    root.destroy()
    return not errors


def main():
    ap = argparse.ArgumentParser(description="Construis l'exécutif cyclique (SysTRe 2.1/2.4)")
    ap.add_argument("--selftest", action="store_true", help="test the logic without a window")
    ap.add_argument("--smoke", action="store_true",
                    help="drive every level's callbacks in a window, then quit")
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
        result = []

        def run():
            try:
                result.append(smoke(root, app, args.shot))
            except Exception:
                import traceback
                traceback.print_exc()
                root.destroy()
        root.after(200, run)
        root.mainloop()
        return 0 if result and result[0] else 1
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
