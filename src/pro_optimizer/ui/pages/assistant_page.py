"""Asystent Aderis (AI): rozmowa po polsku, który zna aplikację i proponuje przyciski. Każdą akcję zatwierdzasz sam."""
from __future__ import annotations

import json
import platform
import time

import customtkinter as ctk

from ... import ai_actions, cloud, hw, paths, storage
from ...version import VERSION
from .. import theme, widgets as w
from ..app import Page
from ..theme import c

GREETING = ("Cześć! Jestem Aderis. Pomogę Ci przyspieszyć grę, naprawić internet albo znaleźć odpowiednią opcję w aplikacji. "
            "Napisz np. „jak zoptymalizować Roblox?” albo „mam wysoki ping”. Sam niczego nie zmieniam - pokażę przyciski, "
            "a Ty zdecydujesz, co kliknąć.")
TOKEN_LIMIT_FALLBACK = 15000
SUGGESTIONS = ["Jak zoptymalizować grę?", "Mam wysoki ping", "Co robi ta aplikacja?", "Jak zwolnić miejsce na dysku?"]


def build_context(app) -> dict:
    """Krótki opis komputera dla asystenta (bez nazwy komputera, kont i ścieżek)."""
    ctx: dict = {"app_version": VERSION, "system": f"{platform.system()} {platform.release()}"}
    try:
        import psutil
        ctx["ram_gb"] = round(psutil.virtual_memory().total / 2**30)
        ctx["cpu_threads"] = psutil.cpu_count()
    except Exception:
        pass
    try:
        gpus = hw.gpu_names_wmi()
        if gpus:
            ctx["gpu"] = gpus[:2]
    except Exception:
        pass
    last = (app.settings.get("speed_history") or [])[-1:]
    if last and isinstance(last[0], dict):
        ctx["last_speedtest"] = {k: last[0].get(k) for k in ("down", "up", "ping", "jitter", "loss") if k in last[0]}
    return ctx


def _chat_file():
    return paths.install_root() / "chat.json"


def _fmt_reset(ms) -> str:
    if not ms:
        return "licznik ruszy przy pierwszej wiadomości"
    left = max(0, int(ms / 1000 - time.time()))
    h, m = left // 3600, (left % 3600) // 60
    return f"reset za {h} godz. {m} min" if h else f"reset za {m} min"


