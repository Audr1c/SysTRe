"""Shared UI helpers for the SysTRe revision games.

RichText  : read-only text area with short lines, bullets and colour markup,
            so banners reuse the colour code of the drawings.
Coverage  : side panel listing every question/transition of a game, which ones
            were done (right / wrong) or never seen, with an anti-spoiler mode;
            clicking an item replays exactly that case. Progress persists in
            jeux/.couverture_<game>.json.

Markup for RichText.set(): one string, lines separated by "\n".
    "{RUNNING|RUNNING} : la tâche s'exécute"   -> word "RUNNING" in colour of key RUNNING
    "{#c0392b|texte}"                          -> literal colour
    "**gras**"                                 -> bold
    lines starting with "- "                   -> bullet
"""
import json
import os
import re
import sys
import tkinter as tk
from pathlib import Path

HERE = Path(__file__).resolve().parent
OK_COLOR = "#1e8449"
KO_COLOR = "#c0392b"
TODO_COLOR = "#7f8c8d"

# Portable font families (picked by platform, Tk root does not exist yet)
if os.name == "nt":
    SANS, MONO = "Segoe UI", "Consolas"
elif sys.platform == "darwin":
    SANS, MONO = "Helvetica", "Menlo"
else:
    SANS, MONO = "DejaVu Sans", "DejaVu Sans Mono"

_TOKEN = re.compile(r"\{([^|{}]+)\|([^{}]*)\}|\*\*([^*]+)\*\*")


class RichText(tk.Text):
    """Read-only multi-line label with colour markup (see module doc)."""

    def __init__(self, parent, palette=None, font=("Helvetica", 14), bg="#fdfdfd",
                 fg="#2c3e50", width=80, max_lines=6, **kw):
        super().__init__(parent, font=font, bg=bg, fg=fg, width=width, height=1, wrap="word",
                         relief="flat", highlightthickness=0, padx=10, pady=6, cursor="arrow", **kw)
        self.palette = dict(palette or {})
        self.max_lines = max_lines
        family, size = font[0], font[1]
        self.tag_configure("bold", font=(family, size, "bold"))
        self.tag_configure("bullet", lmargin1=12, lmargin2=30)
        self.config(state="disabled")

    def _color_tag(self, key):
        color = key if key.startswith("#") else self.palette.get(key, "#2c3e50")
        name = "c_" + color.lstrip("#")
        self.tag_configure(name, foreground=color)
        return name

    def set(self, markup, fg=None):
        self.config(state="normal")
        self.delete("1.0", "end")
        if fg:
            self.config(fg=fg)
        lines = markup.split("\n")
        for i, line in enumerate(lines):
            base = ()
            if line.startswith("- "):
                line = "• " + line[2:]
                base = ("bullet",)
            pos = 0
            for m in _TOKEN.finditer(line):
                if m.start() > pos:
                    self.insert("end", line[pos:m.start()], base)
                if m.group(3) is not None:
                    self.insert("end", m.group(3), base + ("bold",))
                else:
                    self.insert("end", m.group(2), base + (self._color_tag(m.group(1)), "bold"))
                pos = m.end()
            self.insert("end", line[pos:], base)
            if i < len(lines) - 1:
                self.insert("end", "\n")
        self.config(state="disabled")
        self._n_logical = len(lines)
        self._richtext_fit()

    def _richtext_fit(self, _ev=None):
        """Height = number of displayed (wrapped) lines; recomputed on resize."""
        self.update_idletasks()
        n = getattr(self, "_n_logical", 1)
        if self.winfo_width() > 1:
            n = int(self.count("1.0", "end", "displaylines")[0] or n)
        n = max(1, min(self.max_lines, n))
        if int(self.cget("height")) != n:
            self.config(height=n)
        if not getattr(self, "_fit_bound", False):
            self.bind("<Configure>", self._richtext_fit, add="+")
            self._fit_bound = True


