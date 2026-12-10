"""Benchmark: jeden przycisk, cztery kafelki (procesor, RAM, dysk, karta graficzna), historia i porównanie z poprzednim testem."""
from __future__ import annotations

import tkinter as tk

import customtkinter as ctk

from ... import benchmark as bm, benchreport as br
from .. import charts, theme, widgets as w
from ..app import Page
from ..theme import c


class RamSticks(tk.Canvas):
    """Kości RAM jak w prawdziwym komputerze: zielony słupek = zajęta pamięć, pod spodem pojemność i prędkość (EXPO/XMP)."""

    def __init__(self, master, **kw):
        super().__init__(master, height=170, bg=c.card, highlightthickness=0, **kw)

    def show(self, mods: list, used_frac: float) -> None:
        self.delete("all")
        if not mods:
            self.create_text(10, 80, anchor="w", fill=c.muted, font=("Segoe UI", 10), text="Brak danych o kościach (dostępne w Windows).")
            return
        x = 10
        for m in mods[:8]:
            self.create_text(x + 35, 10, text=m["slot"][-8:], fill=c.muted, font=("Segoe UI", 8))
            self.create_rectangle(x, 22, x + 70, 122, outline=theme_line(), fill="#111318")
            h = int(96 * max(0.0, min(1.0, used_frac)))
            self.create_rectangle(x + 2, 120 - h, x + 68, 120, outline="", fill="#6dbb2b")
            for i in range(14):
                self.create_rectangle(x + 4 + i * 4.6, 128, x + 7 + i * 4.6, 132, outline="", fill="#d9a21b")
            now, rated = m.get("now") or 0, m.get("rated") or 0
            slow = bool(now and rated and now + 50 < rated)
            self.create_text(x + 35, 146, text=f"{m['gb']} GB", fill=c.text, font=("Segoe UI", 9, "bold"))
            self.create_text(x + 35, 162, text=(f"{now} MT/s" if now else "?"), fill=(c.warning if slow else c.muted), font=("Segoe UI", 8))
            x += 90


def theme_line() -> str:
    return theme.blend(c.card, "#FFFFFF", 0.25)


