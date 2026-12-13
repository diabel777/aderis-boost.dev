"""Klipy: powtórka ostatnich sekund, nagrywanie, biblioteka z edytorem (przycinanie, tempo, rozmiar, dźwięk, GIF) i ustawienia."""
from __future__ import annotations

import logging
import tkinter as tk
from pathlib import Path

import customtkinter as ctk

from ... import appaudio, clips as cl
from .. import overlay, theme, widgets as w
from ..app import Page
from ..theme import c

log = logging.getLogger(__name__)

_state = {"rec": cl.Recorder(), "hk": None, "app": None}       # wspólne dla całej aplikacji (przeżywa przeładowanie strony)

LENGTHS = {"30 s": 30, "60 s": 60, "2 min": 120, "3 min": 180, "5 min": 300}
QUALS = {"Oszczędna": "low", "Normalna": "normal", "Najlepsza": "high"}
RES = {"Jak ekran": 0, "1080p": 1080, "720p": 720, "480p": 480}
FPSES = {"30 FPS": 30, "60 FPS": 60}
CODECS = {"H.264 (zgodny wszędzie)": "h264", "HEVC (mniejsze pliki)": "hevc"}
LIMITS = {"Bez limitu": 0, "5 GB": 5, "10 GB": 10, "20 GB": 20, "50 GB": 50}
PRESETS = {"Płynna gra": {"fps": 60, "height": 1080, "quality": "normal"},
           "Mała waga": {"fps": 30, "height": 720, "quality": "low"},
           "Najlepsza jakość": {"fps": 60, "height": 0, "quality": "high"}}
SPEEDS = {"0,5x": 0.5, "1x": 1.0, "1,5x": 1.5, "2x": 2.0, "4x": 4.0}
EXPORT_RES = {"Jak oryginał": 0, "1080p": 1080, "720p": 720, "480p": 480}
VOLUMES = {"Bez zmian": 1.0, "50%": 0.5, "150%": 1.5, "Wyciszony": 0.0}
DEFAULT_HK = {"hk_save": "F9", "hk_rec": "F10", "hk_shot": "F8"}


def _fmt(t: float) -> str:
    t = max(0, int(t))
    return f"{t // 60}:{t % 60:02d}"


def _settings(app) -> dict:
    return dict(app.settings.get("clips") or {})


def _app_audio(s: dict) -> dict:
    apps = appaudio.default_apps()
    for exe, v in (s.get("app_audio") or {}).items():
        apps[exe.lower()] = {"on": bool(v.get("on", True)), "vol": int(v.get("vol", 100))}
    return apps


def _game_exes(app) -> list:
    out = []
    for g in getattr(app, "games", []) or []:
        out += [e.lower() for e in g.get("exes", [])]
    return out


def _cfg(app) -> dict:
    s = _settings(app)
    cl.set_folder(s.get("folder", ""))
    fps = s.get("fps", 30)
    rect = None
    mon = s.get("monitor", "")
    if mon:
        rect = next((m for m in cl.monitors() if m["name"] == mon), None)
    return {"seconds": s.get("seconds", 60), "quality": s.get("quality", "normal"), "height": s.get("height", 1080), "fps": fps,
            "audio": s.get("audio", ""), "replay": s.get("replay", False), "codec": s.get("codec", "h264"),
            "limit_gb": s.get("limit_gb", 0), "hk_save": s.get("hk_save", DEFAULT_HK["hk_save"]), "hk_rec": s.get("hk_rec", DEFAULT_HK["hk_rec"]),
            "hk_shot": s.get("hk_shot", DEFAULT_HK["hk_shot"]), "sound": s.get("sound", True), "overlay": s.get("overlay", True),
            "auto_game": s.get("auto_game", False), "fav": set(s.get("fav", [])),
            "app_audio_on": s.get("app_audio_on", True), "app_audio": _app_audio(s), "game_exes": _game_exes(app),
            "input_args": cl.capture_input(fps, "desktop", bool(s.get("cursor", False)), rect),
            "shot_args": cl.capture_input(1, "desktop", bool(s.get("cursor", False)), rect)}


def _toast(msg: str, kind: str = "ok") -> None:
    """Komunikat z wątku skrótu: toast w aplikacji + dźwięk i nakładka na ekranie (żeby mieć pewność, że klip się zapisał)."""
    app = _state["app"]
    if not app:
        return
    cfg = _cfg(app)

    def ui():
        app.toast.show(msg, kind, 4000)
        overlay.notify(app, msg, kind, cfg["sound"], cfg["overlay"])
    app.bg.call(ui)


def _refresh_page() -> None:
    app = _state["app"]
    pg = app._pages.get("clips") if app else None
    if pg:
        app.bg.call(pg.refresh)


def _after_save() -> None:
    try:
        cfg = _cfg(_state["app"])
        gone = cl.prune(cfg["limit_gb"], cfg["fav"])
        if gone:
            _toast(f"Limit miejsca: usunięto {len(gone)} najstarszych klipów.", "info")
    except Exception:
        log.debug("prune", exc_info=True)


def _hk_save() -> None:
    try:
        p = _state["rec"].save_replay()
        _toast(f"Zapisano klip: {p.name}")
        _after_save()
        _refresh_page()
    except Exception as e:  # noqa: BLE001
        _toast(str(e), "warn")


def _hk_record() -> None:
    rec, app = _state["rec"], _state["app"]
    try:
        if rec.running and rec.mode == "record":
            out = rec.stop()
            _toast("Nagranie zapisane" + (f": {out.name}" if out else ""))
            _after_save()
        elif not rec.running:
            rec.start("record", _cfg(app))
            _toast("Nagrywanie rozpoczęte", "info")
        else:
            _toast("Najpierw wyłącz powtórkę (nie da się obu naraz).", "warn")
        _refresh_page()
    except Exception as e:  # noqa: BLE001
        _toast(str(e), "err")


def _hk_shot() -> None:
    app = _state["app"]
    ff = cl.ffmpeg_exe()
    if not ff:
        _toast("Najpierw pobierz moduł wideo.", "warn")
        return
    try:
        p = cl.screenshot(ff, _cfg(app)["shot_args"])
        _toast(f"Zrzut zapisany: {p.name}")
    except Exception as e:  # noqa: BLE001
        _toast(str(e), "err")


