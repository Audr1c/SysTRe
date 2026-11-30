import math
from drawio_lib import *

d = Diagram("06_interblocage")
RW, RH, R = 62, 28, 18          # resource box, task circle radius
TY_RES, TY_TASK = 52, 150
GOLD = "#f5b041"
TC = {"A": TASK[1], "J": TASK[2], "M": TASK[3]}


def circle(x, y, w, fill, text, color, sw):
    d._vertex(x, y, w, w, text, f"ellipse;whiteSpace=wrap;html=1;fillColor={fill};strokeColor={darker(fill)};"
              f"strokeWidth={sw};fontFamily={FONT};fontSize=12;fontStyle=1;fontColor={color};")


def scenario(ox, alloc, wait, cycle, title, sub):
    cx = {"SPI": ox + 40, "MEM": ox + 140, "SD": ox + 240}
    tx = {"A": cx["SPI"], "J": cx["MEM"], "M": cx["SD"]}
    if cycle:
        d.box(ox - 8, 28, 296, 168, "", fill=lighter(P.BAD, .93), stroke=P.BAD, dashed=True, sw=1)
    for r, x in cx.items():
        d.box(x - RW / 2, TY_RES, RW, RH, r, fill=lighter(GOLD, .55), stroke=GOLD, bold=True, fs=11, sw=2)
    sw = 2.4 if cycle else 1.6
    sgn = lambda v: (v > 0) - (v < 0)
    for r, t in alloc:        # resource -> task, solid blue
        dx = tx[t] - cx[r]
        x1, y1 = cx[r] + 20 * sgn(dx), TY_RES + RH
        if dx == 0:
            d.arrow(x1, y1, x1, TY_TASK - R, color=P.INHERIT, sw=sw)
        else:
            a = math.atan2(TY_TASK - y1, tx[t] - x1)
            d.arrow(x1, y1, tx[t] - R * math.cos(a), TY_TASK - R * math.sin(a), color=P.INHERIT, sw=sw)
    for t, r in wait:         # task -> resource, dashed red
        dx = cx[r] - tx[t]
        tgt = (cx[r] - 20 * sgn(dx), TY_RES + RH + 1)
        c = (tx[t], TY_TASK)
        a = math.atan2(tgt[1] - c[1], tgt[0] - c[0])
        d.arrow(c[0] + R * math.cos(a), c[1] + R * math.sin(a), tgt[0], tgt[1], color=P.BAD, sw=sw,
                dashed=True)
    for t, x in tx.items():
        circle(x - R, TY_TASK - R, 2 * R, TC[t], t, P.INK if t == "M" else "#ffffff", 2 if cycle else 1.2)
    d.text(ox - 8, 202, 296, 15, title, fs=10, bold=True, color=P.BAD if cycle else "#1e8449")
    d.text(ox - 8, 217, 296, 28, sub, fs=9)


scenario(0, [("SPI", "A"), ("MEM", "J"), ("SD", "M")], [("A", "MEM"), ("J", "SD"), ("M", "SPI")], True,
         "scénario 1 : cycle = <font color=\"#c0392b\">interblocage</font>",
         "A →<b>MEM</b>→ J →<b>SD</b>→ M →<b>SPI</b>→ A")
scenario(300, [("SPI", "A"), ("MEM", "A"), ("SD", "M")], [("J", "MEM"), ("M", "SPI")], False,
         "scénario 2 : pas de cycle",
         "A finira et libérera SPI et MEM")
# legend
d.line(150, 11, 180, 11, color=P.INHERIT, sw=1.6, end="block")
d.text(184, 4, 90, 14, "allouée à", fs=9, align="left")
d.line(290, 11, 320, 11, color=P.BAD, sw=1.6, end="block", dashed=True)
d.text(324, 4, 60, 14, "attend", fs=9, align="left")
d.text(388, 4, 160, 14, "▭ ressource   ● tâche", fs=9, align="left", color=P.MUTED)
d.save()
