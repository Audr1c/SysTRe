#!/usr/bin/env python3
"""Qui bloque qui ? Resource access protocols and blocking times (course ch. 8, §7.4).

Three modes:
  1. Chronogram with resources, step by step (no protocol, NPP, PIP, OCPP, ICPP):
     at every event the player gives, for EVERY job, its state (runs / ready /
     blocked: direct, by inheritance, by avoidance / delayed by a ceiling or NPP)
     and its current priority; with OCPP also the system ceiling.
  2. Blocking times B_i from a table of delta_{i,k}: ceilings first, then NPP,
     PIP (per task and per resource sums) and OCPP/ICPP.
  3. Response time analysis: iterates R^(l) typed one by one, with or without B_i.

Run:  python3 ressources_ordo.py             (game)
      python3 ressources_ordo.py --selftest  (logic tests, no window)
      python3 ressources_ordo.py --smoke     (drive the window then quit;
                                              --shot=PREFIX saves one capture per mode)
"""
import math
import random
import re
import sys
from fractions import Fraction

# ======================================================================
# Logic (no tkinter here)
# ======================================================================


def Q(x):
    return x if isinstance(x, Fraction) else Fraction(str(x))


def fmt(x):
    """Fraction -> course notation ('2,5', '1,25')."""
    x = Q(x)
    if x.denominator == 1:
        return str(x.numerator)
    s = f"{float(x):.4f}".rstrip("0").rstrip(".")
    return s.replace(".", ",")


def parse_num(text):
    t = (text or "").strip().replace(",", ".").replace(" ", "")
    if not t:
        return None
    try:
        return Fraction(t)
    except (ValueError, ZeroDivisionError):
        return None


PROTOS = ["aucun", "NPP", "PIP", "OCPP", "ICPP"]
PROTO_LABEL = {"aucun": "sans protocole", "NPP": "NPP (non préemptif)", "PIP": "PIP (héritage)",
               "OCPP": "OCPP (plafond original)", "ICPP": "ICPP (plafond immédiat)"}
STATE_LABEL = {"run": "s'exécute", "ready": "prêt", "direct": "bloqué direct",
               "inherit": "bloqué par héritage", "avoid": "bloqué par évitement",
               "delay": "retardé (plafond / NPP)"}
STATE_ORDER = ["run", "ready", "direct", "inherit", "avoid", "delay"]
NP = 0      # current priority of a job inside a non-preemptible (NPP) section


def prio_label(p):
    return "max" if p == NP else f"P{p}"


# ---------------- jobs and scenarios ----------------

def job(name, prio, act, body):
    """body: list of (duration, resources held during it, in acquisition order)."""
    return {"name": name, "prio": prio, "act": Q(act),
            "body": [(Q(d), tuple(rs)) for d, rs in body]}


def scenario(jobs, res, proto, **kw):
    s = {"jobs": jobs, "res": list(res), "proto": proto}
    s.update(kw)
    return s


def ceilings(scn):
    ceil = {}
    for j in scn["jobs"]:
        for _, rs in j["body"]:
            for k in rs:
                ceil[k] = min(ceil.get(k, 99), j["prio"])
    return ceil


def uses(j):
    return {k for _, rs in j["body"] for k in rs}


def body_text(j):
    """'1 hors section, 4 dans S, 1 hors section' (course wording)."""
    parts = []
    for d, rs in j["body"]:
        parts.append(f"{fmt(d)} hors section" if not rs else f"{fmt(d)} dans " + "+".join(rs))
    return ", ".join(parts)


def compile_ops(body):
    """Segments -> ops ('run', d) / ('lock', k) / ('unlock', k) / ('end',).
    Sections must be properly nested (released in reverse order of acquisition)."""
    ops, held = [], []
    for dur, rs in body:
        rs = list(rs)
        p = 0
        while p < len(held) and p < len(rs) and held[p] == rs[p]:
            p += 1
        assert set(held[p:]).isdisjoint(rs[p:]), "sections must be properly nested"
        for k in reversed(held[p:]):
            ops.append(("unlock", k))
        held = held[:p]
        for k in rs[p:]:
            ops.append(("lock", k))
            held.append(k)
        ops.append(("run", Q(dur)))
    for k in reversed(held):
        ops.append(("unlock", k))
    ops.append(("end",))
    return ops


def horizon(scn):
    """Axis length: an upper bound that does not depend on the protocol (no spoiler)."""
    tot = sum(d for j in scn["jobs"] for d, _ in j["body"])
    return int(math.ceil(max(j["act"] for j in scn["jobs"]) + tot))


def simulate(scn, proto=None):
    """Exact event-driven simulation, single processor, fixed priorities (1 = highest).

    Semantics: a free resource is granted unless the protocol refuses it (OCPP);
    a refused job waits until a release, then retries when it is scheduled again
    (queues by priority). PIP/OCPP inheritance is transitive. ICPP raises the
    holder to the ceilings of what it holds, NPP makes a section non-preemptible.
    At an instant, the job that was running performs its zero-time operations
    (semTake/semGive/end) before the activations of that instant are handled.
    """
    proto = proto or scn["proto"]
    jobs = scn["jobs"]
    n = len(jobs)
    names = [j["name"] for j in jobs]
    base = [j["prio"] for j in jobs]
    ceil = ceilings(scn)
    ops = [compile_ops(j["body"]) for j in jobs]
    pc = [0] * n
    rem = [None] * n
    status = ["inactive"] * n
    bkind, bres, bby = [None] * n, [None] * n, [None] * n
    asked = [None] * n            # pc of the lock op already requested once
    woken = [None] * n            # time of the last wake-up
    holder = {}
    held = [[] for _ in range(n)]
    segments, steps = [], []
    episodes = [[] for _ in range(n)]     # blocking episodes (t, kind, res, blocker)
    finish = [None] * n
    deadlock = None
    last = None
    t = Q(0)
    acts = sorted({j["act"] for j in jobs})

    def blocker(i):
        return holder.get(bres[i]) if bkind[i] == "direct" else bby[i]

    def prios():
        cur = base[:]
        for j in range(n):
            if proto == "ICPP":
                for k in held[j]:
                    cur[j] = min(cur[j], ceil[k])
            elif proto == "NPP" and held[j]:
                cur[j] = NP
        if proto in ("PIP", "OCPP"):
            changed = True
            while changed:
                changed = False
                for i in range(n):
                    if status[i] == "blocked":
                        b = blocker(i)
                        if b is not None and cur[i] < cur[b]:
                            cur[b] = cur[i]
                            changed = True
        return cur

    def attempt(i, k, cur):
        h = holder.get(k)
        if h is not None:
            return False, "direct", h
        if proto == "OCPP":
            others = [(ceil[r], r) for j in range(n) if j != i for r in held[j]]
            if others:
                c, r = min(others)
                if not cur[i] < c:
                    return False, "avoid", holder[r]
        return True, None, None

    def settle(log):
        while True:
            cur = prios()
            ready = [j for j in range(n) if status[j] == "ready"]
            if not ready:
                return None
            j = min(ready, key=lambda j: (cur[j], 0 if cur[j] < base[j] else 1,
                                          0 if j == last else 1, base[j]))
            op = ops[j][pc[j]]
            if op[0] == "run":
                if rem[j] is None:
                    rem[j] = op[1]
                return j
            if op[0] == "lock":
                k = op[1]
                retry = asked[j] == pc[j]
                asked[j] = pc[j]
                if not retry:
                    log.append(("ev", f"{names[j]} demande {k}"))
                ok, kind, b = attempt(j, k, cur)
                if ok:
                    holder[k] = j
                    held[j].append(k)
                    pc[j] += 1
                    log.append(("cq", f"{names[j]} obtient {k}"))
                else:
                    status[j] = "blocked"
                    bkind[j], bres[j], bby[j] = kind, k, b
                    if woken[j] == t and episodes[j]:
                        continue            # same wait, re-checked at the instant of a release
                    episodes[j].append((t, kind, k, b))
                    if kind == "direct":
                        log.append(("cq", f"{names[j]} bloqué sur {k} (détenue par {names[b]})"))
                    else:
                        sc = min(ceil[r] for jj in range(n) if jj != j for r in held[jj])
                        log.append(("cq", f"{k} libre mais refusée à {names[j]} : plafond système "
                                          f"P{sc} (évitement)"))
            elif op[0] == "unlock":
                k = op[1]
                assert held[j][-1] == k
                held[j].pop()
                del holder[k]
                pc[j] += 1
                log.append(("ev", f"{names[j]} libère {k}"))
                for i in range(n):
                    if status[i] == "blocked" and (bkind[i] == "avoid" or bres[i] == k):
                        status[i] = "ready"
                        woken[i] = t
                        bkind[i] = bres[i] = bby[i] = None
            else:
                status[j] = "done"
                finish[j] = t
                log.append(("ev", f"fin de {names[j]}"))

    def find_cycle():
        for i in range(n):
            seen, x = [], i
            while x is not None and status[x] == "blocked" and x not in seen:
                seen.append(x)
                x = blocker(x)
            if x is not None and x in seen:
                return seen[seen.index(x):]
        return None

    def snapshot(log, run):
        # a job woken by a release but not rescheduled yet still waits for its resource:
        # show it as blocked if its retry would be refused now
        saved = (status[:], bkind[:], bres[:], bby[:])
        cur = prios()
        for i in range(n):
            if (status[i] == "ready" and i != run and ops[i][pc[i]][0] == "lock"
                    and asked[i] == pc[i]):
                ok, kind, b = attempt(i, ops[i][pc[i]][1], cur)
                if not ok:
                    status[i], bkind[i], bres[i], bby[i] = "blocked", kind, ops[i][pc[i]][1], b
        cur = prios()
        st = []
        for i in range(n):
            if status[i] in ("inactive", "done"):
                st.append(status[i])
            elif status[i] == "blocked":
                st.append(bkind[i])
            elif i == run:
                st.append("run")
            elif run is not None and base[run] > base[i]:
                assert proto != "aucun"
                st.append("inherit" if proto in ("PIP", "OCPP") else "delay")
            else:
                st.append("ready")
        sysceil = min((ceil[k] for k in holder), default=None)
        blk = [blocker(i) if status[i] == "blocked" else None for i in range(n)]
        waits = [bres[i] if status[i] == "blocked" else None for i in range(n)]
        status[:], bkind[:], bres[:], bby[:] = saved
        return {"t": t, "events": [m for kind, m in log if kind == "ev"],
                "conseq": [m for kind, m in log if kind == "cq"], "state": st, "cur": cur,
                "sysceil": sysceil, "run": run, "holders": dict(holder),
                "blockers": blk, "waits": waits}

    guard = 0
    while True:
        guard += 1
        assert guard < 2000, "simulation does not terminate"
        log = []
        settle(log)                              # the running job's zero-time ops first
        for j in range(n):
            if jobs[j]["act"] == t and status[j] == "inactive":
                status[j] = "ready"
                log.append(("ev", f"activation de {names[j]}"))
        run = settle(log)
        cyc = find_cycle()
        if cyc and deadlock is None:
            deadlock = t
            log.append(("cq", "interblocage : " + " et ".join(names[i] for i in sorted(cyc)) +
                        " s'attendent mutuellement"))
        if any(kind == "ev" for kind, _ in log) or (cyc and deadlock == t):
            steps.append(snapshot(log, run))
        nxt = min((a for a in acts if a > t), default=None)
        if run is None:
            if nxt is None:
                break
            t, last = nxt, None
            continue
        tend = t + rem[run]
        if nxt is not None and nxt < tend:
            tend = nxt
        segments.append((t, tend, run, tuple(held[run]), prios()[run]))
        rem[run] -= tend - t
        if rem[run] == 0:
            rem[run] = None
            pc[run] += 1
        last, t = run, tend
    # merge consecutive identical segments (split only by an activation)
    merged = []
    for s in segments:
        if merged and merged[-1][1] == s[0] and merged[-1][2:] == s[2:]:
            merged[-1] = (merged[-1][0], s[1]) + s[2:]
        else:
            merged.append(s)
    return {"proto": proto, "steps": steps, "segments": merged, "finish": finish,
            "deadlock": deadlock, "episodes": episodes, "ceil": ceil}


def features(scn, res):
    """Properties used to check the generators."""
    states = {s for st in res["steps"] for s in st["state"]}
    n = len(scn["jobs"])
    lows = max(j["prio"] for j in scn["jobs"])
    first_lock = None
    for st in res["steps"]:
        for e in st["events"]:
            m = re.match(r"(J\d) demande", e)
            if m and first_lock is None:
                first_lock = m.group(1)
    low_name = next(j["name"] for j in scn["jobs"] if j["prio"] == lows)
    transitive = any(b is not None and st["state"][b] in ("direct", "avoid")
                     for st in res["steps"] for b in st["blockers"])
    first_act = min(scn["jobs"], key=lambda j: (j["act"], -j["prio"]))
    return {
        "inversion": bool(states & {"direct", "inherit", "avoid", "delay"}),
        "direct": "direct" in states, "inherit": "inherit" in states,
        "avoid": "avoid" in states, "delay": "delay" in states,
        "chain": any(len(e) >= 2 for e in res["episodes"]),
        "transitive": transitive,
        "deadlock": res["deadlock"] is not None,
        "low_first_lock": first_lock == low_name,
        "low_first_act": first_act["prio"] == lows,
        "idle_user": any(not uses(j) for j in scn["jobs"]),
        "elevated": any(st["cur"][i] < scn["jobs"][i]["prio"]
                        for st in res["steps"] for i in range(n)),
        "nsteps": len(res["steps"]),
    }


