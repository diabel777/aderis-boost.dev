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
    "fonts": {"family": "Segoe UI Variable Display", "big": 34, "title": 30, "heading": 16, "body": 13, "small": 11},
    "radius": {"card": 24, "button": 14},
    "window": {"width": 1140, "height": 780, "min_width": 980, "min_height": 680},
    "animations": False,
}

c = SimpleNamespace()      # kolory      -> theme.c.accent
f = SimpleNamespace()      # fonty (rozmiary)
r = SimpleNamespace()      # zaokrąglenia
win = SimpleNamespace()    # okno
flags = SimpleNamespace(animations=False)
_font_cache: dict = {}


# Kolory systemowe iOS (ciemny tryb): nazwa -> (kolor główny, kolor dodatkowy, etykieta)
ACCENTS = {
    "blue": ("#0A84FF", "#64D2FF", "Niebieski"), "indigo": ("#5E5CE6", "#BF5AF2", "Indygo"),
    "purple": ("#BF5AF2", "#FF6AD5", "Fiolet"), "pink": ("#FF375F", "#FF9F0A", "Róż"),
    "red": ("#FF453A", "#FF9F0A", "Czerwień"), "orange": ("#FF9F0A", "#FFD60A", "Pomarańcz"),
    "yellow": ("#FFD60A", "#FF9F0A", "Żółty"), "green": ("#30D158", "#63E6E2", "Zieleń"),
    "mint": ("#63E6E2", "#0A84FF", "Mięta"), "teal": ("#40C8E0", "#5E5CE6", "Turkus"),
    "graphite": ("#98989D", "#F5F5F7", "Grafit"), "multi": ("#0A84FF", "#FF375F", "Wielokolorowy"),
}
DEFAULT_ACCENT = "blue"


def derive(accent_name: str) -> dict:
    """Cały wygląd wynika z JEDNEGO koloru: tło, szkło kart i krawędzie dostają jego delikatny odcień."""
    name = accent_name if accent_name in ACCENTS else DEFAULT_ACCENT
    acc, acc2, _ = ACCENTS[name]
    bg = blend("#000000", acc, 0.055)
    card = blend(bg, "#FFFFFF", 0.075)
    return {"bg": bg, "sidebar": blend("#000000", acc, 0.08), "card": card, "card_hover": blend(card, "#FFFFFF", 0.08),
            "border": blend(card, "#FFFFFF", 0.13), "edge": blend(card, "#FFFFFF", 0.13), "glass_hi": blend(card, acc, 0.16),
            "accent": acc, "accent_hover": blend(acc, "#FFFFFF", 0.25), "accent2": acc2, "accent_name": name}


def load() -> None:
    data = config.deep_merge(_FALLBACK, config.load_theme())
    c.__dict__.update(data["colors"])
    c.__dict__.update(derive(str(data.get("accent_name") or DEFAULT_ACCENT)))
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
