from drawio_lib import *

d = Diagram("07d_latences")
x0, S = 190, 0.085
X = lambda v: x0 + v * S
data = [
    ("Temps partagé", "sans charge", 251, 1764, 999, 32, "#a9bdd3"),
    ("Temps partagé", "avec charge", 346, 4234, 1001, 78, "#4a6f94"),
    ("SCHED_FIFO 99", "sans charge", 987, 1013, 999, 1, "#7fd6bf"),
    ("SCHED_FIFO 99", "avec charge", 951, 1048, 1000, 5, "#12846b"),
]
d.text(X(1000) - 40, 0, 80, 12, "1000 µs (période)", fs=8, color=P.MUTED)
y = 18
for i, (n, c, mn, mx, mean, sd, col) in enumerate(data):
    yy = y + i * 40
    d.box(0, yy, 176, 32, f"<b>{n}</b><br><font style=\"font-size:9px\">{c}</font>", fill=P.BG_BAND, stroke="none",
          fs=10, align="left", extra="spacingLeft=6;")
    d.box(X(mn), yy + 12, max(X(mx) - X(mn), 4), 16, "", fill=col, stroke=darker(col, .7), sw=1)
    lab = f"[{mn}, {mx}]  σ = {sd}"
    if mx > 3000:
        d.text(X(mn) + 6, yy + 12, X(mx) - X(mn) - 8, 16, lab, fs=9, color="#ffffff", bold=True)
    else:
        d.text(X(mx) + 8, yy + 12, 130, 16, lab, fs=9, align="left", bold=True)
    d.text(X(mean) - 8, yy - 1, 16, 12, "▼", fs=8, color="#d99a00")
ya = y + 4 * 40
d.line(X(1000), 14, X(1000), ya - 4, color=P.INK, dashed=True, sw=1)
d.arrow(X(0), ya, X(4500) + 8, ya, color=P.INK, sw=1)
for v in range(0, 4501, 500):
    d.line(X(v), ya - 3, X(v), ya + 3, color=P.INK)
    d.text(X(v) - 16, ya + 3, 32, 12, str(v), fs=8, color=P.MUTED)
d.text(X(4500) + 10, ya - 6, 24, 12, "µs", fs=8, italic=True)
d.text(0, ya + 20, 550, 12, "barre = [min, max] mesuré · <font color='#d99a00'>▼</font> moyenne (≈ 1000 µs partout) · σ écart-type · foncé = avec charge · seul le <b>max</b> (pire cas) distingue le temps réel",
       fs=8, align="left")
d.save()