# ---------------- course and TD scenarios ----------------

def _fig81_jobs():
    return [job("J1", 1, 4, [(1, ()), (1, ("S",)), (1, ())]),
            job("J2", 2, 2, [(4, ())]),
            job("J3", 3, 0, [(1, ()), (4, ("S",)), (1, ())])]


def _fig84_jobs():
    return [job("J1", 1, 1, [(0.5, ()), (1, ("S2",)), (1, ("S2", "S1")), (0.5, ())]),
            job("J2", 2, 0, [(0.5, ()), (1, ("S1",)), (1, ("S1", "S2")), (0.5, ())])]


def _td1_jobs():
    return [job("J1", 1, 2, [(0.5, ()), (1, ("A",)), (0.5, ()), (1, ("B",)), (0.5, ())]),
            job("J2", 2, 1, [(0.5, ()), (2, ("B",)), (0.5, ())]),
            job("J3", 3, 0, [(0.5, ()), (2, ("A",)), (0.5, ())])]


CHRONO_CASES = [
    # id, level, jobs, resources, protocol, title, hidden question, answer
    ("fig81", 1, _fig81_jobs, ["S"], "aucun", "Fig. 8.1 — inversion non bornée",
     "Fig. 8.1 sans protocole : quand J1 finit-il ?", "J1 finit à 12 (bloqué de 5 à 10)"),
    ("td1_aucun", 1, _td1_jobs, ["A", "B"], "aucun", "TD 8 ex. 1 (b) — sans protocole",
     "TD 8 ex. 1 sans protocole : fin de J1 ?", "J1 finit à 9 (bloqué de 2,5 à 6)"),
    ("fig82", 2, _fig81_jobs, ["S"], "PIP", "Fig. 8.2 — héritage de priorité",
     "Fig. 8.2 PIP : quand J1 finit-il ?", "J1 finit à 10 (J3 → P1 à 5)"),
    ("td1_pip", 3, _td1_jobs, ["A", "B"], "PIP", "TD 8 ex. 1 (c) — PIP, blocage en chaîne",
     "TD 8 ex. 1 PIP : combien de blocages pour J1 ?", "2 blocages (J3 sur A, J2 sur B), fin à 8,5"),
    ("td1_ocpp", 4, _td1_jobs, ["A", "B"], "OCPP", "TD 8 ex. 1 (d) — OCPP",
     "TD 8 ex. 1 OCPP : que se passe-t-il à 1,5 ?", "J2 refusé sur B libre (évitement) ; J1 fin à 6,5"),
    ("fig84_ocpp", 4, _fig84_jobs, ["S1", "S2"], "OCPP", "Fig. 8.4 — OCPP, ordres opposés",
     "Fig. 8.4 OCPP : que se passe-t-il à 1,5 ?", "S2 libre refusée à J1 (plafond système P1)"),
    ("fig83", 5, _fig81_jobs, ["S"], "ICPP", "Fig. 8.3 — ICPP",
     "Fig. 8.3 ICPP : quand J1 finit-il ?", "J1 finit à 8 (J3 au plafond P1 de 1 à 5)"),
    ("fig81_npp", 5, _fig81_jobs, ["S"], "NPP", "Exemple 8.2 avec NPP",
     "Exemple 8.2 en NPP : quand J1 finit-il ?", "J1 finit à 8, comme ICPP"),
    ("td1_icpp", 5, _td1_jobs, ["A", "B"], "ICPP", "TD 8 ex. 1 (e) — ICPP",
     "TD 8 ex. 1 ICPP : J1 est-il bloqué ?", "jamais bloqué, retardé de 0,5 ; fin à 6"),
    ("fig84_pip", 6, _fig84_jobs, ["S1", "S2"], "PIP", "Fig. 8.4 — PIP, ordres opposés",
     "Fig. 8.4 PIP : que se passe-t-il à 3 ?", "interblocage à t = 3"),
    ("fig84_icpp", 6, _fig84_jobs, ["S1", "S2"], "ICPP", "Fig. 8.4 — ICPP, ordres opposés",
     "Fig. 8.4 ICPP : quand J1 démarre-t-il ?", "à 2,5, quand J2 a tout libéré"),
    ("fig84_npp", 6, _fig84_jobs, ["S1", "S2"], "NPP", "Fig. 8.4 avec NPP",
     "Fig. 8.4 en NPP : interblocage ?", "non : J2 non préemptible de 0,5 à 2,5"),
]


def chrono_case(cid):
    c = next(c for c in CHRONO_CASES if c[0] == cid)
    return scenario(c[2](), c[3], c[4], id="chrono:" + cid, title=c[5], level=c[1])


# ---------------- random chronograms ----------------

LEVELS = {
    1: ("1 Sans protocole", "Niveau 1 · sans protocole : l'inversion de priorité n'est pas bornée (§8.2)"),
    2: ("2 PIP", "Niveau 2 · PIP : le bloqueur hérite de la priorité du job bloqué (§8.3)"),
    3: ("3 Chaîne", "Niveau 3 · PIP : blocage en chaîne, transitif, et blocage par héritage (§8.3)"),
    4: ("4 OCPP", "Niveau 4 · OCPP : une ressource LIBRE peut être refusée, blocage par évitement (§8.4.1)"),
    5: ("5 ICPP / NPP", "Niveau 5 · ICPP et NPP : le retard a lieu avant le démarrage (§8.4.2)"),
    6: ("6 Interblocage", "Niveau 6 · deux ressources, ordres variés : interblocage selon le protocole (§8.4.3)"),
    7: ("7 Calcul B_i", "Niveau 7 · plafonds Π(S_k), puis B_i pour NPP, PIP, OCPP/ICPP (§8.5)"),
    8: ("8 Temps de réponse", "Niveau 8 · R_i = C_i + B_i + Σ⌈R_i/T_j⌉C_j, itérations jusqu'à "
                              "stabilisation ou dépassement (§7.4, §8.5)"),
}
OUT_D = [0.5, 0.5, 1, 1, 1.5]
SEC_D = [0.5, 1, 1, 1.5, 2, 2, 2.5, 3]


def _sections(rng, use, nested):
    """Segments for a job using the resources `use` (list, acquisition order)."""
    segs = []
    if nested and len(use) >= 2:
        segs.append((rng.choice(SEC_D), (use[0],)))
        segs.append((rng.choice([0.5, 1, 1, 1.5]), (use[0], use[1])))
        if rng.random() < 0.3:
            segs.append((rng.choice([0.5, 1]), (use[0],)))
        segs.append((rng.choice(OUT_D), ()))
    else:
        for k in use:
            segs.append((rng.choice(SEC_D), (k,)))
            segs.append((rng.choice(OUT_D), ()))
    return segs


def _draw_nested_chain(rng):
    """Level 3 layout where transitive blocking CAN occur (timing decides): a low job holds
    X, a middle job takes Y then X nested, the top job wants Y. Names, an extra job without
    resource and all durations / activations are random."""
    X, Y = rng.sample(["A", "B"], 2)
    o = lambda: rng.choice([0.5, 1, 1.5])
    low = [(o(), ()), (rng.choice([2, 2.5, 3, 3.5, 4]), (X,)), (o(), ())]
    mid = [(o(), ()), (rng.choice([0.5, 1, 1.5]), (Y,)), (rng.choice([1, 1.5, 2]), (Y, X)), (o(), ())]
    top = [(o(), ())] + ([(rng.choice([1, 1.5, 2]), (Y,))] if rng.random() < 0.8 else
                         [(1, (X,)), (o(), ()), (1, (Y,))]) + [(o(), ())]
    a_low = 0
    a_mid = low[0][0] + rng.choice([0, 0.5, 1])
    a_top = a_mid + mid[0][0] + rng.choice([0.5, 1, 1.5])
    bodies = [(top, a_top), (mid, a_mid), (low, a_low)]
    if rng.random() < 0.4:
        pos = rng.choice([1, 2])
        bodies.insert(pos, ([(rng.choice([1, 2, 3]), ())], rng.choice([0.5, 1, 2, 3])))
    jobs = [job(f"J{i + 1}", i + 1, a, b) for i, (b, a) in enumerate(bodies)]
    return scenario(jobs, ["A", "B"], "PIP")


def _draw_chrono(rng, level):
    if level == 3 and rng.random() < 0.35:
        return _draw_nested_chain(rng)
    if level == 1:
        proto = "aucun"
    elif level in (2, 3):
        proto = "PIP"
    elif level == 4:
        proto = "OCPP"
    elif level == 5:
        proto = rng.choice(["ICPP", "ICPP", "NPP"])
    else:
        proto = rng.choice(["PIP", "PIP", "aucun", "OCPP", "ICPP", "NPP"])
    if level in (1, 2):
        res, n = ["S"], rng.choice([2, 3, 3, 3, 4])
    elif level == 3:
        res, n = ["A", "B"], rng.choice([3, 3, 4])
    elif level in (4, 5):
        res = rng.choice([["S"], ["S1", "S2"], ["S1", "S2"]])
        n = rng.choice([3, 3, 4])
    else:
        res, n = ["S1", "S2"], rng.choice([2, 3, 3])
    usage = [[] for _ in range(n)]
    nested = [False] * n
    if len(res) == 1:
        for i in range(n):
            if rng.random() < 0.65:
                usage[i] = ["S"]
    elif level == 6:
        a, b = rng.sample(range(n), 2)
        usage[a] = rng.sample(res, 2)
        usage[b] = list(usage[a]) if rng.random() < 0.35 else list(reversed(usage[a]))
        nested[a] = nested[b] = True
        for i in range(n):
            if i not in (a, b) and rng.random() < 0.5:
                usage[i] = [rng.choice(res)]
    else:
        for i in range(n):
            r = rng.random()
            if level == 3 and i == 0 and r < 0.7:
                usage[i] = rng.sample(res, 2)          # the top job needs both: chains possible
                nested[i] = rng.random() < 0.3
            elif r < 0.2:
                usage[i] = []
            elif r < 0.6:
                usage[i] = [rng.choice(res)]
            else:
                usage[i] = rng.sample(res, 2)
                nested[i] = rng.random() < (0.6 if level == 3 else 0.3)
    jobs = []
    for i in range(n):
        if usage[i]:
            body = [(rng.choice([0.5, 1, 1, 1.5, 2]), ())] + _sections(rng, usage[i], nested[i])
        else:
            body = [(rng.choice([1, 1.5, 2, 2.5, 3, 4]), ())]
        act = rng.choice([0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4, 5])
        jobs.append(job(f"J{i + 1}", i + 1, act, body))
    m = min(j["act"] for j in jobs)
    for j in jobs:
        j["act"] -= m
    return scenario(jobs, res, proto)


def _acceptable(scn, res):
    return (len(res["steps"]) <= 15 and horizon(scn) <= 22
            and len({k for j in scn["jobs"] for k in uses(j)}) == len(scn["res"]))


def _target(level, rng):
    """What the draw must show (decided ONCE per draw, so the rates are controlled)."""
    if rng.random() < 0.12:
        return None                                   # free draw: maybe no inversion at all
    if level == 2:
        return rng.choice(["direct", "inherit", "inherit"])
    if level == 3:
        return rng.choice(["chain", "transitive", "inherit"])
    if level == 6:
        return rng.choice(["dl_yes", "dl_no"])
    return {1: "direct", 4: "avoid", 5: "delay"}[level]


def _wanted(level, f, scn, target):
    if target is None:
        return True
    if level == 6:
        if sum(1 for j in scn["jobs"] if len(uses(j)) == 2) < 2:
            return False
        # deadlock is possible, not systematic: half of the draws would deadlock under PIP
        dl = simulate(scn, "PIP")["deadlock"] is not None
        return dl == (target == "dl_yes")
    return bool(f.get(target))


def gen_chrono(rng, level, need=None):
    """Random scenario of a level; `need` = a feature that must be present."""
    target = _target(level, rng) if need is None else need
    fallback = None
    for _ in range(4000):
        scn = _draw_chrono(rng, level)
        res = simulate(scn)
        if not _acceptable(scn, res):
            continue
        f = features(scn, res)
        if level < 6 and f["deadlock"]:
            continue                                  # deadlocks are the novelty of level 6
        fallback = scn
        if need is not None:
            if f.get(need):
                break
            continue
        if _wanted(level, f, scn, target):
            break
    else:
        scn = fallback if fallback is not None else gen_chrono(rng, level)
    scn["id"] = f"niveau{level}"
    scn["level"] = level
    scn["title"] = "Tirage aléatoire"
    return scn


# ---------------- step answers and explanations ----------------

def step_answer(scn, res, k):
    """Expected answer at step k: {job index: (state, current priority)}, system ceiling."""
    st = res["steps"][k]
    ans = {i: (st["state"][i], st["cur"][i]) for i in range(len(scn["jobs"]))
           if st["state"][i] not in ("inactive", "done")}
    return ans, st["sysceil"]


def grade_step(scn, res, k, given, given_ceil):
    """given: {i: (state, prio)}. Returns (all ok, per-field details)."""
    ans, ceil = step_answer(scn, res, k)
    details = {}
    for i, (s, p) in ans.items():
        gs, gp = given.get(i, (None, None))
        details[i] = (gs == s, gp == p)
    ceil_ok = True
    if res["proto"] == "OCPP":
        ceil_ok = given_ceil == ("none" if ceil is None else ceil)
    ok = all(a and b for a, b in details.values()) and ceil_ok
    return ok, details, ceil_ok