class Coverage:
    """Track which items of a game were done, and show them in a side panel.

    items: list of dicts {"id": str, "group": str, "hidden": str, "full": str}
      hidden = label shown in anti-spoiler mode (the question only),
      full   = label with the answer.
    on_pick(item_id) is called when the player clicks an item.
    """

    def __init__(self, game, items, on_pick):
        self.game = game
        self.items = list(items)
        self.on_pick = on_pick
        self.path = HERE / f".couverture_{game}.json"
        self.status = {}          # id -> "ok" | "ko"
        self._load()
        self.panel = None
        self.spoiler_free = True

    # ---- persistence ----
    def _load(self):
        try:
            self.status = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.status = {}

    def _save(self):
        try:
            self.path.write_text(json.dumps(self.status, ensure_ascii=False, indent=1),
                                 encoding="utf-8")
        except OSError:
            pass

    # ---- logic ----
    def record(self, item_id, ok):
        """A right answer wins over an earlier wrong one; a wrong one marks 'ko' until redone."""
        self.status[item_id] = "ok" if ok else "ko"
        self._save()
        self.refresh()

    def todo(self):
        return [it["id"] for it in self.items if self.status.get(it["id"]) != "ok"]

    def counts(self):
        ok = sum(1 for it in self.items if self.status.get(it["id"]) == "ok")
        ko = sum(1 for it in self.items if self.status.get(it["id"]) == "ko")
        return ok, ko, len(self.items) - ok - ko

    def reset(self):
        self.status = {}
        self._save()
        self.refresh()

    # ---- UI ----
    def build(self, parent, bg="#f4f6f7", width=330):
        """Collapsible side panel. Returns the outer frame (pack it side='right')."""
        outer = tk.Frame(parent, bg=bg)
        self.toggle_btn = tk.Button(outer, text="◀ Couverture", font=("Helvetica", 11, "bold"),
                                    relief="flat", bg="#d5dbdb", command=self._toggle)
        self.toggle_btn.pack(side="top", fill="x")
        self.body = tk.Frame(outer, bg=bg, width=width)
        self.summary = tk.Label(self.body, font=("Helvetica", 11), bg=bg, justify="left")
        self.summary.pack(anchor="w", padx=6, pady=(6, 2))
        row = tk.Frame(self.body, bg=bg)
        row.pack(fill="x", padx=6)
        self.spoil_var = tk.BooleanVar(value=True)
        tk.Checkbutton(row, text="anti-spoiler", variable=self.spoil_var, bg=bg,
                       command=self._spoil_changed).pack(side="left")
        tk.Button(row, text="Au hasard (non faites)", relief="flat", bg="#aed6f1",
                  command=self._pick_random_todo).pack(side="left", padx=4)
        tk.Button(row, text="RAZ", relief="flat", bg="#f5b7b1",
                  command=self.reset).pack(side="left")
        tk.Label(self.body, text="double-clic = rejouer ce cas", bg=bg,
                 font=("Helvetica", 9)).pack(side="bottom")
        self.listbox = tk.Listbox(self.body, font=("Helvetica", 11), width=42, height=24,
                                  activestyle="none", selectmode="browse")
        sb = tk.Scrollbar(self.body, command=self.listbox.yview)
        self.listbox.config(yscrollcommand=sb.set)
        self.listbox.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=6)
        sb.pack(side="left", fill="y", pady=6)
        self.listbox.bind("<Double-Button-1>", self._clicked)
        self.listbox.bind("<Return>", self._clicked)
        self.panel = outer
        self._open = False
        self.refresh()
        return outer

    def _toggle(self):
        self._open = not self._open
        if self._open:
            self.body.pack(side="top", fill="both", expand=True)
            self.toggle_btn.config(text="▶ Couverture")
        else:
            self.body.pack_forget()
            self.toggle_btn.config(text="◀ Couverture")
        self.refresh()

    def _spoil_changed(self):
        self.spoiler_free = self.spoil_var.get()
        self.refresh()

    def _rows(self):
        rows, group = [], None
        for it in self.items:
            if it.get("group") != group:
                group = it.get("group")
                if group:
                    rows.append((None, f"── {group} ──"))
            st = self.status.get(it["id"])
            mark = {"ok": "✔", "ko": "✘"}.get(st, "○")
            label = it["hidden"] if (self.spoiler_free and st != "ok") else it["full"]
            rows.append((it["id"], f"{mark} {label}"))
        return rows

    def refresh(self):
        if self.panel is None:
            return
        ok, ko, todo = self.counts()
        self.summary.config(text=f"✔ {ok}   ✘ {ko}   ○ {todo}   (total {len(self.items)})")
        self._row_ids = []
        self.listbox.delete(0, "end")
        for item_id, text in self._rows():
            self.listbox.insert("end", text)
            self._row_ids.append(item_id)
            idx = self.listbox.size() - 1
            if item_id is None:
                self.listbox.itemconfig(idx, fg="#34495e", selectbackground="#ffffff")
            else:
                st = self.status.get(item_id)
                self.listbox.itemconfig(idx, fg={"ok": OK_COLOR, "ko": KO_COLOR}.get(st, TODO_COLOR))

    def _clicked(self, _ev=None):
        sel = self.listbox.curselection()
        if not sel:
            return
        item_id = self._row_ids[sel[0]]
        if item_id is not None:
            self.on_pick(item_id)

    def _pick_random_todo(self):
        import random
        todo = self.todo()
        if todo:
            self.on_pick(random.choice(todo))


def selftest():
    import tempfile
    cov = Coverage("selftest", [{"id": "a", "group": "G", "hidden": "q a", "full": "q a → x"},
                                {"id": "b", "group": "G", "hidden": "q b", "full": "q b → y"}],
                   on_pick=lambda i: None)
    cov.path = Path(tempfile.mkdtemp()) / "c.json"
    cov.status = {}
    cov.record("a", False)
    assert cov.counts() == (0, 1, 1) and set(cov.todo()) == {"a", "b"}
    cov.record("a", True)
    assert cov.counts() == (1, 0, 1) and cov.todo() == ["b"]
    rows = dict(cov._rows())
    assert rows["a"].endswith("q a → x") and rows["b"].endswith("q b")   # spoiler-free
    print("ui_common selftest OK")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(selftest())
