"""Génère tous les chronogrammes (chronos/*.tex) et un résumé des résultats (chronos/resultats.txt)."""
import os, math
from sim import *
OUT = os.path.join(os.path.dirname(__file__), '..', 'chronos')
os.makedirs(OUT, exist_ok=True)
LOG = []

def save(name, code):
    open(os.path.join(OUT, name + '.tex'), 'w').write(code + '\n')

def log(*a):
    LOG.append(' '.join(str(x) for x in a))

def segs_txt(res):
    return {k: [(fmt(s), fmt(e)) for s, e, _ in v] for k, v in res['segs'].items()}

def per(name, tasks, policy, H, unit=0.5, lax=False, tick_every=1, numbers='all', **kw):
    r = simulate(tasks, policy, H, **kw)
    rows = rows_from_sim(r, laxnotes=lax)
    save(name, tikz(rows, r['H'], unit=unit, tick_every=tick_every, show_numbers=numbers))
    log('==', name, policy, segs_txt(r), 'miss', [(m[0], m[1], fmt(m[2])) for m in r['misses']],
        'fin', [(f[0], f[1], fmt(f[2]), 'R=' + fmt(f[2] - f[3])) for f in r['finishes']])
    return r

def T(n, *a, **k):
    return Task('t%d' % n, *a, label=r'\tau_%d' % n, **k)

# ---------------------------------------------------------------- chapitre 7
per('ch7-rm-ex1', [T(1, 4, 1), T(2, 5, 2), T(3, 20, 5)], 'RM', 20, unit=0.62)
per('ch7-rm-ex2', [T(1, 2, 0.9), T(2, 5, 2.3)], 'RM', 10, unit=1.1)
per('ch7-edf-ex2', [T(1, 2, 0.9), T(2, 5, 2.3)], 'EDF', 10, unit=1.1)
trio = lambda: [T(1, 4, 1), T(2, 6, 2), T(3, 8, 3)]
per('ch7-trio-rm', trio(), 'RM', 24, unit=0.52)
per('ch7-trio-edf', trio(), 'EDF', 24, unit=0.52)
per('ch7-trio-llf', trio(), 'LLF', 24, unit=0.52, lax=True)
dm = lambda: [T(1, 50, 25, D=100, phi=50), T(2, 62.5, 10, D=20), T(3, 125, 25, D=50)]
per('ch7-dm-rm', dm(), 'RM', 250, unit=0.047, tick_every=25)
per('ch7-dm-dm', dm(), 'DM', 250, unit=0.047, tick_every=25)
per('ch7-rta5', [T(1, 3, 1), T(2, 5, 1.5), T(3, 7, 1.25), T(4, 9, 0.5), T(5, 10, 1)], 'RM', 18, unit=0.7)
for kind in ('polling', 'deferrable'):
    r = simulate([T(1, 3.5, 1.5, phi=2), T(2, 6.5, 0.5)], 'RM', 14, aperiodic=[(2.8, 1.7)],
                 server=dict(kind=kind, T=3, C=1, prio=0))
    rows = rows_from_sim(r)
    rows[-1]['arr'] = [tq(2.8)]
    rows[-1]['label'] = r'$\tau_S$'
    save('ch7-srv-' + kind, tikz(rows, r['H'], unit=0.85))
    log('==', kind, segs_txt(r), {k: fmt(v) for k, v in r['ap_done'].items()})

# ---------------------------------------------------------------- chapitre 8
def res(name, jobs_f, proto, H, unit=0.62):
    r = sim_res(jobs_f(), proto, H)
    rows = rows_from_res(r)
    save(name, tikz(rows, r['H'], unit=unit))
    log('==', name, proto, segs_txt(r), 'fin', [(j.name, fmt(j.finish) if j.finish else None) for j in r['jobs']])
    return r

inv = lambda: [RJob('J1', 4, 1, [((), 1), (('S',), 1), ((), 1)]),
               RJob('J2', 2, 2, [((), 4)]),
               RJob('J3', 0, 3, [((), 1), (('S',), 4), ((), 1)])]
for p in ('none', 'PIP', 'ICPP', 'NPP'):
    res('ch8-inv-' + p.lower(), inv, p, 14)
dead = lambda: [RJob('J1', 1, 1, [((), 0.5), (('S2',), 1), (('S1', 'S2'), 1), ((), 0.5)]),
                RJob('J2', 0, 2, [((), 0.5), (('S1',), 1), (('S1', 'S2'), 1), ((), 0.5)])]
for p in ('PIP', 'OCPP', 'ICPP'):
    res('ch8-dead-' + p.lower(), dead, p, 7, unit=1.25)

