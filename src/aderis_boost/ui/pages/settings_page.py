"""Ustawienia, aktualizacje, pliki do customizacji, informacje o bezpieczeństwie."""
from __future__ import annotations

import json
import logging
import tkinter as tk
import tkinter.filedialog as fd

import customtkinter as ctk

from ... import automation, config, fan as fanmod, paths, profiles, winsys
from ...security import DEFAULT_HOSTS
from ...update_key import PUBLIC_KEY_HEX
from ...version import APP_NAME, VERSION
from .. import anim, theme, widgets as w
from ..app import Page
from ..theme import c, font

log = logging.getLogger(__name__)


class SettingsPage(Page):
    def _integrity_text(self) -> str:
        r = getattr(self.app, "integrity_result", None)
        if r is None:
            return "sprawdzane przy starcie (podpisana lista plików)"
        return f"w porządku - {r['checked']} plików zgodnych z podpisem" if r.get("ok") else "ZMIENIONE - " + r.get("reason", "")

    title = "Ustawienia"
    subtitle = "Aktualizacje działają w tle, jak w Discordzie - nic nie musisz ustawiać."

    def __init__(self, master, app):
        super().__init__(master, app)
        s = app.settings
        body = w.scroll_frame(self)
        body.pack(fill="both", expand=True)
        body.grid_columnconfigure(0, weight=1)

        # --- aktualizacje
        uc = w.card(body)
        uc.grid(row=0, column=0, sticky="ew")
        top = ctk.CTkFrame(uc, fg_color="transparent")
        top.pack(fill="x", padx=22, pady=(18, 6))
        w.label(top, "Aktualizacje", "heading", c.text, "bold").pack(side="left")
        w.badge(top, f"v{VERSION}", c.accent).pack(side="left", padx=12)
        self.state = w.label(uc, "", "body", c.muted, wraplength=700)
        self.state.pack(fill="x", padx=22, pady=(0, 8))
        self.bar = w.progress(uc)
        row = ctk.CTkFrame(uc, fg_color="transparent")
        row.pack(fill="x", padx=22, pady=(4, 8))
        self.btn_check = w.button(row, "Sprawdź aktualizacje", lambda: app.check_updates(manual=True), "primary", width=190)
        self.btn_check.pack(side="left")
        self.btn_restart = w.button(row, "Uruchom ponownie i zainstaluj", app.restart_now, "success", width=240)
        from ..app import UPDATE_INTERVAL_MIN
        w.label(uc, f"Aktualizacje pobierają się same w tle - aplikacja sprawdza nowe wersje co {UPDATE_INTERVAL_MIN} minut. "
                    "Nowa wersja instaluje się po ponownym uruchomieniu.", "small", c.muted, wraplength=700).pack(fill="x", padx=22, pady=(6, 18))

        # --- udostępnianie profilu
        pc = w.card(body)
        pc.grid(row=1, column=0, sticky="ew", pady=(14, 0))
        w.label(pc, "Udostępnianie profilu", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(18, 4))
        w.label(pc, "Zapisz swoje ustawienia (włączone optymalizacje, profil Robloxa, krzywą wentylatora, automatyzację) "
                    "do małego pliku i wyślij go znajomym - albo wczytaj profil od kogoś, komu ufasz. "
                    "Nic nie jest wysyłane przez internet: plik przekazujesz sam. Przed wczytaniem zobaczysz listę zmian "
                    "i musisz ją zatwierdzić. Plik zawiera tylko ustawienia - bez nazwy komputera, kont i ścieżek.",
                "small", c.muted, wraplength=700).pack(fill="x", padx=22, pady=(0, 8))
        prow = ctk.CTkFrame(pc, fg_color="transparent")
        prow.pack(fill="x", padx=22, pady=(4, 18))
        w.button(prow, "Zapisz mój profil do pliku", self.export_profile, "primary", width=220).pack(side="left")
        w.button(prow, "Wczytaj profil z pliku", self.import_profile, "ghost", width=190).pack(side="left", padx=8)

        # --- konto w chmurze
        self.acc = w.card(body)
        self.acc.grid(row=2, column=0, sticky="ew", pady=(14, 0))
        self._draw_account()

        # --- praca w tle
        bc = w.card(body)
        bc.grid(row=3, column=0, sticky="ew", pady=(14, 0))
        w.label(bc, "Praca w tle", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(18, 4))
        w.label(bc, "Po zamknięciu okna aplikacja zostaje przy zegarze i dalej działa: automatyka, doping gier, kolor pada i "
                    "aktualizacje. Pełne wyjście: prawy przycisk na ikonie → Zakończ całkowicie.", "small", c.muted,
                wraplength=700).pack(fill="x", padx=22)
        from ... import background
        self.bg_var = tk.BooleanVar(value=bool(app.settings.get("background", True)))
        self.auto_var = tk.BooleanVar(value=background.autostart_enabled())
        w.switch(bc, "Działaj w tle po zamknięciu okna", variable=self.bg_var,
                 command=lambda: app.settings.set("background", self.bg_var.get())).pack(anchor="w", padx=22, pady=(10, 2))
        w.switch(bc, "Uruchamiaj razem z Windows (od razu w tle)", variable=self.auto_var,
                 command=lambda: (background.set_autostart(self.auto_var.get()) or None)).pack(anchor="w", padx=22, pady=(2, 8))
        self.adm_var = tk.BooleanVar(value=bool(app.settings.get("always_admin", True)))

        def adm_changed():
            app.settings.set("always_admin", self.adm_var.get())
            app.settings.save()
            if self.auto_var.get():                      # autostart zależy od trybu (zadanie z uprawnieniami albo wpis w rejestrze)
                background.set_autostart(True)
        w.switch(bc, "Zawsze uruchamiaj jako administrator (zalecane - pełne możliwości)", variable=self.adm_var,
                 command=adm_changed).pack(anchor="w", padx=22, pady=(2, 2))
        w.label(bc, "Tryb administratora potrzebny jest m.in. do wentylatorów, podkręcania i planu zasilania. Windows zapyta o zgodę (UAC) "
                    "przy ręcznym starcie; start razem z Windows odbywa się bez pytania.", "small", c.muted,
                wraplength=700).pack(fill="x", padx=22, pady=(0, 8))
        fr = ctk.CTkFrame(bc, fg_color="transparent")
        fr.pack(fill="x", padx=22, pady=(0, 16))
        w.button(fr, "Napraw skróty i ikonę", self.repair_shortcuts, "ghost", height=34, width=200).pack(side="left")
        self.repair_msg = w.label(fr, "Skrót na pulpicie lub w Menu Start nie działa albo go nie ma? Kliknij.", "small", c.muted, wraplength=480)
        self.repair_msg.pack(side="left", padx=12)

        # --- wygląd
        ac = w.card(body)
        ac.grid(row=4, column=0, sticky="ew", pady=(14, 0))
        w.label(ac, "Kolor aplikacji", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(18, 4))
        w.label(ac, "Styl aplikacji jest zawsze taki sam (iOS). Wybierasz tylko kolor - zmiana działa od razu.", "small", c.muted).pack(fill="x", padx=22)
        tr = ctk.CTkFrame(ac, fg_color="transparent")
        tr.pack(fill="x", padx=22, pady=(12, 4))
        for i, (key, (acc, acc2, nm)) in enumerate(theme.ACCENTS.items()):
            col = ctk.CTkFrame(tr, fg_color="transparent")
            col.grid(row=0, column=i, padx=5)
            sel = key == c.accent_name
            sw = ctk.CTkButton(col, text="✓" if sel else "", width=44, height=44, corner_radius=22, fg_color=acc, hover_color=acc2,
                               text_color="#FFFFFF", font=font("heading", "bold"), border_width=3 if sel else 0,
                               border_color="#FFFFFF", command=lambda k=key: self.apply_theme(k))
            sw.pack()
            w.label(col, nm, "small", c.text if sel else c.muted).pack(pady=(3, 0))
        self.anim_var = tk.BooleanVar(value=anim.enabled())
        w.switch(ac, "Animacje interfejsu", variable=self.anim_var, command=self.toggle_anim).pack(anchor="w", padx=22, pady=(10, 16))

        # --- całkowite usunięcie
        dc = w.card(body, border_color=theme.blend(c.card, c.danger, 0.5))
        dc.grid(row=5, column=0, sticky="ew", pady=(14, 0))
        w.label(dc, "Usuń całkowicie", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(18, 4))
        w.label(dc, "Cofa wszystkie zmiany, które aplikacja zrobiła w Windows i w plikach gier (o ile da się je cofnąć), a potem kasuje "
                    "aplikację razem z ustawieniami, kopiami zapasowymi, logami, skrótami, wpisem w Aplikacjach i autostartem. "
                    "Nic z niej nie zostaje. Tego nie można cofnąć.", "small", c.muted, wraplength=700).pack(fill="x", padx=22)
        self.purge_out = w.label(dc, "", "small", c.muted, wraplength=700)
        self.purge_out.pack(fill="x", padx=22)
        w.button(dc, "Usuń aplikację i wszystkie pliki…", self.purge_all, "danger", height=38, width=260).pack(anchor="w", padx=22, pady=(8, 16))

        # --- bezpieczeństwo
        sc = w.card(body)
        sc.grid(row=6, column=0, sticky="ew", pady=(14, 20))
        w.label(sc, "Bezpieczeństwo", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(18, 8))
        key_ok = bool(PUBLIC_KEY_HEX)
        facts = [
            ("Podpis aktualizacji (Ed25519)", "aktywny - przyjmowane są tylko aktualizacje podpisane Twoim kluczem" if key_ok
             else "NIEAKTYWNY - brak klucza, aktualizacje są odrzucane", c.success if key_ok else c.danger),
            ("Weryfikacja paczki", "SHA-256 z podpisanego manifestu, odporność na zip-slip i zip-bomby", c.text),
            ("Pliki aplikacji", self._integrity_text(), c.text),
            ("Serwer aktualizacji", "zaufany, połączenie szyfrowane (HTTPS); inne adresy są odrzucane", c.text),
            ("Uprawnienia", "aplikacja działa bez administratora; UAC tylko na żądanie dla wybranych funkcji", c.text),
            ("Wycofanie wadliwej wersji", "launcher automatycznie uruchamia poprzednią wersję, jeśli nowa się wywala", c.text),
            ("Instalacja", str(paths.install_root()), c.muted),
        ]
        for k, v, col in facts:
            line = ctk.CTkFrame(sc, fg_color="transparent")
            line.pack(fill="x", padx=22, pady=3)
            w.label(line, k, "small", c.muted, "bold", width=210).pack(side="left", anchor="n")
            w.label(line, v, "small", col, wraplength=520).pack(side="left", fill="x", expand=True)
        ctk.CTkFrame(sc, height=14, fg_color="transparent").pack()

        app.on_update_change(self._sync)
        self._sync()

    # ---------------------------------------------------------------- konto w chmurze
    def _draw_account(self) -> None:
        from ... import cloud
        for ch in self.acc.winfo_children():
            ch.destroy()
        w.label(self.acc, "Konto Aderis (chmura i asystent AI)", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(18, 4))
        acc = cloud.load_account()
        if acc:
            self._avatar_row(acc)
            w.label(self.acc, "Kopie zapasowe, raporty i testy internetu zapisują się same. Wybierz, gdzie mają leżeć - "
                              "na dysku, w chmurze albo w obu miejscach. W chmurze: 3 kopie, 6 testów, 6 raportów i Twoja rozmowa z asystentem. "
                              "Asystent AI jest włączony.", "small", c.muted, wraplength=700).pack(fill="x", padx=22, pady=(2, 6))
            w.storage_bar(self.acc, self.app, "Gdzie zapisywać dane").pack(fill="x", padx=22, pady=(2, 4))
            row = ctk.CTkFrame(self.acc, fg_color="transparent")
            row.pack(fill="x", padx=22, pady=(8, 4))
            w.button(row, "Wyloguj", self.cloud_logout, "ghost", height=36, width=100).pack(side="left")
            self.acc_msg = w.label(self.acc, "", "small", c.muted, wraplength=700)
            self.acc_msg.pack(fill="x", padx=22, pady=(4, 16))
        else:
            w.label(self.acc, "Zaloguj się, żeby zapisywać dane w chmurze (3 kopie zapasowe, 6 testów internetu) i korzystać z asystenta AI. "
                              "Wszystko za darmo.", "small", c.muted, wraplength=700).pack(fill="x", padx=22)
            w.label(self.acc, "1. Kliknij „Otwórz stronę” i zaloguj się na swoje konto.   2. Na stronie kliknij „Połącz aplikację” i skopiuj kod.   "
                              "3. Wklej kod poniżej.", "small", c.text, wraplength=700).pack(fill="x", padx=22, pady=(8, 6))
            row = ctk.CTkFrame(self.acc, fg_color="transparent")
            row.pack(fill="x", padx=22, pady=(4, 4))
            w.button(row, "Otwórz stronę", self.cloud_open_site, "ghost", height=36, width=150).pack(side="left")
            self.code_entry = w.entry(row, placeholder_text="Kod np. ABCDE-23456", width=210)
            self.code_entry.pack(side="left", padx=8)
            self.code_entry.bind("<Return>", lambda _e: self.cloud_login())
            self.login_btn = w.button(row, "Zaloguj", self.cloud_login, "primary", height=36, width=110)
            self.login_btn.pack(side="left")
            self.acc_msg = w.label(self.acc, "", "small", c.muted, wraplength=700)
            self.acc_msg.pack(fill="x", padx=22, pady=(4, 16))

    def _avatar_row(self, acc: dict) -> None:
        from ... import avatar as av
        row = ctk.CTkFrame(self.acc, fg_color="transparent")
        row.pack(fill="x", padx=22, pady=(0, 6))
        self._av_lbl = ctk.CTkLabel(row, text="", width=72, height=72)
        self._av_lbl.pack(side="left")
        col = ctk.CTkFrame(row, fg_color="transparent")
        col.pack(side="left", padx=14)
        w.label(col, acc["nick"], "heading", c.text, "bold").pack(anchor="w")
        w.label(col, f"{acc['email']}", "small", c.muted).pack(anchor="w")
        bt = ctk.CTkFrame(col, fg_color="transparent")
        bt.pack(anchor="w", pady=(6, 0))
        w.button(bt, "Zmień zdjęcie", self.avatar_pick, "ghost", height=30, width=130).pack(side="left")
        w.button(bt, "Usuń", self.avatar_remove, "ghost", height=30, width=70).pack(side="left", padx=6)
        self._av_draw()
        if not av.avatar_file().exists():                    # awatar ustawiony wcześniej na stronie
            from ... import cloud

            def done(png):
                if png:
                    av.save_local(png)
                    self._av_draw()
            self.app.bg.run(cloud.fetch_remote_avatar, done, lambda e: None)

    def _av_draw(self) -> None:
        from ... import avatar as av
        try:
            im = av.circle(72)
            if im is None:
                from ... import cloud
                im = av.default_image((cloud.load_account() or {}).get("nick", ""), 72, online=True)
            self._av_img = ctk.CTkImage(im, size=(72, 72))
            self._av_lbl.configure(image=self._av_img)
        except Exception:
            pass

    def avatar_pick(self) -> None:
        from tkinter import filedialog
        from ... import avatar as av, cloud
        f = filedialog.askopenfilename(title="Wybierz zdjęcie profilowe", filetypes=[("Obrazy", "*.png *.jpg *.jpeg *.webp *.gif *.bmp")])
        if not f:
            return

        def work():
            png = av.process(f)
            av.save_local(png)
            try:
                return cloud.upload_avatar(png)
            except cloud.CloudError:
                return False

        def done(sent):
            self._av_draw()
            self.app.settings.set("avatar_pending", not sent)
            self.app.settings.save()
            self._acc_say("Zdjęcie zapisane i wysłane do konta." if sent else
                          "Zdjęcie zapisane w aplikacji. Na koncie pojawi się, gdy strona zacznie obsługiwać awatary.", "ok" if sent else "warn")
        self.app.bg.run(work, done, lambda e: self._acc_say(str(e), "err"))

    def avatar_remove(self) -> None:
        from ... import avatar as av
        av.remove_local()
        self._av_draw()

    def _acc_say(self, text: str, kind: str = "muted") -> None:
        col = {"ok": c.success, "err": c.danger, "warn": c.warning}.get(kind, c.muted)
        try:
            self.acc_msg.configure(text=text, text_color=col)
        except Exception:
            pass

    def cloud_open_site(self) -> None:
        import webbrowser
        from ... import cloud
        webbrowser.open(cloud.CLOUD_BASE + "/konto.html")

    def cloud_login(self) -> None:
        from ... import cloud
        code = self.code_entry.get()
        self.login_btn.configure(state="disabled")
        self._acc_say("Łączę…")

        def done(res):
            self.app.toast.show(f"Zalogowano jako {res['nick']}.", "ok")
            self._draw_account()

        def fail(e):
            self.login_btn.configure(state="normal")
            self._acc_say(str(e) if isinstance(e, cloud.CloudError) else "Nie udało się zalogować.", "err")
        self.app.bg.run(lambda: cloud.link(code, cloud.device_name()), done, fail)

    def cloud_logout(self) -> None:
        from ... import cloud
        if w.confirm(self, "Wyloguj", "Wylogować to urządzenie? Dane w chmurze zostają na koncie.", "Wyloguj"):
            cloud.logout()
            self._draw_account()

    def repair_shortcuts(self) -> None:
        self.repair_msg.configure(text="Naprawiam…", text_color=c.muted)

        def work():
            from ... import selfheal, shell
            root = paths.install_root()
            lp = selfheal.launcher_path(root)
            ico = root / "app.ico"
            shell.create_shortcuts(lp, ico if ico.exists() else None, True, True)
            return shell.describe_shortcuts()

        def done(lines):
            ok = all("istnieje=True" in ln for ln in lines) and bool(lines)
            self.repair_msg.configure(text=("Gotowe - skrót na pulpicie i w Menu Start jest na miejscu." if ok else
                                            "Nie udało się utworzyć wszystkich skrótów. Wyślij mi plik app.log z folderu logs."),
                                      text_color=c.success if ok else c.warning)
        self.app.bg.run(work, done, lambda e: self.repair_msg.configure(text=f"Nie udało się: {e}", text_color=c.danger))

    def _write_theme(self, **changes) -> None:
        """Dopisuje nasze zmiany do theme.json, zachowując resztę Twoich ustawień (czcionki, rozmiary okna)."""
        cfgdir = paths.config_dir()
        cfgdir.mkdir(parents=True, exist_ok=True)
        f = cfgdir / "theme.json"
        try:
            cur = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
            if not isinstance(cur, dict):
                cur = {}
        except (OSError, ValueError):
            cur = {}
        if "colors" in changes:
            cur["colors"] = {**(cur.get("colors") or {}), **changes.pop("colors")}
        cur.update(changes)
        cur["_gen"] = config.THEME_GEN
        f.write_text(json.dumps(cur, indent=1, ensure_ascii=False), encoding="utf-8")

    def apply_theme(self, key: str) -> None:
        self._write_theme(accent_name=key)
        self.app.toast.show("Motyw zmieniony.", "ok")
        self.after(50, lambda: self.app.rebuild_ui("settings"))

    def toggle_anim(self) -> None:
        self._write_theme(animations=bool(self.anim_var.get()))
        anim.set_enabled(self.anim_var.get())

    PURGE_REASONS = ["Wybierz powód…", "Nie potrzebuję już tej aplikacji", "Aplikacja jest za wolna", "Coś nie działa",
                     "Przechodzę na inne narzędzie", "Chcę zainstalować od nowa", "Inny powód"]

    def purge_all(self) -> None:
        """Jedno okno: ostrzeżenie, powód, potwierdzenie. Dopiero „Usuń” uruchamia kasowanie."""
        top = ctk.CTkToplevel(self)
        top.title("Usuń Aderis Boost")
        top.configure(fg_color=c.bg)
        top.resizable(False, False)
        top.transient(self.winfo_toplevel())
        box = w.card(top, fg_color=c.card)
        box.pack(fill="both", expand=True, padx=14, pady=14)
        w.label(box, "Usunąć Aderis Boost całkowicie?", "heading", c.text, "bold").pack(fill="x", padx=22, pady=(20, 6))
        w.label(box, "Aplikacja cofnie swoje zmiany w Windows i w grach, a potem usunie siebie razem ze WSZYSTKIM: ustawieniami, "
                     "kopiami zapasowymi, logami, skrótami, wpisem w Aplikacjach i autostartem. Nic z niej nie zostanie. "
                     "Dane w chmurze zostają (usuniesz je na stronie).\n\nTego nie można cofnąć.", "body", c.muted,
                wraplength=440).pack(fill="x", padx=22, pady=(0, 12))
        w.label(box, "Dlaczego usuwasz? (pomaga nam ulepszać aplikację)", "small", c.muted).pack(fill="x", padx=22)
        reason = tk.StringVar(value=self.PURGE_REASONS[0])
        w.option_menu(box, self.PURGE_REASONS, command=lambda v: reason.set(v), width=440).pack(padx=22, pady=(4, 8))
        note = ctk.CTkEntry(box, placeholder_text="Dodatkowy komentarz (nieobowiązkowo)", width=440, height=34)
        note.pack(padx=22, pady=(0, 10))
        chk = tk.BooleanVar(value=False)
        w.switch(box, "Rozumiem, że to usunie wszystkie pliki aplikacji", variable=chk).pack(anchor="w", padx=22, pady=(0, 6))
        status = w.label(box, "", "small", c.muted, wraplength=440)
        status.pack(fill="x", padx=22)
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=22, pady=(8, 18))
        cancel = w.button(row, "Anuluj", top.destroy, "ghost", width=110)
        cancel.pack(side="right", padx=(8, 0))
        go = w.button(row, "Usuń wszystko", lambda: start(), "danger", width=150)
        go.pack(side="right")

        def start():
            if not chk.get():
                status.configure(text="Zaznacz przełącznik „Rozumiem…”, aby kontynuować.", text_color=c.warning)
                return
            why = reason.get() if reason.get() != self.PURGE_REASONS[0] else "(nie podano)"
            log.info("Usuwanie aplikacji na życzenie użytkownika. Powód: %s | %s", why, note.get().strip()[:200])
            go.configure(state="disabled")
            cancel.configure(state="disabled")
            status.configure(text="Pracuję…", text_color=c.muted)

            def work():
                from ... import purge
                return purge.purge(self.app.settings, lambda m: self.after(0, lambda: status.configure(text=m, text_color=c.muted)))

            def done(_res):
                status.configure(text="Gotowe. Aplikacja zamknie się i usunie resztę plików.", text_color=c.success)
                self.after(1800, self.app.quit_app)

            def fail(e):
                status.configure(text=f"Nie udało się usunąć: {e}", text_color=c.danger)
                go.configure(state="normal")
                cancel.configure(state="normal")
            self.app.bg.run(work, done, fail)

        top.update_idletasks()
        w.place_over(top, self.winfo_toplevel(), 500, box.winfo_reqheight() + 32)
        try:
            top.after(50, lambda: (top.lift(), top.focus_force(), top.grab_set()))
        except Exception:
            pass

    def on_show(self) -> None:
        self._sync()

    def _sync(self) -> None:
        a = self.app
        txt = {"idle": "Nie sprawdzano jeszcze w tej sesji.", "checking": "Sprawdzanie aktualizacji…",
               "uptodate": f"Masz najnowszą wersję ({VERSION}).", "downloading": a.update_text,
               "ready": a.update_text + " Uruchom ponownie aplikację, aby ją zainstalować.", "error": a.update_text}
        col = {"error": c.danger, "ready": c.success, "uptodate": c.success}.get(a.update_state, c.muted)
        self.state.configure(text=txt.get(a.update_state, ""), text_color=col)
        if a.update_state == "downloading":
            self.bar.pack(fill="x", padx=22, pady=(0, 6), before=self.btn_check.master)
            self.bar.set(a.update_progress)
        else:
            self.bar.pack_forget()
        busy = a.update_state in ("checking", "downloading")
        self.btn_check.configure(state="disabled" if busy else "normal")
        if a.update_state == "ready":
            self.btn_restart.pack(side="left", padx=8)
        else:
            self.btn_restart.pack_forget()

    # ------------------------------------------------------------------ profile
    def export_profile(self) -> None:
        path = fd.asksaveasfilename(parent=self, title="Zapisz profil", defaultextension=".pouprofile",
                                    initialfile="moj-profil.pouprofile",
                                    filetypes=[("Profil Aderis Boost", "*.pouprofile"), ("JSON", "*.json")])
        if not path:
            return

        def work():
            states = {t.id: winsys.tweak_state(t) for t in winsys.TWEAKS}
            return profiles.export_profile(self.app.settings.get, states, "Mój profil", VERSION)

        def done(prof):
            try:
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(prof, f, indent=2, ensure_ascii=False)
                self.app.toast.show("Profil zapisany. Możesz go wysłać znajomym.", "ok")
            except OSError as e:
                self.app.toast.show(f"Nie udało się zapisać pliku: {e}", "err", 6000)

        self.app.bg.run(work, done, lambda e: self.app.toast.show(f"Błąd: {e}", "err"))

    def import_profile(self) -> None:
        path = fd.askopenfilename(parent=self, title="Wczytaj profil",
                                  filetypes=[("Profil Aderis Boost", "*.pouprofile *.json")])
        if not path:
            return
        try:
            with open(path, "rb") as f:
                raw = f.read(profiles.MAX_BYTES + 1)
            prof = profiles.parse(raw, [t.id for t in winsys.TWEAKS], [p["id"] for p in self.app.presets],
                                  fanmod.CURVES.keys())
        except (OSError, profiles.ProfileError) as e:
            self.app.toast.show(str(e), "err", 6000)
            return
        lines = profiles.describe(prof, {t.id: t.name for t in winsys.TWEAKS},
                                  {p["id"]: p.get("name", p["id"]) for p in self.app.presets},
                                  {k: v["name"] for k, v in fanmod.CURVES.items()}, automation.TASK_LABELS)
        if not w.confirm(self, f"Wczytać profil „{prof['name']}”?",
                         "\n".join("• " + ln for ln in lines) + "\n\nKażdą z optymalizacji możesz potem cofnąć jednym przełącznikiem.",
                         "Zastosuj"):
            return

        def work():
            msgs = []
            for tid in prof["tweaks"]:
                t = next(x for x in winsys.TWEAKS if x.id == tid)
                ok, msg = winsys.apply_tweak(t, self.app.settings)
                msgs.append(f"{t.name}: {'OK' if ok else msg}")
            profiles.apply_settings(prof, self.app.settings)
            return msgs

        def done(msgs):
            bad = [m for m in msgs if not m.endswith("OK")]
            self.app.toast.show("Profil zastosowany." + (f" Pominięto: {len(bad)} (brak uprawnień lub niedostępne)." if bad else ""),
                                "warn" if bad else "ok", 6000)
            pg = self.app.page("system")
            if pg:
                pg.on_show()

        self.app.bg.run(work, done, lambda e: self.app.toast.show(f"Błąd: {e}", "err"))
