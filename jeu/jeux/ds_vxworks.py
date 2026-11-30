#!/usr/bin/env python3
"""Lis le code comme au DS: VxWorks code reading (DS 2020-2021 part I, course 4.1-4.5).

The C code is drawn with line numbers in two columns, like figures 1 and 3 of
the DS. Two families of rounds:

- race (fig. 1): can p.x != p.y happen? Click the line after which a task loses
  the CPU at the wrong moment, say why, then place semTake / semGive / the
  semaphore creation on the blank lines (as on the DS sheet). A simulator that
  tries every interleaving checks the correction.
- deadlock (fig. 3): can the code deadlock? Build the scenario step by step
  (the player decides who runs and when the tick fires; VxWorks rules are
  enforced), then fix it by swapping two lines; the simulator checks it.

Variants are generated (priorities swapped, taskDelay moved, reader preempted
between its two reads, 2 or 3 tasks, guard semaphore, taskLock, binary versus
mutex semaphores, SEM_INVERSION_SAFE, codes without any problem, plausible but
wrong corrections). The verdict is always computed by the simulator, never by
the generator.

Simulator model (single processor, VxWorks semantics):
- the ready task with the smallest priority VALUE runs (0 = highest), distinct
  priorities, no round-robin; taskLock() forbids any task switch;
- taskDelay(n) makes the task wait n ticks; a tick may occur between any two
  statements (statement durations are unknown);
- semMCreate: owner + recursive count; semBCreate: value 0/1 (not recursive);
  semCCreate: counter; a semGive hands the semaphore to the first waiter;
- main() is ignored after the taskSpawn calls (the DS while(1) loop is assumed
  not to compete with the tasks).

Run:  python3 ds_vxworks.py            (game)
      python3 ds_vxworks.py --selftest (logic tests, 1000 random draws, no window)
      python3 ds_vxworks.py --smoke    (drive every level and the coverage panel,
                                        then quit; --hold=MS keeps the window open,
                                        --shots=DIR saves one capture per level)
"""
import copy
import random
import re
import sys
from collections import deque

from ui_common import _TOKEN, MONO, Coverage, RichText

# ======================================================================
# Program model and C rendering (no tkinter here)
# ======================================================================

TASK_KEYS = ["A", "B", "C"]
SEM_KEYS = ["S0", "S1", "S2"]
PALETTE = {"A": "#1f618d", "B": "#d35400", "C": "#7d3c98",
           "S0": "#c2185b", "S1": "#9a7d0a", "S2": "#138d75",
           "ok": "#1e8449", "ko": "#c0392b", "data": "#566573"}

CREATE_TEXT = {
    "M": "semMCreate( SEM_Q_FIFO )",
    "MP": "semMCreate( SEM_Q_PRIORITY )",
    "MI": "semMCreate( OPT_PIP )",
    "BF": "semBCreate(SEM_Q_FIFO,SEM_FULL)",
    "BE": "semBCreate(SEM_Q_FIFO,SEM_EMPTY)",
    "C0": "semCCreate( SEM_Q_FIFO, 0 )",
}
CREATE_LABEL = {
    "M": "semMCreate(SEM_Q_FIFO)",
    "MP": "semMCreate(SEM_Q_PRIORITY)",
    "MI": "semMCreate(… SEM_INVERSION_SAFE)",
    "BF": "semBCreate(…, SEM_FULL)",
    "BE": "semBCreate(…, SEM_EMPTY)",
    "C0": "semCCreate(…, 0)",
}
RECURSION_CAP = 3          # recursive count of a mutex is saturated (finite state space)
STATE_CAP = 60000


def sem_kind(code):
    return code[0]          # "M", "B" or "C"


def sem_init(code):
    return {"M": 0, "MP": 0, "MI": 0, "BF": 1, "BE": 0, "C0": 0}[code]


def stmt_lines(st, spec):
    """C text of one body statement (list of lines, without indentation)."""
    k = st[0]
    if k == "blank":
        return [""]
    if k == "delay":
        return [f"taskDelay( {st[1]} );"]
    if k == "take":
        return [f"semTake( {st[1]}, WAIT_FOREVER );"]
    if k == "give":
        return [f"semGive( {st[1]} );"]
    if k == "write":
        var, f = st[1], st[2]
        arg = str(spec["vars"].index(var) + 1) if spec.get("sensor_arg") else ""
        return [f"{var}.{f} = getPosition{f.upper()}({arg});"]
    if k == "check":
        v = st[1]
        return [f"if ( {v}.x != {v}.y ) {{",
                f'  printf( "diff: {v}.x=%d {v}.y=%d\\n",',
                f"    {v}.x, {v}.y );",
                "}"]
    if k == "checkloc":
        v = st[1]
        return [f"x = {v}.x;", f"y = {v}.y;", "if ( x != y )",
                '  printf( "diff %d %d\\n", x, y );']
    if k == "compute":
        return [f"computeFromPos( {', '.join(st[1])} );"]
    if k == "lock":
        return ["taskLock();"]
    if k == "unlock":
        return ["taskUnlock();"]
    if k == "call":
        return [f"{st[1]}();"]
    if k == "work":
        return [f"{st[1]}();"]
    raise ValueError(st)


def render(spec):
    """Lay out the C program.

    Returns (lines, where): lines[i] is the text of line i+1; where[i] tells
    what the line belongs to: ("body", task, stmt), ("main", k), ("mid", k),
    ("decl", k), ("helper", k), ("define", task) or None.
    """
    lines, where = [], []

    def add(text, w=None):
        lines.append(text)
        where.append(w)

    tasks = spec["tasks"]
    add("#include <vxworks/vxworks.h>")
    add("#include <stdio.h>")
    add("")
    add("#define STACK_SIZE 20000")
    for ti in spec["define_order"]:
        t = tasks[ti]
        add(f"#define {t['macro']} {t['prio']}", ("define", ti))
    if any(s["create"] == "MI" for s in spec["sems"]):
        add("#define OPT_PIP (SEM_Q_PRIORITY | \\")
        add("                 SEM_INVERSION_SAFE)")
    add("")
    add("typedef struct s_position {")
    for f in spec["fields"]:
        add(f"  int {f};")
    add("} t_position;")
    add("")
    for v in spec["vars"]:
        add(f"t_position {v};")
    add("")
    for ti in spec["tid_order"]:
        add(f"int {tasks[ti]['tid']};")
    for k, st in enumerate(spec["decl"]):
        add("" if st[0] == "blank" else f"SEM_ID {st[1]};", ("decl", k))
    for text in spec["externs"]:
        add(text)
    helper = spec.get("helper")
    if helper:
        add(f"void {helper['name']}(void) {{")
        for k, st in enumerate(helper["body"]):
            for text in stmt_lines(st, spec):
                add("  " + text if text else "", ("helper", k))
        add("}")
        add("")
    for ti in spec["code_order"]:
        t = tasks[ti]
        add(f"{t['ret']} {t['func']}(void) {{")
        if any(st[0] == "checkloc" for st in t["body"]):
            add("  int x, y;")
        add("  while(1) {")
        for si, st in enumerate(t["body"]):
            for text in stmt_lines(st, spec):
                add("    " + text if text else "", ("body", ti, si))
        add("  }")
        add("}")
        add("")
    add("int main(int argc, char *argv[]) {")
    for k, st in enumerate(spec["main_pro"]):
        if st[0] == "create":
            add(f"  {st[1]} = {CREATE_TEXT[sem_by_name(spec, st[1])['create']]};", ("main", k))
        else:
            add("", ("main", k))
    order = spec["spawn_order"]
    for n, ti in enumerate(order):
        t = tasks[ti]
        if spec.get("spawn_style", 5) == 5:
            add(f"  {t['tid']} = taskSpawn(")
            add(f'    "{t["name"]}", {t["macro"]},')
            add("    0, STACK_SIZE,")
            add(f"    (FUNCPTR){t['func']},")
            add("    0,0,0,0,0,0,0,0,0,0);")
        else:
            add(f'  {t["tid"]} = taskSpawn("{t["name"]}",')
            add(f"    {t['macro']}, 0, STACK_SIZE,")
            add(f"    (FUNCPTR){t['func']},")
            add("    0,0,0,0,0,0,0,0,0,0);")
        if n < len(order) - 1:
            st = spec["mid"][n]
            if st[0] == "create":
                add(f"  {st[1]} = {CREATE_TEXT[sem_by_name(spec, st[1])['create']]};", ("mid", n))
            else:
                add("", ("mid", n))
    if spec.get("blank_before_while"):
        add("")
    add("  while(1);")
    add("  return( 0 );")
    add("}")
    return lines, where


def sem_by_name(spec, name):
    for s in spec["sems"]:
        if s["name"] == name:
            return s
    raise KeyError(name)


def line_of(spec, place):
    """1-based line number of a 'where' entry (first line of a statement)."""
    _, where = render(spec)
    for i, w in enumerate(where):
        if w == place:
            return i + 1
    raise KeyError(place)


def body_line(spec, ti, si):
    return line_of(spec, ("body", ti, si))


def body_stmt_lines(spec):
    """{(task, stmt): first line} for every body statement."""
    _, where = render(spec)
    out = {}
    for i, w in enumerate(where):
        if w and w[0] == "body" and (w[1], w[2]) not in out:
            out[(w[1], w[2])] = i + 1
    return out


# ======================================================================
# Simulator: every interleaving of the tasks under VxWorks rules
# ======================================================================

class Op:
    __slots__ = ("kind", "arg", "line", "stmt", "text")

    def __init__(self, kind, arg, line, stmt, text):
        self.kind, self.arg, self.line, self.stmt, self.text = kind, arg, line, stmt, text


class Model:
    """Compiled program: per-task micro-operations with their line numbers."""

    def __init__(self, spec):
        self.spec = spec
        self.lines, self.where = render(spec)
        tasks = spec["tasks"]
        self.n = len(tasks)
        self.names = [t["name"] for t in tasks]
        self.keys = [t["key"] for t in tasks]
        self.prio = [t["prio"] for t in tasks]
        self.sem_names = [s["name"] for s in spec["sems"]]
        self.sem_keys = [s["key"] for s in spec["sems"]]
        self.sem_kind = [sem_kind(s["create"]) for s in spec["sems"]]
        self.sem_qprio = [s["create"] in ("MP", "MI") for s in spec["sems"]]
        self.sem_init = [sem_init(s["create"]) for s in spec["sems"]]
        self.fields = [(v, f) for v in spec["vars"] for f in spec["fields"]]
        first_line = {}
        helper_lines = {}
        for i, w in enumerate(self.where):
            if w and w[0] == "body" and (w[1], w[2]) not in first_line:
                first_line[(w[1], w[2])] = []
            if w and w[0] == "body":
                first_line[(w[1], w[2])].append(i + 1)
            if w and w[0] == "helper":
                helper_lines.setdefault(w[1], []).append(i + 1)
        self.ops = []
        for ti, t in enumerate(tasks):
            ops = []
            for si, st in enumerate(t["body"]):
                ops += self._compile(st, first_line[(ti, si)], si, helper_lines)
            if not ops:
                raise ValueError(f"task {t['name']} has no operation")
            self.ops.append(ops)
        self.wtotal = [sum(op.kind == "w" for op in ops) for ops in self.ops]
        self.wbefore = [[sum(op.kind == "w" for op in ops[:k]) for k in range(len(ops) + 1)]
                        for ops in self.ops]
        self.writers = [i for i in range(self.n) if self.wtotal[i]]

    def _compile(self, st, lns, si, helper_lines):
        k = st[0]
        line = lns[0]
        text = self.lines[line - 1].strip()
        fidx = {f: i for i, f in enumerate(self.fields)}
        if k in ("blank", "work"):
            return []
        if k == "delay":
            return [Op("delay", st[1], line, si, text)]
        if k in ("take", "give"):
            return [Op(k, self.sem_names.index(st[1]), line, si, text)]
        if k == "write":
            return [Op("w", fidx[(st[1], st[2])], line, si, text)]
        if k == "check":
            v = st[1]
            return [Op("r", fidx[(v, "x")], line, si, text), Op("r", fidx[(v, "y")], line, si, text),
                    Op("chk", None, line, si, text)]
        if k == "checkloc":
            v = st[1]
            return [Op("r", fidx[(v, "x")], lns[0], si, self.lines[lns[0] - 1].strip()),
                    Op("r", fidx[(v, "y")], lns[1], si, self.lines[lns[1] - 1].strip()),
                    Op("chk", None, lns[2], si, self.lines[lns[2] - 1].strip())]
        if k == "compute":
            ops = [Op("r", fidx[(v, f)], line, si, text) for v in st[1] for f in self.spec["fields"]]
            return ops + [Op("chk", None, line, si, text)]
        if k == "lock":
            return [Op("lock", None, line, si, text)]
        if k == "unlock":
            return [Op("unlock", None, line, si, text)]
        if k == "call":
            ops = []
            helper = self.spec["helper"]
            for hk, hst in enumerate(helper["body"]):
                hl = helper_lines[hk][0]
                htext = self.lines[hl - 1].strip()
                if hst[0] in ("take", "give"):
                    ops.append(Op(hst[0], self.sem_names.index(hst[1]), hl, si, htext))
            return ops
        raise ValueError(st)

    # ---------------- state ----------------
    # state = (pcs, st, sems, lock, data, wgen, rd, last)
    #   st[i]: 0 ready, >0 ticks left in taskDelay, <0 blocked on sem (-1-s)
    #   sems[s]: (a, b, queue): M: owner+1, count ; B: value, taker+1 ; C: count, 0
    #   rd[i]: (first_gen, mismatch, lost_line, blame) for the reads of a check
    def initial(self):
        sems = tuple((self.sem_init[s] if self.sem_kind[s] != "M" else 0, 0, ())
                     for s in range(len(self.sem_names)))
        return canon((tuple([0] * self.n), tuple([0] * self.n), sems, 0,
                      tuple([0] * len(self.fields)),
                      tuple(1 if i in self.writers else None for i in range(self.n)),
                      tuple((-1, 0, 0, frozenset()) for _ in range(self.n)), 0))

    def running(self, state):
        st, lock = state[1], state[3]
        if lock and st[lock - 1] == 0:
            return lock - 1
        ready = [i for i in range(self.n) if st[i] == 0]
        if not ready:
            return None
        return min(ready, key=lambda i: self.prio[i])

    def holder(self, state, s):
        a, b, _ = state[2][s]
        if self.sem_kind[s] == "M":
            return a - 1 if a else None
        if self.sem_kind[s] == "B":
            return b - 1 if (a == 0 and b) else None
        return None

    def held_by(self, state, t):
        return [s for s in range(len(self.sem_names)) if self.holder(state, s) == t]

    def lastline(self, state, t):
        pcs, st = state[0], state[1]
        if st[t] < 0:
            return self.ops[t][pcs[t]].line
        return self.ops[t][(pcs[t] - 1) % len(self.ops[t])].line

    def deadlock_cycle(self, state):
        """Wait-for cycle [(task, sem), ...] or None."""
        st = state[1]
        nxt = {}
        for t in range(self.n):
            if st[t] < 0:
                s = -1 - st[t]
                h = self.holder(state, s)
                if h is not None:
                    nxt[t] = (s, h)
        for start in nxt:
            seen, t = [], start
            while t in nxt and t not in [x for x, _ in seen]:
                seen.append((t, nxt[t][0]))
                t = nxt[t][1]
            if t in nxt and t in [x for x, _ in seen]:
                k = [x for x, _ in seen].index(t)
                return seen[k:]
        return None

    def tick(self, state):
        pcs, st, sems, lock, data, wgen, rd, last = state
        st2 = tuple((x - 1 if x > 0 else x) for x in st)
        return canon((pcs, st2, sems, lock, data, wgen, rd, last))

    def step(self, state, r):
        """Execute the next micro-operation of task r. Returns (state, info)."""
        pcs, st, sems, lock, data, wgen, rd, last = state
        pcs, st, sems, data, wgen, rd = list(pcs), list(st), list(sems), list(data), list(wgen), list(rd)
        info = {}
        if last and last - 1 != r:
            p = last - 1
            fg, mm, lost, blame = rd[p]
            if fg >= 0 and not lost:
                rd[p] = (fg, mm, self.lastline(state, p), blame)
        op = self.ops[r][pcs[r]]
        n_ops = len(self.ops[r])
        info["op"] = op
        advance = True

        def wake(w):
            st[w] = 0
            pcs[w] = (pcs[w] + 1) % len(self.ops[w])
            if pcs[w] == 0 and w in self.writers:
                wgen[w] += 1

        if op.kind == "delay":
            st[r] = op.arg
        elif op.kind == "take":
            s = op.arg
            a, b, q = sems[s]
            kind = self.sem_kind[s]
            got = False
            if kind == "M":
                if a == 0:
                    sems[s] = (r + 1, 1, q)
                    got = True
                elif a == r + 1:
                    sems[s] = (a, min(b + 1, RECURSION_CAP), q)
                    got = True
            elif kind == "B":
                if a == 1:
                    sems[s] = (0, r + 1, q)
                    got = True
            else:
                if a > 0:
                    sems[s] = (a - 1, 0, q)
                    got = True
            if not got:
                if self.sem_qprio[s]:
                    q2 = tuple(sorted(q + (r,), key=lambda i: self.prio[i]))
                else:
                    q2 = q + (r,)
                sems[s] = (a, b, q2)
                st[r] = -1 - s
                advance = False
                info["blocked"] = s
        elif op.kind == "give":
            s = op.arg
            a, b, q = sems[s]
            kind = self.sem_kind[s]
            if kind == "M":
                if a != r + 1:
                    info["badgive"] = s
                elif b > 1:
                    sems[s] = (a, b - 1, q)
                elif q:
                    w = q[0]
                    sems[s] = (w + 1, 1, q[1:])
                    wake(w)
                    info["woke"] = w
                else:
                    sems[s] = (0, 0, q)
            elif kind == "B":
                if q:
                    w = q[0]
                    sems[s] = (0, w + 1, q[1:])
                    wake(w)
                    info["woke"] = w
                else:
                    sems[s] = (1, 0, q)
            else:
                if q:
                    w = q[0]
                    sems[s] = (0, 0, q[1:])
                    wake(w)
                    info["woke"] = w
                else:
                    sems[s] = (min(a + 1, 3), 0, q)
        elif op.kind == "lock":
            lock = r + 1
        elif op.kind == "unlock":
            lock = 0
        elif op.kind == "w":
            data[op.arg] = wgen[r]
        elif op.kind == "r":
            g = data[op.arg]
            fg, mm, lost, blame = rd[r]
            if fg < 0:
                rd[r] = (g, mm, lost, blame)
            elif g != fg:
                culprits = set()
                for w in self.writers:
                    if w != r and 0 < self.wbefore[w][pcs[w]] < self.wtotal[w]:
                        culprits.add(self.lastline(state, w))
                if not culprits and lost:
                    culprits.add(lost)
                rd[r] = (fg, 1, lost, blame | frozenset(culprits))
        elif op.kind == "chk":
            fg, mm, lost, blame = rd[r]
            if mm:
                info["inco"] = blame
            rd[r] = (-1, 0, 0, frozenset())
        if advance:
            pcs[r] = (pcs[r] + 1) % n_ops
            if pcs[r] == 0 and r in self.writers:
                wgen[r] += 1
        new = canon((tuple(pcs), tuple(st), tuple(sems), lock, tuple(data), tuple(wgen),
                     tuple(rd), r + 1))
        return new, info

    def successors(self, state):
        out = []
        if any(x > 0 for x in state[1]):
            out.append((("tick",), self.tick(state), {}))
        r = self.running(state)
        if r is not None:
            ns, info = self.step(state, r)
            out.append((("run", r), ns, info))
        return out