def concepts_of_step(scn, res, k):
    """Coverage concepts exercised by step k (concept id -> True)."""
    st = res["steps"][k]
    out = set()
    for i, s in enumerate(st["state"]):
        if s in ("direct", "inherit", "avoid", "delay"):
            out.add("c_" + s)
        if s not in ("inactive", "done") and st["cur"][i] != scn["jobs"][i]["prio"]:
            out.add("c_prio_" + ("ceil" if res["proto"] in ("ICPP", "NPP") else "inh"))
    if res["proto"] == "OCPP" and st["sysceil"] is not None:
        out.add("c_sysceil")
    if res["deadlock"] is not None and st["t"] == res["deadlock"]:
        out.add("c_deadlock")
    return out


def rule_bullets(scn, res, k, wrong_jobs, ceil_wrong, wrong_prio=None):
    """1-3 rule bullets (course sections) for the wrong fields, or the step's main rule."""
    st = res["steps"][k]
    proto = res["proto"]
    names = [j["name"] for j in scn["jobs"]]
    out = []

    def add(b):
        if b not in out:
            out.append(b)

    focus = wrong_jobs or [i for i, s in enumerate(st["state"])
                           if s in ("direct", "inherit", "avoid", "delay")]
    for i in focus:
        s = st["state"][i]
        b = st["blockers"][i]
        if s == "direct":
            add(f"§8.2 : {names[i]} attend {st['waits'][i]}, détenue par {names[b]} → **bloqué direct**")
        elif s == "avoid":
            add(f"§8.4.1 : ressource libre, mais P{scn['jobs'][i]['prio']} pas **strictement** > "
                f"plafond système P{st['sysceil']} → **évitement**")
        elif s == "inherit":
            r = st["run"]
            add(f"§8.3 : {names[r]} (P{scn['jobs'][r]['prio']}) a hérité de P{st['cur'][r]} → "
                f"{names[i]} subit un **blocage par héritage**")
        elif s == "delay":
            r = st["run"]
            if proto == "NPP":
                add(f"NPP (§8.5) : {names[r]} est en section **non préemptible** → {names[i]} retardé")
            else:
                add(f"§8.4.2 : {names[r]} tourne au plafond {prio_label(st['cur'][r])} ≥ "
                    f"P{scn['jobs'][i]['prio']} → {names[i]} retardé **avant** de démarrer")
        elif s == "run":
            add("le job qui s'exécute est le prêt de plus haute priorité **courante**")
        elif s == "ready":
            add(f"{names[i]} est simplement préempté par un job **plus prioritaire** (pas un blocage)")
        if wrong_prio is None:
            wrong_prio = wrong_jobs
        if i in wrong_prio and st["cur"][i] != scn["jobs"][i]["prio"]:
            add({"PIP": "§8.3 : priorité courante = max(initiale, priorités des jobs qu'il bloque), "
                        "**transitif**",
                 "OCPP": "§8.4.1 règle 3 : le détenteur de la ressource de plus haut plafond "
                         "**hérite** du bloqué",
                 "ICPP": "§8.4.2 : priorité courante = max(initiale, **plafonds** des ressources détenues)",
                 "NPP": "NPP : section critique **non préemptible** (priorité max)"}[proto])
        elif i in wrong_prio:
            add("sans blocage subi, la priorité courante reste la priorité **initiale**")
    if ceil_wrong:
        add("§8.4.1 : plafond système = plus haut plafond des ressources **détenues** (« aucun » si rien)")
    if res["deadlock"] is not None and st["t"] == res["deadlock"]:
        add("§8.4.3 : PIP (et sans protocole) n'empêche pas l'**interblocage**")
    if not out:
        rules = {"aucun": "§8.2 : sans protocole, le détenteur garde sa priorité initiale",
                 "PIP": "§8.3 : une ressource libre est toujours accordée (PIP glouton)",
                 "OCPP": "§8.4.1 : accordée seulement si priorité > plafond système",
                 "ICPP": "§8.4.2 : on monte au plafond dès la prise de la ressource",
                 "NPP": "NPP : pas de préemption pendant une section critique"}
        add(rules[proto])
    return out[:3]


def question_markup(scn, res, k):
    """Banner shown BEFORE the answer: the event only, never the resulting state."""
    st = res["steps"][k]
    ev = " ; ".join(st["events"]) or "rien"
    q = "Pour **chaque** job actif : état et priorité courante"
    if res["proto"] == "OCPP":
        q += ", puis le **plafond système**"
    return f"**t = {fmt(st['t'])}** : {ev}\n- {q}."


# ---------------- blocking times B_i (§8.5) ----------------

def b_ceilings(tab):
    """tab: {"tasks": [names in priority order], "res": [...], "delta": [[Q or None]]}."""
    out = []
    for k in range(len(tab["res"])):
        users = [i for i in range(len(tab["tasks"])) if tab["delta"][i][k] is not None]
        out.append(min(users) + 1 if users else None)
    return out


def b_detail(tab):
    """All B_i, with per-task / per-resource PIP sums and the candidate sets."""
    n, m = len(tab["tasks"]), len(tab["res"])
    d = tab["delta"]
    ceil = b_ceilings(tab)
    out = []
    for i in range(n):
        lower = range(i + 1, n)
        P = i + 1
        rel = [k for k in range(m) if ceil[k] is not None and ceil[k] <= P]
        npp = max((d[j][k] for j in lower for k in range(m) if d[j][k] is not None), default=Q(0))
        cand = [(j, k, d[j][k]) for j in lower for k in rel if d[j][k] is not None]
        ocpp = max((x for _, _, x in cand), default=Q(0))
        per_task = sum((max((d[j][k] for k in rel if d[j][k] is not None), default=Q(0))
                        for j in lower), Q(0))
        per_res = sum((max((d[j][k] for j in lower if d[j][k] is not None), default=Q(0))
                       for k in rel), Q(0))
        out.append({"npp": npp, "ocpp": ocpp, "pip_task": per_task, "pip_res": per_res,
                    "pip": min(per_task, per_res), "rel": rel, "cand": cand})
    return out


def b_features(tab):
    det = b_detail(tab)
    n = len(tab["tasks"])
    d = tab["delta"]
    unused = any(d[i][k] is None for i in range(n) for (_, k, _) in det[i]["cand"]
                 if det[i]["cand"])
    return {
        "unused": unused,                                   # blocked via a resource it does not use
        "npp_ne_ocpp": any(x["npp"] != x["ocpp"] for x in det),
        "pip_res_lt": any(x["pip_res"] < x["pip_task"] for x in det),
        "pip_task_lt": any(x["pip_task"] < x["pip_res"] for x in det),
        "pip_ne_ocpp": any(x["pip"] != x["ocpp"] for x in det),
        "last_zero": all(det[-1][key] == 0 for key in ("npp", "ocpp", "pip")),
        "argmax_change": any(_argmax(tab, i, "npp") != _argmax(tab, i, "ocpp") for i in range(n - 1)),
    }


def _argmax(tab, i, kind):
    det = b_detail(tab)[i]
    d = tab["delta"]
    if kind == "npp":
        cands = [(d[j][k], j) for j in range(i + 1, len(tab["tasks"])) for k in range(len(tab["res"]))
                 if d[j][k] is not None]
    else:
        cands = [(x, j) for j, _, x in det["cand"]]
    if not cands:
        return None
    best = max(x for x, _ in cands)
    return frozenset(j for x, j in cands if x == best)


def b_table(name, tasks, res, rows, **kw):
    t = {"id": name, "tasks": tasks, "res": res,
         "delta": [[None if x is None else Q(x) for x in r] for r in rows]}
    t.update(kw)
    return t


B_CASES = [
    ("cours85", "Exemple §8.5 — τ1(10,2)…τ4(60,8)", "Exemple §8.5 : B_i selon le protocole ?",
     "OCPP 2,3,3,0 · NPP 3,3,3,0 · PIP 4,5,3,0",
     lambda: b_table("bi:cours85", ["τ1", "τ2", "τ3", "τ4"], ["R1", "R2", "R3"],
                     [[1, None, 0.5], [None, 1, None], [2, None, None], [None, 3, 2]],
                     periods=[(10, 2), (15, 3), (30, 5), (60, 8)])),
    ("td8ex2", "TD 8 ex. 2 — le protocole qui fait la différence", "TD 8 ex. 2 : B_i selon le protocole ?",
     "NPP 4,4,4,0 · PIP 3,6,4,0 · OCPP 2,4,4,0",
     lambda: b_table("bi:td8ex2", ["τ1", "τ2", "τ3", "τ4"], ["A", "B", "C"],
                     [[0.5, None, 0.5], [None, 1, 1], [1, None, 2], [None, 4, None]],
                     periods=[(8, 2), (12, 3), (24, 4), (48, 6)])),
]

B_VALUES = [0.5, 1, 1, 1.5, 2, 2, 2.5, 3, 4]


def _draw_btab(rng):
    n = rng.choice([4, 4, 5])
    m = rng.choice([3, 3, 4]) if n == 5 else 3
    res = [f"S{k + 1}" for k in range(m)]
    rows = []
    for i in range(n):
        cnt = rng.choice([1, 1, 2, 2]) if i < n - 1 else rng.choice([1, 2])
        ks = rng.sample(range(m), cnt)
        rows.append([rng.choice(B_VALUES) if k in ks else None for k in range(m)])
    return b_table("niveau7", [f"τ{i + 1}" for i in range(n)], res, rows)


def gen_btab(rng, need=None):
    for _ in range(3000):
        tab = _draw_btab(rng)
        if any(all(tab["delta"][i][k] is None for i in range(len(tab["tasks"])))
               for k in range(len(tab["res"]))):
            continue
        f = b_features(tab)
        if need is not None:
            if f.get(need):
                break
            continue
        if rng.random() < 0.12 or sum([f["unused"], f["npp_ne_ocpp"], f["pip_res_lt"],
                                       f["pip_ne_ocpp"]]) >= 2:
            break
    tab["title"] = "Tirage aléatoire — calcul des B_i"
    return tab


B_STEPS = ["ceil", "npp", "pip", "ocpp"]
B_STEP_LABEL = {"ceil": "Étape 1/4 · plafonds **Π(S_k)** = plus haute priorité des utilisateurs",
                "npp": "Étape 2/4 · **NPP** : B_i = max{δ_j,k | P_j < P_i}",
                "pip": "Étape 3/4 · **PIP** : Σ par tâche moins prioritaire et Σ par ressource "
                       "(plafond ≥ P_i) ; B_i = min",
                "ocpp": "Étape 4/4 · **OCPP / ICPP** : B_i = max{δ_j,k | P_j < P_i, Π(S_k) ≥ P_i}"}


def b_expected(tab, step):
    det = b_detail(tab)
    if step == "ceil":
        return b_ceilings(tab)
    if step == "npp":
        return [x["npp"] for x in det]
    if step == "pip":
        return [(x["pip_task"], x["pip_res"]) for x in det]
    return [x["ocpp"] for x in det]


def b_explain(tab, step, wrong):
    """Bullets for the wrong tasks/resources (max 3)."""
    det = b_detail(tab)
    T, R = tab["tasks"], tab["res"]
    d = tab["delta"]
    out = []
    if step == "ceil":
        for k in wrong[:3]:
            users = [T[i] for i in range(len(T)) if d[i][k] is not None]
            out.append(f"Π({R[k]}) : utilisée par {', '.join(users)} → P{b_ceilings(tab)[k]}")
        return out
    for i in wrong[:3]:
        x = det[i]
        if i == len(T) - 1:
            out.append(f"{T[i]} : aucune tâche moins prioritaire → **B = 0**")
            continue
        if step == "npp":
            out.append(f"{T[i]} : toute section d'une tâche moins prioritaire, quelle que soit la "
                       f"ressource → {fmt(x['npp'])}")
        else:
            rel = ", ".join(R[k] for k in x["rel"]) or "aucune"
            cands = ", ".join(f"{T[j]} ({R[k]} : {fmt(v)})" for j, k, v in x["cand"]) or "aucun"
            if step == "ocpp":
                out.append(f"{T[i]} : plafond ≥ P{i + 1} : {rel} ; candidats {cands} → **{fmt(x['ocpp'])}**")
            else:
                out.append(f"{T[i]} : par tâche {fmt(x['pip_task'])}, par ressource {fmt(x['pip_res'])}"
                           f" → B = min = **{fmt(x['pip'])}** (candidats {cands})")
    return out


# ---------------- response time analysis (§7.4, eq. 7.1) ----------------

def rta_iterates(tasks, i):
    """tasks in priority order: dicts T, C, D, B. Returns (iterates, verdict 'ok'|'fail')."""
    t = tasks[i]
    C, B, D = Q(t["C"]), Q(t.get("B", 0)), Q(t["D"])
    seq = [C + B]
    while True:
        if seq[-1] > D:
            return seq, "fail"
        nxt = C + B + sum((math.ceil(seq[-1] / Q(h["T"])) * Q(h["C"]) for h in tasks[:i]), Q(0))
        seq.append(nxt)
        if nxt == seq[-2]:
            return seq, "ok"


