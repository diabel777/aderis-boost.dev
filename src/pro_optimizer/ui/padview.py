"""Rysunek pada (Canvas) wzorowany na DualSense: korpus, touchpad z paskiem świetlnym po bokach (kolor na żywo),
5 białych diod gracza pod touchpadem (wskaźnik baterii), przyciski, drążki, bateria i stan połączenia."""
from __future__ import annotations

import tkinter as tk

from . import theme
from .theme import c

# połowa obrysu (lewa strona; x względem środka, y od góry rysunku) - lustrzane odbicie daje prawą
_HALF = [(-70, 30), (-150, 24), (-196, 34), (-236, 74), (-258, 140), (-262, 204), (-246, 246), (-214, 262),
         (-182, 246), (-156, 206), (-128, 176), (-92, 168)]


def _hex(rgb) -> str:
    return "#%02X%02X%02X" % tuple(max(0, min(255, int(x))) for x in rgb)


def _mid(a, b, t):
    return [x + (y - x) * t for x, y in zip(a, b)]


class PadView(tk.Canvas):
    def __init__(self, master, width: int = 560, height: int = 320):
        super().__init__(master, width=width, height=height, bg=c.card, highlightthickness=0)
        self.W, self.H = width, height
        self.state = {"rgb": (0, 0, 0), "segs": None, "pct": None, "conn": False, "name": "", "charging": False, "leds": None}
        self.show()

    def show(self, rgb=None, segs="keep", pct="keep", conn=None, name=None, charging=None, leds="keep") -> None:
        st = self.state
        if rgb is not None:
            st["rgb"] = rgb
        if segs != "keep":
            st["segs"] = segs
        if pct != "keep":
            st["pct"] = pct
        if conn is not None:
            st["conn"] = conn
        if name is not None:
            st["name"] = name
        if charging is not None:
            st["charging"] = charging
        if leds != "keep":
            st["leds"] = leds
        self._draw()

    # ------------------------------------------------------------------ rysowanie
    def _poly(self, pts, **kw):
        flat = [v for p in pts for v in p]
        return self.create_polygon(flat, smooth=True, splinesteps=20, **kw)

    def _draw(self) -> None:
        self.delete("all")
        st, W = self.state, self.W
        on = st["conn"]
        cx = W / 2
        rgb = list(st["rgb"]) if on else [0, 0, 0]
        glow_on = on and sum(rgb) > 30

        body = "#24262c" if on else "#2a2c32"
        rim = "#4a4d57" if on else "#3a3c43"
        panel = "#33363e" if on else "#30323a"

        # poświata koloru paska na tle (kilka warstw, każda bliżej tła)
        if glow_on:
            for i in range(8, 0, -1):
                k = min(0.4, 0.04 * (9 - i))
                col = theme.blend(c.card, _hex(rgb), k)
                r = 36 + i * 13
                self.create_oval(cx - r * 1.6, 110 - r * 0.55, cx + r * 1.6, 110 + r * 0.55, fill=col, outline="")

        # korpus
        pts = [(cx + x, y) for x, y in _HALF] + [(cx - x, y) for x, y in reversed(_HALF)]
        self._poly([(x + 2, y + 5) for x, y in pts], fill=theme.blend(c.card, "#000000", 0.5), outline="")   # cień
        self._poly(pts, fill=body, outline=rim, width=2)
        # górna krawędź (ramiona L1 / R1)
        for sx in (-1, 1):
            x0 = cx + sx * 150
            self.create_rectangle(x0 - 44, 14, x0 + 44, 28, fill=panel, outline=rim, width=1)

        # touchpad
        tp = [(cx - 100, 40), (cx + 100, 40), (cx + 112, 70), (cx + 100, 118), (cx - 100, 118), (cx - 112, 70)]
        self._poly(tp, fill=panel, outline=rim, width=1)

        # pasek świetlny: dwie łukowate belki po bokach touchpada (kolor na żywo albo paleta rozłożona wzdłuż)
        self._lightbar(cx, rgb, st["segs"], on)

        # 5 diod gracza pod touchpadem
        mask = st["leds"]
        for i in range(5):
            x = cx - 36 + i * 18
            lit = bool(mask is not None and mask & (1 << i)) if on else False
            self.create_oval(x - 4, 126, x + 4, 134, fill="#FFFFFF" if lit else "#4b4e58", outline="#c8cbd6" if lit else "#3d4048")
            if lit:
                self.create_oval(x - 8, 122, x + 8, 138, outline="#6f7690")

        # przyciski systemowe
        self.create_oval(cx - 9, 164, cx + 9, 182, fill="#17181c", outline=rim)                       # PS
        self.create_text(cx, 173, text="PS", fill="#9aa0b4", font=("Segoe UI", 7, "bold"))
        for sx in (-1, 1):
            self.create_rectangle(cx + sx * 128 - 7, 52, cx + sx * 128 + 7, 76, fill="#17181c", outline=rim)   # Create/Options
        # głośniczek
        for r_ in range(3):
            for c_ in range(5):
                self.create_oval(cx - 16 + c_ * 8, 190 + r_ * 6, cx - 13 + c_ * 8, 193 + r_ * 6, fill="#17181c", outline="")

        # D-pad
        dx, dy = cx - 150, 86
        for x0, y0, x1, y1 in ((-8, -26, 8, 26), (-26, -8, 26, 8)):
            self.create_rectangle(dx + x0, dy + y0, dx + x1, dy + y1, fill="#14151a", outline=rim)
        self.create_rectangle(dx - 7, dy - 7, dx + 7, dy + 7, fill="#14151a", outline="")
        # przyciski akcji z symbolami
        fx, fy = cx + 150, 86
        for ox, oy, sym, col in ((0, -26, "△", "#3FD0B5"), (26, 0, "○", "#FF6F7D"), (0, 26, "✕", "#6EA8FF"), (-26, 0, "□", "#E09BFF")):
            self.create_oval(fx + ox - 14, fy + oy - 14, fx + ox + 14, fy + oy + 14, fill="#14151a", outline=rim)
            self.create_text(fx + ox, fy + oy, text=sym, fill=col, font=("Segoe UI Symbol", 12, "bold"))
        # drążki
        for sx in (-62, 62):
            x0, y0 = cx + sx, 168
            self.create_oval(x0 - 34, y0 - 34, x0 + 34, y0 + 34, fill="#1a1b20", outline=rim, width=2)
            self.create_oval(x0 - 24, y0 - 24, x0 + 24, y0 + 24, fill="#2b2d34", outline="#555966")
            self.create_oval(x0 - 12, y0 - 12, x0 + 12, y0 + 12, fill="#23252b", outline="#3c3f48")

        # podpis i bateria
        txt = c.text if on else c.muted
        name = st["name"] or ("Brak pada - podłącz kablem lub Bluetooth" if not on else "Pad")
        self.create_text(cx, 292, text=name, fill=txt, font=("Segoe UI", 10, "bold"))
        pct = st["pct"]
        if on and pct is not None:
            self._battery(W - 100, 4, pct, st["charging"])

    def _lightbar(self, cx, rgb, segs, on) -> None:
        for sx in (-1, 1):
            xs = [cx + sx * 104, cx + sx * 113, cx + sx * 107, cx + sx * 96]     # łuk wzdłuż skosu touchpada
            ys = [42, 70, 100, 120]
            n = 16
            for i in range(n):
                f0, f1 = i / n, (i + 1) / n
                x0, y0 = self._curve(xs, ys, f0)
                x1, y1 = self._curve(xs, ys, f1)
                if on and segs:
                    pos = f0 * (len(segs) - 1)
                    a, b = segs[int(pos)], segs[min(len(segs) - 1, int(pos) + 1)]
                    col = _mid(a, b, pos - int(pos))
                else:
                    col = rgb if on else [58, 60, 68]
                if on and sum(col) > 30:
                    self.create_line(x0, y0, x1, y1, fill=_hex(_mid([36, 38, 44], col, 0.35)), width=13, capstyle="round")
                self.create_line(x0, y0, x1, y1, fill=_hex(col), width=5, capstyle="round")

    @staticmethod
    def _curve(xs, ys, f):
        n = len(xs) - 1
        i = min(n - 1, int(f * n))
        u = f * n - i
        return xs[i] + (xs[i + 1] - xs[i]) * u, ys[i] + (ys[i + 1] - ys[i]) * u

    def _battery(self, x, y, pct, charging) -> None:
        col = c.danger if pct <= 15 and not charging else (c.success if pct > 40 or charging else "#FFB020")
        self.create_rectangle(x, y, x + 54, y + 22, outline=c.text, width=2)
        self.create_rectangle(x + 54, y + 6, x + 58, y + 16, fill=c.text, outline="")
        self.create_rectangle(x + 3, y + 3, x + 3 + 48 * max(0, min(100, pct)) / 100, y + 19, fill=col, outline="")
        self.create_text(x + 27, y + 11, text=f"{'+' if charging else ''}{pct}%", fill="#FFFFFF", font=("Segoe UI", 9, "bold"))
