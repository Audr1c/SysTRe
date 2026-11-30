#!/usr/bin/env python3
"""Tick jitter game ("La gigue du tick").

Course section 3.9 (fig. 3.6, listing 3.1):
  - delay(n) waits between (n-1) and n tick periods before making the task
    ready, then the task still waits for the ISRs and higher priority tasks.
  - to wait AT LEAST n ticks, ask for n+1 ticks.
  - a periodic task written with a relative delay (vTaskDelay) drifts: its real
    period is T + C + jitter; an absolute wake-up (vTaskDelayUntil) does not.

Run:  python3 tick.py             (game)
      python3 tick.py --selftest  (logic tests, no window)
      python3 tick.py --smoke     (open the window briefly then quit)
"""
import argparse
import math
import random
import sys
from dataclasses import dataclass, field

# ======================================================================
# Logic
# ======================================================================


def fmt(x):
    x = round(x, 2)
    if abs(x - round(x)) < 1e-9:
        return str(int(round(x)))
    return ("%g" % x).replace(".", ",")


def parse_number(text):
    return float(text.strip().replace(",", ".").replace("ms", "").strip())


def wait_bounds(n, T):
    """Interval of the wait before the task is made ready, for delay(n)."""
    return ((n - 1) * T, n * T)


def ticks_for_at_least(n):
    """Argument to pass to delay() to be sure to wait at least n ticks."""
    return n + 1


def busy_intervals(loads, T):
    """High priority work (tick ISR + priority tasks) released at every tick.

    loads[k] is the CPU time released at k*T. Returns merged busy intervals.
    """
    out = []
    busy_until = 0.0
    for k, L in enumerate(loads):
        s = max(k * T, busy_until)
        e = s + L
        if out and abs(out[-1][1] - s) < 1e-9:
            out[-1] = (out[-1][0], e)
        else:
            out.append((s, e))
        busy_until = e
    return out


def first_idle(intervals, t):
    """First instant >= t where the CPU is not taken by high priority work."""
    for s, e in intervals:
        if s <= t + 1e-9 and t < e - 1e-9:
            t = e
    return t


def is_idle(intervals, t):
    return all(not (s <= t < e) for s, e in intervals)


@dataclass
class JitterScenario:
    T: float
    n: int
    loads: list
    t_call: float
    case: int = 0        # intended case (1, 2, 3) used for generation

    def busy(self):
        return busy_intervals(self.loads, self.T)

    def call_tick(self):
        """Index of the last tick before (or at) the call."""
        return int(math.floor(self.t_call / self.T + 1e-9))

    def wake_tick(self):
        return self.call_tick() + self.n

    def ready_time(self):
        return self.wake_tick() * self.T

    def run_time(self):
        return first_idle(self.busy(), self.ready_time())

    def ready_wait(self):
        return self.ready_time() - self.t_call

    def real_wait(self):
        return self.run_time() - self.t_call

    def classify(self):
        """Labrosse cases of fig. 3.6."""
        if self.run_time() - self.ready_time() >= self.T - 1e-9:
            return 3
        if self.ready_wait() - (self.n - 1) * self.T < 0.25 * self.T:
            return 2
        return 1


CASE_NAMES = {1: "Cas 1 : charge variable",
              2: "Cas 2 : appel juste avant un tick",
              3: "Cas 3 : charge supérieure à un tick"}


def make_scenario(T=20.0, case=None, n=None, rng=random):
    case = case or rng.choice([1, 2, 3])
    n = n or rng.choice([1, 1, 2, 3])
    nticks = n + 4
    r = lambda a, b: round(rng.uniform(a, b) * 2) / 2.0
    loads = [r(0.1 * T, 0.4 * T) for _ in range(nticks)]
    k0 = 1
    if case == 2:
        t_call = k0 * T + T - r(0.5, 0.1 * T)
    else:
        lo = k0 * T + loads[k0] + 1
        hi = k0 * T + 0.7 * T
        t_call = r(lo, max(lo, hi))
    sc = JitterScenario(T, n, loads, t_call, case)
    if case == 3:
        loads[sc.wake_tick()] = r(1.1 * T, 1.4 * T)
    elif case == 1:
        # make sure the load at the wake-up tick is noticeable but < one tick
        loads[sc.wake_tick()] = r(0.3 * T, 0.6 * T)
    return sc


def ticks_for_at_least_ms(x, T):
    """Argument of delay() to be sure to wait at least x ms with a tick of T ms:
    delay(n) waits at least (n-1)*T, so n = ceil(x/T) + 1."""
    return int(math.ceil(x / T - 1e-9)) + 1


# ---------------- drift mode ----------------

@dataclass
class DriftScenario:
    T: float
    C: list
    jitter: list
    names: tuple = ("α", "β")
    relative_is: int = 0          # index (0/1) of the curve using vTaskDelay
    periods: int = 20
    tick: float = 0.0             # 0: continuous time; else tick period (ms), delays in whole ticks
    kind: str = "classic"         # classic | quant | overrun
    question: str = "drift"       # drift | period | ticks | late1 | late2
    k_ask: int = 20               # number of periods for the drift question
    k0: int = 0                   # overrunning job (overrun kind)

    def n_ticks(self):
        return int(round(self.T / self.tick)) if self.tick else None

    def relative_starts(self, n=None):
        """vTaskDelay(n): the delay starts at the END of the job (call time).
        Continuous: next start = start + C + T + jitter. With a tick: the task is
        woken n ticks after the last tick before the call."""
        s, out = 0.0, [0.0]
        for k in range(self.periods):
            if self.tick:
                nn = self.n_ticks() if n is None else n
                call = s + self.C[k]
                wake = math.floor(call / self.tick + 1e-9) + nn
                s = wake * self.tick + self.jitter[k]
            else:
                s += self.C[k] + (self.T if n is None else n) + self.jitter[k]
            out.append(s)
        return out

    def absolute_starts(self):
        """vTaskDelayUntil: wake-up at (k+1)*T computed from the theoretical date;
        if that date is already past (job longer than T), no blocking: the next
        job starts late, right after the previous one, and next still advances
        by T (no cumulative drift)."""
        s, out = 0.0, [0.0]
        for k in range(self.periods):
            s = max((k + 1) * self.T + self.jitter[k], s + self.C[k])
            out.append(s)
        return out

    def relative_offsets(self):
        return [s - k * self.T for k, s in enumerate(self.relative_starts())]

    def absolute_offsets(self):
        return [s - k * self.T for k, s in enumerate(self.absolute_starts())]

    def drift(self, k=None):
        return self.relative_offsets()[self.periods if k is None else k]

    def mean_period(self, n=None):
        return self.relative_starts(n)[-1] / self.periods

    def best_ticks(self):
        """Arguments n of vTaskDelay(n) giving the mean period closest to T."""
        errs = {n: abs(self.mean_period(n) - self.T) for n in range(1, 2 * self.n_ticks() + 1)}
        best = min(errs.values())
        return sorted(n for n, e in errs.items() if e <= best + 1e-6)

    def curves(self):
        rel, ab = self.relative_offsets(), self.absolute_offsets()
        return (rel, ab) if self.relative_is == 0 else (ab, rel)

    def answer(self):
        """Expected numeric answer of the second question."""
        if self.question == "drift":
            return self.drift(self.k_ask)
        if self.question == "period":
            return self.mean_period()
        if self.question == "ticks":
            return self.best_ticks()[0]
        return self.absolute_offsets()[self.k0 + (1 if self.question == "late1" else 2)]

    def accepts(self, v):
        real = self.answer()
        if self.question == "ticks":
            return int(round(v)) in self.best_ticks() and abs(v - round(v)) < 1e-9
        if self.question == "drift":
            tol = 0.15 * abs(real) if not self.tick else max(0.5, 0.05 * abs(real))
            return abs(v - real) <= tol
        if self.question == "period":
            tol = max(0.3, 0.15 * (real - self.T)) if not self.tick else 0.3
            return abs(v - real) <= tol
        return abs(v - real) <= 0.3


