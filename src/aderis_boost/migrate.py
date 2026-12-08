"""Migracja ze starej nazwy (ProUltimateOptimizer) na Aderis Boost.

Co robi (bez GUI, odporna na błędy - nic nie kasuje, dopóki nowa instalacja nie przejdzie jednego udanego startu):
  1. kopiuje dane użytkownika (ustawienia, Backups, config, raporty, logi) do %LOCALAPPDATA%\\AderisBoost,
  2. kopiuje bieżący folder aplikacji (app-X.Y.Z) i wstawia nowy launcher AderisBoost.exe,
  3. przepina skróty, autostart i wpis w „Aplikacje” na nowy launcher, usuwa stary wpis,
  4. uruchamia nowy launcher; stary katalog jest kasowany dopiero przy KOLEJNYM starcie nowej aplikacji (cleanup_legacy).
Gdyby cokolwiek zawiodło, aplikacja po prostu zostaje w starym katalogu (paths.install_root() robi to automatycznie)."""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Optional

from . import paths
from .version import APP_EXE, LAUNCHER_EXE, LEGACY_APP_EXE, LEGACY_APP_ID, LEGACY_LAUNCHER_EXE

log = logging.getLogger(__name__)

# Tego nie kopiujemy: stare wersje aplikacji, launcher (dostaje nowy), pliki tymczasowe, pobrane paczki.
_SKIP_PREFIXES = ("app-",)
_SKIP_NAMES = {LEGACY_LAUNCHER_EXE, LEGACY_LAUNCHER_EXE + ".old", LEGACY_LAUNCHER_EXE + ".new", "launcher.bak", "downloads",
               paths.MIGRATED_MARKER, ".migrate_failures"}


def sandbox() -> bool:
    return bool(os.environ.get("ADERIS_HOME"))


def needed(old: Optional[Path] = None, new: Optional[Path] = None) -> bool:
    old = old or paths.legacy_root()
    new = new or (paths.local_appdata() / paths.APP_ID)
    if not old.is_dir() or (new / paths.MIGRATED_MARKER).exists():
        return False
    return any(old.glob("app-*")) or (old / "settings.json").exists() or (old / "Backups").exists()


def _failures(new: Path) -> int:
    try:
        return int((new / ".migrate_failures").read_text().strip() or 0)
    except (OSError, ValueError):
        return 0


def migrate_data(old: Path, new: Path, say: Callable[[str], None] = lambda _m: None) -> list[str]:
    """Kopiuje dane użytkownika ze starego katalogu do nowego. Zwraca listę skopiowanych pozycji."""
    new.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for item in sorted(old.iterdir()):
        n = item.name
        if n in _SKIP_NAMES or n.startswith(_SKIP_PREFIXES) or n.endswith((".old", ".new", ".partial")):
            continue
        dest = new / n
        say(f"Kopiuję {n}…")
        if item.is_dir():
            shutil.copytree(item, dest, dirs_exist_ok=True)
        elif not dest.exists():
            shutil.copy2(item, dest)
        copied.append(n)
    return copied


def mark_done(new: Path, old: Path) -> None:
    (new / paths.MIGRATED_MARKER).write_text(f"from={old}\nat={time.strftime('%Y-%m-%d %H:%M:%S')}\n", encoding="utf-8")


def run_from_app(argv: Optional[list] = None) -> bool:
    """Wołane na samym początku main(). True = migracja się udała i nowy launcher już wystartował (ta instancja ma się zamknąć)."""
    if sandbox() or os.name != "nt" or not getattr(sys, "frozen", False):
        return False
    old, new = paths.legacy_root(), paths.local_appdata() / paths.APP_ID
    if not needed(old, new):
        return False
    if _failures(new) >= 3:
        log.warning("Migracja nieudana 3 razy - zostaję w starym katalogu")
        return False
    try:
        from . import background, install, shell
        cur_app = Path(sys.executable).resolve().parent
        dest = new / cur_app.name
        say = lambda m: log.info("Migracja: %s", m)  # noqa: E731
        new.mkdir(parents=True, exist_ok=True)
        migrate_data(old, new, say)
        if cur_app.parent.resolve() in (old.resolve(), new.resolve()):
            if cur_app.resolve() != dest.resolve():
                shutil.copytree(cur_app, dest, dirs_exist_ok=True)
        src = install.find_payload(LAUNCHER_EXE)
        if not src:
            raise RuntimeError("w paczce brak nowego launchera")
        install.replace_file(src, new / LAUNCHER_EXE)
        ico = install.find_payload("icon.ico")
        if ico:
            install.replace_file(ico, new / "app.ico")
        lp = new / LAUNCHER_EXE
        if not (dest / APP_EXE).exists():
            raise RuntimeError("kopia aplikacji jest niekompletna")
        icon = (new / "app.ico") if (new / "app.ico").exists() else None
        shell.create_shortcuts(lp, icon, True, True)
        from .version import VERSION
        shell.register_uninstall(new, VERSION, lp, icon)
        shell.unregister_legacy_uninstall()
        if background.autostart_enabled():
            background.set_autostart(True, lp)
        mark_done(new, old)
        subprocess.Popen([str(lp), *(argv if argv is not None else sys.argv[1:])], cwd=str(new), close_fds=True)
        log.info("Migracja zakończona - uruchomiono nowy launcher %s", lp)
        return True
    except Exception:
        log.exception("Migracja nie powiodła się - zostaję w starym katalogu")
        try:
            new.mkdir(parents=True, exist_ok=True)
            (new / ".migrate_failures").write_text(str(_failures(new) + 1))
        except OSError:
            pass
        return False


def cleanup_legacy() -> bool:
    """Po udanym starcie z nowego katalogu: kasuje stary katalog (z danymi - są już skopiowane). Bezpieczne: tylko jeśli
    znacznik .migrated istnieje, a my działamy z NOWEGO katalogu."""
    if sandbox() or os.name != "nt":
        return False
    old, new = paths.legacy_root(), paths.local_appdata() / paths.APP_ID
    if not old.is_dir() or not (new / paths.MIGRATED_MARKER).exists():
        return False
    try:
        if Path(sys.executable).resolve().is_relative_to(old.resolve()):
            return False
        if not (new / "settings.json").exists() and (old / "settings.json").exists():
            return False                                    # dane nie dotarły - nie ryzykujemy
    except Exception:
        return False
    from . import install
    install._delete_after_exit([old], kill_names=(LEGACY_APP_EXE, LEGACY_LAUNCHER_EXE))
    log.info("Zlecono usunięcie starego katalogu %s", old)
    return True