def rta_step_text(tasks, i, r):
    """'1,25 + ⌈3,75/3⌉·1 + ⌈3,75/5⌉·1,5 = 4,75' for iterate after r."""
    t = tasks[i]
    C, B = Q(t["C"]), Q(t.get("B", 0))
    parts = [fmt(C)] + ([fmt(B)] if B else [])
    parts += [f"⌈{fmt(r)}/{fmt(h['T'])}⌉·{fmt(h['C'])}" for h in tasks[:i]]
    val = C + B + sum((math.ceil(r / Q(h["T"])) * Q(h["C"]) for h in tasks[:i]), Q(0))
    return " + ".join(parts) + f" = {fmt(val)}"


def rt(name, T, C, D=None, B=0):
    return {"name": name, "T": Q(T), "C": Q(C), "D": Q(D if D is not None else T), "B": Q(B)}


def _cours85(B):
    return [rt("τ1", 10, 2, B=B[0]), rt("τ2", 15, 3, B=B[1]), rt("τ3", 30, 5, B=B[2]),
            rt("τ4", 60, 8, B=B[3])]


def _td82(B):
    return [rt("τ1", 8, 2, B=B[0]), rt("τ2", 12, 3, B=B[1]), rt("τ3", 24, 4, B=B[2]),
            rt("τ4", 48, 6, B=B[3])]


_C74 = [rt("τ1", 3, 1), rt("τ2", 5, 1.5), rt("τ3", 7, 1.25), rt("τ4", 9, 0.5)]
RTA_CASES = [
    ("cours74", "Exemple §7.4 — RM, 4 tâches", "§7.4 τ1(3;1)…τ4(9;0,5) : R4 ?", "R = 1 ; 2,5 ; 4,75 ; 9",
     "RM", lambda: [dict(t) for t in _C74]),
    ("cours74_t5", "Exemple §7.4 — ajout de τ5(10;1)", "§7.4 + τ5(10;1) : ordonnançable ?",
     "R5 : 1 → 5,25 → 7,75 → 10 → 11,5 > 10, non", "RM",
     lambda: [dict(t) for t in _C74] + [rt("τ5", 10, 1)]),
    ("cours85_ocpp", "Exemple §8.5 — OCPP / ICPP", "§8.5 OCPP/ICPP : R_i ?", "R = 4 ; 8 ; 15 ; 25",
     "RM + OCPP/ICPP", lambda: _cours85([2, 3, 3, 0])),
    ("cours85_pip", "Exemple §8.5 — PIP", "§8.5 PIP : R1 et R2 ?", "R1 = 6, R2 = 10",
     "RM + PIP", lambda: _cours85([4, 5, 3, 0])),
    ("cours85_npp", "Exemple §8.5 — NPP", "§8.5 NPP : R1 ?", "R1 = 5", "RM + NPP",
     lambda: _cours85([3, 3, 3, 0])),
    ("td82_npp", "TD 8 ex. 2 (c) — NPP", "TD 8 ex. 2 NPP : ordonnançable ?", "oui : 6 ; 11 ; 20 ; 22",
     "RM + NPP", lambda: _td82([4, 4, 4, 0])),
    ("td82_pip", "TD 8 ex. 2 (c) — PIP", "TD 8 ex. 2 PIP : ordonnançable ?", "non : R2 = 13 > 12",
     "RM + PIP", lambda: _td82([3, 6, 4, 0])),
    ("td82_ocpp", "TD 8 ex. 2 (c) — OCPP / ICPP", "TD 8 ex. 2 OCPP/ICPP : ordonnançable ?",
     "oui : 4 ; 11 ; 20 ; 22", "RM + OCPP/ICPP", lambda: _td82([2, 4, 4, 0])),
    ("td7_rm", "TD 7 ex. 1 (b) — RM", "TD 7 ex. 1 RM : R de τ1 ?", "2,5 → 4,5 → 6,5 > 6 : échec",
     "RM", lambda: [rt("τ2", 4, 2), rt("τ1", 6, 2.5), rt("τ3", 12, 0.5)]),
    ("td7_dm", "TD 7 ex. 2 (c) — DM, échéances contraintes", "TD 7 ex. 2 DM : R3 ?",
     "R3 = 22 ≤ 22, sans marge", "DM",
     lambda: [rt("τ2", 12, 4, 5), rt("τ1", 8, 2, 8), rt("τ3", 24, 8, 22)]),
]


def gen_rta(rng, need=None):
    for _ in range(3000):
        n = rng.choice([3, 4, 4, 5])
        periods = sorted(rng.sample(range(3, 31), n))
        u_target = rng.uniform(0.55, 1.02)
        w = [rng.uniform(0.5, 1.5) for _ in range(n)]
        tasks = []
        for i, T in enumerate(periods):
            c = max(Q("0.5"), Q(round(u_target * w[i] / sum(w) * T * 2)) / 2)
            if rng.random() < 0.15:
                c = max(Q("0.25"), Q(round(float(c) * 4)) / 4 - Q("0.25"))
            tasks.append(rt(f"τ{i + 1}", T, c))
        dm = rng.random() < 0.2
        if dm:
            for t in tasks:
                if rng.random() < 0.6:
                    t["D"] = max(t["C"] + 1, Q(rng.randint(int(t["C"]) + 1, int(t["T"]))))
            tasks.sort(key=lambda t: (t["D"], t["T"]))
        if rng.random() < 0.6:
            for t in tasks[:-1]:
                t["B"] = Q(rng.choice([0, 0.5, 1, 1, 1.5, 2, 3]))
        if any(t["C"] + t["B"] > t["D"] for t in tasks[:2]):
            continue
        seqs = [rta_iterates(tasks, i) for i in range(n)]
        total = sum(len(s) for s, _ in seqs)
        if total > 26 or max(len(s) for s, _ in seqs) < 3:
            continue
        f = rta_features(tasks)
        if need is None or f.get(need):
            break
    return {"id": "niveau8", "title": "Tirage aléatoire — analyse des temps de réponse",
            "policy": "DM" if dm else "RM", "tasks": tasks}


def rta_features(tasks):
    seqs = [rta_iterates(tasks, i) for i in range(len(tasks))]
    Ts = [int(t["T"]) for t in tasks]
    harmonic = all(max(a, b) % min(a, b) == 0 for a in Ts for b in Ts)
    return {"fail": any(v == "fail" for _, v in seqs), "ok": all(v == "ok" for _, v in seqs),
            "with_b": any(t["B"] for t in tasks), "harmonic": harmonic,
            "long": max(len(s) for s, _ in seqs) >= 5}


# ---------------- coverage items ----------------

CONCEPTS = [
    ("c_direct", 2, "direct", "État « bloqué direct » (ressource détenue)"),
    ("c_inherit", 3, "inherit", "État « bloqué par héritage » (PIP / OCPP)"),
    ("c_avoid", 4, "avoid", "État « bloqué par évitement » (OCPP)"),
    ("c_delay", 5, "delay", "État « retardé » par un plafond ou NPP"),
    ("c_prio_inh", 3, "elevated", "Priorité courante héritée"),
    ("c_prio_ceil", 5, "elevated", "Priorité courante au plafond / NPP"),
    ("c_sysceil", 4, "avoid", "Plafond système (OCPP)"),
    ("c_deadlock", 6, "deadlock", "Interblocage : qui attend qui ?"),
    ("c_chain", 3, "chain", "Blocage en chaîne (PIP)"),
]
B_CONCEPTS = [("b_unused", "unused", "B_i : bloqué via une ressource non utilisée"),
              ("b_pipres", "pip_res_lt", "B_i PIP : le min est la Σ par ressource"),
              ("b_argmax", "argmax_change", "B_i : bloqueur max différent NPP / OCPP")]
RTA_CONCEPTS = [("r_fail", "fail", "R_i : dépassement de D_i (échec)"),
                ("r_long", "long", "R_i : 5 itérations ou plus")]


def coverage_items():
    items = []
    for c in CHRONO_CASES:
        items.append({"id": "chrono:" + c[0], "group": "Chronogrammes du cours et du TD 8",
                      "hidden": c[6], "full": f"{c[6]} → {c[7]}"})
    for cid, title, hidden, full, _ in B_CASES:
        items.append({"id": "bi:" + cid, "group": "Calcul des B_i (§8.5)",
                      "hidden": hidden, "full": f"{hidden} → {full}"})
    for c in RTA_CASES:
        items.append({"id": "rta:" + c[0], "group": "Temps de réponse (§7.4, §8.5)",
                      "hidden": c[2], "full": f"{c[2]} → {c[3]}"})
    for lv in range(1, 9):
        items.append({"id": f"niveau{lv}", "group": "Tirages aléatoires (sans faute)",
                      "hidden": LEVELS[lv][0], "full": LEVELS[lv][0]})
    for cid, _, _, label in CONCEPTS:
        items.append({"id": cid, "group": "Notions (chronogramme)", "hidden": label, "full": label})
    for cid, _, label in B_CONCEPTS + RTA_CONCEPTS:
        items.append({"id": cid, "group": "Notions (calculs)", "hidden": label, "full": label})
    return items


def make_item(item_id, rng):
    """Coverage id -> playable item {"mode", "data", "cov"} (fresh draw for random kinds)."""
    if item_id.startswith("chrono:"):
        return {"mode": "chrono", "data": chrono_case(item_id[7:]), "cov": item_id}
    if item_id.startswith("bi:"):
        c = next(c for c in B_CASES if "bi:" + c[0] == item_id)
        tab = c[4]()
        tab["title"] = c[1]
        return {"mode": "bi", "data": tab, "cov": item_id}
    if item_id.startswith("rta:"):
        c = next(c for c in RTA_CASES if "rta:" + c[0] == item_id)
        return {"mode": "rta", "data": {"id": item_id, "title": c[1], "policy": c[4], "tasks": c[5]()},
                "cov": item_id}
    if item_id.startswith("niveau"):
        lv = int(item_id[6:])
        return random_item(lv, rng)
    for cid, lv, need, _ in CONCEPTS:
        if cid == item_id:
            it = {"mode": "chrono", "data": gen_chrono(rng, lv, need=need), "cov": f"niveau{lv}"}
            return it
    for cid, need, _ in B_CONCEPTS:
        if cid == item_id:
            return {"mode": "bi", "data": gen_btab(rng, need=need), "cov": "niveau7"}
    for cid, need, _ in RTA_CONCEPTS:
        if cid == item_id:
            return {"mode": "rta", "data": gen_rta(rng, need=need), "cov": "niveau8"}
    raise KeyError(item_id)


def random_item(level, rng):
    if level <= 6:
        return {"mode": "chrono", "data": gen_chrono(rng, level), "cov": f"niveau{level}"}
    if level == 7:
        return {"mode": "bi", "data": gen_btab(rng), "cov": "niveau7"}
    return {"mode": "rta", "data": gen_rta(rng), "cov": "niveau8"}


def item_level(item_id):
    if item_id.startswith("chrono:"):
        return next(c[1] for c in CHRONO_CASES if "chrono:" + c[0] == item_id)
    if item_id.startswith("bi:"):
        return 7
    if item_id.startswith("rta:"):
        return 8
    return int(item_id[6:]) if item_id.startswith("niveau") else None


# ======================================================================
# Self-test (logic only)
# ======================================================================

def _ends(res):
    return [None if x is None else fmt(x) for x in res["finish"]]


def _state_at(res, t):
    return next(st for st in res["steps"] if st["t"] == Q(t))


