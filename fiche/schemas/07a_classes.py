from drawio_lib import *

d = Diagram("07a_classes")
x0, w = 46, 290
cls = [  # y, h, fill, text colour, inside text, side text
    (0, 36, "#9b5de5", "#ffffff", "<b>SCHED_DEADLINE</b> (EDF + CBS)",
     "tâches à échéance (noyau ≥ 3.14)"),
    (36, 82, "#e76f51", "#ffffff",
     "<b>SCHED_FIFO / SCHED_RR</b><br>priorité statique 1 à 99<br>(99 = la plus haute)",
     "<b>temps réel</b> : préemption stricte par priorité, pas de partage équitable"),
    (118, 50, "#2a9d8f", "#ffffff",
     "<b>SCHED_OTHER, SCHED_BATCH</b><br>priorité statique 0, <i>nice</i> de −20 à +19",
     "<b>temps partagé</b> : ordonnanceur équitable (CFS, puis EEVDF depuis le noyau 6.6)"),
    (168, 28, "#7f8c8d", "#ffffff", "<b>SCHED_IDLE</b>", "tâches de fond"),
]
for y, h, f, tc, t, side in cls:
    d.box(x0, y, w, h, t, fill=f, color=tc, fs=10, stroke=darker(f, .7), sw=1.5)
    d.text(x0 + w + 12, y, 220, h, side, fs=9, align="left")
d.arrow(24, 196, 24, 6, color=P.INK, sw=1.6)
d.text(0, 198, 48, 12, "+ prio.", fs=8, color=P.MUTED, bold=True)
d.text(x0 + 8, 202, 530, 24, "Une tâche d'une classe supérieure préempte <b>toujours</b> une tâche d'une classe inférieure. "
       "Le cours traite temps réel et temps partagé ; SCHED_DEADLINE est donné pour information.", fs=8, align="left")
d.save()
