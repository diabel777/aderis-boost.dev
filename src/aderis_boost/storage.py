"""Gdzie zapisują się dane (kopie zapasowe, raporty, testy): Dysk, Chmura albo oba naraz. Wszystko dzieje się samo.

Ustawienie "storage_mode": "both" (domyślnie) | "disk" | "cloud". Gdy wybrano chmurę, a nie jesteś zalogowany,
dane i tak zapisują się na dysku (żeby nic nie przepadło) - aplikacja mówi o tym wprost."""
from __future__ import annotations

import threading
import time
from typing import Callable

from . import cloud

MODES = [("both", "Dysk i chmura"), ("disk", "Tylko dysk"), ("cloud", "Tylko chmura")]
MODE_HELP = {
    "both": "Dane zapisują się na dysku komputera i w chmurze (najbezpieczniej).",
    "disk": "Dane zostają tylko na tym komputerze. Nic nie jest wysyłane.",
    "cloud": "Dane trafiają tylko do chmury (nic nie zajmuje miejsca na dysku). Wymaga konta Aderis.",
}
LABEL_DISK, LABEL_CLOUD, LABEL_BOTH = "Dysk", "Chmura", "Dysk + Chmura"


def mode(settings) -> str:
    m = settings.get("storage_mode", None)
    if m not in ("both", "disk", "cloud"):
        m = "both" if settings.get("cloud_sync", True) else "disk"      # migracja ze starego przełącznika
    return m


def plan(settings) -> tuple[bool, bool]:
    """(zapisz_na_dysk, zapisz_do_chmury) po uwzględnieniu logowania."""
    m = mode(settings)
    linked = cloud.is_linked()
    to_cloud = m in ("both", "cloud") and linked
    to_disk = m in ("both", "disk") or not to_cloud        # bez chmury zawsze zostaje dysk
    return to_disk, to_cloud


def where_label(disk: bool, cloud_: bool) -> str:
    return LABEL_BOTH if disk and cloud_ else (LABEL_CLOUD if cloud_ else LABEL_DISK)


def mode_note(settings) -> str:
    m = mode(settings)
    if m in ("both", "cloud") and not cloud.is_linked():
        return "Nie jesteś zalogowany do chmury - na razie zapisuję tylko na dysku. Zaloguj się w Ustawieniach → Konto Aderis."
    return MODE_HELP[m]


class CloudIndex:
    """Podręczna lista rzeczy w chmurze (żeby nie pytać serwera przy każdym otwarciu strony)."""

    def __init__(self, ttl: float = 45.0):
        self.ttl = ttl
        self._data: dict[str, tuple[float, list[dict]]] = {}
        self._lock = threading.Lock()

    def invalidate(self, kind: str | None = None) -> None:
        with self._lock:
            if kind:
                self._data.pop(kind, None)
            else:
                self._data.clear()

    def get(self, kind: str, force: bool = False) -> list[dict]:
        """Blokuje (wołaj z wątku w tle). Bez logowania zwraca pustą listę; błąd sieci - ostatnią znaną listę."""
        if not cloud.is_linked():
            return []
        with self._lock:
            hit = self._data.get(kind)
        if hit and not force and time.time() - hit[0] < self.ttl:
            return hit[1]
        try:
            items = cloud.list_items(kind)
        except cloud.CloudError:
            return hit[1] if hit else []
        with self._lock:
            self._data[kind] = (time.time(), items)
        return items


index = CloudIndex()


def run_bg(app, fn: Callable, done: Callable | None = None, fail: Callable | None = None) -> None:
    app.bg.run(fn, done, fail)
