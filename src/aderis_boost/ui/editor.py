"""Edytor klipów w stylu Medal / CapCut: podgląd z dźwiękiem, oś czasu z falą dźwięku i muzyką, głośność każdej aplikacji, eksport."""
from __future__ import annotations

import logging
import shutil
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import filedialog
from typing import Callable, Optional

import customtkinter as ctk

from .. import clips as cl
from . import theme, widgets as w
from .theme import c

try:
    import winsound                       # podgląd dźwięku w aplikacji (tylko Windows)
except ImportError:                       # pragma: no cover
    winsound = None

log = logging.getLogger(__name__)

SPEEDS = {"0,5x": 0.5, "1x": 1.0, "1,5x": 1.5, "2x": 2.0, "4x": 4.0}
EXPORT_RES = {"Jak oryginał": 0, "1080p": 1080, "720p": 720, "480p": 480}
MUSIC_TYPES = [("Muzyka", "*.mp3 *.wav *.m4a *.aac *.ogg *.flac *.opus *.wma"), ("Wszystkie pliki", "*.*")]
PREVIEW_MAX = 180.0                       # tyle sekund dźwięku przygotowujemy naraz do podglądu


def fmt(t: float) -> str:
    t = max(0, int(t))
    return f"{t // 60}:{t % 60:02d}"


