"""Simulateur d'ordonnancement temps réel monoprocesseur -> chronogrammes TikZ.
Temps discretise : Q quanta par unite de temps (resolution 1/Q)."""
from fractions import Fraction as F
import math

Q = 20  # 0.05 de resolution

def tq(x):
    v = F(x).limit_denominator(1000) * Q
    assert v.denominator == 1, x
    return int(v)

def fmt(q):
    v = F(q, Q)
    if v.denominator == 1: return str(v.numerator)
    return ("%g" % float(v)).replace('.', '{,}')

# ---------------------------------------------------------------- tâches périodiques
class Task:
    def __init__(self, name, T, C, D=None, phi=0, prio=None, label=None):
        self.name, self.T, self.C = name, tq(T), tq(C)
        self.D = tq(D) if D is not None else self.T
        self.phi, self.prio = tq(phi), prio
        self.label = label or name

class Job:
    def __init__(self, task, k, r, C, d, kind='per'):
        self.task, self.k, self.r, self.rem, self.d, self.kind = task, k, r, C, d, kind
        self.C = C
        self.finish = None

def simulate(tasks, policy, horizon, aperiodic=(), server=None, abort=True, llf_tick=1):
    """policy: 'RM','DM','EDF','LLF','FP' (prio explicite, 0 = plus prioritaire).
    server: dict(kind='polling'|'deferrable', T, C, prio) ; aperiodic: liste (arrivee, C)."""
    H = tq(horizon)
    if policy == 'RM':
        order = sorted(range(len(tasks)), key=lambda i: (tasks[i].T, i))
    elif policy == 'DM':
        order = sorted(range(len(tasks)), key=lambda i: (tasks[i].D, i))
    else:
        order = sorted(range(len(tasks)), key=lambda i: (tasks[i].prio if tasks[i].prio is not None else i))
    rank = {i: order.index(i) for i in range(len(tasks))}
    segs = {t.name: [] for t in tasks}
    if server: segs['S'] = []
    misses, finishes, events, notes = [], [], [], []
    jobs, ready = [], []
    aq = [ [tq(a), tq(c), j] for j,(a,c) in enumerate(aperiodic) ]
    apq = []   # file aperiodique : [rem, idx, arrival]
    ap_done = {}
    budget, srv_active = 0, False
    if server:
        sT, sC = tq(server['T']), tq(server['C'])
        srank = server['prio']  # rang (0 = plus haut) parmi taches + serveur
    running, last = None, None
    for t in range(H):
        # arrivees aperiodiques
        for a in aq:
            if a[0] == t: apq.append([a[1], a[2], a[0]])
        # releases
        for i, tk in enumerate(tasks):
            if t >= tk.phi and (t - tk.phi) % tk.T == 0:
                k = (t - tk.phi) // tk.T + 1
                j = Job(tk, k, t, tk.C, t + tk.D)
                j.idx = i
                jobs.append(j); ready.append(j)
                events.append(('rel', tk.name, t))
                if tk.D != tk.T and t + tk.D <= H: events.append(('dl', tk.name, t + tk.D))
        if server and t % sT == 0:
            if server['kind'] == 'polling':
                budget = sC if apq else 0
            else:
                budget = sC
            events.append(('rel', 'S', t))
        # aborts
        for j in list(ready):
            if t >= j.d:
                misses.append((j.task.name, j.k, j.d))
                if abort: ready.remove(j)
        # choix
        cands = [j for j in ready]
        srv_ok = server and budget > 0 and apq
        def key(j):
            if policy in ('RM', 'DM', 'FP'):
                return (rank[j.idx], j.r)
            if policy == 'EDF':
                return (j.d, 0 if j is last else 1, j.idx)
            if policy == 'LLF':
                return (j.d - t - j.rem, 0 if j is last else 1, j.idx)
        sel = None
        if policy == 'LLF' and last in cands and (t % (llf_tick*Q)) != 0:
            # pas de reordonnancement hors tick sauf release/fin
            if not any(e[0]=='rel' and e[2]==t for e in events):
                sel = last
        if sel is None and cands:
            sel = min(cands, key=key)
        if policy == 'LLF' and cands and (t % Q == 0 or sel is not last):
            lax = {j.task.name: j.d - t - j.rem for j in cands}
            notes.append((t, lax))
        runS = False
        if srv_ok:
            if sel is None or srank <= rank[sel.idx]:
                runS = True
        if runS:
            a = apq[0]; a[0] -= 1; budget -= 1
            _push(segs['S'], t, 'S')
            if a[0] == 0:
                ap_done[a[1]] = t + 1; apq.pop(0)
                if server['kind'] == 'polling' and not apq: budget = 0
            last = None
            continue
        if sel is None:
            last = None; continue
        sel.rem -= 1
        _push(segs[sel.task.name], t, sel.task.name)
        if sel.rem == 0:
            sel.finish = t + 1; finishes.append((sel.task.name, sel.k, t + 1, sel.r))
            ready.remove(sel); last = None
        else:
            last = sel
    for j in ready:
        if j.d <= H and (j.task.name, j.k, j.d) not in misses: misses.append((j.task.name, j.k, j.d))
    return dict(segs=segs, misses=misses, finishes=finishes, events=events, notes=notes,
                H=H, ap_done=ap_done, tasks=tasks)

