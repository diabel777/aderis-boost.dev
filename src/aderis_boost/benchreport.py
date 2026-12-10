"""Raport z benchmarku do pobrania: obraz PNG z wykresami, CSV z surowymi danymi i tekst. Czysty PIL - bez dodatkowych bibliotek."""
from __future__ import annotations

import csv
import io
import logging
from pathlib import Path
from typing import Optional

from . import benchmark as bm

log = logging.getLogger(__name__)
BG, CARD, TEXT, MUTED = (16, 18, 24), (27, 30, 38), (240, 242, 247), (150, 156, 170)
COLORS = {"cpu": (90, 169, 255), "ram": (109, 187, 43), "disk": (255, 176, 32), "gpu": (190, 120, 255)}


def _font(size: int, bold: bool = False):
    from PIL import ImageFont
    names = (["segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"] if bold else ["segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"])
    for n in names:
        for base in ("", "C:/Windows/Fonts/", "/usr/share/fonts/truetype/dejavu/"):
            try:
                return ImageFont.truetype(base + n, size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


def _scores(res: dict) -> list[tuple[str, str, float, str]]:
    d, g = res.get("disk", {}), res.get("gpu") or {}
    return [("cpu", "Procesor", res["cpu"]["score"], f"1 wątek {res['cpu']['single_mbps']:.0f} MB/s • wszystkie {res['cpu']['multi_mbps']:.0f} MB/s"),
            ("ram", "Pamięć RAM", res["ram"]["score"], f"{res['ram']['gbps']} GB/s (kopiowanie bloków)"),
            ("disk", "Dysk", d.get("score", 0), f"zapis {d.get('write_mbps')} • odczyt {d.get('read_mbps')} MB/s • 4K {d.get('iops_4k', 0):.0f} IOPS"),
            ("gpu", "Karta graficzna", g.get("score", 0), (f"kodowanie 1080p: {g.get('fps')} kl./s ({g.get('encoder')})" if g.get("fps") else
                                                                                                  "brak sprzętowego kodera - karty nie da się tu zmierzyć" if g.get("skipped") == "no_hw_encoder" else "nie testowano"))]


def render(res: dict, history: Optional[list] = None):
    from PIL import Image, ImageDraw
    W, H = 1280, 900
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    info = res.get("info", {})
    d.text((40, 30), "Aderis Boost - benchmark", font=_font(34, True), fill=TEXT)
    d.text((40, 78), f"{res.get('when', '')}   •   {info.get('cpu', '')}   •   RAM {info.get('ram_gb', '?')} GB", font=_font(18), fill=MUTED)
    d.text((W - 40, 30), f"{res.get('total', 0)} pkt", font=_font(44, True), fill=TEXT, anchor="ra")
    d.text((W - 40, 84), "wynik łączny", font=_font(16), fill=MUTED, anchor="ra")
    rows = _scores(res)
    vmax = max((r[2] for r in rows), default=1) or 1
    d.rounded_rectangle((40, 130, W - 40, 430), 16, fill=CARD)
    for i, (key, name, score, note) in enumerate(rows):
        y = 160 + i * 66
        d.text((64, y), name, font=_font(22, True), fill=TEXT)
        d.text((64, y + 28), note, font=_font(15), fill=MUTED)
        x0, x1 = 600, W - 200
        d.rounded_rectangle((x0, y + 6, x1, y + 34), 8, fill=(40, 44, 54))
        if score:
            d.rounded_rectangle((x0, y + 6, x0 + max(10, (x1 - x0) * score / vmax), y + 34), 8, fill=COLORS[key])
        d.text((W - 64, y + 4), f"{score:.0f}", font=_font(24, True), fill=TEXT, anchor="ra")
        d.text((W - 64, y + 36), bm.rating(key, score), font=_font(14), fill=MUTED, anchor="ra")
    # historia
    hist = [h for h in (history or []) if h.get("method") == res.get("method")][-12:]
    d.rounded_rectangle((40, 450, W - 40, 790), 16, fill=CARD)
    d.text((64, 466), "Historia wyniku łącznego", font=_font(20, True), fill=TEXT)
    if len(hist) >= 2:
        vals = [h["total"] for h in hist]
        lo, hi = min(vals) * 0.9, max(vals) * 1.05
        x0, x1, y0, y1 = 110, W - 80, 520, 750
        for k in range(4):
            y = y0 + (y1 - y0) * k / 3
            d.line((x0, y, x1, y), fill=(44, 48, 58))
            d.text((x0 - 10, y), f"{hi - (hi - lo) * k / 3:.0f}", font=_font(13), fill=MUTED, anchor="rm")
        pts = [(x0 + (x1 - x0) * i / (len(vals) - 1), y1 - (y1 - y0) * (v - lo) / (hi - lo)) for i, v in enumerate(vals)]
        d.line(pts, fill=COLORS["cpu"], width=4)
        for (x, y), h in zip(pts, hist):
            d.ellipse((x - 6, y - 6, x + 6, y + 6), fill=COLORS["cpu"], outline=TEXT)
            d.text((x, y - 12), f"{h['total']}", font=_font(13, True), fill=TEXT, anchor="ms")
            d.text((x, y1 + 18), h.get("when", "")[5:10], font=_font(12), fill=MUTED, anchor="mm")
    else:
        d.text((64, 540), "Wykres pojawi się po co najmniej dwóch testach tą samą metodą.", font=_font(16), fill=MUTED)
    # metoda
    disk = res.get("disk", {})
    d.rounded_rectangle((40, 810, W - 40, 880), 16, fill=CARD)
    how = ("Jak testowano: procesor - SHA-256 na 1 i na wszystkich wątkach; RAM - kopiowanie bloków 192 MB; dysk - plik 512 MB "
           + ("BEZ pamięci podręcznej systemu" if disk.get("direct") else "Z pamięcią podręczną systemu (wynik dysku zawyżony)")
           + "; karta - kodowanie wideo 1080p60 sprzętowym koderem.")
    import textwrap
    for i, line in enumerate(textwrap.wrap(how, 150)[:2]):
        d.text((64, 828 + i * 22), line, font=_font(14), fill=MUTED)
    return im


def to_csv(res: dict) -> str:
    out = io.StringIO()
    w = csv.writer(out, delimiter=";")
    w.writerow(["test", "wartość", "jednostka"])
    c_, r, d, g = res["cpu"], res["ram"], res.get("disk", {}), res.get("gpu") or {}
    for row in (("Procesor 1 wątek", c_["single_mbps"], "MB/s"), ("Procesor wszystkie wątki", c_["multi_mbps"], "MB/s"), ("Procesor wynik", c_["score"], "pkt"),
                ("RAM kopiowanie", r["gbps"], "GB/s"), ("RAM wynik", r["score"], "pkt"),
                ("Dysk zapis", d.get("write_mbps"), "MB/s"), ("Dysk odczyt", d.get("read_mbps"), "MB/s"), ("Dysk 4K losowy", d.get("iops_4k"), "IOPS"),
                ("Dysk bez pamięci podręcznej", "tak" if d.get("direct") else "nie", ""), ("Dysk wynik", d.get("score"), "pkt"),
                ("GPU kodowanie 1080p", g.get("fps"), "klatek/s"), ("GPU koder", g.get("encoder"), ""), ("GPU wynik", g.get("score"), "pkt"),
                ("RAZEM", res["total"], "pkt")):
        w.writerow(row)
    w.writerow([])
    w.writerow(["próbki na żywo", "etap", "wartości"])
    for k, v in (res.get("samples") or {}).items():
        w.writerow(["", k, " ".join(str(x) for x in v)])
    return out.getvalue()


def save_png(res: dict, history: list, path: Path) -> Path:
    render(res, history).save(path, "PNG")
    return path