DRIFT_KINDS = ("classic", "quant", "overrun")


def make_drift(rng=random, T=10.0, kind=None):
    kind = kind or rng.choice(DRIFT_KINDS)
    r2 = lambda x: round(x, 2)
    if kind == "quant":
        tick = rng.choice([1.0, 1.0, 2.0])
        T = rng.choice([10.0, 20.0])
        while True:
            c = round(rng.uniform(1.1, 4.9), 1)
            frac = (c / tick) % 1
            if 0.15 <= frac <= 0.85:
                break
        g_mean = round(rng.uniform(0.05, 0.15) * tick, 2)
        C = [r2(c + rng.uniform(-0.05, 0.05)) for _ in range(20)]
        J = [r2(rng.uniform(0, 2 * g_mean)) for _ in range(20)]
        sc = DriftScenario(T, C, J, relative_is=rng.randint(0, 1), tick=tick, kind=kind,
                           question=rng.choice(["period", "ticks", "drift"]))
        sc.c_mean = c
    else:
        c_mean = round(rng.uniform(1.0, 3.0) * 2) / 2.0
        g_mean = round(rng.uniform(0.2, 0.8), 1)
        C = [r2(c_mean + rng.uniform(-0.3, 0.3)) for _ in range(20)]
        J = [r2(rng.uniform(0, 2 * g_mean)) for _ in range(20)]
        sc = DriftScenario(T, C, J, relative_is=rng.randint(0, 1), kind=kind)
        sc.c_mean = c_mean
        if kind == "overrun":
            sc.k0 = rng.randint(5, 14)
            C[sc.k0] = round(rng.uniform(1.2, 1.8) * T, 1)
            sc.question = rng.choice(["late1", "late1", "late2"])
        else:
            sc.question = rng.choice(["drift", "drift", "period"])
    sc.g_mean = g_mean
    sc.k_ask = rng.choice([5, 8, 10, 12, 15, 20])
    return sc


# ======================================================================
# Self-test
# ======================================================================

def selftest():
    T = 20.0
    assert wait_bounds(1, T) == (0, 20) and wait_bounds(3, T) == (40, 60)
    assert ticks_for_at_least(2) == 3
    # delay(1) called just before a tick waits almost nothing
    sc = JitterScenario(T, 1, [3.0] * 6, 19.5)
    assert sc.wake_tick() == 1 and abs(sc.ready_wait() - 0.5) < 1e-9
    assert sc.ready_wait() < 0.05 * T and sc.classify() == 2
    # delay(1) called right after the tick load waits almost a full tick
    sc = JitterScenario(T, 1, [3.0] * 6, 3.5)
    assert abs(sc.ready_wait() - 16.5) < 1e-9 and sc.classify() == 1
    # case 3: load larger than one tick at the wake-up tick
    sc = JitterScenario(T, 1, [3.0, 3.0, 25.0, 3.0, 3.0, 3.0], 25.0)
    assert sc.ready_time() == 40.0 and sc.run_time() == 68.0, sc.run_time()
    assert sc.classify() == 3 and sc.real_wait() > T
    # random scenarios: the rule (n-1)T < ready wait <= nT always holds
    for _ in range(500):
        for case in (1, 2, 3):
            s = make_scenario(T, case, n=random.randint(1, 5))
            lo, hi = wait_bounds(s.n, T)
            assert lo - 1e-9 <= s.ready_wait() <= hi + 1e-9, (s, s.ready_wait())
            assert is_idle(s.busy(), s.t_call), s
            assert s.run_time() >= s.ready_time()
            assert s.classify() == case, (case, s.classify(), s)
    # drift
    d = DriftScenario(10.0, [2.0] * 20, [0.5] * 20)
    assert abs(d.drift() - 20 * 2.5) < 1e-9
    assert max(d.absolute_offsets()) <= 0.5 + 1e-9
    for _ in range(100):
        d = make_drift(kind="classic")
        assert abs(d.drift() - sum(c + g for c, g in zip(d.C, d.jitter))) < 1e-6
        assert max(d.absolute_offsets()) <= 2 * d.g_mean + 1e-9
    # TD 3 (corrigé): tick 1 ms, vTaskDelay(10) after 2.3 ms of work -> period 12 ms,
    # drift 2 ms per period; vTaskDelay(8) would give 10 ms.
    q = DriftScenario(10.0, [2.3] * 20, [0.0] * 20, tick=1.0, kind="quant", question="period")
    assert abs(q.mean_period() - 12.0) < 1e-9 and abs(q.drift(5) - 10.0) < 1e-9
    assert q.best_ticks() == [8] and abs(q.mean_period(8) - 10.0) < 1e-9
    assert q.accepts(12) and not q.accepts(12.3 + 0.5)
    # continuous model would say T + C = 12.3: quantization changes the answer
    assert abs((10 + 2.3) - q.mean_period()) > 0.25
    # vTaskDelayUntil with an overrun (C5 = 13 ms > T): job 6 starts 3 ms late,
    # job 7 is back on time (no cumulative catch-up)
    o = DriftScenario(10.0, [2.0] * 5 + [13.0] + [2.0] * 14, [0.0] * 20, kind="overrun",
                      question="late1", k0=5)
    ab = o.absolute_offsets()
    assert ab[6] == 3.0 and ab[7] == 0.0 and max(ab[8:]) == 0.0, ab
    assert o.accepts(3) and not o.accepts(13)
    o.question = "late2"
    assert o.answer() == 0.0
    # at least x ms
    assert ticks_for_at_least_ms(50, 20) == 4 and ticks_for_at_least_ms(40, 20) == 3
    assert ticks_for_at_least_ms(3, 1) == 4          # TD 3: at least 3 ms -> 4 ticks
    # 1000 draws: every kind and question type, quantization really matters
    rng = random.Random(7)
    seen, qmatters, n_quant, late_on_time, zero_drift = set(), 0, 0, 0, 0
    for _ in range(1000):
        d = make_drift(rng)
        seen.add((d.kind, d.question))
        assert d.accepts(d.answer())
        if d.kind == "quant":
            n_quant += 1
            naive = d.T + d.c_mean + d.g_mean
            if abs(naive - d.mean_period()) > 0.3:
                qmatters += 1
            # C shorter than one tick before the next tick: no drift at all (trap)
            zero_drift += d.n_ticks() in d.best_ticks()
        if d.kind == "overrun":
            ab = d.absolute_offsets()
            assert ab[d.k0 + 1] > 0.1 * d.T          # shifted job
            assert ab[d.k0 + 2] <= 2 * d.g_mean + 1e-9 or ab[d.k0 + 2] < ab[d.k0 + 1]
            late_on_time += ab[d.k0 + 2] <= 2 * d.g_mean + 1e-9
    assert len(seen) == 7, seen
    assert qmatters > 0.5 * n_quant, (qmatters, n_quant)
    assert late_on_time > 0 and 0 < zero_drift < 0.5 * n_quant, (late_on_time, zero_drift)
    ns = set()
    for _ in range(1000):
        ns.add(make_scenario(T, rng=rng, n=rng.randint(1, 5)).n)
    assert ns == {1, 2, 3, 4, 5}
    print("tick.py selftest: OK")
    return True


