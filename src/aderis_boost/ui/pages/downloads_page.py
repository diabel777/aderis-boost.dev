"""Pobrane: tylko dziennik pobrań - co, kiedy i skąd zostało pobrane lub zapisane. Bez przycisków, które cokolwiek otwierają."""
from __future__ import annotations

import time

import customtkinter as ctk

from ... import downloadlog
from .. import widgets as w
from ..app import Page
from ..theme import c


def _fmt(n: int) -> str:
    if not n:
        return ""
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{max(1, n // 1024)} KB"


class DownloadsPage(Page):
    title = "Pobrane"
    subtitle = "Dziennik pobrań: co zostało pobrane lub zapisane i kiedy. To tylko historia - nic tu nie trzeba robić."

    def __init__(self, master, app):
        super().__init__(master, app)
        bar = ctk.CTkFrame(self, fg_color="transparent", height=1)
        bar.pack(fill="x", pady=(0, 8))
        self.count = w.label(bar, "", "small", c.muted)
        self.count.pack(side="left")
        w.button(bar, "Wyczyść dziennik", self._clear, "ghost", height=30, width=150).pack(side="right")
        self.body = w.scroll_frame(self)
        self.body.pack(fill="both", expand=True)
        self._fill()

    def on_show(self) -> None:
        self._fill()

    def _fill(self) -> None:
        for ch in self.body.winfo_children():
            ch.destroy()
        items = downloadlog.entries()
        self.count.configure(text=f"Wpisów: {len(items)}")
        if not items:
            card = w.card(self.body)
            card.pack(fill="x")
            w.label(card, "Na razie pusto. Wpisy pojawią się, gdy aplikacja pobierze aktualizację, zapisze raport albo wyśle kopię do chmury.",
                    "body", c.muted, wraplength=700).pack(fill="x", padx=22, pady=20)
            return
        card = w.card(self.body)
        card.pack(fill="x", pady=(0, 16))
        for it in items:
            r = ctk.CTkFrame(card, fg_color="transparent", height=1)
            r.pack(fill="x", padx=18, pady=(8, 0))
            ok = it.get("ok", True)
            w.label(r, time.strftime("%d.%m.%Y  %H:%M", time.localtime(it.get("t") or 0)), "small", c.muted, width=130).pack(side="left")
            w.badge(r, downloadlog.KINDS.get(it.get("kind"), "Pobranie"), c.accent if ok else c.danger).pack(side="left", padx=(0, 10))
            w.label(r, str(it.get("title", "")), "body", c.text if ok else c.danger, "bold").pack(side="left")
            where = it.get("where")
            if where:
                w.label(r, where, "small", c.accent2).pack(side="right", padx=(8, 0))
            sz = _fmt(int(it.get("size") or 0))
            if sz:
                w.label(r, sz, "small", c.muted).pack(side="right")
            if it.get("detail"):
                w.label(card, str(it["detail"]), "small", c.muted, wraplength=760).pack(fill="x", padx=170, pady=(0, 0))
        ctk.CTkFrame(card, fg_color="transparent", height=10).pack()

    def _clear(self) -> None:
        if w.confirm(self, "Wyczyść dziennik", "Usunąć całą historię pobrań? Same pliki i kopie zostają nietknięte.", "Wyczyść", danger=True):
            downloadlog.clear()
            self._fill()