def canon(state):
    """Relabel the write generations 0..k (only their equality and order matter)."""
    pcs, st, sems, lock, data, wgen, rd, last = state
    vals = set(data) | {g for g in wgen if g is not None} | {x[0] for x in rd if x[0] >= 0}
    m = {v: i for i, v in enumerate(sorted(vals))}
    return (pcs, st, sems, lock, tuple(m[v] for v in data),
            tuple(None if g is None else m[g] for g in wgen),
            tuple((m[x[0]] if x[0] >= 0 else -1, x[1], x[2], x[3]) for x in rd), last)


class Analysis:
    """Exhaustive exploration of the reachable states."""

    def __init__(self, model, cap=STATE_CAP):
        self.model = model
        init = model.initial()
        ids = {init: 0}
        states = [init]
        parent = [None]
        edges = []
        self.inco_target = None
        self.break_lines = set()
        self.dead_target = None
        self.dead_cycle = None
        self.stuck_all = None
        self.truncated = False
        dq = deque([0])
        while dq:
            sid = dq.popleft()
            s = states[sid]
            succ = model.successors(s)
            if not succ:
                if self.stuck_all is None:
                    self.stuck_all = sid
                continue
            for label, ns, info in succ:
                nid = ids.get(ns)
                if nid is None:
                    if len(states) >= cap:
                        self.truncated = True
                        continue
                    nid = len(states)
                    ids[ns] = nid
                    states.append(ns)
                    parent.append((sid, label))
                    dq.append(nid)
                    if self.dead_target is None:
                        cyc = model.deadlock_cycle(ns)
                        if cyc:
                            self.dead_target, self.dead_cycle = nid, cyc
                edges.append((sid, nid, label[1] if label[0] == "run" else None))
                if "inco" in info:
                    self.break_lines |= set(info["inco"])
                    if self.inco_target is None:
                        self.inco_target = nid
                        self.inco_edge = (sid, label)
        self.states, self.parent, self.ids = states, parent, ids
        # liveness: from which states can task t still execute something?
        rev = [[] for _ in states]
        exec_src = [set() for _ in range(model.n)]
        for a, b, actor in edges:
            rev[b].append(a)
            if actor is not None:
                exec_src[actor].add(a)
        self.stuck = {}
        for t in range(model.n):
            adv = set(exec_src[t])
            dq = deque(adv)
            while dq:
                x = dq.popleft()
                for y in rev[x]:
                    if y not in adv:
                        adv.add(y)
                        dq.append(y)
            for sid in range(len(states)):
                if sid not in adv:
                    kind = "blocked" if states[sid][1][t] < 0 else "starved"
                    self.stuck[t] = (kind, sid)
                    break

    @property
    def incoherent(self):
        return self.inco_target is not None

    @property
    def deadlock(self):
        return self.dead_target is not None

    def trace(self, target):
        """Labels from the initial state to the target state (for the inconsistency
        target: through the edge that actually printed 'diff')."""
        if target == self.inco_target and target is not None:
            sid, label = self.inco_edge
            return self._trace(sid) + [label]
        return self._trace(target)

    def _trace(self, target):
        out = []
        while self.parent[target] is not None:
            sid, label = self.parent[target]
            out.append(label)
            target = sid
        return out[::-1]


def analyze(spec):
    return Analysis(Model(spec))


def race_verdict(an):
    """'oui' (inconsistency possible), 'normal', 'bloquee' or 'famine'."""
    if an.incoherent:
        return "oui"
    if an.stuck:
        kinds = [k for k, _ in an.stuck.values()]
        return "bloquee" if "blocked" in kinds else "famine"
    return "normal"


def dead_verdict(an):
    """'oui' (deadlock reachable), 'non', 'famine' or 'bloquee'."""
    if an.deadlock:
        return "oui"
    if an.stuck:
        kinds = [k for k, _ in an.stuck.values()]
        return "bloquee" if "blocked" in kinds else "famine"
    return "non"


# ---------------------------------------------------------------- traces

def tcol(model, t):
    return "{%s|%s}" % (model.keys[t], model.names[t])


def scol(model, s):
    return "{%s|%s}" % (model.sem_keys[s], model.sem_names[s])


def describe_trace(model, labels, final_note=None, limit=8):
    """Short French bullets (markup) replaying a trace, consecutive steps merged."""
    state = model.initial()
    bullets = []
    run_task, run_lines, run_end = None, [], ""

    def flush():
        nonlocal run_task, run_lines, run_end
        if run_task is not None and (run_lines or run_end):
            ls = list(dict.fromkeys(run_lines))          # execution order, no repeat
            where = ""
            if ls:
                where = "l. " + (", ".join(map(str, ls)) if len(ls) <= 3 else f"{ls[0]} → {ls[-1]}")
            txt = f"- {tcol(model, run_task)} : {where}{run_end}"
            bullets.append(txt)
        run_task, run_lines, run_end = None, [], ""

    for label in labels:
        if label[0] == "tick":
            before = state[1]
            running_before = model.running(state)
            state = model.tick(state)
            woke = [t for t in range(model.n) if before[t] == 1 and state[1][t] == 0]
            if woke:
                flush()
                now = model.running(state)
                txt = "- ⏰ tick : " + ", ".join(tcol(model, t) for t in woke) + " se réveille"
                if now in woke and running_before is not None and running_before != now:
                    txt += (f" et préempte {tcol(model, running_before)} "
                            f"(prio {model.prio[now]} < {model.prio[running_before]})")
                bullets.append(txt)
            continue
        r = label[1]
        if run_task != r:
            flush()
            run_task = r
        op = model.ops[r][state[0][r]]
        state, info = model.step(state, r)
        run_lines.append(op.line)
        if op.kind == "r" and not run_end:
            v, f = model.fields[op.arg]
            run_end = f" (lit {v}.{f})"
        elif op.kind == "r" and run_end.startswith(" (lit "):
            v, f = model.fields[op.arg]
            run_end = run_end[:-1] + f", {v}.{f})"
        if op.kind == "take" and "blocked" in info:
            run_end = f" ; {scol(model, op.arg)} pris → **bloquée** (l. {op.line})"
            run_lines.remove(op.line)
            flush()
        elif op.kind == "take":
            run_end = f" (prend {scol(model, op.arg)})" if not run_end else run_end
            if run_end and scol(model, op.arg) not in run_end:
                run_end = run_end[:-1] + f", {scol(model, op.arg)})"
        elif op.kind == "delay":
            run_end += " ; taskDelay → s'endort"
            flush()
        elif "inco" in info:
            run_end = " ; lit p incohérent → **diff affiché**"
            flush()
    flush()
    if len(bullets) > limit:
        bullets = bullets[:2] + ["- …"] + bullets[-(limit - 3):]
    if final_note:
        bullets.append(final_note)
    return bullets


def cycle_text(model, cyc):
    parts = []
    for t, s in cyc:
        parts.append(f"{tcol(model, t)} attend {scol(model, s)}")
    return " ; ".join(parts)


# ======================================================================
# Program generators
# ======================================================================

DS_PAIR = (dict(name="TaskCompute", func="taskCompute", macro="PRIO_TC", tid="tidTaskCompute", ret="int"),
           dict(name="TaskUpdatePosition", func="taskUpdatePosition", macro="PRIO_TUP",
                tid="tidTaskUpdatePosition", ret="void"))
RACE_PAIRS = [
    (dict(name="tCalc", func="taskCalc", macro="PRIO_CALC", tid="tidCalc", ret="void"),
     dict(name="tGps", func="taskGps", macro="PRIO_GPS", tid="tidGps", ret="void")),
    (dict(name="tAff", func="taskAff", macro="PRIO_AFF", tid="tidAff", ret="void"),
     dict(name="tCapt", func="taskCapt", macro="PRIO_CAPT", tid="tidCapt", ret="void")),
    (dict(name="tCtrl", func="taskCtrl", macro="PRIO_CTRL", tid="tidCtrl", ret="void"),
     dict(name="tPos", func="taskPos", macro="PRIO_POS", tid="tidPos", ret="void")),
]
THIRD = dict(name="tLog", func="taskLog", macro="PRIO_LOG", tid="tidLog", ret="void")
DEAD_PAIRS = [
    (dict(name="tCtrl", func="taskCtrl", macro="PRIO_CTRL", tid="tidCtrl", ret="void", work="commander"),
     dict(name="tLog", func="taskLog", macro="PRIO_LOG", tid="tidLog", ret="void", work="journaliser"),
     ["semBus", "semSd"]),
    (dict(name="tNav", func="taskNav", macro="PRIO_NAV", tid="tidNav", ret="void", work="piloter"),
     dict(name="tVis", func="taskVis", macro="PRIO_VIS", tid="tidVis", ret="void", work="analyser"),
     ["semCam", "semMot"]),
]
DEAD_TRIO = ([dict(name="tNav", func="taskNav", macro="PRIO_NAV", tid="tidNav", ret="void", work="piloter"),
              dict(name="tVis", func="taskVis", macro="PRIO_VIS", tid="tidVis", ret="void", work="analyser"),
              dict(name="tDiag", func="taskDiag", macro="PRIO_DIAG", tid="tidDiag", ret="void",
                   work="tester")],
             ["semCam", "semMot", "semLog"])

B = ("blank",)


def _base_spec(family, kind, vars_, sensor_arg, externs, ds=False):
    return {"family": family, "kind": kind, "fields": ["x", "y"], "vars": vars_,
            "sensor_arg": sensor_arg, "tasks": [], "sems": [], "decl": [B, B, B],
            "externs": externs, "helper": None, "main_pro": [B, B, B, B], "mid": [],
            "spawn_style": 5 if ds else 3, "blank_before_while": False,
            "code_order": [], "define_order": [], "tid_order": [], "spawn_order": []}


def _add_sem(spec, name, create):
    spec["sems"].append({"name": name, "create": create, "key": SEM_KEYS[len(spec["sems"])]})


def _finish(spec, rng, ds=False):
    """Orders, declarations and creations (random surface unless DS-exact)."""
    n = len(spec["tasks"])
    idx = list(range(n))
    if not ds:
        spec["code_order"] = rng.sample(idx, n)
        spec["define_order"] = sorted(idx, key=lambda i: spec["tasks"][i]["prio"]) \
            if rng.random() < 0.5 else list(spec["code_order"])
        spec["tid_order"] = rng.sample(idx, n)
        spec["spawn_order"] = rng.sample(idx, n)
    spec["mid"] = [B] * (n - 1)
    decl = [("semdecl", s["name"]) for s in spec["sems"]]
    spec["decl"] = decl + [B]
    pro = [("create", s["name"]) for s in spec["sems"]]
    spec["main_pro"] = pro + [B] * max(1, 2 - len(pro))
    return spec


def _prios(rng, n):
    """n distinct VxWorks priorities (small value = high priority), random spread."""
    vals = sorted(rng.sample(range(5, 201, 5), n))
    return vals


def fig1_spec():
    s = _base_spec("race", "fig1", ["p"], False, ["int getPositionX();", "int getPositionY();", ""], ds=True)
    tc = dict(DS_PAIR[0], key="A", prio=10,
              body=[("delay", 1), B, B, B, ("check", "p"), B, B, B])
    tup = dict(DS_PAIR[1], key="B", prio=20,
               body=[B, B, B, ("write", "p", "x"), ("write", "p", "y"), B, B, B])
    s["tasks"] = [tc, tup]
    s["code_order"], s["define_order"], s["tid_order"], s["spawn_order"] = [0, 1], [0, 1], [1, 0], [0, 1]
    s["mid"] = [B]
    return s


def fig3_spec():
    s = _base_spec("dead", "fig3", ["p1", "p2"], True,
                   ["", "int computeFromPos(", "  t_position p1,", "  t_position p2 );", ""], ds=True)
    tc = dict(DS_PAIR[0], key="A", prio=10,
              body=[("delay", 1), B, ("take", "sem2"), ("take", "sem1"), B, ("compute", ["p1", "p2"]), B,
                    ("give", "sem1"), ("give", "sem2")])
    tup = dict(DS_PAIR[1], key="B", prio=20,
               body=[("take", "sem1"), ("take", "sem2"), B, ("write", "p1", "x"), ("write", "p1", "y"),
                     ("write", "p2", "x"), ("write", "p2", "y"), B, ("give", "sem2"), ("give", "sem1")])
    s["tasks"] = [tc, tup]
    _add_sem(s, "sem1", "M")
    _add_sem(s, "sem2", "M")
    s["code_order"], s["define_order"], s["tid_order"], s["spawn_order"] = [0, 1], [0, 1], [1, 0], [0, 1]
    s["decl"] = [("semdecl", "sem1"), ("semdecl", "sem2")]
    s["externs"] = ["", "int computeFromPos(", "  t_position p1,", "  t_position p2 );", ""]
    s["main_pro"] = [("create", "sem1"), ("create", "sem2"), B]
    s["mid"] = [B]
    s["blank_before_while"] = True
    return s