def _push(lst, t, name, lab=None):
    if lst and lst[-1][1] == t and lst[-1][2] == lab:
        lst[-1][1] = t + 1
    else:
        lst.append([t, t + 1, lab])

def wcrt(tasks, policy='RM'):
    """Pires temps de reponse (Joseph-Pandya), taches synchrones."""
    order = sorted(tasks, key=lambda t: t.T if policy=='RM' else t.D) if policy in ('RM','DM') else tasks
    res = {}
    for i, t in enumerate(order):
        R = t.C; it = [R]
        while True:
            Rn = t.C + sum(math.ceil(F(R, h.T)) * h.C for h in order[:i])
            it.append(Rn)
            if Rn == R or Rn > t.D * 4: break
            R = Rn
        res[t.name] = (R, it)
    return res

# ---------------------------------------------------------------- jobs + ressources
class RJob:
    def __init__(self, name, r, prio, segments):
        """segments : liste (ensemble_ressources_tenues, duree)."""
        self.name, self.r, self.prio = name, tq(r), prio
        self.segs = [(frozenset(s), tq(d)) for s, d in segments]
        self.si, self.left = 0, self.segs[0][1]
        self.held, self.waiting, self.finish = set(), None, None

def sim_res(jobs, proto, horizon):
    H = tq(horizon)
    ceil = {}
    for j in jobs:
        for s, _ in j.segs:
            for r in s: ceil[r] = min(ceil.get(r, 99), j.prio)
    segs = {j.name: [] for j in jobs}
    blocked = {j.name: [] for j in jobs}
    prio_trace = {j.name: [] for j in jobs}
    sysceil = []
    def holder(r):
        for j in jobs:
            if r in j.held: return j
    def need(j):
        return set(j.segs[j.si][0]) - j.held
    def grant_check(j, pcur):
        """None si accordee, sinon job bloquant."""
        for r in need(j):
            h = holder(r)
            if h is not None and h is not j: return h
        if proto == 'OCPP':
            others = [(ceil[r], holder(r)) for jj in jobs if jj is not j for r in jj.held]
            if others:
                c, h = min(others, key=lambda x: x[0])
                if not pcur < c: return h
        return None
    cur_prev = {}
    for t in range(H):
        act = [j for j in jobs if j.r <= t and j.finish is None]
        # mise a jour des attentes (avant le calcul d'heritage)
        for j in act:
            if j.waiting is not None:
                j.waiting = grant_check(j, j.prio if proto != 'OCPP' else cur_prev.get(j.name, j.prio))
        cur = {j.name: j.prio for j in jobs}
        for j in act:
            if proto == 'ICPP' and j.held: cur[j.name] = min([j.prio] + [ceil[r] for r in j.held])
            if proto == 'NPP' and j.held: cur[j.name] = 0
        changed = True
        while changed:
            changed = False
            for j in act:
                if j.waiting is not None and proto in ('PIP', 'OCPP'):
                    h = j.waiting
                    if cur[j.name] < cur[h.name]:
                        cur[h.name] = cur[j.name]; changed = True
        while True:
            cands = [j for j in act if j.waiting is None]
            if not cands: sel = None; break
            sel = min(cands, key=lambda j: (cur[j.name], j.r))
            if need(sel):
                b = grant_check(sel, cur[sel.name])
                if b is not None:
                    sel.waiting = b
                    # recalcul heritage
                    if proto in ('PIP', 'OCPP') and cur[sel.name] < cur[b.name]:
                        cur[b.name] = cur[sel.name]
                        # propagation
                        x = b
                        while x.waiting is not None and cur[x.name] < cur[x.waiting.name]:
                            cur[x.waiting.name] = cur[x.name]; x = x.waiting
                    continue
                sel.held |= need(sel)
                if proto == 'ICPP': cur[sel.name] = min([sel.prio] + [ceil[r] for r in sel.held])
                if proto == 'NPP': cur[sel.name] = 0
            break
        for j in act:
            if j.waiting is not None: _push(blocked[j.name], t, j.name)
        held_all = [ceil[r] for j in jobs for r in j.held]
        sysceil.append(min(held_all) if held_all else None)
        cur_prev = dict(cur)
        if sel is None: continue
        prio_trace[sel.name].append((t, cur[sel.name]))
        lab = ','.join(sorted(sel.segs[sel.si][0])) or None
        _push(segs[sel.name], t, sel.name, lab)
        sel.left -= 1
        while sel.left == 0:
            sel.si += 1
            if sel.si == len(sel.segs):
                sel.finish = t + 1; sel.held = set(); break
            sel.held &= set(sel.segs[sel.si][0])
            sel.left = sel.segs[sel.si][1]
    return dict(segs=segs, blocked=blocked, jobs=jobs, H=H, prio=prio_trace, sysceil=sysceil, ceil=ceil)

