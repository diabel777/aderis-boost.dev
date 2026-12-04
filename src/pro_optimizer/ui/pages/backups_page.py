"""Kopie zapasowe: robią się same (dysk / chmura / oba). Każda pozycja jest podpisana: Dysk, Chmura albo Dysk + Chmura."""
from __future__ import annotations

import os
import shutil
import subprocess
import time
import tkinter as tk

import customtkinter as ctk

from ... import autobackup, backups, cloud, downloadlog, paths, roblox, snapshot, storage
from ...cleaner import fmt_bytes
from .. import theme, widgets as w
from ..app import Page
from ..theme import c, font


class BackupsPage(Page):
    title = "Kopie zapasowe"
    subtitle = "Zabezpieczają Twoje ustawienia i gry. Robią się same - Ty tylko wybierasz, czy mają leżeć na dysku, w chmurze, czy w obu miejscach."

    def __init__(self, master, app):
        super().__init__(master, app)
        self.sel = tk.StringVar(value="")
        self.items: dict[str, backups.BackupItem] = {}
        self.entries: list[dict] = []

        mk = w.card(self)
        mk.pack(fill="x", pady=(0, 12))
        w.label(mk, "Wszystko dzieje się automatycznie", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(18, 2))
        w.label(mk, "Kopia całego ustawienia (Roblox, Windows, gry, ten program) powstaje sama raz na tydzień i po każdym ważnym zapisie. "
                    "Nie musisz niczego wysyłać ani pobierać - aplikacja zrobi to za Ciebie.", "small", c.muted, wraplength=780).pack(fill="x", padx=22)
        self.bar = w.storage_bar(mk, app, "Gdzie trzymać kopie", on_change=self.reload_snapshots)
        self.bar.pack(fill="x", padx=22, pady=(10, 4))
        row = ctk.CTkFrame(mk, fg_color="transparent")
        row.pack(fill="x", padx=22, pady=(6, 16))
        self.mk_btn = w.button(row, "Zrób kopię teraz", self.create_now, "primary", width=170)
        self.mk_btn.pack(side="left")
        self.last_lbl = w.label(row, "", "small", c.muted)
        self.last_lbl.pack(side="left", padx=12)

        self.tabs = ctk.CTkSegmentedButton(self, values=["Kopie programu", "Starsze pliki Roblox"], command=self._tab,
                                           font=theme.font("body", "bold"), selected_color=c.accent,
                                           selected_hover_color=c.accent_hover, unselected_color=c.card,
                                           unselected_hover_color=c.card_hover, text_color=c.text)
        self.tabs.set("Kopie programu")
        self.tabs.pack(anchor="w", pady=(0, 8))

        self.snap_wrap = ctk.CTkFrame(self, fg_color="transparent")
        self.snap_wrap.pack(fill="both", expand=True)
        self.snap_list = w.scroll_frame(self.snap_wrap)
        self.snap_list.pack(fill="both", expand=True)
        self.snap_list.grid_columnconfigure(0, weight=1)

        self.old_wrap = ctk.CTkFrame(self, fg_color="transparent")
        bar = ctk.CTkFrame(self.old_wrap, fg_color="transparent")
        bar.pack(fill="x", pady=(0, 10))
        w.button(bar, "Przywróć zaznaczoną", self.restore, "primary", width=170).pack(side="left")
        w.button(bar, "Usuń", self.delete, "danger", width=90).pack(side="left", padx=8)
        w.button(bar, "Otwórz folder", self.open_folder, "ghost", width=130).pack(side="right")
        w.button(bar, "Odśwież", self.reload, "ghost", width=100).pack(side="right", padx=8)
        self.list = w.scroll_frame(self.old_wrap)
        self.list.pack(fill="both", expand=True)
        self.list.grid_columnconfigure(0, weight=1)
        self.empty = w.label(self.list, "Brak starszych kopii. Powstają przy zapisie profilu Robloxa.", "body", c.muted)

    def _tab(self, which: str) -> None:
        if which == "Kopie programu":
            self.old_wrap.pack_forget()
            self.snap_wrap.pack(fill="both", expand=True)
        else:
            self.snap_wrap.pack_forget()
            self.old_wrap.pack(fill="both", expand=True)
            self.reload()

    # ------------------------------------------------------------------ nowa kopia
    def create_now(self) -> None:
        self.mk_btn.configure(state="disabled", text="Robię kopię…")

        def done(res):
            self.mk_btn.configure(state="normal", text="Zrób kopię teraz")
            where = storage.where_label(res["disk"], res["cloud"])
            if res["error"]:
                self.app.toast.show(f"Kopia zapisana ({where}). Chmura: {res['error']}", "warn", 7000)
            else:
                self.app.toast.show(f"Kopia gotowa - {where}.", "ok")
            self.reload_snapshots()

        def fail(e):
            self.mk_btn.configure(state="normal", text="Zrób kopię teraz")
            self.app.toast.show(f"Nie udało się utworzyć kopii: {e}", "err", 6500)
        self.app.bg.run(lambda: autobackup.create(self.app.settings, self.app.games, "Kopia"), done, fail)

    # ------------------------------------------------------------------ lista (dysk + chmura w jednym miejscu)
    def reload_snapshots(self) -> None:
        local = snapshot.list_snapshots()

        def fetch():
            return storage.index.get("backup", force=True)

        def done(items):
            self._draw_snapshots(local, items)
        self._draw_snapshots(local, None)
        self.bar.refresh()
        self.app.bg.run(fetch, done, lambda _e: None)

    def _merge(self, local, cloud_items) -> list[dict]:
        rows: list[dict] = []
        used: set[int] = set()
        for s in local:
            row = {"created": s.created, "label": s.label, "parts": s.parts, "size": s.size, "local": s, "cloud": None}
            for it in cloud_items or []:
                cr = (it.get("meta") or {}).get("created")
                if it.get("id") not in used and isinstance(cr, (int, float)) and abs(cr - s.created) < 3:
                    row["cloud"] = it
                    used.add(it["id"])
                    break
            rows.append(row)
        for it in cloud_items or []:
            if it.get("id") in used:
                continue
            m = it.get("meta") or {}
            rows.append({"created": float(m.get("created") or (it.get("created_at") or 0) / 1000), "label": m.get("label") or "",
                         "parts": [p for p in m.get("parts", []) if p in snapshot.PARTS], "size": int(it.get("size") or 0),
                         "local": None, "cloud": it})
        return sorted(rows, key=lambda r: r["created"], reverse=True)

    def _draw_snapshots(self, local, cloud_items) -> None:
        for ch in self.snap_list.winfo_children():
            ch.destroy()
        rows = self._merge(local, cloud_items)
        self.entries = rows
        if rows:
            self.last_lbl.configure(text="Ostatnia kopia: " + time.strftime("%d.%m.%Y %H:%M", time.localtime(rows[0]["created"])))
        else:
            self.last_lbl.configure(text="")
        if not rows:
            w.label(self.snap_list, "Nie masz jeszcze żadnej kopii. Pierwsza powstanie sama - albo kliknij „Zrób kopię teraz”.", "body", c.muted
                    ).grid(row=0, column=0, sticky="w", padx=8, pady=12)
            return
        for i, r in enumerate(rows):
            row = ctk.CTkFrame(self.snap_list, corner_radius=12, fg_color=c.card, border_width=1, border_color=c.border)
            row.grid(row=i, column=0, sticky="ew", pady=3)
            row.grid_columnconfigure(0, weight=1)
            when = time.strftime("%d.%m.%Y  %H:%M", time.localtime(r["created"]))
            w.label(row, "Kopia zapasowa  •  " + when + (f"  •  {r['label']}" if r["label"] else ""), "body", c.text, "bold").grid(
                row=0, column=0, sticky="w", padx=16, pady=(12, 0))
            names = ", ".join(snapshot.PARTS[p][0] for p in r["parts"])
            w.label(row, f"{names}  •  {fmt_bytes(r['size'])}", "small", c.muted, wraplength=480).grid(
                row=1, column=0, sticky="w", padx=16, pady=(0, 12))
            col = 1
            if r["local"]:
                w.badge(row, storage.LABEL_DISK, c.accent2).grid(row=0, column=col, rowspan=2, padx=3)
                col += 1
            if r["cloud"]:
                w.badge(row, storage.LABEL_CLOUD, c.accent).grid(row=0, column=col, rowspan=2, padx=3)
                col += 1
            w.button(row, "Przywróć…", lambda rr=r: self.restore_entry(rr), "primary", height=32, width=110).grid(
                row=0, column=col, rowspan=2, padx=(8, 4))
            w.button(row, "Usuń", lambda rr=r: self.delete_entry(rr), "ghost", height=32, width=70).grid(
                row=0, column=col + 1, rowspan=2, padx=(0, 14))

    # ------------------------------------------------------------------ przywracanie / usuwanie
    def restore_entry(self, r: dict) -> None:
        if r["local"]:
            self.restore_snapshot(r["local"], None)
            return
        self.app.toast.show("Pobieram kopię z chmury…", "info")       # tylko chmura: pobieranie dzieje się samo

        def done(res):
            s, tmp = res
            self.restore_snapshot(s, tmp)
        self.app.bg.run(lambda: autobackup.fetch_cloud(int(r["cloud"]["id"])), done,
                        lambda e: self.app.toast.show(str(e), "err", 7000))

    def restore_snapshot(self, s, tmp=None) -> None:
        top = ctk.CTkToplevel(self)
        top.title("Przywróć kopię")
        top.configure(fg_color=c.bg)
        top.resizable(False, False)
        top.transient(self.winfo_toplevel())
        box = w.card(top)
        box.pack(fill="both", expand=True, padx=14, pady=14)
        w.label(box, "Co przywrócić?", "heading", c.text, "bold").pack(fill="x", padx=20, pady=(18, 4))
        w.label(box, "Obecne ustawienia z zaznaczonych części zostaną zastąpione tymi z kopii.", "small", c.muted,
                wraplength=380).pack(fill="x", padx=20, pady=(0, 8))
        vars_ = {}
        for p in s.parts:
            vars_[p] = tk.BooleanVar(value=True)
            w.checkbox(box, snapshot.PARTS[p][0], vars_[p]).pack(anchor="w", padx=22, pady=3)
        btns = ctk.CTkFrame(box, fg_color="transparent")
        btns.pack(fill="x", padx=20, pady=(14, 18))

        def close():
            top.destroy()
            autobackup.cleanup(tmp)

        def go():
            chosen = [p for p, v in vars_.items() if v.get()]
            top.destroy()
            self._do_restore(s, chosen, tmp)

        w.button(btns, "Przywróć", go, "primary", width=110).pack(side="right", padx=(8, 0))
        w.button(btns, "Anuluj", close, "ghost", width=100).pack(side="right")
        top.protocol("WM_DELETE_WINDOW", close)
        top.update_idletasks()
        top.geometry(f"440x{box.winfo_reqheight() + 32}+{self.winfo_rootx() + 200}+{self.winfo_rooty() + 160}")
        try:
            top.wait_visibility()
            top.grab_set()
        except Exception:
            pass

    def _do_restore(self, s, parts, tmp=None) -> None:
        if not parts:
            autobackup.cleanup(tmp)
            return
        inst = roblox.find_installs()
        targets = {k: (v.settings_path if v else None) for k, v in inst.items()}

        def done(msgs):
            autobackup.cleanup(tmp)
            if "roblox" in parts:
                prof = dict(self.app.settings.get("roblox_profile"))
                prof["targets"] = []          # żeby auto-przywracanie nie nadpisało właśnie przywróconych ustawień
                self.app.settings.set("roblox_profile", prof)
            self.app.toast.show(" ".join(msgs), "ok", 7000)

        def fail(e):
            autobackup.cleanup(tmp)
            self.app.toast.show(str(e), "err", 8000)
        self.app.bg.run(lambda: snapshot.restore(s, parts, roblox_targets=targets), done, fail)

    def delete_entry(self, r: dict) -> None:
        where = storage.where_label(bool(r["local"]), bool(r["cloud"]))
        if not w.confirm(self, "Usuń kopię", f"Trwale usunąć tę kopię zapasową?\nZostanie usunięta z: {where}.", "Usuń", danger=True):
            return
        if r["local"]:
            snapshot.delete(r["local"])
        if r["cloud"]:
            it = r["cloud"]

            def work():
                cloud.delete_item(int(it["id"]))
                storage.index.invalidate("backup")
            self.app.bg.run(work, lambda _r: self.reload_snapshots(), lambda e: self.app.toast.show(str(e), "err", 6000))
        self.reload_snapshots()

    def on_show(self) -> None:
        self.bar.refresh()
        self.reload_snapshots()
        self.reload()

    def reload(self) -> None:
        for ch in self.list.winfo_children():
            if ch is not self.empty:
                ch.destroy()
        self.items = {b.name: b for b in backups.list_backups()}
        if not self.items:
            self.empty.grid(row=0, column=0, sticky="w", padx=8, pady=12)
            return
        self.empty.grid_forget()
        kinds = {"player": "Roblox Player", "studio": "Roblox Studio", "registry": "Rejestr"}
        for i, b in enumerate(self.items.values()):
            row = ctk.CTkFrame(self.list, corner_radius=12, fg_color=c.card, border_width=1, border_color=c.border)
            row.grid(row=i, column=0, sticky="ew", pady=3)
            row.grid_columnconfigure(1, weight=1)
            ctk.CTkRadioButton(row, text="", variable=self.sel, value=b.name, width=24, fg_color=c.accent,
                               hover_color=c.accent_hover, border_color=c.muted).grid(row=0, column=0, rowspan=2, padx=(14, 0), pady=12)
            w.label(row, b.name, "body", c.text, "bold").grid(row=0, column=1, sticky="w", pady=(10, 0))
            w.label(row, time.strftime("%d.%m.%Y  %H:%M:%S", time.localtime(b.mtime)) + f"  •  {fmt_bytes(b.size)}",
                    "small", c.muted).grid(row=1, column=1, sticky="w", pady=(0, 10))
            w.badge(row, kinds.get(b.kind, b.kind), c.accent2).grid(row=0, column=2, rowspan=2, padx=(16, 4))
            w.badge(row, storage.LABEL_DISK, c.accent).grid(row=0, column=3, rowspan=2, padx=(0, 16))

    def _current(self):
        return self.items.get(self.sel.get())

    def restore(self) -> None:
        b = self._current()
        if not b:
            self.app.toast.show("Zaznacz kopię z listy.", "warn")
            return
        target = None
        if b.kind in ("player", "studio"):
            inst = roblox.find_installs().get(b.kind)
            target = inst.settings_path if inst else None
        if not w.confirm(self, "Przywróć kopię", f"Przywrócić „{b.name}”?\nObecne ustawienia zostaną zastąpione.", "Przywróć"):
            return
        try:
            msg = backups.restore(b, target)
            if b.kind in ("player", "studio"):   # żeby auto-przywracanie nie nadpisało właśnie przywróconej kopii
                prof = dict(self.app.settings.get("roblox_profile"))
                prof["targets"] = [t for t in prof.get("targets", []) if t != b.kind]
                self.app.settings.set("roblox_profile", prof)
            self.app.toast.show(msg, "ok", 5500)
        except Exception as e:
            self.app.toast.show(f"Nie udało się przywrócić: {e}", "err", 6500)

    def delete(self) -> None:
        b = self._current()
        if not b:
            self.app.toast.show("Zaznacz kopię z listy.", "warn")
            return
        if w.confirm(self, "Usuń kopię", f"Trwale usunąć „{b.name}”?", "Usuń", danger=True):
            backups.delete_backup(b)
            self.sel.set("")
            self.reload()

    def open_folder(self) -> None:
        d = paths.backups_dir()
        d.mkdir(parents=True, exist_ok=True)
        try:
            if os.name == "nt":
                os.startfile(str(d))      # noqa: S606
            else:
                subprocess.Popen(["xdg-open", str(d)])
        except Exception:
            self.app.toast.show(str(d), "info")