# ---------------------------------------------------------------- race family

RACE_KINDS = {
    # kind: (level, French description shown before the answer)
    "fig1": (1, "Figure 1 du DS"),
    "base": (2, "Lecteur prioritaire, écrivain sans protection"),
    "inv_nodelay": (2, "Priorités inversées, écrivain sans taskDelay"),
    "inv_delay": (2, "Priorités inversées, écrivain avec taskDelay"),
    "inv_mid": (2, "Priorités inversées, taskDelay entre les écritures"),
    "reader_nodelay": (2, "Lecteur prioritaire sans taskDelay"),
    "prot_ok": (3, "Les deux tâches protégées par un sémaphore"),
    "prot_writer": (3, "Seul l'écrivain est protégé"),
    "prot_reader": (3, "Seul le lecteur est protégé"),
    "prot_empty": (3, "Sémaphore binaire créé SEM_EMPTY"),
    "nogive_w": (3, "Un semGive manque dans l'écrivain"),
    "nogive_r": (3, "Un semGive manque dans le lecteur"),
    "misplaced": (3, "semTake placé entre les deux écritures"),
    "lock_ok": (3, "taskLock() autour des écritures"),
    "lock_wrong": (3, "taskLock() dans le lecteur seulement"),
}
RACE_EXPECT = {"fig1": "oui", "base": "oui", "inv_nodelay": "famine", "inv_delay": "oui", "inv_mid": "oui",
               "reader_nodelay": "famine", "prot_ok": "normal", "prot_writer": "oui", "prot_reader": "oui",
               "prot_empty": "bloquee", "nogive_w": "bloquee", "nogive_r": "bloquee", "misplaced": "oui",
               "lock_ok": "normal", "lock_wrong": "oui"}


def race_spec(rng, kind):
    """Generate a fig.1-like program of the given kind (random surface)."""
    if kind == "fig1":
        return fig1_spec()
    ds_names = rng.random() < 0.35
    pair = DS_PAIR if ds_names else rng.choice(RACE_PAIRS)
    s = _base_spec("race", kind, ["p"], False, ["int getPositionX();", "int getPositionY();", ""], ds=ds_names)
    hi, lo = _prios(rng, 2)
    reader_hi = kind in ("base", "reader_nodelay", "lock_ok", "lock_wrong") or \
        (kind in ("prot_ok", "prot_writer", "prot_reader", "prot_empty", "nogive_w", "nogive_r", "misplaced")
         and rng.random() < 0.6)
    rprio, wprio = (hi, lo) if reader_hi else (lo, hi)
    style = "check" if (ds_names or rng.random() < 0.5) else "checkloc"
    third = rng.random() < 0.3 and not ds_names
    kb, ka = (2, 1) if third else rng.choice([(3, 3), (2, 3), (3, 2), (2, 2)])
    # reader body
    rdelay = None if kind == "reader_nodelay" else rng.choice([1, 1, 2, 5])
    rbefore, rafter = [B] * kb, [B] * ka
    # writer body
    wdelay_pos = None
    if kind == "base":
        wdelay_pos = rng.choice([None, None, "start", "end", "mid"])
    elif kind == "inv_delay":
        wdelay_pos = rng.choice(["start", "end"])
    elif kind == "inv_mid":
        wdelay_pos = "mid"
    elif kind in ("inv_nodelay", "lock_ok", "lock_wrong"):
        wdelay_pos = None if kind == "inv_nodelay" else rng.choice([None, "end"])
    else:  # protected kinds: a high-priority writer must sleep, or the reader starves
        wdelay_pos = rng.choice(["start", "end"]) if not reader_hi else rng.choice([None, "end", "start"])
    wn = rng.choice([1, 2, 3])
    wbefore, wafter = [B] * kb, [B] * ka
    writes = [("write", "p", "x"), ("write", "p", "y")]
    if wdelay_pos == "mid":
        writes = [writes[0], ("delay", wn), writes[1]]
    sem = rng.choice(["sem", "semP"])
    create = None
    prot_r = prot_w = False
    if kind in ("prot_ok", "prot_writer", "prot_reader", "prot_empty", "nogive_w", "nogive_r", "misplaced"):
        create = {"prot_empty": "BE"}.get(kind) or rng.choice(["M", "M", "MP", "BF", "MI"])
        if kind in ("nogive_w", "nogive_r") and rng.random() < 0.5:
            create = "BF"
        prot_r = kind not in ("prot_writer",)
        prot_w = kind not in ("prot_reader",)
    if prot_r:
        rbefore[-1] = ("take", sem)
        if kind != "nogive_r":
            rafter[0] = ("give", sem)
    if prot_w:
        if kind == "misplaced":
            writes = [writes[0], ("take", sem)] + writes[1:]
        else:
            wbefore[-1] = ("take", sem)
        if kind != "nogive_w":
            wafter[0] = ("give", sem)
    if kind == "lock_ok":
        wbefore[-1], wafter[0] = ("lock",), ("unlock",)
    if kind == "lock_wrong":
        rbefore[-1], rafter[0] = ("lock",), ("unlock",)
    rbody = ([("delay", rdelay), B] if rdelay else []) + rbefore[:-1] + [rbefore[-1]] + [(style, "p")] + rafter
    if rdelay and rng.random() < 0.5:
        rbody = [("delay", rdelay)] + rbefore + [(style, "p")] + rafter
    wbody = ([("delay", wn)] if wdelay_pos == "start" else []) + wbefore + writes + wafter + \
            ([("delay", wn)] if wdelay_pos == "end" else [])
    s["tasks"] = [dict(pair[0], key="A", prio=rprio, body=rbody),
                  dict(pair[1], key="B", prio=wprio, body=wbody)]
    if create:
        _add_sem(s, sem, create)
    if third:
        # a task that never sleeps starves every less urgent one: keep tLog above it
        top = wprio if wdelay_pos is None else 250
        if rdelay is None:
            top = min(top, rprio)
        third_prio = rng.choice([p for p in range(5, 201, 5) if p not in (hi, lo) and p < top] or [1])
        s["tasks"].append(dict(THIRD, key="C", prio=third_prio,
                               body=[("delay", rng.choice([1, 2, 3])), ("work", "logState")]))
    _finish(s, rng, ds=False)
    if ds_names:
        s["spawn_style"] = 5
    return s


# ---------------------------------------------------------------- deadlock family

DEAD_KINDS = {
    "fig3": (4, "Figure 3 du DS"),
    "base": (5, "Deux tâches, deux sémaphores"),
    "inv_nodelay": (5, "Priorités inversées, prioritaire sans taskDelay"),
    "inv_delay": (5, "Priorités inversées, les deux avec taskDelay"),
    "same_order": (5, "Deux tâches, deux sémaphores (ordre à lire)"),
    "guard": (5, "Trois sémaphores dont un commun"),
    "lock": (5, "taskLock() dans la tâche la moins prioritaire"),
    "inv_safe": (5, "Mutex SEM_INVERSION_SAFE"),
    "delay_between": (5, "taskDelay entre deux semTake"),
    "nested_b": (5, "Fonction qui reprend un sémaphore binaire"),
    "nested_m": (5, "Fonction qui reprend un mutex"),
    "cycle3": (5, "Trois tâches, trois sémaphores"),
    "chain3": (5, "Trois tâches, trois sémaphores (ordre à lire)"),
    "cycle3_hog": (5, "Trois tâches, la plus prioritaire sans taskDelay"),
}
DEAD_EXPECT = {"fig3": "oui", "base": "oui", "inv_nodelay": "famine", "inv_delay": "oui",
               "same_order": "non", "guard": "non", "lock": "non", "inv_safe": "oui",
               "delay_between": "oui", "nested_b": "oui", "nested_m": "non", "cycle3": "oui",
               "chain3": "non", "cycle3_hog": "famine"}
DEAD_REASON = {"same_order": "order", "chain3": "order", "guard": "guard", "lock": "lock",
               "nested_m": "recursive"}


def _crit_body(order, work_stmt, delay=None, lock=False, between=None, nested=None, blanks=True):
    """take order..., work, give reverse; optional delay at start/end, taskLock, delay between takes."""
    body = []
    if delay and delay[0] == "start":
        body += [("delay", delay[1])] + ([B] if blanks else [])
    if lock:
        body.append(("lock",))
    for k, s in enumerate(order):
        body.append(("take", s))
        if between and k == 0:
            body.append(("delay", between))
    body += ([B] if blanks else []) + [work_stmt]
    if nested:
        body.append(("call", nested))
    body += ([B] if blanks else []) + [("give", s) for s in reversed(order)]
    if lock:
        body.append(("unlock",))
    if delay and delay[0] == "end":
        body.append(("delay", delay[1]))
    return body


def dead_spec(rng, kind):
    if kind == "fig3":
        return fig3_spec()
    if kind in ("cycle3", "chain3", "cycle3_hog"):
        return _dead_trio(rng, kind)
    ds_like = rng.random() < 0.4
    if ds_like:
        names = DS_PAIR
        semn = ["sem1", "sem2"]
        s = _base_spec("dead", kind, ["p1", "p2"], True,
                       ["int computeFromPos(", "  t_position p1,", "  t_position p2 );", ""], ds=True)
        works = [("compute", ["p1", "p2"]), None]
    else:
        a, b_, semn = rng.choice(DEAD_PAIRS)
        names = (a, b_)
        s = _base_spec("dead", kind, ["p"], False, [f"void {a['work']}();", f"void {b_['work']}();", ""])
        works = [("work", a["work"]), ("work", b_["work"])]
    hi, lo = _prios(rng, 2)
    # task 0 is the DS "TaskCompute" role (delay at start), task 1 the updater
    p0, p1 = (hi, lo)
    if kind in ("inv_nodelay", "inv_delay"):
        p0, p1 = (lo, hi)
    d0 = ("start", rng.choice([1, 1, 2]))
    d1 = None
    if kind == "inv_delay" or (kind not in ("inv_nodelay",) and rng.random() < 0.35):
        d1 = (rng.choice(["start", "end"]), rng.choice([1, 2]))
    if kind == "inv_nodelay":
        d1 = None
    o0 = [semn[1], semn[0]]
    o1 = [semn[0], semn[1]]
    if rng.random() < 0.5:
        o0, o1 = o1, o0
    if kind in ("same_order", "nested_m", "nested_b"):
        o1 = list(o0)
    if kind == "guard":
        s_guard = rng.choice(["semG", "semAll"])
        o0, o1 = [s_guard] + o0, [s_guard] + o1
    lock1 = kind == "lock"
    between = rng.choice([1, 2]) if kind == "delay_between" else None
    if ds_like:
        wbody = [("write", "p1", "x"), ("write", "p1", "y"), ("write", "p2", "x"), ("write", "p2", "y")]
    body0 = _crit_body(o0, works[0], delay=d0, between=between)
    if ds_like:
        body1 = []
        if d1 and d1[0] == "start":
            body1 += [("delay", d1[1])]
        if lock1:
            body1.append(("lock",))
        body1 += [("take", x) for x in o1] + [B] + wbody + [B] + [("give", x) for x in reversed(o1)]
        if lock1:
            body1.append(("unlock",))
        if d1 and d1[0] == "end":
            body1.append(("delay", d1[1]))
    else:
        body1 = _crit_body(o1, works[1], delay=d1, lock=lock1)
    s["tasks"] = [dict(names[0], key="A", prio=p0, body=body0), dict(names[1], key="B", prio=p1, body=body1)]
    if kind in ("nested_b", "nested_m"):
        target = rng.randrange(2)
        held = s["tasks"][target]["body"]
        inner = o0[-1]
        hname = "logPos" if ds_like else "tracer"
        s["helper"] = {"name": hname, "body": [("take", inner), ("work", "logWrite"), ("give", inner)]}
        k = max(i for i, st in enumerate(held) if st[0] in ("compute", "work", "write"))
        held.insert(k + 1, ("call", hname))
        if s["externs"][-1] == "":
            s["externs"] = s["externs"][:-1] + ["void logWrite();", ""] if not ds_like else s["externs"]
    creates = {"inv_safe": "MI"}
    for name in sorted({x for t in s["tasks"] for st in t["body"] if st[0] == "take" for x in [st[1]]},
                       key=lambda x: (x not in semn, semn.index(x) if x in semn else 0)):
        code = creates.get(kind) or rng.choice(["M", "M", "MP", "BF"])
        if kind == "nested_b" and name == o0[-1]:
            code = "BF"
        if kind == "nested_m" and name == o0[-1]:
            code = rng.choice(["M", "MP"])
        _add_sem(s, name, code)
    _finish(s, rng, ds=False)
    if ds_like:
        s["spawn_style"] = 5
    return s


def _dead_trio(rng, kind):
    tasks, semn = DEAD_TRIO
    s = _base_spec("dead", kind, ["p"], False,
                   ["void " + ", ".join(f"{t['work']}()" for t in tasks) + ";", ""])
    s["fields"] = ["x", "y"]
    orders = [[semn[0], semn[1]], [semn[2], semn[0]], [semn[1], semn[2]]]   # Cam→Mot, Log→Cam, Mot→Log
    if kind == "chain3":
        k = rng.randrange(3)
        orders[k] = orders[k][::-1]
    prios = _prios(rng, 3)
    rng.shuffle(prios)
    top = min(range(3), key=lambda i: prios[i])
    bodies = []
    for i in range(3):
        if kind == "cycle3_hog" and i == top:
            delay = None
        elif i == max(range(3), key=lambda j: prios[j]) and rng.random() < 0.5:
            delay = None if kind != "chain3" else ("end", 1)
        else:
            delay = ("start", rng.choice([1, 2, 3]))
        bodies.append(_crit_body(orders[i], ("work", tasks[i]["work"]), delay=delay, blanks=False))
    s["tasks"] = [dict(tasks[i], key=TASK_KEYS[i], prio=prios[i], body=bodies[i]) for i in range(3)]
    for name in semn:
        _add_sem(s, name, rng.choice(["M", "MP", "BF"]))
    _finish(s, rng, ds=False)
    return s


def gen_case(rng, family, kind, tries=60):
    """Draw a program of this kind whose SIMULATED verdict is the intended one."""
    make = race_spec if family == "race" else dead_spec
    expect = (RACE_EXPECT if family == "race" else DEAD_EXPECT)[kind]
    verdict = race_verdict if family == "race" else dead_verdict
    spec = an = None
    for _ in range(tries):
        spec = make(rng, kind)
        an = analyze(spec)
        if verdict(an) == expect and not an.truncated:
            return spec, an
    raise RuntimeError(f"generator {family}:{kind} did not reach '{expect}' ({verdict(an)})")


# ======================================================================
# Editing (corrections) and their verification
# ======================================================================

def held_profile(spec):
    """{(task, stmt): frozenset of sems held} for every data statement (static walk)."""
    out = {}
    helper = spec.get("helper")
    for ti, t in enumerate(spec["tasks"]):
        held = {}
        for si, st in enumerate(t["body"]):
            if st[0] == "take":
                held[st[1]] = held.get(st[1], 0) + 1
            elif st[0] == "give" and held.get(st[1]):
                held[st[1]] -= 1
            elif st[0] in ("write", "check", "checkloc", "compute", "work"):
                out[(ti, si)] = frozenset(k for k, v in held.items() if v > 0)
            elif st[0] == "lock":
                held["@lock"] = 1
            elif st[0] == "unlock":
                held["@lock"] = 0
            elif st[0] == "call" and helper:
                pass
    return out


def changed_lines(orig, edited):
    a, _ = render(orig)
    b, _ = render(edited)
    return [i + 1 for i in range(min(len(a), len(b))) if a[i] != b[i]] + \
        list(range(min(len(a), len(b)) + 1, max(len(a), len(b)) + 1))


