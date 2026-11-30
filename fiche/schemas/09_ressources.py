import sys
from pathlib import Path; sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "cours" / "scripts"))
from sim import RJob, sim_res, Q
from drawio_lib import *

LW = 46


def build_rows(res, jobs, colors, subs, H):
    rows = []
    for j in jobs:
        n = j.name
        segs = [(s / Q, e / Q, l or "") for s, e, l in res["segs"][n]]
        blk = [(s / Q, e / Q) for s, e, _ in res["blocked"][n]]
        fin = max(e for _, e, _ in segs)
        occ = sorted([(s, e) for s, e, _ in segs] + blk)
        ready, t = [], j.r / Q
        for s, e in occ:
            if s > t:
                ready.append((t, s))
            t = max(t, e)
        if t < fin:
            ready.append((t, fin))
        notes, prev = [], None
        for tt, p in res["prio"][n]:
            if p != j.prio and p != prev:
                notes.append((tt / Q, f"→ P{p}"))
            prev = p
        rows.append(dict(label=n, sub=subs[n], color=colors[n], segs=segs, blocked=blk, ready=ready,
                         releases=[j.r / Q], notes=notes))
    return rows


def sys_row(d, y, res, unit, H):
    d.text(0, y, LW, 12, "Π sys.", fs=9, color=P.MUTED, align="left")
    prev = "?"
    for t in range(H):
        c = res["sysceil"][t * Q]
        txt = "–" if c is None else f"P{c}"
        if txt != prev:
            d.text(LW + t * unit + 3, y, 30, 12, txt, fs=9, color=P.INHERIT, bold=True, align="left")
        prev = txt


def legend(d, x, y, items):
    for kind, txt in items:
        w = 5.0 * len(txt) + 24
        if kind == "hatch":
            d.box(x, y + 1, 16, 9, "", fill="none", stroke="none", hatch=P.BAD, rounded=False)
        elif kind == "ready":
            d.box(x, y + 1, 16, 9, "", fill=lighter(TASK[3], .75), stroke=lighter(TASK[3], .35))
        elif kind == "inh":
            d.text(x - 2, y - 1, 24, 12, "→ P1", fs=8, color=P.INHERIT, bold=True)
        elif kind == "rel":
            d.arrow(x + 8, y + 11, x + 8, y, color=P.INK)
        d.text(x + 24, y - 1, w, 12, txt, fs=9, color=P.MUTED, align="left")
        x += w + 26


def note(d, x, y, w, txt, color=P.BAD, bold=True):
    d.text(x, y, w, 11, txt, fs=9, color=color, bold=bold)


# ================================================== 09a priority inversion
def inv():
    return [RJob("J1", 1, 1, [((), 1), ({"S"}, 1), ((), 1)]),
            RJob("J2", 2, 2, [((), 3)]),
            RJob("J3", 0, 3, [({"S"}, 2), ((), 1)])]


COL3 = {"J1": TASK[1], "J2": TASK[2], "J3": TASK[3]}
SUB3 = {"J1": "prio P1", "J2": "prio P2", "J3": "prio P3"}
d = Diagram("09a_inversion_priorite")
U = 50
H = 9
y = 34
for proto, title, bl, tx in [("NONE", "Sans protocole : inversion de priorité (J2 passe devant J1)", (2, 6), "J1 bloqué 4 u."),
                              ("PIP", "PIP : J3 hérite de P1, J2 ne peut plus s'intercaler", (2, 3), "bloqué 1 u.")]:
    jobs = inv()
    res = sim_res(jobs, proto, H)
    rows = build_rows(res, jobs, COL3, SUB3, H)
    y0 = y
    y = chrono(d, 0, y0, rows, H, unit=U, row_h=36, bar_h=20, label_w=LW, title=title)
    xa, xb = LW + bl[0] * U, LW + bl[1] * U
    note(d, xa, y0 + 6, xb - xa, tx)
    y += 22
legend(d, LW, y - 10, [("rel", "réveil"), ("hatch", "bloqué"), ("ready", "prêt, préempté"),
                       ("inh", "priorité héritée")])
d.save()

# ================================================== 09b PIP / OCPP / ICPP
def opp():
    return [RJob("J1", 2, 1, [((), 1), ({"S2"}, 1), ({"S1", "S2"}, 1), ((), 1)]),
            RJob("J2", 0, 2, [((), 1), ({"S1"}, 1), ({"S1", "S2"}, 1), ((), 1)])]


COL2 = {"J1": TASK[1], "J2": TASK[2]}
SUB2 = {"J1": "prio P1", "J2": "prio P2"}
d = Diagram("09b_pip_ocpp_icpp")
U = 56
H = 8
y = 34
for proto, title in [("PIP", "PIP : interblocage à t = 4 (J1 attend S1, J2 attend S2)"),
                     ("OCPP", "OCPP : J1 bloqué dès t = 3 (plafond de S1 = P1), pas d'interblocage"),
                     ("ICPP", "ICPP : J2 monte à P1 dès qu'il prend S1, J1 attend son tour")]:
    jobs = opp()
    res = sim_res(jobs, proto, H)
    rows = build_rows(res, jobs, COL2, SUB2, H)
    y0 = y
    if proto == "PIP":
        rows[1]["notes"].append((4, "→ P1"))
    y = chrono(d, 0, y0, rows, H, unit=U, row_h=36, bar_h=20, label_w=LW, title=title)
    if proto == "PIP":
        d.text(LW + 4.1 * U, y0 + 8, 3.8 * U, 12, "interblocage : plus rien ne s'exécute", fs=9, color=P.BAD, bold=True)
        y += 4
    else:
        sys_row(d, y - 2, res, U, H)
        y += 14
    y += 22
legend(d, LW, y - 14, [("rel", "réveil"), ("hatch", "bloqué"), ("inh", "priorité héritée / plafond")])
d.text(LW, y + 2, 520, 12, "J2 (P2) : S1 puis S1,S2 imbriqué · J1 (P1) : S2 puis S1,S2 · plafonds : C(S1) = C(S2) = P1",
       fs=9, color=P.MUTED, align="left")
d.save()