# =========================================================================== oś czasu
class EditorTimeline(tk.Canvas):
    """Linijka + pasek klatek (z uchwytami przycinania) + fala dźwięku + ścieżka muzyki. Klik = przewiń."""

    PAD = 14
    RULER = (0, 22)
    VIDEO = (26, 80)
    AUDIO = (84, 126)
    MUSIC = (130, 162)

    def __init__(self, master, on_seek: Callable, on_range: Callable, on_music: Callable, **kw):
        super().__init__(master, height=176, bg=c.card, highlightthickness=0, **kw)
        self.on_seek, self.on_range, self.on_music = on_seek, on_range, on_music
        self.dur, self.a, self.b, self.pos = 1.0, 0.0, 1.0, 0.0
        self.music: Optional[dict] = None
        self._strip = self._wave = None
        self._cache: dict = {}
        self._drag, self._grab = None, 0.0
        self.bind("<Button-1>", self._down)
        self.bind("<B1-Motion>", self._move)
        self.bind("<ButtonRelease-1>", self._up)
        self.bind("<Motion>", self._hover)
        self.bind("<Configure>", lambda _e: self.redraw())

    # -------------------------------------------------------------- dane
    def set(self, dur: float, a: float, b: float, pos: float) -> None:
        self.dur, self.a, self.b, self.pos = max(0.1, dur), a, b, pos
        self.redraw()

    def set_pos(self, pos: float) -> None:
        self.pos = pos
        self.redraw()

    def set_strip(self, img) -> None:
        self._strip = img
        self._cache.pop("strip", None)
        self.redraw()

    def set_wave(self, img) -> None:
        self._wave = img
        self._cache.pop("wave", None)
        self.redraw()

    def set_music(self, music: Optional[dict]) -> None:
        self.music = music
        self.redraw()

    # -------------------------------------------------------------- geometria
    def _width(self) -> int:
        return max(self.winfo_width(), 200)

    def _x(self, t: float) -> float:
        return self.PAD + (self._width() - 2 * self.PAD) * t / self.dur

    def _t(self, x: float) -> float:
        return max(0.0, min(self.dur, (x - self.PAD) / max(1, self._width() - 2 * self.PAD) * self.dur))

    def _image(self, key: str, src, wd: int, ht: int):
        ck = (wd, ht)
        hit = self._cache.get(key)
        if hit and hit[0] == ck:
            return hit[1]
        if src is None:
            return None
        from PIL import Image, ImageTk
        im = src.resize((wd, ht), Image.BILINEAR)
        tkim = ImageTk.PhotoImage(im)
        self._cache[key] = (ck, tkim)
        return tkim

    def _music_span(self) -> Optional[tuple[float, float]]:
        if not self.music:
            return None
        s = float(self.music.get("start", 0.0))
        return self._x(s), self._x(min(self.dur, s + float(self.music.get("dur", self.dur))))

    # -------------------------------------------------------------- rysowanie
    def redraw(self) -> None:
        self.delete("all")
        wd = self._width()
        x0, x1 = self.PAD, wd - self.PAD
        lane = theme.blend(c.card, "#FFFFFF", 0.06)
        for (y0, y1) in (self.VIDEO, self.AUDIO, self.MUSIC):
            self.create_rectangle(x0, y0, x1, y1, fill=lane, outline="")
        # linijka
        step = next((s for s in (1, 2, 5, 10, 15, 30, 60, 120, 300) if (x1 - x0) * s / self.dur >= 70), 600)
        t = 0.0
        while t <= self.dur + 0.01:
            x = self._x(t)
            self.create_line(x, self.RULER[1] - 7, x, self.RULER[1], fill=c.muted)
            self.create_text(x + 3, self.RULER[0] + 6, text=fmt(t), fill=c.muted, font=("Segoe UI", 8), anchor="w")
            t += step
        # klatki
        vy0, vy1 = self.VIDEO
        im = self._image("strip", self._strip, max(10, x1 - x0), vy1 - vy0)
        if im:
            self.create_image(x0, vy0, image=im, anchor="nw")
        # fala
        ay0, ay1 = self.AUDIO
        im = self._image("wave", self._wave, max(10, x1 - x0), ay1 - ay0)
        if im:
            self.create_image(x0, ay0, image=im, anchor="nw")
        elif self._wave is None:
            self.create_text(x0 + 10, (ay0 + ay1) / 2, text="dźwięk klipu", fill=c.muted, font=("Segoe UI", 8), anchor="w")
        # muzyka
        my0, my1 = self.MUSIC
        span = self._music_span()
        if span:
            self.create_rectangle(span[0], my0 + 2, span[1], my1 - 2, fill=theme.blend(c.card, c.accent2, 0.55), outline=c.accent2, width=1)
            self.create_text(span[0] + 8, (my0 + my1) / 2, text="♪ " + str(self.music.get("name", "muzyka")), fill="#FFFFFF",
                             font=("Segoe UI", 9, "bold"), anchor="w")
        else:
            self.create_text(x0 + 10, (my0 + my1) / 2, text="♪ tu pojawi się muzyka (przycisk „Dodaj muzykę” poniżej)", fill=c.muted,
                             font=("Segoe UI", 8), anchor="w")
        # przygaszenie poza zaznaczeniem
        xa, xb = self._x(self.a), self._x(self.b)
        for (y0, y1) in (self.VIDEO, self.AUDIO):
            self.create_rectangle(x0, y0, xa, y1, fill="#000000", outline="", stipple="gray50")
            self.create_rectangle(xb, y0, x1, y1, fill="#000000", outline="", stipple="gray50")
        self.create_rectangle(xa, vy0 - 1, xb, vy1 + 1, outline=c.accent, width=2)
        # uchwyty
        for x in (xa, xb):
            self.create_rectangle(x - 6, vy0 - 4, x + 6, ay1 + 4, fill=c.accent, outline="#FFFFFF", width=1)
            self.create_line(x, vy0 + 12, x, ay1 - 12, fill="#FFFFFF", width=2)
        # głowica
        px = self._x(self.pos)
        self.create_line(px, self.RULER[0] + 12, px, my1 + 4, fill="#FF4D6D", width=2)
        self.create_polygon(px - 6, self.RULER[0] + 4, px + 6, self.RULER[0] + 4, px, self.RULER[0] + 14, fill="#FF4D6D", outline="")

    # -------------------------------------------------------------- mysz
    def _hit(self, x: float, y: float) -> str:
        if self.VIDEO[0] - 6 <= y <= self.AUDIO[1] + 6:
            if abs(x - self._x(self.a)) < 10:
                return "a"
            if abs(x - self._x(self.b)) < 10:
                return "b"
        span = self._music_span()
        if span and self.MUSIC[0] <= y <= self.MUSIC[1] and span[0] <= x <= span[1]:
            return "music"
        return "seek"

    def _hover(self, e) -> None:
        h = self._hit(e.x, e.y)
        self.configure(cursor={"a": "sb_h_double_arrow", "b": "sb_h_double_arrow", "music": "fleur"}.get(h, "arrow"))

    def _down(self, e) -> None:
        self._drag = self._hit(e.x, e.y)
        if self._drag == "music":
            self._grab = self._t(e.x) - float(self.music.get("start", 0.0))
        elif self._drag == "seek":
            self.pos = self._t(e.x)
            self.redraw()

    def _move(self, e) -> None:
        t = self._t(e.x)
        if self._drag == "a":
            self.a = max(0.0, min(t, self.b - 0.3))
        elif self._drag == "b":
            self.b = min(self.dur, max(t, self.a + 0.3))
        elif self._drag == "seek":
            self.pos = t
        elif self._drag == "music" and self.music:
            md = float(self.music.get("dur", self.dur))
            self.music["start"] = max(0.0, min(max(0.0, self.dur - 0.5), t - self._grab))
            self.music["dur"] = md
        self.redraw()

    def _up(self, e) -> None:
        d, self._drag = self._drag, None
        if d in ("a", "b"):
            self.on_range(self.a, self.b)
        elif d == "seek":
            self.on_seek(self._t(e.x))
        elif d == "music":
            self.on_music(float(self.music["start"]))


