"""Panel główny: statystyki na żywo, wykryte aplikacje i szybka optymalizacja."""
from __future__ import annotations

import customtkinter as ctk

from ... import analyzer, automation, cleaner, roblox, winsys
from ...cleaner import fmt_bytes
from .. import anim, theme, widgets as w
from ..app import Page
from ..theme import c


class DashboardPage(Page):
    title = "Panel główny"
    subtitle = "Podgląd komputera na żywo i optymalizacja jednym kliknięciem."

    def __init__(self, master, app):
        super().__init__(master, app)
        self.cpu = winsys.CpuMeter()
        self.grid_columnconfigure(0, weight=1)

        # --- hero: wynik kondycji + Zwiększ FPS
        hero = w.card(self)
        hero.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        hero.grid_columnconfigure(1, weight=1)
        self.ring = anim.ScoreRing(hero, size=140, thickness=12)
        self.ring.grid(row=0, column=0, rowspan=2, padx=(22, 18), pady=18)
        self.hero_title = w.label(hero, "Sprawdzam komputer…", "heading", c.text, "bold")
        self.hero_title.grid(row=0, column=1, sticky="sw", pady=(20, 0))
        self.hero_sub = w.label(hero, "Analiza trwa kilka sekund.", "body", c.muted, wraplength=520)
        self.hero_sub.grid(row=1, column=1, sticky="nw")
        hb = ctk.CTkFrame(hero, fg_color="transparent")
        hb.grid(row=0, column=2, rowspan=2, padx=22)
        self.fps_btn = w.button(hb, "🚀  Zwiększ FPS", self.boost_fps, "primary", height=46, width=190)
        self.fps_btn.pack()
        w.button(hb, "Pełna analiza", lambda: app.show_page("diagnostics"), "ghost", height=32, width=190).pack(pady=(8, 0))
        self.hero_steps = w.label(hero, "", "small", c.accent2, wraplength=560)
        self.hero_steps.grid(row=2, column=0, columnspan=3, sticky="w", padx=22, pady=(0, 14))
        self._score_at = 0.0

        row = ctk.CTkFrame(self, fg_color="transparent")
        row.grid(row=1, column=0, sticky="ew")
        for i in range(4):
            row.grid_columnconfigure(i, weight=1, uniform="tiles")
        self.t_ram = w.StatTile(row, "Pamięć RAM", bar_color=c.accent)
        self.t_cpu = w.StatTile(row, "Procesor", bar_color=c.accent2)
        self.t_disk = w.StatTile(row, "Dysk systemowy", bar_color=c.success)
        self.t_cache = w.StatTile(row, "Cache do odzyskania", with_bar=False)
        for i, t in enumerate((self.t_ram, self.t_cpu, self.t_disk, self.t_cache)):
            t.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0 if i == 3 else 8))

        # --- szybkie akcje (jedno kliknięcie = jedna rzecz)
        qa = w.card(self)
        qa.grid(row=2, column=0, sticky="ew", pady=(14, 0))
        w.label(qa, "Szybkie akcje", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(16, 8))
        grid = ctk.CTkFrame(qa, fg_color="transparent")
        grid.pack(fill="x", padx=18, pady=(0, 16))
        self.act_btns = {}
        acts = [("🧠  Zwolnij RAM", "ram", "Oddaje pamięć, której nic nie używa"),
                ("🌐  Wyczyść DNS", "dns", "Naprawia „dziwne” wczytywanie stron"),
                ("🧹  Wyczyść cache", "clean", "Usuwa śmieci aplikacji"),
                ("⚙️  Napraw ustawienia", "tweaks", "Włącza bezpieczne ustawienia pod gry"),
                ("🎮  Doping gry", "game_boost", "Więcej mocy dla uruchomionej gry"),
                ("🛡  Szybki skan", "scan", "Szybkie sprawdzenie antywirusem")]
        for i, (txt, key, tip) in enumerate(acts):
            grid.grid_columnconfigure(i % 3, weight=1, uniform="qa")
            cell = ctk.CTkFrame(grid, fg_color="transparent")
            cell.grid(row=i // 3, column=i % 3, sticky="ew", padx=4, pady=4)
            b = w.button(cell, txt, lambda k=key: self.run_action(k), "ghost", height=40)
            b.pack(fill="x")
            w.label(cell, tip, "small", c.muted).pack(anchor="w", padx=6, pady=(2, 0))
            self.act_btns[key] = b
        for i, (txt, pid) in enumerate((("📶  Test internetu", "speed"), ("🌡  Temperatury i wentylatory", "fan"), ("🧰  Wszystkie opcje Windows", "system"))):
            b = w.button(grid, txt, lambda p=pid: app.show_page(p), "ghost", height=40)
            b.grid(row=2, column=i, sticky="ew", padx=4, pady=(8, 4))

        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.grid(row=3, column=0, sticky="nsew", pady=(14, 0))
        self.grid_rowconfigure(3, weight=1)
        bottom.grid_columnconfigure(0, weight=3, uniform="b")
        bottom.grid_columnconfigure(1, weight=2, uniform="b")
        bottom.grid_rowconfigure(0, weight=1)

        # --- szybka optymalizacja
        q = w.card(bottom)
        q.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        w.label(q, "Szybka optymalizacja", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(20, 4))
        w.label(q, "Czyści cache zaznaczonych domyślnie aplikacji (Roblox, Discord, Opera, przeglądarki, launchery…) "
                   "i zwalnia pamięć RAM. Uruchomione aplikacje są pomijane - nic nie zostanie przerwane.",
                "body", c.muted, wraplength=400).pack(fill="x", padx=22)
        self.q_btn = w.button(q, "⚡  Optymalizuj teraz", self.quick, "primary", height=48)
        self.q_btn.pack(fill="x", padx=22, pady=(18, 10))
        self.q_bar = w.progress(q)
        self.q_bar.set(0)
        self.q_bar.pack(fill="x", padx=22)
        self.q_res = w.label(q, "Gotowe do działania.", "body", c.muted, wraplength=400)
        self.q_res.pack(fill="x", padx=22, pady=(10, 0))
        w.divider(q).pack(fill="x", padx=22, pady=18)
        links = ctk.CTkFrame(q, fg_color="transparent")
        links.pack(fill="x", padx=22, pady=(0, 20))
        for txt, pid in (("Optymalizacja gier", "games"), ("Wybierz aplikacje do czyszczenia", "cleaner")):
            w.button(links, txt, lambda p=pid: app.show_page(p), "ghost", height=34).pack(side="left", padx=(0, 8))

        # --- wykryte aplikacje
        d = w.card(bottom)
        d.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        w.label(d, "Wykryte na tym komputerze", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(20, 8))
        self.detect = ctk.CTkFrame(d, fg_color="transparent")
        self.detect.pack(fill="both", expand=True, padx=22, pady=(0, 16))

        self._scanned = False
        self._ticking = False
        self.after(300, self._tick)

    def run_action(self, key: str) -> None:
        b = self.act_btns.get(key)
        if b:
            b.configure(state="disabled")
            self.after(2500, lambda: b.configure(state="normal"))
        self.app.run_auto_task(key, manual=True)

    # ------------------------------------------------------------------ odświeżanie
    def on_show(self) -> None:
        self._refresh_detected()
        self._refresh_score()
        if not self._scanned:
            self._scanned = True
            self._scan_cache()

    def _tick(self) -> None:
        if self.app.current_page_id() != "dashboard" or self._ticking:
            self.after(2500, self._tick)
            return
        self._ticking = True

        def work():
            return winsys.memory_status(), self.cpu.sample(), winsys.disk_free()

        def done(res):
            self._ticking = False
            mem, cpu, disk = res
            if mem:
                total, avail = mem
                used = total - avail
                self.t_ram.set(f"{used / total * 100:.0f}%", f"{fmt_bytes(used)} z {fmt_bytes(total)}", used / total,
                               c.danger if used / total > 0.9 else (c.warning if used / total > 0.75 else c.accent))
            if cpu is not None:
                self.t_cpu.set(f"{cpu:.0f}%", "Obciążenie całkowite", cpu / 100,
                               c.danger if cpu > 90 else (c.warning if cpu > 70 else c.accent2))
            if disk:
                total, free = disk
                self.t_disk.set(fmt_bytes(free), f"wolne z {fmt_bytes(total)}", (total - free) / total,
                                c.danger if free / total < 0.1 else c.success)
            self.after(2500, self._tick)

        def fail(_e):
            self._ticking = False
            self.after(5000, self._tick)
        self.app.bg.run(work, done, fail)

    def _scan_cache(self) -> None:
        entries = [e for e in self.app.catalog if e.get("default")]
        self.t_cache.set("…", "skanowanie")

        def done(res):
            ready = [r for r in res if not r.blocked_by and r.size]
            held = sum(r.size for r in res if r.blocked_by)
            sub = f"w {len(ready)} aplikacjach"
            if held:
                sub += f"  (+{fmt_bytes(held)} w uruchomionych)"
            self.t_cache.set(fmt_bytes(sum(r.size for r in ready)), sub)

        self.app.bg.run(lambda: cleaner.scan(entries), done, lambda e: self.t_cache.set("—", "błąd skanowania"))

    def _refresh_detected(self) -> None:
        def work():
            return roblox.find_installs(), cleaner.running_processes()

        def done(res):
            installs, running = res
            for ch in self.detect.winfo_children():
                ch.destroy()
            rows = []
            for kind, name in (("player", "Roblox Player"), ("studio", "Roblox Studio")):
                inst = installs.get(kind)
                rows.append((name, ("Wykryty • " + inst.version[-8:]) if inst else "Nie wykryto", bool(inst)))
            live = [e["name"].split(" – ")[0] for e in self.app.catalog if cleaner.blocking(e, running)]
            for n in dict.fromkeys(live):
                rows.append((n, "Uruchomiony teraz", True))
            for name, state, ok in rows[:9]:
                line = ctk.CTkFrame(self.detect, fg_color="transparent")
                line.pack(fill="x", pady=4)
                ctk.CTkLabel(line, text="●", width=16, text_color=c.success if ok else c.muted).pack(side="left")
                w.label(line, name, "body", c.text, "bold").pack(side="left", padx=(4, 0))
                w.label(line, state, "small", c.muted, anchor="e").pack(side="right")

        self.app.bg.run(work, done)

    # ------------------------------------------------------------------ szybka optymalizacja
    def quick(self) -> None:
        entries = [e for e in self.app.catalog if e.get("default")]
        if not w.confirm(self, "Szybka optymalizacja",
                         f"Wyczyścić cache {len(entries)} aplikacji i zwolnić pamięć RAM?\n"
                         "Aplikacje, które są teraz uruchomione, zostaną pominięte.", "Optymalizuj"):
            return
        self.q_btn.configure(state="disabled")
        self.q_res.configure(text="Czyszczenie…", text_color=c.muted)
        self.q_bar.set(0)

        def work():
            def prog(i, n, r):
                self.app.bg.call(self.q_bar.set, i / n * 0.9)
            res = cleaner.clean(entries, progress=prog)
            ram = winsys.trim_ram()
            return res, ram

        def done(out):
            res, ram = out
            freed = sum(r.size for r in res)
            skipped = [r.name.split(" – ")[0] for r in res if r.error]
            msg = f"Zwolniono {fmt_bytes(freed)} z dysku"
            if ram.get("ok"):
                msg += f" i {fmt_bytes(ram.get('freed', 0))} pamięci RAM"
            msg += "."
            if skipped:
                msg += f"\nPominięto (uruchomione): {', '.join(dict.fromkeys(skipped))}."
            self.q_bar.set(1)
            self.q_res.configure(text=msg, text_color=c.success)
            self.q_btn.configure(state="normal")
            self.app.toast.show(f"Gotowe - zwolniono {fmt_bytes(freed)}.", "ok")
            self._scan_cache()

        def fail(e):
            self.q_btn.configure(state="normal")
            self.q_res.configure(text=f"Błąd: {e}", text_color=c.danger)

        self.app.bg.run(work, done, fail)

    # ------------------------------------------------------------------ wynik kondycji
    def _refresh_score(self, force: bool = False) -> None:
        import time as _t
        if not force and _t.time() - self._score_at < 90:
            return
        self._score_at = _t.time()

        def work():
            facts = analyzer.collect_facts(self.app)
            fs = analyzer.analyze(facts)
            return analyzer.score(fs), [f for f in fs if f.severity in ("crit", "warn")]

        def done(res):
            sc, issues = res
            self.ring.set(sc)
            if sc >= 85:
                self.hero_title.configure(text="Komputer jest w świetnej formie")
                self.hero_sub.configure(text="Nic poważnego nie wymaga uwagi. „Zwiększ FPS” zwolni jeszcze trochę zasobów przed grą.")
            else:
                self.hero_title.configure(text=f"Znaleziono {len(issues)} " + ("problem" if len(issues) == 1 else "problemów do poprawy"))
                self.hero_sub.configure(text="Najważniejsze: " + "; ".join(f.title for f in issues[:2]) + ". Otwórz pełną analizę, by je naprawić.")

        self.app.bg.run(work, done, lambda e: self.hero_title.configure(text="Nie udało się sprawdzić komputera"))

    def boost_fps(self) -> None:
        """Bezpieczne optymalizacje pod grę: ustawienia Windows, RAM, DNS i dopingowanie uruchomionych gier."""
        self.fps_btn.configure(state="disabled", text="Optymalizuję…")
        tasks = ["tweaks", "ram", "dns", "game_boost"]
        done_lines: list[str] = []

        def work():
            running = cleaner.running_processes()
            out = []
            for i, t in enumerate(tasks):
                self.app.bg.call(lambda txt=f"{automation.TASK_LABELS[t]}…": self.hero_steps.configure(text=txt))
                ok, msg = automation.run_task(t, self.app.settings, self.app.catalog, self.app.games, running)
                out.append((t, ok, msg))
            return out

        def done(res):
            self.fps_btn.configure(state="normal", text="🚀  Zwiększ FPS")
            good = [m for _t, ok, m in res if ok]
            self.hero_steps.configure(text="✓ " + "   ✓ ".join(f"{automation.TASK_LABELS[t]}" for t, ok, _m in res if ok), text_color=c.success)
            self.app.toast.show("Gotowe - komputer jest przygotowany do gry.", "ok")
            self._refresh_score(force=True)

        self.app.bg.run(work, done, lambda e: (self.fps_btn.configure(state="normal", text="🚀  Zwiększ FPS"),
                                               self.app.toast.show(f"Błąd: {e}", "err")))
