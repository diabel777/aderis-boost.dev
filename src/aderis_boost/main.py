"""Punkt startowy aplikacji."""
from __future__ import annotations

import ctypes
import logging
import logging.handlers
import os
import sys
import time

from . import paths
from .version import APP_NAME, VERSION

_mutex = None


def setup_logging() -> None:
    paths.logs_dir().mkdir(parents=True, exist_ok=True)
    h = logging.handlers.RotatingFileHandler(paths.logs_dir() / "app.log", maxBytes=512 * 1024, backupCount=3, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(h)
    logging.getLogger(__name__).info("Start %s v%s (%s)", APP_NAME, VERSION, sys.executable)


def acquire_single_instance(wait: float = 0.0) -> bool:
    """Jedna instancja naraz. `wait` pozwala nowej instancji (np. po restarcie/UAC) poczekać na zamknięcie starej."""
    global _mutex
    if os.name != "nt":
        return True
    deadline = time.time() + wait
    while True:
        _mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\AderisBoost.SingleInstance")
        if ctypes.windll.kernel32.GetLastError() != 183:      # ERROR_ALREADY_EXISTS
            return True
        ctypes.windll.kernel32.CloseHandle(_mutex)
        if time.time() >= deadline:
            return False
        time.sleep(0.25)


def _want_admin() -> bool:
    """Ustawienie „zawsze jako administrator” (domyślnie włączone)."""
    try:
        from .settings import Settings
        return bool(Settings().get("always_admin", True))
    except Exception:
        return True


def _ensure_admin() -> bool:
    """Aplikacja ma działać jako administrator (pełne możliwości: wentylatory, podkręcanie, plan zasilania, usługi). Jeśli jeszcze
    nie jest, prosimy Windows o podniesienie (UAC) i kończymy tę instancję. Odmowa w UAC = działamy dalej bez uprawnień."""
    if os.name != "nt" or not getattr(sys, "frozen", False) or "--elevated" in sys.argv or "--no-elevate" in sys.argv:
        return False
    try:
        from . import winsys
        if winsys.is_admin() or not _want_admin():
            return False
        return bool(winsys.relaunch_as_admin(list(a for a in sys.argv[1:] if a != "--elevated")))
    except Exception:
        return False


def _drop_admin() -> bool:
    """Aplikacja ma działać jako zwykły użytkownik. Jeśli wystartowała z uprawnieniami admina, a nikt o to nie prosił
    (brak --elevated), uruchamiamy ją ponownie przez Eksploratora (bez podniesienia) i kończymy tę instancję."""
    if os.name != "nt" or not getattr(sys, "frozen", False) or "--elevated" in sys.argv:
        return False
    try:
        from . import winsys
        from .ps import system_exe
        if not winsys.is_admin():
            return False
        import subprocess
        subprocess.Popen([system_exe("explorer"), sys.executable], close_fds=True)
        return True
    except Exception:
        return False


def main() -> int:
    if "--app-audio" in sys.argv:                  # proces pomocniczy: nagrywa dźwięk jednej aplikacji (bez okna)
        i = sys.argv.index("--app-audio")
        from . import appaudio
        return appaudio.run_helper(int(sys.argv[i + 1]), sys.argv[i + 2])
    paths.ensure_dirs()
    setup_logging()
    from . import migrate
    if migrate.needed() and migrate.run_from_app():            # stara nazwa -> nowa; nowy launcher już wystartował
        return 0
    if _ensure_admin():
        logging.getLogger(__name__).info("Start bez uprawnień - uruchamiam ponownie jako administrator")
        return 0
    if not _want_admin() and _drop_admin():
        logging.getLogger(__name__).info("Start z uprawnieniami admina bez prośby - uruchamiam ponownie jako zwykły użytkownik")
        return 0
    if not acquire_single_instance(wait=8):
        from . import background
        if not background.signal_existing():        # działa w tle -> pokaż jej okno zamiast komunikatu
            try:
                ctypes.windll.user32.MessageBoxW(0, f"{APP_NAME} jest już uruchomiony.", APP_NAME, 0x40)
            except Exception:
                pass
        return 0
    from .ui.app import App
    App().mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
