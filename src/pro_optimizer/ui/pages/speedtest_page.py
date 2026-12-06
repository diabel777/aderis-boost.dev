"""Profesjonalny test internetu: ping, jitter, utrata pakietów, pobieranie, wysyłanie, opóźnienie pod obciążeniem."""
from __future__ import annotations

import json
import math
import shutil
import threading
import time
import tkinter as tk
import tkinter.filedialog as fd

import customtkinter as ctk

from ... import openfile, cloud, downloadlog, paths, speedreport, storage
from ... import speedtest as st
from .. import theme, widgets as w
from ..app import Page
from ..theme import c
from ...version import VERSION

PHASES = {"ping": "Mierzę opóźnienie…", "down": "Test pobierania…", "up": "Test wysyłania…", "done": "Gotowe"}
GAUGE_MAX = (50, 100, 250, 500, 1000, 2500)


class Gauge(tk.Canvas):
    """Półokrągły zegar prędkości z płynnie dobiegającą wskazówką."""

    def __init__(self, master, size=300):
        super().__init__(master, width=size, height=int(size * 0.66), bg=c.card, highlightthickness=0)
        self.size, self.value, self.target, self.max = size, 0.0, 0.0, 100
        self.label = "Mb/s"
        self._job = None
        self._draw()

    def set(self, v: float) -> None:
        self.target = max(0.0, v)
        while self.target > self.max * 0.95 and self.max < GAUGE_MAX[-1]:
            self.max = next(m for m in GAUGE_MAX if m > self.max)
        if self._job is None:
            self._step()

    def _step(self) -> None:
        self.value += (self.target - self.value) * 0.18
        self._draw()
        self._job = self.after(30, self._step) if abs(self.target - self.value) > 0.05 else None

    def _draw(self) -> None:
        self.delete("all")
        s = self.size
        cx, cy, r = s / 2, s * 0.58, s * 0.40
        self.create_arc(cx - r, cy - r, cx + r, cy + r, start=-30, extent=240, style="arc", width=16, outline=c.border)
        frac = min(1.0, self.value / self.max) if self.max else 0
        if frac > 0:
            self.create_arc(cx - r, cy - r, cx + r, cy + r, start=210, extent=-240 * frac, style="arc", width=16, outline=c.accent)
        ang = math.radians(210 - 240 * frac)
        self.create_line(cx, cy, cx + (r - 22) * math.cos(ang), cy - (r - 22) * math.sin(ang), fill=c.text, width=3, capstyle="round")
        self.create_oval(cx - 7, cy - 7, cx + 7, cy + 7, fill=c.accent, outline="")
        self.create_text(cx, cy + r * 0.52, text=f"{self.value:,.1f}".replace(",", " "), fill=c.text, font=theme.font("title", "bold"))
        self.create_text(cx, cy + r * 0.52 + 26, text=self.label, fill=c.muted, font=theme.font("small"))
        for i in range(0, 5):
            a = math.radians(210 - 60 * i)
            self.create_text(cx + (r + 22) * math.cos(a), cy - (r + 22) * math.sin(a), text=f"{self.max * i / 4:.0f}",
                             fill=c.muted, font=theme.font("small"))


