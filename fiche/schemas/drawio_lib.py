"""Shared building blocks for the SysTRe cheat-sheet diagrams (draw.io).

Every diagram script imports this module so that all figures share one
palette, one font, one stroke width and one corner radius.

Usage in a diagram script:
    from drawio_lib import Diagram, P, chrono
    d = Diagram("rm")
    ...
    d.save()          # writes rm.drawio, then exports rm.pdf and rm.png
"""
import html
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
FONT = "IBM Plex Sans"
MONO = "IBM Plex Mono"

# ---------------------------------------------------------------- palette
# Task colours come from the games (chrono_ordo.py) and are the SAME on every
# diagram: tau1 is always orange-red, tau2 always teal, etc.
TASK = {
    1: "#e76f51",  # tau1 orange-red
    2: "#2a9d8f",  # tau2 teal
    3: "#e9c46a",  # tau3 yellow
    4: "#9b5de5",  # tau4 purple
    5: "#8ab17d",  # tau5 sage
    "S": "#457b9d",  # server / aperiodic
}
# Task states (traffic light, from etats_taches.py)
STATE = {
    "DORMANT": "#95a5a6",
    "READY": "#f39c12",
    "RUNNING": "#27ae60",
    "WAITING": "#c0392b",
    "ISR": "#8e44ad",
}


class P:
    """Semantic colours shared by games and course."""
    BAD = "#c0392b"        # deadline, miss, blocked, 'waits for'
    INHERIT = "#1f5fbf"    # priority inheritance note '-> P1', 'allocated to'
    ISR = "#8e44ad"
    KERNEL = "#7f8c8d"     # kernel / masked IT / overhead
    MASKED = "#bdc3c7"
    INK = "#222222"        # text and axes
    MUTED = "#7f8c8d"      # secondary text, grid
    BG_BAND = "#f3f1ea"    # light band behind rows (from the games)
    RESOURCE = "#f5b041"   # resources / semaphores boxes (stroke)


def darker(hex_color: str, f: float = 0.65) -> str:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return "#{:02x}{:02x}{:02x}".format(int(r * f), int(g * f), int(b * f))


def lighter(hex_color: str, f: float = 0.55) -> str:
    """Mix with white (f = share of white)."""
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return "#{:02x}{:02x}{:02x}".format(*(int(c + (255 - c) * f) for c in (r, g, b)))


# ---------------------------------------------------------------- styles
STROKE = 1.2
ARC = 12          # corner radius (percent), "less brick than the games"
FS = 11           # default font size (pt in draw.io = px at 100 %)


def _style(**kw) -> str:
    return ";".join(f"{k}={v}" for k, v in kw.items()) + ";"