class BenchmarkPage(Page):
    title = "Benchmark"
    subtitle = "Szybki test procesora, RAM, dysku i karty graficznej (ok. 30 s). Porównuj wyniki przed i po optymalizacji."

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
        self.copy_btn = w.button(row, "Kopiuj", self.copy, "ghost", height=44, width=90)
        self.copy_btn.pack(side="left", padx=(10, 0))
        w.button(row, "Zapisz raport (PNG)", self.save_png, "ghost", height=44, width=180).pack(side="left", padx=(8, 0))
        w.button(row, "Zapisz dane (CSV)", self.save_csv, "ghost", height=44, width=170).pack(side="left", padx=(8, 0))
        self.state = w.label(top, "", "body", c.muted)
        self.state.pack(fill="x", padx=22, pady=(0, 4))
        self.bar = w.progress(top)
        self.bar.set(0)
        self.bar.pack(fill="x", padx=22, pady=(0, 16))

        live = w.card(self.body)
        live.pack(fill="x", pady=(14, 0))
        w.label(live, "Tak to jest mierzone - na żywo", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(16, 0))
        w.label(live, "Każdy wykres to prawdziwe pomiary w trakcie testu (próbka co ułamek sekundy). Bez udawania i bez zawyżania: dysk jest testowany "
                "z pominięciem pamięci podręcznej systemu, a karta graficzna - realnym kodowaniem wideo.", "small", c.muted, wraplength=720).pack(fill="x", padx=22)
        grid = ctk.CTkFrame(live, fg_color="transparent")
        grid.pack(fill="x", padx=14, pady=(8, 14))
        self.sparks = {}
        specs = (("cpu1", "Procesor - 1 wątek", "MB/s", "#5AA9FF"), ("cpuN", "Procesor - wszystkie wątki", "MB/s", "#5AA9FF"),
                 ("ram", "RAM - kopiowanie", "GB/s", "#6DBB2B"), ("write", "Dysk - zapis", "MB/s", "#FFB020"),
                 ("read", "Dysk - odczyt", "MB/s", "#FFB020"), ("iops", "Dysk - losowy odczyt 4K", "IOPS", "#FFB020"))
        for i, (key, name, unit, col) in enumerate(specs):
            grid.grid_columnconfigure(i % 3, weight=1, uniform="sp")
            sp = charts.Spark(grid, name, unit, col)
            sp.grid(row=i // 3, column=i % 3, sticky="ew", padx=6, pady=4)
            self.sparks[key] = sp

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
            sub = w.label(card, "", "small", c.muted, wraplength=230, justify="left")
            sub.pack(fill="x", padx=16, pady=(0, 14))
            self.tile[key] = (big, sub)
            if key == "gpu":
                self.gpu_btn = w.button(card, "Pobierz moduł wideo", self._get_video_module, "ghost", height=30)

        self.ramcard = w.card(self.body)
        self.ramcard.pack(fill="x", pady=(14, 0))
        w.label(self.ramcard, "Kości pamięci", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(16, 0))
        self.ram_note = w.label(self.ramcard, "", "small", c.muted, wraplength=720, justify="left")
        self.ram_note.pack(fill="x", padx=22, pady=(0, 4))
        self.sticks = RamSticks(self.ramcard)
        self.sticks.pack(fill="x", padx=22, pady=(0, 14))
        self.charts = w.card(self.body)
        self.charts.pack(fill="x", pady=(14, 0))
        w.label(self.charts, "Wyniki na wykresie", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(16, 4))
        self.bars = charts.BarChart(self.charts)
        self.bars.pack(fill="x", padx=22)
        w.label(self.charts, "Historia wyniku łącznego", "body", c.muted, "bold").pack(fill="x", padx=22, pady=(10, 0))
        self.line = charts.LineChart(self.charts)
        self.line.pack(fill="x", padx=22, pady=(0, 14))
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
        for sp in self.sparks.values():
            sp.reset()

        def emit(stage: str, v: float) -> None:
            sp = self.sparks.get(stage)
            if sp is not None:
                self.app.bg.call(sp.push, v)

        def prog(msg: str, frac: float) -> None:
            self.app.bg.call(lambda: (self.state.configure(text=msg), self.bar.set(frac)))

        def work():
            return bm.run_all(prog, paths_dir(), emit)

        def paths_dir():
            from ... import paths
            return paths.install_root() / "bench"

        def done(res):
            self._running = False
            self.btn.configure(state="normal", text="Uruchom benchmark")
            hist = bm.load_history()
            prev = hist[-1] if hist else None
            for k, sp in self.sparks.items():
                sp.active = False
                sp.redraw()
            bm.save_result(res)
            self._show(res, prev)
            self._render_hist()
            self.state.configure(text=f"Gotowe w {res['seconds']} s")

        def fail(e):
            self._running = False
            self.btn.configure(state="normal", text="Uruchom benchmark")
            self.state.configure(text="Test nie powiódł się: " + str(e))
        self.app.bg.run(work, done, fail)

    def _ram_used(self) -> float:
        try:
            import psutil  # type: ignore
            return psutil.virtual_memory().percent / 100
        except Exception:
            return 0.5

    def _get_video_module(self) -> None:
        from ... import clips as cl
        self.gpu_btn.configure(state="disabled", text="Pobieram…")

        def prog(msg, frac):
            self.app.bg.call(lambda: self.state.configure(text=msg))

        def done(_):
            self.gpu_btn.configure(state="normal", text="Pobierz moduł wideo")
            self.app.toast.show("Moduł gotowy - uruchom benchmark ponownie.", "ok")

        def fail(e):
            self.gpu_btn.configure(state="normal", text="Pobierz moduł wideo")
            self.app.toast.show("Nie udało się pobrać: " + str(e), "err", 5000)
        self.app.bg.run(lambda: cl.install_ffmpeg(prog), done, fail)

    def _show(self, r: dict, prev) -> None:
        self.last = r
        cmp = bm.compare(prev, r)

        def delta(k):
            return ("" if k not in cmp else f"   {'+' if cmp[k] >= 0 else ''}{cmp[k]}% vs poprzedni")
        t = self.tile
        rt = bm.rating
        t["cpu"][0].configure(text=f"{r['cpu']['score']:.0f}")
        t["cpu"][1].configure(text=f"{rt('cpu', r['cpu']['score'])}\n1 wątek {r['cpu']['single_mbps']:.0f} MB/s\nwszystkie {r['cpu']['multi_mbps']:.0f} MB/s{delta('cpu')}")
        t["ram"][0].configure(text=f"{r['ram']['score']:.0f}")
        t["ram"][1].configure(text=f"{rt('ram', r['ram']['score'])}\n{r['ram']['gbps']} GB/s{delta('ram')}")
        d = r["disk"]
        t["disk"][0].configure(text=f"{d.get('score', 0):.0f}")
        t["disk"][1].configure(text=(f"{rt('disk', d.get('score', 0))}\nzapis {d.get('write_mbps')} MB/s\nodczyt {d.get('read_mbps')} MB/s\n4K {d.get('iops_4k', 0):.0f} IOPS{delta('disk')}"
                                     if "error" not in d else d["error"]))
        g = r.get("gpu") or {}
        gd = r["info"].get("gpu_detail")
        name = (gd or {}).get("name") or ", ".join(r["info"].get("gpus") or []) or "brak danych"
        extra = f"\n{gd.get('vram_gb') or '?'} GB • {gd.get('core_mhz') or '?'} MHz • {gd.get('temp') or '?'}°C" if gd else ""
        if g.get("skipped") == "no_hw_encoder":
            t["gpu"][0].configure(text="—")
            t["gpu"][1].configure(text=f"{name}{extra}\nBrak sprzętowego kodera wideo - nie da się tego uczciwie zmierzyć.")
            self.gpu_btn.pack_forget()
        elif g.get("fps"):
            t["gpu"][0].configure(text=f"{g['score']:.0f}")
            cpu_fps = f" (procesor: {g['cpu_fps']:.0f})" if g.get("cpu_fps") else ""
            t["gpu"][1].configure(text=f"{rt('gpu', g['score'])}\n{name}\nkodowanie 1080p: {g['fps']:.0f} kl./s{cpu_fps}{extra}{delta('gpu')}")
            self.gpu_btn.pack_forget()
        else:
            t["gpu"][0].configure(text="—")
            t["gpu"][1].configure(text=f"{name}{extra}\nTest karty wymaga modułu wideo (jednorazowo ok. 150 MB).")
            self.gpu_btn.pack(fill="x", padx=16, pady=(0, 12))
        self.sticks.show(r.get("ram_modules") or [], self._ram_used())
        rows = [("Procesor", r["cpu"]["score"], "#5AA9FF", rt("cpu", r["cpu"]["score"])), ("RAM", r["ram"]["score"], "#6DBB2B", rt("ram", r["ram"]["score"])),
                ("Dysk", d.get("score", 0), "#FFB020", rt("disk", d.get("score", 0))), ("Karta graficzna", g.get("score", 0), "#BE78FF", rt("gpu", g.get("score", 0)) or "nie testowano")]
        self.bars.set(rows)
        hist = [h for h in bm.load_history() if h.get("method") == r.get("method")]
        if not hist or hist[-1].get("when") != r.get("when"):
            hist = hist + [r]
        self.line.set([(h.get("when", "")[5:10], h.get("total", 0)) for h in hist[-12:]])
        for k, sp in self.sparks.items():
            vals = (r.get("samples") or {}).get(k)
            if vals:
                sp.set(vals)
        mods = r.get("ram_modules") or []
        slow = [m for m in mods if m.get("now") and m.get("rated") and m["now"] + 50 < m["rated"]]
        self.ram_note.configure(text=(f"Uwaga: pamięć pracuje wolniej ({slow[0]['now']} MT/s) niż deklaruje ({slow[0]['rated']} MT/s). "
                                      "Włącz profil EXPO / XMP w BIOS-ie - to darmowe, odczuwalne przyspieszenie." if slow else
                                      "Pamięć pracuje z deklarowaną prędkością." if mods else ""),
                                text_color=(c.warning if slow else c.muted))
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
            w.label(row, f"CPU {r['cpu']['score']:.0f}   RAM {r['ram']['score']:.0f}   Dysk {r['disk'].get('score', 0):.0f}" + (f"   GPU {r['gpu']['score']:.0f}" if r.get('gpu', {}).get('score') else ''), "small", c.text).pack(side="left", padx=10)
            w.label(row, f"{r['total']} pkt", "body", c.accent, "bold").pack(side="right")
        w.label(self.hist, "", "small", c.muted).pack(pady=(0, 8))

    def _need_result(self) -> bool:
        if self.last:
            return True
        self.app.toast.show("Najpierw uruchom benchmark.", "warn")
        return False

    def save_png(self) -> None:
        if not self._need_result():
            return
        from tkinter import filedialog
        f = filedialog.asksaveasfilename(title="Zapisz raport", defaultextension=".png", initialfile="Aderis-benchmark.png", filetypes=[("Obraz PNG", "*.png")])
        if f:
            try:
                br.save_png(self.last, bm.load_history(), __import__("pathlib").Path(f))
                self.app.toast.show("Zapisano raport: " + f, "ok", 5000)
            except OSError as e:
                self.app.toast.show(f"Nie udało się zapisać: {e}", "err")

    def save_csv(self) -> None:
        if not self._need_result():
            return
        from tkinter import filedialog
        f = filedialog.asksaveasfilename(title="Zapisz dane", defaultextension=".csv", initialfile="Aderis-benchmark.csv", filetypes=[("Plik CSV", "*.csv")])
        if f:
            try:
                open(f, "w", encoding="utf-8-sig", newline="").write(br.to_csv(self.last))
                self.app.toast.show("Zapisano dane: " + f, "ok", 5000)
            except OSError as e:
                self.app.toast.show(f"Nie udało się zapisać: {e}", "err")

    def copy(self) -> None:
        if not self.last:
            self.app.toast.show("Najpierw uruchom benchmark.", "warn")
            return
        self.clipboard_clear()
        self.clipboard_append(bm.to_text(self.last))
        self.app.toast.show("Skopiowano wynik do schowka.", "ok")