# ======================================================================
# Coverage cases (stable ids, see ui_common.Coverage)
# ======================================================================

Q1_KINDS = ("interval", "atleast", "atleast_ms")
Q1_HIDDEN = {"interval": "delay(n) : attente avant d'être prête ?",
             "atleast": "au moins n ticks : quel argument de delay() ?",
             "atleast_ms": "au moins x ms : quel argument de delay() ?"}
Q1_FULL = {"interval": "entre (n−1)·T et n·T", "atleast": "delay(n + 1)",
           "atleast_ms": "delay(⌈x / T⌉ + 1)"}
DRIFT_CASES = [("classic", "drift"), ("classic", "period"), ("quant", "period"),
               ("quant", "ticks"), ("quant", "drift"), ("overrun", "late1"), ("overrun", "late2")]
DRIFT_HIDDEN = {
    ("classic", "drift"): "sans tick : dérive après k périodes ?",
    ("classic", "period"): "sans tick : période moyenne (relatif) ?",
    ("quant", "period"): "avec tick : période moyenne (relatif) ?",
    ("quant", "ticks"): "avec tick : quel n pour vTaskDelay(n) ?",
    ("quant", "drift"): "avec tick : dérive après k périodes ?",
    ("overrun", "late1"): "débordement : retard du job suivant ?",
    ("overrun", "late2"): "débordement : retard du job d'après ?"}
DRIFT_FULL = {
    ("classic", "drift"): "k × (C + gigue)",
    ("classic", "period"): "T + C + gigue",
    ("quant", "period"): "(⌊(C+g)/tick⌋ + n) × tick",
    ("quant", "ticks"): "n qui ramène la période à T",
    ("quant", "drift"): "k × (période quantifiée − T)",
    ("overrun", "late1"): "fin du job long − date théorique",
    ("overrun", "late2"): "≈ 0 : pas de dérive cumulée"}


def coverage_items():
    items = []
    for c in (1, 2, 3):
        g = "① Gigue — scénario %d" % c
        for q in Q1_KINDS:
            items.append({"id": "jitter/%s/c%d" % (q, c), "group": g, "hidden": Q1_HIDDEN[q],
                          "full": "%s → %s" % (Q1_HIDDEN[q], Q1_FULL[q])})
        items.append({"id": "jitter/wake/c%d" % c, "group": g,
                      "hidden": "clic : tick où la tâche devient prête",
                      "full": "tick de réveil → tick de l'appel + n"})
        items.append({"id": "jitter/case/c%d" % c, "group": g, "hidden": "quel cas de Labrosse ?",
                      "full": "cas de Labrosse → " + CASE_NAMES[c]})
    g = "② Dérive"
    items.append({"id": "drift/which/rel", "group": g, "hidden": "quelle courbe : vTaskDelay ?",
                  "full": "vTaskDelay → la courbe qui dérive"})
    items.append({"id": "drift/which/abs", "group": g,
                  "hidden": "quelle courbe : vTaskDelayUntil ?",
                  "full": "vTaskDelayUntil → la courbe plate"})
    for kq in DRIFT_CASES:
        items.append({"id": "drift/%s/%s" % kq, "group": g, "hidden": DRIFT_HIDDEN[kq],
                      "full": "%s → %s" % (DRIFT_HIDDEN[kq], DRIFT_FULL[kq])})
    return items


def round_specs(mode):
    """Every kind of round of a mode: list of (spec, case ids touched by the round)."""
    if mode == "jitter":
        return [((q, c), ["jitter/%s/c%d" % (q, c), "jitter/wake/c%d" % c, "jitter/case/c%d" % c])
                for q in Q1_KINDS for c in (1, 2, 3)]
    return [((k, q, rel), ["drift/which/" + ("rel" if rel else "abs"), "drift/%s/%s" % (k, q)])
            for k, q in DRIFT_CASES for rel in (True, False)]


def spec_for_case(case_id, rng=random):
    """(mode, spec) of a random round that asks case_id."""
    for mode in ("jitter", "drift"):
        opts = [s for s, ids in round_specs(mode) if case_id in ids]
        if opts:
            return mode, rng.choice(opts)
    raise KeyError(case_id)


def favored(options, todo, rng=random, bias=0.85):
    """options: list of (value, case ids). Prefer a value touching a case not done yet / failed."""
    todo = set(todo)
    fresh = [v for v, ids in options if todo & set(ids)]
    if fresh and rng.random() < bias:
        return rng.choice(fresh)
    return rng.choice([v for v, _ in options])


def build_round(spec, T=20.0, n=None, rng=random):
    """Scenario of a round spec (jitter: (q1, case); drift: (kind, question, q1_rel))."""
    if len(spec) == 2:
        return make_scenario(T, case=spec[1], n=n or rng.randint(1, 5), rng=rng)
    d = make_drift(rng, kind=spec[0])
    d.question = spec[1]          # the scenario data do not depend on the question
    return d


