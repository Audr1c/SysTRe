from drawio_lib import *
d = Diagram("05_concurrence")
W_ = "#ffffff"
# ---------------- (a) race condition
d.text(0, 0, 330, 14, "(a) accès concurrent non protégé : cpt++ interrompu", fs=10, bold=True, align="left")
d.text(300, 18, 290, 14, "cpt = 6 au lieu de 7 : une incrémentation perdue", fs=9, color=P.BAD, bold=True, align="right")
x0 = 96
yH, yB = 40, 80
for lab, sub, yy, col in (("tâche H", "haute", yH, TASK[1]), ("tâche B", "basse", yB, TASK[2])):
    d.text(0, yy + 2, 90, 14, lab, fs=9.5, bold=True, color=darker(col, .8), align="right")
    d.text(0, yy + 15, 90, 10, sub, fs=8, color=P.MUTED, align="right")
    d.arrow(x0, yy + 26, 592, yy + 26, color=P.MUTED, sw=1)
wB1, wH, wB2 = 104, 212, 160
d.box(x0, yB, wB1, 24, "r0 ← cpt (=5)", fill=TASK[2], fs=8, mono=True, color=W_, bold=True)
d.box(x0 + wB1, yH, wH, 24, "r0 ← cpt (=5) ; r0++ ; cpt ← r0 (=6)", fill=TASK[1], fs=8, mono=True, color=W_, bold=True)
d.box(x0 + wB1 + wH, yB, wB2, 24, "r0++ ; cpt ← r0 (=6)", fill=TASK[2], fs=8, mono=True, color=W_, bold=True)
d.arrow(x0 + wB1, yB, x0 + wB1, yH + 26, color=P.INK, sw=1.4)
d.text(x0 + wB1 + 7, yB - 12, 80, 12, "H préempte B", fs=8, color=P.MUTED, italic=True, align="left")
d.text(x0, yB + 32, 500, 12, "r0 est propre à chaque tâche (sauvé avec le contexte), mais cpt est partagé.", fs=8.5, color=P.MUTED, align="left")

# ---------------- (b) semaphores
y0 = 160
d.text(0, y0, 330, 14, "(b) les trois usages du sémaphore", fs=10, bold=True, align="left")
def task(x, y, t, col, txtcol=W_):
    st = ("ellipse;whiteSpace=wrap;html=1;fillColor=%s;strokeColor=%s;strokeWidth=1.2;fontFamily=%s;"
          "fontSize=9;fontStyle=1;fontColor=%s;" % (col, darker(col), FONT, txtcol))
    d._vertex(x, y, 36, 36, t, st)
def sem(x, y, w, h, t):
    d.box(x, y, w, h, t, fill=lighter(P.RESOURCE, .7), stroke=P.RESOURCE, fs=8.5)
def tag(x, y, t, w=22):
    d.box(x - w / 2, y - 6, w, 12, t, fill=W_, stroke="none", fs=8, mono=True)
yt = y0 + 28
# (a) mutex
task(0, yt, "T1", TASK[1]); task(0, yt + 92, "T2", TASK[2])
sem(86, yt + 40, 58, 40, "clé<br>S = 1")
d.box(166, yt + 46, 62, 28, "ressource", fill=TASK[5], fs=8.5, color=W_, bold=True)
d.line(32, yt + 32, 92, yt + 44, start="block", end="block")
d.text(44, yt + 16, 60, 11, "take/give", fs=8, mono=True)
d.line(32, yt + 100, 92, yt + 76, start="block", end="block")
d.text(44, yt + 100, 60, 11, "take/give", fs=8, mono=True)
d.arrow(144, yt + 60, 166, yt + 60)
# (b) synchro
bx = 240
task(bx, yt + 42, "ISR", STATE["ISR"])
sem(bx + 80, yt + 40, 62, 40, "drapeau<br>S = 0")
task(bx + 186, yt + 42, "T", TASK[1])
d.arrow(bx + 36, yt + 60, bx + 80, yt + 60)
d.text(bx + 36, yt + 46, 44, 11, "give", fs=8, mono=True)
d.arrow(bx + 142, yt + 60, bx + 186, yt + 60)
d.text(bx + 142, yt + 46, 44, 11, "take", fs=8, mono=True)
# (c) rendezvous
cx = 468
task(cx, yt, "T1", TASK[1]); task(cx, yt + 92, "T2", TASK[2])
sem(cx + 90, yt + 2, 56, 30, "S<sub>1</sub> = 0")
sem(cx + 90, yt + 100, 56, 30, "S<sub>2</sub> = 0")
d.arrow(cx + 36, yt + 10, cx + 90, yt + 10)
d.text(cx + 36, yt - 3, 54, 11, "give", fs=8, mono=True)
d.arrow(cx + 36, yt + 122, cx + 90, yt + 122)
d.text(cx + 36, yt + 126, 54, 11, "give", fs=8, mono=True)
d.arrow(cx + 94, yt + 32, cx + 32, yt + 94)
tag(cx + 80, yt + 43, "take")
d.arrow(cx + 94, yt + 100, cx + 32, yt + 38)
tag(cx + 80, yt + 89, "take")
# captions
cy = yt + 140
for x, w, t in ((0, 230, "(a) exclusion mutuelle<br>valeur initiale 1"), (230, 200, "(b) synchronisation<br>valeur initiale 0"),
                (448, 170, "(c) rendez-vous bilatéral<br>deux sémaphores à 0")):
    d.text(x, cy, w, 28, t, fs=9, bold=True)
d.save()
