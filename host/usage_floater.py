"""Usage floater: a small desktop window with your AI tools' rolling usage limits.

Drag it anywhere. Right-click to pick which tools to show, toggle Always on top,
set opacity, refresh or exit. Double-click refreshes. Settings live in floater.json.
Tools are defined in providers.py (Claude and Codex so far).
"""
import argparse
import json
import sys
import threading
import time
import tkinter as tk
from pathlib import Path

from providers import PROVIDERS

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = ROOT / "floater.json"
DEFAULTS = {"x": None, "y": None, "topmost": True, "alpha": 0.92, "show": ["claude"]}

BG, FG, DIM, TRACK, RULE = "#16181d", "#e8e8ea", "#8a8f98", "#2a2e36", "#262a31"
GREEN, AMBER, RED = "#4fbf75", "#e0a43a", "#e0564b"
FONT = "Segoe UI"
BAR_W, BAR_H = 120, 6
RETRY_AFTER_ERROR = 60


def bar_color(pct: float) -> str:
    return RED if pct >= 90 else AMBER if pct >= 70 else GREEN


def fmt_left(secs) -> str:
    if secs is None:
        return ""
    if secs <= 0:
        return "now"
    d, rem = divmod(int(secs), 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {m:02d}m"
    return f"{m}m"


def short_error(err: str) -> str:
    if "429" in err:
        return "rate limited"
    if "login" in err.lower() or "sign in" in err.lower() or "401" in err:
        return "sign in needed"
    if "not found" in err.lower():
        return "not installed"
    return "error"


def load_settings() -> dict:
    try:
        cfg = {**DEFAULTS, **json.loads(SETTINGS.read_text(encoding="utf-8"))}
    except (OSError, ValueError):
        cfg = dict(DEFAULTS)
    cfg["show"] = [p for p in cfg["show"] if p in PROVIDERS] or ["claude"]
    return cfg


class Source:
    """One provider's latest reading and fetch state."""
    def __init__(self, pid):
        self.pid = pid
        self.name, self.read = PROVIDERS[pid]
        self.windows, self.last_ok, self.last_try, self.error, self.busy = None, 0.0, 0.0, None, False


class Floater:
    def __init__(self, interval: int):
        self.interval = interval
        self.cfg = load_settings()
        self.sources = {pid: Source(pid) for pid in PROVIDERS}

        self.root = tk.Tk()
        self.root.title("Usage floater")
        self.root.overrideredirect(True)
        self.root.configure(bg=BG)
        self.topmost = tk.BooleanVar(value=self.cfg["topmost"])
        self.root.attributes("-topmost", self.topmost.get())
        self.root.attributes("-alpha", self.cfg["alpha"])
        self.shown = {pid: tk.BooleanVar(value=pid in self.cfg["show"]) for pid in PROVIDERS}

        self.menu = tk.Menu(self.root, tearoff=0)
        self.menu.add_command(label="Refresh now", command=self.refresh_all)
        show = tk.Menu(self.menu, tearoff=0)
        for pid, (name, _) in PROVIDERS.items():
            show.add_checkbutton(label=name, variable=self.shown[pid], command=self.set_shown)
        self.menu.add_cascade(label="Show", menu=show)
        self.menu.add_checkbutton(label="Always on top", variable=self.topmost, command=self.set_topmost)
        opacity = tk.Menu(self.menu, tearoff=0)
        for a in (1.0, 0.92, 0.8, 0.65):
            opacity.add_command(label=f"{round(a * 100)}%", command=lambda a=a: self.set_alpha(a))
        self.menu.add_cascade(label="Opacity", menu=opacity)
        self.menu.add_separator()
        self.menu.add_command(label="Exit", command=self.quit)

        self.body = None
        self.build()
        self.place()
        self.tick()

    # ---- layout -------------------------------------------------------
    def build(self):
        if self.body:
            self.body.destroy()
        self.body = tk.Frame(self.root, bg=BG)
        self.body.pack(fill="both")
        self.views = {}
        for i, pid in enumerate(self.cfg["show"]):
            src = self.sources[pid]
            if i:
                tk.Frame(self.body, bg=RULE, height=1).pack(fill="x", padx=10, pady=(4, 0))
            head = tk.Frame(self.body, bg=BG)
            head.pack(fill="x", padx=10, pady=(6, 1))
            tk.Label(head, text=src.name.upper(), bg=BG, fg=FG, font=(FONT, 8, "bold")).pack(side="left")
            dot = tk.Label(head, text="●", bg=BG, fg=DIM, font=(FONT, 8))
            dot.pack(side="left", padx=(5, 0))
            status = tk.Label(head, text="loading", bg=BG, fg=DIM, font=(FONT, 8))
            status.pack(side="right")
            rows = []
            for _ in range(2):
                row = tk.Frame(self.body, bg=BG)
                row.pack(fill="x", padx=10, pady=1)
                label = tk.Label(row, text="", width=7, anchor="w", bg=BG, fg=DIM, font=(FONT, 9))
                label.pack(side="left")
                pct = tk.Label(row, text="--", width=4, anchor="e", bg=BG, fg=FG, font=(FONT, 9, "bold"))
                pct.pack(side="left")
                canvas = tk.Canvas(row, width=BAR_W, height=BAR_H, bg=BG, highlightthickness=0)
                canvas.pack(side="left", padx=8)
                canvas.create_rectangle(0, 0, BAR_W, BAR_H, fill=TRACK, width=0)
                fill = canvas.create_rectangle(0, 0, 0, BAR_H, fill=GREEN, width=0)
                left = tk.Label(row, text="", width=7, anchor="e", bg=BG, fg=DIM, font=(FONT, 9))
                left.pack(side="left")
                rows.append((label, pct, canvas, fill, left))
            self.views[pid] = (dot, status, rows)
        tk.Frame(self.body, bg=BG, height=6).pack()
        for w in self.all_widgets(self.root):
            w.bind("<ButtonPress-1>", self.drag_start)
            w.bind("<B1-Motion>", self.drag_move)
            w.bind("<ButtonRelease-1>", lambda e: self.save())
            w.bind("<Double-Button-1>", lambda e: self.refresh_all())
            w.bind("<Button-3>", self.show_menu)
        self.draw()

    def all_widgets(self, w):
        yield w
        for c in w.winfo_children():
            if not isinstance(c, tk.Menu):
                yield from self.all_widgets(c)

    def place(self):
        self.root.update_idletasks()
        w, h = self.root.winfo_reqwidth(), self.root.winfo_reqheight()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        x, y = self.cfg["x"], self.cfg["y"]
        if x is None or y is None or not (0 <= x <= sw - 40 and 0 <= y <= sh - 40):
            x, y = sw - w - 24, 24  # top right: Windows toasts cover the bottom right
        self.root.geometry(f"+{x}+{y}")

    # ---- interaction --------------------------------------------------
    def drag_start(self, e):
        self.offset = (e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y())

    def drag_move(self, e):
        self.root.geometry(f"+{e.x_root - self.offset[0]}+{e.y_root - self.offset[1]}")

    def show_menu(self, e):
        self.menu.tk_popup(e.x_root, e.y_root)

    def set_shown(self):
        show = [pid for pid in PROVIDERS if self.shown[pid].get()]
        if not show:  # keep at least one
            self.shown[self.cfg["show"][0]].set(True)
            return
        self.cfg["show"] = show
        self.save()
        self.build()

    def set_topmost(self):
        self.root.attributes("-topmost", self.topmost.get())
        self.save()

    def set_alpha(self, a):
        self.cfg["alpha"] = a
        self.root.attributes("-alpha", a)
        self.save()

    def save(self):
        self.cfg.update(x=self.root.winfo_x(), y=self.root.winfo_y(), topmost=self.topmost.get())
        try:
            SETTINGS.write_text(json.dumps(self.cfg, indent=2), encoding="utf-8")
        except OSError:
            pass

    def quit(self):
        self.save()
        self.root.destroy()

    # ---- data ---------------------------------------------------------
    def refresh_all(self):
        for pid in self.cfg["show"]:
            self.refresh(self.sources[pid])

    def refresh(self, src):
        if src.busy:
            return
        src.busy, src.last_try = True, time.time()
        self.draw()
        threading.Thread(target=self.fetch, args=(src,), daemon=True).start()

    def fetch(self, src):
        try:
            windows, error = src.read(), None
        except Exception as e:  # network, login or parse problems all show the same way
            windows, error = None, str(e) or type(e).__name__
        self.root.after(0, self.fetched, src, windows, error)

    def fetched(self, src, windows, error):
        src.busy = False
        if windows is not None:
            src.windows, src.last_ok, src.error = windows, time.time(), None
        else:
            src.error = error
        self.draw()

    def draw(self):
        now = time.time()
        for pid, (dot, status, rows) in self.views.items():
            src = self.sources[pid]
            for i, (label, pct_l, canvas, fill, left_l) in enumerate(rows):
                w = src.windows[i] if src.windows and i < len(src.windows) else None
                if not w:
                    label.config(text="" if src.windows else ("Session", "Week")[i])
                    pct_l.config(text="--", fg=FG)
                    canvas.coords(fill, 0, 0, 0, BAR_H)
                    left_l.config(text="")
                    continue
                pct = max(0.0, min(100.0, w["pct"]))
                label.config(text=w["label"])
                pct_l.config(text=f"{round(pct)}%", fg=bar_color(pct) if pct >= 70 else FG)
                canvas.coords(fill, 0, 0, BAR_W * pct / 100, BAR_H)
                canvas.itemconfig(fill, fill=bar_color(pct))
                left_l.config(text=fmt_left(w["reset"] - now if w["reset"] else None))

            age = now - src.last_ok if src.last_ok else None
            if src.busy:
                status.config(text="updating")
            elif src.error:
                dot.config(fg=RED if age is None or age > 2.5 * self.interval else AMBER)
                status.config(text=short_error(src.error))
            elif age is not None:
                dot.config(fg=AMBER if age > 2.5 * self.interval else GREEN)
                status.config(text=time.strftime("%H:%M", time.localtime(src.last_ok)))

    def tick(self):
        now = time.time()
        for pid in self.cfg["show"]:
            src = self.sources[pid]
            wait = RETRY_AFTER_ERROR if src.error else self.interval
            if not src.busy and now - src.last_try >= wait:
                self.refresh(src)
        self.draw()
        self.root.after(1000, self.tick)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--interval", type=int, default=120, help="seconds between reads (min 30)")
    args = ap.parse_args()
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    Floater(max(30, args.interval)).root.mainloop()


if __name__ == "__main__":
    main()
