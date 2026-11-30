from drawio_lib import *

d = Diagram("04b_arinc653")
x0, U = 40, 26
X = lambda t: x0 + t * U
PC = {"P1": "#457b9d", "P2": TASK[5], "P3": "#f4a261", "R": "#d5d8dc"}
W = [(0, 5, "P1"), (5, 10, "P2"), (10, 12, "P1"), (12, 13, "P2"), (13, 17, "P3"), (17, 20, "R")]

d.brace(X(0), X(20), 36, "trame majeure MAF = 20 ms, rejouée indéfiniment", fs=10)
y1, h = 46, 34
d.text(0, y1, x0 - 4, h, "<b>Partitions</b>", fs=8, align="right")
for a, b, p in W:
    lab = "réserve" if p == "R" else p
    d.box(X(a), y1, (b - a) * U, h, lab, fill=PC[p], bold=True, fs=11 if b - a > 1 else 9,
          color=P.INK if p in ("P3", "R") else "#ffffff", stroke=darker(PC[p]), rounded=False, sw=1)
ya = y1 + h + 3
d.arrow(X(0), ya, X(20) + 12, ya, color=P.INK, sw=1)
for t in (0, 5, 10, 12, 13, 17, 20):
    d.line(X(t), ya - 3, X(t), ya + 3, color=P.INK)
    d.text(X(t) - 12, ya + 3, 24, 12, str(t), fs=9, color=P.MUTED)
d.text(X(20) + 14, ya - 8, 20, 14, "ms", fs=9, italic=True)

# P1 row
y2, h2 = 140, 30
d.text(0, y2, x0 - 4, h2, "<b>P1</b><br>ses tâches", fs=9, align="right")
for t in range(20):
    inwin = any(a <= t < b and p == "P1" for a, b, p in W)
    d.box(X(t), y2, U, h2, "", fill=lighter(PC["P1"], .8) if inwin else "#f4f4f4",
          stroke=P.MUTED, rounded=False, sw=0.5)
d.box(X(0), y2, 5 * U, h2, "", fill="none", stroke=PC["P1"], rounded=False, sw=1.6)
d.box(X(10), y2, 2 * U, h2, "", fill="none", stroke=PC["P1"], rounded=False, sw=1.6)
for a, b, n, c in [(0, 2, "τa", TASK[1]), (2, 5, "τb", TASK[2]), (10, 12, "τa", TASK[1])]:
    d.box(X(a) + 1, y2 + 3, (b - a) * U - 2, h2 - 6, n, fill=c, bold=True, fs=10, color="#ffffff", stroke=darker(c))
# guides from windows of P1 down to P1 row
for t in (0, 5, 10, 12):
    d.line(X(t), y1 + h + 17, X(t), y2, color=PC["P1"], sw=0.8, dashed=True)
# activations
for t, n, c, dx in [(0, "τa", TASK[1], 0), (0, "τb", TASK[2], 9), (10, "τa", TASK[1], 0)]:
    d.arrow(X(t) + dx, y2 - 2, X(t) + dx, y2 - 22, color=c, sw=1.8)
    lx = X(t) - 18 if n == "τa" and t == 0 else X(t) + dx + 2
    d.text(lx, y2 - 36, 16, 12, n, fs=9, bold=True, color=darker(c, .8), align="left")
d.text(X(11) + 6, y2 - 22, 190, 12, "↑ activations des tâches de P1 (τa : T=10, τb : T=20)", fs=8, align="left", color=P.MUTED)
# bound bracket: longest wait 12 -> 20
yb = y2 + h2 + 14
d.brace(X(12), X(20), yb, "", color=P.INHERIT)
d.line(X(12), yb, X(20), yb, color=P.INHERIT, sw=1.6, start="block", end="block")
d.text(X(20) + 30 - 330, yb + 4, 330, 14, "pire attente entre deux fenêtres de P1 = 8 ms → réponse bornée",
       fs=8, bold=True, color=P.INHERIT, align="right")
d.brace(X(5), X(10), yb, "", color=P.MUTED)
d.text(X(5), yb + 4, 5 * U, 12, "5 ms", fs=8, color=P.MUTED)
d.text(x0, yb + 28, 540, 13,
       "P1 : 7 ms (demande 7) · P2 : 6 ms · P3 : 4 ms · réserve 3 ms · 5 fenêtres · dans sa fenêtre, chaque partition ordonnance ses propres tâches (RM)",
       fs=8, align="left")
d.save()