class Chart(tk.Canvas):
    """Prosty wykres: linia z wypełnieniem (czas) albo słupki (ping). Rysuje się sam przy zmianie rozmiaru."""

    def __init__(self, master, height=140, color=None, unit="Mb/s", bars=False):
        super().__init__(master, height=height, bg=theme.blend(c.card, "#000000", 0.22), highlightthickness=0)
        self.color, self.unit, self.bars = color or c.accent, unit, bars
        self.ys: list[float] = []
        self.split = None
        self.bind("<Configure>", lambda _e: self.redraw())

    def set(self, ys, split=None) -> None:
        self.ys, self.split = [float(v) for v in ys], split
        self.redraw()

    def redraw(self) -> None:
        self.delete("all")
        wd, ht = max(self.winfo_width(), 200), int(self.cget("height"))
        if len(self.ys) < 2:
            self.create_text(wd / 2, ht / 2, text="czekam na dane…", fill=c.muted, font=theme.font("small"))
            return
        pl, pb, pt, pr = 44, 18, 12, 10
        vmax = max(self.ys) * 1.2 or 1
        X = lambda i: pl + i / max(1, len(self.ys) - 1) * (wd - pl - pr)
        Y = lambda v: ht - pb - v / vmax * (ht - pb - pt)
        for f in (0, 0.5, 1):
            y = Y(vmax * f / 1.2 * 1.2)
            self.create_line(pl, y, wd - pr, y, fill=theme.blend(c.card, "#FFFFFF", 0.1))
            self.create_text(pl - 6, y, text=f"{vmax * f:.0f}", anchor="e", fill=c.muted, font=("Segoe UI", 8))
        if self.bars:
            bw = (wd - pl - pr) / len(self.ys)
            for i, v in enumerate(self.ys):
                col = c.warning if (self.split is not None and i >= self.split) else self.color
                self.create_rectangle(pl + i * bw + 1, Y(v), pl + (i + 1) * bw - 2, ht - pb, fill=col, outline="")
        else:
            pts = [(X(i), Y(v)) for i, v in enumerate(self.ys)]
            self.create_polygon(pts[0][0], ht - pb, *[q for p in pts for q in p], pts[-1][0], ht - pb,
                                fill=theme.blend(self.create_color(), self.color, 0.35), outline="")
            self.create_line(*[q for p in pts for q in p], fill=self.color, width=2, smooth=True)
            i = max(range(len(self.ys)), key=lambda k: self.ys[k])
            self.create_oval(pts[i][0] - 4, pts[i][1] - 4, pts[i][0] + 4, pts[i][1] + 4, fill=self.color, outline="")
            self.create_text(min(pts[i][0] + 8, wd - 70), max(pts[i][1] - 10, 10), text=f"szczyt {self.ys[i]:.0f} {self.unit}", anchor="w",
                             fill=self.color, font=("Segoe UI", 9, "bold"))

    def create_color(self) -> str:
        return theme.blend(c.card, "#000000", 0.22)


class Ring(tk.Canvas):
    """Okrągła ocena 0-100."""

    def __init__(self, master, size=120):
        super().__init__(master, width=size, height=size, bg=c.card, highlightthickness=0)
        self.size = size
        self.set(None, c.muted)

    def set(self, score, color) -> None:
        self.delete("all")
        s, p = self.size, 10
        self.create_oval(p, p, s - p, s - p, outline=c.border, width=10)
        if score is not None:
            self.create_arc(p, p, s - p, s - p, start=90, extent=-3.6 * score, style="arc", outline=color, width=10)
        self.create_text(s / 2, s / 2, text="-" if score is None else str(score), fill=c.text, font=theme.font("title", "bold"))


def _quality(key: str, v) -> tuple[str, str]:
    """(słowo, kolor) dla kafelka: zielone / żółte / czerwone."""
    if v is None:
        return "", c.muted
    good = {"down": lambda x: x >= 50, "up": lambda x: x >= 10, "ping": lambda x: x < 35, "jitter": lambda x: x < 8,
            "loss": lambda x: x == 0, "loaded_ping": lambda x: x < 80}
    mid = {"down": lambda x: x >= 20, "up": lambda x: x >= 3, "ping": lambda x: x < 70, "jitter": lambda x: x < 20,
           "loss": lambda x: x < 2, "loaded_ping": lambda x: x < 150}
    if good[key](v):
        return "Świetnie", c.success
    if mid[key](v):
        return "Dobrze", c.warning
    return "Słabo", c.danger


TILE_HELP = {"down": "ile ściągasz: filmy, gry, pliki", "up": "ile wysyłasz: stream, zdjęcia", "ping": "reakcja łącza - mniej = lepiej",
             "jitter": "skoki pingu (mniej = lepiej)", "loss": "gubione dane (ma być 0)", "loaded_ping": "ping gdy łącze jest zajęte"}


