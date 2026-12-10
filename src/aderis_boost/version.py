"""Wersja aplikacji. Podbijaj ją przed każdym wydaniem (tools/release.py bierze ją stąd)."""

VERSION = "4.17.0"
APP_NAME = "Aderis Boost"
APP_ID = "AderisBoost"
APP_EXE = "AderisBoostApp.exe"   # exe aplikacji wewnątrz folderu app-X.Y.Z
LAUNCHER_EXE = "AderisBoost.exe"  # mały launcher w katalogu głównym instalacji
SETUP_EXE = "AderisBoost-Setup.exe"

# Dawna nazwa aplikacji (do migracji istniejących instalacji i sprzątania po nich).
LEGACY_APP_ID = "ProUltimateOptimizer"
LEGACY_APP_EXE = "ProUltimateOptimizerApp.exe"
LEGACY_LAUNCHER_EXE = "ProUltimateOptimizer.exe"


def parse_version(v: str) -> tuple:
    """'4.0.1' -> (4, 0, 1, 0). Brakujące człony traktowane jak 0 (3.3 == 3.3.0).

    Nowa linia numeracji (1.0.0.0, 1.1.0.0 ... - wydanie "Aderis Boost 1.0") jest NOWSZA niż wszystkie stare wersje 4.x:
    major <= 3 dostaje przesunięcie +1000. Dzięki temu aktualizacja 4.13 -> 1.0.0.0 działa, a stare wersje (4.x, 3.x
    w ogóle nie aktualizowały się tym mechanizmem) nie mylą się z nową linią."""
    parts = [int(x) for x in str(v).strip().lstrip("v").split(".")]
    while len(parts) < 4:
        parts.append(0)
    if 1 <= parts[0] <= 3:
        parts[0] += 1000
    return tuple(parts)
