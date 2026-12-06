"""Chmura: wszystko, co aplikacja zapisała na Twoim koncie Aderis - z podglądem, pobieraniem, usuwaniem i udostępnianiem raportów."""
from __future__ import annotations

import json
import logging
import time
import tkinter.filedialog as fd
from pathlib import Path

import customtkinter as ctk

from ... import cloud, openfile, paths, storage
from ...cleaner import fmt_bytes
from .. import widgets as w
from ..app import Page
from ..theme import c

log = logging.getLogger(__name__)

SECTIONS = [
    ("backup", "Kopie zapasowe", "Pełne kopie Twoich ustawień. Przywracasz je w zakładce Kopie zapasowe."),
    ("report", "Raporty internetu", "Pełne raporty z testów. Możesz je otworzyć, pobrać albo udostępnić linkiem."),
    ("speedtest", "Testy internetu", "Same wyniki testów (prędkość, ping)."),
    ("chat", "Rozmowa z asystentem", "Ostatnia rozmowa z asystentem AI."),
    ("settings", "Ustawienia", "Zsynchronizowane ustawienia aplikacji."),
]


def _when(ms) -> str:
    try:
        return time.strftime("%d.%m.%Y  %H:%M", time.localtime(float(ms) / 1000))
    except (TypeError, ValueError, OSError):
        return ""


