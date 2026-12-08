"""Rysunek pada (Canvas + obraz z Pillow): DualSense z wygładzonym korpusem, cieniem, touchpadem, paskiem świetlnym po bokach
touchpada (kolor na żywo, z poświatą), 5 białymi diodami gracza (bateria), drążkami i przyciskami. Korpus jest renderowany raz
(w 3-krotnej rozdzielczości dla gładkich krawędzi), a na żywo dokładany jest tylko pasek, poświata i diody."""
from __future__ import annotations

import math
import tkinter as tk

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageTk

from .theme import c

DW, DH = 1180, 720            # współrzędne projektu (środek x = 590)
CX = DW / 2
SS = 3                         # supersampling

_HALF = [(0, 118), (-120, 104), (-250, 92), (-340, 92), (-410, 112), (-455, 160), (-488, 250), (-512, 360), (-520, 470),
         (-505, 570), (-455, 628), (-390, 640), (-330, 612), (-290, 540), (-258, 462), (-215, 410), (-150, 388), (-70, 382), (0, 380)]


def _hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _catmull(pts, n=14):
    out = []
    m = len(pts)
    for i in range(m):
        p0, p1, p2, p3 = pts[(i - 1) % m], pts[i], pts[(i + 1) % m], pts[(i + 2) % m]
        for k in range(n):
            t = k / n
            t2, t3 = t * t, t * t * t
            out.append(tuple(0.5 * ((2 * p1[j]) + (-p0[j] + p2[j]) * t + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t2
                                    + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t3) for j in (0, 1)))
    return out


def _silhouette():
    left = [(CX + x, y) for x, y in _HALF]
    right = [(CX - x, y) for x, y in reversed(_HALF[1:-1])]
    return _catmull(left + right)


def _vgrad(w, h, top, bottom):
    g = Image.new("RGB", (1, h))
    px = g.load()
    for y in range(h):
        t = y / max(1, h - 1)
        px[0, y] = tuple(round(a + (b - a) * t) for a, b in zip(top, bottom))
    return g.resize((w, h))