def _ensure_hotkeys(restart: bool = False) -> None:
    if restart and _state["hk"] is not None:
        _state["hk"].stop()
        _state["hk"] = None
    if _state["hk"] is None:
        cfg = _cfg(_state["app"])
        _state["hk"] = cl.Hotkeys({cfg["hk_save"]: _hk_save, cfg["hk_rec"]: _hk_record, cfg["hk_shot"]: _hk_shot})
        _state["hk"].start()


def auto_game_tick(app) -> None:
    """Wołane co kilkanaście sekund przez aplikację (w wątku tła). Gdy uruchomisz grę z katalogu, sama włącza powtórkę (jak Medal),
    a po zamknięciu gry ją wyłącza. Nazwa gry trafia do nazwy klipów."""
    _state["app"] = app
    cfg = _cfg(app)
    if not cfg["auto_game"] or not cl.ffmpeg_exe():
        return
    from ... import games as gamesmod
    from ...cleaner import running_processes
    live = gamesmod.running_game_exes(app.games, running_processes())
    rec = _state["rec"]
    game = live[0].get("name", "") if live else ""
    if game and not rec.running:
        try:
            cl.current_game = game
            rec.start("replay", cfg)
            _state["auto_started"] = True
            _ensure_hotkeys()
            _toast(f"Powtórka włączona: {game} ({cfg['hk_save']} zapisuje klip)", "info")
            _refresh_page()
        except Exception as e:  # noqa: BLE001
            log.warning("auto-powtórka: %s", e)
    elif game and rec.running:
        cl.current_game = game
    elif not game and _state.get("auto_started") and rec.running and rec.mode == "replay":
        rec.stop()
        _state["auto_started"] = False
        cl.current_game = ""
        _refresh_page()


class Timeline(tk.Canvas):
    """Oś czasu: klik = przewiń, przeciąganie uchwytów = zaznaczenie fragmentu do wycięcia."""

    PAD = 12

    def __init__(self, master, on_seek, on_range, **kw):
        super().__init__(master, height=100, bg=c.card, highlightthickness=0, **kw)
        self._strip, self._strip_tk, self._strip_w = None, None, 0
        self.on_seek, self.on_range = on_seek, on_range
        self.dur, self.a, self.b, self.pos = 1.0, 0.0, 1.0, 0.0
        self._drag = None
        self.bind("<Button-1>", self._down)
        self.bind("<B1-Motion>", self._move)
        self.bind("<ButtonRelease-1>", self._up)
        self.bind("<Configure>", lambda _e: self.redraw())

    def set(self, dur: float, a: float, b: float, pos: float) -> None:
        self.dur, self.a, self.b, self.pos = max(0.1, dur), a, b, pos
        self.redraw()

    def _x(self, t: float) -> float:
        return self.PAD + (max(self.winfo_width(), 100) - 2 * self.PAD) * t / self.dur

    def _t(self, x: float) -> float:
        return max(0.0, min(self.dur, (x - self.PAD) / max(1, self.winfo_width() - 2 * self.PAD) * self.dur))

    def set_strip(self, img) -> None:
        """Pasek miniatur klipu (PIL.Image) rysowany pod zaznaczeniem."""
        self._strip, self._strip_tk, self._strip_w = img, None, 0
        self.redraw()

    def _strip_image(self, width: int, height: int):
        if self._strip is None:
            return None
        if self._strip_tk is None or self._strip_w != width:
            from PIL import Image, ImageTk
            self._strip_tk = ImageTk.PhotoImage(self._strip.resize((width, height), Image.BILINEAR))
            self._strip_w = width
        return self._strip_tk

    def redraw(self) -> None:
        self.delete("all")
        wd = max(self.winfo_width(), 100)
        x0, x1, y0, y1 = self.PAD, wd - self.PAD, 20, 68
        im = self._strip_image(max(10, x1 - x0), y1 - y0)
        if im:
            self.create_image(x0, y0, image=im, anchor="nw")
        else:
            self.create_rectangle(x0, y0, x1, y1, fill=theme.blend(c.card, "#FFFFFF", 0.12), outline="")
        xa, xb = self._x(self.a), self._x(self.b)
        self.create_rectangle(x0, y0, xa, y1, fill="#000000", outline="", stipple="gray50")      # poza zaznaczeniem - przygaszone
        self.create_rectangle(xb, y0, x1, y1, fill="#000000", outline="", stipple="gray50")
        self.create_rectangle(xa, y0 - 2, xb, y1 + 2, outline=c.accent, width=2)
        for t in (self.a, self.b):
            x = self._x(t)
            self.create_rectangle(x - 5, y0 - 6, x + 5, y1 + 6, fill=c.accent, outline="#FFFFFF")
        x = self._x(self.pos)
        self.create_line(x, 10, x, y1 + 8, fill="#FF4D6D", width=2)
        self.create_text(xa, y1 + 18, text=_fmt(self.a), fill=c.muted, font=("Segoe UI", 8))
        self.create_text(xb, y1 + 18, text=_fmt(self.b), fill=c.muted, font=("Segoe UI", 8))

    def _down(self, e) -> None:
        if abs(e.x - self._x(self.a)) < 9:
            self._drag = "a"
        elif abs(e.x - self._x(self.b)) < 9:
            self._drag = "b"
        else:
            self._drag = "seek"
            self.on_seek(self._t(e.x))

    def _move(self, e) -> None:
        t = self._t(e.x)
        if self._drag == "a":
            self.a = min(t, self.b - 0.3)
        elif self._drag == "b":
            self.b = max(t, self.a + 0.3)
        elif self._drag == "seek":
            self.pos = t
        self.redraw()

    def _up(self, e) -> None:
        if self._drag in ("a", "b"):
            self.on_range(self.a, self.b)
        elif self._drag == "seek":
            self.on_seek(self._t(e.x))
        self._drag = None