def selftest():
    import time
    t0 = time.time()
    # ---- course figures 8.1-8.4 ----
    r = simulate(chrono_case("fig81"))
    assert _ends(r)[0] == "12" and r["episodes"][0][0][0] == 5, _ends(r)
    st = _state_at(r, 5)
    assert st["state"] == ["direct", "run", "ready"] and st["cur"] == [1, 2, 3]
    r = simulate(chrono_case("fig82"))
    assert _ends(r)[0] == "10"
    st = _state_at(r, 5)
    assert st["state"] == ["direct", "inherit", "run"] and st["cur"] == [1, 2, 1], st
    assert _state_at(r, 8)["cur"][2] == 3                    # J3 back to P3 when it releases S
    r = simulate(chrono_case("fig83"))
    assert _ends(r)[0] == "8"
    assert _state_at(r, 1)["cur"][2] == 1 and _state_at(r, 4)["state"][:2] == ["delay", "delay"]
    assert all(not e for e in r["episodes"])                 # ICPP: never blocked on a request
    r2 = simulate(chrono_case("fig81_npp"))
    assert [s[:3] for s in r2["segments"]] == [s[:3] for s in r["segments"]]   # NPP = ICPP here
    r = simulate(chrono_case("fig84_pip"))
    assert r["deadlock"] == 3 and _ends(r) == [None, None]
    st = _state_at(r, Q("2.5"))
    assert st["state"] == ["direct", "run"] and st["cur"] == [1, 1]
    r = simulate(chrono_case("fig84_ocpp"))
    st = _state_at(r, Q("1.5"))
    assert st["state"] == ["avoid", "run"] and st["cur"] == [1, 1] and st["sysceil"] == 1
    assert r["deadlock"] is None and _ends(r) == ["5,5", "6"]
    r = simulate(chrono_case("fig84_icpp"))
    st = _state_at(r, Q("2.5"))
    assert st["events"] == ["J2 libère S2", "J2 libère S1"] and st["state"][0] == "run"
    assert _ends(r) == ["5,5", "6"] and r["deadlock"] is None
    assert simulate(chrono_case("fig84_npp"))["deadlock"] is None
    # ---- TD 8 ex. 1 (corrigé, table (f): response times) ----
    acts = [2, 1, 0]
    want = {"aucun": ["7", "3,5", "9,5"], "PIP": ["6,5", "8", "9,5"], "OCPP": ["4,5", "8", "9,5"],
            "ICPP": ["4", "8", "9,5"]}
    for proto, rts in want.items():
        r = simulate(chrono_case("td1_" + ("aucun" if proto == "aucun" else proto.lower())))
        got = [fmt(f - a) for f, a in zip(r["finish"], acts)]
        assert got == rts, (proto, got)
    r = simulate(chrono_case("td1_pip"))
    assert [(e[0], e[3]) for e in r["episodes"][0]] == [(Q("2.5"), 2), (Q("5.5"), 1)]  # 2 blocks
    st = _state_at(r, Q("5.5"))
    assert st["cur"][1] == 1 and st["state"][0] == "direct"
    r = simulate(chrono_case("td1_ocpp"))
    st = _state_at(r, Q("1.5"))
    assert st["state"][1] == "avoid" and st["cur"][2] == 2 and st["sysceil"] == 1
    assert len(r["episodes"][0]) == 1 and r["episodes"][0][0][3] == 2
    assert any("J2 obtient B" in c for c in _state_at(r, Q("6.5"))["conseq"])
    r = simulate(chrono_case("td1_icpp"))
    assert all(not e for e in r["episodes"]) and _state_at(r, 2)["state"][0] == "delay"
    rn = simulate(chrono_case("td1_icpp"), "NPP")
    assert [s[:3] for s in rn["segments"]] == [s[:3] for s in r["segments"]]   # TD (g)
    # TD (g): an extra top-priority job without resources separates ICPP and NPP
    g = scenario([job("J0", 1, 1, [(1, ())])] +
                 [job(j["name"], j["prio"] + 1, j["act"], j["body"]) for j in _td1_jobs()],
                 ["A", "B"], "ICPP")
    gi, gn = simulate(g, "ICPP"), simulate(g, "NPP")
    assert gi["finish"][0] == 2 and gn["finish"][0] == Q("3.5")
    # ---- grading and spoiler-free prompts ----
    scn = chrono_case("fig82")
    r = simulate(scn)
    k = next(i for i, st in enumerate(r["steps"]) if st["t"] == 5)
    ans, _ = step_answer(scn, r, k)
    ok, det, _ = grade_step(scn, r, k, ans, None)
    assert ok
    bad = dict(ans)
    bad[1] = ("ready", 2)
    ok, det, _ = grade_step(scn, r, k, bad, None)
    assert not ok and det[1] == (False, True)
    assert "héritage" in " ".join(rule_bullets(scn, r, k, [1], False))
    for cid in [c[0] for c in CHRONO_CASES]:
        scn = chrono_case(cid)
        r = simulate(scn)
        for k, st in enumerate(r["steps"]):
            q = question_markup(scn, r, k)
            for word in list(STATE_LABEL.values()) + ["hérite", "obtient", "refus", "→", "interblocage"]:
                assert word not in q, (cid, k, word, q)
    # ---- blocking times (course §8.5 and TD 8 ex. 2) ----
    tab = B_CASES[0][4]()
    assert b_ceilings(tab) == [1, 2, 1]
    det = b_detail(tab)
    assert [fmt(x["ocpp"]) for x in det] == ["2", "3", "3", "0"]
    assert [fmt(x["npp"]) for x in det] == ["3", "3", "3", "0"]
    assert [fmt(x["pip"]) for x in det] == ["4", "5", "3", "0"]
    assert (det[1]["pip_task"], det[1]["pip_res"]) == (5, 7)
    assert any(j == 2 and k == 0 for j, k, _ in det[1]["cand"])      # τ2 blocked by τ3 on R1
    tab = B_CASES[1][4]()
    assert b_ceilings(tab) == [1, 2, 1]
    det = b_detail(tab)
    assert [fmt(x["npp"]) for x in det] == ["4", "4", "4", "0"]
    assert [fmt(x["ocpp"]) for x in det] == ["2", "4", "4", "0"]
    assert [fmt(x["pip"]) for x in det] == ["3", "6", "4", "0"]
    assert (det[0]["pip_task"], det[0]["pip_res"]) == (3, 3) and det[1]["pip_res"] == 7
    # ---- response times (§7.4, §8.5, TD 7, TD 8) ----

    def seqs(tasks):
        return [" → ".join(fmt(x) for x in rta_iterates(tasks, i)[0]) for i in range(len(tasks))]

    c74 = make_item("rta:cours74", None)["data"]["tasks"]
    assert seqs(c74) == ["1 → 1", "1,5 → 2,5 → 2,5", "1,25 → 3,75 → 4,75 → 4,75",
                         "0,5 → 4,25 → 5,25 → 6,75 → 7,75 → 9 → 9"], seqs(c74)
    t5 = make_item("rta:cours74_t5", None)["data"]["tasks"]
    s5, v5 = rta_iterates(t5, 4)
    assert [fmt(x) for x in s5] == ["1", "5,25", "7,75", "10", "11,5"] and v5 == "fail"
    assert rta_step_text(c74, 3, Q("7.75")).endswith("= 9")
    c85 = make_item("rta:cours85_ocpp", None)["data"]["tasks"]
    assert seqs(c85) == ["4 → 4", "6 → 8 → 8", "8 → 13 → 15 → 15", "8 → 18 → 23 → 25 → 25"]
    assert rta_iterates(make_item("rta:cours85_pip", None)["data"]["tasks"], 0)[0][-1] == 6
    assert rta_iterates(make_item("rta:cours85_pip", None)["data"]["tasks"], 1)[0][-1] == 10
    assert rta_iterates(make_item("rta:cours85_npp", None)["data"]["tasks"], 0)[0][-1] == 5
    for cid, want in (("td82_npp", ["6", "11", "20", "22"]), ("td82_ocpp", ["4", "11", "20", "22"])):
        tk_ = make_item("rta:" + cid, None)["data"]["tasks"]
        assert [fmt(rta_iterates(tk_, i)[0][-1]) for i in range(4)] == want, cid
    tp = make_item("rta:td82_pip", None)["data"]["tasks"]
    sp, vp = rta_iterates(tp, 1)
    assert [fmt(x) for x in sp] == ["9", "13"] and vp == "fail"
    assert seqs(make_item("rta:td82_ocpp", None)["data"]["tasks"])[1:] == [
        "7 → 9 → 11 → 11", "8 → 13 → 18 → 20 → 20", "6 → 15 → 20 → 22 → 22"]
    rm = make_item("rta:td7_rm", None)["data"]["tasks"]
    assert [fmt(x) for x in rta_iterates(rm, 1)[0]] == ["2,5", "4,5", "6,5"]
    assert rta_iterates(rm, 2)[0][-1] == Q("11.5")
    dm = make_item("rta:td7_dm", None)["data"]["tasks"]
    assert seqs(dm) == ["4 → 4", "2 → 6 → 6", "8 → 14 → 20 → 22 → 22"]
    # ---- generators: 1000 draws of chronograms (all levels), properties ----
    rng = random.Random(12345)
    stats = {lv: [] for lv in range(1, 7)}
    for d in range(1000):
        lv = 1 + d % 6
        scn = gen_chrono(rng, lv)
        r = simulate(scn)
        f = features(scn, r)
        f["pipdl"] = simulate(scn, "PIP")["deadlock"] is not None if lv == 6 else False
        f["opposite"] = (lv == 6 and len({tuple(k for _, rs in j["body"] for k in rs[:2] if len(rs) == 2)
                                         for j in scn["jobs"] if len(uses(j)) == 2}) >= 2)
        if lv == 5:
            a, b = simulate(scn, "ICPP"), simulate(scn, "NPP")
            f["icpp_ne_npp"] = [s[:3] for s in a["segments"]] != [s[:3] for s in b["segments"]]
        f["proto"] = scn["proto"]
        assert _acceptable(scn, r) and (lv == 6 or not f["deadlock"])
        assert f["deadlock"] or all(x is not None for x in r["finish"])
        if r["proto"] in ("ICPP", "NPP"):
            assert all(not e for e in r["episodes"])          # never blocked on a request
            assert not (f["direct"] or f["avoid"] or f["inherit"])
        if r["proto"] == "OCPP":
            assert not f["deadlock"] and all(len(e) <= 1 for e in r["episodes"][:1])
        if r["proto"] == "aucun":
            assert not f["elevated"]
        for k in range(len(r["steps"])):                      # prompts never give the answer
            q = question_markup(scn, r, k)
            assert not any(w in q for w in STATE_LABEL.values())
        stats[lv].append(f)

    def rate(lv, key, lst=None):
        lst = lst if lst is not None else stats[lv]
        return sum(1 for f in lst if f[key]) / len(lst)

    allf = [f for lv in range(1, 6) for f in stats[lv]]
    for key, lo, hi in (("low_first_lock", 0.15, 0.85), ("low_first_act", 0.2, 0.85),
                        ("idle_user", 0.15, 0.85)):
        x = rate(None, key, allf)
        assert lo <= x <= hi, (key, x)
    x = 1 - rate(None, "inversion", allf)
    assert 0.02 <= x <= 0.3, ("no inversion", x)
    assert rate(1, "direct") >= 0.8 and rate(2, "inherit") >= 0.4
    assert rate(3, "chain") >= 0.2 and rate(3, "transitive") >= 0.15 and rate(3, "inherit") >= 0.3
    assert 0.6 <= rate(4, "avoid") < 1 and rate(5, "delay") >= 0.7
    assert 0.05 <= rate(5, "icpp_ne_npp") <= 0.95
    pl = [f for f in stats[6] if f["proto"] in ("PIP", "aucun")]
    assert 0.2 <= rate(6, "deadlock", pl) <= 0.8, rate(6, "deadlock", pl)     # possible, not systematic
    assert 0.25 <= rate(6, "pipdl") <= 0.75 and 0.1 <= rate(6, "opposite") <= 0.95
    assert {f["proto"] for f in stats[6]} == set(PROTOS)
    # ---- generators: 1000 delta tables ----
    fb = [b_features(gen_btab(rng)) for _ in range(1000)]
    for key, lo, hi in (("unused", 0.3, 0.99), ("npp_ne_ocpp", 0.3, 0.95), ("pip_res_lt", 0.2, 0.95),
                        ("pip_task_lt", 0.2, 0.95), ("argmax_change", 0.25, 0.95)):
        x = sum(f[key] for f in fb) / 1000
        assert lo <= x <= hi, (key, x)
    assert all(f["last_zero"] for f in fb)
    # ---- generators: 1000 task sets for the RTA ----
    fr_ = [rta_features(gen_rta(rng)["tasks"]) for _ in range(1000)]
    for key, lo, hi in (("fail", 0.15, 0.7), ("with_b", 0.35, 0.85), ("long", 0.25, 0.9),
                        ("harmonic", 0.0, 0.3)):
        x = sum(f[key] for f in fr_) / 1000
        assert lo <= x <= hi, (key, x)
    # ---- coverage ids stable and playable ----
    items = coverage_items()
    ids = [it["id"] for it in items]
    assert len(ids) == len(set(ids))
    for it in items:
        assert it["hidden"] and (it["hidden"] in it["full"])
        if not it["id"].startswith("c_"):
            for word in ("→",):
                assert word not in it["hidden"]
    for iid in ids:
        it = make_item(iid, rng)
        assert it["mode"] in ("chrono", "bi", "rta") and it["cov"] in ids
    print(f"ressources_ordo selftest OK ({time.time() - t0:.1f} s)")
    return 0


# ======================================================================
# Interface (tkinter)
# ======================================================================

BG = "#fdfdfd"
INK = "#2c3e50"
PANEL = "#f4f6f7"
JOB_COLORS = ["#c0392b", "#7d3c98", "#1e8449", "#a04000", "#34495e"]
RES_COLORS = ["#e67e22", "#17a589", "#b7950b", "#5dade2"]
PRIO_BLUE = "#2e86c1"
OK_FG, KO_FG = "#1e8449", "#c0392b"
F_TITLE = ("Helvetica", 15, "bold")
F_TEXT = ("Helvetica", 12)
F_BTN = ("Helvetica", 11, "bold")
F_SMALL = ("Helvetica", 10)
F_CHOICE = ("Helvetica", 10)
CANVAS_W = 900
LIST_W = 34


def light(color, f=0.72):
    c = color.lstrip("#")
    r, g, b = (int(c[i:i + 2], 16) for i in (0, 2, 4))
    return "#%02x%02x%02x" % tuple(int(x + (255 - x) * f) for x in (r, g, b))


def palette_chrono(scn):
    pal = {j["name"]: JOB_COLORS[i % len(JOB_COLORS)] for i, j in enumerate(scn["jobs"])}
    pal.update({k: RES_COLORS[i % len(RES_COLORS)] for i, k in enumerate(scn["res"])})
    return pal


def palette_tasks(names, res=()):
    pal = {}
    for nm in names:
        i = int(re.sub(r"\D", "", nm) or 1) - 1
        pal[nm] = JOB_COLORS[i % len(JOB_COLORS)]
    pal.update({k: RES_COLORS[i % len(RES_COLORS)] for i, k in enumerate(res)})
    return pal