class _Art:
    """Gotowe warstwy (cache) w rozmiarze docelowym."""
    cache: dict = {}

    def __init__(self, W: int):
        self.W = W
        self.k = W / DW
        self.H = round(DH * self.k)
        s = self.k * SS
        big = (round(DW * s), round(DH * s))
        sc = lambda pts: [(x * s, y * s) for x, y in pts]
        sil = sc(_silhouette())

        mask = Image.new("L", big, 0)
        ImageDraw.Draw(mask).polygon(sil, fill=255)

        # korpus: pionowy gradient + jaśniejsza górna krawędź + ciemniejszy dół
        body = _vgrad(*big, (44, 46, 54), (20, 21, 26))
        # kształt przycisków i ramion zbudujemy na warstwie "detail"
        det = Image.new("RGBA", big, (0, 0, 0, 0))
        d = ImageDraw.Draw(det)

        def rr(x0, y0, x1, y1, r, fill, outline=None, w=0):
            d.rounded_rectangle([x0 * s, y0 * s, x1 * s, y1 * s], radius=r * s, fill=fill, outline=outline, width=round(w * s))

        # ramiona L1/R1 (za korpusem, wystają ponad górną krawędź)
        sh = Image.new("RGBA", big, (0, 0, 0, 0))
        dsh = ImageDraw.Draw(sh)
        for sx in (-1, 1):
            x0, x1 = sorted((CX + sx * 255, CX + sx * 440))
            dsh.rounded_rectangle([x0 * s, 58 * s, x1 * s, 112 * s], radius=22 * s, fill=(38, 40, 47, 255), outline=(78, 82, 94, 255), width=round(3 * s))
        # touchpad
        rr(CX - 205, 140, CX + 205, 312, 46, (30, 32, 38, 255), (66, 70, 82, 255), 3)
        rr(CX - 198, 147, CX + 198, 160, 6, (40, 42, 50, 255))                 # delikatny połysk górny
        # przyciski Create / Options
        for sx in (-1, 1):
            rr(CX + sx * 290 - 11, 176, CX + sx * 290 + 11, 238, 11, (24, 25, 30, 255), (70, 74, 86, 255), 2)
        # przycisk PS i otwory głośnika
        d.ellipse([(CX - 26) * s, (456 - 26) * s, (CX + 26) * s, (456 + 26) * s], fill=(18, 19, 23, 255), outline=(78, 82, 94, 255), width=round(3 * s))
        for r_ in range(2):
            for c_ in range(7):
                x, y = CX - 36 + c_ * 12, 520 + r_ * 12
                d.ellipse([(x - 3) * s, (y - 3) * s, (x + 3) * s, (y + 3) * s], fill=(14, 15, 18, 255))
        # D-pad
        dx, dy = CX - 318, 262
        for ax0, ay0, ax1, ay1 in ((-20, -62, 20, 62), (-62, -20, 62, 20)):
            rr(dx + ax0, dy + ay0, dx + ax1, dy + ay1, 12, (22, 23, 28, 255), (76, 80, 92, 255), 3)
        d.ellipse([(dx - 12) * s, (dy - 12) * s, (dx + 12) * s, (dy + 12) * s], fill=(34, 36, 43, 255))
        for ox, oy, rot in ((0, -42, 0), (0, 42, 180), (-42, 0, 90), (42, 0, 270)):
            a = math.radians(rot)
            tri = [(0, -9), (-9, 6), (9, 6)]
            pts = [((dx + ox + x * math.cos(a) - y * math.sin(a)) * s, (dy + oy + x * math.sin(a) + y * math.cos(a)) * s) for x, y in tri]
            d.polygon(pts, fill=(150, 154, 168, 255))
        # przyciski akcji
        fx, fy = CX + 318, 262
        for ox, oy, kind, col in ((0, -60, "tri", (63, 208, 181)), (60, 0, "cir", (255, 111, 125)), (0, 60, "x", (110, 168, 255)), (-60, 0, "sq", (224, 155, 255))):
            x, y = fx + ox, fy + oy
            d.ellipse([(x - 30) * s, (y - 30) * s, (x + 30) * s, (y + 30) * s], fill=(22, 23, 28, 255), outline=(76, 80, 92, 255), width=round(3 * s))
            lw = round(5 * s)
            if kind == "tri":
                d.line([((x) * s, (y - 14) * s), ((x - 14) * s, (y + 10) * s), ((x + 14) * s, (y + 10) * s), (x * s, (y - 14) * s)], fill=col + (255,), width=lw, joint="curve")
            elif kind == "cir":
                d.ellipse([(x - 13) * s, (y - 13) * s, (x + 13) * s, (y + 13) * s], outline=col + (255,), width=lw)
            elif kind == "x":
                d.line([((x - 12) * s, (y - 12) * s), ((x + 12) * s, (y + 12) * s)], fill=col + (255,), width=lw)
                d.line([((x - 12) * s, (y + 12) * s), ((x + 12) * s, (y - 12) * s)], fill=col + (255,), width=lw)
            else:
                d.rectangle([(x - 12) * s, (y - 12) * s, (x + 12) * s, (y + 12) * s], outline=col + (255,), width=lw)
        # drążki
        for sx in (-150, 150):
            x, y = CX + sx, 488
            d.ellipse([(x - 80) * s, (y - 80) * s, (x + 80) * s, (y + 80) * s], fill=(14, 15, 18, 255), outline=(74, 78, 90, 255), width=round(4 * s))
            d.ellipse([(x - 62) * s, (y - 62) * s, (x + 62) * s, (y + 62) * s], fill=(36, 38, 45, 255), outline=(60, 63, 74, 255), width=round(3 * s))
            d.ellipse([(x - 40) * s, (y - 40) * s, (x + 40) * s, (y + 40) * s], fill=(26, 27, 33, 255), outline=(50, 53, 62, 255), width=round(3 * s))
            for a in range(0, 360, 20):                                           # żłobienia nakładki
                ax = math.radians(a)
                d.line([((x + 46 * math.cos(ax)) * s, (y + 46 * math.sin(ax)) * s), ((x + 58 * math.cos(ax)) * s, (y + 58 * math.sin(ax)) * s)],
                       fill=(50, 53, 62, 255), width=round(2 * s))

        # górna jasna krawędź korpusu (efekt oświetlenia): maska krawędzi * gradient pionowy
        edge = ImageChops.subtract(mask, mask.filter(ImageFilter.MinFilter(round(7 * s) | 1)))
        topmask = _vgrad(*big, (255, 255, 255), (30, 30, 30)).convert("L")
        edge = ImageChops.multiply(edge, topmask)
        rim = Image.new("RGB", big, (118, 124, 142))

        out = Image.new("RGBA", big, (0, 0, 0, 0))
        out.paste(sh, (0, 0), sh)                                                  # ramiona pod korpusem
        out.paste(body, (0, 0), mask)
        out.paste(rim, (0, 0), edge)
        out.alpha_composite(det)
        self.body = out.resize((round(DW * self.k), self.H), Image.LANCZOS)

        # cień pod padem
        sm = Image.new("L", (DW, DH), 0)
        ImageDraw.Draw(sm).polygon([(x, y + 18) for x, y in _silhouette()], fill=170)
        sm = sm.resize(self.body.size, Image.LANCZOS).filter(ImageFilter.GaussianBlur(14 * self.k * 2))
        self.shadow = sm

        # maski paska świetlnego: dwie belki wzdłuż bocznych krawędzi touchpada
        core = Image.new("L", big, 0)
        dc = ImageDraw.Draw(core)
        for sx in (-1, 1):
            line = [(CX + sx * x, y) for x, y in ((226, 150), (238, 190), (240, 232), (234, 275), (222, 308))]
            sp = _catmull(line + [(CX + sx * 214, 330)], 8)[:-6]
            dc.line([(x * s, y * s) for x, y in line], fill=255, width=round(13 * s), joint="curve")
            for x, y in (line[0], line[-1]):
                dc.ellipse([(x - 6.5) * s, (y - 6.5) * s, (x + 6.5) * s, (y + 6.5) * s], fill=255)
        self.core = core.resize(self.body.size, Image.LANCZOS)
        self.glow = core.resize(self.body.size, Image.LANCZOS).filter(ImageFilter.GaussianBlur(10 * self.k * 2))
        halo = Image.new("L", (DW, DH), 0)
        ImageDraw.Draw(halo).ellipse([CX - 340, 130, CX + 340, 600], fill=255)
        self.halo = halo.resize(self.body.size, Image.LANCZOS).filter(ImageFilter.GaussianBlur(60 * self.k * 2))
        # gotowe maski i warstwy statyczne - klatka na żywo ma tylko kilka szybkich wklejeń
        self.halo30 = self.halo.point(lambda v: int(v * 0.30))
        self.glow85 = self.glow.point(lambda v: int(v * 0.85))
        self.core_hi = self.core.filter(ImageFilter.MinFilter(5)).point(lambda v: int(v * 0.35))
        self.white = Image.new("RGB", self.body.size, (255, 255, 255))
        self.black = Image.new("RGB", self.body.size, (0, 0, 0))
        self.shadow55 = self.shadow.point(lambda v: int(v * 0.55))
        self.body_rgb = self.body.convert("RGB")
        self.body_a = self.body.split()[3]
        self.body_a_off = self.body_a.point(lambda v: int(v * 0.55))
        # diody gracza: pozycje (po przeskalowaniu)
        self.leds = [((CX - 80 + i * 40) * self.k, 346 * self.k) for i in range(5)]
        self.led_r = max(3, 8 * self.k)

    @classmethod
    def get(cls, W: int) -> "_Art":
        if W not in cls.cache:
            cls.cache[W] = cls(W)
        return cls.cache[W]


