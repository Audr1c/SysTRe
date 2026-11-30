from drawio_lib import *

d = Diagram("07c_rt_throttling")
x0, W = 10, 540
RTc, NR = TASK[1], TASK[2]
d.text(x0, 0, W, 16, "<b>1 seconde</b> (sched_rt_period_us = 1 000 000)", fs=11, align="left")
w1 = W * 0.95
d.box(x0, 24, w1, 40, "<b>SCHED_FIFO / SCHED_RR : au plus 950 ms</b>", fill=RTc, color="#ffffff", fs=11,
      stroke=darker(RTc), rounded=False)
d.box(x0 + w1, 24, W - w1, 40, "", fill=NR, stroke=darker(NR), rounded=False)
d.text(x0 + W - 260, 82, 260, 14, "<b>5 % (50 ms) non temps réel</b>", fs=9, color=darker(NR, .8), align="right")
for t, lab, al in [(x0, "0", "left"), (x0 + w1, "950 ms", "center"), (x0 + W, "1 s", "right")]:
    d.line(t, 64, t, 70, color=P.INK)
d.text(x0 - 4, 68, 30, 14, "0", fs=8, color=P.MUTED, align="left")
d.text(x0 + w1 - 24, 68, 48, 12, "950 ms", fs=8, color=P.MUTED)
d.text(x0 + W - 30, 68, 34, 12, "1 s", fs=8, color=P.MUTED, align="right")
d.box(x0 + 70, 104, 400, 22, "/proc/sys/kernel/sched_rt_runtime_us = 950000", fill="#f6f2e4", stroke=P.MUTED,
      mono=True, fs=9, sw=0.8)
d.text(x0, 134, W, 14, "garde-fou : une tâche temps réel en boucle ne peut pas bloquer tout le système", fs=8, color=P.MUTED, align="left")
d.save()