def colorize(text, palette):
    """Wrap every job / task / resource name found outside existing markup with its colour."""
    from ui_common import _TOKEN
    names = sorted(palette, key=len, reverse=True)
    if not names:
        return text
    rx = re.compile(r"(?<![\w{])(" + "|".join(re.escape(n) for n in names) + r")(?![\w|])")
    out, pos = [], 0
    for m in _TOKEN.finditer(text):
        out.append(rx.sub(lambda x: "{%s|%s}" % (x.group(1), x.group(1)), text[pos:m.start()]))
        out.append(m.group(0))
        pos = m.end()
    out.append(rx.sub(lambda x: "{%s|%s}" % (x.group(1), x.group(1)), text[pos:]))
    return "".join(out)


def verdict(ok, head=""):
    return "{%s|%s}" % (OK_FG, "✔ " + (head or "Exact")) if ok else "{%s|✘ Réponse : }" % KO_FG + head


def fit_panel(cov, list_w):
    """Narrow the coverage panel (window <= 1280 px). Works around a layout quirk of
    ui_common.Coverage.build: its hint label is packed side='bottom' after the list, so it
    lands right of the scrollbar and widens the panel."""
    cov.listbox.config(width=list_w, height=30)
    for w in cov.body.winfo_children():
        if w.winfo_class() == "Label" and "double-clic" in str(w.cget("text")):
            w.pack_forget()
            w.pack(side="bottom", before=cov.listbox)
        elif w.winfo_class() == "Frame":
            for b in w.winfo_children():
                b.config(font=("Helvetica", 9))


def _choice_class():
    import tkinter as tk

    class Choice(tk.Frame):
        """Row of exclusive buttons; show(correct) colours the answer after validation."""

        def __init__(self, parent, options, bg=BG, width=None):
            super().__init__(parent, bg=bg)
            self.value = None
            self.locked = False
            self.btns = {}
            for v, lab in options:
                b = tk.Button(self, text=lab, font=F_CHOICE, relief="raised", bd=1, padx=3, pady=0,
                              bg="#eaeded", activebackground="#d6eaf8", width=width,
                              command=lambda v=v: self.select(v))
                b.pack(side="left", padx=1)
                self.btns[v] = b

        def select(self, v):
            if self.locked:
                return
            self.value = v
            for k, b in self.btns.items():
                b.config(bg="#85c1e9" if k == v else "#eaeded", relief="sunken" if k == v else "raised")

        def show(self, correct):
            self.locked = True
            for k, b in self.btns.items():
                if k == correct:
                    b.config(bg="#abebc6", relief="sunken" if k == self.value else "raised")
                elif k == self.value:
                    b.config(bg="#f5b7b1")
                else:
                    b.config(bg="#f2f3f4", fg="#999")

    return Choice