open(os.path.join(OUT, 'resultats.txt'), 'w').write('\n'.join(LOG) + '\n')
print('\n'.join(LOG))

# ---------------------------------------------------------------- exercices
def vierge(name, tasks, H, unit):
    r = simulate(tasks, 'RM', H)
    rows = rows_from_sim(r)
    for row in rows: row['segs'] = []; row['miss'] = []
    save(name, tikz(rows, r['H'], unit=unit))

ex4 = lambda: [T(1, 4, 1.5), T(2, 3, 1), T(3, 6, 1.5)]
vierge('ex4-vierge', ex4(), 12, 0.95)
per('ex4-rm', ex4(), 'RM', 12, unit=0.95)
per('ex4-edf', ex4(), 'EDF', 12, unit=0.95)
r = per('ex4-llf', ex4(), 'LLF', 12, unit=0.95, lax=True)
log('ex4 laxites', [(fmt(t), {k: fmt(v) for k, v in l.items()}) for t, l in r['notes']])
ex5 = lambda: [T(1, 10, 3, D=10), T(2, 15, 4, D=6), T(3, 20, 4, D=17)]
per('ex5-rm', ex5(), 'RM', 30, unit=0.44)
per('ex5-dm', ex5(), 'DM', 30, unit=0.44)
for kind in ('polling', 'deferrable'):
    r = simulate([T(1, 4, 1), T(2, 8, 2)], 'RM', 20, aperiodic=[(1, 1.5), (11.5, 0.5)],
                 server=dict(kind=kind, T=5, C=1, prio=1))
    rows = rows_from_sim(r)
    rows[-1]['arr'] = [tq(1), tq(11.5)]
    save('ex6-' + kind, tikz(rows, r['H'], unit=0.62))
    log('== ex6', kind, segs_txt(r), {k: fmt(v) for k, v in r['ap_done'].items()},
        [(f[0], f[1], 'R=' + fmt(f[2] - f[3])) for f in r['finishes']])
ex6v = simulate([T(1, 4, 1), T(2, 8, 2)], 'RM', 20, aperiodic=[(1, 1.5), (11.5, 0.5)],
                server=dict(kind='polling', T=5, C=1, prio=1))
rows = rows_from_sim(ex6v)
for row in rows: row['segs'] = []
rows[-1]['arr'] = [tq(1), tq(11.5)]
save('ex6-vierge', tikz(rows, ex6v['H'], unit=0.62))

ex7 = lambda: [RJob('J1', 5, 1, [((), 0.5), (('A',), 1), ((), 0.5)]),
               RJob('J2', 3, 2, [((), 0.5), (('B',), 1), ((), 0.5)]),
               RJob('J3', 1, 3, [((), 0.5), (('A',), 1), ((), 0.5)]),
               RJob('J4', 0, 4, [((), 0.5), (('B',), 2), (('A', 'B'), 1), ((), 0.5)])]

def ceil_row(r, unit, nrows, row_h=1.15):
    y = -nrows * row_h
    L = [r'\node[anchor=east] at (-0.15,%.3f) {$\Pi^*(t)$};' % (y + 0.25)]
    prev = 'x'
    for t, c in enumerate(r['sysceil']):
        if c != prev:
            txt = r'$\Omega$' if c is None else '$P_%d$' % c
            L.append(r'\node[font=\scriptsize,anchor=west,note] at (%s,%.3f) {%s};' % ('%g' % (t / Q), y + 0.25, txt))
            L.append(r'\draw[note!40] (%s,%.3f) -- (%s,%.3f);' % ('%g' % (t / Q), y + 0.05, '%g' % (t / Q), y + 0.45))
            prev = c
    return '\n'.join(L)

vr = sim_res(ex7(), 'none', 11)
rows = rows_from_res(vr)
for row in rows: row['segs'] = []; row['blocked'] = []; row['notes'] = []
save('ex7-vierge', tikz(rows, vr['H'], unit=1.15))
for p in ('PIP', 'OCPP', 'ICPP'):
    r = sim_res(ex7(), p, 11)
    rows = rows_from_res(r)
    extra = ceil_row(r, 1.15, len(rows)) if p == 'OCPP' else ''
    save('ex7-' + p.lower(), tikz(rows, r['H'], unit=1.15, extra=extra))
    log('== ex7', p, segs_txt(r), [(j.name, fmt(j.finish)) for j in r['jobs']])

open(os.path.join(OUT, 'resultats.txt'), 'w').write('\n'.join(LOG) + '\n')
