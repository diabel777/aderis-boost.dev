"""Dysk: ile miejsca zajmują kopie i raporty, własny limit oraz porównanie z tym, co leży w chmurze."""
from __future__ import annotations

import customtkinter as ctk

from ... import cloud, disklimits, paths, snapshot, storage
from ...cleaner import fmt_bytes
from .. import widgets as w
from ..app import Page
from ..theme import c, font

ROWS = [
    ("backups", "Kopie programu", "Pełne kopie ustawień (Roblox, Windows, gry).", lambda: paths.backups_dir() / "Snapshots"),
    ("old_backups", "Starsze pliki Roblox", "Kopie plików Robloxa sprzed nowego systemu kopii.", lambda: paths.backups_dir()),
    ("reports", "Raporty", "Raporty testów internetu (HTML i tekst).", lambda: paths.reports_dir()),
    ("logs", "Dzienniki", "Pliki z historią działania aplikacji.", lambda: paths.logs_dir()),
    ("downloads", "Pobrane aktualizacje", "Tymczasowe pliki aktualizacji.", lambda: paths.downloads_dir()),
]


class DiskPage(Page):
    title = "Dysk"
    subtitle = "Co aplikacja trzyma na Twoim komputerze. Limit ustawiasz sam - po jego przekroczeniu znikają najstarsze kopie i raporty."

    def __init__(self, master, app):
        super().__init__(master, app)
        self.body = w.scroll_frame(self)
        self.body.pack(fill="both", expand=True)
        self.body.grid_columnconfigure(0, weight=1)
        self._busy = False

    def on_show(self) -> None:
        self.reload()

    def reload(self) -> None:
        if self._busy:
            return
        self._busy = True

        def work():
            u = disklimits.usage()
            snaps = len(snapshot.list_snapshots())
            reports = len([f for f in paths.reports_dir().glob("*.html")]) if paths.reports_dir().is_dir() else 0
            q = None
            if cloud.is_linked():
                try:
                    q = cloud.quota()
                except cloud.CloudError:
                    q = None
            return u, snaps, reports, q

        def done(res):
            self._busy = False
            self._render(*res)
        self.app.bg.run(work, done, lambda e: setattr(self, "_busy", False))

    def _render(self, u: dict, snaps: int, reports: int, q) -> None:
        for ch in self.body.winfo_children():
            ch.destroy()
        s = self.app.settings
        lim_mb = int(s.get("disk_limit_mb", disklimits.DEFAULT_LIMIT_MB) or 0)
        row = 0

        top = w.card(self.body)
        top.grid(row=row, column=0, sticky="ew", pady=(0, 12))
        row += 1
        w.label(top, "Zajęte na dysku", "small", c.muted, "bold").pack(fill="x", padx=22, pady=(18, 0))
        w.label(top, fmt_bytes(u["total"]) + (f"  z  {disklimits.limit_label(lim_mb)}" if lim_mb else ""), "big", c.text, "bold").pack(fill="x", padx=22)
        bar = w.progress(top)
        frac = min(1.0, u["total"] / (lim_mb * 1048576)) if lim_mb else 0.0
        bar.set(frac)
        bar.configure(progress_color=c.danger if frac > 0.9 else (c.warning if frac > 0.75 else c.accent))
        bar.pack(fill="x", padx=22, pady=(8, 4))
        _, right = w.setting_row(top, "Limit miejsca na dysku", "Gdy zajętość go przekroczy, aplikacja usuwa najstarsze kopie i raporty (zawsze zostają 2 ostatnie kopie).")
        labels = [disklimits.limit_label(m) for m in disklimits.LIMIT_CHOICES_MB]
        menu = w.option_menu(right, labels, command=self._set_limit, width=130)
        menu.set(disklimits.limit_label(lim_mb))
        menu.pack(side="left")
        w.button(top, "Zwolnij miejsce teraz", self._enforce, "primary", height=34, width=220).pack(anchor="w", padx=22, pady=(4, 18))

        card = w.card(self.body)
        card.grid(row=row, column=0, sticky="ew", pady=(0, 12))
        row += 1
        w.label(card, "Co zajmuje miejsce", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(16, 6))
        for key, title, desc, folder in ROWS:
            r = ctk.CTkFrame(card, fg_color="transparent")
            r.pack(fill="x", padx=22, pady=4)
            left = ctk.CTkFrame(r, fg_color="transparent")
            left.pack(side="left", fill="x", expand=True)
            w.label(left, title, "body", c.text, "bold").pack(fill="x")
            w.label(left, desc, "small", c.muted, wraplength=480).pack(fill="x")
            w.button(r, "Otwórz folder", lambda f=folder: self._open(f()), "ghost", height=30, width=120).pack(side="right")
            w.label(r, fmt_bytes(u.get(key, 0)), "body", c.accent2, "bold", width=90, anchor="e").pack(side="right", padx=8)
        ctk.CTkFrame(card, fg_color="transparent", height=10).pack()

        cmp_ = w.card(self.body)
        cmp_.grid(row=row, column=0, sticky="ew", pady=(0, 12))
        row += 1
        w.label(cmp_, "Dysk a chmura", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(16, 2))
        mode = storage.mode(s)
        w.label(cmp_, storage.mode_note(s), "small", c.muted, wraplength=720).pack(fill="x", padx=22, pady=(0, 8))
        tbl = ctk.CTkFrame(cmp_, fg_color="transparent")
        tbl.pack(fill="x", padx=22, pady=(0, 6))
        tbl.grid_columnconfigure(0, weight=1)
        for i, head in enumerate(("", "Na dysku", "W chmurze (stały limit)")):
            w.label(tbl, head, "small", c.muted, "bold").grid(row=0, column=i, sticky="w", padx=(0, 24))
        kinds = (q or {}).get("kinds") or {}

        def cl(kind, local=None):
            if q is None:
                return "po zalogowaniu" if not cloud.is_linked() else "brak danych"
            k = kinds.get(kind) or {}
            return f"{k.get('count', 0)} z {k.get('limit', '?')}"
        data = [("Kopie zapasowe", f"{snaps}  (limit zależy od miejsca)", cl("backup")),
                ("Raporty internetu", f"{reports}", cl("report")),
                ("Testy internetu", "zapisane razem z raportami", cl("speedtest"))]
        for i, (a, b, d) in enumerate(data, start=1):
            w.label(tbl, a, "body", c.text, "bold").grid(row=i, column=0, sticky="w", pady=3)
            w.label(tbl, b, "body", c.muted).grid(row=i, column=1, sticky="w", padx=(0, 24))
            w.label(tbl, d, "body", c.accent2).grid(row=i, column=2, sticky="w")
        w.label(cmp_, "Limity w chmurze są takie same dla każdego i stałe: 3 kopie, 6 testów, 6 raportów, 1 rozmowa i 1 zestaw ustawień. "
                      "Dostępne zawsze, bez względu na dysk.", "small", c.muted, wraplength=720).pack(fill="x", padx=22, pady=(4, 6))
        bar2 = w.storage_bar(cmp_, self.app, "Gdzie zapisywać nowe dane", on_change=self.reload)
        bar2.pack(fill="x", padx=22, pady=(4, 16))

    def _set_limit(self, label: str) -> None:
        for m in disklimits.LIMIT_CHOICES_MB:
            if disklimits.limit_label(m) == label:
                self.app.settings.set("disk_limit_mb", m)
                self.app.toast.show(f"Limit dysku: {label}.", "ok")
                self.reload()
                return

    def _enforce(self) -> None:
        lim = int(self.app.settings.get("disk_limit_mb", disklimits.DEFAULT_LIMIT_MB) or 0)
        if not lim:
            self.app.toast.show("Wybierz limit, aby aplikacja mogła zwalniać miejsce.", "warn")
            return

        def done(freed):
            self.app.toast.show(f"Zwolniono {fmt_bytes(freed)}." if freed else "Mieścisz się w limicie - nic nie trzeba usuwać.", "ok")
            self.reload()
        self.app.bg.run(lambda: disklimits.enforce(lim), done, lambda e: self.app.toast.show(f"Błąd: {e}", "err"))

    def _open(self, p) -> None:
        p.mkdir(parents=True, exist_ok=True)
        w.open_path(p)