# =========================================================================== edytor
class ClipEditor(ctk.CTkFrame):
    def __init__(self, master, app, get_cfg: Callable[[], dict], on_changed: Callable[[], None], on_closed: Callable[[], None],
                 on_renamed: Callable[[str, Path], None]):
        super().__init__(master, corner_radius=22, border_width=1, border_color=c.edge, fg_color=c.card)
        self.app, self.get_cfg = app, get_cfg
        self.on_changed, self.on_closed, self.on_renamed = on_changed, on_closed, on_renamed
        self.cur: Optional[Path] = None
        self.player: Optional[cl.FramePlayer] = None
        self.dur = self.pos = self.mark_a = self.mark_b = 0.0
        self._latest = None
        self._img = None
        self._playing = False
        self._gen = 0
        self._wav: Optional[Path] = None
        self._tmp: Optional[Path] = None
        self._job = None
        self.tracks: list[dict] = []
        self.music: Optional[dict] = None
        self._build()
        self.after(100, self._tick)

    # ------------------------------------------------------------------ budowa
    def _build(self) -> None:
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=22, pady=(16, 8))
        self.vtitle = w.label(top, "", "heading", c.text, "bold")
        self.vtitle.pack(side="left", fill="x", expand=True)
        w.button(top, "Zamknij", self.close, "ghost", height=34, width=96).pack(side="right")
        w.button(top, "W odtwarzaczu", lambda: self.cur and w.open_path(self.cur), "ghost", height=34, width=140).pack(side="right", padx=8)
        w.button(top, "Zmień nazwę", self._rename, "ghost", height=34, width=130).pack(side="right")

        stage = ctk.CTkFrame(self, fg_color="#000000", corner_radius=16)
        stage.pack(padx=22)
        self.screen = tk.Label(stage, bg="#000000", bd=0)
        self.screen.pack(padx=2, pady=2)

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(fill="x", padx=22, pady=(12, 0))
        bar.grid_columnconfigure(0, weight=1, uniform="b")
        bar.grid_columnconfigure(2, weight=1, uniform="b")
        left = ctk.CTkFrame(bar, fg_color="transparent")
        left.grid(row=0, column=0, sticky="w")
        self.sound_sw = w.switch(left, "Dźwięk w podglądzie", self._sound_toggled)
        self.sound_sw.select()
        self.sound_sw.pack(side="left")
        mid = ctk.CTkFrame(bar, fg_color="transparent")
        mid.grid(row=0, column=1)
        w.button(mid, "−5 s", lambda: self._jump(-5), "ghost", height=36, width=64).pack(side="left", padx=6)
        self.play_btn = ctk.CTkButton(mid, text="▶", width=56, height=56, corner_radius=28, command=self._toggle_play,
                                      font=ctk.CTkFont(size=20, weight="bold"), fg_color=c.accent, hover_color=c.accent_hover, text_color="#FFFFFF")
        self.play_btn.pack(side="left", padx=6)
        w.button(mid, "+5 s", lambda: self._jump(5), "ghost", height=36, width=64).pack(side="left", padx=6)
        right = ctk.CTkFrame(bar, fg_color="transparent")
        right.grid(row=0, column=2, sticky="e")
        self.tlabel = w.label(right, "0:00 / 0:00", "body", c.muted, "bold")
        self.tlabel.pack(side="right")

        self.timeline = EditorTimeline(self, self._seek, self._range_changed, self._music_moved)
        self.timeline.pack(fill="x", padx=22, pady=(10, 0))

        grid = ctk.CTkFrame(self, fg_color="transparent")
        grid.pack(fill="x", padx=22, pady=(12, 18))
        grid.grid_columnconfigure(0, weight=3, uniform="col")
        grid.grid_columnconfigure(1, weight=2, uniform="col")
        sub = theme.blend(c.card, "#FFFFFF", 0.05)
        self.snd = ctk.CTkFrame(grid, fg_color=sub, corner_radius=18)
        self.snd.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.exp = ctk.CTkFrame(grid, fg_color=sub, corner_radius=18)
        self.exp.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        self._build_sound()
        self._build_export()

    def _build_sound(self) -> None:
        f = self.snd
        w.label(f, "Dźwięk i muzyka", "body", c.text, "bold").pack(fill="x", padx=18, pady=(14, 0))
        w.label(f, "Ściszaj lub wyłączaj dźwięk każdej aplikacji osobno (np. Spotify), a potem wyeksportuj klip.", "small", c.muted,
                wraplength=480).pack(fill="x", padx=18, pady=(0, 6))
        self.tracks_box = ctk.CTkFrame(f, fg_color="transparent")
        self.tracks_box.pack(fill="x", padx=10)
        w.divider(f).pack(fill="x", padx=18, pady=10)
        mr = ctk.CTkFrame(f, fg_color="transparent")
        mr.pack(fill="x", padx=18)
        self.music_btn = w.button(mr, "♪  Dodaj muzykę…", self._add_music, "primary", height=36, width=170)
        self.music_btn.pack(side="left")
        self.music_rm = w.button(mr, "Usuń muzykę", self._remove_music, "ghost", height=36, width=130)
        self.music_info = w.label(f, "", "small", c.muted, wraplength=470)
        self.music_info.pack(fill="x", padx=18, pady=(6, 0))
        self.music_box = ctk.CTkFrame(f, fg_color="transparent")
        self.music_box.pack(fill="x", padx=18, pady=(8, 14))
        self.music_vol = tk.IntVar(value=70)
        self.music_val = w.label(self.music_box, "70%", "body", c.accent2, "bold", width=54)
        w.label(self.music_box, "Głośność muzyki", "small", c.muted, width=120).pack(side="left")
        sl = self._slider(self.music_box, self.music_vol, lambda v: self._music_vol(v))
        sl.pack(side="left", fill="x", expand=True, padx=8)
        self.music_val.pack(side="left")
        self.music_box.pack_forget()

    def _slider(self, parent, var, cmd):
        return ctk.CTkSlider(parent, from_=0, to=200, number_of_steps=40, variable=var, command=cmd, progress_color=c.accent,
                             button_color="#FFFFFF", button_hover_color="#F2F2F7", fg_color=theme.blend(c.card, "#FFFFFF", 0.18))

    def _build_export(self) -> None:
        f = self.exp
        w.label(f, "Przytnij i eksportuj", "body", c.text, "bold").pack(fill="x", padx=18, pady=(14, 4))
        r = ctk.CTkFrame(f, fg_color="transparent")
        r.pack(fill="x", padx=18)
        w.button(r, "Początek tutaj", lambda: self._mark("a"), "ghost", height=32, width=130).pack(side="left")
        w.button(r, "Koniec tutaj", lambda: self._mark("b"), "ghost", height=32, width=120).pack(side="left", padx=8)
        self.range_lbl = w.label(f, "", "small", c.muted)
        self.range_lbl.pack(fill="x", padx=18, pady=(4, 8))
        om = ctk.CTkFrame(f, fg_color="transparent")
        om.pack(fill="x", padx=18)
        self.o_speed = self._om(om, "Tempo", list(SPEEDS), "1x", 92)
        self.o_res = self._om(om, "Rozmiar", list(EXPORT_RES), "Jak oryginał", 118)
        self.o_fmt = self._om(om, "Format", ["MP4", "GIF"], "MP4", 84)
        self.exact = w.checkbox(f, "Dokładne cięcie (wolniej)")
        self.exact.pack(anchor="w", padx=18, pady=(8, 0))
        b = ctk.CTkFrame(f, fg_color="transparent")
        b.pack(fill="x", padx=18, pady=(10, 16))
        w.button(b, "Eksportuj klip", self._export, "primary", height=40, width=150).pack(side="left")
        w.button(b, "Zapisz klatkę", self._frame, "ghost", height=40, width=136).pack(side="left", padx=8)

    def _om(self, parent, title: str, values: list, default: str, width: int):
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.pack(side="left", padx=(0, 8))
        w.label(box, title, "small", c.muted).pack(anchor="w")
        o = w.option_menu(box, values, None, width=width)
        o.set(default)
        o.pack()
        return o

    # ------------------------------------------------------------------ otwieranie / zamykanie
    def open(self, f: Path) -> None:
        ff = cl.ffmpeg_exe()
        if not ff:
            w.open_path(f)
            return
        self.close(notify=False)
        self.cur = f
        self.tracks, self.music = [], None
        self._tmp = Path(tempfile.mkdtemp(prefix="aderis-edit-"))
        self.vtitle.configure(text=f.name)
        self._fill_tracks()
        self._fill_music()
        self.timeline.set_strip(None)
        self.timeline.set_wave(None)
        self.timeline.set_music(None)

        def done(d):
            if self.cur != f:
                return
            self.dur = d
            self.mark_a, self.mark_b = 0.0, d
            self.timeline.set(d, 0.0, d, 0.0)
            self._range_label()
            self._play(0.0)
            self.app.bg.run(lambda: cl.audio_tracks(ff, f), tracks_done, lambda e: None)
            self.app.bg.run(lambda: cl.filmstrip(ff, f, d), strip_done, lambda e: None)
            self.app.bg.run(lambda: cl.waveform(ff, f), wave_done, lambda e: None)

        def tracks_done(tr):
            if self.cur == f:
                self.tracks = [dict(t, vol=tk.IntVar(value=100), on=tk.BooleanVar(value=True)) for t in tr]
                self._fill_tracks()

        def strip_done(p):
            if p and self.cur == f:
                from PIL import Image
                self.timeline.set_strip(Image.open(p).convert("RGB"))

        def wave_done(p):
            if p and self.cur == f:
                from PIL import Image
                im = Image.open(p).convert("RGBA")
                bg = Image.new("RGBA", im.size, theme.blend(c.card, "#FFFFFF", 0.04))
                bg.alpha_composite(im)
                self.timeline.set_wave(bg.convert("RGB"))
        self.app.bg.run(lambda: cl.probe_duration(ff, f), done)

    def close(self, notify: bool = True) -> None:
        self._stop_media()
        self._playing = False
        self.cur = None
        if self._tmp:
            shutil.rmtree(self._tmp, ignore_errors=True)
            self._tmp = None
        if notify:
            self.on_closed()

    def destroy(self):
        self._stop_media()
        if self._tmp:
            shutil.rmtree(self._tmp, ignore_errors=True)
        super().destroy()

    # ------------------------------------------------------------------ ścieżki dźwięku
    def _visible_tracks(self) -> list[dict]:
        """Gdy klip ma osobne ścieżki aplikacji, pierwsza ścieżka („Miks”) jest sumą wszystkich - nie pokazujemy jej osobno."""
        if len(self.tracks) > 1 and self.tracks[0]["title"] == "Miks":
            return self.tracks[1:]
        return self.tracks

    def _fill_tracks(self) -> None:
        for ch in self.tracks_box.winfo_children():
            ch.destroy()
        vis = self._visible_tracks()
        if not self.cur:
            return
        if not vis:
            w.label(self.tracks_box, "Ten klip nie ma dźwięku (albo jeszcze go sprawdzam). Możesz dodać muzykę poniżej.", "small", c.muted,
                    wraplength=480).pack(fill="x", padx=8, pady=6)
            return
        if len(self.tracks) == 1:
            w.label(self.tracks_box, "Ten klip ma jedną ścieżkę dźwięku (wszystko zmiksowane razem). Nowe nagrania mają osobną ścieżkę "
                    "dla każdej aplikacji - wtedy możesz je ściszać pojedynczo.", "small", c.muted, wraplength=480).pack(fill="x", padx=8, pady=(0, 6))
        for t in vis:
            row = ctk.CTkFrame(self.tracks_box, fg_color=theme.blend(c.card, "#FFFFFF", 0.05), corner_radius=12)
            row.pack(fill="x", padx=8, pady=3)
            row.grid_columnconfigure(1, weight=1)
            w.label(row, t["title"], "body", c.text, "bold", width=120).grid(row=0, column=0, padx=(14, 4), pady=9, sticky="w")
            val = w.label(row, f"{t['vol'].get()}%", "body", c.accent2, "bold", width=54)
            sl = self._slider(row, t["vol"], lambda v, val=val: (val.configure(text=f"{int(float(v))}%"), self._audio_changed()))
            sl.grid(row=0, column=1, sticky="ew", padx=8)
            val.grid(row=0, column=2)
            w.switch(row, "", self._audio_changed, variable=t["on"]).grid(row=0, column=3, padx=(4, 12))

    # ------------------------------------------------------------------ muzyka
    def _add_music(self) -> None:
        ff = cl.ffmpeg_exe()
        if not ff or not self.cur:
            return
        p = filedialog.askopenfilename(parent=self.winfo_toplevel(), title="Wybierz muzykę do klipu", filetypes=MUSIC_TYPES)
        if not p:
            return
        path = Path(p)

        def done(d):
            if d < 0.5:
                self.app.toast.show("Nie udało się odczytać tego pliku jako muzyki.", "warn")
                return
            self.music = {"path": str(path), "name": path.stem[:40], "start": self.mark_a, "vol": 0.7, "dur": d}
            self.music_vol.set(70)
            self.music_val.configure(text="70%")
            self._fill_music()
            self.timeline.set_music(self.music)
            self._audio_changed()
        self.app.bg.run(lambda: cl.probe_duration(ff, path), done, lambda e: self.app.toast.show(str(e), "warn"))

    def _remove_music(self) -> None:
        self.music = None
        self._fill_music()
        self.timeline.set_music(None)
        self._audio_changed()

    def _fill_music(self) -> None:
        if self.music:
            self.music_btn.configure(text="♪  Zmień muzykę…")
            self.music_rm.pack(side="left", padx=(8, 0), after=self.music_btn)
            self.music_info.configure(text=f"{self.music['name']} — przeciągnij pasek muzyki na osi czasu, by ustawić, kiedy się zaczyna.")
            self.music_box.pack(fill="x", padx=18, pady=(8, 14))
        else:
            self.music_btn.configure(text="♪  Dodaj muzykę…")
            self.music_rm.pack_forget()
            self.music_info.configure(text="Dodaj własną muzykę (MP3, WAV, M4A…) jako tło klipu.")
            self.music_box.pack_forget()

    def _music_vol(self, v) -> None:
        self.music_val.configure(text=f"{int(float(v))}%")
        if self.music:
            self.music["vol"] = float(v) / 100.0
            self._audio_changed()

    def _music_moved(self, start: float) -> None:
        self._audio_changed()

    # ------------------------------------------------------------------ miks dla podglądu / eksportu
    def _mix(self) -> tuple[list, Optional[dict]]:
        tr = [(t["idx"], t["vol"].get() / 100.0) for t in self._visible_tracks() if t["on"].get()]
        return tr, (dict(self.music) if self.music else None)

    def _changed(self) -> bool:
        return bool(self.music) or any((not t["on"].get()) or t["vol"].get() != 100 for t in self._visible_tracks())

    def _audio_changed(self) -> None:
        """Zmiana głośności / muzyki: gdy trwa podgląd, po chwili przygotowujemy dźwięk od nowa."""
        if self._job:
            self.after_cancel(self._job)
        if self._playing:
            self._job = self.after(450, lambda: self._playing and self._play(self.pos))

    def _sound_toggled(self) -> None:
        if self._playing:
            self._play(self.pos)

    # ------------------------------------------------------------------ odtwarzanie (obraz + dźwięk)
    def _stop_media(self) -> None:
        self._gen += 1
        self._wav = None
        if self.player:
            self.player.stop()
        if winsound:
            try:
                winsound.PlaySound(None, winsound.SND_PURGE)
            except Exception:                                    # noqa: BLE001
                pass

    def _play(self, start: float) -> None:
        ff = cl.ffmpeg_exe()
        if not ff or not self.cur:
            return
        self._stop_media()
        gen = self._gen
        src = self.cur
        self._playing = True
        self.pos = start
        self.play_btn.configure(text="❚❚")
        tr, mu = self._mix()
        want_audio = bool(winsound and self.sound_sw.get() and (tr or mu))
        if not want_audio:
            self._start_video(start, gen, None)
            return
        wav = self._tmp / f"p{gen}.wav" if self._tmp else None
        end = min(self.dur or PREVIEW_MAX, start + PREVIEW_MAX)

        def work():
            return cl.preview_wav(ff, src, start, end, tr, mu, wav) if wav else None
        self.app.bg.run(work, lambda p: self._start_video(start, gen, p), lambda e: self._start_video(start, gen, None))

    def _start_video(self, start: float, gen: int, wav: Optional[Path]) -> None:
        ff = cl.ffmpeg_exe()
        if gen != self._gen or not self.cur or not ff:
            return
        self._wav = wav
        self.player = cl.FramePlayer(ff, self.cur, 720, self._on_frame, 24)
        self.player.play(start, on_end=lambda: self.app.bg.call(self._ended))

    def _ended(self) -> None:
        self._playing = False
        self.play_btn.configure(text="▶")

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
                if self._wav and winsound:                      # dźwięk startuje razem z pierwszą klatką - zgrane z obrazem
                    p, self._wav = self._wav, None
                    try:
                        winsound.PlaySound(str(p), winsound.SND_FILENAME | winsound.SND_ASYNC)
                    except Exception:                           # noqa: BLE001
                        log.debug("PlaySound", exc_info=True)
                self.pos = t
                self.timeline.set_pos(t)
                self.tlabel.configure(text=f"{fmt(t)} / {fmt(self.dur)}")
                if self._playing and t >= self.mark_b - 0.02 and self.mark_b < self.dur - 0.05:      # zaznaczenie się skończyło
                    self._stop_media()
                    self._ended()
            self.after(33, self._tick)
        except tk.TclError:
            pass

    def _toggle_play(self) -> None:
        if not self.cur:
            return
        if self._playing:
            self._stop_media()
            self._ended()
        else:
            self._play(self.mark_a if self.pos >= self.mark_b - 0.3 or self.pos < self.mark_a else self.pos)

    def _jump(self, d: float) -> None:
        self._play(max(0.0, min(self.dur - 0.2, self.pos + d)))

    def _seek(self, t: float) -> None:
        self._play(t)

    # ------------------------------------------------------------------ zaznaczenie / eksport
    def _range_changed(self, a: float, b: float) -> None:
        self.mark_a, self.mark_b = a, b
        self._range_label()

    def _mark(self, which: str) -> None:
        if which == "a":
            self.mark_a = max(0.0, min(self.pos, self.mark_b - 0.3))
        else:
            self.mark_b = min(self.dur, max(self.pos, self.mark_a + 0.3))
        self.timeline.set(self.dur, self.mark_a, self.mark_b, self.pos)
        self._range_label()

    def _range_label(self) -> None:
        self.range_lbl.configure(text=f"Fragment: {fmt(self.mark_a)} – {fmt(self.mark_b)}  ({max(0, self.mark_b - self.mark_a):.0f} s)")

    def _export(self) -> None:
        ff, src = cl.ffmpeg_exe(), self.cur
        if not ff or not src:
            return
        gif = self.o_fmt.get() == "GIF"
        out = cl.new_clip_path("Fragment").with_suffix(".gif" if gif else ".mp4")
        a, b = self.mark_a, self.mark_b
        cfg = self.get_cfg()
        kw = dict(speed=SPEEDS[self.o_speed.get()], height=EXPORT_RES[self.o_res.get()], fmt="gif" if gif else "mp4",
                  exact=bool(self.exact.get()), quality=cfg["quality"])
        changed = self._changed() and not gif
        if changed:
            kw["tracks"], kw["music"] = self._mix()
        codec = cfg["codec"]
        self.app.toast.show("Eksportuję…", "info")

        def work():
            plain = kw["speed"] == 1.0 and not kw["height"] and not kw["exact"] and not gif and not changed
            kw["enc"] = "libx264" if plain else cl.detect_encoder(ff, codec)
            return cl.export(ff, src, out, a, b, **kw)
        self.app.bg.run(work, lambda p: (self.app.toast.show("Zapisano: " + p.name, "ok"), self.on_changed()),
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
        self._stop_media()                         # Windows nie pozwala zmienić nazwy pliku, który właśnie odtwarzamy
        self._ended()
        try:
            old = self.cur.name
            new = cl.rename_clip(self.cur, name)
        except RuntimeError as e:
            self.app.toast.show(str(e), "warn")
            return
        self.cur = new
        self.vtitle.configure(text=new.name)
        self.on_renamed(old, new)
