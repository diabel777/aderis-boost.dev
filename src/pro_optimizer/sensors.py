"""Odczyty całego komputera dla zwykłego człowieka: procesor, karta graficzna, pamięć, dyski, sieć, wentylatory.

Zasada: pokazujemy tylko to, co Windows udostępnia BEZ własnego sterownika jądra (te bywają blokowane przez anty-cheaty).
Gdy czegoś nie da się odczytać (np. temperatura CPU na części płyt), mówimy to wprost - nigdy nie zgadujemy.

Szybkie odczyty (psutil) są natychmiastowe; wolne (temperatura CPU, dyski przez PowerShell) czyta wątek w tle co kilkanaście sekund."""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Optional

from . import hw

log = logging.getLogger(__name__)

# poziom: 0 = ok, 1 = ciepło/uwaga, 2 = gorąco/problem
OK, WARN, HOT = 0, 1, 2
LEVEL_WORD = {OK: "W normie", WARN: "Uwaga", HOT: "Za gorąco"}


def temp_level(kind: str, t: Optional[float]) -> int:
    if t is None:
        return OK
    lim = {"cpu": (75, 88), "gpu": (72, 83), "disk": (50, 65)}.get(kind, (75, 88))
    return HOT if t >= lim[1] else (WARN if t >= lim[0] else OK)


def temp_text(kind: str, t: Optional[float]) -> str:
    if t is None:
        return "brak odczytu"
    lv = temp_level(kind, t)
    if kind == "disk":
        return {OK: "Chłodno - wszystko dobrze.", WARN: "Ciepło. Zadbaj o przepływ powietrza w obudowie.", HOT: "Za gorąco dla dysku! Sprawdź wentylację."}[lv]
    return {OK: "Spokojnie - temperatura w normie.", WARN: "Ciepło - pod obciążeniem to normalne, ale pilnuj wentylacji.",
            HOT: "Bardzo gorąco! Zmniejsz obciążenie i sprawdź, czy wentylatory kręcą się i nie są zakurzone."}[lv]


def load_level(pct: Optional[float]) -> int:
    if pct is None:
        return OK
    return HOT if pct >= 95 else (WARN if pct >= 80 else OK)


def load_text(pct: Optional[float]) -> str:
    lv = load_level(pct)
    return {OK: "Obciążenie w normie.", WARN: "Mocno obciążone.", HOT: "Pracuje na 100% - coś je mocno wykorzystuje."}[lv]


@dataclass
class Disk:
    mount: str
    total: int
    used: int
    percent: float


@dataclass
class Reading:
    cpu_load: Optional[float] = None
    cpu_freq_mhz: Optional[float] = None
    cpu_cores: int = 0
    cpu_threads: int = 0
    cpu_temp: Optional[float] = None
    ram_percent: Optional[float] = None
    ram_used: int = 0
    ram_total: int = 0
    swap_percent: Optional[float] = None
    disks: list[Disk] = field(default_factory=list)
    disk_read_mbs: float = 0.0
    disk_write_mbs: float = 0.0
    disk_drives: list[dict] = field(default_factory=list)        # [{name, temp, health, wear, media}]
    net_down_mbps: float = 0.0
    net_up_mbps: float = 0.0
    battery_percent: Optional[float] = None
    battery_plugged: Optional[bool] = None
    top_procs: list[tuple[str, float]] = field(default_factory=list)


class SlowPoller:
    """Wątek w tle: temperatura CPU i stan dysków (PowerShell jest wolny - nie wolno go wołać z wątku UI)."""

    def __init__(self, interval: float = 15.0):
        self.interval = interval
        self.cpu_temp: Optional[float] = None
        self.drives: list[dict] = []
        self.active = False
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

    def start(self) -> None:
        self.active = True
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, daemon=True, name="sensors-slow")
        self._thread.start()

    def stop(self) -> None:
        self.active = False

    def _loop(self) -> None:
        while True:
            if self.active:
                try:
                    self.poll_once()
                except Exception:  # noqa: BLE001
                    log.debug("slow sensors", exc_info=True)
                time.sleep(self.interval)
            else:
                time.sleep(1.0)
                if not self.active:
                    return          # wątek kończy się, gdy strona jest zamknięta (start() uruchomi go ponownie)

    def poll_once(self) -> None:
        t = hw.cpu_temp()
        drives = read_drives()
        with self._lock:
            self.cpu_temp, self.drives = t, drives