def verify_race_fix(orig, edited):
    """(ok, bullets) for a correction of a race program."""
    model = Model(edited)
    an = Analysis(model)
    bullets = []
    used = {st[1] for t in edited["tasks"] for st in t["body"] if st[0] in ("take", "give")}
    created = {st[1] for st in edited["main_pro"] if st[0] == "create"}
    late = {st[1] for st in edited["mid"] if st[0] == "create"}
    for s in sorted(used - created - late):
        bullets.append(f"- {s} n'est jamais créé : il faut un sem…Create() dans main, avant les taskSpawn (§4.3)")
    for s in sorted(late & used):
        bullets.append(f"- {s} est créé APRÈS un taskSpawn : la tâche déjà lancée l'utilise non initialisé")
    if an.incoherent:
        tr = describe_trace(model, an.trace(an.inco_target), limit=5)
        bullets.append("- l'incohérence reste possible :")
        bullets += ["  " + b if not b.startswith("- ") else b for b in tr[-4:]]
    already = {t for t, (k, _) in Analysis(Model(orig)).stuck.items() if k == "starved"}
    for t, (kind, sid) in sorted(an.stuck.items()):
        if kind == "starved" and t in already:
            continue
        if kind == "blocked":
            s = -1 - an.states[sid][1][t]
            bullets.append(f"- {tcol(model, t)} finit bloquée pour toujours sur {scol(model, s)} "
                           "(semGive manquant ou sémaphore créé vide)")
        else:
            bullets.append(f"- {tcol(model, t)} ne s'exécute plus jamais (famine : une tâche plus prioritaire "
                           "ne s'endort jamais)")
    ok = not bullets
    if ok:
        codes = {sem_by_name(edited, s)["create"] for s in used} if used else set()
        if codes & {"BF"}:
            bullets.append("- marche, mais semMCreate est préférable : propriétaire, récursif, "
                           "SEM_INVERSION_SAFE (§4.3.1)")
        if any(st[0] == "lock" for t in edited["tasks"] for st in t["body"]):
            bullets.append("- taskLock marche sur monoprocesseur mais retarde TOUTES les tâches "
                           "(§4.2, NPP §8.6)")
    return ok, bullets


def verify_dead_fix(orig, edited, max_lines=2):
    model = Model(edited)
    an = Analysis(model)
    bullets = []
    if an.deadlock:
        tr = describe_trace(model, an.trace(an.dead_target), limit=6)
        bullets.append("- l'interblocage reste possible : " + cycle_text(model, an.dead_cycle))
        bullets += tr[-3:]
    for t, (kind, sid) in sorted(an.stuck.items()):
        if an.deadlock:
            break
        if kind == "blocked":
            bullets.append(f"- {tcol(model, t)} finit bloquée pour toujours")
        else:
            bullets.append(f"- {tcol(model, t)} ne s'exécute plus jamais (famine)")
    before, after = held_profile(orig), held_profile(edited)
    for key, need in before.items():
        have = after.get(key, frozenset())
        missing = need - have
        if missing:
            line = body_line(edited, *key)
            bullets.append(f"- l. {line} : la donnée n'est plus protégée par "
                           + ", ".join(sorted(missing)) + " (exclusion perdue, §4.1)")
            break
    ch = changed_lines(orig, edited)
    if not bullets and len(ch) > max_lines:
        bullets.append(f"- {len(ch)} lignes modifiées : le DS en demande {max_lines} au plus")
    return not bullets, bullets


# ---------------------------------------------------------------- candidate fixes (level 6)

def _swap_in(spec, ti, a, b):
    s = copy.deepcopy(spec)
    body = s["tasks"][ti]["body"]
    body[a], body[b] = body[b], body[a]
    return s


def _takes(spec, ti):
    return [si for si, st in enumerate(spec["tasks"][ti]["body"]) if st[0] == "take"]


def _gives(spec, ti):
    return [si for si, st in enumerate(spec["tasks"][ti]["body"]) if st[0] == "give"]


def dead_candidates(spec):
    """[(label markup, edited spec)] plausible corrections of a deadlocking program."""
    m = Model(spec)
    lines = body_stmt_lines(spec)
    out = []
    for ti in range(len(spec["tasks"])):
        tk = _takes(spec, ti)
        if len(tk) >= 2:
            a, b = tk[-2], tk[-1]
            out.append((f"Échanger les l. {lines[(ti, a)]} et {lines[(ti, b)]} ({tcol(m, ti)} : ses semTake)",
                        _swap_in(spec, ti, a, b)))
        gv = _gives(spec, ti)
        if len(gv) >= 2:
            a, b = gv[0], gv[1]
            out.append((f"Échanger les l. {lines[(ti, a)]} et {lines[(ti, b)]} ({tcol(m, ti)} : ses semGive)",
                        _swap_in(spec, ti, a, b)))
    if len(spec["tasks"]) == 2 and all(len(_takes(spec, t)) >= 2 for t in range(2)):
        s2 = spec
        for ti in range(2):
            tk = _takes(s2, ti)
            s2 = _swap_in(s2, ti, tk[-2], tk[-1])
        out.append(("Échanger les deux semTake dans CHACUNE des deux tâches", s2))
    s3 = copy.deepcopy(spec)
    for s in s3["sems"]:
        s["create"] = "MI"
    out.append(("Créer les sémaphores avec SEM_Q_PRIORITY | SEM_INVERSION_SAFE", s3))
    if len(spec["tasks"]) == 2:
        s4 = copy.deepcopy(spec)
        a, b = s4["tasks"][0]["prio"], s4["tasks"][1]["prio"]
        s4["tasks"][0]["prio"], s4["tasks"][1]["prio"] = b, a
        out.append((f"Échanger les priorités {spec['tasks'][0]['macro']} et {spec['tasks'][1]['macro']}", s4))
    top = min(range(len(spec["tasks"])), key=lambda i: spec["tasks"][i]["prio"])
    dl = [si for si, st in enumerate(spec["tasks"][top]["body"]) if st[0] == "delay"]
    if dl:
        s5 = copy.deepcopy(spec)
        s5["tasks"][top]["body"][dl[0]] = B
        out.append((f"Supprimer le taskDelay de {tcol(m, top)} (l. {lines[(top, dl[0])]})", s5))
    return out


def race_candidates(spec, rng):
    """[(label, edited spec)] plausible corrections of a race program (no sem yet)."""
    m = Model(spec)
    lines = body_stmt_lines(spec)
    r = next(i for i, t in enumerate(spec["tasks"]) if any(st[0] in ("check", "checkloc") for st in t["body"]))
    w = next(i for i, t in enumerate(spec["tasks"]) if any(st[0] == "write" for st in t["body"]))
    sem = "sem"

    def crit_bounds(ti, kinds):
        body = spec["tasks"][ti]["body"]
        idx = [si for si, st in enumerate(body) if st[0] in kinds]
        before = [si for si in range(idx[0]) if body[si][0] == "blank"]
        after = [si for si in range(idx[-1] + 1, len(body)) if body[si][0] == "blank"]
        return idx, before, after

    def protect(s, ti, kinds, give=True, create="M"):
        idx, before, after = crit_bounds(ti, kinds)
        body = s["tasks"][ti]["body"]
        body[before[-1]] = ("take", sem)
        if give:
            body[after[0]] = ("give", sem)
        if not any(x["name"] == sem for x in s["sems"]):
            _add_sem(s, sem, create)
            s["decl"][s["decl"].index(B)] = ("semdecl", sem)
            s["main_pro"][s["main_pro"].index(B)] = ("create", sem)
        return s

    def label(create, tasks):
        parts = []
        for ti, kinds, give in tasks:
            idx, before, after = crit_bounds(ti, kinds)
            g = f"/{lines[(ti, after[0])]}" if give else " (sans semGive)"
            parts.append(f"{tcol(m, ti)} l. {lines[(ti, before[-1])]}{g}")
        return f"{CREATE_LABEL[create]} ; semTake/semGive : " + ", ".join(parts)

    rk, wk = ("check", "checkloc"), ("write",)
    out = []
    try:
        crit_bounds(r, rk)
        crit_bounds(w, wk)
    except (IndexError, StopIteration):
        return out
    good = rng.choice(["M", "MP"])
    s = protect(protect(copy.deepcopy(spec), w, wk, create=good), r, rk)
    out.append((label(good, [(w, wk, True), (r, rk, True)]), s))
    out.append((label("M", [(w, wk, True)]), protect(copy.deepcopy(spec), w, wk)))
    out.append((label("M", [(r, rk, True)]), protect(copy.deepcopy(spec), r, rk)))
    s = protect(protect(copy.deepcopy(spec), w, wk, create="BE"), r, rk)
    out.append((label("BE", [(w, wk, True), (r, rk, True)]), s))
    s = protect(protect(copy.deepcopy(spec), w, wk), r, rk, give=False)
    out.append((label("M", [(w, wk, True), (r, rk, False)]), s))
    s4 = copy.deepcopy(spec)
    a, b = s4["tasks"][r]["prio"], s4["tasks"][w]["prio"]
    s4["tasks"][r]["prio"], s4["tasks"][w]["prio"] = b, a
    out.append((f"Échanger les priorités {spec['tasks'][r]['macro']} et {spec['tasks'][w]['macro']}", s4))
    s5 = copy.deepcopy(spec)
    body = s5["tasks"][w]["body"]
    k = [si for si, st in enumerate(body) if st[0] == "write"][0]
    if not any(st[0] == "delay" for st in body[k:k + 2]):
        body.insert(k + 1, ("delay", 1))
        # keep the line count: drop one blank after the writes
        after = [si for si in range(k + 2, len(body)) if body[si][0] == "blank"]
        if after:
            del body[after[-1]]
        out.append((f"Ajouter taskDelay(1) entre les deux écritures de {tcol(m, w)} (l. {lines[(w, k)]})", s5))
    s6 = copy.deepcopy(spec)
    idx, before, after = crit_bounds(w, wk)
    s6["tasks"][w]["body"][before[-1]] = ("lock",)
    s6["tasks"][w]["body"][after[0]] = ("unlock",)
    out.append((f"taskLock() / taskUnlock() en l. {lines[(w, before[-1])]}/{lines[(w, after[0])]} "
                f"({tcol(m, w)})", s6))
    return out


# ======================================================================
# Rounds: the questions of one case
# ======================================================================

RACE_VERDICT_TEXT = {
    "oui": "Oui, le message « diff » peut s'afficher",
    "normal": "Non, jamais, et les deux tâches tournent normalement",
    "bloquee": "Non, mais une tâche finit bloquée pour toujours",
    "famine": "Non, mais une tâche ne s'exécute jamais (famine)",
}
DEAD_VERDICT_TEXT = {
    "oui": "Oui, un interblocage est possible",
    "non": "Non, aucun entrelacement ne forme de cycle",
    "famine": "Non, mais une tâche ne s'exécute jamais (famine)",
}
REASONS = {
    "order": "Toutes les tâches prennent les sémaphores dans le même ordre (pas d'attente circulaire)",
    "guard": "Un sémaphore commun est pris en premier : une seule tâche à la fois entre dans la zone",
    "lock": "taskLock() : la tâche peu prioritaire ne peut pas être préemptée en détenant un sémaphore",
    "recursive": "semMCreate est récursif : la tâche peut reprendre le mutex qu'elle détient déjà",
    "pip": "SEM_INVERSION_SAFE (héritage de priorité) empêche l'interblocage",
    "forever": "WAIT_FOREVER garantit que chaque tâche finit par obtenir le sémaphore",
}
REASON_RULE = {
    "order": "ordre global d'acquisition : il casse l'attente circulaire (§4.5.2)",
    "guard": "un seul détenteur à la fois de la zone : pas de détention et attente croisée (§4.5.2)",
    "lock": "taskLock = protocole non préemptif (NPP) : pas d'interblocage, mais tout le monde attend (§8.6)",
    "recursive": "un mutex VxWorks a un propriétaire et peut être repris par lui (§4.3.1) ; "
                 "un sémaphore binaire non",
}


def race_case_ids():
    return [f"race:{k}" for k in RACE_KINDS]


def dead_case_ids():
    return [f"dead:{k}" for k in DEAD_KINDS]


FIX_CASES = ["fix:race", "fix:dead"]


def why_options(model, an, rng):
    """'Why?' QCM for an inconsistency: (options, index of the right one)."""
    labels = an.trace(an.inco_target)
    r = next(i for i in range(model.n) if any(op.kind == "chk" for op in model.ops[i]))
    w = model.writers[0]
    # find the cause of the first inconsistency: writer partial or reader split
    lines_w = {op.line for op in model.ops[w]}
    cause_w = [l for l in an.break_lines if l in lines_w]
    delays_w = {op.line for op in model.ops[w] if op.kind == "delay"}
    R, W = tcol(model, r), tcol(model, w)
    if cause_w and all(l in delays_w for l in cause_w):
        good = f"{W} s'endort (taskDelay) entre les deux écritures : {R} lit p à moitié à jour"
    elif cause_w:
        good = (f"{R}, plus prioritaire, se réveille au tick (fin de son taskDelay) et préempte {W} "
                "entre les deux écritures")
        if model.prio[r] > model.prio[w]:
            good = f"{W} perd le processeur entre les deux écritures et {R} lit p à moitié à jour"
    else:
        good = f"{W}, plus prioritaire, préempte {R} entre la lecture de p.x et celle de p.y"
    hi = min(range(model.n), key=lambda i: model.prio[i])
    lo = max((r, w), key=lambda i: model.prio[i])
    bad = [f"{tcol(model, lo)} préempte {tcol(model, hi)} car sa valeur de priorité est plus grande",
           "Le tourniquet (round-robin) de VxWorks partage le processeur par quanta entre les deux tâches",
           "getPositionX() et getPositionY() renvoient des valeurs différentes",
           "Les deux tâches s'exécutent en même temps sur deux processeurs"]
    opts = [good] + rng.sample(bad, 3)
    rng.shuffle(opts)
    _ = labels
    return opts, opts.index(good)


class Round:
    """All the data of one case; the GUI asks its questions in order."""

    def __init__(self, case_id, rng):
        self.case_id = case_id
        family, kind = case_id.split(":", 1)
        self.rng = rng
        self.family, self.kind = family, kind
        self.fix_cands = None
        if family == "fix":
            self._make_fix(kind)
            return
        self.spec, self.an = gen_case(rng, family, kind)
        self.model = self.an.model
        if family == "race":
            self.verdict = race_verdict(self.an)
            self.verdict_opts = list(RACE_VERDICT_TEXT)
        else:
            self.verdict = dead_verdict(self.an)
            self.verdict_opts = list(DEAD_VERDICT_TEXT)
        self.steps = self._steps()

    def _make_fix(self, kind):
        rng = self.rng
        for _ in range(40):
            if kind == "race":
                sub = rng.choice(["base", "base", "inv_delay", "inv_mid"])
                spec, an = gen_case(rng, "race", sub)
                cands = race_candidates(spec, rng)
                check = verify_race_fix
            else:
                sub = rng.choice(["base", "base", "inv_delay", "delay_between", "cycle3", "fig3"])
                spec, an = gen_case(rng, "dead", sub)
                cands = dead_candidates(spec)
                check = verify_dead_fix
            graded = [(lab, s2, *check(spec, s2)) for lab, s2 in cands]
            good = [g for g in graded if g[2]]
            bad = [g for g in graded if not g[2]]
            if good and len(bad) >= 3:
                pick = [rng.choice(good)] + rng.sample(bad, 3)
                rng.shuffle(pick)
                self.spec, self.an, self.model = spec, an, an.model
                self.fix_cands = pick
                self.fix_right = next(i for i, g in enumerate(pick) if g[2])
                self.steps = ["fixqcm"]
                self.verdict = None
                return
        raise RuntimeError("no candidate set")

    def _steps(self):
        if self.family == "race":
            steps = (["logic"] if self.kind == "fig1" else []) + ["verdict"]
            if self.verdict == "oui":
                steps += ["line", "why"]
            if self.verdict in ("oui", "bloquee"):     # famine: no semaphore can fix it
                steps.append("place")
            return steps
        steps = ["verdict"]
        if self.verdict == "oui":
            steps += ["scenario", "swap"]
        elif self.verdict == "non":
            steps.append("reason")
        return steps

    # ---- data for each question ----
    def reason_options(self):
        good = DEAD_REASON[self.kind]
        pool = [k for k in REASONS if k != good]
        opts = [good] + self.rng.sample(pool, 3)
        self.rng.shuffle(opts)
        return opts, opts.index(good)

    def answer_texts(self):
        """Strings that must NOT appear on screen before the answer."""
        out = []
        if self.verdict:
            table = RACE_VERDICT_TEXT if self.family == "race" else DEAD_VERDICT_TEXT
            out.append(table[self.verdict])
        return out


