import sys
from pathlib import Path; sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "cours" / "scripts"))
from sim import simulate, Task, Q
from drawio_lib import *

UNIT = 42
LW = 46


def seg_list(res, name):
    return [(s / Q, e / Q) for s, e, _ in res["segs"][name]]


def ready_gaps(res, name):
    """Pale bars: job released, not finished, not running."""
    run = seg_list(res, name)
    gaps = []
    rels = sorted(e[2] for e in res["events"] if e[0] == "rel" and e[1] == name)
    fins = {r: f for (n, k, f, r) in res["finishes"] if n == name}
    miss = {m[2] for m in res["misses"] if m[0] == name}
    for r in rels:
        if r in fins:
            end = fins[r]
        else:
            continue_end = None
            # unfinished job: ready until its deadline (abort) or horizon
            end = next((m for m in sorted(miss) if m > r), res["H"])
        t = r
        for s, e in sorted((int(s * Q), int(e * Q)) for s, e in run):
            if e <= r or s >= end:
                continue
            if s > t:
                gaps.append((t / Q, s / Q))
            t = max(t, e)
        if t < end:
            gaps.append((t / Q, end / Q))
    return gaps


def rows_for(res, tasks, labels):
    rows = []
    for i, tk in enumerate(tasks):
        n = tk.name
        rel = [e[2] / Q for e in res["events"] if e[0] == "rel" and e[1] == n]
        rel = [t for t in rel if t < res["H"] / Q]
        dl = [t + tk.T / Q for t in rel if t + tk.T / Q <= res["H"] / Q]
        miss = [m[2] / Q for m in res["misses"] if m[0] == n]
        rows.append(dict(label=labels[i], sub=f"T={tk.T // Q} C={tk.C // Q}", color=TASK[i + 1],
                         segs=[(s, e, "") for s, e in seg_list(res, n)],
                         ready=ready_gaps(res, n), releases=rel, deadlines=dl, misses=miss))
    return rows


def legend(d, x, y, items):
    """items: (kind, text); kind in 'hatch','miss','ready','dl','rel'"""
    for kind, txt in items:
        w = 8 + 5.2 * len(txt) + 24
        if kind == "ready":
            d.box(x, y + 1, 16, 9, "", fill=lighter(TASK[3], .75), stroke=lighter(TASK[3], .35))
        elif kind == "dl":
            d.arrow(x + 8, y, x + 8, y + 11, color=P.BAD)
        elif kind == "rel":
            d.arrow(x + 8, y + 11, x + 8, y, color=P.INK)
        elif kind == "miss":
            d.text(x, y - 2, 16, 14, "✘", fs=11, color=P.BAD, bold=True)
        d.text(x + 18, y - 1, w, 12, txt, fs=9, color=P.MUTED, align="left")
        x += w + 6


def fig(name, title, tasks, policy, H=12):
    res = simulate(tasks, policy, H)
    d = Diagram(name)
    rows = rows_for(res, tasks, [f"τ{i + 1}" for i in range(len(tasks))])
    y = chrono(d, 0, 34, rows, H, unit=UNIT, row_h=40, bar_h=20, label_w=LW, title=title)
    legend(d, LW, y - 4, [("rel", "réveil"), ("dl", "échéance"), ("ready", "prêt, préempté")]
           + ([("miss", "échéance manquée")] if res["misses"] else []))
    d.save()
    return res


tasks = [Task("τ1", 3, 1), Task("τ2", 4, 2), Task("τ3", 6, 1)]
r = fig("08a_rm_echeance_manquee", "RM : τ3 (la moins prioritaire) rate son échéance", tasks, "RM")
print("RM misses", [(a, b, c / Q) for a, b, c in r["misses"]])
r = fig("08b_edf_ordonnancable", "EDF, même jeu : toutes les échéances tenues (U = 1)", tasks, "EDF")
print("EDF misses", r["misses"])
for n in ("τ1", "τ2", "τ3"):
    print(n, seg_list(r, n))

# ------------------------------------------------------------ 08c deferrable server
H = 12
tasks = [Task("τ1", 6, 1), Task("τ2", 12, 3)]
srv = dict(kind="deferrable", T=4, C=2, prio=0)
aper = [(1, 1), (5, 3)]
res = simulate(tasks, "FP", H, aperiodic=aper, server=srv)
print("DS misses", res["misses"], "ap_done", {k: v / Q for k, v in res["ap_done"].items()})
for n in ("S", "τ1", "τ2"):
    print(n, seg_list(res, n))
# budget at each integer time (start of unit)
run_S = {int(s) + k for s, e in seg_list(res, "S") for k in range(int(e - s))}
budget, bud = 0, []
for t in range(H):
    if t % 4 == 0:
        budget = 2
    bud.append(budget)
    if t in run_S:
        budget -= 1
print("budget", bud)

d = Diagram("08c_serveur_ajournable")
# S row: segments labelled by request
lab = []
for s, e in seg_list(res, "S"):
    lab.append((s, e, "A1" if s < 5 else "A2"))
rowS = dict(label="τS", sub="T=4 C=2", color=TASK["S"], segs=lab,
            releases=[0, 4, 8])
rows = [rowS] + rows_for(res, tasks, ["τ1", "τ2"])[0:0]
t_rows = rows_for(res, tasks, ["τ1", "τ2"])
# tau1/tau2 colours: tau1 orange, tau2 teal (already via TASK[i+1])
rows = [rowS] + t_rows
y = chrono(d, 0, 34, rows, H, unit=UNIT, row_h=40, bar_h=20, label_w=LW,
           title="Serveur ajournable : budget conservé jusqu'à la fin de la période")
X = lambda t: LW + t * UNIT
# aperiodic arrivals (blue-ish arrow on S row)
base = 34 + 40 - 6
for t, txt in [(1, "A1 (C=1)"), (5, "A2 (C=3)")]:
    d.arrow(X(t), base + 1, X(t), base - 20 - 10, color=darker(TASK["S"], .75), sw=2)
    d.text(X(t) + 3, base - 36, 60, 12, txt, fs=9, color=darker(TASK["S"], .75), bold=True, align="left")
# budget row
yb = y - 4
d.text(0, yb, LW, 12, "budget", fs=9, color=P.MUTED, align="left")
for t in range(H):
    c = bud[t]
    d.text(X(t), yb, UNIT, 12, str(c), fs=10, bold=True,
           color=darker(TASK["S"], .75) if c else P.BAD)
legend(d, LW, yb + 18, [("rel", "réveil"), ("dl", "échéance"), ("ready", "prêt, préempté")])
d.text(LW + 330, yb + 17, 230, 12, "flèche bleue : arrivée d'une requête apériodique", fs=9, color=P.MUTED,
       align="left")
d.save()
