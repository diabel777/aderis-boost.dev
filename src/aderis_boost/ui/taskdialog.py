"""Animowane okno zadania (zwalnianie RAM, czyszczenie dysku): kości pamięci albo pierścień dysku, licznik zwolnionego miejsca,
pasek postępu i na żywo to, co aplikacja akurat robi. Okno nie blokuje aplikacji."""
from __future__ import annotations

import math
import tkinter as tk
from typing import Optional

import customtkinter as ctk

from . import theme, widgets as w
from .theme import c


def _ease(cur: float, target: float, k: float = 0.14) -> float:
    return target if abs(target - cur) < 0.006 else cur + (target - cur) * k


class TaskDialog(ctk.CTkToplevel):
    def __init__(self, app, title: str, kind: str = "ram", subtitle: str = ""):
        super().__init__(app)
        self.app, self.kind = app, kind
        self.title(title)
        self.configure(fg_color=c.bg)
        self.resizable(False, False)
        self.transient(app)
        W, H = 520, (440 if kind == 'ram' else 560)
        app.update_idletasks()
        x = app.winfo_rootx() + (app.winfo_width() - W) // 2
        y = app.winfo_rooty() + max(20, (app.winfo_height() - H) // 3)
        self.geometry(f"{W}x{H}+{max(0, x)}+{max(0, y)}")
        box = w.card(self)
        box.pack(fill="both", expand=True, padx=12, pady=12)
        head = ctk.CTkFrame(box, fg_color="transparent")
        head.pack(fill="x", padx=22, pady=(18, 0))
        self.h_title = w.label(head, title, "heading", c.text, "bold")
        self.h_title.pack(side="left")
        self.h_pct = w.label(head, "0%", "heading", c.text, "bold")
        self.h_pct.pack(side="right")
        self.h_sub = w.label(box, subtitle, "small", c.muted)
        self.h_sub.pack(fill="x", padx=22)
        self.h_delta = w.label(box, "", "heading", c.accent, "bold", anchor="e")
        self.h_delta.pack(fill="x", padx=22)
        self.cv = tk.Canvas(box, width=300, height=230, bg=c.card, highlightthickness=0)
        self.cv.pack(pady=(4, 0))
        self.bar = w.progress(box)
        self.bar.set(0)
        self.bar.pack(fill="x", padx=22, pady=(8, 6))
        self.status = w.label(box, "Start…", "small", c.muted)
        self.status.pack(fill="x", padx=22)
        self.log_box = None
        if kind == "disk":
            self.log_box = ctk.CTkTextbox(box, height=120, fg_color=theme.blend(c.card, "#000000", 0.35), text_color=c.muted,
                                          font=("Consolas", 11), wrap="word")
            self.log_box.pack(fill="x", padx=22, pady=(8, 0))
            self.log_box.configure(state="disabled")
        self.btn = w.button(box, "Zamknij", self.destroy, "primary", height=40, width=200)
        self.btn.pack(pady=(14, 18))
        self.btn.configure(state="disabled")
        # stan animacji
        self.frac = self.t_frac = 0.0
        self.used = self.t_used = 0.0
        self.ring = self.t_ring = 0.0
        self.mods: list = []
        self.center = ""
        self.chip = ""
        self.done = False
        self._phase = 0.0
        self._alive = True
        self.bind("<Destroy>", lambda e: setattr(self, "_alive", False) if e.widget is self else None)
        self.after(30, self._frame)

    # ------------------------------------------------------------------ API (wywoływać z wątku UI)
    def progress(self, frac: float, text: str = "") -> None:
        self.t_frac = max(0.0, min(1.0, frac))
        if text:
            self.status.configure(text=text)

    def memory(self, used_frac: float, mods: Optional[list] = None) -> None:
        self.t_used = max(0.0, min(1.0, used_frac))
        if mods is not None:
            self.mods = mods
        if not self.used:
            self.used = self.t_used

    def disk(self, used_frac: float, label: str) -> None:
        self.t_ring = max(0.0, min(1.0, used_frac))
        self.ring = self.ring or self.t_ring
        self.center = label

    def delta(self, text: str) -> None:
        self.h_delta.configure(text=text)

    def chip_text(self, text: str) -> None:
        self.chip = text

    def log(self, line: str, color: Optional[str] = None) -> None:
        if not self.log_box:
            return
        self.log_box.configure(state="normal")
        self.log_box.insert("end", line + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def finish(self, text: str) -> None:
        self.done = True
        self.t_frac = 1.0
        self.status.configure(text=text)
        self.h_title.configure(text=self.h_title.cget("text").replace("Zwolnij", "Zwolniono").replace("Czyszczenie", "Czyszczenie zakończone"))
        self.btn.configure(state="normal")

    # ------------------------------------------------------------------ animacja
    def _frame(self) -> None:
        if not self._alive:
            return
        try:
            self.frac = _ease(self.frac, self.t_frac)
            self.used = _ease(self.used, self.t_used, 0.08)
            self.ring = _ease(self.ring, self.t_ring, 0.08)
            self._phase += 0.12
            self.h_pct.configure(text=f"{round(self.frac * 100)}%")
            self.bar.set(self.frac)
            self._draw()
            self.after(33, self._frame)
        except tk.TclError:
            pass

    def _draw(self) -> None:
        cv = self.cv
        cv.delete("all")
        if self.kind == "ram":
            mods = self.mods or [{"slot": "RAM", "gb": 0, "now": 0}]
            n = min(len(mods), 4)
            x0 = 150 - n * 40
            for i, m in enumerate(mods[:n]):
                x = x0 + i * 80
                cv.create_text(x + 31, 8, text=m["slot"][-5:], fill=c.muted, font=("Segoe UI", 8))
                cv.create_rectangle(x, 18, x + 62, 168, outline=theme.blend(c.card, "#FFFFFF", 0.28), fill="#101216")
                h = int(146 * self.used)
                top = 166 - h
                cv.create_rectangle(x + 2, top, x + 60, 166, outline="", fill="#6dbb2b")
                if not self.done and self.frac < 1:                         # falująca „powierzchnia” podczas pracy
                    for k in range(6):
                        yy = top + math.sin(self._phase + k + i) * 2
                        cv.create_line(x + 2 + k * 10, yy, x + 12 + k * 10, yy, fill="#9be35a", width=2)
                for k in range(12):
                    cv.create_rectangle(x + 3 + k * 5, 176, x + 6 + k * 5, 181, outline="", fill="#d9a21b")
                if m.get("gb"):
                    cv.create_text(x + 31, 198, text=f"{m['gb']} GB", fill=c.text, font=("Segoe UI", 9, "bold"))
        else:
            cx, cy, r = 150, 105, 82
            col = "#ff5a52" if self.ring > 0.85 else ("#ffb020" if self.ring > 0.6 else "#34d17a")
            cv.create_oval(cx - r, cy - r, cx + r, cy + r, outline=theme.blend(c.card, "#FFFFFF", 0.12), width=18)
            cv.create_arc(cx - r, cy - r, cx + r, cy + r, start=90, extent=-359.9 * self.ring, style="arc", outline=col, width=18)
            for k in range(2):                                              # wirujący znacznik pracy
                if not self.done:
                    a = self._phase * 40 + k * 180
                    ex, ey = cx + (r - 38) * math.cos(math.radians(a)), cy - (r - 38) * math.sin(math.radians(a))
                    cv.create_oval(ex - 4, ey - 4, ex + 4, ey + 4, fill=col, outline="")
            cv.create_text(cx, cy - 6, text=self.center, fill=c.text, font=("Segoe UI", 26, "bold"))
            if self.chip:
                cv.create_rectangle(cx - 52, cy + 22, cx + 52, cy + 46, fill="#10301d", outline="#34d17a")
                cv.create_text(cx, cy + 34, text=self.chip, fill="#4dff8a", font=("Segoe UI", 10, "bold"))
