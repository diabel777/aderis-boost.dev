"""Motyw interfejsu - wczytywany z config/theme.json (+ Twoje nadpisania z folderu config)."""
from __future__ import annotations

from types import SimpleNamespace

import customtkinter as ctk

from .. import config

_FALLBACK = {
    "colors": {"bg": "#000000", "sidebar": "#0B0B0D", "card": "#1C1C1E", "card_hover": "#2C2C2E", "border": "#2C2C2E",
               "text": "#F5F5F7", "muted": "#8E8E93", "accent": "#0A84FF", "accent_hover": "#409CFF",
               "accent2": "#64D2FF", "success": "#30D158", "warning": "#FF9F0A", "danger": "#FF453A",
               "danger_hover": "#FF6961"},
    "fonts": {"family": "Segoe UI Variable Display", "big": 32, "title": 26, "heading": 16, "body": 13, "small": 11},
    "radius": {"card": 20, "button": 12},
    "window": {"width": 1140, "height": 780, "min_width": 980, "min_height": 680},
    "animations": False,
}

c = SimpleNamespace()      # kolory      -> theme.c.accent
f = SimpleNamespace()      # fonty (rozmiary)
r = SimpleNamespace()      # zaokrąglenia
win = SimpleNamespace()    # okno
flags = SimpleNamespace(animations=False)
_font_cache: dict = {}


def load() -> None:
    data = config.deep_merge(_FALLBACK, config.load_theme())
    c.__dict__.update(data["colors"])
    f.__dict__.update(data["fonts"])
    r.__dict__.update(data["radius"])
    win.__dict__.update(data["window"])
    flags.animations = bool(data.get("animations", False))
    _font_cache.clear()
    ctk.set_appearance_mode("dark")


def font(kind: str = "body", weight: str = "normal") -> ctk.CTkFont:
    key = (kind, weight)
    if key not in _font_cache:
        _font_cache[key] = ctk.CTkFont(family=f.family, size=getattr(f, kind), weight=weight)
    return _font_cache[key]


def blend(a: str, b: str, t: float) -> str:
    """Miesza dwa kolory hex: t=0 -> a, t=1 -> b."""
    pa = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    pb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(pa, pb))
