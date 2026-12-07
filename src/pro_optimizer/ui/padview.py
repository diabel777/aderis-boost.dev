"""Rysunek pada (Canvas): kontur DualSense/DualShock z żywym kolorem paska, baterią i stanem połączenia."""
from __future__ import annotations

import tkinter as tk

from . import theme
from .theme import c


def _hex(rgb) -> str:
    return "#%02X%02X%02X" % tuple(max(0, min(255, int(x))) for x in rgb)


class PadView(tk.Canvas):
    W, H = 560, 320

    def __init__(self, master, width: int = 560, height: int = 320):
        super().__init__(master, width=width, height=height, bg=c.card, highlightthickness=0)
        self.W, self.H = width, height
        self.state = {"rgb": (0, 0, 0), "segs": None, "pct": None, "conn": False, "name": "", "charging": False}
        self.show()

    # ------------------------------------------------------------------ rysowanie
    def show(self, rgb=None, segs=None, pct="keep", conn=None, name=None, charging=None) -> None:
        st = self.state
        if rgb is not None:
            st["rgb"] = rgb
        st["segs"] = segs
        if pct != "keep":
            st["pct"] = pct
        if conn is not None:
            st["conn"] = conn
        if name is not None:
            st["name"] = name
        if charging is not None:
            st["charging"] = charging
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        st, W = self.state, self.W
        H = self.H - 56                      # rysunek pada; pod nim miejsce na podpis, nad nim na baterię
        cx = W / 2
        on = st["conn"]
        body = theme.blend(c.card, "#FFFFFF", 0.80 if on else 0.30)
        edge = theme.blend(body, "#000000", 0.28)
        dark = theme.blend(body, "#000000", 0.78)
        rgb = st["rgb"] if on else (0, 0, 0)

        # poświata za padem (kolor paska rozlewa się na tło)
        if on and sum(rgb) > 30:
            for i in range(9, 0, -1):
                k = 0.045 * (10 - i)
                col = theme.blend(c.card, _hex(rgb), min(0.5, k))
                r = 40 + i * 12
                self.create_oval(cx - r * 1.45, H * 0.46 - r * 0.62, cx + r * 1.45, H * 0.46 + r * 0.62, fill=col, outline="")

        # uchwyty i korpus
        self.create_oval(cx - 262, H * 0.40, cx - 120, H * 0.98, fill=body, outline=edge, width=2)
        self.create_oval(cx + 120, H * 0.40, cx + 262, H * 0.98, fill=body, outline=edge, width=2)
        self.create_rectangle(cx - 190, H * 0.10, cx + 190, H * 0.82, fill=body, outline="", width=0)
        self.create_oval(cx - 250, H * 0.10, cx - 120, H * 0.60, fill=body, outline="")
        self.create_oval(cx + 120, H * 0.10, cx + 250, H * 0.60, fill=body, outline="")
        self.create_line(cx - 190, H * 0.10, cx + 190, H * 0.10, fill=edge, width=2)
        # ramiona L1/R1
        for sx in (-1, 1):
            x0 = cx + sx * 150
            self.create_rectangle(x0 - 48, H * 0.045, x0 + 48, H * 0.12, fill=dark, outline=edge, width=1)

        # touchpad + pasek świetlny po obu stronach
        self.create_rectangle(cx - 95, H * 0.14, cx + 95, H * 0.44, fill=theme.blend(body, "#000000", 0.14), outline=edge, width=2)
        segs = st["segs"]
        self._lightbar(cx, H, rgb, segs, on)

        # D-pad
        dx, dy = cx - 150, H * 0.42
        for ox, oy in ((0, -18), (0, 18), (-18, 0), (18, 0)):
            self.create_rectangle(dx + ox - 9, dy + oy - 9, dx + ox + 9, dy + oy + 9, fill=dark, outline="")
        self.create_rectangle(dx - 9, dy - 9, dx + 9, dy + 9, fill=dark, outline="")
        # przyciski
        fx, fy = cx + 150, H * 0.42
        for ox, oy, col in ((0, -22, "#3FD0B5"), (22, 0, "#FF6F7D"), (0, 22, "#6EA8FF"), (-22, 0, "#E09BFF")):
            self.create_oval(fx + ox - 11, fy + oy - 11, fx + ox + 11, fy + oy + 11, fill=dark, outline=col if on else edge, width=2)
        # drążki
        for sx in (-55, 55):
            x0, y0 = cx + sx, H * 0.66
            self.create_oval(x0 - 30, y0 - 30, x0 + 30, y0 + 30, fill=theme.blend(body, "#000000", 0.55), outline=edge, width=2)
            self.create_oval(x0 - 19, y0 - 19, x0 + 19, y0 + 19, fill=dark, outline=theme.blend(dark, "#FFFFFF", 0.2), width=1)
        # przycisk PS
        self.create_oval(cx - 8, H * 0.50, cx + 8, H * 0.50 + 16, fill=dark, outline="")

        self.move("all", 0, 34)
        H = self.H
        # etykiety
        txt_col = c.text if on else c.muted
        name = st["name"] or ("Brak pada - podłącz kablem lub Bluetooth" if not on else "Pad")
        self.create_text(cx, H - 8, text=name, fill=txt_col, font=("Segoe UI", 10, "bold"), anchor="s")
        pct = st["pct"]
        if on and pct is not None:
            self._battery(W - 96, 6, pct, st["charging"])

    def _lightbar(self, cx, H, rgb, segs, on) -> None:
        """Dwie pionowe belki przy touchpadzie. `segs` = lista kolorów palety rozłożona wzdłuż paska (tylko podgląd)."""
        for sx in (-1, 1):
            x = cx + sx * 108
            top, bot = H * 0.14, H * 0.44
            n = 14
            for i in range(n):
                y0 = top + (bot - top) * i / n
                y1 = top + (bot - top) * (i + 1) / n
                if segs and on:
                    pos = i / max(1, n - 1) * (len(segs) - 1)
                    a = segs[int(pos)]
                    b = segs[min(len(segs) - 1, int(pos) + 1)]
                    f = pos - int(pos)
                    col = _hex([p + (q - p) * f for p, q in zip(a, b)])
                else:
                    col = _hex(rgb) if on else theme.blend(c.card, "#000000", 0.3)
                self.create_rectangle(x - 4, y0, x + 4, y1 + 1, fill=col, outline="")

    def _battery(self, x, y, pct, charging) -> None:
        col = c.danger if pct <= 15 and not charging else (c.success if pct > 40 or charging else "#FFB020")
        self.create_rectangle(x, y, x + 54, y + 22, outline=c.text, width=2)
        self.create_rectangle(x + 54, y + 6, x + 58, y + 16, fill=c.text, outline="")
        self.create_rectangle(x + 3, y + 3, x + 3 + 48 * max(0, min(100, pct)) / 100, y + 19, fill=col, outline="")
        self.create_text(x + 27, y + 11, text=f"{'⚡' if charging else ''}{pct}%", fill=c.text if pct > 50 else c.text,
                         font=("Segoe UI", 10, "bold"))