# ---------------------------------------------------------------- rendu TikZ
COL = ['tA', 'tB', 'tC', 'tD', 'tE', 'tF']

def tikz(rows, H, unit=0.5, labels=None, row_h=1.15, tick_every=1, extra='', marks=None,
         notes=None, show_numbers='all'):
    """rows : liste de dict(name,label,segs=[(s,e,lab)],rel=[t],dl=[t],miss=[t],
    blocked=[(s,e)], color)."""
    L = []
    L.append(r'\begin{tikzpicture}[x=%.3fcm,y=1cm,font=\footnotesize]' % unit)
    Hn = F(H, Q)
    for i, r in enumerate(rows):
        y = -i * row_h
        L.append(r'\node[anchor=east] at (-0.15,%.3f) {%s};' % (y + 0.25, r['label']))
        for (s, e) in r.get('blocked', []):
            L.append(r'\fill[pattern=north east lines,pattern color=bad!70] (%s,%.3f) rectangle (%s,%.3f);'
                     % (_f(s), y, _f(e), y + 0.18))
        for (s, e, lab) in r['segs']:
            L.append(r'\draw[fill=%s,draw=%s!60!black] (%s,%.3f) rectangle (%s,%.3f);'
                     % (r['color'], r['color'], _f(s), y, _f(e), y + 0.5))
            if lab:
                L.append(r'\node[font=\scriptsize\bfseries,text=black] at (%s,%.3f) {%s};'
                         % (_f(F(s + e, 2)), y + 0.25, lab))
        L.append(r'\draw[->,axis] (0,%.3f) -- (%s,%.3f) node[right,font=\scriptsize] {$t$};' % (y, '%g' % (float(F(H, Q)) + 0.3 / unit), y))
        n = int(Hn)
        for k in range(0, n + 1, tick_every):
            L.append(r'\draw[axis] (%d,%.3f) -- (%d,%.3f);' % (k, y, k, y - 0.07))
            if show_numbers == 'all' or (show_numbers == 'last' and i == len(rows) - 1):
                L.append(r'\node[below,font=\tiny,text=axis] at (%d,%.3f) {%d};' % (k, y - 0.03, k))
        for t in r.get('rel', []):
            L.append(r'\draw[rel] (%s,%.3f) -- (%s,%.3f);' % (_f(t), y, _f(t), y + 0.78))
        for t in r.get('dl', []):
            L.append(r'\draw[dl] (%s,%.3f) -- (%s,%.3f);' % (_f(t), y + 0.78, _f(t), y))
        for t in r.get('arr', []):
            L.append(r'\draw[-{Stealth[length=4pt]},very thick,note] (%s,%.3f) -- (%s,%.3f);' % (_f(t), y + 1.0, _f(t), y + 0.55))
        for t in r.get('miss', []):
            L.append(r'\node[miss] at (%s,%.3f) {};' % (_f(t), y + 0.95))
        for (t, txt) in r.get('notes', []):
            anc = 'above right' if r.get('notes_left') else 'above'
            L.append(r'\node[font=\tiny,text=note,%s,inner sep=1pt] at (%s,%.3f) {%s};' % (anc, _f(t), y + 0.5, txt))
    L.append(extra)
    L.append(r'\end{tikzpicture}')
    return '\n'.join(L)