def selftest_coverage():
    items = coverage_items()
    ids = [it["id"] for it in items]
    assert len(ids) == len(set(ids)) == 24, len(ids)
    assert all(it["hidden"] and it["full"] and it["group"] for it in items)
    touched = set()
    for mode in ("jitter", "drift"):
        for _, cids in round_specs(mode):
            assert set(cids) <= set(ids), cids
            touched |= set(cids)
    assert touched == set(ids)
    rng = random.Random(5)
    for cid in ids:                       # every case can be drawn and is really what it says
        mode, spec = spec_for_case(cid, rng)
        for _ in range(20):
            sc = build_round(spec, rng=rng)
            if mode == "jitter":
                assert sc.classify() == spec[1] and cid.endswith("c%d" % spec[1])
            else:
                assert (sc.kind, sc.question) == spec[:2] and sc.accepts(sc.answer())
    for mode in ("jitter", "drift"):      # the normal draw favours cases not done yet
        opts = round_specs(mode)
        target = opts[-1][1][-1]
        hits = sum(target in dict(opts)[favored(opts, {target}, rng)] for _ in range(1000))
        assert hits > 700, (mode, hits)
        assert favored(opts, set(), rng) in dict(opts)
    print("tick.py coverage selftest: OK (%d cases)" % len(ids))


# ======================================================================
# GUI
# ======================================================================

from ui_common import SANS, MONO

FONT = (SANS, 13)
FONT_B = (SANS, 13, "bold")
FONT_BIG = (SANS, 17, "bold")
FONT_S = (SANS, 11)
FONT_MONO = (MONO, 12)
BG = "#1f2430"
FG = "#f0f0f0"
OK = "#5fd068"
BAD = "#ff6b6b"
ACCENT = "#ffd166"
PAPER = "#fbfbf7"
ROUNDS = 5
# colour code of the drawings, reused in the text banners
PAL = {"ISR": "#e76f51", "tâche": "#4f8fd6", "delay": "#d62828", "prête": "#2b9348",
       "attente": "#f77f00", "délai": "#6a4c93", "tick": "#264653",
       "α": "#e76f51", "β": "#2a9d8f"}
CURVE_COLORS = ("#e76f51", "#2a9d8f")


def _is_light(color):
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return 0.299 * r + 0.587 * g + 0.114 * b > 170


def make_banner(parent, **kw):
    """RichText on paper colour; light colours are painted as a chip so they stay readable."""
    from ui_common import RichText

    class ColorText(RichText):
        def _color_tag(self, key):
            color = key if key.startswith("#") else self.palette.get(key, "#2c3e50")
            if not _is_light(color):
                return super()._color_tag(key)
            name = "chip_" + color.lstrip("#")
            self.tag_configure(name, background=color, foreground="#2c3e50")
            return name

        def set(self, markup, fg=None):
            # ui_common bug workaround: the height is computed once, from the logical lines
            # when the widget is not mapped yet, and never again when its width changes, so
            # the last wrapped lines can be cut. Re-fit after layout and on every resize.
            super().set(markup, fg)
            self.after_idle(self.refit)

        def refit(self, _ev=None):
            if not self.winfo_exists() or self.winfo_width() <= 1:
                return
            n = self.count("1.0", "end-1c", "displaylines")
            n = (n[0] if isinstance(n, tuple) else n or 0) + 1
            n = max(1, min(self.max_lines, n))
            if int(self.cget("height")) != n:
                self.config(height=n)
    banner = ColorText(parent, palette=PAL, font=FONT, bg=PAPER, width=60, **kw)
    banner.bind("<Configure>", banner.refit)
    return banner


def fix_panel(cov, list_chars=34):
    """Work around a ui_common layout bug: the "double-clic" hint is packed side=bottom AFTER
    the list (side=left), so it lands to the right of the list and widens the panel by ~150 px.
    Re-pack it before the list so it takes the bottom strip."""
    import tkinter as tk
    hints = [w for w in cov.body.winfo_children()
             if isinstance(w, tk.Label) and w is not cov.summary]
    if hints:
        hints[-1].pack(side="bottom", before=cov.listbox)
    cov.listbox.config(width=list_chars)


