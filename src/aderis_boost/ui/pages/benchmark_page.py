"""Benchmark: jeden przycisk, cztery kafelki (procesor, RAM, dysk, karta graficzna), historia i porównanie z poprzednim testem."""
from __future__ import annotations

import customtkinter as ctk

from ... import benchmark as bm
from .. import theme, widgets as w
from ..app import Page
from ..theme import c


class BenchmarkPage(Page):
    title = "Benchmark"
    subtitle = "Szybki test procesora, RAM, dysku i karty graficznej (ok. 20 s). Porównuj wyniki przed i po optymalizacji."

    def __init__(self, master, app):
        super().__init__(master, app)
        self.body = w.scroll_frame(self)
        self.body.pack(fill="both", expand=True)
        self.body.grid_columnconfigure(0, weight=1)
        self._running = False
        self.last = None
        self._build()
        hist = bm.load_history()
        if hist:
            self._show(hist[-1], hist[-2] if len(hist) > 1 else None)

    def _build(self) -> None:
        top = w.card(self.body)
        top.pack(fill="x")
        w.label(top, "Sprawdź, jak szybki jest Twój komputer", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(18, 2))
        w.label(top, "Test jest bezpieczny: działa tylko w aplikacji, nie używa sterowników i nie dotyka gier. Na czas testu zamknij "
                "ciężkie programy, żeby wynik był uczciwy.", "small", c.muted, wraplength=720).pack(fill="x", padx=22)
        row = ctk.CTkFrame(top, fg_color="transparent")
        row.pack(fill="x", padx=22, pady=(12, 16))
        self.btn = w.button(row, "Uruchom benchmark", self.start, "primary", height=44, width=230)
        self.btn.pack(side="left")
        self.copy_btn = w.button(row, "Kopiuj wynik", self.copy, "ghost", height=44, width=150)
        self.copy_btn.pack(side="left", padx=10)
        self.state = w.label(row, "", "body", c.muted)
        self.state.pack(side="left", padx=10)
        self.bar = w.progress(top)
        self.bar.set(0)
        self.bar.pack(fill="x", padx=22, pady=(0, 16))

        self.tiles = ctk.CTkFrame(self.body, fg_color="transparent")
        self.tiles.pack(fill="x", pady=(14, 0))
        for i in range(4):
            self.tiles.grid_columnconfigure(i, weight=1, uniform="t")
        self.tile = {}
        for i, (key, name) in enumerate((("cpu", "Procesor"), ("ram", "Pamięć RAM"), ("disk", "Dysk"), ("gpu", "Karta graficzna"))):
            card = w.card(self.tiles)
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 7, 0 if i == 3 else 7))
            w.label(card, name, "body", c.muted, "bold").pack(fill="x", padx=16, pady=(14, 0))
            big = w.label(card, "—", "title", c.text, "bold")
            big.pack(fill="x", padx=16)
            sub = w.label(card, "", "small", c.muted, wraplength=170, justify="left")
            sub.pack(fill="x", padx=16, pady=(0, 14))
            self.tile[key] = (big, sub)

        self.total = w.card(self.body)
        self.total.pack(fill="x", pady=(14, 0))
        self.total_lbl = w.label(self.total, "Wynik łączny: —", "heading", c.text, "bold")
        self.total_lbl.pack(fill="x", padx=22, pady=(16, 2))
        self.sys_lbl = w.label(self.total, "", "small", c.muted, wraplength=720, justify="left")
        self.sys_lbl.pack(fill="x", padx=22, pady=(0, 16))
        self.hist = w.card(self.body)
        self.hist.pack(fill="x", pady=(14, 20))
        self._render_hist()

    # ------------------------------------------------------------------ uruchamianie
    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self.btn.configure(state="disabled", text="Trwa test…")
        self.bar.set(0.02)

        def prog(msg: str, frac: float) -> None:
            self.app.bg.call(lambda: (self.state.configure(text=msg), self.bar.set(frac)))

        def work():
            return bm.run_all(prog, paths_dir())

        def paths_dir():
            from ... import paths
            return paths.install_root() / "bench"

        def done(res):
            self._running = False
            self.btn.configure(state="normal", text="Uruchom benchmark")
            hist = bm.load_history()
            prev = hist[-1] if hist else None
            bm.save_result(res)
            self._show(res, prev)
            self._render_hist()
            self.state.configure(text=f"Gotowe w {res['seconds']} s")

        def fail(e):
            self._running = False
            self.btn.configure(state="normal", text="Uruchom benchmark")
            self.state.configure(text="Test nie powiódł się: " + str(e))
        self.app.bg.run(work, done, fail)

    def _show(self, r: dict, prev) -> None:
        self.last = r
        cmp = bm.compare(prev, r)

        def delta(k):
            return ("" if k not in cmp else f"   {'+' if cmp[k] >= 0 else ''}{cmp[k]}% vs poprzedni")
        t = self.tile
        t["cpu"][0].configure(text=f"{r['cpu']['score']:.0f}")
        t["cpu"][1].configure(text=f"1 wątek {r['cpu']['single_mbps']:.0f} MB/s\nwszystkie {r['cpu']['multi_mbps']:.0f} MB/s{delta('cpu')}")
        t["ram"][0].configure(text=f"{r['ram']['score']:.0f}")
        t["ram"][1].configure(text=f"{r['ram']['gbps']} GB/s{delta('ram')}")
        d = r["disk"]
        t["disk"][0].configure(text=f"{d.get('score', 0):.0f}")
        t["disk"][1].configure(text=(f"zapis {d.get('write_mbps')} MB/s\nodczyt {d.get('read_mbps')} MB/s{delta('disk')}" if "error" not in d else d["error"]))
        g = r["info"].get("gpu_detail")
        gl = r["info"].get("gpus") or []
        t["gpu"][0].configure(text="info")
        if g:
            t["gpu"][1].configure(text=f"{g['name']}\n{g.get('vram_gb') or '?'} GB • {g.get('core_mhz') or '?'} MHz • {g.get('temp') or '?'}°C")
        else:
            t["gpu"][1].configure(text=(", ".join(gl) or "brak danych") + "\nTest wydajności GPU wymagałby sterownika/gry - pomijam.")
        self.total_lbl.configure(text=f"Wynik łączny: {r['total']} pkt   {('(' + ('+' if cmp.get('total', 0) >= 0 else '') + str(cmp['total']) + '% vs poprzedni)') if 'total' in cmp else ''}")
        i = r["info"]
        self.sys_lbl.configure(text=f"{i.get('cpu')} • {i.get('cores')} • RAM {i.get('ram_gb')} GB • {r['when']}")

    def _render_hist(self) -> None:
        for ch in self.hist.winfo_children():
            ch.destroy()
        w.label(self.hist, "Historia testów", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(16, 6))
        hist = bm.load_history()
        if not hist:
            w.label(self.hist, "Jeszcze nie było żadnego testu.", "small", c.muted).pack(fill="x", padx=22, pady=(0, 16))
            return
        for r in reversed(hist[-8:]):
            row = ctk.CTkFrame(self.hist, fg_color="transparent")
            row.pack(fill="x", padx=22, pady=2)
            w.label(row, r.get("when", ""), "small", c.muted, width=130).pack(side="left")
            w.label(row, f"CPU {r['cpu']['score']:.0f}   RAM {r['ram']['score']:.0f}   Dysk {r['disk'].get('score', 0):.0f}", "small", c.text).pack(side="left", padx=10)
            w.label(row, f"{r['total']} pkt", "body", c.accent, "bold").pack(side="right")
        w.label(self.hist, "", "small", c.muted).pack(pady=(0, 8))

    def copy(self) -> None:
        if not self.last:
            self.app.toast.show("Najpierw uruchom benchmark.", "warn")
            return
        self.clipboard_clear()
        self.clipboard_append(bm.to_text(self.last))
        self.app.toast.show("Skopiowano wynik do schowka.", "ok")
