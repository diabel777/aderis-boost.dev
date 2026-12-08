"""Co zajmuje miejsce na dysku i limit, który ustawiasz sam. Po przekroczeniu limitu aplikacja usuwa NAJSTARSZE kopie i raporty
(nigdy najnowsze i nigdy Twoich plików spoza folderu aplikacji)."""
from __future__ import annotations

import logging
import shutil
import time
from pathlib import Path

from . import paths, snapshot

log = logging.getLogger(__name__)

LIMIT_CHOICES_MB = [256, 512, 1024, 2048, 5120, 10240, 0]          # 0 = bez limitu
DEFAULT_LIMIT_MB = 2048


def limit_label(mb: int) -> str:
    if not mb:
        return "Bez limitu"
    return f"{mb // 1024} GB" if mb >= 1024 else f"{mb} MB"


def _dir_size(p: Path) -> int:
    total = 0
    try:
        for f in p.rglob("*"):
            try:
                if f.is_file() and not f.is_symlink():
                    total += f.stat().st_size
            except OSError:
                continue
    except OSError:
        pass
    return total


def usage() -> dict:
    """Bajty w kategoriach: backups (kopie programu), old_backups (starsze pliki Roblox), reports, logs, downloads, total."""
    snaps = snapshot.snapshots_dir()
    b_all = _dir_size(paths.backups_dir())
    b_snap = _dir_size(snaps)
    out = {"backups": b_snap, "old_backups": max(0, b_all - b_snap), "reports": _dir_size(paths.reports_dir()),
           "logs": _dir_size(paths.logs_dir()), "downloads": _dir_size(paths.downloads_dir())}
    out["total"] = sum(out.values())
    return out


def _old_reports() -> list[tuple[float, Path]]:
    d = paths.reports_dir()
    items = []
    if d.is_dir():
        for f in d.iterdir():
            try:
                if f.is_file() and not f.is_symlink() and f.suffix.lower() in (".html", ".txt", ".json"):
                    items.append((f.stat().st_mtime, f))
            except OSError:
                continue
    return sorted(items)                                 # od najstarszych


def enforce(limit_mb: int, keep_snapshots: int = 2) -> int:
    """Zwalnia miejsce do limitu. Zwraca liczbę zwolnionych bajtów. Zawsze zostają ostatnie `keep_snapshots` kopie."""
    if not limit_mb:
        return 0
    limit = limit_mb * 1024 * 1024
    freed = 0
    u = usage()
    total = u["total"]
    # 1) pliki tymczasowe (podgląd raportów, pobrane z chmury)
    for tmp in (paths.reports_dir() / "_podglad", paths.reports_dir() / "_z_chmury", paths.downloads_dir()):
        if total <= limit:
            break
        s = _dir_size(tmp)
        if s:
            shutil.rmtree(tmp, ignore_errors=True)
            freed += s
            total -= s
    # 2) najstarsze raporty
    for _t, f in _old_reports():
        if total <= limit:
            break
        try:
            s = f.stat().st_size
            f.unlink()
            freed += s
            total -= s
        except OSError:
            continue
    # 3) najstarsze kopie (ostatnie zostają)
    snaps = snapshot.list_snapshots()
    for s_ in reversed(snaps[keep_snapshots:]):
        if total <= limit:
            break
        sz = _dir_size(s_.path)
        snapshot.delete(s_)
        freed += sz
        total -= sz
    if freed:
        log.info("Limit dysku: zwolniono %s bajtów", freed)
    return freed