class CloudPage(Page):
    title = "Chmura"
    subtitle = "Twoje dane na koncie Aderis. Każdy użytkownik ma tu własny, stały limit - niezależny od miejsca na dysku."

    def __init__(self, master, app):
        super().__init__(master, app)
        self.body = w.scroll_frame(self)
        self.body.pack(fill="both", expand=True)
        self.body.grid_columnconfigure(0, weight=1)
        self.busy = False
        self._render_loading()

    def on_show(self) -> None:
        self.reload()

    # ------------------------------------------------------------------ dane
    def reload(self) -> None:
        if not cloud.is_linked():
            self._render_login()
            return
        if self.busy:
            return
        self.busy = True

        def work():
            items = {k: storage.index.get(k, force=True) for k, _t, _d in SECTIONS}
            try:
                quota = cloud.quota()
            except cloud.CloudError as e:
                quota = {"error": str(e), "kinds": {}, "total_bytes": 0, "shares": {"used": 0, "limit": 3}}
            try:
                shares = cloud.shares()
            except cloud.CloudError:
                shares = []
            return items, quota, shares

        def done(res):
            self.busy = False
            self._render(*res)

        def fail(e):
            self.busy = False
            self._render_error(str(e))
        self.app.bg.run(work, done, fail)

    def _clear(self) -> None:
        for ch in self.body.winfo_children():
            ch.destroy()

    def _render_loading(self) -> None:
        self._clear()
        w.label(self.body, "Wczytuję dane z chmury…", "body", c.muted).grid(row=0, column=0, sticky="w", padx=6, pady=10)

    def _render_login(self) -> None:
        self._clear()
        card = w.card(self.body)
        card.grid(row=0, column=0, sticky="ew")
        w.label(card, "Nie jesteś zalogowany", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(20, 4))
        w.label(card, "Chmura jest darmowa i wymaga konta Aderis. Zaloguj się w Ustawieniach → Konto Aderis, a Twoje kopie i raporty "
                      "pojawią się tutaj.", "body", c.muted, wraplength=700).pack(fill="x", padx=22)
        w.button(card, "Przejdź do Ustawień", lambda: self.app.show_page("settings"), "primary", width=200).pack(anchor="w", padx=22, pady=(14, 20))

    def _render_error(self, msg: str) -> None:
        self._clear()
        card = w.card(self.body)
        card.grid(row=0, column=0, sticky="ew")
        w.label(card, "Nie udało się wczytać chmury", "heading", c.danger, "bold").pack(fill="x", padx=22, pady=(20, 4))
        w.label(card, msg, "body", c.muted, wraplength=700).pack(fill="x", padx=22)
        w.button(card, "Spróbuj ponownie", self.reload, "primary", width=170).pack(anchor="w", padx=22, pady=(14, 20))

    # ------------------------------------------------------------------ widok
    def _render(self, items: dict, quota: dict, shares: list) -> None:
        self._clear()
        row = 0
        top = w.card(self.body)
        top.grid(row=row, column=0, sticky="ew", pady=(0, 12))
        row += 1
        acc = cloud.load_account() or {}
        w.label(top, f"Konto: {acc.get('nick', '')}", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(18, 2))
        tot = int(quota.get("total_bytes") or 0)
        sh = quota.get("shares") or {"used": 0, "limit": 3}
        w.label(top, f"Zajęte w chmurze: {fmt_bytes(tot)}   •   Udostępnione linki: {sh.get('used', 0)} z {sh.get('limit', 3)}",
                "body", c.muted).pack(fill="x", padx=22)
        if quota.get("error"):
            w.label(top, "Nie udało się pobrać limitów: " + quota["error"], "small", c.warning, wraplength=700).pack(fill="x", padx=22)
        bar = w.storage_bar(top, self.app, "Gdzie zapisywać nowe dane", on_change=None)
        bar.pack(fill="x", padx=22, pady=(10, 16))

        for kind, title, desc in SECTIONS:
            lst = items.get(kind) or []
            q = (quota.get("kinds") or {}).get(kind) or {}
            lim = q.get("limit")
            card = w.card(self.body)
            card.grid(row=row, column=0, sticky="ew", pady=(0, 12))
            row += 1
            head = ctk.CTkFrame(card, fg_color="transparent")
            head.pack(fill="x", padx=22, pady=(16, 0))
            w.label(head, title, "heading", c.text, "bold").pack(side="left")
            w.badge(head, f"{len(lst)} / {lim}" if lim else str(len(lst)), c.accent).pack(side="left", padx=10)
            w.label(card, desc, "small", c.muted, wraplength=720).pack(fill="x", padx=22, pady=(0, 6))
            if not lst:
                w.label(card, "Pusto.", "small", c.muted).pack(fill="x", padx=22, pady=(0, 14))
                continue
            for it in lst:
                self._item_row(card, kind, it, shares)
            ctk.CTkFrame(card, fg_color="transparent", height=10).pack()

        if shares:
            card = w.card(self.body)
            card.grid(row=row, column=0, sticky="ew", pady=(0, 12))
            w.label(card, "Udostępnione raporty", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(16, 2))
            w.label(card, "Każdy, kto ma link, widzi ten raport (tylko do odczytu). Cofnij link, a przestanie działać.", "small", c.muted,
                    wraplength=720).pack(fill="x", padx=22, pady=(0, 6))
            for s in shares:
                r = ctk.CTkFrame(card, fg_color="transparent")
                r.pack(fill="x", padx=22, pady=4)
                w.label(r, str(s.get("name", "Raport")), "body", c.text, "bold").pack(side="left")
                w.label(r, _when(s.get("created_at")), "small", c.muted).pack(side="left", padx=10)
                w.button(r, "Cofnij", lambda sid=s["id"]: self._unshare(sid), "danger", height=30, width=80).pack(side="right")
                w.button(r, "Kopiuj link", lambda t=s["token"]: self._copy(f"{cloud.CLOUD_BASE}/s/{t}"), "ghost", height=30, width=110).pack(side="right", padx=6)
            ctk.CTkFrame(card, fg_color="transparent", height=10).pack()

    def _item_row(self, card, kind: str, it: dict, shares: list) -> None:
        r = ctk.CTkFrame(card, fg_color="transparent")
        r.pack(fill="x", padx=22, pady=3)
        w.label(r, str(it.get("name", "")), "body", c.text, "bold").pack(side="left")
        w.label(r, f"{_when(it.get('created_at'))}   {fmt_bytes(int(it.get('size') or 0))}", "small", c.muted).pack(side="left", padx=10)
        iid = int(it["id"])
        w.button(r, "Usuń", lambda: self._delete(iid, str(it.get("name", ""))), "danger", height=30, width=70).pack(side="right")
        w.button(r, "Pobierz", lambda: self._download(kind, it), "ghost", height=30, width=90).pack(side="right", padx=6)
        if kind == "report":
            on = any(int(s.get("item_id", 0)) == iid for s in shares)
            w.button(r, "Link ✓" if on else "Udostępnij", lambda: self._share(iid), "ghost", height=30, width=100).pack(side="right")
            w.button(r, "Otwórz", lambda: self._open_report(iid), "primary", height=30, width=80).pack(side="right", padx=6)

    # ------------------------------------------------------------------ akcje
    def _copy(self, text: str) -> None:
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.app.toast.show("Link skopiowany do schowka.", "ok")
        except Exception:
            self.app.toast.show(text, "info", 9000)

    def _open_report(self, iid: int) -> None:
        def work():
            rep = cloud.get_report(iid)
            d = paths.reports_dir() / "_z_chmury"
            d.mkdir(parents=True, exist_ok=True)
            f = d / f"raport-{iid}.html"
            f.write_text(rep["html"] or "<pre>" + rep["txt"].replace("<", "&lt;") + "</pre>", encoding="utf-8")
            return f
        self.app.bg.run(work, lambda f: self._open(f), lambda e: self.app.toast.show(f"Nie udało się otworzyć: {e}", "err"))

    def _open(self, f: Path) -> None:
        ok, msg = openfile.open_path(f)
        if not ok or msg:
            self.app.toast.show(msg, "err" if not ok else "warn", 6000)

    def _download(self, kind: str, it: dict) -> None:
        iid = int(it["id"])
        name = "".join(ch for ch in str(it.get("name", kind)) if ch.isalnum() or ch in " -_.")[:60].strip() or kind
        if kind == "backup":
            dest = fd.askdirectory(title="Gdzie zapisać kopię z chmury?")
            if not dest:
                return
            target = Path(dest) / name.replace(" ", "_")
            self.app.bg.run(lambda: (cloud.unpack_to(cloud.get_item(iid)["data"], target), target)[1],
                            lambda t: (self.app.toast.show(f"Kopia pobrana do: {t}", "ok", 6000), self._log("Kopia zapasowa", name, "Chmura")),
                            lambda e: self.app.toast.show(f"Nie udało się pobrać: {e}", "err"))
            return
        if kind == "report":
            f = fd.asksaveasfilename(title="Zapisz raport", defaultextension=".html", initialfile=name + ".html",
                                     filetypes=[("Raport HTML", "*.html"), ("Tekst", "*.txt")])
            if not f:
                return

            def work():
                rep = cloud.get_report(iid)
                Path(f).write_text(rep["txt"] if f.lower().endswith(".txt") else rep["html"], encoding="utf-8")
            self.app.bg.run(work, lambda _r: (self.app.toast.show("Raport zapisany.", "ok"), self._log("Raport", name, "Chmura")),
                            lambda e: self.app.toast.show(f"Nie udało się pobrać: {e}", "err"))
            return
        f = fd.asksaveasfilename(title="Zapisz plik", defaultextension=".json", initialfile=name + ".json", filetypes=[("JSON", "*.json")])
        if not f:
            return

        def work2():
            data = cloud.get_item(iid).get("data", "")
            try:
                data = json.dumps(json.loads(data), ensure_ascii=False, indent=2)
            except ValueError:
                pass
            Path(f).write_text(data, encoding="utf-8")
        self.app.bg.run(work2, lambda _r: (self.app.toast.show("Plik zapisany.", "ok"), self._log("Chmura", name, "Chmura")),
                        lambda e: self.app.toast.show(f"Nie udało się pobrać: {e}", "err"))

    def _log(self, kind_label: str, name: str, where: str) -> None:
        from ... import downloadlog
        downloadlog.add("cloud", f"{kind_label} pobrany z chmury", name, where)

    def _delete(self, iid: int, name: str) -> None:
        if not w.confirm(self, "Usuń z chmury", f"Usunąć „{name}” z chmury? Tego nie można cofnąć.", "Usuń", danger=True):
            return

        def work():
            cloud.delete_item(iid)
            storage.index.invalidate()
        self.app.bg.run(work, lambda _r: self.reload(), lambda e: self.app.toast.show(f"Nie udało się usunąć: {e}", "err"))

    def _share(self, iid: int) -> None:
        def done(res):
            self._copy(res["url"])
            self.app.toast.show(f"Link skopiowany ({res['used']} z {res['limit']} udostępnień).", "ok", 5000)
            self.reload()
        self.app.bg.run(lambda: cloud.share_report(iid), done, lambda e: self.app.toast.show(str(e), "warn", 7000))

    def _unshare(self, sid: int) -> None:
        self.app.bg.run(lambda: cloud.unshare(sid), lambda _r: self.reload(), lambda e: self.app.toast.show(str(e), "err"))
