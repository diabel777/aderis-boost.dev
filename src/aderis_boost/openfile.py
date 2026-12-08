"""Otwieranie plików w domyślnym programie Windows (raport HTML -> przeglądarka). Zwraca (ok, komunikat)."""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import webbrowser
from pathlib import Path

log = logging.getLogger(__name__)


def open_path(path) -> tuple[bool, str]:
    p = Path(path)
    if not p.exists():
        return False, "Nie znaleziono pliku raportu."
    try:
        if hasattr(os, "startfile"):
            os.startfile(str(p))                     # noqa: S606  (Windows: domyślny program dla pliku)
            return True, ""
        if sys.platform == "darwin":
            subprocess.Popen(["open", str(p)])
            return True, ""
        if webbrowser.open(p.resolve().as_uri()):
            return True, ""
    except Exception as e:  # noqa: BLE001
        log.warning("open_path: %s", e)
    try:
        subprocess.Popen(["explorer", "/select,", str(p)])      # ostatnia deska ratunku: pokaż plik w Eksploratorze
        return True, "Nie udało się otworzyć przeglądarki - pokazuję plik w Eksploratorze."
    except Exception as e:  # noqa: BLE001
        return False, f"Nie udało się otworzyć pliku: {e}"