class App:
    def __init__(self, root, cover_path=None):
        import tkinter as tk
        from ui_common import Coverage, RichText
        self.tk = tk
        self.RichText = RichText
        self.Choice = _choice_class()
        self.root = root
        root.title("Qui bloque qui ? — protocoles d'accès aux ressources (SysTRe ch. 8)")
        root.configure(bg=BG)
        self.items = coverage_items()
        self.cov = Coverage("ressources_ordo", self.items, self.pick_case)
        if cover_path:
            self.cov.path = cover_path
            self.cov._load()
        panel = self.cov.build(root)
        fit_panel(self.cov, LIST_W)
        panel.pack(side="right", fill="y")
        main = tk.Frame(root, bg=BG)
        main.pack(side="left", fill="both", expand=True, padx=6)
        bar = tk.Frame(main, bg=BG)
        bar.pack(fill="x", pady=(4, 0))
        self.level_btns = {}
        for lv in range(1, 9):
            b = tk.Button(bar, text=LEVELS[lv][0], font=("Helvetica", 9, "bold"), relief="flat",
                          bg="#d5dbdb", padx=4, pady=1, command=lambda lv=lv: self.set_level(lv))
            b.pack(side="left", padx=1)
            self.level_btns[lv] = b
        self.level_lbl = tk.Label(main, font=("Helvetica", 10, "italic"), bg=BG, fg="#555", anchor="w")
        self.level_lbl.pack(fill="x")
        self.title = tk.Label(main, font=F_TITLE, bg=BG, fg=INK, anchor="w")
        self.title.pack(fill="x")
        self.data = RichText(main, font=("Helvetica", 11), bg="#f8f9f9", fg=INK, width=60, max_lines=7)
        self.data.pack(fill="x")
        self.body = tk.Frame(main, bg=BG)
        self.body.pack(fill="x", pady=2)
        self.q = RichText(main, font=F_TEXT, bg="#eaf2f8", fg=INK, width=60, max_lines=3)
        self.q.pack(fill="x", pady=(2, 0))
        self.answer = tk.Frame(main, bg=BG)
        self.answer.pack(fill="x", pady=2)
        bb = tk.Frame(main, bg=BG)
        bb.pack(fill="x", pady=2)

        def button(text, cmd, color):
            b = tk.Button(bb, text=text, command=cmd, font=F_BTN, bg=color, fg="white",
                          activebackground=color, relief="flat", padx=8, pady=2)
            b.pack(side="left", padx=3)
            return b

        self.b_ok = button("Valider ✓", self.validate, "#27ae60")
        self.b_next = button("Suivant ▶", self.next, "#2980b9")
        self.b_new = button("Nouveau tirage", self.new_draw, "#8e44ad")
        self.b_replay = button("Rejouer", self.replay, "#2c3e50")
        self.score_lbl = tk.Label(bb, font=("Helvetica", 12, "bold"), bg=BG, fg=INK)
        self.score_lbl.pack(side="left", padx=10)
        self.expl = RichText(main, font=F_TEXT, bg="#fbfbf3", fg=INK, width=60, max_lines=6)
        self.expl.pack(fill="x", pady=(2, 6))
        root.bind("<Return>", self._enter)
        self.rng = random.Random()
        self.score = [0, 0]
        self.level = 1
        self.item = None
        self.set_level(1)

    # ---------------- flow ----------------
    def _enter(self, _ev=None):
        if self.mode == "rta" and not self.done:
            self.validate()
        elif self.validated or self.done:
            self.next()
        else:
            self.validate()

    def set_level(self, lv):
        self.level = lv
        for k, b in self.level_btns.items():
            b.config(bg="#5d6d7e" if k == lv else "#d5dbdb", fg="white" if k == lv else "black")
        self.level_lbl.config(text=LEVELS[lv][1])
        self.load(self.next_item_of_level(lv))

    def next_item_of_level(self, lv):
        """Course / TD cases of the level first (not yet passed), then random draws."""
        for it in self.items:
            if item_level(it["id"]) == lv and not it["id"].startswith("niveau") \
                    and self.cov.status.get(it["id"]) != "ok" and it["id"].split(":")[0] in ("chrono", "bi", "rta"):
                return make_item(it["id"], self.rng)
        return random_item(lv, self.rng)

    def pick_case(self, item_id):
        it = make_item(item_id, self.rng)
        lv = item_level(it["cov"])
        if lv:
            self.level = lv
            for k, b in self.level_btns.items():
                b.config(bg="#5d6d7e" if k == lv else "#d5dbdb", fg="white" if k == lv else "black")
            self.level_lbl.config(text=LEVELS[lv][1])
        self.load(it)

    def new_draw(self):
        self.load(random_item(self.level, self.rng))

    def replay(self):
        if self.item:
            self.load(self.item)

    def next(self):
        if self.mode == "chrono" and not self.done:
            if not self.validated:
                return
            self.k += 1
            self.render_chrono()
            return
        if self.mode == "bi" and not self.done:
            if not self.validated:
                return
            self.bstep += 1
            self.render_bi()
            return
        if not self.done:
            return
        self.load(self.next_item_of_level(self.level))

    def load(self, item):
        self.item = item
        self.mode = item["mode"]
        self.done = False
        self.validated = False
        self.item_ok = True
        self.clear(self.body)
        self.clear(self.answer)
        self.expl.set(" ")
        if self.mode == "chrono":
            self.load_chrono(item["data"])
        elif self.mode == "bi":
            self.load_bi(item["data"])
        else:
            self.load_rta(item["data"])
        self.update_score()

    @staticmethod
    def clear(frame):
        """Destroy the children; an emptied Tk frame keeps its old size unless told otherwise."""
        for w in frame.winfo_children():
            w.destroy()
        frame.config(height=1)

    def update_score(self):
        self.score_lbl.config(text=f"Score : {self.score[0]}/{self.score[1]}")

    def count(self, ok):
        self.score[1] += 1
        self.score[0] += int(ok)
        self.item_ok = self.item_ok and ok
        self.update_score()

    def finish_item(self, extra_concepts=()):
        self.done = True
        self.cov.record(self.item["cov"], self.item_ok)
        for c in extra_concepts:
            self.cov.record(c, self.item_ok)

    def mk(self, text):
        return colorize(text, self.palette)

    # ---------------- mode 1: chronogram ----------------
    def load_chrono(self, scn):
        tk = self.tk
        self.scn = scn
        self.res = simulate(scn)
        self.palette = palette_chrono(scn)
        for w in (self.data, self.q, self.expl):
            w.palette = self.palette
        self.title.config(text=f"{scn['title']}  ·  {PROTO_LABEL[scn['proto']]}")
        lines = []
        for j in sorted(scn["jobs"], key=lambda j: j["prio"]):
            lines.append(f"- **{j['name']}** · activé à {fmt(j['act'])} · P{j['prio']} · {body_text(j)}")
        lines.append("- P1 = priorité la plus haute ; monoprocesseur ; réveil par priorité")
        self.data.set(self.mk("\n".join(lines)))
        n = len(scn["jobs"])
        self.row_h = 40
        self.extra = 22 if scn["proto"] == "OCPP" else 0
        self.canvas = tk.Canvas(self.body, width=CANVAS_W, height=14 + n * self.row_h + 22 + self.extra,
                                bg="white", highlightthickness=1, highlightbackground="#d5d8dc")
        self.canvas.pack(anchor="w")
        self.k = 0
        self.answered = -1
        self.render_chrono()

    def render_chrono(self):
        tk = self.tk
        scn, res = self.scn, self.res
        steps = res["steps"]
        self.clear(self.answer)
        self.validated = False
        if self.k >= len(steps):
            return self.end_chrono()
        self.q.set(self.mk(question_markup(scn, res, self.k)))
        st = steps[self.k]
        n = len(scn["jobs"])
        self.choices = {}
        states = [(s, STATE_LABEL[s]) for s in STATE_ORDER]
        prios = [(p, f"P{p}") for p in range(1, n + 1)]
        if scn["proto"] == "NPP":
            prios.append((NP, "max"))
        self.row_lbls = {}
        for i, j in enumerate(scn["jobs"]):
            row = tk.Frame(self.answer, bg=BG)
            row.pack(fill="x", pady=1)
            tk.Label(row, text=j["name"], font=("Helvetica", 12, "bold"), width=3, bg=BG,
                     fg=self.palette[j["name"]]).pack(side="left")
            if st["state"][i] in ("inactive", "done"):
                tk.Label(row, text="pas encore activé" if st["state"][i] == "inactive" else "terminé",
                         font=F_SMALL, bg=BG, fg="#999").pack(side="left", padx=6)
                continue
            cs = self.Choice(row, states)
            cs.pack(side="left")
            tk.Label(row, text="  priorité :", font=F_SMALL, bg=BG).pack(side="left")
            cp = self.Choice(row, prios)
            cp.pack(side="left")
            self.choices[i] = (cs, cp)
        self.ceil_choice = None
        if scn["proto"] == "OCPP":
            row = tk.Frame(self.answer, bg=BG)
            row.pack(fill="x", pady=1)
            tk.Label(row, text="plafond système :", font=("Helvetica", 11, "bold"), bg=BG).pack(side="left")
            opts = [("none", "aucun")] + [(p, f"P{p}") for p in range(1, n + 1)]
            self.ceil_choice = self.Choice(row, opts)
            self.ceil_choice.pack(side="left", padx=4)
        self.expl.set(f"Étape {self.k + 1}/{len(steps)} · clique un état et une priorité par job, "
                      "puis « Valider ».")
        self.draw_chrono()

    def given_chrono(self):
        given = {i: (cs.value, cp.value) for i, (cs, cp) in self.choices.items()}
        gc = self.ceil_choice.value if self.ceil_choice else None
        return given, gc

    def fill_correct(self, wrong_job=None):
        """Smoke-test helper: click the right answers (or a wrong state for one job)."""
        ans, ceil = step_answer(self.scn, self.res, self.k)
        for i, (cs, cp) in self.choices.items():
            s, p = ans[i]
            if i == wrong_job:
                s = "ready" if s != "ready" else "run"
            cs.select(s)
            cp.select(p)
        if self.ceil_choice:
            self.ceil_choice.select("none" if ceil is None else ceil)

    def validate(self):
        if self.done:
            return
        if self.mode == "bi":
            return self.validate_bi()
        if self.mode == "rta":
            return self.validate_rta()
        if self.validated:
            return
        given, gc = self.given_chrono()
        if any(v[0] is None or v[1] is None for v in given.values()) or \
                (self.ceil_choice and gc is None):
            self.expl.set("{%s|Il manque des réponses} : un état **et** une priorité par job actif"
                          % KO_FG + (", et le plafond système." if self.ceil_choice else "."))
            return
        scn, res, k = self.scn, self.res, self.k
        ok, det, ceil_ok = grade_step(scn, res, k, given, gc)
        ans, ceil = step_answer(scn, res, k)
        wrong = []
        for i, (cs, cp) in self.choices.items():
            cs.show(ans[i][0])
            cp.show(ans[i][1])
            if not all(det[i]):
                wrong.append(i)
        if self.ceil_choice:
            self.ceil_choice.show("none" if ceil is None else ceil)
        self.validated = True
        self.answered = k
        self.count(ok)
        concepts = concepts_of_step(scn, res, k)
        for c in concepts:
            if c == "c_sysceil":
                self.cov.record(c, ceil_ok)
            else:
                rel = [i for i, s in enumerate(res["steps"][k]["state"]) if "c_" + s == c] or list(ans)
                self.cov.record(c, all(all(det[i]) for i in rel if i in det))
        if any(len(e) >= 2 for e in res["episodes"]) and k == len(res["steps"]) - 1:
            self.cov.record("c_chain", self.item_ok)
        names = [j["name"] for j in scn["jobs"]]
        if ok:
            head = verdict(True)
        else:
            parts = [f"{names[i]} {STATE_LABEL[ans[i][0]]} ({prio_label(ans[i][1])})" for i in wrong]
            if not ceil_ok:
                parts.append("plafond système " + ("aucun" if ceil is None else f"P{ceil}"))
            head = verdict(False, " · ".join(parts))
        lines = [head]
        st = res["steps"][k]
        prev = res["steps"][k - 1]["cur"] if k else [j["prio"] for j in scn["jobs"]]
        changes = [f"{names[i]} : {prio_label(prev[i])} → {prio_label(st['cur'][i])}"
                   for i in range(len(names)) if st["cur"][i] != prev[i]
                   and st["state"][i] not in ("inactive", "done")]
        what = st["conseq"] + changes
        if what:
            lines.append("- " + " ; ".join(what))
        wrong_prio = [i for i in wrong if not det[i][1]]
        lines += ["- " + b for b in rule_bullets(scn, res, k, wrong, not ceil_ok, wrong_prio)]
        self.expl.set(self.mk("\n".join(lines)))
        self.draw_chrono()

    def end_chrono(self):
        scn, res = self.scn, self.res
        self.q.set("**Fin du scénario** — temps de réponse = fin − activation")
        parts = []
        for i, j in enumerate(scn["jobs"]):
            f = res["finish"][i]
            parts.append(f"{j['name']} : jamais (interblocage)" if f is None else
                         f"{j['name']} finit à {fmt(f)} (R = {fmt(f - j['act'])})")
        blocks = [f"{j['name']} bloqué {len(res['episodes'][i])} fois" for i, j in enumerate(scn["jobs"])
                  if res["episodes"][i]]
        lines = [verdict(True, "scénario réussi sans faute") if self.item_ok
                 else "{%s|Scénario terminé avec des erreurs} : rejoue-le (« Rejouer »)" % KO_FG,
                 "- " + " · ".join(parts)]
        if blocks:
            lines.append("- " + " · ".join(blocks))
        if res["deadlock"] is not None:
            lines.append(f"- interblocage à t = {fmt(res['deadlock'])} : plus rien ne progresse (§8.4.3)")
        self.expl.set(self.mk("\n".join(lines)))
        self.finish_item()
        self.draw_chrono(final=True)

    def draw_chrono(self, final=False):
        c = self.canvas
        c.delete("all")
        scn, res = self.scn, self.res
        steps = res["steps"]
        n = len(scn["jobs"])
        hz = horizon(scn)
        x0, x1 = 48, CANVAS_W - 14
        sc = (x1 - x0) / hz
        X = lambda t: x0 + float(t) * sc
        k = len(steps) - 1 if final else min(self.k, len(steps) - 1)
        t_show = res["segments"][-1][1] if final and res["segments"] else steps[k]["t"]
        if final and res["deadlock"] is not None:
            t_show = res["deadlock"]
        ybase = [10 + (i + 1) * self.row_h - 6 for i in range(n)]
        bar_h = 18
        for i, j in enumerate(scn["jobs"]):
            col = self.palette[j["name"]]
            y = ybase[i]
            c.create_text(6, y - 9, text=j["name"], anchor="w", font=("Helvetica", 11, "bold"), fill=col)
            c.create_line(x0, y, x1, y, fill="#aab7b8")
            ax = X(j["act"])
            c.create_line(ax, y, ax, y - bar_h - 6, arrow="last", fill=col, width=2)
        # blocked / delayed intervals of the answered past
        last_answered = len(steps) - 1 if final else self.answered
        for s in range(min(last_answered, len(steps) - 1) + 1):
            ta = steps[s]["t"]
            tb = steps[s + 1]["t"] if s + 1 < len(steps) else (t_show if final else ta)
            if tb > t_show:
                continue
            for i, stt in enumerate(steps[s]["state"]):
                if stt in ("direct", "avoid", "inherit", "delay") and tb > ta:
                    color = "#c0392b" if stt in ("direct", "avoid") else "#e67e22"
                    c.create_rectangle(X(ta), ybase[i] - bar_h, X(tb), ybase[i], fill=color,
                                       stipple="gray25", outline=color)
        # execution segments of the past
        for (ta, tb, j, held, cur) in res["segments"]:
            if ta >= t_show:
                continue
            tb = min(tb, t_show)                  # the part already executed only
            col = self.palette[scn["jobs"][j]["name"]]
            y = ybase[j]
            fill = light(self.palette[held[-1]], 0.45) if held else light(col, 0.55)
            c.create_rectangle(X(ta), y - bar_h, X(tb), y, fill=fill, outline=col, width=2)
            if held and X(tb) - X(ta) > 16:
                c.create_text((X(ta) + X(tb)) / 2, y - bar_h / 2, text=",".join(held),
                              font=("Helvetica", 9, "bold"), fill="#222")
        # current priorities, as the course annotates them (blue), only once answered
        lastp = [j["prio"] for j in scn["jobs"]]
        for s in range(min(last_answered, len(steps) - 1) + 1):
            st = steps[s]
            r = st["run"]
            if r is not None and st["cur"][r] != lastp[r]:
                c.create_text(X(st["t"]) + 2, ybase[r] - bar_h - 2, anchor="sw",
                              text="→ " + prio_label(st["cur"][r]), font=("Helvetica", 9, "bold"),
                              fill=PRIO_BLUE)
            if r is not None:
                lastp[r] = st["cur"][r]
            if scn["proto"] == "OCPP":
                prev = steps[s - 1]["sysceil"] if s else "x"
                if st["sysceil"] != prev:
                    yy = ybase[-1] + 34
                    c.create_text(X(st["t"]), yy, anchor="w", font=("Helvetica", 9, "bold"),
                                  fill=PRIO_BLUE, text="–" if st["sysceil"] is None else f"P{st['sysceil']}")
        if scn["proto"] == "OCPP":
            c.create_text(4, ybase[-1] + 34, anchor="w", text="Π sys.", font=("Helvetica", 9), fill="#555")
        if final and res["deadlock"] is not None:
            c.create_text(X(res["deadlock"]) + 4, 8, anchor="nw", text="interblocage",
                          font=("Helvetica", 10, "bold"), fill=KO_FG)
        # time axis
        ya = ybase[-1] + 14
        step_lbl = 1 if sc >= 28 else 2
        for t in range(hz + 1):
            c.create_line(X(t), ybase[-1], X(t), ybase[-1] + 4, fill="#7f8c8d")
            if t % step_lbl == 0:
                c.create_text(X(t), ya, text=str(t), font=("Helvetica", 9), fill="#555")
        if not final:
            xt = X(t_show)
            c.create_line(xt, 4, xt, ybase[-1] + 4, fill="#2980b9", dash=(4, 3), width=2)
            c.create_text(xt + 3, 4, anchor="nw", text=f"t = {fmt(t_show)}", font=("Helvetica", 9, "bold"),
                          fill="#2980b9")
        c.create_text(CANVAS_W - 8, 3, anchor="ne", font=("Helvetica", 8), fill="#666",
                      text="hachures rouges : bloqué (direct / évitement) · orange : héritage / retard")

    # ---------------- mode 2: blocking times ----------------
    def load_bi(self, tab):
        self.tab = tab
        self.palette = palette_tasks(tab["tasks"], tab["res"])
        for w in (self.data, self.q, self.expl):
            w.palette = self.palette
        self.title.config(text=tab["title"])
        lines = ["- tâches par priorité décroissante (τ1 = P1, la plus haute) ; δ_i,k = plus longue "
                 "section critique de τi sur S_k (« – » : non utilisée)"]
        if tab.get("periods"):
            lines.append("- " + " · ".join(f"{t}({T}, {C})" for t, (T, C) in zip(tab["tasks"], tab["periods"])))
        lines.append("- sections non imbriquées")
        self.data.set(self.mk("\n".join(lines)))
        self.bstep = 0
        self.bgiven = {}
        self.bres = {}
        self.render_bi()

    def render_bi(self):
        if self.bstep >= len(B_STEPS):
            return self.end_bi()
        self.validated = False
        step = B_STEPS[self.bstep]
        self.q.set(self.mk(B_STEP_LABEL[step]))
        self._bi_table(self.bstep, step)
        if self.entries:
            next(iter(self.entries.values())).focus_set()
        self.expl.set("Saisis les valeurs (virgule ou point), puis « Valider »." if step != "ceil" else
                      "Clique la priorité du plafond sous chaque ressource, puis « Valider ».")

    def _bi_table(self, n_done, entry_step):
        """delta table; columns of the n_done first steps show the solution (green / red),
        the column(s) of entry_step get entry fields, later columns stay empty (no spoiler)."""
        tk = self.tk
        tab = self.tab
        self.clear(self.body)
        T, R = tab["tasks"], tab["res"]
        n, m = len(T), len(R)
        g = tk.Frame(self.body, bg=BG)
        g.pack(anchor="w")
        cols = ["NPP", "PIP Σ tâches", "PIP Σ ress.", "B PIP = min", "OCPP / ICPP"]
        for c_, h in enumerate([""] + R + cols):
            tk.Label(g, text=h, font=("Helvetica", 11, "bold"), bg=PANEL, fg=self.palette.get(h, INK),
                     width=12 if c_ > m else 6).grid(row=0, column=c_, padx=1, pady=1, sticky="nsew")
        det = b_detail(tab)
        done = B_STEPS[:n_done]
        owner = {"npp": "npp", "pip_task": "pip", "pip_res": "pip", "pip": "pip", "ocpp": "ocpp"}
        self.entries = {}
        for i in range(n):
            tk.Label(g, text=T[i], font=("Helvetica", 12, "bold"), bg=BG,
                     fg=self.palette[T[i]]).grid(row=i + 1, column=0)
            for k in range(m):
                v = tab["delta"][i][k]
                tk.Label(g, text="–" if v is None else fmt(v), font=("Helvetica", 12), bg="white",
                         width=6, relief="solid", bd=1).grid(row=i + 1, column=k + 1, padx=1, pady=1)
            for c_, key in enumerate(["npp", "pip_task", "pip_res", "pip", "ocpp"]):
                col = m + 1 + c_
                if owner[key] in done:
                    val = det[i][key]
                    gv = self.bgiven.get((key, i))
                    okv = key == "pip" or gv == val
                    txt = fmt(val) if okv else f"{fmt(val)}  (pas {fmt(gv)})"
                    tk.Label(g, text=txt, font=("Helvetica", 11, "bold"), width=12,
                             bg="#e9f7ef" if okv else "#fdecea").grid(row=i + 1, column=col, padx=1)
                elif owner[key] == entry_step and key != "pip":
                    e = tk.Entry(g, width=8, font=("Helvetica", 12), justify="center")
                    e.grid(row=i + 1, column=col, padx=1)
                    self.entries[(key, i)] = e
                else:
                    tk.Label(g, text="", bg=BG, width=12).grid(row=i + 1, column=col)
        tk.Label(g, text="Π", font=("Helvetica", 12, "bold"), bg=BG).grid(row=n + 1, column=0)
        self.ceil_choices = {}
        ceil = b_ceilings(tab)
        for k in range(m):
            if "ceil" in done:
                okv = self.bgiven.get(("ceil", k)) == ceil[k]
                tk.Label(g, text=f"P{ceil[k]}", font=("Helvetica", 11, "bold"), width=6,
                         bg="#e9f7ef" if okv else "#fdecea").grid(row=n + 1, column=k + 1)
            elif entry_step == "ceil":
                ch = self.Choice(g, [(p, f"P{p}") for p in range(1, n + 1)])
                ch.grid(row=n + 1, column=k + 1, padx=2, pady=2)
                self.ceil_choices[k] = ch

    def fill_bi_correct(self):
        exp = b_expected(self.tab, B_STEPS[self.bstep])
        if B_STEPS[self.bstep] == "ceil":
            for k, ch in self.ceil_choices.items():
                ch.select(exp[k])
            return
        for (key, i), e in self.entries.items():
            v = exp[i] if not isinstance(exp[i], tuple) else exp[i][0 if key == "pip_task" else 1]
            e.delete(0, "end")
            e.insert(0, fmt(v))

    def validate_bi(self):
        if self.validated:
            return
        step = B_STEPS[self.bstep]
        tab = self.tab
        exp = b_expected(tab, step)
        wrong = []
        if step == "ceil":
            if any(ch.value is None for ch in self.ceil_choices.values()):
                self.expl.set("{%s|Il manque des plafonds.}" % KO_FG)
                return
            for k, ch in self.ceil_choices.items():
                self.bgiven[("ceil", k)] = ch.value
                if ch.value != exp[k]:
                    wrong.append(k)
            head_parts = [f"Π({tab['res'][k]}) = P{exp[k]}" for k in wrong]
        else:
            vals = {}
            for key_i, e in self.entries.items():
                v = parse_num(e.get())
                if v is None:
                    self.expl.set("{%s|Valeur manquante ou illisible} (ex. 2,5)." % KO_FG)
                    return
                vals[key_i] = v
            for (key, i), v in vals.items():
                self.bgiven[(key, i)] = v
                want = exp[i] if not isinstance(exp[i], tuple) else exp[i][0 if key == "pip_task" else 1]
                if v != want and i not in wrong:
                    wrong.append(i)
            wrong.sort()
            if step == "pip":
                head_parts = [f"{tab['tasks'][i]} : Σ tâches {fmt(exp[i][0])}, Σ ress. {fmt(exp[i][1])}"
                              for i in wrong]
            else:
                head_parts = [f"B({tab['tasks'][i]}) = {fmt(exp[i])}" for i in wrong]
        ok = not wrong
        self.validated = True
        self.count(ok)
        f = b_features(tab)
        if step == "ocpp" and f["unused"]:
            self.cov.record("b_unused", ok)
        if step == "pip" and f["pip_res_lt"]:
            self.cov.record("b_pipres", ok)
        if step == "ocpp" and f["argmax_change"]:
            self.cov.record("b_argmax", self.item_ok)
        lines = [verdict(True) if ok else verdict(False, " · ".join(head_parts))]
        lines += ["- " + b for b in b_explain(tab, step, wrong)]
        rule = {"ceil": "§8.4 : Π(S_k) = plus haute priorité des tâches qui utilisent S_k (hors ligne)",
                "npp": "§8.5 NPP : n'importe quelle section d'une tâche moins prioritaire",
                "pip": "§8.5 PIP : une section par tâche moins prioritaire ET une par ressource → min",
                "ocpp": "§8.5 OCPP/ICPP : **une seule** section, ressource de plafond ≥ P_i, "
                        "même non utilisée par τi"}[step]
        lines.append("- " + rule)
        self._bi_table(self.bstep + 1, None)
        self.expl.set(self.mk("\n".join(lines[:5])))
        if self.bstep == len(B_STEPS) - 1:
            self.bstep += 1
            self.end_bi()

    def end_bi(self):
        det = b_detail(self.tab)
        self.q.set(self.mk("**Bilan** : B_i  NPP " + ", ".join(fmt(x["npp"]) for x in det) +
                           " · PIP " + ", ".join(fmt(x["pip"]) for x in det) +
                           " · OCPP/ICPP " + ", ".join(fmt(x["ocpp"]) for x in det)))
        if not self.done:
            self.finish_item()

    # ---------------- mode 3: response time analysis ----------------
    def load_rta(self, data):
        tk = self.tk
        self.rd = data
        tasks = data["tasks"]
        self.palette = palette_tasks([t["name"] for t in tasks])
        for w in (self.data, self.q, self.expl):
            w.palette = self.palette
        self.title.config(text=f"{data['title']}  ·  {data['policy']}")
        with_b = any(t["B"] for t in tasks)
        lines = [f"- priorités {data['policy']} : la liste est dans l'ordre des priorités décroissantes"]
        for t in tasks:
            s = f"- **{t['name']}** : T = {fmt(t['T'])} · C = {fmt(t['C'])} · D = {fmt(t['D'])}"
            if with_b:
                s += f" · B = {fmt(t['B'])}"
            lines.append(s)
        self.data.set(self.mk("\n".join(lines)))
        self.ti = 0
        self.seq = []          # iterates already entered for the current task
        self.hist = []         # finished tasks: markup lines
        self.hist_box = self.RichText(self.body, font=("Helvetica", 12), bg="white", fg=INK, width=60,
                                      max_lines=7)
        self.hist_box.palette = self.palette
        self.hist_box.pack(fill="x")
        row = tk.Frame(self.answer, bg=BG)
        row.pack(anchor="w")
        self.rlbl = tk.Label(row, font=("Helvetica", 13, "bold"), bg=BG, fg=INK)
        self.rlbl.pack(side="left")
        self.rentry = tk.Entry(row, width=10, font=("Helvetica", 14), justify="center")
        self.rentry.pack(side="left", padx=6)
        tk.Label(row, text="(ex. 4,75 ; Entrée = valider)", font=F_SMALL, bg=BG, fg="#777").pack(side="left")
        self.render_rta()

    def render_rta(self):
        tasks = self.rd["tasks"]
        if self.ti >= len(tasks):
            return self.end_rta()
        t = tasks[self.ti]
        l_ = len(self.seq)
        hp = " + ".join(f"⌈R/{fmt(h['T'])}⌉·{fmt(h['C'])}" for h in tasks[:self.ti]) or "0"
        b = f" + {fmt(t['B'])}" if t["B"] else ""
        self.q.set(self.mk(f"**{t['name']}** : R = {fmt(t['C'])}{b} + {hp}\n"
                           f"- R^(0) = C_i + B_i ; on s'arrête quand R^(l+1) = R^(l), ou dès que R > D = {fmt(t['D'])}"))
        cur = f"{t['name']} : " + " → ".join(fmt(x) for x in self.seq) + (" → " if self.seq else "")
        self.hist_box.set(self.mk("\n".join(self.hist + [cur + "?"])))
        self.rlbl.config(text=f"R^({l_}) =")
        self.rentry.delete(0, "end")
        self.rentry.focus_set()

    def validate_rta(self):
        tasks = self.rd["tasks"]
        v = parse_num(self.rentry.get())
        if v is None:
            self.expl.set("{%s|Valeur illisible} (ex. 4,75)." % KO_FG)
            return
        want_seq, verdict_ = rta_iterates(tasks, self.ti)
        l_ = len(self.seq)
        want = want_seq[l_]
        ok = v == want
        self.count(ok)
        t = tasks[self.ti]
        if l_ == 0:
            how = f"R^(0) = C + B = {fmt(t['C'])} + {fmt(t['B'])} = {fmt(want)}"
        else:
            how = f"R^({l_}) = " + rta_step_text(tasks, self.ti, self.seq[-1])
        lines = [verdict(True) if ok else verdict(False, fmt(want)), "- " + how]
        self.seq.append(want)
        finished = len(self.seq) == len(want_seq)
        if finished:
            r = self.seq[-1]
            if verdict_ == "ok":
                end = f"**R = {fmt(r)} ≤ D = {fmt(t['D'])}** ✔ (stabilisé)"
            else:
                end = f"**R = {fmt(r)} > D = {fmt(t['D'])}** : échéance dépassée ✘"
            self.hist.append(f"{t['name']} : " + " → ".join(fmt(x) for x in self.seq) + "  " + end)
            lines.append("- §7.4 : " + ("stabilisation : c'est le pire temps de réponse" if verdict_ == "ok"
                                        else "dépassement de D_i : la tâche n'est pas ordonnançable"))
            self.ti += 1
            self.seq = []
        elif l_ >= 1 and not ok:
            lines.append("- ⌈x⌉ : arrondi **supérieur** ; une activation de τj commencée compte entière")
        self.expl.set(self.mk("\n".join(lines)))
        self.render_rta()

    def end_rta(self):
        tasks = self.rd["tasks"]
        verdicts = [rta_iterates(tasks, i)[1] for i in range(len(tasks))]
        okall = all(v == "ok" for v in verdicts)
        self.hist_box.set(self.mk("\n".join(self.hist)))
        self.q.set("**Conclusion** : " + ("ordonnançable, R_i ≤ D_i pour tout i (test exact, tâches "
                                          "synchrones)" if okall else "NON ordonnançable : une tâche "
                                                                      "dépasse son échéance"))
        self.rlbl.config(text="terminé")
        self.rentry.delete(0, "end")
        f = rta_features(tasks)
        extra = [c for c, key, _ in RTA_CONCEPTS if f[key]]
        self.finish_item(extra)