def read_drives() -> list[dict]:
    """Dyski fizyczne: nazwa, typ, zdrowie i (jeśli Windows podaje) temperatura oraz zużycie SSD."""
    from . import ps
    if not ps.IS_WINDOWS:
        return []
    script = ("Get-PhysicalDisk | ForEach-Object { $r = $null; try { $r = $_ | Get-StorageReliabilityCounter -ErrorAction Stop } catch {}; "
              "[pscustomobject]@{Name=$_.FriendlyName; Media=[string]$_.MediaType; Health=[string]$_.HealthStatus; Size=$_.Size; "
              "Temp=$r.Temperature; Wear=$r.Wear} } | ConvertTo-Json")
    try:
        ok, data = ps.run_json(script, 25)
    except Exception:  # noqa: BLE001
        return []
    out = []
    for d in (data if ok and isinstance(data, list) else []):
        if not isinstance(d, dict):
            continue
        t = d.get("Temp")
        out.append({"name": str(d.get("Name") or "Dysk"), "media": str(d.get("Media") or ""), "health": str(d.get("Health") or ""),
                    "size": int(d.get("Size") or 0), "temp": float(t) if isinstance(t, (int, float)) and 0 < t < 120 else None,
                    "wear": d.get("Wear") if isinstance(d.get("Wear"), (int, float)) else None})
    return out


class Hub:
    """Zbiera wszystkie odczyty; read() jest szybkie i bezpieczne do wołania z wątku w tle co 1-2 s."""

    def __init__(self):
        self.slow = SlowPoller()
        self._prev_io = None
        self._prev_net = None
        self._prev_t = 0.0

    def read(self) -> Reading:
        r = Reading()
        try:
            import psutil
        except ImportError:
            return r
        now = time.time()
        try:
            r.cpu_load = psutil.cpu_percent(interval=None)
            f = psutil.cpu_freq()
            r.cpu_freq_mhz = f.current if f else None
            r.cpu_cores = psutil.cpu_count(logical=False) or 0
            r.cpu_threads = psutil.cpu_count() or 0
            vm = psutil.virtual_memory()
            r.ram_percent, r.ram_used, r.ram_total = vm.percent, vm.used, vm.total
            r.swap_percent = psutil.swap_memory().percent
        except Exception:  # noqa: BLE001
            pass
        try:
            seen = set()
            for p in psutil.disk_partitions(all=False):
                if "cdrom" in p.opts or not p.fstype or p.mountpoint in seen:
                    continue
                seen.add(p.mountpoint)
                u = psutil.disk_usage(p.mountpoint)
                r.disks.append(Disk(p.mountpoint, u.total, u.used, u.percent))
        except Exception:  # noqa: BLE001
            pass
        dt = max(0.2, now - self._prev_t) if self._prev_t else 0
        try:
            io, net = psutil.disk_io_counters(), psutil.net_io_counters()
            if self._prev_io and dt and io:
                r.disk_read_mbs = max(0.0, (io.read_bytes - self._prev_io.read_bytes) / dt / 1e6)
                r.disk_write_mbs = max(0.0, (io.write_bytes - self._prev_io.write_bytes) / dt / 1e6)
            if self._prev_net and dt and net:
                r.net_down_mbps = max(0.0, (net.bytes_recv - self._prev_net.bytes_recv) * 8 / dt / 1e6)
                r.net_up_mbps = max(0.0, (net.bytes_sent - self._prev_net.bytes_sent) * 8 / dt / 1e6)
            self._prev_io, self._prev_net, self._prev_t = io, net, now
        except Exception:  # noqa: BLE001
            pass
        try:
            b = psutil.sensors_battery()
            if b:
                r.battery_percent, r.battery_plugged = b.percent, b.power_plugged
        except Exception:  # noqa: BLE001
            pass
        try:
            procs = []
            for p in psutil.process_iter(["name", "memory_percent"]):
                mp = p.info.get("memory_percent")
                if mp and p.info.get("name"):
                    procs.append((p.info["name"], float(mp)))
            agg: dict[str, float] = {}
            for n, m in procs:
                agg[n] = agg.get(n, 0) + m
            r.top_procs = sorted(agg.items(), key=lambda x: -x[1])[:3]
        except Exception:  # noqa: BLE001
            pass
        with self.slow._lock:
            r.cpu_temp, r.disk_drives = self.slow.cpu_temp, list(self.slow.drives)
        return r
