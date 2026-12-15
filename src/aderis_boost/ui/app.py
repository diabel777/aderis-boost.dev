"""Okno główne: pasek boczny, strony, toasty i logika automatycznych aktualizacji."""
from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Optional

import tkinter as tk

import customtkinter as ctk

from .. import automation, cleaner, config, display, fan as fanmod, games as gamesmod, hw, paths, roblox, winsys
from ..cleaner import running_processes
from ..ps import system_exe
from ..security import SecurityError
from ..settings import Settings
from ..updater import UpdateError, UpdateInfo, Updater, installed_versions
from ..version import APP_NAME, LAUNCHER_EXE, VERSION
from . import anim, theme, widgets as w
from .theme import c, font

log = logging.getLogger(__name__)

UPDATE_INTERVAL_MIN = 30   # stały, nieedytowalny odstęp sprawdzania aktualizacji


class Page(ctk.CTkFrame):
    title = ""
    subtitle = ""

    def __init__(self, master, app: "App"):
        super().__init__(master, fg_color="transparent")
        self.app = app

    def on_show(self) -> None:
        pass


class App(ctk.CTk):
    def __init__(self):
        theme.load()
        anim.set_enabled(theme.flags.animations)
        super().__init__(fg_color=c.bg)
        self.title(f"{APP_NAME}  v{VERSION}")
        self.geometry(f"{theme.win.width}x{theme.win.height}")
        self.minsize(theme.win.min_width, theme.win.min_height)

        self.settings = Settings()
        self.bg = w.Bg(self)
        self.toast = w.Toast(self)
        self.updater = Updater()
        self.catalog = config.load_apps()
        self.presets = config.load_presets()
        self.games_catalog = config.load_games()
        self.games: list[dict] = []
        self.reload_games()
        self.activity = automation.Activity()
        self.fan = fanmod.FanController(on_event=lambda m: log.warning("Wentylator: %s", m))
        self.gpu_sample = None
        self._auto_busy = False
        self._boosted: set[str] = set()
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        # stan aktualizacji: idle | checking | downloading | ready | uptodate | error
        self.update_state = "idle"
        self.update_text = ""
        self.update_progress = 0.0
        self.update_info: Optional[UpdateInfo] = None
        self._update_listeners: list[Callable[[], None]] = []

        self._pages: dict[str, Page] = {}
        self._nav: dict[str, ctk.CTkButton] = {}
        self._current: Optional[str] = None

        before = set(self.winfo_children())
        self._build_layout()
        self._layout_widgets = [w_ for w_ in self.winfo_children() if w_ not in before]
        self.show_page("dashboard")

        self.after(400, self._style_window)
        self._veil = None
        self._veil_job = None
        self._last_size = (0, 0)
        self.after(1500, self._arm_resize_veil)
        self.after(1800, self._startup_tasks)
        self.after(2500, self._prebuild_pages)
        self._setup_background()

    # ------------------------------------------------------------------ okno
    def _style_window(self) -> None:
        if os.name != "nt":
            return
        try:  # ciemny pasek tytułu Windows 10/11
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
            val = ctypes.c_int(1)
            for attr in (20, 19):
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), ctypes.sizeof(val))
        except Exception:
            pass
        ico = paths.resource_dir() / "assets" / "icon.ico"
        if ico.exists():
            def _set_icon():
                try:
                    self.iconbitmap(str(ico))
                except Exception:
                    pass
            _set_icon()
            self.after(300, _set_icon)      # customtkinter podmienia ikonę po ~200 ms - ustawiamy ją jeszcze raz

    # Podczas zmiany rozmiaru / przywracania okna customtkinter rysuje widgety z opóźnieniem (szare bloki).
    # Na czas zmiany zakrywamy okno jednolitym tłem, a po ustaniu ruchu odsłaniamy już dopasowany układ.
    def _arm_resize_veil(self) -> None:
        self._last_size = (self.winfo_width(), self.winfo_height())
        self.bind("<Configure>", self._on_configure, add="+")
        self.bind("<Map>", lambda e: self._show_veil(220) if e.widget is self else None, add="+")

    def _on_configure(self, e) -> None:
        if e.widget is not self:
            return
        size = (e.width, e.height)
        if size == self._last_size:
            return
        self._last_size = size
        self._show_veil(170)

    def _show_veil(self, ms: int) -> None:
        try:
            if self._veil is None:
                self._veil = tk.Frame(self, bg=c.bg, bd=0, highlightthickness=0)
            self._veil.configure(bg=c.bg)
            self._veil.place(x=0, y=0, relwidth=1, relheight=1)
            self._veil.lift()
            if self._veil_job:
                self.after_cancel(self._veil_job)
            self._veil_job = self.after(ms, self._hide_veil)
        except tk.TclError:
            pass

    def _hide_veil(self) -> None:
        self._veil_job = None
        try:
            self.update_idletasks()
            if self._veil is not None:
                self._veil.place_forget()
        except tk.TclError:
            pass

    def rebuild_ui(self, page: str = "dashboard") -> None:
        """Przeładowuje wygląd (motyw) bez restartu aplikacji: odbudowuje panele, a okno, pad, tray i zadania zostają."""
        theme.load()
        anim.set_enabled(theme.flags.animations)
        self.configure(fg_color=c.bg)
        for wd in list(getattr(self, "_layout_widgets", [])):
            try:
                wd.destroy()
            except Exception:
                pass
        self._pages, self._nav, self._current = {}, {}, None
        before = set(self.winfo_children())
        self._build_layout()
        self._layout_widgets = [w_ for w_ in self.winfo_children() if w_ not in before]
        self.toast.configure(fg_color=c.card)
        self.toast.lbl.configure(text_color=c.text)
        self.show_page(page)
        self.after(1200, self._prebuild_pages)

    def report_callback_exception(self, exc, val, tb):  # błąd w callbacku nie może zabić aplikacji
        if isinstance(val, tk.TclError):             # np. odświeżanie strony, którą właśnie przeładowano (zmiana motywu)
            log.debug("TclError w UI: %s", val)
            return
        log.error("Nieobsłużony wyjątek w UI", exc_info=(exc, val, tb))
        self.toast.show(f"Wystąpił błąd: {val}", "err")

    # ------------------------------------------------------------------ układ
    def _build_layout(self) -> None:
        from .pages import (benchmark_page, clips_page, overclock_page, cloud_page, disk_page, antivirus_page, assistant_page, automation_page, backups_page, cleaner_page, dashboard, diagnostics_page,
                            assistant_page, controllers_page, downloads_page, drivers_page, fan_page, games_page, settings_page, speedtest_page, system_page)
        self.page_defs = [
            ("dashboard", "Panel główny", dashboard.DashboardPage),
            ("games", "Gry", games_page.GamesPage),
            ("diagnostics", "Napraw problemy", diagnostics_page.DiagnosticsPage),
            ("automation", "Działa samo", automation_page.AutomationPage),
            ("cleaner", "Czyszczenie", cleaner_page.CleanerPage),
            ("system", "Szybszy Windows i internet", system_page.SystemPage),
            ("assistant", "Asystent AI", assistant_page.AssistantPage),
            ("speed", "Test internetu", speedtest_page.SpeedPage),
            ("benchmark", "Benchmark", benchmark_page.BenchmarkPage),
            ("clips", "Klipy", clips_page.ClipsPage),
            ("overclock", "Podkręcanie", overclock_page.OverclockPage),
            ("fan", "Wentylatory", fan_page.FanPage),
            ("controllers", "Pady i kierownice", controllers_page.ControllersPage),
            ("antivirus", "Ochrona", antivirus_page.AntivirusPage),
            ("drivers", "Sterowniki", drivers_page.DriversPage),
            ("backups", "Kopie zapasowe", backups_page.BackupsPage),
            ("cloud", "Chmura", cloud_page.CloudPage),
            ("disk", "Dysk", disk_page.DiskPage),
            ("downloads", "Pobrane", downloads_page.DownloadsPage),
            ("settings", "Ustawienia", settings_page.SettingsPage),
        ]
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # --- pasek boczny
        side = ctk.CTkFrame(self, width=244, corner_radius=0, fg_color=c.sidebar)
        side.grid(row=0, column=0, sticky="nsw")
        side.grid_propagate(False)
        ctk.CTkFrame(self, width=1, corner_radius=0, fg_color=c.edge).grid(row=0, column=0, sticky="nse")

        logo = ctk.CTkFrame(side, fg_color="transparent")
        logo.pack(fill="x", padx=20, pady=(14, 8))
        self._logo_img = None
        try:
            from PIL import Image
            self._logo_img = ctk.CTkImage(Image.open(paths.resource_dir() / "assets" / "logo_mark.png"), size=(46, 46))
        except Exception:
            pass
        if self._logo_img:
            ctk.CTkLabel(logo, text="", image=self._logo_img, width=46, height=46).pack(side="left")
        else:
            ctk.CTkLabel(logo, text="⚡", width=42, height=42, corner_radius=12, fg_color=c.accent,
                         text_color="#FFFFFF", font=ctk.CTkFont(size=20)).pack(side="left")
        names = ctk.CTkFrame(logo, fg_color="transparent")
        names.pack(side="left", padx=12)
        w.label(names, "Aderis", "heading", c.text, "bold").pack(anchor="w")
        w.label(names, "Boost", "small", c.accent2, "bold").pack(anchor="w")

        w.label(side, "MENU", "small", c.muted, "bold").pack(fill="x", padx=24, pady=(0, 4))
        navwrap = ctk.CTkFrame(side, fg_color="transparent")
        navwrap.pack(fill="x")
        self.nav_indicator = ctk.CTkFrame(navwrap, width=1, height=1, corner_radius=0, fg_color=c.sidebar)   # (wskaźnik niewidoczny - zaznaczenie to kapsuła)
        self._nav_anim = anim.Animator()
        self._nav_col: dict[str, str] = {}
        basic = ("dashboard", "games", "cleaner", "system", "diagnostics", "benchmark", "clips", "settings")
        groups = {"dashboard": "NA START", "assistant": "NARZĘDZIA", "overclock": "DLA GRACZY", "antivirus": "SYSTEM"}
        self._nav_more = bool(self.settings.get("nav_more", False))
        self._nav_extra: list = []
        for pid, title, _cls in self.page_defs:
            hdr = groups.get(pid)
            if hdr and pid in basic:
                w.label(navwrap, hdr, "small", c.muted, "bold").pack(fill="x", padx=24, pady=(6, 2))
            b = ctk.CTkButton(navwrap, text=title, anchor="w", height=31, corner_radius=16, font=font("body", "bold"),
                              fg_color=c.sidebar, hover=False, text_color=c.muted,
                              command=lambda p=pid: self.show_page(p))
            b.pack(fill="x", padx=12, pady=0)
            b.bind("<Enter>", lambda e, p=pid: self._nav_hover(p, True), add="+")
            b.bind("<Leave>", lambda e, p=pid: self._nav_hover(p, False), add="+")
            self._nav[pid] = b
            self._nav_col[pid] = c.sidebar
            if pid not in basic:
                self._nav_extra.append(b)
        self._more_btn = ctk.CTkButton(navwrap, text="", anchor="w", height=31, corner_radius=16, font=font("body", "bold"),
                                       fg_color=c.sidebar, hover=False, text_color=c.accent2, command=self._toggle_more)
        self._apply_more(first=True)

        # --- stopka z aktualizacją
        foot = w.card(side, fg_color=theme.blend(c.sidebar, "#FFFFFF", 0.04))
        foot.pack(side="bottom", fill="x", padx=14, pady=16)
        self.upd_label = w.label(foot, "", "small", c.muted, wraplength=190)
        self.upd_label.pack(fill="x", padx=14, pady=(12, 4))
        slot = ctk.CTkFrame(foot, fg_color="transparent", height=1)   # height=1: pusta ramka nie może mieć domyślnych 200 px
        slot.pack(fill="x")
        self.upd_bar = w.progress(slot)
        self.upd_btn = w.button(slot, "Uruchom ponownie i zaktualizuj", self.restart_now, "success", height=34)
        w.label(foot, f"Wersja {VERSION}  •  © Diabeł", "small", c.muted).pack(fill="x", padx=14, pady=(2, 12))
        self._refresh_update_widgets()

        # --- część główna
        main = ctk.CTkFrame(self, fg_color="transparent")
        main.grid(row=0, column=1, sticky="nsew", padx=(28, 28), pady=(24, 20))
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(1, weight=1)
        head = ctk.CTkFrame(main, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 16))
        self.h_title = w.label(head, "", "title", c.text, "bold")
        self.h_title.pack(fill="x")
        self.h_sub = w.label(head, "", "body", c.muted)
        self.h_sub.pack(fill="x")
        self.container = ctk.CTkFrame(main, fg_color="transparent")
        self.container.grid(row=1, column=0, sticky="nsew")
        self.container.grid_columnconfigure(0, weight=1)
        self.container.grid_rowconfigure(0, weight=1)

    def _apply_more(self, first: bool = False) -> None:
        cur = self._current
        for b in self._nav_extra:
            b.pack_forget()
        self._more_btn.pack_forget()
        self._more_btn.configure(text="Mniej  ▴" if self._nav_more else "Więcej narzędzi  ▾")
        self._more_btn.pack(fill="x", padx=12, pady=(4, 0))
        if self._nav_more:
            for b in self._nav_extra:
                b.pack(fill="x", padx=12, pady=0)
        if cur and cur in self._nav and self._nav[cur] in self._nav_extra and not self._nav_more:
            self._nav_more = True
            self._apply_more()

    def _toggle_more(self) -> None:
        self._nav_more = not self._nav_more
        self.settings.set("nav_more", self._nav_more)
        self.settings.save()
        self._apply_more()

    def _nav_target(self, pid: str, hover: bool) -> str:
        if pid == self._current:
            return theme.blend(c.sidebar, c.accent, 0.30)
        return theme.blend(c.sidebar, "#FFFFFF", 0.07) if hover else c.sidebar

    def _nav_fade(self, pid: str, target: str, ms: int = 140) -> None:
        b = self._nav[pid]
        start = self._nav_col.get(pid, c.sidebar)

        def step(t):
            col = theme.blend(start, target, t)
            self._nav_col[pid] = col
            b.configure(fg_color=col)
        self._nav_anim.run(pid, b, ms, step)

    def _nav_hover(self, pid: str, inside: bool) -> None:
        self._nav_fade(pid, self._nav_target(pid, inside))

    def _move_indicator(self, pid: str) -> None:
        b = self._nav[pid]
        self.update_idletasks()
        return
        y = b.winfo_y() + (b.winfo_height() - 22) // 2
        if not self.nav_indicator.winfo_ismapped():
            self.nav_indicator.place(x=4, y=y)
            return
        y0 = self.nav_indicator.winfo_y()
        anim.tween(self.nav_indicator, 240, lambda t: self.nav_indicator.place_configure(y=round(y0 + (y - y0) * t)))

    def show_page(self, pid: str) -> None:
        first = pid not in self._pages
        if first:
            cls = next(cl for p, _t, cl in self.page_defs if p == pid)
            page = cls(self.container, self)
            page.place(x=0, y=0, relwidth=1, relheight=1)
            self._pages[pid] = page
        page = self._pages[pid]
        page.tkraise()
        prev, self._current = self._current, pid
        if pid in self._nav and self._nav[pid] in self._nav_extra and not self._nav_more:
            self._nav_more = True
            self._apply_more()
        self.h_title.configure(text=page.title)
        self.h_sub.configure(text=page.subtitle)
        for p in self._nav:
            self._nav_fade(p, self._nav_target(p, False), 160)
            self._nav[p].configure(text_color=c.text if p == pid else c.muted)
        self._move_indicator(pid)
        if prev is not None and prev != pid:
            anim.slide_in(page)
        page.on_show()

    def _prebuild_pages(self) -> None:
        """Buduje pozostałe strony po cichu, po jednej na raz, gdy użytkownik nic nie robi - dzięki temu pierwsze wejście na
        stronę jest natychmiastowe (budowa Gier trwała ponad 2 s). Strona ląduje pod spodem i nie miga."""
        if getattr(self, "_quitting", False):
            return
        order = ["games", "speed", "benchmark", "clips", "overclock", "controllers", "cleaner", "system", "fan", "automation", "settings", "backups", "cloud",
                 "disk", "diagnostics", "antivirus", "drivers", "downloads", "assistant"]
        todo = [p for p in order if p not in self._pages and p not in getattr(self, '_pb_failed', set()) and any(d[0] == p for d in self.page_defs)]
        if not todo:
            return
        try:
            x, y = self.winfo_pointerxy()
            moved = (x, y) != getattr(self, "_pb_ptr", (x, y))
            self._pb_ptr = (x, y)
        except Exception:
            moved = False
        if moved and getattr(self, "_pb_wait", 0) < 3:         # człowiek właśnie rusza myszką - chwilę poczekaj
            self._pb_wait = getattr(self, "_pb_wait", 0) + 1
            self.after(700, self._prebuild_pages)
            return
        self._pb_wait = 0
        pid = todo[0]
        try:
            cls = next(cl for p, _t, cl in self.page_defs if p == pid)
            page = cls(self.container, self)
            page.place(x=0, y=0, relwidth=1, relheight=1)
            page.lower()
            self._pages[pid] = page
        except Exception:
            log.warning("Wstępne budowanie strony %s nie powiodło się", pid, exc_info=True)
            self._pb_failed = getattr(self, '_pb_failed', set()) | {pid}
        self.after(350, self._prebuild_pages)

    def current_page_id(self) -> Optional[str]:
        return self._current

    def page(self, pid: str) -> Optional[Page]:
        return self._pages.get(pid)

    # ------------------------------------------------------------------ zadania startowe
    def _startup_tasks(self) -> None:
        def _legacy_cleanup():
            try:
                from .. import migrate
                self.bg.run(migrate.cleanup_legacy)
            except Exception:
                log.debug("cleanup_legacy", exc_info=True)
        self.after(45000, _legacy_cleanup)                     # dopiero gdy nowa aplikacja działa stabilnie
        self.bg.run(lambda: self.updater.cleanup_old(2))
        if self.settings.get("oc_auto_on_start", False):
            def _oc_auto():
                from .. import overclock as oc
                bk = dict(self.settings.get("oc_cpu_backup", {}) or {})
                res = oc.auto_apply(bk)
                if bk:
                    self.settings.set("oc_cpu_backup", bk)
                    self.settings.save()
                return res
            self.after(8000, lambda: self.bg.run(_oc_auto, lambda r: None if r[0] else self.toast.show(r[1], "warn", 6000)))

        def integ_done(res):
            self.integrity_result = res
            if res and not res.get("ok"):
                log.warning("Integralność: %s", res.get("reason"))
                self.toast.show("Pliki aplikacji różnią się od oryginału (" + res.get("reason", "") + "). "
                                "Zainstaluj aplikację ponownie z Setup (Napraw / aktualizuj).", "warn", 9000)
        from .. import integrity
        self.integrity_result = None
        self.bg.run(integrity.check_running_app, integ_done)
        if getattr(sys, "frozen", False) or os.environ.get("ADERIS_HOME"):
            def heal():
                from .. import selfheal
                r = selfheal.ensure(last_shortcut_version=str(self.settings.get("shortcuts_version", "")))
                self.settings.set("shortcuts_version", VERSION)
                return r
            self.bg.run(heal)
            self.after(10 * 60 * 1000, self._periodic_heal)
        self.reapply_roblox(silent_if_none=True)
        self.after(5 * 60 * 1000, self._periodic_roblox)
        self.check_updates(manual=False)                    # aktualizacje zawsze działają same
        self.after(UPDATE_INTERVAL_MIN * 60 * 1000, self._periodic_update)
        self._restore_fan()
        if self.settings.get("pad"):
            self._start_pad_keeper()
        self.after(3000, self._hw_tick)
        self.after(20000, self._auto_tick)
        self.after(12000, self._clips_tick)
        self.after(90000, self._auto_backup_tick)

    def _auto_backup_tick(self) -> None:
        """Raz na tydzień robi pełną kopię zapasową sama (dysk / chmura / oba - wg ustawienia). Sprawdza co 6 godzin."""
        from .. import autobackup
        if autobackup.due(self.settings):
            def done(res):
                where = storage_label(res)
                self.toast.show(f"Zrobiłem automatyczną kopię zapasową ({where}).", "ok")
            from .. import storage

            def storage_label(res):
                return storage.where_label(res["disk"], res["cloud"])
            self.bg.run(lambda: autobackup.create(self.settings, self.games, "Automatyczna kopia"), done,
                        lambda e: log.info("Automatyczna kopia nie powiodła się: %s", e))
        from .. import disklimits
        lim = int(self.settings.get("disk_limit_mb", disklimits.DEFAULT_LIMIT_MB) or 0)
        self.bg.run(lambda: disklimits.enforce(lim), None, lambda e: log.info("Limit dysku: %s", e))
        self.after(6 * 3600 * 1000, self._auto_backup_tick)

    def cloud_sync(self, fn, ok_msg: Optional[str]) -> None:
        """Cicha synchronizacja z chmurą (tylko gdy zalogowano i włączono). Błąd nie przeszkadza w pracy - trafia do logu."""
        from .. import cloud
        if not cloud.is_linked() or not self.settings.get("cloud_sync", True):
            return
        self.bg.run(fn, (lambda _r: self.toast.show(ok_msg, "ok")) if ok_msg else None,
                    lambda e: log.info("Synchronizacja z chmurą nie powiodła się: %s", e))

    def _periodic_heal(self) -> None:
        """Aplikacja może działać w tle całymi dniami - co 10 min pilnujemy, żeby skróty i launcher nie zniknęły."""
        def heal():
            from .. import selfheal
            return selfheal.ensure(last_shortcut_version=VERSION)
        self.bg.run(heal)
        self.after(10 * 60 * 1000, self._periodic_heal)

    def _start_pad_keeper(self) -> None:
        from .. import gamepad
        cache = {"t": 0.0, "ids": []}

        def games():
            if time.time() - cache["t"] > 10:
                try:
                    cache["ids"] = [g["id"] for g in gamesmod.running_game_exes(self.games, running_processes())]
                except Exception:
                    cache["ids"] = []
                cache["t"] = time.time()
            return cache["ids"]
        self.pad_keeper = gamepad.Keeper(lambda: self.settings.get("pad"), games)
        self.pad_keeper.start()
        from .. import padbattery

        def alert(msg: str) -> None:
            self.notify(msg)
        self.pad_watch = padbattery.Watcher(lambda: self.settings.get("pad_alerts"), alert)
        self.pad_watch.start()

    def notify(self, msg: str, kind: str = "warn") -> bool:
        """Powiadomienie: zawsze toast w aplikacji (z wątku w tle bezpiecznie przez kolejkę UI) + dymek Windows z zasobnika,
        gdy ikona działa. Zwraca True, gdy poszło też do systemu."""
        self.bg.call(lambda: self.toast.show(msg, kind, 6000))
        tray = getattr(self, "tray", None)
        return bool(tray and tray.notify(msg, APP_NAME))

    def _periodic_update(self) -> None:
        if self.update_state in ("idle", "uptodate", "error"):
            self.check_updates(manual=False)
        self.after(UPDATE_INTERVAL_MIN * 60 * 1000, self._periodic_update)

    # ------------------------------------------------------------------ gry
    def reload_games(self) -> None:
        saved = self.settings.get("games") or {}
        out = []
        for g in self.games_catalog:
            g = dict(g)
            if saved.get(g["id"], {}).get("exe") and not g.get("kind", "").startswith("roblox"):
                g["exe"] = saved[g["id"]]["exe"]
            out.append(g)
        self.games = out

    # ------------------------------------------------------------------ czujniki i wentylator
    def _restore_fan(self) -> None:
        cfg = self.settings.get("fan") or {}
        if cfg.get("mode", "auto") == "auto":
            return
        if not winsys.is_admin():
            self.toast.show("Inteligentny wentylator wymaga administratora - wentylatory zostają w trybie automatycznym.", "warn", 6000)
            return
        self.bg.run(lambda: self.fan.configure(cfg.get("mode", "auto"), cfg.get("curve", "balanced"), int(cfg.get("manual", 60))))

    def _hw_tick(self) -> None:
        def work():
            nv = hw.nvml()
            s = nv.sample(0) if nv.available else None
            if s is not None:
                self.fan.tick(s.temp)
            return s

        def done(s):
            self.gpu_sample = s

        self.bg.run(work, done)
        self.after(3000, self._hw_tick)

    # ------------------------------------------------------------------ praca w tle
    def _setup_background(self) -> None:
        from .. import background
        self.tray = None
        self._quitting = False
        if os.name != "nt" or not getattr(sys, "frozen", False):
            return
        if self.settings.get("background", True):
            tray = background.Tray(APP_NAME, paths.resource_dir() / "assets" / "icon.ico",
                                   lambda: self.after(0, self.show_window), lambda: self.after(0, self.quit_app))
            if tray.ok:
                self.tray = tray
                tray.start()
                background.listen_for_show(lambda: self.after(0, self.show_window))
                if "--background" in sys.argv:
                    self.after(200, self.withdraw)          # start z Windows: od razu do zasobnika

    def show_window(self) -> None:
        self.deiconify()
        self.state("normal")
        self.lift()
        self.focus_force()

    def quit_app(self) -> None:
        self._quitting = True
        try:
            self.fan.release()           # zawsze oddaj wentylatory karcie
        except Exception:
            log.exception("release fan")
        try:
            if getattr(self, "pad_keeper", None):
                self.pad_keeper.stop()
            if getattr(self, "pad_watch", None):
                self.pad_watch.stop()
            if self.tray:
                self.tray.stop()
        except Exception:
            pass
        self.destroy()

    def on_close(self) -> None:
        if self.tray and self.settings.get("background", True):
            self.withdraw()              # automatyka, pilnowanie pada i doping gier działają dalej
            if not self.settings.get("tray_hint_shown"):
                self.settings.set("tray_hint_shown", True)
                self.tray.notify("Aderis Boost działa w tle. Kliknij ikonę przy zegarze, aby otworzyć okno.", "Aderis Boost")
            return
        self.quit_app()

    # ------------------------------------------------------------------ automatyzacja
    def _auto_tick(self) -> None:
        self.after(30_000, self._auto_tick)
        if self._auto_busy:
            return
        cfg = automation.merged(self.settings.get("auto"))
        mem = winsys.memory_status()
        used = (mem[0] - mem[1]) / mem[0] * 100 if mem else None
        last = dict(self.settings.get("auto_last") or {})

        def work():
            running = running_processes() if cfg["game_boost"]["enabled"] else set()
            live = [g["id"] for g in gamesmod.running_game_exes(self.games, running)]
            return running, live

        def done(res):
            running, live = res
            had = bool(self._boosted)
            self._boosted &= set(live)                       # gra zakończona - następny start dopingujemy znowu
            if had and not self._boosted:
                from .. import appopt
                self.bg.run(appopt.restore_background)       # koniec gry - programy w tle wracają do normalnego priorytetu
            due = automation.plan(cfg, time.time(), last, used, live, self._boosted)
            if "game_boost" in due:
                self._boosted |= set(live)
            for name in due:
                self.run_auto_task(name, running=running)

        if cfg["game_boost"]["enabled"]:
            self.bg.run(work, done)
        else:
            due = automation.plan(cfg, time.time(), last, used, [], set())
            for name in due:
                self.run_auto_task(name)

    def _clips_tick(self) -> None:
        """Automatyczna powtórka po wykryciu gry (jeśli włączona w Klipach)."""
        try:
            if (self.settings.get("clips") or {}).get("auto_game"):
                from .pages import clips_page
                self.bg.run(lambda: clips_page.auto_game_tick(self), None, lambda e: None)
        except Exception:
            pass
        self.after(12000, self._clips_tick)

    def ram_dialog(self, ask: str = "", ok: str = "Zwolnij") -> None:
        """Zwalnianie RAM w jednym oknie: (pytanie) → animacja kości pamięci → wynik i „Gotowe”."""
        from .taskdialog import TaskDialog
        from .. import benchmark
        from ..cleaner import fmt_bytes
        dlg = TaskDialog(self, "Zwolnij pamięć RAM", "ram", ask=ask, ok=ok, on_start=lambda: start())

        def frac(m):
            return 1 - m[1] / m[0] if m else 0.5

        mem = winsys.memory_status()
        if mem:
            dlg.h_sub.configure(text=f"{(mem[0] - mem[1]) / 2**30:.1f} GB zajęte z {mem[0] / 2**30:.1f} GB")
            dlg.memory(frac(mem), [{"slot": "RAM", "gb": round(mem[0] / 2**30), "now": 0}])

        def start():
            dlg.progress(0.02, "Przygotowuję…")
            self.bg.run(benchmark.ram_modules, lambda mods: dlg.winfo_exists() and mods and dlg.memory(frac(mem), mods), lambda e: None)

            def step(name, i, n):
                self.bg.call(lambda: dlg.winfo_exists() and dlg.progress(min(0.95, i / max(1, n) * 3), f"Optymalizuję {name}"))

            def work():
                return winsys.trim_ram(progress=step), winsys.memory_status()

            def done(res):
                r, after = res
                self.activity.add("ram", r.get("ok", False), "Zwolnienie pamięci RAM")
                if not dlg.winfo_exists():
                    return
                if not r.get("ok"):
                    dlg.finish(r.get("msg", "Nie udało się."))
                    return
                if after:
                    dlg.memory(frac(after))
                    dlg.h_sub.configure(text=f"{(after[0] - after[1]) / 2**30:.1f} GB zajęte z {after[0] / 2**30:.1f} GB")
                dlg.delta(f"-{fmt_bytes(r.get('freed', 0))}")
                dlg.finish(f"Gotowe - zoptymalizowano {r.get('processes', 0)} procesów.")

            def fail(e):
                if dlg.winfo_exists():
                    dlg.finish(f"Błąd: {e}")
            self.bg.run(work, done, fail)
        if not ask:
            start()

    def clean_dialog(self, entries: list, ask: str, ok: str = "Wyczyść", with_ram: bool = False, after: Optional[Callable] = None,
                     title: str = "Czyszczenie", before: Optional[Callable] = None) -> None:
        """Czyszczenie cache w jednym oknie: pytanie → pierścień dysku z dziennikiem → wynik i „Gotowe”."""
        import os
        import shutil
        from .taskdialog import TaskDialog
        from ..cleaner import fmt_bytes
        dlg = TaskDialog(self, title, "disk", ask=ask, ok=ok, on_start=lambda: start())
        try:
            du = shutil.disk_usage("C:\\" if os.name == "nt" else "/")
            dlg.disk(du.used / du.total, "C:")
            dlg.h_sub.configure(text=f"{du.used / 2**30:.1f} GB zajęte z {du.total / 2**30:.1f} GB")
        except OSError:
            dlg.disk(0.5, "C:")
        state = {"freed": 0}

        def start():
            if before:
                before()
            dlg.progress(0.02, "Skanuję…")

            def step(i, n, r):
                def ui():
                    if not dlg.winfo_exists():
                        return
                    state["freed"] += r.size
                    dlg.progress(i / n * (0.9 if with_ram else 0.98), r.name)
                    dlg.delta(f"-{fmt_bytes(state['freed'])}")
                    dlg.log(("Pominięto (uruchomione): " if r.error else "Wyczyszczono: ") + r.name + ("" if r.error else f" - {fmt_bytes(r.size)}"))
                self.bg.call(ui)

            def work():
                res = cleaner.clean(entries, progress=step)
                ram = winsys.trim_ram() if with_ram else None
                return res, ram

            def done(out):
                res, ram = out
                freed = sum(r.size for r in res)
                skipped = sum(r.skipped for r in res)
                blocked = [r.name.split(" – ")[0] for r in res if r.error]
                self.activity.add("clean", True, f"Wyczyszczono {fmt_bytes(freed)}")
                if dlg.winfo_exists():
                    dlg.delta(f"-{fmt_bytes(freed)}")
                    dlg.chip_text(f"-{fmt_bytes(freed)}")
                    if ram and ram.get("ok"):
                        dlg.log(f"Pamięć RAM: zwolniono {fmt_bytes(ram.get('freed', 0))}.")
                    dlg.log(f"Razem z dysku: {fmt_bytes(freed)}" + (f", pominięto {skipped} plików w użyciu" if skipped else "") + "."
                            + (f" Uruchomione (pominięte): {', '.join(dict.fromkeys(blocked))}." if blocked else ""))
                    dlg.finish("Gotowe.")
                if after:
                    after()

            def fail(e):
                if dlg.winfo_exists():
                    dlg.finish(f"Błąd: {e}")
                if after:
                    after()
            self.bg.run(work, done, fail)

    def run_auto_task(self, name: str, manual: bool = False, running: Optional[set] = None) -> None:
        if manual and name == "ram":
            self.ram_dialog()
            return
        def work():
            run = running if running is not None else running_processes()
            return automation.run_task(name, self.settings, self.catalog, self.games, run)

        def done(res):
            ok, text = res
            self.activity.add(name, ok, text)
            last = dict(self.settings.get("auto_last") or {})
            last[name] = time.time()
            self.settings.set("auto_last", last)
            if manual:
                self.toast.show(f"{automation.TASK_LABELS.get(name, name)}: {text}", "ok" if ok else "warn")

        self.bg.run(work, done, lambda e: self.activity.add(name, False, str(e)))

    # ------------------------------------------------------------------ naprawy z analizy
    def run_fix(self, fix: dict, after: Optional[Callable] = None) -> None:
        t = fix.get("type")
        if t == "page":
            self.show_page(fix["id"])
            return
        if t == "game":
            self.show_page("games")
            pg = self.page("games")
            if pg:
                pg.select(fix["id"])
            return

        def work():
            if t == "tweak":
                tw = next(x for x in winsys.TWEAKS if x.id == fix["id"])
                return winsys.apply_tweak(tw, self.settings)
            if t == "ram":
                r = winsys.trim_ram()
                return r.get("ok", False), ("Zwolniono pamięć." if r.get("ok") else r.get("msg", "Błąd"))
            if t == "dns":
                return winsys.flush_dns()
            if t == "refresh":
                return display.set_refresh(int(fix["hz"]))
            if t == "defender_update":
                from .. import defender
                return defender.update_signatures()
            return False, "Nieznana naprawa."

        def done(res):
            ok, msg = res
            self.toast.show(msg, "ok" if ok else "warn", 5000)
            if after:
                after()

        self.bg.run(work, done, lambda e: self.toast.show(f"Błąd: {e}", "err"))

    def _periodic_roblox(self) -> None:
        self.reapply_roblox(silent_if_none=True)
        self.after(5 * 60 * 1000, self._periodic_roblox)

    def reapply_roblox(self, silent_if_none: bool = False) -> None:
        if not self.settings.get("auto_reapply_roblox"):
            return
        prof = self.settings.get("roblox_profile")
        self.bg.run(lambda: roblox.reapply_if_needed(prof, self.presets),
                    lambda done: done and self.toast.show(
                        "Roblox się zaktualizował - przywrócono Twój profil ustawień: " + ", ".join(done), "info"))

    # ------------------------------------------------------------------ aktualizacje
    def on_update_change(self, cb: Callable[[], None]) -> None:
        self._update_listeners.append(cb)

    def _set_update(self, state: str, text: str = "", prog: float = 0.0) -> None:
        self.update_state, self.update_text, self.update_progress = state, text, prog
        self._refresh_update_widgets()
        if state == "ready" and getattr(self, "tray", None) and self.state() == "withdrawn":
            self.after(1500, lambda: self.restart_now(background=True))     # aplikacja w tle: zaktualizuj się po cichu
        for cb in list(self._update_listeners):
            try:
                cb()
            except Exception:
                pass

    def _refresh_update_widgets(self) -> None:
        st = self.update_state
        texts = {"idle": "Aktualizacje: automatyczne", "checking": "Sprawdzam aktualizacje…",
                 "uptodate": "Masz najnowszą wersję ✓", "downloading": self.update_text or "Pobieram aktualizację…",
                 "ready": self.update_text or "Aktualizacja gotowa", "error": self.update_text or "Błąd aktualizacji"}
        self.upd_label.configure(text=texts.get(st, ""),
                                 text_color=c.danger if st == "error" else (c.success if st in ("ready", "uptodate") else c.muted))
        if st == "downloading":
            self.upd_bar.pack(fill="x", padx=14, pady=(0, 10))
            self.upd_bar.set(self.update_progress)
        else:
            self.upd_bar.pack_forget()
        if st == "ready":
            self.upd_btn.pack(fill="x", padx=14, pady=(0, 10))
        else:
            self.upd_btn.pack_forget()

    def check_updates(self, manual: bool = False) -> None:
        if self.update_state in ("checking", "downloading"):
            return
        self._set_update("checking")

        def work():
            return self.updater.check()

        def done(info: Optional[UpdateInfo]):
            self.settings.set("last_update_check", int(time.time()))
            if info is None:
                self._set_update("uptodate")
                if manual:
                    self.toast.show(f"Masz najnowszą wersję (v{VERSION}).", "ok")
                return
            self.update_info = info
            self._download(info)

        def fail(e: Exception):
            msg = "Aktualizacje wyłączone: brak klucza podpisu." if "klucza" in str(e) else (
                "Odrzucono aktualizację (weryfikacja bezpieczeństwa)." if isinstance(e, SecurityError) else
                "Nie udało się sprawdzić aktualizacji (brak sieci?).")
            self._set_update("error", msg)
            if manual:
                self.toast.show(f"{msg}\n{e}", "err", 7000)

        self.bg.run(work, done, fail)

    def _download(self, info: UpdateInfo) -> None:
        self._set_update("downloading", f"Pobieram wersję {info.version}…", 0.0)

        def work():
            def prog(done, total):
                self.bg.call(self._set_update, "downloading", f"Pobieram wersję {info.version}…",
                             done / total if total else 0)
            return self.updater.stage(info, prog)

        def done(_path):
            from .. import downloadlog
            downloadlog.add("update", f"Aktualizacja {info.version}", "Pobrana, sprawdzona (podpis + SHA-256) i rozpakowana.", "Serwer", getattr(info, "size", 0))
            if getattr(sys, "frozen", False):
                self._set_update("ready", f"Wersja {info.version} gotowa do instalacji")
                self.toast.show(f"Pobrano wersję {info.version}. Uruchom ponownie aplikację, aby ją zainstalować.", "ok")
            else:
                self._set_update("uptodate", "Tryb deweloperski - paczka rozpakowana")

        def fail(e: Exception):
            from .. import downloadlog
            downloadlog.add("update", f"Aktualizacja {info.version} odrzucona", str(e)[:200], "Serwer", 0, ok=False)
            self._set_update("error", "Pobieranie aktualizacji nie powiodło się.")
            self.toast.show(f"Aktualizacja odrzucona: {e}", "err", 7000)

        self.bg.run(work, done, fail)

    def restart_now(self, background: bool = False) -> None:
        launcher = paths.install_root() / LAUNCHER_EXE
        target = launcher
        if not launcher.exists():
            vers = installed_versions()
            if not vers:
                self.toast.show("Nie znaleziono nowej wersji do uruchomienia.", "err")
                return
            from ..version import APP_EXE
            target = vers[-1][1] / APP_EXE
        flags = 0x00000008 | 0x00000200 if os.name == "nt" else 0   # DETACHED_PROCESS | NEW_PROCESS_GROUP
        if os.name == "nt" and winsys.is_admin() and not bool(self.settings.get("always_admin", True)):
            # nowa wersja ma wstać jako ZWYKŁY użytkownik, a nie odziedziczyć admina: start przez Eksploratora
            subprocess.Popen([system_exe("explorer"), str(target)], close_fds=True)
        else:
            extra = ["--elevated"] if (os.name == "nt" and winsys.is_admin()) else []   # już jesteśmy adminem - bez ponownego pytania UAC
            subprocess.Popen([str(target)] + extra + (["--background"] if background else []), close_fds=True, creationflags=flags)
        self.quit_app()
        sys.exit(0)
