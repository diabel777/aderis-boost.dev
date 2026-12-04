"""Dziennik pobrań: prosta lista „co, kiedy i skąd zostało pobrane / zapisane". Tylko wpisy tekstowe - żadnych plików.

Plik: %LOCALAPPDATA%\\ProUltimateOptimizer\\logs\\downloads.jsonl (jedna linia = jeden wpis). Ostatnie MAX_ENTRIES wpisów."""
from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path

from . import paths

log = logging.getLogger(__name__)
MAX_ENTRIES = 300
_lock = threading.Lock()

# rodzaje wpisów -> (etykieta po polsku)
KINDS = {
    "update": "Aktualizacja",
    "report": "Raport",
    "backup": "Kopia zapasowa",
    "cloud": "Chmura",
}


def _file() -> Path:
    return paths.logs_dir() / "downloads.jsonl"


def add(kind: str, title: str, detail: str = "", where: str = "", size: int = 0, ok: bool = True) -> None:
    """Dopisuje wpis. Nigdy nie rzuca wyjątku (log pobrań nie może psuć działania aplikacji)."""
    entry = {"t": time.time(), "kind": kind if kind in KINDS else "update", "title": str(title)[:120],
             "detail": str(detail)[:300], "where": where if where in ("Dysk", "Chmura", "Dysk + Chmura", "Serwer") else str(where)[:20],
             "size": int(size or 0), "ok": bool(ok)}
    try:
        with _lock:
            f = _file()
            f.parent.mkdir(parents=True, exist_ok=True)
            with f.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            _trim(f)
    except Exception as e:  # noqa: BLE001
        log.info("Nie zapisano wpisu w dzienniku pobrań: %s", e)


def _trim(f: Path) -> None:
    try:
        if f.stat().st_size < 120_000:
            return
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()[-MAX_ENTRIES:]
        f.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


def entries() -> list[dict]:
    """Wpisy od najnowszego."""
    out: list[dict] = []
    try:
        with _lock:
            text = _file().read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    for line in text.splitlines():
        try:
            d = json.loads(line)
            if isinstance(d, dict) and "t" in d:
                out.append(d)
        except ValueError:
            continue
    return list(reversed(out))[:MAX_ENTRIES]


def clear() -> None:
    try:
        with _lock:
            _file().unlink(missing_ok=True)
    except OSError:
        pass
