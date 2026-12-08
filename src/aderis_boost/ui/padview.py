"""Panel stanu pada: pierścień baterii, nazwa i połączenie oraz „kula” z kolorem paska na żywo i 5 diodami gracza.
(Wierny rysunek pada się nie udał - zamiast brzydkiego rysunku jest prosty, czytelny panel w stylu iOS.)"""
from __future__ import annotations

import math
import tkinter as tk

from PIL import Image, ImageDraw, ImageFilter, ImageTk

from .theme import c

SS = 3


def _hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _mix(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


class PadView(tk.Canvas):
    H = 190

    def __init__(self, master, width: int = 720, height: int = 0):
        self.W = width
        super().__init__(master, width=width, height=self.H, bg=c.card, highlightthickness=0)
        self.state = {"rgb": (0, 0, 0), "segs": None, "pct": None, "conn": False, "name": "", "charging": False, "leds": None}
        self._img = None
        self._last = None
        self._bg = _hex_rgb(c.card)
        # gotowa maska poświaty kuli (promień ~ 70 px) - klatka na żywo to tylko jedno wklejenie
        r = 74
        glow = Image.new("L", (r * 2, r * 2), 0)
        ImageDraw.Draw(glow).ellipse([r - 52, r - 52, r + 52, r + 52], fill=255)
        self._glow = glow.filter(ImageFilter.GaussianBlur(16))
        self._glow_soft = self._glow.point(lambda v: int(v * 0.7))
        disc = Image.new("L", (r * 2 * SS, r * 2 * SS), 0)
        ImageDraw.Draw(disc).ellipse([(r - 40) * SS, (r - 40) * SS, (r + 40) * SS, (r + 40) * SS], fill=255)
        self._disc = disc.resize((r * 2, r * 2), Image.LANCZOS)
        self._r = r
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

    # ------------------------------------------------------------------ rysowanie
    def _ring(self, img: Image.Image, cx: int, cy: int, pct, col, on: bool) -> None:
        R, wd = 62, 12
        big = Image.new("RGBA", (R * 2 * SS + 8, R * 2 * SS + 8), (0, 0, 0, 0))
        d = ImageDraw.Draw(big)
        box = [4, 4, R * 2 * SS + 4, R * 2 * SS + 4]
        track = _mix(self._bg, (255, 255, 255), 0.10)
        d.arc(box, 0, 360, fill=track + (255,), width=wd * SS)
        if on and pct is not None and pct > 0:
            d.arc(box, -90, -90 + 360 * max(1, min(100, pct)) / 100, fill=col + (255,), width=wd * SS)
        small = big.resize((big.width // SS, big.height // SS), Image.LANCZOS)
        img.paste(small, (cx - small.width // 2, cy - small.height // 2), small)

    def _frame(self) -> Image.Image:
        st = self.state
        on = st["conn"]
        img = Image.new("RGB", (self.W, self.H), self._bg)
        pct = st["pct"]
        if pct is None:
            ring_col = (120, 124, 140)
        elif pct <= 15 and not st["charging"]:
            ring_col = _hex_rgb(c.danger)
        elif pct <= 40 and not st["charging"]:
            ring_col = (255, 176, 32)
        else:
            ring_col = _hex_rgb(c.success)
        self._ring(img, 100, self.H // 2, pct, ring_col, on)

        # kula z kolorem paska (po prawej)
        cx, cy = self.W - 120, self.H // 2 - 10
        rgb = st["rgb"] if on else (60, 62, 72)
        segs = st["segs"]
        if on and segs and len(segs) >= 2:
            rgb = tuple(round(sum(s[i] for s in segs) / len(segs)) for i in range(3))
        glowing = on and sum(rgb) > 25
        r = self._r
        if glowing:
            img.paste(Image.new("RGB", (r * 2, r * 2), rgb), (cx - r, cy - r), self._glow)
        img.paste(Image.new("RGB", (r * 2, r * 2), rgb), (cx - r, cy - r), self._disc)
        # delikatny połysk jak na szklanej kuli
        hi = Image.new("L", (r * 2, r * 2), 0)
        ImageDraw.Draw(hi).ellipse([r - 26, r - 36, r + 18, r - 10], fill=70)
        img.paste(Image.new("RGB", (r * 2, r * 2), (255, 255, 255)), (cx - r, cy - r), hi.filter(ImageFilter.GaussianBlur(6)))

        # 5 diod gracza pod kulą
        dr = ImageDraw.Draw(img)
        mask = st["leds"]
        for i in range(5):
            x, y = cx - 40 + i * 20, self.H - 30
            lit = bool(on and mask is not None and mask & (1 << i))
            if lit:
                dr.ellipse([x - 9, y - 9, x + 9, y + 9], fill=_mix(self._bg, (255, 255, 255), 0.18))
                dr.ellipse([x - 5, y - 5, x + 5, y + 5], fill=(255, 255, 255))
            else:
                dr.ellipse([x - 5, y - 5, x + 5, y + 5], fill=_mix(self._bg, (255, 255, 255), 0.14))
        return img

    def _draw(self) -> None:
        st = self.state
        sig = (tuple(st["rgb"]), tuple(map(tuple, st["segs"])) if st["segs"] else None, st["pct"], st["conn"], st["name"],
               st["charging"], st["leds"])
        if sig == self._last:
            return
        self._last = sig
        self.delete("all")
        self._img = ImageTk.PhotoImage(self._frame())
        self.create_image(0, 0, image=self._img, anchor="nw")
        on = st["conn"]
        pct = st["pct"]
        cy = self.H // 2
        self.create_text(100, cy - 6, text=("—" if pct is None else f"{pct}%"), fill=c.text if on else c.muted,
                         font=("Segoe UI", 20, "bold"))
        self.create_text(100, cy + 20, text=("ładuje się" if st["charging"] else "bateria") if on else "", fill=c.muted,
                         font=("Segoe UI", 9))
        name = st["name"] or ("Brak pada" if not on else "Pad")
        self.create_text(210, cy - 18, text=name, fill=c.text if on else c.muted, font=("Segoe UI", 15, "bold"), anchor="w")
        sub = ("Podłączony" if on else "Podłącz pad kablem USB lub przez Bluetooth") + (
            "" if not on else ("  •  kolor paska na żywo →" ))
        self.create_text(210, cy + 12, text=sub, fill=c.muted, font=("Segoe UI", 10), anchor="w")
