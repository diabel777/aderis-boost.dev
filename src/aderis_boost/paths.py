"""Ścieżki aplikacji. Wszystko per-użytkownik (LOCALAPPDATA) - nie wymaga admina."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from .version import APP_ID, LEGACY_APP_ID


def local_appdata() -> Path:
    v = os.environ.get("LOCALAPPDATA")
    return Path(v) if v else Path.home() / "AppData" / "Local"


MIGRATED_MARKER = ".migrated"


def legacy_root() -> Path:
    """Stary katalog instalacji z czasów nazwy ProUltimateOptimizer."""
    return local_appdata() / LEGACY_APP_ID


def install_root() -> Path:
    """Katalog instalacji: %LOCALAPPDATA%\\AderisBoost (ADERIS_HOME tylko do testów).

    Dopóki istnieje stara instalacja (ProUltimateOptimizer), a migracja jeszcze się nie udała (brak znacznika .migrated),
    aplikacja zostaje w starym katalogu - nic się nie gubi, a migracja ponawia próbę przy kolejnych startach."""
    override = os.environ.get("ADERIS_HOME")
    if override:
        return Path(override)
    new = local_appdata() / APP_ID
    old = legacy_root()
    if os.name == "nt" and old.exists() and not (new / MIGRATED_MARKER).exists():
        return old
    return new


def backups_dir() -> Path:
    return install_root() / "Backups"       # ta sama nazwa co w v3.x - kopie zostają


def logs_dir() -> Path:
    return install_root() / "logs"


def config_dir() -> Path:
    """Tu leżą Twoje pliki do customizacji (theme.json, apps.user.json, presets.user.json)."""
    return install_root() / "config"


def downloads_dir() -> Path:
    return install_root() / "downloads"


def reports_dir() -> Path:
    return install_root() / "reports"


def settings_file() -> Path:
    return install_root() / "settings.json"


def resource_dir() -> Path:
    """Katalog z domyślnymi plikami (config/, assets/) - w exe: _MEIPASS, w dev: korzeń repo."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[2]


def ensure_dirs() -> None:
    for d in (install_root(), backups_dir(), logs_dir(), config_dir(), downloads_dir()):
        d.mkdir(parents=True, exist_ok=True)
