from drawio_lib import *

d = Diagram("04_executif")
x0, U = 24, 32
X = lambda t: x0 + t * U
FR = [  # (task, start offset within frame, C)
    [("A", 1), ("B", 1.5), ("D", 1)],
    [("A", 1), ("C", 2)],
    [("A", 1), ("B", 1.5)],
    [("A", 1)],
]
COL = {"A": TASK[1], "B": TASK[2], "C": TASK[3], "D": TASK[4]}
load = ["3,5", "3", "2,5", "1"]

d.text(X(0), 0, 330, 14, "↓ interruption du timer = début de chaque trame", fs=9, align="left", color=P.MUTED)
d.brace(X(0), X(4), 40, "trame mineure f = 4", fs=10, color=P.INK)
yb, hb = 70, 40
for k in range(4):
    d.box(X(4 * k), yb, 4 * U, hb, "", fill=P.BG_BAND, stroke=P.INK, rounded=False, sw=1)
    t = 4 * k
    for n, c in FR[k]:
        d.box(X(t) + 0.5, yb + 7, c * U - 1, hb - 14, n, fill=COL[n], bold=True, fs=11,
              color=P.INK if n == "C" else "#ffffff", stroke=darker(COL[n]))
        t += c
    d.text(X(4 * k), yb + hb + 2, 4 * U, 13, f"<b>trame {k}</b> · charge {load[k]} / 4", fs=9)
for k in range(5):
    d.arrow(X(4 * k), 52, X(4 * k), yb - 1, color=P.INK, sw=1.6)
    d.line(X(4 * k), yb + hb + 14, X(4 * k), 186, color=P.MUTED, sw=0.7, dashed=True)

# A's windows (activation up, deadline = red tick)
for j in range(4):
    y = 150 + 15 * (j % 2)
    r = 4 * j
    d.line(X(r), y, X(r + 4), y, color=P.BAD, sw=1.8)
    d.line(X(r + 4), y - 5, X(r + 4), y + 5, color=P.BAD, sw=1.8)
    d.arrow(X(r), y + 7, X(r), y - 8, color=P.INK, sw=1.4)
    d.text(X(r) + 4, y - 14, 70, 12, f"A, {j + 1}{'er' if j == 0 else 'e'} job", fs=8, align="left",
           color=P.BAD, bold=True)
ya = 186
d.arrow(X(0), ya, X(16) + 14, ya, color=P.INK, sw=1)
for k in range(5):
    d.line(X(4 * k), ya - 3, X(4 * k), ya + 3, color=P.INK)
    d.text(X(4 * k) - 12, ya + 3, 24, 12, str(4 * k), fs=9, color=P.MUTED)
d.text(X(16) + 16, ya - 8, 12, 14, "t", fs=10, italic=True)
d.brace(X(0), X(16), 214, "cycle majeur H = ppcm(4, 8, 16) = 16", fs=10, above=False)
d.text(x0, 238, 530, 13,
       "A : T=4, C=1 · B : T=8, C=1,5 · C, D : T=16, C=2 et 1 · <font color=\"#c0392b\"><b>fenêtres de A</b></font> : activation ↑, échéance | rouge",
       fs=8, align="left")
d.box(x0, 256, 528, 22, "void (*table[4][4])(void) = { {A, B, D, NULL}, {A, C, NULL}, {A, B, NULL}, {A, NULL} };",
      fill="#f6f2e4", stroke=P.MUTED, mono=True, fs=8, sw=0.8)
d.save()
