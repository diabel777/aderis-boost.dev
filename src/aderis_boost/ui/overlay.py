"""Potwierdzenie zapisu klipu: krótki dźwięk + mała nakładka na wierzchu ekranu (bez kradzenia klawiatury i bez klikania).
Nakładka działa nad grami w trybie okna/okna bez ramek; w prawdziwym pełnym ekranie Windows jej nie pokaże - wtedy zostaje dźwięk."""
from __future__ import annotations

import os
import threading
import tkinter as tk

from .theme import c


def beep(kind: str = "ok") -> None:
    if os.name != "nt":
        return

    def run():
        try:
            import winsound
            for f, ms in ((((1175, 70), (1568, 90)) if kind == "ok" else ((440, 160),))):
                winsound.Beep(f, ms)
        except Exception:
            pass
    threading.Thread(target=run, daemon=True).start()


class Overlay(tk.Toplevel):
    def __init__(self, root, text: str, kind: str = "ok", ms: int = 2400):
        super().__init__(root)
        self.overrideredirect(True)
        try:
            self.attributes("-topmost", True)
            self.attributes("-alpha", 0.94)
        except tk.TclError:
            pass
        col = {"ok": "#34d17a", "warn": "#ffb020", "err": "#ff5a52", "info": "#5aa9ff"}.get(kind, "#34d17a")
        frame = tk.Frame(self, bg="#14161b", highlightbackground=col, highlightthickness=2)
        frame.pack()
        tk.Label(frame, text="●", fg=col, bg="#14161b", font=("Segoe UI", 14, "bold")).pack(side="left", padx=(14, 6), pady=10)
        tk.Label(frame, text=text, fg="#ffffff", bg="#14161b", font=("Segoe UI", 12, "bold")).pack(side="left", padx=(0, 18), pady=10)
        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        self.geometry(f"+{(self.winfo_screenwidth() - w) // 2}+{40}")
        if os.name == "nt":
            try:
                import ctypes
                hwnd = ctypes.windll.user32.GetParent(self.winfo_id()) or self.winfo_id()
                GWL_EXSTYLE = -20
                ex = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                # LAYERED | TRANSPARENT (klikanie „przez” okno) | NOACTIVATE | TOOLWINDOW
                ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | 0x80000 | 0x20 | 0x08000000 | 0x80)
            except Exception:
                pass
        self.after(ms, self._bye)

    def _bye(self) -> None:
        try:
            self.destroy()
        except tk.TclError:
            pass


def notify(root, text: str, kind: str = "ok", sound: bool = True, overlay: bool = True) -> None:
    """Wywołać z wątku UI (np. przez app.bg.call)."""
    if sound:
        beep("ok" if kind in ("ok", "info") else "err")
    if overlay:
        try:
            Overlay(root, text, kind)
        except tk.TclError:
            pass
