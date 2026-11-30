from drawio_lib import *
d = Diagram("02_interruption")
C = dict(B=TASK[2], A=TASK[1], mask=P.MASKED, save="#f4d35e", enter="#ee964b", isr="#e85d75",
         exit="#ee964b", rest="#f4d35e")
LIGHT = {"B", "A", "isr"}
BH = 34

def row(y, title, segs, rep_to, ret_from_to=None, note=None):
    d.text(0, y - 62, 200, 14, title, fs=11, bold=True, align="left")
    x, pos = 0, {}
    for key, lab, w in segs:
        pos[key] = (x, x + w)
        d.box(x, y, w, BH, lab, fill=C[key.rstrip("12")], fs=8.5, rounded=True,
              color="#ffffff" if key.rstrip("12") in LIGHT else P.INK, bold=key.rstrip("12") in ("B", "A"))
        x += w
    xm0, xm1 = pos["mask"]
    d.brace(xm0, pos[rep_to][1] if False else pos[rep_to][0], y - 34, "réponse", color=P.INK)
    d.brace(xm0, xm1, y - 8, "latence", color=P.INK)
    d.arrow(xm0, y + BH + 30, xm0, y + BH + 1, color=P.BAD, sw=1.6)
    d.text(xm0 - 45, y + BH + 31, 90, 12, "requête d'IT", fs=8.5, color=P.BAD)
    a, b = ret_from_to
    d.brace(pos[a][0], pos[b][1], y + BH + 6, "retour", above=False)
    if note:
        nx, ny, nw, txt = note
        d.text(nx, ny, nw, 36, txt, fs=8.5, align="left", color=P.INK)
    return pos

# (a) preemptive
ya = 80
row(ya, "(a) noyau préemptif",
    [("B1", "tâche B", 52), ("mask", "IT<br>masquées", 78), ("save", "sauv.<br>ctx", 52),
     ("enter", "OSIntEnter<br>(entrée noyau)", 78), ("isr", "code utile<br>de l'ISR", 100),
     ("exit", "OSIntExit<br>(ordonnanceur)", 84), ("rest", "rest.<br>ctx", 50), ("A", "tâche A", 52)],
    "isr", ("exit", "rest"))
d.text(440, ya + BH + 22, 150, 30, "A (prio. haute) a été rendue prête par l'ISR", fs=8.5, align="left")
# (b) non preemptive
yb = 252
row(yb, "(b) noyau non préemptif",
    [("B1", "tâche B", 52), ("mask", "IT<br>masquées", 78), ("save", "sauv.<br>ctx", 52),
     ("isr", "code utile<br>de l'ISR", 100), ("rest", "rest.<br>ctx", 50), ("B2", "tâche B", 52)],
    "isr", ("rest", "rest"))
d.text(400, yb + 2, 190, 36, "retour toujours à la tâche interrompue : pas d'appel à l'ordonnanceur ; A attendra que B rende la main",
       fs=8.5, align="left")
d.save()
