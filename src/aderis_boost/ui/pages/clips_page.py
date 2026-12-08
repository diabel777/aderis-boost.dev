"""Klipy: powtórka ostatnich sekund (jak w konsolach), nagrywanie, biblioteka, odtwarzacz i przycinanie - wszystko w aplikacji."""
from __future__ import annotations

import logging
import tkinter as tk
from pathlib import Path

import customtkinter as ctk

from ... import clips as cl
from .. import widgets as w
from ..app import Page
from ..theme import c

log = logging.getLogger(__name__)

_state = {"rec": cl.Recorder(), "hk": None, "app": None}       # wspólne dla całej aplikacji (przeżywa przeładowanie strony)

LENGTHS = {"30 s": 30, "60 s": 60, "2 min": 120, "3 min": 180}
QUALS = {"Oszczędna": "low", "Normalna": "normal", "Najlepsza": "high"}
RES = {"Jak ekran": 0, "1080p": 1080, "720p": 720}
FPSES = {"30 FPS": 30, "60 FPS": 60}


def _fmt(t: float) -> str:
    t = max(0, int(t))
    return f"{t // 60}:{t % 60:02d}"


def _cfg(app) -> dict:
    s = app.settings.get("clips") or {}
    return {"seconds": s.get("seconds", 60), "quality": s.get("quality", "normal"), "height": s.get("height", 1080),
            "fps": s.get("fps", 30), "audio": s.get("audio", ""), "replay": s.get("replay", False)}


def _toast(msg: str, kind: str = "ok") -> None:
    app = _state["app"]
    if app:
        app.bg.call(lambda: app.toast.show(msg, kind, 4000))


def _hk_save() -> None:
    try:
        p = _state["rec"].save_replay()
        _toast(f"Zapisano klip: {p.name}")
        app = _state["app"]
        pg = app._pages.get("clips") if app else None
        if pg:
            app.bg.call(pg.refresh)
    except Exception as e:  # noqa: BLE001
        _toast(str(e), "warn")


def _hk_record() -> None:
    rec = _state["rec"]
    app = _state["app"]
    try:
        if rec.running and rec.mode == "record":
            out = rec.stop()
            _toast("Nagranie zapisane" + (f": {out.name}" if out else ""))
        elif not rec.running:
            rec.start("record", {**_cfg(app)})
            _toast("Nagrywanie rozpoczęte (F10 - stop)", "info")
        else:
            _toast("Najpierw wyłącz powtórkę (nie da się obu naraz).", "warn")
        pg = app._pages.get("clips")
        if pg:
            app.bg.call(pg.refresh)
    except Exception as e:  # noqa: BLE001
        _toast(str(e), "err")


def _ensure_hotkeys() -> None:
    if _state["hk"] is None:
        _state["hk"] = cl.Hotkeys({"F9": _hk_save, "F10": _hk_record})
        _state["hk"].start()