# ======================================================================
# Coarse stepper for the deadlock scenario (the player drives it)
# ======================================================================

SYNC = ("take", "give", "delay", "lock", "unlock")


def next_sync(model, state, t):
    """Next synchronisation op of task t (op object), scanning from its pc."""
    pc = state[0][t]
    ops = model.ops[t]
    for k in range(len(ops)):
        op = ops[(pc + k) % len(ops)]
        if op.kind in SYNC:
            return op
    return ops[pc]


def why_not_runnable(model, state, t):
    st = state[1]
    if st[t] < 0:
        s = -1 - st[t]
        h = model.holder(state, s)
        who = f" (détenu par {tcol(model, h)})" if h is not None else ""
        return f"{tcol(model, t)} est bloquée sur {scol(model, s)}{who}"
    if st[t] > 0:
        return f"{tcol(model, t)} dort (taskDelay) : seul un tick la réveille"
    r = model.running(state)
    if r is not None and r != t:
        if state[3] and state[3] - 1 == r:
            return f"{tcol(model, r)} a fait taskLock() : aucun changement de tâche possible"
        return (f"{tcol(model, r)} (prio {model.prio[r]}) est prête et plus prioritaire que "
                f"{tcol(model, t)} (prio {model.prio[t]}) : VxWorks exécute toujours la plus prioritaire")
    return ""


def coarse_step(model, state, t):
    """Run task t up to and including its next sync op. Returns (state, text) or (None, reason)."""
    if model.running(state) != t:
        return None, why_not_runnable(model, state, t)
    lines = []
    for _ in range(60):
        op = model.ops[t][state[0][t]]
        state, info = model.step(state, t)
        lines.append(op.line)
        if op.kind in SYNC or model.running(state) != t:
            break
    if op.kind == "take" and "blocked" in info:
        txt = f"{tcol(model, t)} l. {op.line} : {scol(model, op.arg)} déjà pris → **bloquée**"
    elif op.kind == "take":
        txt = f"{tcol(model, t)} l. {op.line} : prend {scol(model, op.arg)}"
    elif op.kind == "give":
        txt = f"{tcol(model, t)} l. {op.line} : rend {scol(model, op.arg)}"
        if "woke" in info:
            txt += f" → {tcol(model, info['woke'])} l'obtient"
    elif op.kind == "delay":
        txt = f"{tcol(model, t)} l. {op.line} : taskDelay → s'endort"
    elif op.kind == "lock":
        txt = f"{tcol(model, t)} l. {op.line} : taskLock()"
    elif op.kind == "unlock":
        txt = f"{tcol(model, t)} l. {op.line} : taskUnlock()"
    else:
        txt = f"{tcol(model, t)} l. {lines[0]} → {lines[-1]}"
    return state, txt


def tick_step(model, state):
    before = state[1]
    r0 = model.running(state)
    state = model.tick(state)
    woke = [t for t in range(model.n) if before[t] == 1 and state[1][t] == 0]
    if not any(x > 0 for x in before):
        return state, "⏰ tick : personne n'attend, rien ne change"
    if not woke:
        return state, "⏰ tick : les délais en cours diminuent d'un tick"
    txt = "⏰ tick : " + ", ".join(tcol(model, t) for t in woke) + " se réveille"
    r1 = model.running(state)
    if r0 is not None and r1 != r0:
        txt += f" → préempte {tcol(model, r0)}"
    return state, txt


def shortest_deadlock_moves(model, an):
    """Coarse moves ('tick' or task index) replaying the BFS deadlock trace."""
    moves = []
    for label in an.trace(an.dead_target):
        if label[0] == "tick":
            moves.append("tick")
        elif not moves or moves[-1] != label[1] or True:
            moves.append(label[1])
    return moves


# ======================================================================
# Self-test (logic only)
# ======================================================================

def _plain(markup):
    return _TOKEN.sub(lambda m: m.group(2) if m.group(2) is not None else m.group(3), markup)


def selftest():
    import time
    t0 = time.time()
    problems = []

    def check(cond, msg):
        if not cond:
            problems.append(msg)

    # --- figure 1 rendered as in the DS
    s1 = fig1_spec()
    lines, _ = render(s1)
    check(len(lines) == 70, f"fig1 has {len(lines)} lines")
    exp = {5: "#define PRIO_TC 10", 6: "#define PRIO_TUP 20", 13: "t_position p;", 25: "taskDelay( 1 );",
           29: "if ( p.x != p.y ) {", 44: "p.x = getPositionX();", 45: "p.y = getPositionY();",
           52: "int main(int argc, char *argv[]) {", 57: "tidTaskCompute = taskSpawn(", 68: "while(1);"}
    for n, txt in exp.items():
        check(lines[n - 1].strip() == txt, f"fig1 line {n}: {lines[n - 1]!r}")
    for n in (17, 18, 19, 26, 27, 28, 33, 34, 35, 41, 42, 43, 46, 47, 48, 53, 54, 55, 56):
        check(lines[n - 1] == "", f"fig1 line {n} should be blank")
    an1 = analyze(s1)
    check(race_verdict(an1) == "oui", "fig1 must be inconsistent")
    check(an1.break_lines == {44}, f"fig1 break lines {an1.break_lines}")
    tr = describe_trace(an1.model, an1.trace(an1.inco_target))
    check(any("préempte" in b for b in tr) and "diff affiché" in tr[-1], f"fig1 trace {tr}")

    # --- fig. 1 corrected as in the DS correction
    fix = copy.deepcopy(s1)
    _add_sem(fix, "sem", "M")
    fix["decl"][0] = ("semdecl", "sem")
    fix["main_pro"][0] = ("create", "sem")
    fix["tasks"][0]["body"][3] = ("take", "sem")
    fix["tasks"][0]["body"][5] = ("give", "sem")
    fix["tasks"][1]["body"][2] = ("take", "sem")
    fix["tasks"][1]["body"][5] = ("give", "sem")
    ok, why = verify_race_fix(s1, fix)
    check(ok, f"DS correction refused: {why}")
    check(changed_lines(s1, fix) == [17, 28, 33, 43, 46, 53], f"fix lines {changed_lines(s1, fix)}")
    wrong = copy.deepcopy(fix)
    wrong["tasks"][0]["body"][3] = B
    wrong["tasks"][0]["body"][5] = B
    check(not verify_race_fix(s1, wrong)[0], "writer-only protection accepted")
    wrong = copy.deepcopy(fix)
    wrong["sems"][0]["create"] = "BE"
    ok, why = verify_race_fix(s1, wrong)
    check(not ok and any("bloquée" in b for b in why), f"SEM_EMPTY accepted {why}")
    wrong = copy.deepcopy(fix)
    wrong["tasks"][1]["body"][5] = B
    ok, why = verify_race_fix(s1, wrong)
    check(not ok and any("bloquée" in b for b in why), f"missing semGive accepted {why}")
    late = copy.deepcopy(fix)
    late["main_pro"][0] = B
    late["mid"][0] = ("create", "sem")
    check(not verify_race_fix(s1, late)[0], "late creation accepted")
    bfull = copy.deepcopy(fix)
    bfull["sems"][0]["create"] = "BF"
    ok, why = verify_race_fix(s1, bfull)
    check(ok and any("préférable" in b for b in why), f"semB full {ok} {why}")

    # --- figure 3: deadlock, DS scenario, 2-line correction
    s3 = fig3_spec()
    lines3, _ = render(s3)
    check(len(lines3) == 72, f"fig3 has {len(lines3)} lines")
    for n, txt in {29: "semTake( sem2, WAIT_FOREVER );", 30: "semTake( sem1, WAIT_FOREVER );",
                   41: "semTake( sem1, WAIT_FOREVER );", 42: "semTake( sem2, WAIT_FOREVER );",
                   32: "computeFromPos( p1, p2 );", 49: "semGive( sem2 );", 50: "semGive( sem1 );",
                   55: "sem1 = semMCreate( SEM_Q_FIFO );", 56: "sem2 = semMCreate( SEM_Q_FIFO );",
                   70: "while(1);"}.items():
        check(lines3[n - 1].strip() == txt, f"fig3 line {n}: {lines3[n - 1]!r}")
    an3 = analyze(s3)
    check(dead_verdict(an3) == "oui", "fig3 must deadlock")
    m3 = an3.model
    st = m3.initial()
    st, _ = coarse_step(m3, st, 0)               # TC: taskDelay
    st2, why = coarse_step(m3, st, 0)
    check(st2 is None and "dort" in _plain(why), "sleeping TC ran")
    st, _ = coarse_step(m3, st, 1)               # TUP takes sem1
    st, txt = tick_step(m3, st)                  # TC wakes and preempts
    check("préempte" in _plain(txt), txt)
    st2, why = coarse_step(m3, st, 1)
    check(st2 is None and "plus prioritaire" in _plain(why), "TUP ran while TC ready")
    st, _ = coarse_step(m3, st, 0)               # TC takes sem2
    st, txt = coarse_step(m3, st, 0)             # TC blocks on sem1
    check("bloquée" in _plain(txt), txt)
    st, txt = coarse_step(m3, st, 1)             # TUP blocks on sem2
    check(m3.deadlock_cycle(st) is not None, "DS scenario is not a deadlock")
    good = _swap_in(s3, 0, 2, 3)
    ok, why = verify_dead_fix(s3, good)
    check(ok, f"DS deadlock fix refused {why}")
    check(changed_lines(s3, good) == [29, 30], changed_lines(s3, good))
    for lab, cand in dead_candidates(s3):
        ok, _ = verify_dead_fix(s3, cand)
        plain = _plain(lab)
        if "ses semGive" in plain or "CHACUNE" in plain or "INVERSION" in plain:
            check(not ok, f"wrong fix accepted: {plain}")
        if "Supprimer le taskDelay" in plain or "priorités" in plain:
            check(not ok, f"wrong fix accepted: {plain}")
    bad_swap = _swap_in(s3, 0, 3, 7)             # take sem1 <-> give sem1: exclusion lost
    ok, why = verify_dead_fix(s3, bad_swap)
    check(not ok, "exclusion loss accepted")

    # --- 1000 random draws: generators reach their intent, verdicts are balanced
    rng = random.Random(7)
    race_kinds = [k for k in RACE_KINDS if k != "fig1"]
    dead_kinds = [k for k in DEAD_KINDS if k != "fig3"]
    counts = {"race": {}, "dead": {}}
    surface = {"race": {}, "dead": {}}
    maxlen = 0
    nlines = 0
    n_draws = 1000
    for i in range(n_draws):
        if i % 2:
            fam, kind = "race", rng.choice(race_kinds)
        else:
            fam, kind = "dead", rng.choice(dead_kinds)
        try:
            spec, an = gen_case(rng, fam, kind)
        except RuntimeError as exc:
            problems.append(str(exc))
            continue
        v = race_verdict(an) if fam == "race" else dead_verdict(an)
        counts[fam][v] = counts[fam].get(v, 0) + 1
        lines, _ = render(spec)
        maxlen = max(maxlen, max(len(x) for x in lines))
        nlines = max(nlines, len(lines))
        if fam == "race":
            m = an.model
            r = next(t for t in range(m.n) if any(op.kind == "chk" for op in m.ops[t]))
            w = m.writers[0]
            key = ("reader_hi" if m.prio[r] < m.prio[w] else "writer_hi",
                   "protected" if spec["sems"] else "bare")
            if v == "oui":
                check(an.break_lines, f"race {kind}: no break line")
                check("diff affiché" in describe_trace(m, an.trace(an.inco_target), limit=99)[-1],
                      f"race {kind}: trace does not end on the inconsistency")
                check(all(any(op.line == l for t in range(m.n) for op in m.ops[t]) for l in an.break_lines),
                      f"race {kind}: break line outside the code")
        else:
            orders = [[st[1] for st in t["body"] if st[0] == "take"] for t in spec["tasks"]]
            succ = {}
            for o in orders:
                for a_, b_ in zip(o, o[1:]):
                    if a_ != b_:
                        succ.setdefault(a_, set()).add(b_)

            def reach(a_, b_, seen=()):
                return any(x == b_ or (x not in seen and reach(x, b_, seen + (x,))) for x in succ.get(a_, ()))
            crossed = any(reach(x, x) for x in succ)
            key = ("crossed" if crossed else "same", len(spec["tasks"]))
            if v == "oui":
                moves = shortest_deadlock_moves(an.model, an)
                stt = an.model.initial()
                for mv in moves:
                    stt = an.model.tick(stt) if mv == "tick" else an.model.step(stt, mv)[0]
                check(an.model.deadlock_cycle(stt) is not None, f"dead {kind}: replay failed")
        surface[fam].setdefault(key, set()).add(v)
        if fam == "race" and v in ("oui", "bloquee") and i < 400:
            ok, why = verify_race_fix(spec, race_reference_fix(spec))
            check(ok, f"race {kind}: reference fix refused {why}")
        if fam == "dead" and v == "oui" and i < 400:
            check(coarse_solution(an.model) is not None, f"dead {kind}: no coarse scenario")
        if i < 120 and fam == "dead" and v == "oui":
            rd = Round(f"dead:{kind}", random.Random(i))
            check("scenario" in rd.steps and "swap" in rd.steps, f"dead round steps {rd.steps}")
    check(maxlen <= 43, f"code line too long: {maxlen}")
    check(nlines <= 80, f"program too long: {nlines} lines")
    for fam, c in counts.items():
        tot = sum(c.values())
        for v, k in c.items():
            check(0.08 <= k / tot <= 0.7, f"{fam}: verdict {v} is {k}/{tot}")
    # no surface feature decides the answer alone
    for key in (("reader_hi", "bare"), ("writer_hi", "bare"), ("reader_hi", "protected"),
                ("writer_hi", "protected")):
        check(len(surface["race"].get(key, ())) >= 2, f"race surface {key} → {surface['race'].get(key)}")
    for key in (("crossed", 2), ("crossed", 3)):
        check(len(surface["dead"].get(key, ())) >= 2, f"dead surface {key} → {surface['dead'].get(key)}")
    print(f"[draws] {n_draws} programs: race {counts['race']}, dead {counts['dead']}")
    print(f"[surface] race {dict((k, sorted(v)) for k, v in surface['race'].items())}")
    print(f"[surface] dead {dict((k, sorted(v)) for k, v in surface['dead'].items())}")

    # --- rounds: questions, answers hidden, candidate corrections
    for cid in race_case_ids() + dead_case_ids() + FIX_CASES:
        for seed in range(6):
            rd = Round(cid, random.Random(seed))
            if rd.family == "fix":
                check(sum(1 for g in rd.fix_cands if g[2]) == 1 and len(rd.fix_cands) == 4,
                      f"{cid}: candidates {[(_plain(g[0]), g[2]) for g in rd.fix_cands]}")
                continue
            if rd.family == "race" and rd.verdict == "oui":
                opts, k = why_options(rd.model, rd.an, rd.rng)
                check(len(set(opts)) == 4, f"{cid}: why options")
            if rd.family == "dead" and rd.verdict == "non":
                opts, k = rd.reason_options()
                check(opts[k] == DEAD_REASON[rd.kind], cid)
    for i in range(40):
        rd = Round("fix:race" if i % 2 else "fix:dead", random.Random(100 + i))
        good = [g for g in rd.fix_cands if g[2]]
        check(len(good) == 1, f"fix round {i}: {len(good)} right answers")
    print(f"selftest time {time.time() - t0:.1f} s")
    if problems:
        print("PROBLEMS:")
        for p in problems[:40]:
            print("  -", p)
        return 1
    print("ds_vxworks logic selftest OK")
    return 0




# ======================================================================
# Helpers shared by the GUI and the tests
# ======================================================================

SYNC_STMTS = ("take", "give", "lock", "unlock")


def strip_protection(spec):
    """Same program without any semaphore / taskLock (line count unchanged)."""
    s = copy.deepcopy(spec)
    for t in s["tasks"]:
        t["body"] = [B if st[0] in SYNC_STMTS else st for st in t["body"]]
    s["sems"] = []
    s["decl"] = [B if st[0] == "semdecl" else st for st in s["decl"]]
    s["main_pro"] = [B if st[0] == "create" else st for st in s["main_pro"]]
    s["mid"] = [B if st[0] == "create" else st for st in s["mid"]]
    return s