class SpeedPage(Page):
    title = "Test internetu"
    subtitle = "Jedno kliknięcie: mierzy łącze, ocenia je po ludzku i samo zapisuje pełny raport (Dysk / Chmura)."

    def __init__(self, master, app):
        super().__init__(master, app)
        self.stop = threading.Event()
        self.running = False
        self.last = None
        self.live: list[float] = []
        body = w.scroll_frame(self)
        body.pack(fill="both", expand=True)
        self.body = body

        # ------------------------------------------------ pomiar na żywo
        top = w.card(body)
        top.pack(fill="x")
        inner = ctk.CTkFrame(top, fg_color="transparent")
        inner.pack(fill="x", padx=18, pady=16)
        inner.grid_columnconfigure(1, weight=1)
        self.gauge = Gauge(inner, 290)
        self.gauge.grid(row=0, column=0, rowspan=3, padx=(0, 18))
        steps = ctk.CTkFrame(inner, fg_color="transparent")
        steps.grid(row=0, column=1, sticky="ew")
        self.steps = {}
        for i, (key, txt) in enumerate((("ping", "1  Reakcja"), ("down", "2  Pobieranie"), ("up", "3  Wysyłanie"))):
            lb = w.label(steps, txt, "body", c.muted, "bold")
            lb.pack(side="left", padx=(0, 18))
            self.steps[key] = lb
        self.phase = w.label(inner, "Kliknij „Start” - pomiar trwa około pół minuty.", "body", c.muted)
        self.phase.grid(row=1, column=1, sticky="w", pady=(4, 4))
        self.live_chart = Chart(inner, 110, c.accent2)
        self.live_chart.grid(row=2, column=1, sticky="ew")
        self.bar = w.progress(top)
        self.bar.set(0)
        self.bar.pack(fill="x", padx=18, pady=(0, 10))
        row = ctk.CTkFrame(top, fg_color="transparent", height=1)
        row.pack(fill="x", padx=18, pady=(0, 14))
        self.btn = w.button(row, "Start", self.toggle, "primary", height=44, width=220)
        self.btn.pack(side="left")
        w.storage_bar(row, app, "Raport zapisze się:").pack(side="left", padx=18)

        # ------------------------------------------------ pytania (opcjonalne)
        self.opt_btn = w.button(body, "Opcjonalnie: opisz swoje łącze ▾", lambda: self._toggle_opt(), "ghost", height=30, width=260)
        self.opt_btn.pack(anchor="w", pady=(10, 0))
        cx = w.card(body)
        self.cx = cx
        w.label(cx, "Powiedz coś o swoim łączu (nieobowiązkowe)", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(14, 2))
        crow = ctk.CTkFrame(cx, fg_color="transparent")
        crow.pack(fill="x", padx=22, pady=(6, 14))
        self.ctx = {}
        for i, (key, label, vals) in enumerate((
                ("conn", "Jak jesteś połączony?", ["Wykryj sam", "Kabel", "Wi-Fi"]),
                ("others", "Ktoś jeszcze korzysta z internetu?", ["Nie wiem", "tak", "nie"]),
                ("restarted", "Restartowałeś router?", ["Nie wiem", "tak", "nie"]))):
            col = ctk.CTkFrame(crow, fg_color="transparent")
            col.grid(row=0, column=i, padx=(0, 18), sticky="w")
            w.label(col, label, "small", c.muted).pack(anchor="w")
            om = w.option_menu(col, vals, width=170)
            om.pack(anchor="w", pady=(3, 0))
            self.ctx[key] = om

        # ------------------------------------------------ wynik
        self.result = ctk.CTkFrame(body, fg_color="transparent")
        self.result.pack(fill="x")
        rc = w.card(self.result)
        rc.pack(fill="x", pady=(12, 0))
        rrow = ctk.CTkFrame(rc, fg_color="transparent")
        rrow.pack(fill="x", padx=20, pady=16)
        self.ring = Ring(rrow)
        self.ring.pack(side="left")
        rt = ctk.CTkFrame(rrow, fg_color="transparent")
        rt.pack(side="left", padx=18, fill="x", expand=True)
        self.verdict = w.label(rt, "Brak wyniku", "title", c.text, "bold")
        self.verdict.pack(anchor="w")
        self.verdict_sub = w.label(rt, "Naciśnij Start - powiem Ci po ludzku, czy internet jest dobry.", "small", c.muted, wraplength=560)
        self.verdict_sub.pack(anchor="w")
        self.server_lbl = w.label(rt, "", "small", c.muted, wraplength=560)
        self.server_lbl.pack(anchor="w", pady=(6, 0))

        grid = ctk.CTkFrame(self.result, fg_color="transparent")
        grid.pack(fill="x", pady=(10, 0))
        self.tog = w.button(self.result, "Pokaż szczegóły i wykresy ▾", self._toggle_more, "ghost", height=34, width=260)
        self.tog.pack(anchor="w", pady=(0, 4))
        self.more = ctk.CTkFrame(self.result, fg_color="transparent")
        self.more_open = False
        grid2 = ctk.CTkFrame(self.more, fg_color="transparent")
        grid2.pack(fill="x")
        self.tiles, self.tile_q = {}, {}
        names = [("down", "Pobieranie"), ("up", "Wysyłanie"), ("ping", "Ping"), ("jitter", "Jitter"), ("loss", "Utrata pakietów"),
                 ("loaded_ping", "Ping pod obciążeniem")]
        for i, (key, name) in enumerate(names):
            par = grid if i < 3 else grid2
            par.grid_columnconfigure(i % 3, weight=1, uniform="t")
            card = w.card(par)
            card.grid(row=0, column=i % 3, sticky="ew", padx=(0 if i % 3 == 0 else 8, 0), pady=(0, 8))
            h = ctk.CTkFrame(card, fg_color="transparent", height=1)
            h.pack(fill="x", padx=16, pady=(12, 0))
            w.label(h, name.upper(), "small", c.muted, "bold").pack(side="left")
            q = w.label(h, "", "small", c.muted, "bold")
            q.pack(side="right")
            v = w.label(card, "-", "big", c.text, "bold")
            v.pack(anchor="w", padx=16)
            w.label(card, TILE_HELP[key], "small", c.muted).pack(anchor="w", padx=16, pady=(0, 12))
            self.tiles[key], self.tile_q[key] = v, q

        ch = w.card(self.more)
        ch.pack(fill="x", pady=(2, 0))
        w.label(ch, "Wykresy z pomiaru", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(16, 4))
        self.charts = {}
        for key, title, col, bars in (("down_series", "Pobieranie w czasie (Mb/s)", c.accent, False), ("up_series", "Wysyłanie w czasie (Mb/s)", c.accent2, False),
                                      ("ping", "Ping - fiolet w spoczynku, żółty pod obciążeniem (ms)", c.accent, True)):
            w.label(ch, title, "small", c.muted).pack(anchor="w", padx=22, pady=(6, 2))
            cv = Chart(ch, 120, col, "ms" if bars else "Mb/s", bars=bars)
            cv.pack(fill="x", padx=22)
            self.charts[key] = cv
        ctk.CTkFrame(ch, fg_color="transparent", height=14).pack()

        gc = w.card(self.more)
        gc.pack(fill="x", pady=(12, 0))
        w.label(gc, "Co to znaczy dla Ciebie", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(16, 6))
        self.grade_box = ctk.CTkFrame(gc, fg_color="transparent")
        self.grade_box.pack(fill="x", padx=22, pady=(0, 14))
        w.label(self.grade_box, "Wyniki pojawią się po teście.", "small", c.muted).pack(anchor="w")

        dc = w.card(self.more)
        dc.pack(fill="x", pady=(12, 0))
        w.label(dc, "Szczegóły połączenia", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(16, 6))
        self.detail_box = ctk.CTkFrame(dc, fg_color="transparent")
        self.detail_box.pack(fill="x", padx=22, pady=(0, 14))

        self.adv_card = w.card(self.result)
        self.adv_card.pack(fill="x", pady=(12, 0))
        w.label(self.adv_card, "Co możesz zrobić", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(16, 6))
        self.adv_box = ctk.CTkFrame(self.adv_card, fg_color="transparent")
        self.adv_box.pack(fill="x", padx=22, pady=(0, 10))
        w.label(self.adv_box, "Porady pojawią się po teście.", "small", c.muted).pack(anchor="w")
        arow = ctk.CTkFrame(self.adv_card, fg_color="transparent")
        arow.pack(fill="x", padx=22, pady=(0, 16))
        w.button(arow, "Otwórz raport", self.open_report, "primary", height=36, width=150).pack(side="left")
        w.button(arow, "Zapisz raport jako…", self.save_as, "ghost", height=36, width=170).pack(side="left", padx=8)
        w.button(arow, "Skopiuj tekst", self.copy_report, "ghost", height=36, width=140).pack(side="left")

        # ------------------------------------------------ zapisane raporty
        hc = w.card(body)
        hc.pack(fill="x", pady=(12, 20))
        ht = ctk.CTkFrame(hc, fg_color="transparent", height=1)
        ht.pack(fill="x", padx=22, pady=(16, 2))
        w.label(ht, "Zapisane testy i raporty", "heading", c.text, "bold").pack(side="left")
        w.label(hc, "Każdy test zapisuje się sam. Etykieta pokazuje, gdzie leży raport: Dysk, Chmura albo oba miejsca.", "small", c.muted
                ).pack(fill="x", padx=22)
        self.hist = ctk.CTkFrame(hc, fg_color="transparent")
        self.hist.pack(fill="x", padx=22, pady=(8, 16))
        self.hist_rows: list[dict] = []

    def _toggle_opt(self) -> None:
        if self.cx.winfo_ismapped():
            self.cx.pack_forget()
        else:
            self.cx.pack(fill="x", pady=(6, 0), after=self.opt_btn)

    def _toggle_more(self) -> None:
        self.more_open = not self.more_open
        if self.more_open:
            self.more.pack(fill="x", after=self.tog)
            self.tog.configure(text="Ukryj szczegóły ▴")
        else:
            self.more.pack_forget()
            self.tog.configure(text="Pokaż szczegóły i wykresy ▾")

    # --------------------------------------------------------------- test
    def start(self) -> None:
        if not self.running:
            self.toggle()

    def toggle(self) -> None:
        if self.running:
            self.stop.set()
            self.btn.configure(text="Zatrzymuję…")
            return
        self.stop = threading.Event()
        self.running = True
        self.btn.configure(text="Zatrzymaj")
        for t in self.tiles.values():
            t.configure(text="-")
        for q in self.tile_q.values():
            q.configure(text="")
        self.gauge.label = "Mb/s"
        stop = self.stop

        def on_phase(name, prog, speed):
            self.after(0, lambda: self._phase(name, prog, speed))

        def work():
            info = st.connection_info()
            res = st.run(on_phase, stop)
            res["_info"] = info
            self.after(0, lambda: self._finish(res))
        threading.Thread(target=work, daemon=True).start()

    def _phase(self, name, prog, speed) -> None:
        self.phase.configure(text=PHASES.get(name, ""), text_color=c.text)
        self.bar.set(prog)
        for k, lb in self.steps.items():
            lb.configure(text_color=c.accent if k == name else (c.success if list(self.steps).index(k) < (list(self.steps).index(name) if name in self.steps else 3) else c.muted))
        if speed is not None:
            self.gauge.set(speed)
            if getattr(self, "_live_phase", None) != name:
                self._live_phase, self.live = name, []
            self.live.append(speed)
            self.live_chart.color = c.accent if name == "down" else c.accent2
            self.live_chart.set(self.live)
        elif name == "ping":
            self.gauge.set(0)
            self.live = []

    def _finish(self, res: dict) -> None:
        self.running = False
        self.btn.configure(text="Start")
        self.bar.set(1)
        self._live_phase = None
        self.gauge.set(res.get("down", 0) or 0)
        if res.get("error"):
            self.phase.configure(text=res["error"], text_color=c.warning)
            return
        for lb in self.steps.values():
            lb.configure(text_color=c.success)
        for k, tile in self.tiles.items():
            v = res.get(k)
            unit = {"down": "Mb/s", "up": "Mb/s", "ping": "ms", "jitter": "ms", "loss": "%", "loaded_ping": "ms"}[k]
            tile.configure(text="-" if v is None else (f"{v:.1f} {unit}" if k in ("down", "up", "jitter", "loss") else f"{v:.0f} {unit}"))
            word, col = _quality(k, v)
            self.tile_q[k].configure(text="● " + word if word else "", text_color=col)
        sc = res.get("grade_score") or 0
        label, tone = st.score_label(sc)
        col = getattr(c, tone)
        self.ring.set(sc, col)
        self.verdict.configure(text=f"{label} łącze", text_color=col)
        self.verdict_sub.configure(text=f"Ocena {sc}/100 - uwzględnia ping, stabilność, gubienie danych, zachowanie pod obciążeniem i prędkość.")
        sv = res.get("server") or {}
        self.server_lbl.configure(text="Serwer testu: " + (", ".join(str(x) for x in (sv.get("colo_city"), sv.get("colo")) if x) or "Cloudflare")
                                  + (f"  •  dostawca łącza: {sv['isp']}" if sv.get("isp") else ""))
        self.live_chart.set([v for _t, v in res.get("down_series") or []])
        self.charts["down_series"].set([v for _t, v in res.get("down_series") or []])
        self.charts["up_series"].set([v for _t, v in res.get("up_series") or []])
        ps_, ls_ = res.get("ping_samples") or [], res.get("loaded_samples") or []
        self.charts["ping"].set(ps_ + ls_, split=len(ps_))
        for ch in self.grade_box.winfo_children():
            ch.destroy()
        for name, val, why in speedreport.uses(res):
            r = ctk.CTkFrame(self.grade_box, fg_color="transparent")
            r.pack(fill="x", pady=2)
            colv = c.success if val in ("Świetnie", "Brak problemu") else (c.warning if val in ("Dobrze", "Lekki") else (c.danger if val == "Słabo" or val.startswith("Duży") else c.text))
            w.label(r, name, "body", c.text, width=240).pack(side="left")
            w.label(r, val, "body", colv, "bold", width=130).pack(side="left")
            w.label(r, why, "small", c.muted).pack(side="left")
        self._show_details(res)
        self._show_advice(res)
        if not self.stop.is_set():
            self.phase.configure(text="Gotowe. Raport zapisuję automatycznie…", text_color=c.success)
            self._autosave(res)
        else:
            self.phase.configure(text="Przerwano.", text_color=c.warning)

    def _show_details(self, res: dict) -> None:
        info, tm = res.get("_info") or {}, res.get("timings") or {}
        for ch in self.detail_box.winfo_children():
            ch.destroy()
        fm = lambda v, u="", nd=0: "brak danych" if v is None else f"{v:.{nd}f}{u}"
        rows = [("Typ połączenia", info.get("type")), ("Karta sieciowa", info.get("adapter") or "brak danych"),
                ("Szybkość karty", fm(info.get("link_mbps"), " Mb/s") if info.get("link_mbps") else "brak danych"),
                ("Ping do routera", fm(info.get("gateway_ms"), " ms", 1)),
                ("DNS / TCP / TLS", f"{fm(tm.get('dns_ms'), ' ms')} / {fm(tm.get('tcp_ms'), ' ms')} / {fm(tm.get('tls_ms'), ' ms')}"),
                ("Serwery DNS", ", ".join(info.get("dns") or []) or "brak danych"),
                ("Czas testu / dane", f"{fm(res.get('duration'), ' s')} / {fm(res.get('data_mb'), ' MB')}")]
        if info.get("type") == "Wi-Fi" and info.get("wifi_signal") is not None:
            rows.insert(3, ("Sygnał Wi-Fi", f"{info['wifi_signal']} %"))
        for k, v in rows:
            r = ctk.CTkFrame(self.detail_box, fg_color="transparent")
            r.pack(fill="x", pady=1)
            w.label(r, k, "small", c.muted, width=200).pack(side="left")
            w.label(r, str(v), "small", c.text).pack(side="left")

    def _context(self) -> dict:
        out = {}
        for k, om in self.ctx.items():
            v = om.get()
            if v not in ("Wykryj sam", "Nie wiem"):
                out[k] = v
        return out

    def _show_advice(self, res: dict) -> None:
        info = res.get("_info") or {}
        ctx = self._context()
        self.last = (res, info, ctx)
        for ch in self.adv_box.winfo_children():
            ch.destroy()
        for a in st.advice(res, info, ctx):
            r = ctk.CTkFrame(self.adv_box, fg_color=theme.blend(c.card, "#FFFFFF", 0.05), corner_radius=10)
            r.pack(fill="x", pady=4)
            w.label(r, a["title"], "body", c.text, "bold").pack(fill="x", padx=14, pady=(10, 0))
            w.label(r, a["text"], "small", c.muted, wraplength=780).pack(fill="x", padx=14, pady=(2, 10 if not a["page"] else 4))
            if a["page"]:
                w.button(r, "Przejdź tam →", lambda p=a["page"]: self.app.show_page(p), "ghost", height=30, width=140).pack(anchor="w", padx=14, pady=(0, 10))

    # --------------------------------------------------------------- zapis automatyczny (Dysk / Chmura)
    def _report(self) -> tuple[str, str]:
        if not self.last:
            return "", ""
        res, info, ctx = self.last
        return speedreport.text(res, info, ctx, VERSION), speedreport.html(res, info, ctx, VERSION)

    def _autosave(self, res: dict) -> None:
        txt, html = self._report()
        disk, to_cloud = storage.plan(self.app.settings)
        ts = float(res.get("time") or time.time())
        meta = {k: res.get(k) for k in ("down", "up", "ping", "jitter", "loss", "grade_score")}
        info = res.get("_info") or {}

        def work():
            out = {"disk": False, "cloud": False, "error": None}
            if disk:
                d = paths.reports_dir()
                d.mkdir(parents=True, exist_ok=True)
                stem = time.strftime("raport-internet-%Y-%m-%d_%H-%M-%S", time.localtime(ts))
                (d / (stem + ".html")).write_text(html, encoding="utf-8")
                (d / (stem + ".txt")).write_text(txt, encoding="utf-8")
                (d / (stem + ".json")).write_text(json.dumps({"time": ts, **meta}), encoding="utf-8")
                out["disk"] = True
                for old in sorted(d.glob("raport-internet-*.json"))[:-20]:          # zostaje 20 ostatnich
                    for ext in (".json", ".html", ".txt"):
                        old.with_suffix(ext).unlink(missing_ok=True)
            if to_cloud:
                try:
                    cloud.sync_report(ts, txt, html, meta)
                    res["_info"] = info
                    cloud.sync_speedtest(res)
                    out["cloud"] = True
                    storage.index.invalidate("report")
                except cloud.CloudError as e:
                    out["error"] = str(e)
            if not out["disk"] and not out["cloud"]:      # zapas: gdy chmura zawiodła, a wybrano tylko chmurę - nie gub raportu
                d = paths.reports_dir()
                d.mkdir(parents=True, exist_ok=True)
                stem = time.strftime("raport-internet-%Y-%m-%d_%H-%M-%S", time.localtime(ts))
                (d / (stem + ".html")).write_text(html, encoding="utf-8")
                (d / (stem + ".json")).write_text(json.dumps({"time": ts, **meta}), encoding="utf-8")
                out["disk"] = True
            return out

        def done(out):
            where = storage.where_label(out["disk"], out["cloud"])
            downloadlog.add("report", time.strftime("Raport z testu internetu %d.%m.%Y %H:%M", time.localtime(ts)), out["error"] or "", where, len(html.encode("utf-8")),
                            ok=out["error"] is None or out["disk"])
            self.phase.configure(text=f"Gotowe. Raport zapisany: {where}." + (f" (Chmura: {out['error']})" if out["error"] else ""),
                                 text_color=c.success if not out["error"] else c.warning)
            self.reload_history()
        self.app.bg.run(work, done, lambda e: self.phase.configure(text=f"Nie udało się zapisać raportu: {e}", text_color=c.danger))

    # --------------------------------------------------------------- lista raportów
    def reload_history(self) -> None:
        d = paths.reports_dir()
        local = []
        for jf in sorted(d.glob("raport-internet-*.json"), reverse=True)[:20] if d.exists() else []:
            try:
                meta = json.loads(jf.read_text(encoding="utf-8"))
                local.append({"time": float(meta.get("time") or 0), "meta": meta, "file": jf.with_suffix(".html"), "stem": jf.stem})
            except (OSError, ValueError):
                continue
        self._draw_history(local, None)
        want_cloud = storage.plan(self.app.settings)[1]

        def fetch():
            items = storage.index.get("report", force=True)
            err = None
            if want_cloud:                      # dosyłamy automatycznie raporty, które leżą tylko na dysku
                have = [(it.get("meta") or {}).get("time") for it in items]
                for l in local[:10]:
                    if any(isinstance(t, (int, float)) and abs(t - l["time"]) < 3 for t in have):
                        continue
                    try:
                        html = l["file"].read_text(encoding="utf-8")
                        txtf = l["file"].with_suffix(".txt")
                        txt = txtf.read_text(encoding="utf-8") if txtf.exists() else ""
                        cloud.sync_report(l["time"], txt, html, {k: l["meta"].get(k) for k in ("down", "up", "ping", "jitter", "loss", "grade_score")})
                        storage.index.invalidate("report")
                    except cloud.CloudError as e:
                        err = str(e)
                        break
                    except OSError:
                        continue
                items = storage.index.get("report", force=True)
            return items, err

        def done(res):
            items, err = res
            self._draw_history(local, items, err)
        self.app.bg.run(fetch, done, lambda _e: None)

    def _draw_history(self, local: list[dict], cloud_items, err: str | None = None) -> None:
        rows = []
        used = set()
        for l in local:
            row = {"time": l["time"], "meta": l["meta"], "local": l, "cloud": None}
            for it in cloud_items or []:
                t = (it.get("meta") or {}).get("time")
                if it["id"] not in used and isinstance(t, (int, float)) and abs(t - l["time"]) < 3:
                    row["cloud"] = it
                    used.add(it["id"])
                    break
            rows.append(row)
        for it in cloud_items or []:
            if it["id"] not in used:
                m = it.get("meta") or {}
                rows.append({"time": float(m.get("time") or 0), "meta": m, "local": None, "cloud": it})
        rows.sort(key=lambda r: r["time"], reverse=True)
        self.hist_rows = rows
        for ch in self.hist.winfo_children():
            ch.destroy()
        if not rows:
            w.label(self.hist, "Brak zapisanych testów. Pierwszy zapisze się sam po teście.", "small", c.muted).pack(anchor="w")
            return
        if err:
            w.label(self.hist, f"Chmura nie przyjęła raportu: {err}", "small", c.warning, wraplength=760).pack(anchor="w", pady=(0, 4))
        elif storage.plan(self.app.settings)[1] is False and storage.mode(self.app.settings) != "disk":
            w.label(self.hist, "Nie jesteś zalogowany - raporty są tylko na dysku. Zaloguj się: Ustawienia → Konto Aderis.", "small", c.warning).pack(anchor="w", pady=(0, 4))
        mx = max((r["meta"].get("down") or 0) for r in rows) or 1
        for r in rows[:12]:
            line = ctk.CTkFrame(self.hist, fg_color="transparent")
            line.pack(fill="x", pady=3)
            m = r["meta"]
            w.label(line, time.strftime("%d.%m %H:%M", time.localtime(r["time"])), "small", c.muted, width=92).pack(side="left")
            b = w.progress(line, width=140)
            b.set((m.get("down") or 0) / mx)
            b.pack(side="left", padx=6)
            w.label(line, f"↓ {m.get('down') or 0:.0f}  ↑ {m.get('up') or 0:.0f} Mb/s  ping {m.get('ping') or 0:.0f} ms", "small", c.text).pack(side="left", padx=4)
            w.button(line, "Usuń", lambda rr=r: self.delete_row(rr), "ghost", height=26, width=60).pack(side="right")
            w.button(line, "Otwórz", lambda rr=r: self.open_row(rr), "ghost", height=26, width=70).pack(side="right", padx=4)
            if r["cloud"]:
                w.badge(line, storage.LABEL_CLOUD, c.accent).pack(side="right", padx=2)
            if r["local"]:
                w.badge(line, storage.LABEL_DISK, c.accent2).pack(side="right", padx=2)

    def _html_for(self, r: dict, done) -> None:
        """Podaje ścieżkę do HTML raportu: z dysku od razu, a z chmury pobiera sam (do folderu tymczasowego)."""
        if r["local"] and r["local"]["file"].exists():
            done(r["local"]["file"])
            return

        def work():
            rep = cloud.get_report(int(r["cloud"]["id"]))
            d = paths.reports_dir() / "_z_chmury"
            d.mkdir(parents=True, exist_ok=True)
            p = d / time.strftime("raport-%Y-%m-%d_%H-%M-%S.html", time.localtime(r["time"]))
            p.write_text(rep["html"], encoding="utf-8")
            return p
        self.app.toast.show("Pobieram raport z chmury…", "info")
        self.app.bg.run(work, done, lambda e: self.app.toast.show(str(e), "err", 6000))

    def _open(self, p) -> None:
        ok, msg = openfile.open_path(p)
        if not ok or msg:
            self.app.toast.show(msg, "err" if not ok else "warn", 6000)

    def open_row(self, r: dict) -> None:
        self._html_for(r, self._open)

    def delete_row(self, r: dict) -> None:
        where = storage.where_label(bool(r["local"]), bool(r["cloud"]))
        if not w.confirm(self, "Usuń raport", f"Usunąć ten test i raport?\nZostanie usunięty z: {where}.", "Usuń", danger=True):
            return
        if r["local"]:
            for ext in (".json", ".html", ".txt"):
                (paths.reports_dir() / (r["local"]["stem"] + ext)).unlink(missing_ok=True)
        if r["cloud"]:
            def work():
                cloud.delete_item(int(r["cloud"]["id"]))
                storage.index.invalidate("report")
            self.app.bg.run(work, lambda _r: self.reload_history(), lambda e: self.app.toast.show(str(e), "err", 6000))
        self.reload_history()

    # --------------------------------------------------------------- ostatni raport: otwórz / zapisz jako / kopiuj
    def open_report(self) -> None:
        txt, html = self._report()
        if not html:
            self.app.toast.show("Najpierw zrób test.", "warn")
            return
        d = paths.reports_dir() / "_podglad"
        d.mkdir(parents=True, exist_ok=True)
        p = d / "ostatni-raport.html"
        p.write_text(html, encoding="utf-8")
        self._open(p)

    def save_as(self) -> None:
        txt, html = self._report()
        if not html:
            self.app.toast.show("Najpierw zrób test.", "warn")
            return
        path = fd.asksaveasfilename(parent=self.winfo_toplevel(), defaultextension=".html", initialfile=time.strftime("raport-internet-%Y-%m-%d.html"),
                                    filetypes=[("Raport HTML (z wykresami)", "*.html"), ("Raport tekstowy", "*.txt")])
        if not path:
            return
        data = txt if path.lower().endswith(".txt") else html
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(data)
        except OSError as e:
            self.app.toast.show(f"Nie udało się zapisać: {e}", "err")
            return
        downloadlog.add("report", "Raport zapisany ręcznie", path, "Dysk", len(data.encode("utf-8")))
        self.app.toast.show("Raport zapisany.", "ok")

    def copy_report(self) -> None:
        txt, _ = self._report()
        if not txt:
            self.app.toast.show("Najpierw zrób test.", "warn")
            return
        self.clipboard_clear()
        self.clipboard_append(txt)
        self.app.toast.show("Raport skopiowany - wklej go w czacie lub mailu do dostawcy.", "ok")

    def on_show(self) -> None:
        self.reload_history()