class ClipsPage(Page):
    title = "Klipy"
    subtitle = "Powtórka ostatnich sekund, nagrywanie, oglądanie i edytowanie klipów - bez wychodzenia z aplikacji."

    def __init__(self, master, app):
        super().__init__(master, app)
        _state["app"] = app
        self.rec: cl.Recorder = _state["rec"]
        self.player: cl.FramePlayer | None = None
        self.cur: Path | None = None
        self.dur = self.pos = self.mark_a = self.mark_b = 0.0
        self._latest = None
        self._img = None
        self._playing = False
        self._dragging = False
        cl.set_folder(_settings(app).get("folder", ""))
        self.setup = w.card(self)
        self.setup.pack(fill="x")
        self.tabs = ctk.CTkSegmentedButton(self, values=["Nagrywanie", "Biblioteka", "Ustawienia"], command=self._tab, height=40,
                                           font=theme.font("body", "bold"), selected_color=c.accent, selected_hover_color=c.accent_hover,
                                           unselected_color=c.card, unselected_hover_color=c.card_hover, text_color=c.text)
        self.tabs.pack(fill="x", pady=(0, 10))
        self.stack = ctk.CTkFrame(self, fg_color="transparent")
        self.stack.pack(fill="both", expand=True)
        self.frames = {}
        for name in ("Nagrywanie", "Biblioteka", "Ustawienia"):
            f = w.scroll_frame(self.stack)
            self.frames[name] = f
        self._build_setup()
        self._build_rec()
        self._build_lib()
        self._build_settings()
        self.tabs.set("Nagrywanie")
        self._tab("Nagrywanie")
        self.after(100, self._tick)

    def _tab(self, name: str) -> None:
        for f in self.frames.values():
            f.pack_forget()
        self.frames[name].pack(fill="both", expand=True)
        if name == "Biblioteka":
            self.refresh()

    # ------------------------------------------------------------------ moduł wideo
    def _build_setup(self) -> None:
        for ch in self.setup.winfo_children():
            ch.destroy()
        if cl.ffmpeg_exe():
            self.setup.pack_forget()
            return
        self.setup.pack(fill="x", before=self.tabs, pady=(0, 10))
        w.label(self.setup, "Jednorazowo: moduł wideo", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(18, 2))
        w.label(self.setup, "Do nagrywania i oglądania potrzebny jest ffmpeg (ok. 150 MB). Pobieram go z oficjalnych wydań na GitHubie i "
                "sprawdzam sumę kontrolną SHA-256 - jeśli się nie zgadza, plik jest odrzucany.", "small", c.muted, wraplength=720).pack(fill="x", padx=22)
        row = ctk.CTkFrame(self.setup, fg_color="transparent")
        row.pack(fill="x", padx=22, pady=(12, 16))
        self.dl_btn = w.button(row, "Pobierz moduł wideo", self._download, "primary", height=44, width=230)
        self.dl_btn.pack(side="left")
        self.dl_state = w.label(row, "", "body", c.muted)
        self.dl_state.pack(side="left", padx=12)
        self.dl_bar = w.progress(self.setup)
        self.dl_bar.set(0)
        self.dl_bar.pack(fill="x", padx=22, pady=(0, 16))

    def _download(self) -> None:
        self.dl_btn.configure(state="disabled")

        def prog(msg, frac):
            self.app.bg.call(lambda: (self.dl_state.configure(text=msg), self.dl_bar.set(frac)))

        def done(_):
            self.app.toast.show("Moduł wideo gotowy.", "ok")
            self._build_setup()
            self._build_settings()

        def fail(e):
            self.dl_btn.configure(state="normal")
            self.dl_state.configure(text="Nie udało się: " + str(e))
        self.app.bg.run(lambda: cl.install_ffmpeg(prog), done, fail)

    def _save_cfg(self, **kw) -> None:
        s = _settings(self.app)
        s.update(kw)
        self.app.settings.set("clips", s)
        self.app.settings.save()
        rec = _state.get("rec")
        if rec is not None and getattr(rec, "apps", None) is not None:          # zmiana głośności działa od razu, bez restartu powtórki
            rec.apps.apps = _app_audio(s)

    def _status_safe(self) -> None:
        try:
            self._status()
        except Exception:
            pass

    def _need_ffmpeg(self) -> bool:
        if cl.ffmpeg_exe():
            return True
        self.app.toast.show("Najpierw pobierz moduł wideo (u góry).", "warn")
        return False

    # ------------------------------------------------------------------ zakładka: nagrywanie
    def _build_rec(self) -> None:
        f = self.frames["Nagrywanie"]
        for ch in f.winfo_children():
            ch.destroy()
        cfg = _cfg(self.app)
        card = w.card(f)
        card.pack(fill="x")
        w.label(card, "Nagrywanie", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(18, 0))
        w.label(card, f"Włącz powtórkę, a skrót {cfg['hk_save']} zapisze klip z ostatnich sekund - także gdy grasz (jak „Zapisz ostatnie 30 s” w konsolach). "
                f"{cfg['hk_rec']} włącza i wyłącza zwykłe nagrywanie. Skrót zmienisz przyciskiem „Zmień skrót” obok. Działa jak zwykły program do nagrywania ekranu: "
                "nie dotyka gier ani sterowników.", "small", c.muted, wraplength=720).pack(fill="x", padx=22, pady=(0, 6))
        _, r = w.setting_row(card, "Powtórka na żywo", "Stale zapamiętuje ostatnie sekundy ekranu (lekko obciąża kartę graficzną).")
        self.sw = w.switch(r, "", self._toggle_replay)
        self.sw.pack()
        if self.rec.running and self.rec.mode == "replay":
            self.sw.select()
        _, r = w.setting_row(card, "Ile sekund wstecz")
        om = w.option_menu(r, list(LENGTHS), lambda v: self._save_cfg(seconds=LENGTHS[v]), width=150)
        om.set(next((k for k, v in LENGTHS.items() if v == cfg["seconds"]), "60 s"))
        om.pack()
        for attr, key, text, cmd in (("save_btn", "hk_save", f"Zapisz powtórkę ({cfg['hk_save']})", self._save_replay),
                                     ("rec_btn", "hk_rec", f"Nagrywaj ({cfg['hk_rec']})", self._toggle_record)):
            row = ctk.CTkFrame(card, fg_color="transparent")
            row.pack(fill="x", padx=22, pady=(8, 0))
            b = w.button(row, text, cmd, "primary" if key == "hk_save" else "ghost", height=48, width=300)
            b.pack(side="left")
            setattr(self, attr, b)
            w.button(row, "Zmień skrót", lambda k=key: self._capture(k), "ghost", height=48, width=130).pack(side="left", padx=10)
        self.status = w.label(card, "", "body", c.muted)
        self.status.pack(fill="x", padx=22, pady=(10, 0))
        w.label(card, "Szybkie profile:", "small", c.muted).pack(fill="x", padx=22, pady=(8, 0))
        pr = ctk.CTkFrame(card, fg_color="transparent")
        pr.pack(fill="x", padx=22, pady=(4, 18))
        for name, vals in PRESETS.items():
            w.button(pr, name, lambda v=vals, n=name: self._preset(n, v), "ghost", height=32, width=150).pack(side="left", padx=(0, 8))
        self._status()

    def _preset(self, name: str, vals: dict) -> None:
        self._save_cfg(**vals)
        self._build_settings()
        self.app.toast.show(f"Profil „{name}” ustawiony (działa od następnego startu nagrywania).", "ok")

    def _status(self) -> None:
        r = self.rec
        cfg = _cfg(self.app)
        if r.running:
            game = f" - {cl.current_game}" if cl.current_game else ""
            self.status.configure(text=("● Powtórka włączona" if r.mode == "replay" else "● Nagrywanie…") + game + f" ({r.enc})", text_color=c.success)
            self.rec_btn.configure(text=(f"Stop ({cfg['hk_rec']})" if r.mode == "record" else f"Nagrywaj ({cfg['hk_rec']})"))
        elif cfg["auto_game"]:
            self.status.configure(text="Czekam na grę… (powtórka włączy się sama po jej uruchomieniu)", text_color=c.muted)
            self.rec_btn.configure(text=f"Nagrywaj ({cfg['hk_rec']})")
        else:
            self.status.configure(text=r.error or "Wyłączone", text_color=c.muted)
            self.rec_btn.configure(text=f"Nagrywaj ({cfg['hk_rec']})")

    def _toggle_replay(self) -> None:
        if not self._need_ffmpeg():
            self.sw.deselect()
            return
        on = bool(self.sw.get())
        self._save_cfg(replay=on)

        def work():
            if on:
                if self.rec.running:
                    raise RuntimeError("Najpierw zatrzymaj nagrywanie.")
                self.rec.start("replay", _cfg(self.app))
            else:
                self.rec.stop()

        def done(_):
            if on:
                _ensure_hotkeys()
                if _state["hk"] and _state["hk"].failed:
                    self.app.toast.show("Skrót " + ", ".join(_state["hk"].failed) + " jest zajęty przez inny program - kliknij „Zmień skrót”.", "warn", 6000)
            self._status()

        def fail(e):
            self.sw.deselect()
            self.status.configure(text=str(e))
        self.app.bg.run(work, done, fail)

    def _save_replay(self) -> None:
        if not self.rec.running or self.rec.mode != "replay":
            self.app.toast.show("Włącz najpierw „Powtórka na żywo”.", "info")
            return

        def done(p):
            self.app.toast.show("Zapisano: " + p.name, "ok")
            _after_save()
            self.refresh()
        self.app.bg.run(self.rec.save_replay, done, lambda e: self.app.toast.show(str(e), "warn", 5000))

    def _toggle_record(self) -> None:
        if not self._need_ffmpeg():
            return
        if self.rec.running and self.rec.mode == "record":
            def stopped(_p):
                self._status()
                _after_save()
                self.refresh()
                self.app.toast.show("Nagranie zapisane.", "ok")
            self.app.bg.run(self.rec.stop, stopped)
            return
        if self.rec.running:
            self.app.toast.show("Najpierw wyłącz powtórkę.", "warn")
            return

        def done(_):
            _ensure_hotkeys()
            self._status()
        self.app.bg.run(lambda: self.rec.start("record", _cfg(self.app)), done, lambda e: self.status.configure(text=str(e)))

    # ------------------------------------------------------------------ zakładka: ustawienia
    def _build_settings(self) -> None:
        f = self.frames["Ustawienia"]
        for ch in f.winfo_children():
            ch.destroy()
        cfg = _cfg(self.app)
        s = _settings(self.app)

        def menu(card, title, desc, table, key, width=170, current=None):
            _, r = w.setting_row(card, title, desc)
            om = w.option_menu(r, list(table), lambda v, key=key, table=table: self._save_cfg(**{key: table[v]}), width=width)
            cur = current if current is not None else cfg.get(key)
            om.set(next((k for k, v in table.items() if v == cur), list(table)[0]))
            om.pack()
            return om

        k = w.card(f)
        k.pack(fill="x")
        w.label(k, "Skróty klawiszowe", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(18, 0))
        w.label(k, "Kliknij przycisk i naciśnij nowy skrót (np. F8, Ctrl+F9). Działa globalnie - także w grze.", "small", c.muted).pack(fill="x", padx=22)
        for key, title in (("hk_save", "Zapisz powtórkę (klip z ostatnich sekund)"), ("hk_rec", "Start / stop nagrywania"), ("hk_shot", "Zrzut ekranu")):
            _, r = w.setting_row(k, title)
            w.button(r, cfg[key], lambda key=key: self._capture(key), "ghost", height=34, width=150).pack()
        w.label(k, "", "small", c.muted).pack(pady=(0, 6))

        au = w.card(f)
        au.pack(fill="x", pady=(14, 0))
        w.label(au, "Automatyka i pewność zapisu", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(18, 4))

        def toggle(key, title, desc, default):
            _, r = w.setting_row(au, title, desc)
            sw = w.switch(r, "", lambda: (self._save_cfg(**{key: bool(sw.get())}), self._status_safe()))
            sw.pack()
            if s.get(key, default):
                sw.select()
        toggle("auto_game", "Włączaj powtórkę sama, gdy uruchomię grę", "Jak w Medalu: „Czekam na grę”, po starcie gry nagrywa, po jej zamknięciu przestaje.", False)
        toggle("sound", "Dźwięk po zapisaniu klipu", "Krótki sygnał - masz pewność, że F9 zadziałało.", True)
        toggle("overlay", "Komunikat na ekranie po zapisaniu", "Mała nakładka u góry ekranu (w prawdziwym pełnym ekranie gry Windows jej nie pokaże - wtedy działa sam dźwięk).", True)
        w.label(au, "", "small", c.muted).pack(pady=(0, 6))

        self._build_app_audio(f, cfg, s)

        q = w.card(f)
        q.pack(fill="x", pady=(14, 0))
        w.label(q, "Jakość i wygląd klipu", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(18, 4))
        menu(q, "Jakość", "", QUALS, "quality")
        menu(q, "Rozdzielczość klipu", "Mniejsza = mniejszy plik i lżejsze nagrywanie.", RES, "height")
        menu(q, "Płynność", "60 FPS wygląda lepiej, ale pliki są większe.", FPSES, "fps")
        menu(q, "Kodek", "HEVC robi mniejsze pliki, ale nie każdy odtwarzacz je pokaże.", CODECS, "codec", 230)
        mons = cl.monitors()
        if len(mons) > 1:
            _, r = w.setting_row(q, "Który ekran", "Domyślnie wszystkie ekrany razem.")
            names = ["Wszystkie ekrany"] + [m["name"] for m in mons]
            om = w.option_menu(r, names, lambda v: self._save_cfg(monitor="" if v == names[0] else v), width=230)
            om.set(s.get("monitor") if s.get("monitor") in names else names[0])
            om.pack()
        _, r = w.setting_row(q, "Pokaż kursor myszy", "Kursor będzie widoczny w klipie.")
        sw = w.switch(r, "", lambda: self._save_cfg(cursor=bool(sw.get())))
        sw.pack()
        if s.get("cursor"):
            sw.select()
        ff = cl.ffmpeg_exe()
        devs = cl.list_audio_devices(ff) if ff else []
        if devs:
            _, r = w.setting_row(q, "Dźwięk", "Opcjonalnie: mikrofon albo „Stereo Mix” (dźwięk z gry).")
            om = w.option_menu(r, ["Bez dźwięku"] + devs, lambda v: self._save_cfg(audio="" if v == "Bez dźwięku" else v), width=240)
            om.set(cfg["audio"] if cfg["audio"] in devs else "Bez dźwięku")
            om.pack()
        w.label(q, "", "small", c.muted).pack(pady=(0, 6))

        m = w.card(f)
        m.pack(fill="x", pady=(14, 20))
        w.label(m, "Miejsce na klipy", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(18, 4))
        _, r = w.setting_row(m, "Folder klipów", str(cl.clips_dir()), wrap=460)
        bt = ctk.CTkFrame(r, fg_color="transparent")
        bt.pack()
        w.button(bt, "Zmień", self._pick_folder, "ghost", height=32, width=80).pack(side="left")
        w.button(bt, "Otwórz", lambda: (cl.clips_dir().mkdir(parents=True, exist_ok=True), w.open_path(cl.clips_dir())), "ghost", height=32, width=80).pack(side="left", padx=6)
        menu(m, "Limit miejsca", "Gdy klipy zajmą więcej, najstarsze są usuwane po zapisaniu nowego.", LIMITS, "limit_gb", 150, current=cfg["limit_gb"])
        w.label(m, "", "small", c.muted).pack(pady=(0, 6))

    def _build_app_audio(self, f, cfg: dict, s: dict) -> None:
        card = w.card(f)
        card.pack(fill="x", pady=(14, 0))
        w.label(card, "Głośność aplikacji w klipach", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(18, 0))
        w.label(card, "Każdy program nagrywa się osobno, więc możesz np. ściszyć Discorda, a zostawić głośną grę. Zmiany działają TYLKO w klipie "
                      "- w twoich słuchawkach nic się nie zmienia. Gry z katalogu są nagrywane automatycznie.", "small", c.muted,
                wraplength=760).pack(fill="x", padx=22, pady=(0, 4))
        if not appaudio.supported():
            w.label(card, "Ta funkcja potrzebuje Windows 10 (wersja 2004 lub nowsza) albo Windows 11.", "small", c.warning).pack(fill="x", padx=22, pady=(0, 14))
            return
        _, r = w.setting_row(card, "Nagrywaj dźwięk aplikacji", "Wyłącz, jeśli klipy mają być bez dźwięku.")
        main = w.switch(r, "", lambda: (self._save_cfg(app_audio_on=bool(main.get())), self._status_safe()))
        main.pack()
        if cfg["app_audio_on"]:
            main.select()
        apps = dict(cfg["app_audio"])
        live = appaudio.running_exes()
        self._aa_vars: dict = {}

        def save_app(exe: str) -> None:
            st = self._aa_vars[exe]
            cur = _settings(self.app).get("app_audio") or {}
            cur[exe] = {"on": bool(st["on"].get()), "vol": int(st["vol"].get())}
            self._save_cfg(app_audio=cur)

        def row(exe: str, spec: dict) -> None:
            fr = ctk.CTkFrame(card, fg_color=theme.blend(c.card, "#FFFFFF", 0.05), corner_radius=14)
            fr.pack(fill="x", padx=22, pady=3)
            fr.grid_columnconfigure(2, weight=1)
            running = exe in live
            dot = ctk.CTkLabel(fr, text="●", width=18, font=theme.font("small"), text_color=c.success if running else theme.blend(c.card, "#FFFFFF", 0.25))
            dot.grid(row=0, column=0, padx=(14, 4), pady=10)
            w.label(fr, appaudio.friendly(exe), "body", c.text if running else c.muted, "bold", width=150).grid(row=0, column=1, sticky="w")
            on = tk.BooleanVar(value=bool(spec["on"]))
            vol = tk.IntVar(value=int(spec["vol"]))
            self._aa_vars[exe] = {"on": on, "vol": vol}
            val = w.label(fr, f"{vol.get()}%", "body", c.accent2, "bold", width=54)
            sl = ctk.CTkSlider(fr, from_=0, to=200, number_of_steps=40, variable=vol, progress_color=c.accent, button_color="#FFFFFF",
                               button_hover_color="#F2F2F7", fg_color=theme.blend(c.card, "#FFFFFF", 0.18))
            sl.configure(command=lambda v, val=val, exe=exe: (val.configure(text=f"{int(float(v))}%"), save_app(exe)))
            sl.grid(row=0, column=2, sticky="ew", padx=14)
            val.grid(row=0, column=3, padx=(0, 10))
            w.switch(fr, "", lambda exe=exe: save_app(exe), variable=on).grid(row=0, column=4, padx=(0, 14))
        for exe, spec in apps.items():
            row(exe, spec)
        trow = ctk.CTkFrame(card, fg_color="transparent")
        trow.pack(fill="x", padx=22, pady=(10, 0))
        self.aa_btn = w.button(trow, "Sprawdź dźwięk (7 s)", self._test_audio, "ghost", height=36, width=190)
        self.aa_btn.pack(side="left")
        w.label(trow, "Puść coś w Discordzie / grze / przeglądarce i kliknij - zobaczysz, co się nagrywa.", "small", c.muted).pack(side="left", padx=12)
        self.aa_result = w.label(card, "", "small", c.muted, wraplength=760)
        self.aa_result.pack(fill="x", padx=22, pady=(6, 0))
        w.label(card, "● = program działa teraz. 100% = bez zmian, 0% = wyciszony, 200% = dwa razy głośniej.", "small", c.muted).pack(fill="x", padx=22, pady=(6, 2))
        extra = sorted(n for n in live if n not in apps and n not in ("system.exe",) and not n.startswith(("svchost", "runtime", "conhost", "dwm", "csrss", "services", "lsass", "wininit", "winlogon", "explorer", "searchhost", "startmenu", "textinput", "ctfmon", "sihost", "fontdrv", "taskhost", "aderis")))
        if extra:
            _, r = w.setting_row(card, "Dodaj inny program", "Np. grę, której nie ma na liście. Wybierz uruchomiony program.")
            om = w.option_menu(r, ["Wybierz…"] + extra[:80], width=210)
            om.set("Wybierz…")

            def add(v):
                if v == "Wybierz…":
                    return
                cur = _settings(self.app).get("app_audio") or {}
                cur[v] = {"on": True, "vol": 100}
                self._save_cfg(app_audio=cur)
                self._build_settings()
            om.configure(command=add)
            om.pack()
        w.label(card, "", "small", c.muted).pack(pady=(0, 6))

    def _test_audio(self) -> None:
        import tempfile
        import time as _t
        cfg = _cfg(self.app)
        self.aa_btn.configure(state="disabled", text="Nasłuchuję…")
        self.aa_result.configure(text="Nagrywam 7 sekund - puść teraz dźwięk w programach z listy.", text_color=theme.c.muted)

        def work():
            base = Path(tempfile.mkdtemp(prefix="aderis-aatest-"))
            mgr = appaudio.AppAudio()
            mgr.start(base, cfg["app_audio"], cfg["game_exes"])
            _t.sleep(7.5)
            res = mgr.status_all()
            targets = list(mgr._targets())
            mgr.stop()
            _t.sleep(0.3)
            return res, targets, appaudio.running_exes()

        def done(r):
            st, targets, live = r
            lines, good = [], False
            for exe in targets:
                if exe not in live:
                    continue
                msg = st.get(exe, "")
                if msg.startswith("ok"):
                    peak = 0
                    if "szczyt=" in msg:
                        try:
                            peak = int(msg.split("szczyt=")[1].split()[0])
                        except ValueError:
                            pass
                    snd = f"słychać dźwięk (poziom {peak})" if peak > 20 else "działa, ale cisza (nic nie grało)"
                    good = good or peak > 20
                    lines.append(f"✓ {appaudio.friendly(exe)}: {snd}")
                elif msg:
                    lines.append(f"✗ {appaudio.friendly(exe)}: {msg}")
                else:
                    lines.append(f"? {appaudio.friendly(exe)}: brak odpowiedzi pomocnika")
            if appaudio.SYSTEM in st:
                lines.append(f"Plan awaryjny (cały dźwięk systemu): {st[appaudio.SYSTEM]}")
            if not lines:
                lines = ["Żaden włączony program nie jest teraz uruchomiony - uruchom np. Discord lub grę i spróbuj jeszcze raz."]
            self.aa_btn.configure(state="normal", text="Sprawdź dźwięk (7 s)")
            self.aa_result.configure(text="\n".join(lines), text_color=c.success if good else c.warning)

        def fail(e):
            self.aa_btn.configure(state="normal", text="Sprawdź dźwięk (7 s)")
            self.aa_result.configure(text=f"Test nie wyszedł: {e}", text_color=c.danger)
        self.app.bg.run(work, done, fail)

    def _pick_folder(self) -> None:
        from tkinter import filedialog
        d = filedialog.askdirectory(title="Gdzie zapisywać klipy?")
        if d:
            self._save_cfg(folder=d)
            cl.set_folder(d)
            self._build_settings()
            self.app.toast.show("Folder klipów zmieniony.", "ok")

    def _capture(self, which: str) -> None:
        top = ctk.CTkToplevel(self)
        top.title("Nowy skrót")
        w.place_over(top, self.winfo_toplevel(), 360, 150)
        top.transient(self.winfo_toplevel())
        w.label(top, "Naciśnij nowy skrót…", "heading", c.text, "bold").pack(pady=(26, 4))
        msg = w.label(top, "Esc - anuluj. Użyj F1-F12, litery lub cyfry (opcjonalnie z Ctrl / Shift / Alt).", "small", c.muted, wraplength=320)
        msg.pack()
        top.after(150, lambda: (top.grab_set(), top.focus_force()))

        def on_key(e):
            ks = e.keysym
            if ks == "Escape":
                top.destroy()
                return
            if ks in ("Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R", "Meta_L", "Meta_R", "Super_L", "Super_R"):
                return
            mods = (0x2 if e.state & 0x4 else 0) | (0x4 if e.state & 0x1 else 0) | (0x1 if e.state & (0x20000 | 0x8) else 0)
            key = ks.upper()
            parsed = cl.parse_hotkey(key)
            if not parsed:
                msg.configure(text="Tego klawisza nie można użyć. Spróbuj F1-F12, literę lub cyfrę.", text_color=c.warning)
                return
            text = cl.format_hotkey(mods, key)
            others = [k for k in ("hk_save", "hk_rec", "hk_shot") if k != which]
            if any(_cfg(self.app)[k].upper() == text.upper() for k in others):
                msg.configure(text="Ten skrót jest już użyty do innej akcji.", text_color=c.warning)
                return
            self._save_cfg(**{which: text})
            top.destroy()
            if _state["hk"] is not None:
                _ensure_hotkeys(restart=True)
            self._build_settings()
            self._build_rec()
            self.app.toast.show(f"Skrót ustawiony: {text}", "ok")
        top.bind("<Key>", on_key)

    # ------------------------------------------------------------------ zakładka: biblioteka + edytor
    def _build_lib(self) -> None:
        f = self.frames["Biblioteka"]
        self.viewer = w.card(f)
        self.lib = w.card(f)
        self.lib.pack(fill="x", pady=(0, 20))
        v = self.viewer
        self.vtitle = w.label(v, "", "heading", c.text, "bold")
        self.vtitle.pack(fill="x", padx=22, pady=(16, 6))
        self.screen = tk.Label(v, bg="#000000", bd=0)
        self.screen.pack(padx=22)
        pl = ctk.CTkFrame(v, fg_color="transparent")
        pl.pack(fill="x", padx=22, pady=(8, 0))
        self.play_btn = w.button(pl, "Odtwórz", self._toggle_play, "primary", height=34, width=100)
        self.play_btn.pack(side="left")
        w.button(pl, "−5 s", lambda: self._jump(-5), "ghost", height=34, width=60).pack(side="left", padx=(8, 0))
        w.button(pl, "+5 s", lambda: self._jump(5), "ghost", height=34, width=60).pack(side="left", padx=(6, 0))
        self.tlabel = w.label(pl, "0:00 / 0:00", "small", c.muted)
        self.tlabel.pack(side="right")
        self.timeline = Timeline(v, self._seek, self._range_changed)
        self.timeline.pack(fill="x", padx=22, pady=(6, 0))
        ed = ctk.CTkFrame(v, fg_color="transparent")
        ed.pack(fill="x", padx=22, pady=(4, 0))
        w.button(ed, "Początek tutaj", lambda: self._mark("a"), "ghost", height=32, width=130).pack(side="left")
        w.button(ed, "Koniec tutaj", lambda: self._mark("b"), "ghost", height=32, width=120).pack(side="left", padx=8)
        self.range_lbl = w.label(ed, "", "small", c.muted)
        self.range_lbl.pack(side="left", padx=8)
        w.label(v, "Eksport", "body", c.text, "bold").pack(fill="x", padx=22, pady=(12, 2))
        ex = ctk.CTkFrame(v, fg_color="transparent")
        ex.pack(fill="x", padx=22)
        self.o_speed = self._om(ex, "Tempo", list(SPEEDS), "1x")
        self.o_res = self._om(ex, "Rozmiar", list(EXPORT_RES), "Jak oryginał")
        self.o_vol = self._om(ex, "Dźwięk", list(VOLUMES), "Bez zmian")
        self.o_fmt = self._om(ex, "Format", ["MP4", "GIF"], "MP4")
        self.exact = w.checkbox(v, "Dokładne cięcie (wolniej, bez tego cięcie bywa o ułamek sekundy przesunięte)")
        self.exact.pack(anchor="w", padx=22, pady=(6, 0))
        b = ctk.CTkFrame(v, fg_color="transparent")
        b.pack(fill="x", padx=22, pady=(8, 16))
        w.button(b, "Eksportuj jako nowy klip", self._export, "primary", height=38, width=210).pack(side="left")
        w.button(b, "Zapisz klatkę", self._frame, "ghost", height=38, width=130).pack(side="left", padx=8)
        w.button(b, "Zmień nazwę", self._rename, "ghost", height=38, width=130).pack(side="left")
        w.button(b, "W odtwarzaczu", lambda: self.cur and w.open_path(self.cur), "ghost", height=38, width=140).pack(side="left", padx=8)
        w.button(b, "Zamknij", self._close, "ghost", height=38, width=90).pack(side="right")

    def _om(self, parent, title: str, values: list, default: str):
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.pack(side="left", padx=(0, 10))
        w.label(box, title, "small", c.muted).pack(anchor="w")
        om = w.option_menu(box, values, None, width=130)
        om.set(default)
        om.pack()
        return om

    def _open(self, f: Path) -> None:
        ff = cl.ffmpeg_exe()
        if not ff:
            w.open_path(f)
            return
        self._close()
        self.cur = f
        self.vtitle.configure(text=f.name)
        self.viewer.pack(fill="x", pady=(0, 14), before=self.lib)

        def done(d):
            self.dur = d
            self.mark_a, self.mark_b = 0.0, d
            self.timeline.set_strip(None)
            self.timeline.set(d, 0.0, d, 0.0)
            self._range()
            self._play(0.0)

            def strip_done(p):
                if p and self.cur == f:
                    from PIL import Image
                    self.timeline.set_strip(Image.open(p).convert("RGB"))
            self.app.bg.run(lambda: cl.filmstrip(ff, f, d), strip_done, lambda e: None)
        self.app.bg.run(lambda: cl.probe_duration(ff, f), done)

    def _play(self, start: float) -> None:
        ff = cl.ffmpeg_exe()
        if not ff or not self.cur:
            return
        if self.player:
            self.player.stop()
        self.player = cl.FramePlayer(ff, self.cur, 600, self._on_frame, 24)
        self._playing = True
        self.play_btn.configure(text="Pauza")
        self.pos = start
        self.player.play(start, on_end=lambda: self.app.bg.call(self._ended))

    def _ended(self) -> None:
        self._playing = False
        self.play_btn.configure(text="Odtwórz")

    def _on_frame(self, img, t: float) -> None:
        self._latest = (img, t)                    # wątek dekodera tylko zostawia klatkę; rysuje wątek UI (_tick)

    def _tick(self) -> None:
        try:
            if self._latest:
                from PIL import ImageTk
                img, t = self._latest
                self._latest = None
                self._img = ImageTk.PhotoImage(img)
                self.screen.configure(image=self._img)
                self.pos = t
                self.timeline.set(self.dur, self.timeline.a, self.timeline.b, t)
                self.tlabel.configure(text=f"{_fmt(t)} / {_fmt(self.dur)}")
            self.after(33, self._tick)
        except tk.TclError:
            pass

    def _toggle_play(self) -> None:
        if self._playing and self.player:
            self.player.stop()
            self._playing = False
            self.play_btn.configure(text="Odtwórz")
        else:
            self._play(0.0 if self.pos >= self.dur - 0.5 else self.pos)

    def _jump(self, d: float) -> None:
        self._play(max(0.0, min(self.dur - 0.2, self.pos + d)))

    def _seek(self, t: float) -> None:
        self._play(t)

    def _range_changed(self, a: float, b: float) -> None:
        self.mark_a, self.mark_b = a, b
        self._range()

    def _mark(self, which: str) -> None:
        if which == "a":
            self.mark_a = min(self.pos, self.mark_b - 0.3)
        else:
            self.mark_b = max(self.pos, self.mark_a + 0.3)
        self.timeline.set(self.dur, self.mark_a, self.mark_b, self.pos)
        self._range()

    def _range(self) -> None:
        self.range_lbl.configure(text=f"Fragment: {_fmt(self.mark_a)} – {_fmt(self.mark_b)}  ({max(0, self.mark_b - self.mark_a):.0f} s)")

    def _export(self) -> None:
        ff, src = cl.ffmpeg_exe(), self.cur
        if not ff or not src:
            return
        gif = self.o_fmt.get() == "GIF"
        out = cl.new_clip_path("Fragment").with_suffix(".gif" if gif else ".mp4")
        a, b = self.mark_a, self.mark_b
        kw = dict(speed=SPEEDS[self.o_speed.get()], height=EXPORT_RES[self.o_res.get()], volume=VOLUMES[self.o_vol.get()] or 1.0,
                  mute=VOLUMES[self.o_vol.get()] == 0.0, fmt="gif" if gif else "mp4", exact=bool(self.exact.get()),
                  quality=_cfg(self.app)["quality"])
        codec = _cfg(self.app)["codec"]
        self.app.toast.show("Eksportuję…", "info")

        def work():
            plain = kw["speed"] == 1.0 and not kw["height"] and kw["volume"] == 1.0 and not kw["exact"] and not gif
            kw["enc"] = "libx264" if plain else cl.detect_encoder(ff, codec)
            return cl.export(ff, src, out, a, b, **kw)
        self.app.bg.run(work, lambda p: (self.app.toast.show("Zapisano: " + p.name, "ok"), self.refresh()),
                        lambda e: self.app.toast.show(str(e), "err", 6000))

    def _frame(self) -> None:
        ff, src = cl.ffmpeg_exe(), self.cur
        if not ff or not src:
            return
        out = cl.clips_dir() / f"Klatka {src.stem} {int(self.pos)}s.png"
        self.app.bg.run(lambda: cl.save_frame(ff, src, self.pos, out), lambda p: self.app.toast.show("Zapisano klatkę: " + p.name, "ok"),
                        lambda e: self.app.toast.show(str(e), "err"))

    def _rename(self) -> None:
        if not self.cur:
            return
        dlg = ctk.CTkInputDialog(text="Nowa nazwa klipu:", title="Zmień nazwę")
        name = dlg.get_input()
        if not name:
            return
        try:
            old = self.cur.name
            self.cur = cl.rename_clip(self.cur, name)
            fav = _cfg(self.app)["fav"]
            if old in fav:
                fav.discard(old)
                fav.add(self.cur.name)
                self._save_cfg(fav=sorted(fav))
        except RuntimeError as e:
            self.app.toast.show(str(e), "warn")
            return
        self.vtitle.configure(text=self.cur.name)
        self.refresh()

    def _close(self) -> None:
        if self.player:
            self.player.stop()
        self._playing = False
        self.cur = None
        self.viewer.pack_forget()

    def destroy(self):
        if self.player:
            self.player.stop()
        super().destroy()

    # ------------------------------------------------------------------ lista klipów
    def refresh(self) -> None:
        try:
            self._status()
        except Exception:
            pass
        for ch in self.lib.winfo_children():
            ch.destroy()
        fav = _cfg(self.app)["fav"]
        files = sorted(cl.list_clips(), key=lambda p: (p.name not in fav, -p.stat().st_mtime))      # ulubione na górze
        head = ctk.CTkFrame(self.lib, fg_color="transparent")
        head.pack(fill="x", padx=22, pady=(16, 6))
        w.label(head, f"Twoje klipy ({len(files)}, {cl.disk_usage() / 1048576:.0f} MB)", "heading", c.text, "bold").pack(side="left")
        w.button(head, "Otwórz folder", lambda: (cl.clips_dir().mkdir(parents=True, exist_ok=True), w.open_path(cl.clips_dir())),
                 "ghost", height=32, width=130).pack(side="right")
        w.button(head, "Zrzuty ekranu", lambda: (cl.screenshots_dir().mkdir(parents=True, exist_ok=True), w.open_path(cl.screenshots_dir())),
                 "ghost", height=32, width=130).pack(side="right", padx=6)
        if not files:
            w.label(self.lib, "Brak klipów. Włącz powtórkę albo nagrywanie i użyj skrótu.", "small", c.muted).pack(fill="x", padx=22, pady=(0, 16))
            return
        ff = cl.ffmpeg_exe()
        for f in files[:40]:
            row = ctk.CTkFrame(self.lib, fg_color="transparent")
            row.pack(fill="x", padx=22, pady=3)
            thumb = tk.Label(row, bg=c.card, bd=0, width=160, height=90)
            thumb.pack(side="left")
            info = ctk.CTkFrame(row, fg_color="transparent")
            info.pack(side="left", fill="x", expand=True, padx=12)
            w.label(info, f.name, "body", c.text, "bold").pack(fill="x")
            sub = w.label(info, f"{f.stat().st_size / 1048576:.0f} MB", "small", c.muted)
            sub.pack(fill="x")
            bt = ctk.CTkFrame(row, fg_color="transparent")
            bt.pack(side="right")
            w.button(bt, "★" if f.name in fav else "☆", lambda f=f: self._toggle_fav(f), "ghost", height=32, width=40).pack(side="left", padx=(0, 6))
            w.button(bt, "Edytuj", lambda f=f: self._open(f), "primary", height=32, width=90).pack(side="left")
            w.button(bt, "Usuń", lambda f=f: self._delete(f), "ghost", height=32, width=70).pack(side="left", padx=(6, 0))
            if ff:
                self._thumb_async(ff, f, thumb, sub)

    def _thumb_async(self, ff, f: Path, lbl, sub) -> None:
        def done(res):
            p, d = res
            try:
                if p:
                    from PIL import Image, ImageTk
                    im = Image.open(p)
                    im.thumbnail((160, 90))
                    lbl._img = ImageTk.PhotoImage(im)
                    lbl.configure(image=lbl._img, width=160, height=90)
                sub.configure(text=f"{_fmt(d)} • {f.stat().st_size / 1048576:.0f} MB")
            except (tk.TclError, OSError):
                pass
        self.app.bg.run(lambda: (cl.thumbnail(ff, f), cl.probe_duration(ff, f)), done)

    def _toggle_fav(self, f: Path) -> None:
        fav = _cfg(self.app)["fav"]
        fav.symmetric_difference_update({f.name})
        self._save_cfg(fav=sorted(fav))
        self.refresh()

    def _delete(self, f: Path) -> None:
        if w.confirm(self, "Usunąć klip?", f.name, "Usuń", danger=True):
            if self.cur == f:
                self._close()
            cl.delete_clip(f)
            self.refresh()
