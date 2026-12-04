"""Automatyczne kopie zapasowe: tworzenie, zapis na dysk i/lub do chmury (zależnie od ustawienia) i wpis w dzienniku pobrań."""
from __future__ import annotations

import logging
import shutil
import tempfile
import time
from pathlib import Path
from typing import Optional

from . import cloud, downloadlog, roblox, snapshot, storage

log = logging.getLogger(__name__)
INTERVAL_DAYS = 7
KEEP_LOCAL = 20


def due(settings) -> bool:
    if not settings.get("auto_backup", True):
        return False
    return time.time() - float(settings.get("auto_backup_last", 0) or 0) > INTERVAL_DAYS * 86400


def create(settings, games: list[dict], label: str = "Automatyczna kopia") -> dict:
    """Tworzy pełną kopię (wszystkie części). Zwraca {'snapshot','disk','cloud','error'}; błąd chmury nie kasuje kopii z dysku."""
    inst = roblox.find_installs()
    rb = {k: (v.settings_path if v else None) for k, v in inst.items()}
    s = snapshot.create(list(snapshot.PARTS), roblox_settings=rb, games=games, label=label)
    settings.set("auto_backup_last", time.time())
    disk, want_cloud = storage.plan(settings)
    out = {"snapshot": s, "disk": True, "cloud": False, "error": None}
    if want_cloud:
        try:
            cloud.sync_snapshot(s)
            out["cloud"] = True
            storage.index.invalidate("backup")
        except cloud.CloudError as e:
            out["error"] = str(e)
            log.info("Kopia nie trafiła do chmury: %s", e)
    if not disk and out["cloud"]:
        snapshot.delete(s)                      # tryb „tylko chmura”: po udanym wysłaniu nic nie zostaje na dysku
        out["disk"] = False
    if out["disk"]:
        snapshot.prune(KEEP_LOCAL)
    where = storage.where_label(out["disk"], out["cloud"])
    downloadlog.add("backup", f"{label} ({len(s.files)} plików)", out["error"] or "", where, s.size, ok=out["error"] is None or out["disk"])
    return out


def fetch_cloud(item_id: int) -> tuple[snapshot.Snapshot, Path]:
    """Pobiera kopię z chmury do folderu tymczasowego i sprawdza sumy. Po użyciu usuń folder (cleanup)."""
    data = cloud.get_item(int(item_id))["data"]
    tmp = Path(tempfile.mkdtemp(prefix="aderis-kopia-"))
    try:
        cloud.unpack_to(data, tmp)
        s = snapshot.load(tmp)
        if not s or snapshot.verify(s):
            raise cloud.CloudError("Kopia z chmury jest uszkodzona - nie użyto jej.")
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    downloadlog.add("cloud", "Kopia pobrana z chmury do przywrócenia", "", "Chmura", s.size)
    return s, tmp


def cleanup(tmp: Optional[Path]) -> None:
    if tmp:
        shutil.rmtree(tmp, ignore_errors=True)