class App:
    W, H = 900, 400
    X0, X1 = 60, 870

    def __init__(self, root):
        import tkinter as tk
        from ui_common import Coverage
        self.tk = tk
        self.root = root
        root.title("La gigue du tick — SysTRe 3.9")
        root.configure(bg=BG)
        self.mode = "jitter"
        self.score = self.total = self.rounds_done = 0
        self.anim_job = None
        self.cov = Coverage("tick", coverage_items(), self.play_case)
        panel = self.cov.build(root)
        fix_panel(self.cov)
        panel.pack(side="right", fill="y")

        bar = tk.Frame(root, bg=BG)
        bar.pack(fill="x", padx=10, pady=6)
        self._button(bar, "① Gigue de delay(n)", lambda: self.set_mode("jitter")).pack(
            side="left", padx=4)
        self._button(bar, "② Dérive", lambda: self.set_mode("drift")).pack(side="left", padx=4)
        tk.Label(bar, text="Tick (ms) :", font=FONT_B, bg=BG, fg=FG).pack(side="left", padx=(14, 4))
        self.period = tk.StringVar(value="20")
        om = tk.OptionMenu(bar, self.period, "10", "20", "50", command=lambda _: self.new_round())
        om.config(font=FONT_B)
        om.pack(side="left")
        self._button(bar, "Rejouer", self.replay, color="#3a7d44").pack(side="right", padx=4)
        self.score_lbl = tk.Label(bar, font=(SANS, 12, "bold"), bg=BG, fg=ACCENT)
        self.score_lbl.pack(side="right", padx=4)

        self.prompt = make_banner(root, max_lines=6)
        self.prompt.pack(fill="x", padx=10)
        self.canvas = tk.Canvas(root, width=self.W, height=self.H, bg=PAPER, highlightthickness=0)
        self.canvas.pack(padx=10, pady=6)
        self.canvas.bind("<Button-1>", self.on_click)
        self.controls = tk.Frame(root, bg=BG)
        self.controls.pack(fill="x", padx=10)
        self.feedback = make_banner(root, max_lines=6)
        self.feedback.pack(fill="x", padx=10, pady=6)
        self.new_round()

    # ---------- helpers ----------
    def _button(self, parent, text, cmd, color="#3b4a6b"):
        return self.tk.Button(parent, text=text, command=cmd, font=FONT_B, bg=color, fg="white",
                              activebackground="#556", activeforeground="white", relief="flat",
                              padx=7, pady=4)

    def clear_controls(self):
        for w in self.controls.winfo_children():
            w.destroy()

    def update_score(self):
        self.score_lbl.config(text="Score %d/%d · manche %d/%d" % (
            self.score, self.total, min(self.rounds_done + 1, ROUNDS), ROUNDS))

    def ask(self, *lines):
        self.prompt.set("\n".join(lines))

    def mark(self, ok, answer, bullets=(), case=None):
        """Explanation: line 1 = verdict (and the answer if wrong), then short course bullets."""
        self.total += 1
        self.score += 1 if ok else 0
        head = "{#1e8449|✔ Bravo !}" if ok else "{#c0392b|✘ Réponse :} " + answer
        self.feedback.set("\n".join([head] + ["- " + b for b in bullets]))
        if case:
            self.cov.record(case, ok)
        self.update_score()

    def warn(self, text):
        self.feedback.set("{#c0392b|%s}" % text)

    def replay(self):
        self.score = self.total = self.rounds_done = 0
        self.new_round()

    def set_mode(self, m):
        self.mode = m
        self.new_round()

    def play_case(self, case_id):
        """Coverage panel: replay a fresh draw of exactly this case."""
        self.mode, spec = spec_for_case(case_id)
        self.new_round(spec)

    def next_button(self):
        self.rounds_done += 1
        if self.rounds_done >= ROUNDS:
            self.ask("🏁 **Session terminée : %d / %d.**" % (self.score, self.total),
                     "« Rejouer » pour recommencer, ou double-clic sur un cas de la couverture.")
            self.update_score()
            return
        self._button(self.controls, "Manche suivante ▶", self.new_round,
                     color="#3a7d44").pack(side="left", padx=4)

    def choice_buttons(self, options, callback, colors=None):
        self.clear_controls()
        for k, (label, val) in enumerate(options):
            b = self._button(self.controls, label, lambda v=val: callback(v),
                             color=colors[k] if colors else "#3b4a6b")
            b.pack(side="left", padx=5, pady=4)

    def new_round(self, spec=None):
        if self.anim_job:
            self.root.after_cancel(self.anim_job)
            self.anim_job = None
        if self.rounds_done >= ROUNDS:
            self.score = self.total = self.rounds_done = 0
        self.canvas.delete("all")
        self.clear_controls()
        self.feedback.set("")
        self.step = None
        self.update_score()
        if spec is None:
            spec = favored(round_specs(self.mode), self.cov.todo())
        self.spec = spec
        if self.mode == "jitter":
            self.round_jitter(spec)
        else:
            self.round_drift(spec)

    # ======================= jitter mode =======================
    def x(self, t):
        return self.X0 + t * self.k

    def jcase(self, what):
        return "jitter/%s/c%d" % (what, self.sc.case)

    def round_jitter(self, spec):
        T = float(self.period.get())
        self.q1, case = spec
        self.sc = build_round(spec, T, n=1 if self.rounds_done == 0 else None)
        sc = self.sc
        self.t_end = len(sc.loads) * T
        self.k = (self.X1 - self.X0) / self.t_end
        self.draw_jitter(reveal=False)
        # the drawing shows ticks, loads and the call arrow; only the exact call date is not on it
        self.jdata = "Appel de {delay|delay(%d)} à **t = %s ms**." % (sc.n, fmt(sc.t_call))
        self.q_interval()

    def draw_jitter(self, reveal):
        c = self.canvas
        sc = self.sc
        T = sc.T
        c.delete("all")
        y_hp, y_task = 120, 250
        c.create_text(10, y_hp - 20, text="ISR tick + tâches prio.", anchor="w", font=FONT_S,
                      fill=PAL["ISR"])
        c.create_text(10, y_task - 20, text="tâche retardée", anchor="w", font=FONT_S,
                      fill=PAL["tâche"])
        c.create_line(self.X0, 340, self.X1, 340, arrow="last", width=2)
        c.create_text(self.X1 - 10, 375, text="t (ms)", font=FONT_S)
        for k in range(len(sc.loads) + 1):
            xk = self.x(k * T)
            if xk > self.X1 + 1:
                break
            c.create_line(xk, 40, xk, 340, fill="#ccc", dash=(3, 3))
            c.create_line(xk, 30, xk, 70, arrow="last", width=3, fill=PAL["tick"], tags="tick")
            c.create_text(xk, 18, text="tick %d" % k, font=FONT_S, fill=PAL["tick"])
            c.create_text(xk, 356, text=fmt(k * T), font=FONT_S)
        for s, e in sc.busy():
            c.create_rectangle(self.x(s), y_hp, self.x(min(e, self.t_end)), y_hp + 40,
                               fill=PAL["ISR"], outline="#333")
        before = max([e for s, e in sc.busy() if e <= sc.t_call] + [0])
        c.create_rectangle(self.x(before), y_task, self.x(sc.t_call), y_task + 40,
                           fill=PAL["tâche"], outline="#333")
        xc = self.x(sc.t_call)
        c.create_line(xc, y_task + 80, xc, y_task + 42, arrow="last", width=4, fill=PAL["delay"])
        c.create_text(xc + 6, y_task + 66, text="delay(%d)" % sc.n, font=FONT_B, fill=PAL["delay"],
                      anchor="w")
        if reveal:
            rt, run = sc.ready_time(), sc.run_time()
            c.create_text(self.x(rt), 88, text="prête", font=FONT_B, fill=PAL["prête"])
            c.create_line(self.x(rt), 95, self.x(rt), y_task, fill=PAL["prête"], width=3)
            seg_end = min(run + 0.12 * T, self.t_end)
            for s, e in sc.busy():
                if s > run:
                    seg_end = min(seg_end, s)
                    break
            c.create_rectangle(self.x(run), y_task, self.x(seg_end), y_task + 40,
                               fill=PAL["tâche"], outline="#333")
            if run > rt + 1e-9:
                c.create_line(self.x(rt), y_task + 20, self.x(run), y_task + 20,
                              fill=PAL["attente"], width=3, dash=(6, 3))
                c.create_text((self.x(rt) + self.x(run)) / 2, y_task + 8,
                              text="attend le CPU %s ms" % fmt(run - rt), font=FONT_S,
                              fill=PAL["attente"])
            c.create_line(xc, 315, self.x(run), 315, arrow="both", width=3, fill=PAL["délai"])
            c.create_text((xc + self.x(run)) / 2, 328, text="délai réel = %s ms" %
                          fmt(sc.real_wait()), font=FONT_B, fill=PAL["délai"])

    def q_interval(self):
        sc = self.sc
        n, T = sc.n, sc.T
        if self.q1 == "atleast":
            self.ask("**Question 1/3** : pour être SÛR d'attendre au moins **%d tick(s)**, quel "
                     "argument passer à delay() ?" % n)
            opts = sorted({max(1, n - 1), n, n + 1, n + 2})
            self.choice_buttons([("delay(%d)" % o, o) for o in opts], self.a_atleast)
            return
        if self.q1 == "atleast_ms":
            x = random.choice([round(random.uniform(0.3, 4.0) * T), int(T * random.randint(1, 4))])
            self.x_ms = x
            self.ask("**Question 1/3** : combien de ticks demander à delay() pour attendre AU "
                     "MOINS **%s ms** ?" % fmt(x), "- tick de **%s ms**" % fmt(T))
            c = int(math.ceil(x / T - 1e-9))
            opts = sorted({max(1, c - 1), c, c + 1, c + 2, int(x // T) or 1})
            self.choice_buttons([("delay(%d)" % o, o) for o in opts], self.a_atleast_ms)
            return
        self.ask("**Question 1/3** : combien de temps {delay|delay(%d)} attend-il AVANT de rendre "
                 "la tâche {prête|prête} ?" % n)
        good = wait_bounds(n, T)
        cands = [good, (n * T, n * T), (n * T, (n + 1) * T), (0, n * T)]
        if n == 1:
            cands[3] = (0.5 * T, T)
        cands = list(dict.fromkeys(cands))
        random.shuffle(cands)
        self.choice_buttons([("entre %s et %s ms" % (fmt(a), fmt(b)), (a, b)) for a, b in cands],
                            self.a_interval)

    def a_atleast(self, v):
        n = self.sc.n
        self.mark(v == ticks_for_at_least(n), "delay(%d)" % (n + 1), [
            "delay(n) attend entre n−1 et n ticks (§3.9)",
            "au moins %d tick(s) ⇒ demander **delay(%d)**" % (n, n + 1)], self.jcase("atleast"))
        self.q_wake()

    def a_atleast_ms(self, v):
        T, x = self.sc.T, self.x_ms
        good = ticks_for_at_least_ms(x, T)
        self.mark(v == good, "delay(%d)" % good, [
            "delay(n) ne garantit que (n−1)·T : l'appel peut tomber juste avant un {tick|tick} "
            "(§3.9)",
            "(n−1)·%s ≥ %s ⇒ n − 1 = ⌈%s / %s⌉ = %d ⇒ **delay(%d)**" % (
                fmt(T), fmt(x), fmt(x), fmt(T), good - 1, good),
            "attente garantie ≥ %s ms, {prête|prête} au plus tard après %s ms" % (
                fmt((good - 1) * T), fmt(good * T))], self.jcase("atleast_ms"))
        self.q_wake()

    def a_interval(self, v):
        n, T = self.sc.n, self.sc.T
        lo, hi = wait_bounds(n, T)
        self.mark(v == (lo, hi), "entre %s et %s ms" % (fmt(lo), fmt(hi)), [
            "{delay|delay(n)} rend {prête|prête} entre **(n−1)·T** et **n·T** : l'appel tombe "
            "n'importe où entre deux ticks (§3.9, fig. 3.6)",
            "ensuite la {tâche|tâche} attend encore que les {ISR|ISR et tâches prioritaires} "
            "libèrent le CPU"], self.jcase("interval"))
        self.q_wake()

    def q_wake(self):
        self.clear_controls()
        self.step = "wake"
        self.ask("**Question 2/3** : CLIQUE sur le {tick|tick} où la tâche est rendue "
                 "{prête|prête}.", self.jdata)

    def on_click(self, ev):
        if self.step != "wake":
            return
        sc = self.sc
        k = int(round((ev.x - self.X0) / (self.k * sc.T)))
        k = max(0, min(len(sc.loads) - 1, k))
        self.step = None
        good = sc.wake_tick()
        self.canvas.create_text(self.x(k * sc.T), 82, text="ton choix", font=FONT_S,
                                fill=PAL["attente"])
        self.mark(k == good, "tick %d (t = %s ms)" % (good, fmt(sc.ready_time())), [
            "appel à %s ms, juste après le {tick|tick %d}" % (fmt(sc.t_call), sc.call_tick()),
            "chaque tick décrémente le compteur : %d tick(s) plus tard → {prête|prête} à %s ms "
            "(attente %s ms, §3.9)" % (sc.n, fmt(sc.ready_time()), fmt(sc.ready_wait()))],
            self.jcase("wake"))
        self.q_case()

    def q_case(self):
        self.ask("**Question 3/3** : quel cas de Labrosse (fig. 3.6) ?",
                 "- regarde la charge {ISR|ISR + tâches prio.} au tick de réveil et la position "
                 "de l'appel", self.jdata)
        self.choice_buttons([(CASE_NAMES[i], i) for i in (1, 2, 3)], self.a_case)

    def a_case(self, v):
        sc = self.sc
        case = sc.classify()
        expl = {1: "la charge {ISR|prioritaire} varie d'un tick à l'autre : délai ≈ n ticks, "
                   "avec une gigue",
                2: "appel juste avant un {tick|tick} : le 1er tick arrive tout de suite → délai "
                   "≈ n−1 ticks (≈ 0 pour delay(1))",
                3: "la charge {ISR|prioritaire} dépasse un tick : la tâche glisse d'un tick → "
                   "délai ≈ n+1 ticks, échéance manquée"}[case]
        self.mark(v == case, CASE_NAMES[case], [
            expl + " (fig. 3.6)",
            "{délai|délai réel} ici : **%s ms** pour delay(%d), T = %s ms" % (
                fmt(sc.real_wait()), sc.n, fmt(sc.T))], self.jcase("case"))
        self.clear_controls()
        self.ask("Réponses données : la frise se dévoile.", self.jdata)
        self.reveal_step = 0
        self.animate_jitter()

    def animate_jitter(self):
        self.reveal_step += 1
        if self.reveal_step < 4:
            self.canvas.itemconfigure("tick", fill="#e9c46a" if self.reveal_step % 2 else
                                      PAL["tick"])
            self.anim_job = self.root.after(250, self.animate_jitter)
        else:
            self.anim_job = None
            self.draw_jitter(reveal=True)
            self.next_button()

    # ======================= drift mode =======================
    def round_drift(self, spec):
        self.dr = d = build_round(spec)
        self.q1_rel = spec[2]
        self.shown = min(4, d.k0) if d.kind == "overrun" else 4
        nt = d.n_ticks() if d.tick else None
        arg = ("vTaskDelay(%d)" % nt) if d.tick else "vTaskDelay(%s)" % fmt(d.T)
        argu = ("vTaskDelayUntil(&next, %d)" % nt) if d.tick else \
            "vTaskDelayUntil(&next, %s)" % fmt(d.T)
        # the drawing shows the offsets only: period, durations and API calls are not on it
        self.data = ["Tâche périodique : **T = %s ms**, **C ≈ %s ms**, gigue ≈ %s ms." % (
            fmt(d.T), fmt(d.c_mean), fmt(d.g_mean))]
        if d.tick:
            self.data.append("- tick de **%s ms** : les délais sont des nombres ENTIERS de ticks"
                             % fmt(d.tick))
        self.data.append("- une courbe : **%s** (relatif) ; l'autre : **%s** (absolu)" % (arg, argu))
        if d.kind == "overrun":
            self.data.append("- attention : le job %d dure **%s ms** > T" % (d.k0, fmt(d.C[d.k0])))
        self.draw_drift()
        self.ask("**Question 1/2** : quelle tâche utilise %s ?" % (
            "vTaskDelay (relatif)" if self.q1_rel else "vTaskDelayUntil (absolu)"), *self.data)
        self.choice_buttons([("Tâche %s" % d.names[0], 0), ("Tâche %s" % d.names[1], 1)],
                            self.a_which, colors=CURVE_COLORS)

    def draw_drift(self):
        c = self.canvas
        c.delete("all")
        d = self.dr
        curves = d.curves()
        ymax = max(max(curves[0]), max(curves[1])) * 1.1 + 1
        x0, x1, y0, y1 = 70, 780, 350, 45
        sx = (x1 - x0) / d.periods
        sy = (y0 - y1) / ymax
        c.create_line(x0, y0, x1 + 20, y0, arrow="last", width=2)
        c.create_line(x0, y0, x0, y1 - 20, arrow="last", width=2)
        c.create_text(x1, y0 + 30, text="période k", font=FONT_S)
        c.create_text(x0 + 10, y1 - 28, text="décalage / k·T (ms)", anchor="w", font=FONT_S)
        for k in range(0, d.periods + 1, 2):
            c.create_text(x0 + k * sx, y0 + 14, text=str(k), font=FONT_S)
        step = max(1, int(ymax / 6))
        for v in range(0, int(ymax) + 1, step):
            c.create_text(x0 - 10, y0 - v * sy, text=str(v), anchor="e", font=FONT_S)
            c.create_line(x0, y0 - v * sy, x1, y0 - v * sy, fill="#eee")
        for i, cv in enumerate(curves):
            pts = []
            for k in range(min(self.shown, d.periods) + 1):
                px, py = x0 + k * sx, y0 - cv[k] * sy
                pts += [px, py]
                c.create_oval(px - 4, py - 4, px + 4, py + 4, fill=CURVE_COLORS[i], outline="")
            if len(pts) >= 4:
                c.create_line(*pts, fill=CURVE_COLORS[i], width=3)
            c.create_text(pts[-2] + 12, pts[-1], text="Tâche %s" % d.names[i], anchor="w",
                          font=FONT_B, fill=CURVE_COLORS[i])
        if self.shown >= d.periods:
            rel = d.relative_offsets()
            c.create_text(x1 - 10, y0 - rel[-1] * sy + 22, anchor="e",
                          text="dérive = %s ms" % fmt(rel[-1]), font=FONT_B, fill="#6a4c93")

    def a_which(self, v):
        d = self.dr
        good = d.relative_is if self.q1_rel else 1 - d.relative_is
        rel, ab = d.names[d.relative_is], d.names[1 - d.relative_is]
        self.mark(v == good, "Tâche {%s|%s}" % (d.names[good], d.names[good]), [
            "{%s|Tâche %s} dérive : vTaskDelay part de la FIN du calcul → période T + C + gigue "
            "(listing 3.1)" % (rel, rel),
            "{%s|Tâche %s} : vTaskDelayUntil part de la date théorique → seule la gigue reste, "
            "sans cumul (§3.9)" % (ab, ab)],
            "drift/which/" + ("rel" if self.q1_rel else "abs"))
        self.clear_controls()
        q = {"drift": "dérive de la tâche RELATIVE après **%d périodes** (ms) ?" % d.k_ask,
             "period": "période réelle MOYENNE de la tâche relative (ms) ?",
             "ticks": "quel argument n donner à vTaskDelay(n) (tâche relative) pour une période "
                      "moyenne la plus proche de **%s ms** ?" % fmt(d.T),
             "late1": "avec vTaskDelayUntil, de combien (ms) le **job %d** démarre-t-il après sa "
                      "date théorique %d·T ?" % (d.k0 + 1, d.k0 + 1),
             "late2": "avec vTaskDelayUntil, de combien (ms) le **job %d** démarre-t-il après sa "
                      "date théorique %d·T ? (le job %d a débordé)" % (d.k0 + 2, d.k0 + 2, d.k0)
             }[d.question]
        self.ask("**Question 2/2** : " + q, *self.data)
        self.entry = self.tk.Entry(self.controls, font=FONT_BIG, width=7)
        self.entry.pack(side="left", padx=6)
        self.entry.focus_set()
        self.entry.bind("<Return>", lambda e: self.a_drift())
        self._button(self.controls, "Valider", self.a_drift).pack(side="left")

    def a_drift(self):
        d = self.dr
        try:
            v = parse_number(self.entry.get())
        except ValueError:
            self.warn("Entre un nombre (ex. 50).")
            return
        real = d.answer()
        ok = d.accepts(v)
        cg = d.c_mean + d.g_mean
        ans = "≈ %s ms (tu as dit %s)" % (fmt(real), fmt(v))
        if d.question == "drift" and not d.tick:
            why = ["chaque période ajoute C + gigue ≈ %s + %s = %s ms (§3.9)" % (
                       fmt(d.c_mean), fmt(d.g_mean), fmt(cg)),
                   "sur %d périodes : %d × %s ≈ **%s ms** (simulé : %s ms, tolérance ±15 %%)" % (
                       d.k_ask, d.k_ask, fmt(cg), fmt(d.k_ask * cg), fmt(real))]
        elif d.question == "period" and not d.tick:
            why = ["période réelle = T + C + gigue ≈ %s + %s + %s = **%s ms** (listing 3.1)" % (
                fmt(d.T), fmt(d.c_mean), fmt(d.g_mean), fmt(d.T + cg)),
                "valeur simulée : %s ms" % fmt(real)]
        elif d.question in ("drift", "period"):
            per = d.mean_period()
            why = ["vTaskDelay(%d) est appelé ≈ %s ms après un tick : réveil %d ticks après le "
                   "DERNIER tick passé (§3.9)" % (d.n_ticks(), fmt(d.c_mean), d.n_ticks()),
                   "période = (⌊(C + gigue)/tick⌋ + %d) × %s ≈ **%s ms**, et non T + C = %s ms" % (
                       d.n_ticks(), fmt(d.tick), fmt(per), fmt(d.T + d.c_mean))]
            if d.question == "drift":
                why.append("dérive après %d périodes : %d × %s = **%s ms**" % (
                    d.k_ask, d.k_ask, fmt(per - d.T), fmt(real)))
        elif d.question == "ticks":
            best = d.best_ticks()
            ans = "n = %s (tu as dit %s)" % (" ou ".join(map(str, best)), fmt(v))
            why = ["période ≈ (⌊(C + gigue)/tick⌋ + n) × tick : n = %s donne %s ms ; n = %d "
                   "donnerait %s ms" % (" ou ".join(map(str, best)), fmt(d.mean_period(best[0])),
                                         d.n_ticks(), fmt(d.mean_period())),
                   "fragile : si C change, la période change → vTaskDelayUntil(&next, %d) (§3.9)"
                   % d.n_ticks()]
        else:
            ab = d.absolute_offsets()
            st = d.absolute_starts()[d.k0]
            why = ["job %d : démarre à %s ms, dure %s ms → finit à %s ms, après son réveil prévu "
                   "à %s ms" % (d.k0, fmt(st), fmt(d.C[d.k0]), fmt(st + d.C[d.k0]),
                                fmt((d.k0 + 1) * d.T)),
                   "vTaskDelayUntil ne bloque pas (date passée) : job %d en retard de **%s ms**"
                   % (d.k0 + 1, fmt(ab[d.k0 + 1])),
                   "next avance toujours de T : job %d décalé de **%s ms**, pas de dérive cumulée "
                   "(§3.9)" % (d.k0 + 2, fmt(ab[d.k0 + 2]))]
        self.mark(ok, ans, why, "drift/%s/%s" % (d.kind, d.question))
        self.clear_controls()
        self.animate_drift()

    def animate_drift(self):
        if self.shown < self.dr.periods:
            self.shown += 1
            self.draw_drift()
            self.anim_job = self.root.after(150, self.animate_drift)
        else:
            self.anim_job = None
            self.next_button()


def screenshot(root, path):
    """Save a capture of the window (used by --smoke --shot)."""
    try:
        import time
        from PIL import ImageGrab
        root.geometry("+0+0")
        root.attributes("-topmost", True)
        root.lift()
        for _ in range(10):
            root.update()
            time.sleep(0.1)
        x, y = root.winfo_rootx(), root.winfo_rooty()
        ImageGrab.grab(bbox=(x, y, x + root.winfo_width(), y + root.winfo_height())).save(path)
        print("screenshot:", path)
    except Exception as exc:          # no screen grabber: not an error of the game
        print("screenshot skipped:", exc)


def smoke(root, app, shot=None):
    import tempfile
    from pathlib import Path
    errors = []
    root.report_callback_exception = lambda exc, val, tb: errors.append(repr(val))
    # never touch the player's progress file
    app.cov.path = Path(tempfile.mkdtemp()) / "cov.json"
    app.cov.status = {}

    class Ev:
        x = 500

    def answer_jitter():
        sc = app.sc
        if app.q1 == "atleast":
            app.a_atleast(sc.n + 1)
        elif app.q1 == "atleast_ms":
            app.a_atleast_ms(ticks_for_at_least_ms(app.x_ms, sc.T))
        else:
            app.a_interval(wait_bounds(sc.n, sc.T))
        Ev.x = app.x(sc.wake_tick() * sc.T)
        app.on_click(Ev)
        app.a_case(sc.classify())

    def answer_drift():
        d = app.dr
        app.a_which(d.relative_is if app.q1_rel else 1 - d.relative_is)
        app.entry.insert(0, fmt(d.answer()))
        app.a_drift()

    root.update()
    app.cov._toggle()                     # open the panel
    root.update()
    w = root.winfo_reqwidth()
    assert w <= 1280, "window too wide with the panel open: %d px" % w
    h_seen = []
    for k in range(40):                   # play many rounds through the real callbacks
        app.rounds_done = 0
        app.set_mode("jitter")
        answer_jitter()
        if k < 5:
            root.update()
            h_seen.append(root.winfo_reqheight())
        app.set_mode("drift")
        answer_drift()
        if k < 5:
            root.update()
            h_seen.append(root.winfo_reqheight())
    # double-click on every case of the panel replays exactly that case
    for row, cid in enumerate(app.cov._row_ids):
        if cid is None:
            continue
        app.cov.listbox.selection_clear(0, "end")
        app.cov.listbox.selection_set(row)
        app.cov._clicked()                 # what the <Double-Button-1> binding calls
        assert cid in dict(round_specs(app.mode))[app.spec], (cid, app.spec)
        app.rounds_done = 0
        answer_jitter() if app.mode == "jitter" else answer_drift()
        assert app.cov.status.get(cid) == "ok", cid
    assert not app.cov.todo(), app.cov.todo()
    app.cov.reset()
    app.score = app.total = 0
    app.cov._pick_random_todo()
    root.update()
    app.rounds_done = 0
    app.set_mode("jitter")
    sc = app.sc
    app.a_interval((-1, -1))              # a wrong answer, to show the explanation layout
    app.score = app.total = 99        # widest score label
    app.update_score()
    root.update()
    w = root.winfo_reqwidth()
    app.score, app.total = 0, 1
    app.update_score()
    assert w <= 1280, (w, [(c.winfo_class(), c.winfo_reqwidth()) for c in root.winfo_children()],
                       [(c.winfo_class(), c.winfo_reqwidth()) for c in app.cov.body.winfo_children()])
    if shot:
        screenshot(root, shot)
    assert max(h_seen) <= 800, max(h_seen)
    print("tick.py smoke: %s, width %d px, max height %d px" % (
        "OK" if not errors else "ERRORS %s" % errors, w, max(h_seen)))
    root.destroy()
    return not errors


def main():
    ap = argparse.ArgumentParser(description="La gigue du tick (SysTRe 3.9)")
    ap.add_argument("--selftest", action="store_true", help="test the logic without a window")
    ap.add_argument("--smoke", action="store_true", help="drive the window briefly then quit")
    ap.add_argument("--shot", help="with --smoke: save a screenshot to this file")
    args = ap.parse_args()
    if args.selftest:
        selftest()
        selftest_coverage()
        return 0
    import tkinter as tk
    root = tk.Tk()
    app = App(root)
    if args.smoke:
        res = []
        def run():
            try:
                res.append(smoke(root, app, args.shot))
            except Exception:
                import traceback
                traceback.print_exc()
                root.destroy()
        root.after(200, run)
        root.mainloop()
        return 0 if res and res[0] else 1
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