def _f(q):
    v = F(q, Q)
    return ('%g' % float(v))

def rows_from_sim(res, colors=None, names=None, show_dl=True, laxnotes=False):
    rows = []
    tasks = res['tasks']
    for i, tk in enumerate(tasks):
        rel = [e[2] for e in res['events'] if e[0] == 'rel' and e[1] == tk.name]
        dl = [e[2] for e in res['events'] if e[0] == 'dl' and e[1] == tk.name] if show_dl else []
        miss = [m[2] for m in res['misses'] if m[0] == tk.name]
        notes = []
        if laxnotes:
            for (t, lax) in res['notes']:
                if tk.name in lax and t % Q == 0:
                    notes.append((t + Q // 2, fmt(lax[tk.name])))
        rows.append(dict(name=tk.name, label=r'$%s$' % tk.label, segs=res['segs'][tk.name],
                         rel=rel, dl=dl, miss=miss, color=(colors or COL)[i], notes=notes))
    if 'S' in res['segs'] and res['segs']['S'] is not None and any(e[1]=='S' for e in res['events']):
        rel = [e[2] for e in res['events'] if e[0] == 'rel' and e[1] == 'S']
        rows.append(dict(name='S', label=r'$\tau_S$', segs=res['segs']['S'], rel=rel, dl=[], miss=[],
                         color='srv'))
    return rows

def rows_from_res(res, colors=None, prionotes=True):
    rows = []
    for i, j in enumerate(res['jobs']):
        notes = []
        if prionotes:
            prev = None
            for (t, p) in res['prio'][j.name]:
                if p != j.prio and p != prev:
                    notes.append((t, r'$\to P_{%d}$' % p if p > 0 else r'$\to \max$'))
                prev = p
        rows.append(dict(name=j.name, label=r'$%s$' % j.name.replace('J', 'J_'), segs=res['segs'][j.name],
                         rel=[j.r], dl=[], miss=[], blocked=[(s, e) for s, e, _ in res['blocked'][j.name]],
                         color=(colors or COL)[i], notes=notes, notes_left=True))
    return rows