def race_reference_fix(spec):
    """A correct correction (mutex around both critical sections)."""
    bare = strip_protection(spec)
    lab, fixed = race_candidates(bare, random.Random(0))[0]
    return fixed


def coarse_solution(model, limit=4000):
    """Shortest list of coarse moves ('tick' or task) reaching a deadlock, or None."""
    start = model.initial()
    prev = {start: None}
    dq = deque([start])
    while dq and len(prev) < limit:
        s = dq.popleft()
        if model.deadlock_cycle(s):
            moves = []
            while prev[s] is not None:
                s, mv = prev[s]
                moves.append(mv)
            return moves[::-1]
        cand = []
        r = model.running(s)
        if r is not None:
            cand.append((r, coarse_step(model, s, r)[0]))
        if any(x > 0 for x in s[1]):
            cand.append(("tick", tick_step(model, s)[0]))
        for mv, ns in cand:
            if ns is not None and ns not in prev:
                prev[ns] = (s, mv)
                dq.append(ns)
    return None


def stuck_explanation(model, an):
    """Bullets explaining a 'famine' or 'bloquee' verdict."""
    out = []
    for t, (kind, sid) in sorted(an.stuck.items()):
        state = an.states[sid]
        if kind == "starved":
            hog = model.running(state)
            if hog is None or hog == t:
                continue
            out.append(f"- {tcol(model, t)} ne s'exécute jamais : {tcol(model, hog)} (prio {model.prio[hog]}) "
                       "ne s'endort jamais (ni taskDelay ni blocage)")
        else:
            s = -1 - state[1][t]
            h = model.holder(state, s)
            if h == t:
                why = f"{scol(model, s)} est binaire : il n'est pas récursif"
            elif h is not None:
                why = f"{tcol(model, h)} ne rend jamais {scol(model, s)} (semGive manquant)"
            else:
                why = f"{scol(model, s)} est créé vide : personne ne fait le premier semGive"
            out.append(f"- {tcol(model, t)} reste bloquée sur {scol(model, s)} : {why}")
        if len(out) >= 2:
            break
    rule = "- famine : la plus prioritaire doit s'endormir pour laisser tourner les autres (§3.5)" \
        if any(k == "starved" for k, _ in an.stuck.values()) else \
        "- exclusion mutuelle : sémaphore créé plein (1), chaque semTake suivi de son semGive (§4.3.1)"
    return out[:2] + [rule]


def case_items():
    """Coverage items: every kind of case, with a stable id."""
    items = []
    letters = "abcdefghij"
    nr = {"oui": "diff possible", "normal": "aucun problème", "bloquee": "tâche bloquée", "famine": "famine"}
    nd = {"oui": "interblocage", "non": "pas d'interblocage", "famine": "famine"}
    prot = [k for k, (lv, _) in RACE_KINDS.items() if lv == 3]
    var2 = [k for k, (lv, _) in RACE_KINDS.items() if lv == 2]
    for k, (lv, desc) in RACE_KINDS.items():
        if k == "fig1":
            hidden = "Figure 1 du DS"
        elif lv == 2:
            hidden = f"Variante sans sémaphore ({letters[var2.index(k)]})"
        else:
            hidden = f"Code déjà protégé ({letters[prot.index(k)]})"
        items.append(dict(id=f"race:{k}", group="Incohérence (fig. 1)", hidden=hidden,
                          full=f"{desc} → {nr[RACE_EXPECT[k]]}"))
    two = [k for k in DEAD_KINDS if k not in ("fig3", "cycle3", "chain3", "cycle3_hog")]
    three = ["cycle3", "chain3", "cycle3_hog"]
    for k, (lv, desc) in DEAD_KINDS.items():
        if k == "fig3":
            hidden = "Figure 3 du DS"
        elif k in three:
            hidden = f"Trois tâches ({letters[three.index(k)]})"
        else:
            hidden = f"Deux tâches ({letters[two.index(k)]})"
        items.append(dict(id=f"dead:{k}", group="Interblocage (fig. 3)", hidden=hidden,
                          full=f"{desc} → {nd[DEAD_EXPECT[k]]}"))
    items.append(dict(id="fix:race", group="Quelle correction ?", hidden="Corriger une incohérence",
                      full="Corriger une incohérence → 1 sur 4 tient"))
    items.append(dict(id="fix:dead", group="Quelle correction ?", hidden="Corriger un interblocage",
                      full="Corriger un interblocage → 1 sur 4 tient"))
    return items


LEVELS = [
    ("Fig. 1", "Niveau 1 · Figure 1 du DS : la cohérence de p peut-elle casser ? Où ? Corrige-la.",
     ["race:fig1"], 1),
    ("Qui préempte ?", "Niveau 2 · Nouveau : priorités inversées, taskDelay déplacé, lecture coupée en deux.",
     [f"race:{k}" for k, (lv, _) in RACE_KINDS.items() if lv == 2], 4),
    ("Protections", "Niveau 3 · Nouveau : le code est déjà « protégé »… la protection tient-elle ?",
     [f"race:{k}" for k, (lv, _) in RACE_KINDS.items() if lv == 3], 4),
    ("Fig. 3", "Niveau 4 · Figure 3 du DS : construis le scénario d'interblocage, corrige en 2 lignes.",
     ["dead:fig3"], 1),
    ("Interblocage ?", "Niveau 5 · Nouveau : 2 ou 3 tâches, pièges et codes sains, à toi de trancher.",
     [f"dead:{k}" for k, (lv, _) in DEAD_KINDS.items() if lv == 5], 4),
    ("Corrections", "Niveau 6 · Nouveau : 4 corrections plausibles, une seule tient (le simulateur juge).",
     list(FIX_CASES), 4),
]


def level_of(case_id):
    for i, (_, _, cases, _) in enumerate(LEVELS):
        if case_id in cases:
            return i
    return 0


# ======================================================================
# GUI
# ======================================================================

BG = "#fdfdfd"
INK = "#2c3e50"
MUTED = "#7f8c8d"
API_WORDS = {"semTake", "semGive", "taskDelay", "taskLock", "taskUnlock", "semMCreate", "semBCreate",
             "semCCreate", "taskSpawn"}
HL = {"select": "#fcf3cf", "good": "#d5f5e3", "bad": "#fadbd8", "added": "#e8f8f5", "swap": "#d6eaf8"}
RIGHT_W = 340
LIST_W = 36


def fit_panel(cov, list_w):
    """Narrow the coverage panel (keeps the window under 1280 px).
    Works around a layout quirk of ui_common.Coverage.build: the hint label
    "double-clic = rejouer ce cas" is packed side='bottom' AFTER the list, so it
    lands to the right of the scrollbar and widens the panel."""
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