class AssistantPage(Page):
    title = "Asystent AI"
    subtitle = "Zapytaj o cokolwiek: gry, internet, ustawienia. Asystent proponuje, Ty zatwierdzasz."

    def __init__(self, master, app):
        super().__init__(master, app)
        self.history: list[dict] = []
        self.busy = False
        self.usage = {"used": 0, "limit": TOKEN_LIMIT_FALLBACK, "resets_at": None}
        self._loaded = False
        self.gate = w.card(self)                     # ekran „zaloguj się”
        w.label(self.gate, "Asystent wymaga konta", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(20, 4))
        w.label(self.gate, "Zaloguj się kodem w Ustawieniach → Konto Aderis. To darmowe i zajmuje minutę.", "body", c.muted,
                wraplength=640).pack(fill="x", padx=22)
        w.button(self.gate, "Przejdź do Ustawień", lambda: app.show_page("settings"), "primary", height=38, width=220).pack(anchor="w", padx=22, pady=(12, 20))

        self.chat = ctk.CTkFrame(self, fg_color="transparent")
        # --- pasek u góry: licznik tokenów + reset czatu
        top = w.card(self.chat)
        top.pack(side="top", fill="x", pady=(0, 8))
        trow = ctk.CTkFrame(top, fg_color="transparent")
        trow.pack(fill="x", padx=16, pady=(10, 2))
        self.meter_lbl = w.label(trow, "Tokeny dziś: …", "small", c.text, "bold")
        self.meter_lbl.pack(side="left")
        w.button(trow, "Resetuj czat", self.reset_chat, "ghost", height=28, width=120).pack(side="right")
        self.meter = w.progress(top)
        self.meter.set(0)
        self.meter.pack(fill="x", padx=16, pady=(2, 4))
        self.meter_hint = w.label(top, "", "small", c.muted, wraplength=760)
        self.meter_hint.pack(fill="x", padx=16, pady=(0, 10))

        # --- dół (pakowany PIERWSZY, żeby pole pisania nigdy nie zniknęło, gdy okno jest niskie)
        row = ctk.CTkFrame(self.chat, fg_color="transparent")
        row.pack(side="bottom", fill="x", pady=(8, 0))
        self.entry = w.entry(row, placeholder_text="Napisz wiadomość i naciśnij Enter…")
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<Return>", lambda _e: self.send())
        self.btn = w.button(row, "Wyślij", self.send, "primary", height=36, width=100)
        self.btn.pack(side="left", padx=(8, 0))
        self.chips = ctk.CTkFrame(self.chat, fg_color="transparent", height=1)      # szybkie wybory są ZAWSZE widoczne
        self.chips.pack(side="bottom", fill="x", pady=(8, 0))
        w.label(self.chips, "Szybkie pytania:", "small", c.muted).pack(side="left", padx=(0, 8))
        for sug in SUGGESTIONS:
            w.button(self.chips, sug, lambda t=sug: self._chip(t), "ghost", height=28, width=10).pack(side="left", padx=(0, 6))
        self.saved_lbl = w.label(self.chat, "", "small", c.muted)
        self.saved_lbl.pack(side="bottom", fill="x", pady=(4, 0))

        self.log = w.scroll_frame(self.chat)
        self.log.pack(side="top", fill="both", expand=True)
        self._greeting()
        self._refresh_gate()

    # ------------------------------------------------------------------ stan
    def on_show(self) -> None:
        self._refresh_gate()
        if cloud.is_linked():
            if not self._loaded:
                self._loaded = True
                self._load_history()
            self._refresh_usage()
            self._update_saved_label()
            self.after(150, self.entry.focus_set)

    def _refresh_gate(self) -> None:
        if cloud.is_linked():
            self.gate.pack_forget()
            self.chat.pack(fill="both", expand=True)
        else:
            self.chat.pack_forget()
            self.gate.pack(fill="x")

    def _greeting(self) -> None:
        self._bubble("assistant", GREETING)

    def _update_saved_label(self) -> None:
        disk, cl = storage.plan(self.app.settings)
        self.saved_lbl.configure(text=f"Rozmowa zapisuje się automatycznie: {storage.where_label(disk, cl)}  (zmiana w Ustawieniach → Konto Aderis).")

    def _draw_usage(self) -> None:
        u = self.usage
        lim = max(1, u["limit"])
        frac = min(1.0, u["used"] / lim)
        self.meter.set(frac)
        self.meter.configure(progress_color=c.accent if frac < 0.8 else (c.warning if frac < 1 else c.danger))
        self.meter_lbl.configure(text=f"Tokeny dziś: {u['used']:,} / {lim:,}".replace(",", " "))
        self.meter_hint.configure(text=("Limit dzienny wykorzystany - " if u["used"] >= lim else "Limit odnawia się co 24 godziny - ")
                                  + _fmt_reset(u["resets_at"]) + ". Token to mniej więcej 3-4 litery tekstu (pytanie + odpowiedź).")

    def _refresh_usage(self) -> None:
        def ok(u):
            self.usage = u
            self._draw_usage()
        self._draw_usage()
        self.app.bg.run(cloud.ai_usage, ok, lambda _e: None)

    # ------------------------------------------------------------------ zapis rozmowy (dysk / chmura)
    def _load_history(self) -> None:
        def work():
            try:
                d = json.loads(_chat_file().read_text(encoding="utf-8"))
                msgs = [m for m in d.get("messages", []) if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str)]
                if msgs:
                    return msgs
            except (OSError, ValueError, AttributeError):
                pass
            try:
                return cloud.load_chat()
            except cloud.CloudError:
                return []

        def done(msgs):
            if not msgs or self.history:
                return
            self.history = msgs[-60:]
            for ch in self.log.winfo_children():
                ch.destroy()
            self._greeting()
            for m in self.history:
                self._bubble(m["role"], m["content"])
        self.app.bg.run(work, done, lambda _e: None)

    def _save_history(self) -> None:
        msgs = [dict(m) for m in self.history[-60:]]
        disk, cl = storage.plan(self.app.settings)

        def work():
            if disk:
                try:
                    f = _chat_file()
                    f.parent.mkdir(parents=True, exist_ok=True)
                    f.write_text(json.dumps({"messages": msgs}, ensure_ascii=False), encoding="utf-8")
                except OSError:
                    pass
            else:
                _chat_file().unlink(missing_ok=True)
            if cl:
                cloud.save_chat(msgs)
        self.app.bg.run(work, None, lambda e: None)

    def reset_chat(self) -> None:
        if not w.confirm(self, "Resetuj czat", "Wyczyścić rozmowę? Zniknie z tego komputera i z chmury. "
                         "Licznik tokenów się nie cofa - odnawia się sam co 24 godziny.", "Resetuj"):
            return
        self.history = []
        for ch in self.log.winfo_children():
            ch.destroy()
        self._greeting()

        def work():
            _chat_file().unlink(missing_ok=True)
            if cloud.is_linked():
                cloud.delete_kind("chat")
        self.app.bg.run(work, lambda _r: self.app.toast.show("Czat wyczyszczony.", "ok"), lambda e: None)
        self.entry.focus_set()

    # ------------------------------------------------------------------ bańki
    def _bubble(self, role: str, text: str, actions: list[dict] | None = None):
        mine = role == "user"
        wrap = ctk.CTkFrame(self.log, fg_color="transparent")
        wrap.pack(fill="x", pady=4)
        box = ctk.CTkFrame(wrap, corner_radius=14, fg_color=theme.blend(c.card, c.accent, 0.35) if mine else c.card)
        box.pack(side="right" if mine else "left", padx=(80, 0) if mine else (0, 80))
        lbl = w.label(box, text, "body", c.text, wraplength=560, justify="left")
        lbl.pack(anchor="w", padx=14, pady=(10, 10 if not actions else 4))
        for a in actions or []:
            w.button(box, "▶  " + a["label"], lambda act=a: self.run_action(act), "primary", height=32, width=10).pack(anchor="w", padx=14, pady=(2, 8))
        self.after(80, lambda: self.log._parent_canvas.yview_moveto(1.0))
        return wrap

    # ------------------------------------------------------------------ wysyłanie
    def _chip(self, text: str) -> None:
        """Szybki wybór wysyła pytanie od razu, ale pole pisania zostaje aktywne i chipy zostają na ekranie."""
        self.send(text)
        self.entry.focus_set()

    def send(self, text: str | None = None) -> None:
        text = (text if isinstance(text, str) else self.entry.get()).strip()
        if not text:
            return
        if self.busy:
            self.app.toast.show("Poczekaj na odpowiedź asystenta…", "info")
            return
        if self.usage["used"] >= self.usage["limit"]:
            self.app.toast.show("Dzienny limit tokenów wykorzystany. " + _fmt_reset(self.usage["resets_at"]).capitalize() + ".", "warn", 6000)
            return
        if not isinstance(text, str) or text is None:
            return
        self.entry.delete(0, "end")
        self._bubble("user", text)
        self.history.append({"role": "user", "content": text})
        self.busy = True
        self.btn.configure(state="disabled", text="…")
        wait = self._bubble("assistant", "Myślę…")
        ctx = build_context(self.app)
        msgs = list(self.history)

        def finish_ui():
            self.busy = False
            self.btn.configure(state="normal", text="Wyślij")
            try:
                wait.destroy()
            except Exception:
                pass
            self.entry.focus_set()

        def work():
            return cloud.ask_ai(msgs, ctx)

        def done(res):
            finish_ui()
            self.usage = res.get("usage") or self.usage
            self._draw_usage()
            actions = [a for a in (ai_actions.validate(x) for x in res["actions"]) if a]
            reply = res["reply"] or "Nie mam odpowiedzi - spróbuj inaczej."
            self.history.append({"role": "assistant", "content": reply})
            self._bubble("assistant", reply, actions)
            self._save_history()

        def fail(e):
            finish_ui()
            if self.history and self.history[-1]["role"] == "user":
                self.history.pop()                  # wiadomość nie poszła - nie zostawiaj jej w historii
            self._bubble("assistant", str(e) if isinstance(e, cloud.CloudError) else "Coś poszło nie tak. Spróbuj za chwilę.")
            self._refresh_gate()
            self._refresh_usage()
        self.app.bg.run(work, done, fail)

    def run_action(self, act: dict) -> None:
        if act["id"] != "open_page" and not w.confirm(self, act["label"], act["desc"] + "\n\nWykonać?", "Tak, wykonaj"):
            return
        ai_actions.execute(act, self.app, lambda msg, kind="ok": self.app.toast.show(msg, kind))
