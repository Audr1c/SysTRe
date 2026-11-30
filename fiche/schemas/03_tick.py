from drawio_lib import *
d = Diagram("03_tick")
K = 5.0           # px per ms
X0 = 92           # axis origin
L = 4.2 * 20 * K  # axis length
cases = [
    ("Cas 1 : charge variable", "18", "26",
     [(0, 6), (20, 24.1), (40, 50), (60, 63)], [4.1, 24.1 + 0.0, 50.0]),
    ("Cas 2 : appel juste avant un tick", "5", "20",
     [(0, 3), (20, 23), (40, 43), (60, 63)], [-0.0, 0.0, 0.0]),
    ("Cas 3 : charge supérieure à un tick", "42", "18",
     [(0, 3), (20, 25.1), (60, 63)], [0.0]),
]
# (isr bursts, [ready/arrow times]) as measured on the course figure
data = [
    dict(isr=[(0, 6), (20, 24.1), (40, 50), (60, 63)], dly=[4.1, 24.1 + 2.0, 50.0 + 0.0][:0]),
]
isr = {
    1: [(0, 6), (20, 24.1), (40, 50), (60, 63)],
    2: [(0, 3), (20, 23), (40, 43), (60, 63)],
    3: [(0, 3), (20, 45), (60, 63)],
}
dly = {1: [6, 24.1, 50], 2: [-0.0 + 19.0, 23 + 2.0, 43 + 2.0 + 0.0][:0] or [19, 25, 45], 3: [5, 45 + 2.0, 65]}
# delayed task = box of 2 ms ending where the red arrow is (arrow = end of box)
dly[1] = [8, 26.1, 52]
dly[2] = [20, 25, 45]
dly[3] = [5, 47, 65]
T12 = {1: ("18", "26"), 2: ("5", "20"), 3: ("42", "18")}
titles = {1: "Cas 1 : charge variable", 2: "Cas 2 : appel juste avant un tick",
          3: "Cas 3 : charge supérieure à un tick"}
X = lambda t: X0 + t * K
y = 14
for c in (1, 2, 3):
    d.text(X0, y, 230, 14, titles[c], fs=10, bold=True, align="left")
    d.text(X0 + 235, y, 150, 14, f"t<sub>1</sub> = {T12[c][0]} ms,&nbsp; t<sub>2</sub> = {T12[c][1]} ms",
           fs=9.5, color=P.INHERIT, bold=True, align="right")
    yi = y + 44           # ISR baseline
    yd = yi + 30          # delayed baseline
    d.text(0, yi - 16, X0 - 6, 24, "ISR tick +<br>tâches prio.", fs=8.5, align="right", color=darker(TASK[1], .8), bold=True)
    d.text(0, yd - 12, X0 - 6, 14, "tâche retardée", fs=8.5, align="right", color=darker(TASK[2], .8), bold=True)
    for yy in (yi, yd):
        d.arrow(X0, yy, X0 + L, yy, color=P.MUTED, sw=1)
    d.text(X0 + L + 2, yd - 6, 12, 12, "t", fs=9, italic=True)
    for s, e in isr[c]:
        d.box(X(s), yi - 14, (e - s) * K, 14, "", fill=TASK[1])
    for k in range(4):
        d.arrow(X(20 * k), yi, X(20 * k), yi - 24, color=P.INK, sw=1.4)
    for e in dly[c]:
        d.box(X(e - 2), yd - 14, 2 * K, 14, "", fill=TASK[2])
        d.arrow(X(e), yd - 14, X(e), yi + 4, color=P.BAD, sw=1.4)
    y = yd + 26
# legend
d.arrow(X0, y + 6, X0, y - 6, color=P.INK, sw=1.4)
d.text(X0 + 10, y - 8, 110, 14, "tick (période 20 ms)", fs=8.5, align="left")
d.arrow(X0 + 130, y + 6, X0 + 130, y - 6, color=P.BAD, sw=1.4)
d.text(X0 + 140, y - 8, 260, 14, "appel de <font face=\"IBM Plex Mono\">delay(1)</font>", fs=8.5, align="left")
y += 22
# ---- (b) drift chart
d.text(0, y, 300, 14, "Dérive cumulée selon l'appel utilisé", fs=10, bold=True, align="left")
cx, cy, cw, ch = 40, y + 34, 230, 78
d.arrow(cx, cy + ch, cx + cw + 10, cy + ch, color=P.INK, sw=1.2)
d.arrow(cx, cy + ch, cx, cy - 6, color=P.INK, sw=1.2)
d.text(cx + cw - 70, cy + ch + 2, 90, 12, "période k", fs=8.5, align="right")
d.text(cx + 6, cy - 12, 140, 12, "décalage cumulé (ms)", fs=8.5, align="left")
d.text(cx - 12, cy + ch + 1, 10, 12, "0", fs=8.5, color=P.MUTED)
# Same jitter draws for both calls (deterministic): each period wakes up
# 0..1 tick late. delay() adds C + jitter to every period, so it accumulates;
# delayUntil() wakes up at k*T + jitter, so the error stays inside one tick.
import random
rng = random.Random(7)
N = 14
jit = [rng.uniform(0.15, 1.0) for _ in range(N + 1)]
px = lambda k: cx + k * cw / N  # noqa: E731
band = 12                       # one tick of jitter, in px
acc, up, until = 0.0, [], []
for k in range(N + 1):
    acc += 0.25 + jit[k] if k else 0
    up.append((px(k), cy + ch - acc * (ch - 8) / 12.0))
    until.append((px(k), cy + ch - 2 - jit[k] * band))
# jitter band of delayUntil: bounded by one tick
d.box(cx, cy + ch - 2 - band, cw, band, "", fill=lighter(TASK[2], .8), stroke="none", rounded=False)
d.line(cx, cy + ch - 2 - band, cx + cw, cy + ch - 2 - band, color=TASK[2], sw=0.8, dashed=True)
for pts, col in ((up, TASK[1]), (until, TASK[2])):
    d.line(*pts[0], *pts[-1], color=col, sw=2, waypoints=pts[1:-1])
    for (x, yy) in pts:
        d.ellipse(x - 2.5, yy - 2.5, 5, 5, fill=col, stroke=darker(col), sw=0.8)
d.text(cx + cw - 104, cy + ch - 2 - band - 13, 100, 12, "gigue bornée à 1 tick", fs=8, color=darker(TASK[2], .8), align="right")
d.text(cx + cw + 8, up[-1][1] - 14, 210, 28, "<b>delay()</b> : la gigue s'additionne → dérive", fs=9, color=darker(TASK[1], .8), align="left")
d.text(cx + cw + 8, cy + ch - 26, 210, 28, "<b>delayUntil()</b> : gigue, mais pas de dérive", fs=9, color=darker(TASK[2], .8), align="left")
d.save()