class DSApp:
    def __init__(self, root, cover_path=None, seed=None):
        import tkinter as tk
        from tkinter import font as tkfont
        self.tk = tk
        self.root = root
        root.title("Lis le code comme au DS — VxWorks (DS 2020-2021, partie I)")
        root.configure(bg=BG)
        self.rng = random.Random(seed)
        self.code_font = tkfont.Font(family=MONO, size=10)
        self.code_bold = tkfont.Font(family=MONO, size=10, weight="bold")
        self.f_btn = ("Helvetica", 11)
        self.cov = Coverage("ds_vxworks", case_items(), self.pick_case)
        if cover_path:
            self.cov.path = cover_path
            self.cov._load()
        self.score = 0
        self.asked = 0
        # --- top bar
        top = tk.Frame(root, bg="#ecf0f1")
        top.pack(side="top", fill="x")
        self.level_btns = []
        for i, (short, _, _, _) in enumerate(LEVELS):
            b = tk.Button(top, text=f"{i + 1}. {short}", relief="flat", font=("Helvetica", 10, "bold"),
                          command=lambda i=i: self.start_level(i))
            b.pack(side="left", padx=2, pady=3)
            self.level_btns.append(b)
        tk.Button(top, text="↺ Rejouer", relief="flat", bg="#aed6f1", font=("Helvetica", 10, "bold"),
                  command=lambda: self.start_level(self.level)).pack(side="right", padx=4)
        self.score_lbl = tk.Label(top, text="", bg="#ecf0f1", font=("Helvetica", 11, "bold"), fg=INK)
        self.score_lbl.pack(side="right", padx=8)
        self.level_lbl = tk.Label(root, text="", bg=BG, fg="#1a5276", font=("Helvetica", 11, "italic"),
                                  anchor="w")
        self.level_lbl.pack(side="top", fill="x", padx=8)
        # --- main row
        main = tk.Frame(root, bg=BG)
        main.pack(side="top", fill="both", expand=True)
        self.canvas = tk.Canvas(main, bg="white", highlightthickness=1, highlightbackground="#d5d8dc")
        self.canvas.pack(side="left", fill="y", padx=(6, 4), pady=4)
        self.canvas.bind("<Button-1>", self.on_canvas_click)
        right = tk.Frame(main, bg=BG, width=RIGHT_W)
        right.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        self.right = right
        # coverage panel at the bottom of the right column: the window never widens
        panel = self.cov.build(right, width=RIGHT_W)
        fit_panel(self.cov, LIST_W)
        self.cov.listbox.config(height=9)
        self.cov.toggle_btn.config(command=self.toggle_cov, text="▲ Couverture")
        panel.pack(side="bottom", fill="x")
        self.banner = Banner(right, palette=PALETTE, font=("Helvetica", 12), width=36, max_lines=13)
        self.banner.pack(side="top", fill="x")
        self.state_cv = tk.Canvas(right, bg="#f8f9f9", height=1, highlightthickness=0, width=RIGHT_W)
        self.state_cv.pack(side="top", fill="x", pady=(4, 0))
        self.journal = Banner(right, palette=PALETTE, font=("Helvetica", 10), width=36, max_lines=8,
                              bg="#f4f6f7")
        self.actions = tk.Frame(right, bg=BG)
        self.actions.pack(side="top", fill="x", pady=4)
        self.journal.pack(side="top", fill="x", pady=(4, 0), before=self.actions)
        self.journal.pack_forget()
        self.next_btn = tk.Button(right, text="Suivant ▶", font=("Helvetica", 12, "bold"), bg="#5dade2",
                                  fg="white", relief="flat", command=self.next_step)
        self.hl = {}
        self.markers = {}
        self.level = 0
        self.round = None
        self.start_level(0)

    # ---------------------------------------------------------------- levels and rounds
    def toggle_cov(self):
        self.cov._toggle()
        self.cov.toggle_btn.config(text="▼ Couverture" if self.cov._open else "▲ Couverture")

    def pick_case(self, case_id):
        """Coverage panel: replay exactly this case."""
        self.start_level(level_of(case_id), forced=case_id)

    def start_level(self, i, forced=None):
        self.level = i
        short, announce, cases, n = LEVELS[i]
        for k, b in enumerate(self.level_btns):
            b.config(bg="#5dade2" if k == i else "#d5dbdb", fg="white" if k == i else INK)
        self.level_lbl.config(text=announce)
        self.rounds_total = n
        self.round_no = 0
        self.level_good = 0
        self.level_asked = 0
        self.last_case = None
        self.new_round(forced)

    def choose_case(self):
        cases = LEVELS[self.level][2]
        if len(cases) == 1:
            return cases[0]
        weights = [(1 if self.cov.status.get(c) == "ok" else 4) * (0.2 if c == self.last_case else 1)
                   for c in cases]
        return self.rng.choices(cases, weights)[0]

    def new_round(self, forced=None):
        case = forced or self.choose_case()
        self.last_case = case
        self.round_no += 1
        self.round = Round(case, self.rng)
        self.spec = copy.deepcopy(self.round.spec)
        self.model = self.round.model
        self.step_i = 0
        self.round_ok = True
        self.hl, self.markers = {}, {}
        self.draw_code()
        self.ask()

    def update_score(self):
        self.score_lbl.config(text=f"Score {self.score} / {self.asked}   ·   round {self.round_no}/"
                                   f"{self.rounds_total}")

    def grade(self, ok):
        """First answer of a question: score and round status."""
        self.asked += 1
        self.level_asked += 1
        if ok:
            self.score += 1
            self.level_good += 1
        else:
            self.round_ok = False
        self.update_score()

    def say(self, markup):
        self.banner.set(markup)

    def clear_actions(self):
        for w in self.actions.winfo_children():
            w.destroy()
        self.next_btn.pack_forget()
        self.state_cv.config(height=1)
        self.state_cv.delete("all")
        self.journal.max_lines = 8
        self.log("")
        self.click_mode = None

    def log(self, markup):
        """Small journal under the banner (hidden when empty)."""
        if markup:
            self.journal.set(markup)
            if not self.journal.winfo_ismapped():
                self.journal.pack(side="top", fill="x", pady=(4, 0), before=self.actions)
        else:
            self.journal.pack_forget()

    def show_next(self, text="Suivant ▶"):
        self.next_btn.config(text=text)
        self.next_btn.pack(side="top", pady=6)

    def next_step(self):
        self.step_i += 1
        if self.step_i < len(self.round.steps):
            self.ask()
            return
        self.cov.record(self.round.case_id, self.round_ok)
        if self.round_no < self.rounds_total:
            self.new_round()
        else:
            self.level_summary()

    def level_summary(self):
        self.clear_actions()
        tk = self.tk
        self.say(f"**Niveau terminé** : {self.level_good} / {self.level_asked} réponses justes du premier coup\n"
                 "- ↺ Rejouer pour de nouveaux tirages\n- ou passe au niveau suivant")
        row = tk.Frame(self.actions, bg=BG)
        row.pack(fill="x")
        tk.Button(row, text="↺ Rejouer", font=self.f_btn, bg="#aed6f1", relief="flat",
                  command=lambda: self.start_level(self.level)).pack(side="left", padx=4)
        if self.level + 1 < len(LEVELS):
            tk.Button(row, text="Niveau suivant ▶", font=self.f_btn, bg="#5dade2", fg="white", relief="flat",
                      command=lambda: self.start_level(self.level + 1)).pack(side="left", padx=4)

    # ---------------------------------------------------------------- questions
    def ask(self):
        self.clear_actions()
        self.update_score()
        step = self.round.steps[self.step_i]
        self.current_step = step
        getattr(self, "ask_" + step)()

    def qcm(self, question, options, right, on_done):
        """Buttons for a multiple-choice question; on_done(ok, chosen)."""
        tk = self.tk
        self.say(question)
        self.qcm_buttons = []
        self.qcm_right = right
        self.qcm_done = on_done
        for i, text in enumerate(options):
            b = tk.Button(self.actions, text=_plain(text), font=self.f_btn, wraplength=RIGHT_W - 20,
                          justify="left", anchor="w", relief="flat", bg="#ebf5fb",
                          command=lambda i=i: self.choose(i))
            b.pack(fill="x", pady=2)
            self.qcm_buttons.append(b)

    def choose(self, i):
        if not getattr(self, "qcm_buttons", None) or self.qcm_buttons[0].cget("state") == "disabled":
            return
        ok = i == self.qcm_right
        for k, b in enumerate(self.qcm_buttons):
            b.config(state="disabled")
            if k == self.qcm_right:
                b.config(bg=HL["good"], disabledforeground="#145a32", text="✔ " + b.cget("text"))
            elif k == i:
                b.config(bg=HL["bad"], disabledforeground="#78281f", text="✘ " + b.cget("text"))
        self.grade(ok)
        self.qcm_done(ok, i)
        self.show_next()

    def verdict_line(self, ok, answer):
        return "{ok|✔ Exact}" if ok else "{ko|✘ Réponse : %s}" % _plain(answer)

    def ask_logic(self):
        q = ("**Question 1** · En raisonnant sur le code seul (exécution séquentielle, sans préemption), "
             "la condition de la l. 29 peut-elle être vraie ?\n"
             "- hypothèse du DS : getPositionX() et getPositionY() renvoient la même valeur (objet sur y = x)")

        def done(ok, i):
            self.say(self.verdict_line(ok, "Non") + "\n"
                     "- en séquentiel, p.x et p.y reçoivent la même valeur avant toute lecture\n"
                     "- mais deux tâches = entrelacements possibles : c'est une section critique (§4.1)")
        self.qcm(q, ["Oui", "Non"], 1, done)

    def ask_verdict(self):
        rd, m = self.round, self.model
        hint = "- rappel VxWorks : petite valeur = plus prioritaire ; taskDelay(n) = attendre n ticks"
        if rd.family == "race":
            q = ("**Question** · Avec l'ordonnanceur VxWorks, le message « diff » peut-il s'afficher ?\n" + hint
                 + "\n- hypothèse du DS : getPositionX() et getPositionY() renvoient la même valeur")
            opts = [RACE_VERDICT_TEXT[k] for k in rd.verdict_opts]
        else:
            q = ("**Question** · Ce code peut-il aboutir à un interblocage (deadlock) ?\n" + hint)
            opts = [DEAD_VERDICT_TEXT[k] for k in rd.verdict_opts]
        right = rd.verdict_opts.index(rd.verdict)

        def done(ok, i):
            lines = [self.verdict_line(ok, opts[right])]
            if rd.verdict in ("famine", "bloquee"):
                lines += stuck_explanation(m, rd.an)
            elif rd.family == "race" and rd.verdict == "oui":
                lines.append("- p est partagée et sa mise à jour n'est pas atomique : section critique (§4.1)")
            elif rd.family == "race":
                if any(st[0] == "lock" for t in self.spec["tasks"] for st in t["body"]):
                    lines.append("- taskLock() : l'écrivain ne peut pas être préempté entre les deux écritures "
                                 "(§4.2)")
                else:
                    lines.append("- chaque accès à p est encadré par semTake / semGive du même sémaphore (§4.3.1)")
                lines.append("- le bon réflexe : ici il n'y a rien à corriger")
            elif rd.verdict == "oui":
                if rd.kind == "nested_b":
                    lines.append("- un sémaphore binaire n'est pas récursif : la tâche s'attend elle-même")
                elif rd.kind == "inv_safe":
                    lines.append("- SEM_INVERSION_SAFE (héritage de priorité) n'empêche pas l'interblocage "
                                 "(§8.3, fig. 8.4)")
                else:
                    lines.append("- ordres d'acquisition croisés : l'attente circulaire est possible (§4.5)")
            else:
                lines.append("- reste à dire pourquoi")
            self.say("\n".join(lines))
        self.qcm(q, opts, right, done)

    def ask_line(self):
        self.say("**Question** · Clique dans le code la ligne après laquelle une tâche perd le processeur "
                 "au mauvais moment (ou s'endort), ce qui rend p incohérente.")
        self.click_mode = "line"

    def answer_line(self, n):
        rd = self.round
        good = rd.an.break_lines
        ok = n in good
        self.click_mode = None
        self.grade(ok)
        best = sorted(good)
        self.hl = {l: "good" for l in best}
        if not ok:
            self.hl[n] = "bad"
        self.draw_code()
        tr = describe_trace(self.model, rd.an.trace(rd.an.inco_target), limit=5)
        ans = " ou ".join(f"l. {l}" for l in best)
        self.say(("{ok|✔ Exact : %s}" % ans if ok else "{ko|✘ Réponse : %s}" % ans) + "\n"
                 "**Un scénario** (le plus court) :\n" + "\n".join(tr[-5:]))
        self.show_next()

    def ask_why(self):
        opts, right = why_options(self.model, self.round.an, self.rng)

        def done(ok, i):
            self.say(self.verdict_line(ok, opts[right]) + "\n"
                     "- écriture de p.x puis de p.y = section critique non protégée (§4.1)\n"
                     "- tout changement de tâche entre les deux casse la cohérence")
        self.qcm("**Question** · Pourquoi p devient-elle incohérente ?", opts, right, done)

    def ask_reason(self):
        opts, right = self.round.reason_options()

        def done(ok, i):
            self.say(self.verdict_line(ok, REASONS[opts[right]]) + "\n- " + REASON_RULE[opts[right]])
        self.qcm("**Question** · Pourquoi n'y a-t-il pas d'interblocage ?", [REASONS[k] for k in opts], right,
                 done)

    # ---- placement of the race correction
    def ask_place(self):
        tk = self.tk
        rd = self.round
        self.place_tries = 0
        existing = [s["name"] for s in self.spec["sems"]]
        self.sem_name = existing[0] if existing else "sem"
        self.say("**Corrige** comme sur la copie du DS : place les lignes sur les lignes vides.\n"
                 f"- choisis un outil, puis clique une ligne vide du code (sémaphore : {self.sem_name})\n"
                 "- la création se place dans main ; « Effacer » vide une ligne\n"
                 "- Vérifier : le simulateur essaie tous les entrelacements")
        self.tool = tk.StringVar(value="take")
        self.create_kind = tk.StringVar(value="M")
        if existing:
            self.create_kind.set(self.spec["sems"][0]["create"] if self.spec["sems"][0]["create"] in
                                 ("M", "BF", "BE", "C0") else "M")
        row = tk.Frame(self.actions, bg=BG)
        row.pack(fill="x")
        for val, txt in (("take", "semTake"), ("give", "semGive"), ("create", "Créer"), ("erase", "Effacer")):
            tk.Radiobutton(row, text=txt, value=val, variable=self.tool, indicatoron=False, font=self.f_btn,
                           selectcolor="#f9e79f", relief="flat", bg="#eaecee", padx=6,
                           pady=2).pack(side="left", padx=2)
        row2 = tk.Frame(self.actions, bg=BG)
        row2.pack(fill="x", pady=3)
        tk.Label(row2, text="type :", bg=BG, font=self.f_btn).pack(side="left")
        tk.OptionMenu(row2, self.create_kind, "M", "BF", "BE", "C0").pack(side="left")
        self.kind_lbl = tk.Label(row2, text="", bg=BG, font=("Helvetica", 9), fg=MUTED)
        self.kind_lbl.pack(side="left", padx=4)
        self.create_kind.trace_add("write", lambda *a: self.kind_lbl.config(
            text=CREATE_LABEL[self.create_kind.get()]))
        self.kind_lbl.config(text=CREATE_LABEL[self.create_kind.get()])
        row3 = tk.Frame(self.actions, bg=BG)
        row3.pack(fill="x", pady=3)
        tk.Button(row3, text="Vérifier ✓", font=("Helvetica", 11, "bold"), bg="#58d68d", relief="flat",
                  command=self.verify_place).pack(side="left", padx=2)
        tk.Button(row3, text="Tout annuler", font=self.f_btn, relief="flat",
                  command=self.reset_place).pack(side="left", padx=2)
        self.sol_btn = tk.Button(row3, text="Voir une solution", font=self.f_btn, relief="flat",
                                 command=self.show_solution)
        self.click_mode = "place"
        self.place_orig = copy.deepcopy(self.spec)

    def reset_place(self):
        self.spec = copy.deepcopy(self.place_orig)
        self.hl = {}
        self.draw_code()

    def place_at(self, n):
        w = self.where[n - 1] if n - 1 < len(self.where) else None
        tool = self.tool.get()
        if w is None:
            self.log("{ko|✘ ligne non modifiable} : choisis une ligne vide d'une tâche ou de main")
            return
        if tool == "erase":
            if w[0] == "body":
                st = self.spec["tasks"][w[1]]["body"][w[2]]
                if st[0] in SYNC_STMTS:
                    self.spec["tasks"][w[1]]["body"][w[2]] = B
            elif w[0] in ("main", "mid"):
                area = self.spec["main_pro"] if w[0] == "main" else self.spec["mid"]
                area[w[1]] = B
            self.after_edit(n)
            return
        if tool in ("take", "give"):
            if w[0] != "body" or self.spec["tasks"][w[1]]["body"][w[2]][0] != "blank":
                self.log("{ko|✘} semTake / semGive : sur une ligne vide d'une tâche")
                return
            self.ensure_sem()
            self.spec["tasks"][w[1]]["body"][w[2]] = (tool, self.sem_name)
            self.hl[n] = "added"
            self.after_edit(n)
            return
        if tool == "create":
            if w[0] not in ("main", "mid"):
                self.log("{ko|✘} la création se place dans main()")
                return
            area = self.spec["main_pro"] if w[0] == "main" else self.spec["mid"]
            if area[w[1]][0] not in ("blank", "create"):
                return
            for a in (self.spec["main_pro"], self.spec["mid"]):
                for k, st in enumerate(a):
                    if st[0] == "create" and st[1] == self.sem_name:
                        a[k] = B
            self.ensure_sem()
            sem_by_name(self.spec, self.sem_name)["create"] = self.create_kind.get()
            area[w[1]] = ("create", self.sem_name)
            self.hl[n] = "added"
            self.after_edit(n)

    def ensure_sem(self):
        if not any(s["name"] == self.sem_name for s in self.spec["sems"]):
            _add_sem(self.spec, self.sem_name, self.create_kind.get())
        if not any(st == ("semdecl", self.sem_name) for st in self.spec["decl"]):
            if B in self.spec["decl"]:
                self.spec["decl"][self.spec["decl"].index(B)] = ("semdecl", self.sem_name)

    def after_edit(self, n):
        orig_lines, _ = render(self.place_orig)
        new_lines, _ = render(self.spec)
        self.hl = {i + 1: "added" for i in range(len(new_lines)) if new_lines[i] != orig_lines[i]}
        self.draw_code()

    def verify_place(self):
        used = any(st[0] in ("take", "give") for t in self.spec["tasks"] for st in t["body"])
        if not used and not any(st[0] in ("lock",) for t in self.spec["tasks"] for st in t["body"]):
            self.log("{ko|✘} aucune ligne placée")
            return
        ok, bullets = verify_race_fix(self.place_orig, self.spec)
        self.place_tries += 1
        if self.place_tries == 1:
            self.grade(ok)
        if ok:
            self.click_mode = None
            for w in self.actions.winfo_children():
                w.destroy()
            self.say("{ok|✔ Correction validée par le simulateur}\n"
                     "- plus aucune incohérence, aucune tâche bloquée, sur tous les entrelacements\n"
                     + ("\n".join(bullets[:2]) + "\n" if bullets else "")
                     + "- mutex dans les DEUX tâches, créé avant les taskSpawn (corrigé du DS, §4.3.1)")
            self.show_next()
        else:
            self.say("{ko|✘ Pas encore}\n" + "\n".join(bullets[:5]) + "\n- corrige puis Vérifier à nouveau")
            if self.place_tries >= 2:
                self.sol_btn.pack(side="left", padx=2)

    def show_solution(self):
        self.spec = race_reference_fix(self.place_orig)
        self.after_edit(0)
        self.click_mode = None
        for w in self.actions.winfo_children():
            w.destroy()
        self.say("**Une solution** (lignes surlignées) :\n"
                 "- semMCreate dans main, avant les taskSpawn\n"
                 "- semTake / semGive autour de l'écriture ET de la lecture de p (§4.3.1)")
        self.show_next()

    # ---- deadlock scenario (the player drives the scheduler)
    def ask_scenario(self):
        self.sc_state = self.model.initial()
        self.sc_hist = []
        self.sc_errors = 0
        self.sc_graded = False
        self.sc_log = []
        self.say("**Construis un scénario d'interblocage** : choisis qui s'exécute et quand tombe le tick.\n"
                 "- VxWorks exécute toujours la tâche prête la plus prioritaire\n"
                 "- ▶ = jusqu'au prochain semTake / semGive / taskDelay inclus")
        self.draw_scenario_controls()

    def draw_scenario_controls(self):
        tk = self.tk
        for w in self.actions.winfo_children():
            w.destroy()
        m, s = self.model, self.sc_state
        for t in range(m.n):
            op = next_sync(m, s, t)
            st = s[1][t]
            tail = " (bloquée)" if st < 0 else (" (endormie)" if st > 0 else "")
            b = tk.Button(self.actions, text=f"▶ {m.names[t]} : l. {op.line} {op.text}{tail}",
                          font=("Helvetica", 10), fg=PALETTE[m.keys[t]], anchor="w", relief="flat",
                          bg="#f4f6f7", wraplength=RIGHT_W - 20, justify="left",
                          command=lambda t=t: self.sc_move(t))
            b.pack(fill="x", pady=1)
        row = tk.Frame(self.actions, bg=BG)
        row.pack(fill="x", pady=2)
        tk.Button(row, text="⏰ Tick", font=("Helvetica", 11, "bold"), bg="#f9e79f", relief="flat",
                  command=lambda: self.sc_move("tick")).pack(side="left", padx=2)
        tk.Button(row, text="↶ Annuler", font=self.f_btn, relief="flat",
                  command=self.sc_undo).pack(side="left", padx=2)
        tk.Button(row, text="Je renonce", font=self.f_btn, relief="flat",
                  command=self.sc_give_up).pack(side="left", padx=2)
        self.draw_state()
        self.markers = {}
        for t in range(m.n):
            self.markers.setdefault(next_sync(m, s, t).line, []).append(t)
        self.draw_code()

    def sc_move(self, mv):
        m = self.model
        if mv == "tick":
            ns, txt = tick_step(m, self.sc_state)
        else:
            ns, txt = coarse_step(m, self.sc_state, mv)
        if ns is None:
            self.sc_errors += 1
            self.log("{ko|✘ impossible} : " + txt)
            return
        self.sc_hist.append((self.sc_state, list(self.sc_log)))
        self.sc_state = ns
        self.sc_log.append("- " + txt)
        cyc = m.deadlock_cycle(ns)
        self.log("\n".join(self.sc_log[-5:]))
        if cyc:
            self.sc_success(cyc)
            return
        if len(self.sc_log) > 40:
            self.sc_give_up()
            return
        self.draw_scenario_controls()

    def sc_undo(self):
        if self.sc_hist:
            self.sc_state, self.sc_log = self.sc_hist.pop()
            self.log("\n".join(self.sc_log[-5:]))
            self.draw_scenario_controls()

    def sc_success(self, cyc):
        ok = self.sc_errors == 0
        if not self.sc_graded:
            self.grade(ok)
            self.sc_graded = True
        for w in self.actions.winfo_children():
            w.destroy()
        self.draw_state()
        extra = "" if ok else f" (après {self.sc_errors} coup(s) impossible(s))"
        self.say("{ok|✔ Interblocage atteint}" + extra + "\n"
                 f"- cycle : {cycle_text(self.model, cyc)}\n"
                 "- les 4 conditions de Coffman sont réunies ; cycle dans le graphe d'allocation (§4.5.1)\n"
                 "- le graphe se dessine dans le jeu « Graphe d'allocation » (interblocage.py)")
        self.show_next()

    def sc_give_up(self):
        if not self.sc_graded:
            self.grade(False)
            self.sc_graded = True
        m = self.model
        moves = coarse_solution(m) or []
        s = m.initial()
        log = []
        for mv in moves:
            s, txt = tick_step(m, s) if mv == "tick" else coarse_step(m, s, mv)
            log.append("- " + txt)
        self.sc_state = s
        for w in self.actions.winfo_children():
            w.destroy()
        self.draw_state()
        self.journal.max_lines = 10
        self.log("\n".join(log[-9:]))
        cyc = m.deadlock_cycle(s)
        self.say("{ko|✘ Un scénario possible (journal ci-dessous)}\n"
                 + (f"- cycle : {cycle_text(m, cyc)}\n" if cyc else "")
                 + "- astuce : laisser la moins prioritaire prendre un sémaphore, puis faire tomber le tick")
        self.show_next()

    def draw_state(self):
        m, s = self.model, self.sc_state
        cv = self.state_cv
        cv.delete("all")
        h = 22 * m.n + 22 * len(m.sem_names) + 8
        cv.config(height=h)
        run = m.running(s)
        y = 12
        for t in range(m.n):
            st = s[1][t]
            if st < 0:
                status = f"bloquée sur {m.sem_names[-1 - st]}"
            elif st > 0:
                status = "endormie (taskDelay)"
            else:
                status = "EN COURS" if t == run else "prête"
            cv.create_oval(6, y - 6, 18, y + 6, fill=PALETTE[m.keys[t]], outline="")
            cv.create_text(24, y, anchor="w", font=("Helvetica", 10, "bold"), fill=PALETTE[m.keys[t]],
                           text=f"{m.names[t]} (prio {m.prio[t]})")
            cv.create_text(RIGHT_W - 6, y, anchor="e", font=("Helvetica", 10),
                           fill="#c0392b" if st < 0 else INK, text=status)
            y += 22
        for k, name in enumerate(m.sem_names):
            h_ = m.holder(s, k)
            q = s[2][k][2]
            txt = f"pris par {m.names[h_]}" if h_ is not None else "libre"
            if q:
                txt += ", attente : " + ", ".join(m.names[i] for i in q)
            cv.create_rectangle(6, y - 7, 18, y + 7, fill=PALETTE[m.sem_keys[k]], outline="")
            tid = cv.create_text(24, y, anchor="w", font=("Helvetica", 10, "bold"),
                                 fill=PALETTE[m.sem_keys[k]], text=name)
            x1 = cv.bbox(tid)[2] + 8
            cv.create_text(x1, y, anchor="w", font=("Helvetica", 9), fill=INK, text=txt,
                           width=RIGHT_W - x1 - 4)
            y += 22

    # ---- deadlock correction by swapping lines
    def ask_swap(self):
        tk = self.tk
        self.swap_orig = copy.deepcopy(self.round.spec)
        self.spec = copy.deepcopy(self.swap_orig)
        self.model = Model(self.spec)
        self.swap_sel = None
        self.swap_tries = 0
        self.markers = {}
        self.hl = {}
        self.draw_code()
        self.say("**Corrige en modifiant 2 lignes** (comme au DS), sans changer le nombre de sémaphores.\n"
                 "- clique deux lignes semTake / semGive d'une même tâche : elles s'échangent\n"
                 "- clic sur une ligne sem…Create de main : change le type du sémaphore\n"
                 "- Vérifier : le simulateur essaie tous les entrelacements")
        row = tk.Frame(self.actions, bg=BG)
        row.pack(fill="x")
        tk.Button(row, text="Vérifier ✓", font=("Helvetica", 11, "bold"), bg="#58d68d", relief="flat",
                  command=self.verify_swap).pack(side="left", padx=2)
        tk.Button(row, text="Annuler les modifs", font=self.f_btn, relief="flat",
                  command=self.ask_swap_reset).pack(side="left", padx=2)
        self.swap_sol = tk.Button(row, text="Voir une solution", font=self.f_btn, relief="flat",
                                  command=self.swap_solution)
        self.click_mode = "swap"

    def ask_swap_reset(self):
        self.spec = copy.deepcopy(self.swap_orig)
        self.swap_sel = None
        self.refresh_swap_hl()

    def refresh_swap_hl(self):
        a, _ = render(self.swap_orig)
        b, _ = render(self.spec)
        self.hl = {i + 1: "added" for i in range(len(b)) if a[i] != b[i]}
        if self.swap_sel:
            self.hl[self.swap_sel[0]] = "swap"
        self.draw_code()

    def swap_at(self, n):
        w = self.where[n - 1] if n - 1 < len(self.where) else None
        if w and w[0] in ("main",) and self.spec["main_pro"][w[1]][0] == "create":
            sem = sem_by_name(self.spec, self.spec["main_pro"][w[1]][1])
            cycle = ["M", "MP", "BF", "MI"]
            sem["create"] = cycle[(cycle.index(sem["create"]) + 1) % len(cycle)] if sem["create"] in cycle \
                else "M"
            self.refresh_swap_hl()
            return
        if not w or w[0] != "body" or self.spec["tasks"][w[1]]["body"][w[2]][0] not in ("take", "give"):
            self.log("{ko|✘} clique une ligne semTake / semGive d'une tâche")
            return
        if self.swap_sel is None:
            self.swap_sel = (n, w[1], w[2])
        else:
            n0, t0, s0 = self.swap_sel
            self.swap_sel = None
            if t0 != w[1]:
                self.log("{ko|✘} les deux lignes doivent être dans la même tâche")
            elif s0 != w[2]:
                body = self.spec["tasks"][t0]["body"]
                body[s0], body[w[2]] = body[w[2]], body[s0]
        self.refresh_swap_hl()

    def verify_swap(self):
        ok, bullets = verify_dead_fix(self.swap_orig, self.spec)
        self.swap_tries += 1
        if self.swap_tries == 1:
            self.grade(ok)
        if ok:
            self.click_mode = None
            for w in self.actions.winfo_children():
                w.destroy()
            self.say("{ok|✔ Plus d'interblocage, exclusion conservée}\n"
                     "- même ordre d'acquisition dans toutes les tâches : plus d'attente circulaire (§4.5.2)\n"
                     "- l'ordre des semGive n'a pas d'influence sur l'interblocage")
            self.model = Model(self.spec)
            self.show_next()
        else:
            self.say("{ko|✘ Pas encore}\n" + "\n".join(bullets[:4]))
            if self.swap_tries >= 2:
                self.swap_sol.pack(side="left", padx=2)

    def swap_solution(self):
        for lab, cand in dead_candidates(self.swap_orig):
            if verify_dead_fix(self.swap_orig, cand)[0]:
                self.spec = cand
                break
        else:
            for k in range(len(self.spec["sems"])):
                self.spec["sems"][k]["create"] = "M"
        self.click_mode = None
        for w in self.actions.winfo_children():
            w.destroy()
        self.refresh_swap_hl()
        self.say("**Une solution** (lignes surlignées)\n"
                 "- prendre les sémaphores dans le même ordre partout casse l'attente circulaire (§4.5.2)")
        self.show_next()

    # ---- level 6: which correction holds?
    def ask_fixqcm(self):
        rd = self.round
        opts = [g[0] for g in rd.fix_cands]
        what = "l'incohérence de p" if rd.kind == "race" else "l'interblocage"
        q = (f"**Question** · Ce code a un défaut ({what}). Laquelle de ces corrections le supprime "
             "sans en créer un autre ?\n- une seule tient")

        def done(ok, i):
            lab, s2, good, bullets = rd.fix_cands[i]
            lines = [self.verdict_line(ok, opts[rd.fix_right])]
            if not good:
                lines.append("- ton choix : " + (bullets[0][2:] if bullets else "ne corrige pas"))
            lines.append("- vérifié par le simulateur sur tous les entrelacements")
            if rd.kind == "dead":
                lines.append("- casser l'attente circulaire : même ordre de semTake partout (§4.5.2)")
            else:
                lines.append("- un mutex autour de l'écriture ET de la lecture de p (§4.3.1)")
            self.say("\n".join(lines))
            self.spec = copy.deepcopy(rd.fix_cands[rd.fix_right][1])
            a, _ = render(rd.spec)
            b, _ = render(self.spec)
            self.hl = {k + 1: "good" for k in range(min(len(a), len(b))) if a[k] != b[k]}
            self.draw_code()
        self.qcm(q, opts, rd.fix_right, done)

    # ---------------------------------------------------------------- code canvas
    def on_canvas_click(self, ev):
        n = self.line_at(ev.x, ev.y)
        if n is None:
            return
        self.click_line(n)

    def click_line(self, n):
        mode = getattr(self, "click_mode", None)
        if mode == "line":
            self.answer_line(n)
        elif mode == "place":
            self.place_at(n)
        elif mode == "swap":
            self.swap_at(n)

    def line_at(self, x, y):
        if not getattr(self, "geom", None):
            return None
        x0, y0, colw, lh, rows, total = self.geom
        col = 0 if x < x0 + colw else 1
        row = int((y - y0) // lh)
        if row < 0 or row >= rows:
            return None
        n = col * rows + row + 1
        return n if n <= total else None

    def draw_code(self):
        cv = self.canvas
        cv.delete("all")
        lines, where = render(self.spec)
        self.lines, self.where = lines, where
        cw = self.code_font.measure("0")
        lh = self.code_font.metrics("linespace") + 1
        total = len(lines)
        rows = (total + 1) // 2
        maxlen = max(len(x) for x in lines) + 3
        colw = maxlen * cw + 22
        x0, y0 = 6, 8
        self.geom = (x0, y0, colw, lh, rows, total)
        cv.config(width=2 * colw + 12, height=rows * lh + 2 * y0)
        names = {}
        for t in self.spec["tasks"]:
            for k in ("name", "func", "macro", "tid"):
                names[t[k]] = PALETTE[t["key"]]
        for s in self.spec["sems"]:
            names[s["name"]] = PALETTE[s["key"]]
        task_keys = [t["key"] for t in self.spec["tasks"]]
        for i, text in enumerate(lines):
            col, row = divmod(i, rows)
            x = x0 + col * (colw + 4)
            y = y0 + row * lh
            kind = self.hl.get(i + 1)
            if kind:
                cv.create_rectangle(x, y, x + colw - 4, y + lh, fill=HL[kind], outline="")
            for t in self.markers.get(i + 1, []):
                cv.create_text(x + 2, y + lh / 2, text="▶", anchor="w", fill=PALETTE[task_keys[t]],
                               font=("Helvetica", 8))
            cv.create_text(x + 12, y + lh / 2, anchor="w", text=f"{i + 1:02d}", fill="#aab7b8",
                           font=self.code_font)
            xx = x + 12 + 3 * cw
            for tok, color, bold in self._tokens(text, names):
                cv.create_text(xx, y + lh / 2, anchor="w", text=tok, fill=color,
                               font=self.code_bold if bold else self.code_font)
                xx += len(tok) * cw
        cv.create_line(x0 + colw, y0, x0 + colw, y0 + rows * lh, fill="#eaeded")

    @staticmethod
    def _tokens(text, names):
        """Group the line into runs of the same colour: [(text, colour, bold)]."""
        out = []
        for m in re.finditer(r"[A-Za-z_][A-Za-z0-9_]*|[^A-Za-z_]+", text):
            tok = m.group(0)
            if tok in names:
                seg = (tok, names[tok], True)
            elif tok in API_WORDS:
                seg = (tok, "#1b2631", True)
            else:
                seg = (tok, INK, False)
            if out and out[-1][1:] == seg[1:]:
                out[-1] = (out[-1][0] + tok, seg[1], seg[2])
            else:
                out.append(seg)
        return out


# ======================================================================
# Smoke test (window driven through every level)
# ======================================================================

def _grab(root, path):
    try:
        from PIL import ImageGrab
    except ImportError:
        return False
    root.update()
    root.after(80)
    root.update()
    x, y = root.winfo_rootx(), root.winfo_rooty()
    ImageGrab.grab((x, y, x + root.winfo_width(), y + root.winfo_height())).save(path)
    return True


def _play_round(app, root, shots=None, tag=""):
    """Answer every question of the current round correctly (and once wrongly)."""
    rd = app.round
    shot_done = False
    desc = (RACE_KINDS if rd.family == "race" else DEAD_KINDS).get(rd.kind, (0, "@@"))[1]
    for _ in range(12):
        step = app.current_step
        shown = app.banner.get("1.0", "end") + app.level_lbl.cget("text")
        if step != "fixqcm" and rd.kind not in ("fig1", "fig3"):
            assert desc not in shown, f"case description visible before the answer: {desc}"
        if step == "line":
            assert not app.hl and not any(f"l. {n}" in shown for n in rd.an.break_lines), "line answer shown"
        if step == "verdict":
            right = app.qcm_buttons[app.qcm_right].cget("text")
            assert right not in app.banner.get("1.0", "end"), "verdict shown in the question"
        if step in ("logic", "verdict", "why", "reason", "fixqcm"):
            if shots and not shot_done and step in ("verdict", "fixqcm"):
                _grab(root, f"{shots}/{tag}_question.png")
                shot_done = True
            app.choose(app.qcm_right)
        elif step == "line":
            app.click_line(min(rd.an.break_lines))
        elif step == "place":
            ref = race_reference_fix(app.place_orig)
            a, _ = render(app.place_orig)
            b, wh = render(ref)
            for i in range(len(b)):
                if a[i] != b[i]:
                    w = wh[i]
                    if w and w[0] == "body":
                        st = ref["tasks"][w[1]]["body"][w[2]]
                        app.tool.set(st[0])
                        app.sem_name = st[1]
                        if app.spec["tasks"][w[1]]["body"][w[2]][0] != "blank":
                            app.tool.set("erase")
                            app.click_line(i + 1)
                            app.tool.set(st[0])
                        app.click_line(i + 1)
                    elif w and w[0] == "main":
                        app.create_kind.set(ref["sems"][0]["create"])
                        app.sem_name = ref["sems"][0]["name"]
                        app.tool.set("create")
                        app.click_line(i + 1)
            # also erase stale protections of the original
            for ti, t in enumerate(app.spec["tasks"]):
                for si, st in enumerate(t["body"]):
                    if st[0] in SYNC_STMTS and ref["tasks"][ti]["body"][si] != st:
                        app.tool.set("erase")
                        app.click_line(body_line(app.spec, ti, si))
            if shots:
                _grab(root, f"{shots}/{tag}_place.png")
            app.verify_place()
            root.update()
            assert app.place_tries == 1 and app.next_btn.winfo_ismapped(), \
                "placement refused: " + app.banner.get("1.0", "end")
        elif step == "scenario":
            app.sc_move(1 - app.model.running(app.sc_state) if app.model.n == 2 else "tick")
            moves = coarse_solution(app.model)
            app.sc_state = app.model.initial()
            app.sc_log = []
            for mv in moves:
                app.sc_move(mv)
            assert app.model.deadlock_cycle(app.sc_state), "scenario did not deadlock"
            if shots:
                _grab(root, f"{shots}/{tag}_scenario.png")
        elif step == "swap":
            for lab, cand in dead_candidates(app.swap_orig):
                if verify_dead_fix(app.swap_orig, cand)[0] and "Échanger" in lab:
                    a, _ = render(app.swap_orig)
                    b, _ = render(cand)
                    diff = [i + 1 for i in range(len(a)) if a[i] != b[i]]
                    for n in diff:
                        app.click_line(n)
                    break
            else:
                app.swap_solution()
            if app.click_mode == "swap":
                app.verify_swap()
            if shots:
                _grab(root, f"{shots}/{tag}_swap.png")
        root.update()
        if not app.next_btn.winfo_ismapped():
            raise AssertionError(f"step {step} did not finish")
        last = app.step_i == len(rd.steps) - 1
        if last:
            return
        app.next_step()
        root.update()


def smoke(hold_ms=500, shots=None):
    import tempfile
    import tkinter as tk
    from pathlib import Path
    root = tk.Tk()
    errors = []
    root.report_callback_exception = lambda *a: errors.append(a)
    app = DSApp(root, cover_path=Path(tempfile.mkdtemp()) / "cov.json", seed=5)
    root.update()
    for lv in range(len(LEVELS)):
        app.start_level(lv)
        root.update()
        tag = f"lv{lv + 1}"
        _play_round(app, root, shots, tag)
        case = app.round.case_id
        assert app.cov.status.get(case) is None
        app.next_step()
        root.update()
        assert app.cov.status.get(case) in ("ok", "ko"), (case, app.cov.status)
    # wrong answer on a line question
    app.pick_case("race:fig1")
    root.update()
    app.choose(0)                       # logic: "Oui" is wrong
    app.next_step()
    app.choose(app.qcm_right)
    app.next_step()
    app.click_line(30)
    assert "Réponse" in app.banner.get("1.0", "end")
    # coverage panel: open, double-click a deadlock case
    app.toggle_cov()
    root.update()
    row = app.cov._row_ids.index("dead:guard")
    app.cov.listbox.selection_clear(0, "end")
    app.cov.listbox.selection_set(row)
    app.cov._clicked()
    root.update()
    assert app.round.case_id == "dead:guard" and app.level == 4
    _play_round(app, root)
    app.next_step()
    assert app.cov.status["dead:guard"] == "ok"
    root.update()
    if shots:
        _grab(root, f"{shots}/coverage_open.png")
    w, h = root.winfo_width(), root.winfo_height()
    print(f"ds_vxworks smoke: window {w}x{h} with the panel open, score {app.score}/{app.asked}")
    assert w <= 1280 and h <= 800, (w, h)
    assert not errors, errors[0]
    root.after(hold_ms, root.destroy)
    root.mainloop()
    return 0


def main():
    import tkinter as tk
    root = tk.Tk()
    DSApp(root)
    root.mainloop()


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    if "--smoke" in sys.argv:
        hold = next((int(a.split("=")[1]) for a in sys.argv if a.startswith("--hold=")), 500)
        shots = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--shots=")), None)
        sys.exit(smoke(hold, shots))
    main()
