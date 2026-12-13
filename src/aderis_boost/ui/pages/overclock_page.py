"""Podkręcanie: bezpieczne, odwracalne, bez własnych sterowników."""
from __future__ import annotations

import ctypes  # noqa: F401
import logging
import tkinter as tk

import customtkinter as ctk

from ... import benchmark as bm, overclock as oc, winsys
from .. import widgets as w
from ..app import Page
from ..theme import c

log = logging.getLogger(__name__)


class OverclockPage(Page):
    title = "Podkręcanie"
    subtitle = "Bezpieczne zwiększanie wydajności: karta graficzna, procesor i pamięć RAM. Wszystko da się cofnąć jednym przyciskiem."

    def __init__(self, master, app):
        super().__init__(master, app)
        self.body = w.scroll_frame(self)
        self.body.pack(fill="both", expand=True)
        self.st = None
        self.cpu_backup = dict(self.app.settings.get("oc_cpu_backup") or {})
        self._build()
        self.on_show()

    def _msg(self, lbl, text: str, ok: bool = True) -> None:
        lbl.configure(text=text, text_color=c.success if ok else c.danger)

    def _build(self) -> None:
        b = self.body
        top = w.card(b)
        top.pack(fill="x")
        w.label(top, "Jak to działa i dlaczego jest bezpiecznie", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(18, 2))
        w.label(top, "Używamy tylko tego, co daje sam Windows i oficjalna biblioteka NVIDIA - żadnych własnych sterowników, więc anty-cheaty "
                "w grach tego nie ruszają. Zmiany karty znikają po restarcie komputera, a zakresy mają twarde limity. Zmieniaj po trochu i "
                "po każdej zmianie sprawdź grę albo zrób benchmark. Zawieszenie albo artefakty = wróć do domyślnych.",
                "small", c.muted, wraplength=740).pack(fill="x", padx=22, pady=(0, 14))
        self.admin_row = ctk.CTkFrame(top, fg_color="transparent")
        self.admin_lbl = w.label(self.admin_row, "Do zmian na karcie potrzebne są uprawnienia administratora.", "small", c.warning)
        self.admin_lbl.pack(side="left")
        w.button(self.admin_row, "Uruchom jako administrator", self._elevate, "primary", height=30, width=210).pack(side="left", padx=10)

        # --- AUTO
        auto = w.card(b)
        auto.pack(fill="x", pady=(14, 0))
        w.label(auto, "Podkręć automatycznie", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(16, 0))
        w.label(auto, "Jedno kliknięcie. Aderis sam ustawia procesor na pełną wydajność i delikatnie podkręca kartę NVIDIA (jeśli ją masz), "
                "pilnuje temperatury i w razie problemu sam cofa zmiany. Prawdziwe podkręcanie procesora i RAM wymaga BIOS-u - "
                "tego świadomie nie robimy w aplikacji, bo grozi zawieszeniem komputera.", "small", c.muted, wraplength=740).pack(fill="x", padx=22, pady=(0, 8))
        arow = ctk.CTkFrame(auto, fg_color="transparent")
        arow.pack(fill="x", padx=22, pady=(0, 6))
        self.auto_btn = w.button(arow, "Podkręć automatycznie", self._auto, "primary", height=44, width=240)
        self.auto_btn.pack(side="left")
        w.button(arow, "Cofnij wszystko", self._auto_undo, "ghost", height=44, width=160).pack(side="left", padx=8)
        self.auto_msg = w.label(auto, "", "small", c.muted, wraplength=740)
        self.auto_msg.pack(fill="x", padx=22, pady=(0, 6))
        self.auto_var = tk.BooleanVar(value=bool(self.app.settings.get("oc_auto_on_start", False)))
        w.switch(auto, "Ustawiaj to samo przy każdym starcie aplikacji (karta po restarcie wraca do domyślnych)",
                 self._auto_start_toggle, variable=self.auto_var).pack(fill="x", padx=22, pady=(0, 16))

        # --- GPU
        self.gpu = w.card(b)
        self.gpu.pack(fill="x", pady=(14, 0))
        self.gpu_title = w.label(self.gpu, "Karta graficzna", "heading", c.text, "bold")
        self.gpu_title.pack(fill="x", padx=22, pady=(16, 0))
        self.gpu_info = w.label(self.gpu, "", "small", c.muted, wraplength=740, justify="left")
        self.gpu_info.pack(fill="x", padx=22, pady=(0, 6))
        self.gpu_ctl = ctk.CTkFrame(self.gpu, fg_color="transparent", height=1)
        self.gpu_ctl.pack(fill="x")
        self.gpu_msg = w.label(self.gpu, "", "small", c.muted, wraplength=740)
        self.gpu_msg.pack(fill="x", padx=22, pady=(0, 14))

        # --- CPU
        cpu = w.card(b)
        cpu.pack(fill="x", pady=(14, 0))
        w.label(cpu, "Procesor", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(16, 0))
        w.label(cpu, "Bez zmiany mnożnika i napięć (to robi się w BIOS-ie): wymuszamy, żeby Windows nie ograniczał procesora - pełna częstotliwość od "
                "razu, agresywny boost i brak usypiania rdzeni. Mniej przycięć w grach, nieco większy pobór prądu.",
                "small", c.muted, wraplength=740).pack(fill="x", padx=22, pady=(0, 6))
        _, r = w.setting_row(cpu, "Tryb boost")
        self.boost = w.option_menu(r, list(oc.BOOST_MODES), None, width=190)
        self.boost.set("Agresywny")
        self.boost.pack()
        _, r = w.setting_row(cpu, "Minimalna wydajność procesora", "100% = procesor nigdy nie schodzi na niskie taktowanie.")
        self.minv = w.option_menu(r, ["5%", "50%", "100%"], None, width=120)
        self.minv.set("100%")
        self.minv.pack()
        _, r = w.setting_row(cpu, "Nie usypiaj rdzeni", "Wyłącza „parkowanie” rdzeni - mniej mikroprzycięć.")
        self.park = w.switch(r, "")
        self.park.select()
        self.park.pack()
        row = ctk.CTkFrame(cpu, fg_color="transparent")
        row.pack(fill="x", padx=22, pady=(8, 4))
        w.button(row, "Zastosuj", self._cpu_apply, "primary", height=38, width=130).pack(side="left")
        w.button(row, "Przywróć poprzednie", self._cpu_revert, "ghost", height=38, width=180).pack(side="left", padx=8)
        self.cpu_msg = w.label(cpu, "", "small", c.muted, wraplength=740)
        self.cpu_msg.pack(fill="x", padx=22, pady=(2, 4))
        self.cpu_note = w.label(cpu, "", "small", c.muted, wraplength=740, justify="left")
        self.cpu_note.pack(fill="x", padx=22, pady=(0, 14))

        # --- RAM
        ram = w.card(b)
        ram.pack(fill="x", pady=(14, 20))
        w.label(ram, "Pamięć RAM", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(16, 0))
        self.ram_lbl = w.label(ram, "Sprawdzam…", "body", c.text, wraplength=740, justify="left")
        self.ram_lbl.pack(fill="x", padx=22, pady=(2, 4))
        w.label(ram, "Prawdziwe podkręcanie pamięci (taktowanie, napięcia) robi się tylko w BIOS-ie - żaden program nie zrobi tego bezpiecznie "
                "bez własnego sterownika, więc tu go nie ma. Jak włączyć: uruchom ponownie komputer → klawisz Del/F2 → zakładka Ai Tweaker / "
                "OC / Memory → profil EXPO (AMD) lub XMP (Intel) → zapisz.", "small", c.muted, wraplength=740, justify="left").pack(fill="x", padx=22, pady=(0, 16))

    # ------------------------------------------------------------------ odświeżanie
    def on_show(self) -> None:
        def work():
            return oc.gpu_state(), bm.ram_modules(), oc.cpu_read() if winsys.IS_WINDOWS else {}, bm.system_info().get("cpu") or ""

        def done(res):
            self.st, mods, cur, self.cpu_name = res
            self._draw_gpu()
            v = oc.ram_verdict(mods)
            self.ram_lbl.configure(text=v["text"], text_color={"off": c.warning, "ok": c.success}.get(v["state"], c.muted))
            self._cpu_note(cur)
        self.app.bg.run(work, done, lambda e: None)

    def _cpu_note(self, cur: dict) -> None:
        name = getattr(self, "cpu_name", "")
        txt = ""
        if cur and any(v is not None for v in cur.values()):
            bits = []
            if cur.get("min") is not None:
                bits.append(f"minimum {cur['min']}%")
            if cur.get("max") is not None:
                bits.append(f"maksimum {cur['max']}%")
            if cur.get("boost") is not None:
                bits.append(f"boost: {oc.BOOST_NAMES.get(cur['boost'], cur['boost'])}")
            if cur.get("park") is not None:
                bits.append(f"min. aktywnych rdzeni {cur['park']}%")
            txt = ("Teraz ustawione: " + ", ".join(bits) + ".") if bits else ""
        if "X3D" in name.upper():
            txt += "\nProcesory X3D mają zablokowany mnożnik - dodatkowy zysk dają tu głównie ustawienia zasilania, a w BIOS-ie Curve Optimizer."
        self.cpu_note.configure(text=txt.strip())

    def _draw_gpu(self) -> None:
        for ch in self.gpu_ctl.winfo_children():
            ch.destroy()
        st = self.st
        if not st:
            self.gpu_info.configure(text="Nie wykryto karty NVIDIA ze sterownikiem. Dla kart AMD/Intel użyj ich własnych paneli (Adrenalin / Arc) - "
                                         "tam podkręcanie jest wbudowane i bezpieczne.")
            if winsys.IS_WINDOWS and not winsys.is_admin():
                self.admin_row.pack_forget()
            return
        self.gpu_title.configure(text=f"Karta graficzna - {st['name']}")
        info = []
        if st["limit_w"]:
            info.append(f"limit mocy {st['limit_w']:.0f} W (domyślny {st['default_w'] or st['limit_w']:.0f} W, zakres {st['min_w']:.0f}-{st['max_w']:.0f} W)")
        if st["core_off"] is not None:
            info.append(f"przesunięcie: rdzeń {st['core_off']:+d} MHz, pamięć {st['mem_off']:+d} MHz")
        self.gpu_info.configure(text="Teraz: " + "; ".join(info) if info else "Ta karta nie udostępnia ustawień.")
        if winsys.IS_WINDOWS and not winsys.is_admin():
            self.admin_row.pack(fill="x", padx=22, pady=(0, 12))
        else:
            self.admin_row.pack_forget()
        if st["can_power"]:
            lo = max(st["min_w"], (st["default_w"] or st["limit_w"]) * oc.POWER_MIN_PCT / 100)
            self.pw = self._slider("Limit mocy (W)", lo, st["max_w"], st["limit_w"], "{:.0f} W")
        if st["can_offset"]:
            self.co = self._slider("Taktowanie rdzenia (MHz)", oc.CORE_OFFSET_RANGE[0], oc.CORE_OFFSET_RANGE[1], st["core_off"] or 0, "{:+.0f} MHz", 5)
            self.mo = self._slider("Taktowanie pamięci (MHz)", oc.MEM_OFFSET_RANGE[0], oc.MEM_OFFSET_RANGE[1], st["mem_off"] or 0, "{:+.0f} MHz", 10)
        row = ctk.CTkFrame(self.gpu_ctl, fg_color="transparent")
        row.pack(fill="x", padx=22, pady=(6, 4))
        w.button(row, "Zastosuj", self._gpu_apply, "primary", height=38, width=130).pack(side="left")
        w.button(row, "Domyślne", self._gpu_reset, "ghost", height=38, width=120).pack(side="left", padx=8)
        w.button(row, "Zmierz efekt", lambda: self.app.show_page("benchmark"), "ghost", height=38, width=140).pack(side="left")

    def _slider(self, title: str, lo: float, hi: float, cur: float, fmt: str, step: float = 1):
        row = ctk.CTkFrame(self.gpu_ctl, fg_color="transparent")
        row.pack(fill="x", padx=22, pady=4)
        w.label(row, title, "body", c.text, "bold", width=210, anchor="w").pack(side="left")
        val = w.label(row, fmt.format(cur), "body", c.accent, "bold", width=90)
        sl = ctk.CTkSlider(row, from_=lo, to=hi, number_of_steps=max(1, int((hi - lo) / step)),
                           command=lambda v, val=val, fmt=fmt: val.configure(text=fmt.format(v)))
        sl.set(cur)
        sl.pack(side="left", fill="x", expand=True, padx=10)
        val.pack(side="left")
        return sl

    # ------------------------------------------------------------------ akcje
    def _gpu_apply(self) -> None:
        pw, co, mo = getattr(self, "pw", None), getattr(self, "co", None), getattr(self, "mo", None)

        def work():
            res = []
            if pw is not None:
                res.append(oc.set_power_limit(pw.get()))
            if co is not None:
                res.append(oc.set_offsets(int(co.get()), int(mo.get())))
            return res

        def done(res):
            bad = [m for ok, m in res if not ok]
            self._msg(self.gpu_msg, " • ".join(m for _ok, m in res) if not bad else bad[0], not bad)
            self.on_show()
        self.app.bg.run(work, done, lambda e: self._msg(self.gpu_msg, str(e), False))

    def _gpu_reset(self) -> None:
        def done(res):
            self._msg(self.gpu_msg, res[1], res[0])
            self.on_show()
        self.app.bg.run(oc.reset_gpu, done)

    def _cpu_apply(self) -> None:
        vals = {"boost": oc.BOOST_MODES[self.boost.get()], "min": int(self.minv.get().rstrip("%")), "max": 100,
                "park": 100 if self.park.get() else 5}

        def done(res):
            self.app.settings.set("oc_cpu_backup", self.cpu_backup)
            self.app.settings.save()
            self._msg(self.cpu_msg, res[1], res[0])
            self.on_show()
        self.app.bg.run(lambda: oc.cpu_apply(vals, self.cpu_backup), done)

    def _cpu_revert(self) -> None:
        def done(res):
            self.app.settings.set("oc_cpu_backup", self.cpu_backup)
            self.app.settings.save()
            self._msg(self.cpu_msg, res[1], res[0])
            self.on_show()
        self.app.bg.run(lambda: oc.cpu_revert(self.cpu_backup), done)

    def _auto(self) -> None:
        self.auto_btn.configure(state="disabled", text="Pracuję…")
        self._msg(self.auto_msg, "Chwileczkę…", True)

        def work():
            return oc.auto_apply(self.cpu_backup, lambda m: self.app.bg.call(self._msg, self.auto_msg, m, True))

        def done(res):
            self.auto_btn.configure(state="normal", text="Podkręć automatycznie")
            self.app.settings.set("oc_cpu_backup", self.cpu_backup)
            self.app.settings.save()
            self._msg(self.auto_msg, res[1] + ("  Teraz zrób Benchmark, żeby zobaczyć efekt." if res[0] else ""), res[0])
            self.on_show()

        def fail(e):
            self.auto_btn.configure(state="normal", text="Podkręć automatycznie")
            self._msg(self.auto_msg, str(e), False)
        self.app.bg.run(work, done, fail)

    def _auto_undo(self) -> None:
        def done(res):
            self.app.settings.set("oc_cpu_backup", self.cpu_backup)
            self.app.settings.save()
            self._msg(self.auto_msg, res[1], res[0])
            self.on_show()
        self.app.bg.run(lambda: oc.auto_undo(self.cpu_backup), done)

    def _auto_start_toggle(self) -> None:
        self.app.settings.set("oc_auto_on_start", bool(self.auto_var.get()))
        self.app.settings.save()

    def _elevate(self) -> None:
        import sys
        if winsys.relaunch_as_admin():
            self.app.destroy()
            sys.exit(0)
