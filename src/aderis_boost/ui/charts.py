"""Proste, ładne wykresy rysowane na Canvas: miniwykres na żywo (Spark), słupki (BarChart) i linia historii (LineChart)."""
from __future__ import annotations

import tkinter as tk

from . import theme
from .theme import c


def _fmt(v: float) -> str:
    if v >= 100000:
        return f"{v / 1000:.0f}k"
    if v >= 1000:
        return f"{v:,.0f}".replace(",", " ")
    return f"{v:.1f}" if v < 100 else f"{v:.0f}"


class Spark(tk.Canvas):
    """Mały wykres na żywo: nazwa testu, bieżąca wartość i krzywa z kolejnych pomiarów."""

    def __init__(self, master, title: str, unit: str, color: str = None, **kw):
        super().__init__(master, height=86, bg=c.card, highlightthickness=0, **kw)
        self.title, self.unit, self.color = title, unit, color or c.accent
        self.values: list[float] = []
        self.active = False
        self.bind("<Configure>", lambda _e: self.redraw())

    def reset(self) -> None:
        self.values, self.active = [], False
        self.redraw()

    def push(self, v: float) -> None:
        self.values.append(v)
        self.active = True
        self.redraw()

    def set(self, values: list) -> None:
        self.values, self.active = list(values), False
        self.redraw()

    def redraw(self) -> None:
        self.delete("all")
        wd, ht = max(self.winfo_width(), 120), 86
        self.create_text(8, 10, text=self.title, anchor="w", fill=c.muted, font=("Segoe UI", 9, "bold"))
        cur = self.values[-1] if self.values else None
        if cur is not None:
            avg = sum(self.values) / len(self.values)
            self.create_text(wd - 8, 10, text=f"{_fmt(avg if not self.active else cur)} {self.unit}", anchor="e", fill=c.text, font=("Segoe UI", 10, "bold"))
        x0, x1, y0, y1 = 8, wd - 8, 24, ht - 8
        self.create_line(x0, y1, x1, y1, fill=theme.blend(c.card, "#FFFFFF", 0.14))
        if len(self.values) < 2:
            if self.active:
                self.create_text((x0 + x1) / 2, (y0 + y1) / 2, text="mierzę…", fill=c.muted, font=("Segoe UI", 9))
            return
        vmax = max(self.values) or 1
        n = len(self.values)
        pts = [(x0 + (x1 - x0) * i / (n - 1), y1 - (y1 - y0) * v / vmax) for i, v in enumerate(self.values)]
        poly = [x0, y1] + [co for p in pts for co in p] + [x1, y1]
        self.create_polygon(poly, fill=theme.blend(c.card, self.color, 0.22), outline="")
        self.create_line([co for p in pts for co in p], fill=self.color, width=2, smooth=True)
        if self.active:
            x, y = pts[-1]
            self.create_oval(x - 4, y - 4, x + 4, y + 4, fill=self.color, outline="")


class BarChart(tk.Canvas):
    """Poziome słupki: (nazwa, wartość, kolor, opis po prawej)."""

    def __init__(self, master, **kw):
        super().__init__(master, height=140, bg=c.card, highlightthickness=0, **kw)
        self.rows: list = []
        self.bind("<Configure>", lambda _e: self.redraw())

    def set(self, rows: list) -> None:
        self.rows = rows
        self.configure(height=max(60, 14 + 34 * len(rows)))
        self.redraw()

    def redraw(self) -> None:
        self.delete("all")
        wd = max(self.winfo_width(), 300)
        vmax = max((r[1] for r in self.rows), default=1) or 1
        left, right = 110, 170
        for i, (name, val, col, note) in enumerate(self.rows):
            y = 14 + i * 34
            self.create_text(6, y + 11, text=name, anchor="w", fill=c.text, font=("Segoe UI", 10, "bold"))
            self.create_rectangle(left, y + 2, wd - right, y + 20, fill=theme.blend(c.card, "#FFFFFF", 0.08), outline="")
            wbar = max(2, (wd - right - left) * val / vmax)
            self.create_rectangle(left, y + 2, left + wbar, y + 20, fill=col, outline="")
            self.create_text(left + wbar + 8, y + 11, text=_fmt(val), anchor="w", fill=c.text, font=("Segoe UI", 10, "bold"))
            self.create_text(wd - 6, y + 11, text=note, anchor="e", fill=c.muted, font=("Segoe UI", 9))


class LineChart(tk.Canvas):
    """Wynik łączny w kolejnych testach (historia)."""

    def __init__(self, master, **kw):
        super().__init__(master, height=170, bg=c.card, highlightthickness=0, **kw)
        self.points: list = []              # [(etykieta, wartość)]
        self.bind("<Configure>", lambda _e: self.redraw())

    def set(self, points: list) -> None:
        self.points = points
        self.redraw()

    def redraw(self) -> None:
        self.delete("all")
        wd, ht = max(self.winfo_width(), 300), 170
        x0, x1, y0, y1 = 46, wd - 20, 18, ht - 34
        if len(self.points) < 2:
            self.create_text(wd / 2, ht / 2, text="Wykres pojawi się po co najmniej dwóch testach.", fill=c.muted, font=("Segoe UI", 10))
            return
        vals = [p[1] for p in self.points]
        lo, hi = min(vals), max(vals)
        pad = (hi - lo) * 0.2 or hi * 0.1 or 1
        lo, hi = max(0, lo - pad), hi + pad
        for k in range(4):
            y = y0 + (y1 - y0) * k / 3
            self.create_line(x0, y, x1, y, fill=theme.blend(c.card, "#FFFFFF", 0.08))
            self.create_text(x0 - 6, y, text=_fmt(hi - (hi - lo) * k / 3), anchor="e", fill=c.muted, font=("Segoe UI", 8))
        n = len(self.points)
        pts = [(x0 + (x1 - x0) * i / (n - 1), y1 - (y1 - y0) * (v - lo) / (hi - lo)) for i, (_l, v) in enumerate(self.points)]
        self.create_polygon([x0, y1] + [co for p in pts for co in p] + [x1, y1], fill=theme.blend(c.card, c.accent, 0.2), outline="")
        self.create_line([co for p in pts for co in p], fill=c.accent, width=3, smooth=False)
        for (x, y), (lab, v) in zip(pts, self.points):
            self.create_oval(x - 4, y - 4, x + 4, y + 4, fill=c.accent, outline="#FFFFFF")
            self.create_text(x, y - 12, text=_fmt(v), fill=c.text, font=("Segoe UI", 8, "bold"))
        step = max(1, n // 6)
        for i in range(0, n, step):
            self.create_text(pts[i][0], y1 + 14, text=self.points[i][0], fill=c.muted, font=("Segoe UI", 8))