# ======================================================================
# Smoke test (window) and entry point
# ======================================================================

def screenshot(root, path):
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
    except Exception as exc:
        print("screenshot skipped:", exc)


def _texts_of(app):
    """Everything readable on screen except the answer buttons (for the anti-spoiler check)."""
    out = [w.get("1.0", "end") for w in (app.data, app.q)]
    if app.mode == "chrono":
        out += [app.canvas.itemcget(i, "text") for i in app.canvas.find_all()
                if app.canvas.type(i) == "text"]
    return "\n".join(out)


def smoke(shot=None, hold_ms=300):
    import tempfile
    import tkinter as tk
    from pathlib import Path
    root = tk.Tk()
    app = App(root, cover_path=Path(tempfile.mkdtemp()) / "cov.json")
    root.update()
    app.cov._toggle()
    root.update()
    sizes = []

    def pick(iid):
        row = app.cov._row_ids.index(iid)
        app.cov.listbox.selection_clear(0, "end")
        app.cov.listbox.selection_set(row)
        app.cov._clicked()
        root.update()
        sizes.append((root.winfo_width(), root.winfo_height(), iid))

    # ---- mode 1: fig. 8.2 played through, one wrong step ----
    pick("chrono:fig82")
    assert app.mode == "chrono" and app.scn["proto"] == "PIP"
    nsteps = len(app.res["steps"])
    for k in range(nsteps):
        txt = _texts_of(app)
        st = app.res["steps"][k]
        assert "→ P1" not in txt or any(app.res["steps"][s]["cur"][2] == 1 for s in range(k)), k
        for w in STATE_LABEL.values():
            assert w not in txt, (k, w)
        assert all(cs.value is None for cs, _ in app.choices.values())
        app.fill_correct(wrong_job=1 if st["t"] == 5 else None)
        app.validate()
        root.update()
        if st["t"] == 5:
            assert not app.item_ok and "héritage" in app.expl.get("1.0", "end")
        app.next()
        root.update()
    assert app.done and app.cov.status["chrono:fig82"] == "ko"
    assert "finit à 10" in app.expl.get("1.0", "end")
    # ---- fig. 8.4 OCPP: all right, capture in the middle (system ceiling row) ----
    pick("chrono:fig84_ocpp")
    for k in range(len(app.res["steps"])):
        app.fill_correct()
        app.validate()
        root.update()
        if app.res["steps"][k]["t"] == Q("1.5") and shot:
            screenshot(root, f"{shot}_chrono.png")
        app.next()
    assert app.cov.status["chrono:fig84_ocpp"] == "ok"
    assert app.cov.status.get("c_avoid") == "ok" and app.cov.status.get("c_sysceil") == "ok"
    # ---- deadlock case ends early ----
    pick("chrono:fig84_pip")
    while not app.done:
        app.fill_correct()
        app.validate()
        app.next()
    assert "interblocage" in app.expl.get("1.0", "end")
    # ---- mode 2: course table ----
    pick("bi:cours85")
    assert app.mode == "bi"
    for s in range(len(B_STEPS)):
        txt = _texts_of(app)
        assert "4, 5, 3, 0" not in txt and "Bilan" not in txt
        app.fill_bi_correct()
        app.validate()
        root.update()
        if s == 2 and shot:
            screenshot(root, f"{shot}_bi.png")
        if not app.done:
            app.next()
        root.update()
    assert app.done and app.cov.status["bi:cours85"] == "ok", app.cov.status
    # ---- mode 3: §7.4 with τ5 (one wrong iterate) ----
    pick("rta:cours74_t5")
    tasks = app.rd["tasks"]
    first = True
    while not app.done:
        seq, _ = rta_iterates(tasks, app.ti)
        v = seq[len(app.seq)]
        assert fmt(v) not in app.q.get("1.0", "end").split("D =")[0] or v in (app.rd["tasks"][app.ti]["C"],)
        app.rentry.delete(0, "end")
        app.rentry.insert(0, fmt(v + (1 if first and app.ti == 3 and len(app.seq) == 2 else 0)))
        if app.ti == 3 and len(app.seq) == 2:
            first = False
        app.validate()
        root.update()
        if app.ti == 4 and len(app.seq) == 3 and shot:
            screenshot(root, f"{shot}_rta.png")
    assert app.cov.status["rta:cours74_t5"] == "ko" and "NON" in app.q.get("1.0", "end")
    # ---- every level button: one step of a random draw ----
    for lv in range(1, 9):
        app.level_btns[lv].invoke()
        root.update()
        sizes.append((root.winfo_width(), root.winfo_height(), f"niveau{lv}"))
        if app.mode == "chrono":
            app.fill_correct()
        elif app.mode == "bi":
            app.fill_bi_correct()
        else:
            app.rentry.insert(0, fmt(rta_iterates(app.rd["tasks"], 0)[0][0]))
        app.validate()
        root.update()
    app.new_draw()
    app.replay()
    app.cov._pick_random_todo()
    root.update()
    for w, h, case in sizes:
        assert w <= 1280 and h <= 800, (w, h, case)
    print("ressources_ordo smoke OK, largest window",
          max(s[0] for s in sizes), "x", max(s[1] for s in sizes))
    root.after(hold_ms, root.destroy)
    root.mainloop()
    return 0


def main():
    import tkinter as tk
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    if "--smoke" in sys.argv:
        shot = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--shot=")), None)
        sys.exit(smoke(shot))
    main()
