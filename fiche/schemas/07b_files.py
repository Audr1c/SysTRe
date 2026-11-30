from drawio_lib import *

d = Diagram("07b_files")
RT, OT, ID = TASK[1], TASK[2], "#7f8c8d"
LAV = "#e6e0f0"
GOLD = "#ffb703"
x0, LW, BX, BW, BH, RH = 22, 96, 140, 84, 34, 42
rows = [  # label, tasks [(name, sub, colour)], note
    ("temps réel prio 90", [], "file vide (T8 est bloqué)"),
    ("temps réel prio 80", [("T1", "SCHED_FIFO 80", RT)], "FIFO : pas de quantum, garde le CPU"),
    ("temps réel prio 50", [("T2", "SCHED_RR 50", RT), ("T3", "SCHED_RR 50", RT)],
     "RR : fin de quantum → T2 en fin de file"),
    ("SCHED_OTHER", [("T4", "OTHER, nice −5", OT), ("T5", "OTHER, nice 0", OT), ("T6", "OTHER, nice +10", OT)],
     "partage pondéré par nice ; n'élit rien tant qu'une file RT est non vide"),
    ("SCHED_IDLE", [("T7", "SCHED_IDLE", ID)], "tourne seulement si tout le reste est vide"),
]
y = 0
d.arrow(10, 5 * RH - 2, 10, 4, color=P.INK, sw=1.4)
for i, (lab, ts, note) in enumerate(rows):
    d.box(x0, y, 560 - x0, RH - 3, "", fill=P.BG_BAND, stroke="none", sw=0)
    d.text(x0 + 4, y, LW, RH - 3, lab, fs=9, align="left", bold=True)
    d.text(BX - 40, y, 38, RH - 3, "tête →", fs=8, color=P.MUTED, align="right")
    if not ts:
        d.text(BX, y, 40, RH - 3, "∅", fs=14, color=P.MUTED, align="left")
    for k, (n, sub, c) in enumerate(ts):
        run = (n == "T1")
        bx = BX + k * (BW + 6)
        if run:
            d.box(bx - 3, y + 1, BW + 6, BH + 4, "", fill=GOLD, stroke=GOLD, sw=1)
        d.box(bx, y + 3, BW, BH - 2, f"<b>{n}{'  ▶ CPU' if run else ''}</b><br><font style=\"font-size:8px\">{sub}</font>",
              fill=c, color="#ffffff", fs=10, stroke=darker(c), sw=1.2)
    if lab == "SCHED_OTHER" or True:
        d.text(BX + 3 * (BW + 6) + 4 if ts and len(ts) == 3 else BX + 3 * (BW + 6) + 4, y, 560 - (BX + 3 * (BW + 6) + 4),
               RH - 3, note, fs=8, align="left", color=P.MUTED)
    y += RH
y += 6
d.box(x0, y, 560 - x0, RH - 3, "", fill=LAV, stroke="none", sw=0)
d.text(x0 + 4, y, LW, RH - 3, "Bloqués", fs=9, align="left", bold=True)
d.box(BX, y + 3, BW, BH - 2, "<b>T8</b><br><font style=\"font-size:8px\">SCHED_FIFO 90</font>", fill=RT, color="#ffffff", fs=10,
      stroke=darker(RT), dashed=True, sw=1.4)
d.text(BX + BW + 10, y, 300, RH - 3, "attend une E/S ; au réveil → <b>fin</b> de la file de prio 90 (et préempte T1)",
       fs=8, align="left", color=P.MUTED)
y += RH + 4
d.box(x0, y, 560 - x0, 26, "Règle : le CPU va à la <b>tête</b> de la classe <b>la plus prioritaire non vide</b> (ici T1, prio 80)",
      fill="#fff4d6", stroke=GOLD, fs=10, sw=1.5)
d.save()