class ClipsPage(Page):
    title = "Klipy"
    subtitle = "Powtórka ostatnich sekund, nagrywanie, oglądanie i przycinanie klipów - bez wychodzenia z aplikacji."

    def __init__(self, master, app):
        super().__init__(master, app)
        _state["app"] = app
        self.rec: cl.Recorder = _state["rec"]
        self.body = w.scroll_frame(self)
        self.body.pack(fill="both", expand=True)
        self.player: cl.FramePlayer | None = None
        self.cur: Path | None = None
        self.dur = 0.0
        self.pos = 0.0
        self.mark_a = 0.0
        self.mark_b = 0.0
        self._latest = None
        self._img = None
        self._playing = False
        self._build()
        self.refresh()
        self.after(100, self._tick)

    # ------------------------------------------------------------------ budowa
    def _build(self) -> None:
        self.setup = w.card(self.body)
        self.setup.pack(fill="x")
        self.ctrl = w.card(self.body)
        self.ctrl.pack(fill="x", pady=(14, 0))
        self.viewer = w.card(self.body)
        self.lib = w.card(self.body)
        self.lib.pack(fill="x", pady=(14, 20))
        self._build_setup()
        self._build_ctrl()
        self._build_viewer()

    def _build_setup(self) -> None:
        for ch in self.setup.winfo_children():
            ch.destroy()
        if cl.ffmpeg_exe():
            self.setup.pack_forget()
            return
        self.setup.pack(fill="x", before=self.ctrl)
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
            self._build_ctrl()

        def fail(e):
            self.dl_btn.configure(state="normal")
            self.dl_state.configure(text="Nie udało się: " + str(e))
        self.app.bg.run(lambda: cl.install_ffmpeg(prog), done, fail)

    def _save_cfg(self, **kw) -> None:
        s = dict(self.app.settings.get("clips") or {})
        s.update(kw)
        self.app.settings.set("clips", s)
        self.app.settings.save()

    def _build_ctrl(self) -> None:
        for ch in self.ctrl.winfo_children():
            ch.destroy()
        cfg = _cfg(self.app)
        w.label(self.ctrl, "Nagrywanie", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(18, 0))
        w.label(self.ctrl, "Włącz powtórkę, a skrót F9 zapisze klip z ostatnich sekund - także gdy grasz (jak „Zapisz ostatnie 30 s” w konsolach). "
                "F10 włącza i wyłącza zwykłe nagrywanie. Działa jak zwykły program do nagrywania ekranu: nie dotyka gier ani sterowników.",
                "small", c.muted, wraplength=720).pack(fill="x", padx=22, pady=(0, 6))
        _, r = w.setting_row(self.ctrl, "Powtórka na żywo", "Stale zapamiętuje ostatnie sekundy ekranu (lekko obciąża kartę graficzną).")
        self.sw = w.switch(r, "", self._toggle_replay)
        self.sw.pack()
        if self.rec.running and self.rec.mode == "replay":
            self.sw.select()
        for title, vals, cur, key, mp in (
            ("Ile sekund wstecz", LENGTHS, cfg["seconds"], "seconds", LENGTHS),
            ("Jakość", QUALS, cfg["quality"], "quality", QUALS),
            ("Rozdzielczość klipu", RES, cfg["height"], "height", RES),
            ("Płynność", FPSES, cfg["fps"], "fps", FPSES)):
            _, r = w.setting_row(self.ctrl, title)
            name = next((k for k, v in vals.items() if v == cur), list(vals)[0])
            om = w.option_menu(r, list(vals), lambda v, key=key, mp=mp: self._save_cfg(**{key: mp[v]}), width=150)
            om.set(name)
            om.pack()
        ff = cl.ffmpeg_exe()
        devs = cl.list_audio_devices(ff) if ff else []
        if devs:
            _, r = w.setting_row(self.ctrl, "Dźwięk", "Opcjonalnie: mikrofon lub „Stereo Mix” (dźwięk z gry).")
            om = w.option_menu(r, ["Bez dźwięku"] + devs, lambda v: self._save_cfg(audio="" if v == "Bez dźwięku" else v), width=220)
            om.set(cfg["audio"] if cfg["audio"] in devs else "Bez dźwięku")
            om.pack()
        row = ctk.CTkFrame(self.ctrl, fg_color="transparent")
        row.pack(fill="x", padx=22, pady=(10, 16))
        self.save_btn = w.button(row, "Zapisz powtórkę (F9)", self._save_replay, "primary", height=42, width=210)
        self.save_btn.pack(side="left")
        self.rec_btn = w.button(row, "Nagrywaj (F10)", self._toggle_record, "ghost", height=42, width=170)
        self.rec_btn.pack(side="left", padx=10)
        self.status = w.label(row, "", "body", c.muted)
        self.status.pack(side="left", padx=8)
        self._status()

    def _status(self) -> None:
        r = self.rec
        if r.running:
            self.status.configure(text=("● Powtórka włączona" if r.mode == "replay" else "● Nagrywanie…") + f" ({r.enc})")
            self.rec_btn.configure(text="Stop (F10)" if r.mode == "record" else "Nagrywaj (F10)")
        else:
            self.status.configure(text=r.error or "Wyłączone")
            self.rec_btn.configure(text="Nagrywaj (F10)")

    def _need_ffmpeg(self) -> bool:
        if cl.ffmpeg_exe():
            return True
        self.app.toast.show("Najpierw pobierz moduł wideo (u góry).", "warn")
        return False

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
                    self.app.toast.show("Skrót " + ", ".join(_state["hk"].failed) + " jest zajęty przez inny program.", "warn", 6000)
            self._status()

        def fail(e):
            self.sw.deselect()
            self.status.configure(text=str(e))
        self.app.bg.run(work, done, fail)

    def _save_replay(self) -> None:
        if not self.rec.running or self.rec.mode != "replay":
            self.app.toast.show("Włącz najpierw „Powtórka na żywo”.", "info")
            return
        self.app.bg.run(self.rec.save_replay, lambda p: (self.app.toast.show("Zapisano: " + p.name, "ok"), self.refresh()),
                        lambda e: self.app.toast.show(str(e), "warn", 5000))

    def _toggle_record(self) -> None:
        if not self._need_ffmpeg():
            return
        if self.rec.running and self.rec.mode == "record":
            self.app.bg.run(self.rec.stop, lambda _p: (self._status(), self.refresh(), self.app.toast.show("Nagranie zapisane.", "ok")))
            return
        if self.rec.running:
            self.app.toast.show("Najpierw wyłącz powtórkę.", "warn")
            return

        def done(_):
            _ensure_hotkeys()
            self._status()
        self.app.bg.run(lambda: self.rec.start("record", _cfg(self.app)), done, lambda e: self.status.configure(text=str(e)))

    # ------------------------------------------------------------------ odtwarzacz
    def _build_viewer(self) -> None:
        v = self.viewer
        self.vtitle = w.label(v, "", "heading", c.text, "bold")
        self.vtitle.pack(fill="x", padx=22, pady=(16, 6))
        self.screen = tk.Label(v, bg="#000000", bd=0)
        self.screen.pack(padx=22)
        sl = ctk.CTkFrame(v, fg_color="transparent")
        sl.pack(fill="x", padx=22, pady=(8, 0))
        self.play_btn = w.button(sl, "Odtwórz", self._toggle_play, "primary", height=36, width=110)
        self.play_btn.pack(side="left")
        self.slider = ctk.CTkSlider(sl, from_=0, to=1, command=self._on_slide)
        self.slider.pack(side="left", fill="x", expand=True, padx=12)
        self.slider.bind("<ButtonRelease-1>", lambda _e: self._seek())
        self.tlabel = w.label(sl, "0:00 / 0:00", "small", c.muted)
        self.tlabel.pack(side="left")
        ed = ctk.CTkFrame(v, fg_color="transparent")
        ed.pack(fill="x", padx=22, pady=(10, 0))
        w.button(ed, "Początek tutaj", lambda: self._mark("a"), "ghost", height=34, width=130).pack(side="left")
        w.button(ed, "Koniec tutaj", lambda: self._mark("b"), "ghost", height=34, width=120).pack(side="left", padx=8)
        self.range_lbl = w.label(ed, "", "small", c.muted)
        self.range_lbl.pack(side="left", padx=8)
        self.exact = w.checkbox(ed, "Dokładnie (wolniej)")
        self.exact.pack(side="right")
        ed2 = ctk.CTkFrame(v, fg_color="transparent")
        ed2.pack(fill="x", padx=22, pady=(8, 16))
        w.button(ed2, "Zapisz fragment jako nowy klip", self._trim, "primary", height=38, width=250).pack(side="left")
        w.button(ed2, "Otwórz w odtwarzaczu", lambda: self.cur and w.open_path(self.cur), "ghost", height=38, width=190).pack(side="left", padx=8)
        w.button(ed2, "Zamknij", self._close, "ghost", height=38, width=90).pack(side="right")

    def _open(self, f: Path) -> None:
        ff = cl.ffmpeg_exe()
        if not ff:
            w.open_path(f)
            return
        self._close()
        self.cur = f
        self.vtitle.configure(text=f.name)
        self.viewer.pack(fill="x", pady=(14, 0), before=self.lib)

        def work():
            return cl.probe_duration(ff, f)

        def done(d):
            self.dur = d
            self.mark_a, self.mark_b = 0.0, d
            self.slider.configure(to=max(1.0, d))
            self.slider.set(0)
            self._range()
            self._play(0.0)
        self.app.bg.run(work, done)

    def _play(self, start: float) -> None:
        ff = cl.ffmpeg_exe()
        if not ff or not self.cur:
            return
        if self.player:
            self.player.stop()
        self.player = cl.FramePlayer(ff, self.cur, 720, self._on_frame, 24)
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
                if not getattr(self, "_dragging", False):
                    self.slider.set(min(t, max(1.0, self.dur)))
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

    def _on_slide(self, v) -> None:
        self._dragging = True
        self.tlabel.configure(text=f"{_fmt(v)} / {_fmt(self.dur)}")

    def _seek(self) -> None:
        self._dragging = False
        self._play(float(self.slider.get()))

    def _mark(self, which: str) -> None:
        if which == "a":
            self.mark_a = self.pos
            self.mark_b = max(self.mark_b, self.mark_a + 0.5) if self.mark_b <= self.mark_a else self.mark_b
        else:
            self.mark_b = max(self.pos, self.mark_a + 0.5)
        self._range()

    def _range(self) -> None:
        self.range_lbl.configure(text=f"Fragment: {_fmt(self.mark_a)} – {_fmt(self.mark_b)}  ({max(0, self.mark_b - self.mark_a):.0f} s)")

    def _trim(self) -> None:
        ff, src = cl.ffmpeg_exe(), self.cur
        if not ff or not src:
            return
        out = cl.new_clip_path("Fragment")
        a, b, ex = self.mark_a, self.mark_b, bool(self.exact.get())
        self.app.toast.show("Zapisuję fragment…", "info")
        self.app.bg.run(lambda: cl.trim(ff, src, out, a, b, ex, cl.detect_encoder(ff) if ex else "libx264"),
                        lambda p: (self.app.toast.show("Zapisano: " + p.name, "ok"), self.refresh()),
                        lambda e: self.app.toast.show(str(e), "err", 5000))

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

    # ------------------------------------------------------------------ biblioteka
    def refresh(self) -> None:
        for ch in self.lib.winfo_children():
            ch.destroy()
        files = cl.list_clips()
        head = ctk.CTkFrame(self.lib, fg_color="transparent")
        head.pack(fill="x", padx=22, pady=(16, 6))
        w.label(head, f"Twoje klipy ({len(files)}, {cl.disk_usage() / 1048576:.0f} MB)", "heading", c.text, "bold").pack(side="left")
        w.button(head, "Otwórz folder", lambda: (cl.clips_dir().mkdir(parents=True, exist_ok=True), w.open_path(cl.clips_dir())),
                 "ghost", height=32, width=130).pack(side="right")
        if not files:
            w.label(self.lib, "Brak klipów. Włącz powtórkę albo nagrywanie i wciśnij F9 / F10.", "small", c.muted).pack(fill="x", padx=22, pady=(0, 16))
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
            w.button(bt, "Oglądaj", lambda f=f: self._open(f), "primary", height=32, width=90).pack(side="left")
            w.button(bt, "Usuń", lambda f=f: self._delete(f), "ghost", height=32, width=70).pack(side="left", padx=(6, 0))
            if ff:
                self._thumb_async(ff, f, thumb, sub)

    def _thumb_async(self, ff, f: Path, lbl, sub) -> None:
        def work():
            return cl.thumbnail(ff, f), cl.probe_duration(ff, f)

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
            except tk.TclError:
                pass
        self.app.bg.run(work, done)

    def _delete(self, f: Path) -> None:
        if w.confirm(self, "Usunąć klip?", f.name, "Usuń", danger=True):
            if self.cur == f:
                self._close()
            cl.delete_clip(f)
            self.refresh()