class PadView(tk.Canvas):
    def __init__(self, master, width: int = 560, height: int = 0):
        self.art = _Art.get(width)
        self.W, self.H = width, self.art.H + 52
        super().__init__(master, width=self.W, height=self.H, bg=c.card, highlightthickness=0)
        self.state = {"rgb": (0, 0, 0), "segs": None, "pct": None, "conn": False, "name": "", "charging": False, "leds": None}
        self._img = None
        self._last = None
        self._bg = _hex_rgb(c.card)
        self.show()

    def show(self, rgb=None, segs="keep", pct="keep", conn=None, name=None, charging=None, leds="keep") -> None:
        st = self.state
        if rgb is not None:
            st["rgb"] = tuple(max(0, min(255, int(x))) for x in rgb)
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

    def _frame(self) -> Image.Image:
        a, st = self.art, self.state
        on = st["conn"]
        rgb = st["rgb"] if on else (0, 0, 0)
        glowing = on and sum(rgb) > 25
        img = Image.new("RGB", a.body.size, self._bg)
        if glowing:                                                                 # poświata za padem
            img.paste(Image.new("RGB", img.size, rgb), (0, 0), a.halo30)
        img.paste(a.black, (0, 0), a.shadow55)
        img.paste(a.body_rgb, (0, 0), a.body_a if on else a.body_a_off)
        segs = st["segs"]
        if on and segs and len(segs) >= 2:
            col = Image.new("RGB", (1, a.body.size[1]))
            px = col.load()
            top, bot = int(150 * a.k), int(320 * a.k)
            for y in range(top, bot + 1):
                f = (y - top) / max(1, bot - top) * (len(segs) - 1)
                i = min(len(segs) - 2, int(f))
                u = f - i
                px[0, y] = tuple(max(0, min(255, round(p + (q - p) * u))) for p, q in zip(segs[i], segs[i + 1]))
            src = col.resize(a.body.size)
        else:
            src = Image.new("RGB", a.body.size, rgb if on else (52, 55, 64))
        if glowing:
            img.paste(src, (0, 0), a.glow85)
        img.paste(src, (0, 0), a.core)
        if glowing:
            img.paste(a.white, (0, 0), a.core_hi)                                   # jasny środek belki = "świeci"
        dr = ImageDraw.Draw(img)
        mask = st["leds"]
        for i, (x, y) in enumerate(a.leds):
            lit = bool(on and mask is not None and mask & (1 << i))
            r = a.led_r
            if lit:
                dr.ellipse([x - r * 1.9, y - r * 1.9, x + r * 1.9, y + r * 1.9], fill=(70, 78, 100))
                dr.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255))
            else:
                dr.ellipse([x - r, y - r, x + r, y + r], fill=(52, 55, 64), outline=(40, 42, 50))
        return img

    def _draw(self) -> None:
        st = self.state
        sig = (tuple(st["rgb"]), tuple(map(tuple, st["segs"])) if st["segs"] else None, st["pct"], st["conn"], st["name"],
               st["charging"], st["leds"])
        if sig == self._last:
            return                                     # nic się nie zmieniło - nie przerysowujemy (oszczędność CPU)
        self._last = sig
        self.delete("all")
        img = self._frame()
        self._img = ImageTk.PhotoImage(img)
        self.create_image(self.W / 2, 4, image=self._img, anchor="n")
        on = st["conn"]
        name = st["name"] or ("Brak pada - podłącz kablem lub Bluetooth" if not on else "Pad")
        self.create_text(self.W / 2, self.H - 10, text=name, fill=c.text if on else c.muted, font=("Segoe UI", 10, "bold"), anchor="s")
        if on and st["pct"] is not None:
            self._battery(self.W - 100, 6, st["pct"], st["charging"])

    def _battery(self, x, y, pct, charging) -> None:
        col = c.danger if pct <= 15 and not charging else (c.success if pct > 40 or charging else "#FFB020")
        self.create_rectangle(x, y, x + 54, y + 22, outline=c.text, width=2)
        self.create_rectangle(x + 54, y + 6, x + 58, y + 16, fill=c.text, outline="")
        self.create_rectangle(x + 3, y + 3, x + 3 + 48 * max(0, min(100, pct)) / 100, y + 19, fill=col, outline="")
        self.create_text(x + 27, y + 11, text=f"{'+' if charging else ''}{pct}%", fill="#FFFFFF", font=("Segoe UI", 9, "bold"))