class Diagram:
    def __init__(self, name: str):
        self.name = name
        self.cells = []
        self._n = 2

    def _id(self) -> str:
        self._n += 1
        return f"c{self._n}"

    # -- primitives ------------------------------------------------------
    def box(self, x, y, w, h, text="", fill="#ffffff", stroke=None, *, rounded=True,
            fs=FS, bold=False, color=P.INK, mono=False, dashed=False, hatch=False,
            sw=STROKE, align="center", valign="middle", opacity=100, extra=""):
        st = dict(rounded=1 if rounded else 0, arcSize=ARC, whiteSpace="wrap", html=1,
                  fillColor=fill, strokeColor=stroke or darker(fill) if fill != "none" else (stroke or P.INK),
                  strokeWidth=sw, fontFamily=MONO if mono else FONT, fontSize=fs,
                  fontColor=color, fontStyle=1 if bold else 0, align=align,
                  verticalAlign=valign, opacity=opacity)
        if dashed:
            st["dashed"] = 1
        if hatch:
            st.update(fillStyle="hatch", fillColor=hatch if isinstance(hatch, str) else P.BAD,
                      fillWeight=1.5, hachureGap=5, sketch=1, curveFitting=1, jiggle=0)
        if stroke == "none":
            st["strokeColor"] = "none"
        self._vertex(x, y, w, h, text, _style(**st) + extra)

    def ellipse(self, x, y, w, h, text="", fill="#ffffff", stroke=None, fs=FS, bold=True,
                color="#ffffff", sw=STROKE):
        st = _style(shape="ellipse", perimeter="ellipsePerimeter", whiteSpace="wrap", html=1, fillColor=fill,
                    strokeColor=stroke or darker(fill), strokeWidth=sw, fontFamily=FONT,
                    fontSize=fs, fontStyle=1 if bold else 0, fontColor=color)
        self._vertex(x, y, w, h, text, st)

    def text(self, x, y, w, h, text, fs=FS, color=P.INK, bold=False, italic=False,
             align="center", valign="middle", mono=False):
        style = (1 if bold else 0) | (2 if italic else 0)
        st = _style(text=1, html=1, whiteSpace="wrap", fillColor="none", strokeColor="none",
                    fontFamily=MONO if mono else FONT, fontSize=fs, fontColor=color,
                    fontStyle=style, align=align, verticalAlign=valign, spacing=0)
        self._vertex(x, y, w, h, text, st)

    def line(self, x1, y1, x2, y2, color=P.INK, sw=STROKE, dashed=False, end="none",
             start="none", label="", fs=FS - 1, curved=False, waypoints=(), head=4):
        st = dict(html=1, endArrow=end, startArrow=start, endFill=1, startFill=1,
                  endSize=head, startSize=head,
                  strokeColor=color, strokeWidth=sw, fontFamily=FONT, fontSize=fs,
                  fontColor=color, rounded=1, labelBackgroundColor="#ffffff")
        if dashed:
            st.update(dashed=1, dashPattern="6 4")
        if curved:
            st["curved"] = 1
        pts = "".join(f'<mxPoint x="{px}" y="{py}"/>' for px, py in waypoints)
        pts = f'<Array as="points">{pts}</Array>' if pts else ""
        i = self._id()
        self.cells.append(
            f'<mxCell id="{i}" value="{html.escape(label)}" style="{_style(**st)}" edge="1" parent="1">'
            f'<mxGeometry relative="1" as="geometry"><mxPoint x="{x1}" y="{y1}" as="sourcePoint"/>'
            f'<mxPoint x="{x2}" y="{y2}" as="targetPoint"/>{pts}</mxGeometry></mxCell>')

    def arrow(self, x1, y1, x2, y2, **kw):
        kw.setdefault("end", "block")
        self.line(x1, y1, x2, y2, **kw)

    def brace(self, x1, x2, y, label, color=P.INK, fs=FS - 1, above=True):
        """Horizontal bracket |----| with a label (latency, response...)."""
        t = 4 if above else -4
        self.line(x1, y + t, x1, y - t, color=color)
        self.line(x2, y + t, x2, y - t, color=color)
        self.line(x1, y, x2, y, color=color, end="none")
        ly = y - 16 if above else y + 2
        self.text(x1 - 20, ly, x2 - x1 + 40, 14, label, fs=fs, color=color, bold=True)

    def _vertex(self, x, y, w, h, text, style):
        i = self._id()
        self.cells.append(
            f'<mxCell id="{i}" value="{html.escape(str(text))}" style="{style}" vertex="1" parent="1">'
            f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')

    # -- output ----------------------------------------------------------
    def xml(self) -> str:
        body = "".join(self.cells)
        return ('<mxfile host="drawio_lib"><diagram name="{n}"><mxGraphModel grid="0" '
                'page="0" background="#ffffff"><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
                '{b}</root></mxGraphModel></diagram></mxfile>').format(n=self.name, b=body)

    def save(self, export=True, outdir: Path = HERE) -> Path:
        src = outdir / f"{self.name}.drawio"
        src.write_text(self.xml(), encoding="utf-8")
        if export:
            for fmt in ("pdf", "png"):
                extra = ["--scale", "2"] if fmt == "png" else []
                subprocess.run(["drawio", "-x", "-f", fmt, "--crop", *extra, "-o",
                                str(outdir / f"{self.name}.{fmt}"), str(src)],
                               check=False, capture_output=True)
        return src


# ---------------------------------------------------------------- chronogram
def chrono(d: Diagram, x0, y0, rows, t_max, unit=28, row_h=34, bar_h=18, label_w=46,
           tick_every=1, title=None, sys_ceiling=None):
    """Draw a multi-row chronogram (Gantt) in the games' grammar.

    rows: list of dicts, top to bottom:
      { "label": "τ1", "sub": "T=4 C=1", "color": TASK[1],
        "segs":    [(start, end, text), ...]            # executed
        "blocked": [(start, end), ...]                   # red hatching
        "ready":   [(start, end), ...]                   # pale bar (ready, not running)
        "releases":[t, ...], "deadlines":[t, ...], "misses":[t, ...],
        "notes":   [(t, "→ P1"), ...]                    # inheritance notes, blue
        "light_segs": [(start, end, text), ...] }        # pale fill (e.g. critical section shown in lighter tone)
    Returns the y below the axis.
    """
    if title:
        d.text(x0, y0 - 22, label_w + t_max * unit, 18, title, fs=FS + 1, bold=True, align="left")
    X = lambda t: x0 + label_w + t * unit  # noqa: E731
    for r, row in enumerate(rows):
        yb = y0 + r * row_h
        base = yb + row_h - 6
        col = row["color"]
        d.text(x0, yb + 2, label_w - 6, 16, row["label"], fs=FS + 1, bold=True, color=darker(col, .8),
               align="left")
        if row.get("sub"):
            d.text(x0, yb + 17, label_w - 2, 12, row["sub"], fs=FS - 3, color=P.MUTED, align="left")
        d.line(X(0), base, X(t_max), base, color=P.MUTED, sw=0.8)
        for s, e in row.get("ready", []):
            d.box(X(s), base - bar_h, (e - s) * unit, bar_h, "", fill=lighter(col, .75),
                  stroke=lighter(col, .35), rounded=True)
        for s, e in row.get("blocked", []):
            d.box(X(s), base - bar_h * 0.55, (e - s) * unit, bar_h * 0.55, "", fill="none",
                  stroke="none", hatch=P.BAD, rounded=False)
        for s, e, txt in row.get("light_segs", []):
            d.box(X(s), base - bar_h, (e - s) * unit, bar_h, txt, fill=lighter(col, .45),
                  fs=FS - 2, bold=True)
        for s, e, txt in row.get("segs", []):
            d.box(X(s), base - bar_h, (e - s) * unit, bar_h, txt, fill=col, fs=FS - 2, bold=True,
                  color="#ffffff" if col not in (TASK[3],) else P.INK)
        for t in row.get("releases", []):
            d.arrow(X(t), base + 1, X(t), base - bar_h - 8, color=P.INK, sw=1.2)
        for t in row.get("deadlines", []):
            d.arrow(X(t), base - bar_h - 8, X(t), base + 1, color=P.BAD, sw=1.2)
        for t in row.get("misses", []):
            d.text(X(t) - 8, base - bar_h - 4, 16, 16, "✘", fs=FS + 2, color=P.BAD, bold=True)
        for t, txt in row.get("notes", []):
            d.text(X(t) - 4, base - bar_h - 15, 60, 12, txt, fs=FS - 2, color=P.INHERIT, bold=True,
                   align="left")
    y_axis = y0 + len(rows) * row_h + 2
    d.arrow(X(0), y_axis, X(t_max) + 10, y_axis, color=P.INK, sw=1)
    t = 0
    while t <= t_max + 1e-9:
        d.line(X(t), y_axis - 3, X(t), y_axis + 3, color=P.INK, sw=1)
        d.text(X(t) - 12, y_axis + 4, 24, 12, f"{t:g}", fs=FS - 3, color=P.MUTED)
        t += tick_every
    d.text(X(t_max) + 12, y_axis - 7, 12, 12, "t", fs=FS - 1, italic=True)
    if sys_ceiling:
        y = y_axis + 18
        d.text(x0, y, label_w, 12, "Π sys.", fs=FS - 2, color=P.MUTED, align="left")
        for t, txt in sys_ceiling:
            d.text(X(t) - 10, y, 40, 12, txt, fs=FS - 2, color=P.INHERIT, bold=True, align="left")
        y_axis += 18
    return y_axis + 18
