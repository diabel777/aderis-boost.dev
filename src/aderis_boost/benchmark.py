"""Szybki benchmark komputera: procesor, pamięć RAM, dysk (+ opis karty graficznej). Czysty Python - bez sterowników, bez
niczego, co mogłoby zostać wzięte za cheat. Testy są krótkie (ok. 20 s łącznie) i nie ruszają niczego poza własnym plikiem
tymczasowym, który jest usuwany. Wyniki to punkty ORIENTACYJNE do porównań „przed i po” na tym samym komputerze."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import random
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from . import paths

log = logging.getLogger(__name__)
Progress = Callable[[str, float], None]

HISTORY_MAX = 12


# --------------------------------------------------------------------------- procesor
def _hash_worker(deadline: float, out: list, idx: int, buf: bytes) -> None:
    n = 0
    h = hashlib.sha256
    while time.perf_counter() < deadline:
        h(buf).digest()                    # hashlib zwalnia GIL dla dużych bloków - wątki liczą naprawdę równolegle
        n += len(buf)
    out[idx] = n


def _cpu_run(seconds: float, threads: int) -> float:
    buf = os.urandom(1 << 20)
    out = [0] * threads
    t0 = time.perf_counter()
    deadline = t0 + seconds
    ts = [threading.Thread(target=_hash_worker, args=(deadline, out, i, buf)) for i in range(threads)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    return sum(out) / (time.perf_counter() - t0) / 1e6          # MB/s


def bench_cpu(seconds: float = 3.0, progress: Optional[Progress] = None) -> dict:
    cores = os.cpu_count() or 1
    if progress:
        progress("Procesor: jeden wątek…", 0.05)
    single = _cpu_run(seconds, 1)
    if progress:
        progress("Procesor: wszystkie wątki…", 0.20)
    multi = _cpu_run(seconds, cores)
    return {"single_mbps": round(single, 1), "multi_mbps": round(multi, 1), "threads": cores,
            "score": round(single * 0.5 + multi * 0.1, 0)}


# --------------------------------------------------------------------------- pamięć
def bench_ram(size_mb: int = 192, passes: int = 6, progress: Optional[Progress] = None) -> dict:
    if progress:
        progress("Pamięć RAM…", 0.45)
    n = size_mb << 20
    a = bytearray(os.urandom(1 << 20)) * size_mb
    b = bytearray(n)
    mv_a, mv_b = memoryview(a), memoryview(b)
    best = 0.0
    for _ in range(passes):
        t0 = time.perf_counter()
        mv_b[:] = mv_a                                              # memcpy w C
        dt = time.perf_counter() - t0
        best = max(best, (2 * n) / dt / 1e9)                         # odczyt + zapis
    del a, b, mv_a, mv_b
    return {"gbps": round(best, 1), "score": round(best * 40, 0)}


# --------------------------------------------------------------------------- dysk
def bench_disk(folder: Optional[Path] = None, size_mb: int = 256, progress: Optional[Progress] = None) -> dict:
    folder = Path(folder) if folder else Path(tempfile.gettempdir())
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"aderis-bench-{os.getpid()}.tmp"
    chunk = os.urandom(4 << 20)
    total = size_mb << 20
    res = {"write_mbps": None, "read_mbps": None, "iops_4k": None, "score": 0}
    try:
        if progress:
            progress("Dysk: zapis…", 0.65)
        t0 = time.perf_counter()
        with open(path, "wb", buffering=0) as f:
            done = 0
            while done < total:
                f.write(chunk)
                done += len(chunk)
            f.flush()
            os.fsync(f.fileno())
        res["write_mbps"] = round(total / (time.perf_counter() - t0) / 1e6, 0)
        if progress:
            progress("Dysk: odczyt…", 0.78)
        t0 = time.perf_counter()
        with open(path, "rb", buffering=0) as f:
            while f.read(4 << 20):
                pass
        res["read_mbps"] = round(total / (time.perf_counter() - t0) / 1e6, 0)     # może korzystać z pamięci podręcznej systemu
        if progress:
            progress("Dysk: losowy odczyt 4 KB…", 0.88)
        rnd = random.Random(1)
        n_ops, t0 = 0, time.perf_counter()
        with open(path, "rb", buffering=0) as f:
            while time.perf_counter() - t0 < 1.5:
                f.seek(rnd.randrange(0, total - 4096) & ~4095)
                f.read(4096)
                n_ops += 1
        res["iops_4k"] = round(n_ops / (time.perf_counter() - t0), 0)
        # odczyt i IOPS często idą z pamięci podręcznej systemu - dostają niski i ograniczony udział w wyniku
        res["score"] = round(res["write_mbps"] * 2 + min(res["read_mbps"], 3000) * 0.2 + min(res["iops_4k"], 100000) * 0.005, 0)
    finally:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    return res


# --------------------------------------------------------------------------- opis sprzętu / GPU
def system_info() -> dict:
    info = {"os": platform.platform(), "cpu": platform.processor() or platform.machine(), "cores": os.cpu_count() or 1,
            "ram_gb": None, "gpus": [], "gpu_detail": None}
    try:
        import psutil  # type: ignore
        info["ram_gb"] = round(psutil.virtual_memory().total / 2 ** 30, 1)
    except Exception:
        pass
    try:
        from . import hw, ps
        if os.name == "nt":
            ok, data = ps.run_json("Get-CimInstance Win32_Processor | Select-Object -First 1 Name,NumberOfCores,NumberOfLogicalProcessors | ConvertTo-Json", 20)
            if ok and data:
                row = data[0] if isinstance(data, list) else data
                info["cpu"] = str(row.get("Name", info["cpu"])).strip()
                info["cores"] = f"{row.get('NumberOfCores', '?')} rdzeni / {row.get('NumberOfLogicalProcessors', '?')} wątków"
        info["gpus"] = hw.gpu_names_wmi()
        s = hw.nvml().sample(0) if hw.nvml().available else None
        if s:
            info["gpu_detail"] = {"name": s.name, "vram_gb": round(s.mem_total / 2 ** 30, 1) if s.mem_total else None,
                                  "temp": s.temp, "core_mhz": s.core_mhz, "mem_mhz": s.mem_mhz, "power_w": s.power_w}
    except Exception:
        log.debug("system_info", exc_info=True)
    return info


def run_all(progress: Optional[Progress] = None, folder: Optional[Path] = None) -> dict:
    t0 = time.time()
    res = {"when": time.strftime("%Y-%m-%d %H:%M"), "info": system_info()}
    res["cpu"] = bench_cpu(progress=progress)
    res["ram"] = bench_ram(progress=progress)
    try:
        res["disk"] = bench_disk(folder, progress=progress)
    except OSError as e:
        res["disk"] = {"error": str(e), "score": 0}
    res["total"] = int(res["cpu"]["score"] + res["ram"]["score"] + res["disk"].get("score", 0))
    res["seconds"] = round(time.time() - t0, 1)
    if progress:
        progress("Gotowe", 1.0)
    return res


# --------------------------------------------------------------------------- historia
def _file() -> Path:
    return paths.install_root() / "benchmarks.json"


def load_history() -> list[dict]:
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def save_result(res: dict) -> list[dict]:
    hist = (load_history() + [res])[-HISTORY_MAX:]
    try:
        _file().parent.mkdir(parents=True, exist_ok=True)
        _file().write_text(json.dumps(hist, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        log.warning("Nie zapisano historii benchmarku", exc_info=True)
    return hist


def compare(prev: Optional[dict], cur: dict) -> dict:
    """Zmiana w % względem poprzedniego testu (dodatnia = lepiej)."""
    if not prev:
        return {}
    out = {}
    for k, get in (("cpu", lambda r: r["cpu"]["score"]), ("ram", lambda r: r["ram"]["score"]),
                   ("disk", lambda r: r["disk"].get("score", 0)), ("total", lambda r: r["total"])):
        try:
            a, b = get(prev), get(cur)
            if a:
                out[k] = round((b - a) / a * 100, 1)
        except (KeyError, TypeError):
            pass
    return out


def to_text(res: dict) -> str:
    i = res.get("info", {})
    d = res.get("disk", {})
    lines = [f"Aderis Boost - benchmark {res.get('when', '')}",
             f"Procesor: {i.get('cpu')} ({i.get('cores')})", f"RAM: {i.get('ram_gb')} GB",
             f"Karta graficzna: {', '.join(i.get('gpus') or []) or 'brak danych'}", "",
             f"Procesor: {res['cpu']['score']:.0f} pkt (1 wątek {res['cpu']['single_mbps']} MB/s, wszystkie {res['cpu']['multi_mbps']} MB/s)",
             f"RAM: {res['ram']['score']:.0f} pkt ({res['ram']['gbps']} GB/s)",
             f"Dysk: {d.get('score', 0):.0f} pkt (zapis {d.get('write_mbps')} MB/s, odczyt {d.get('read_mbps')} MB/s, 4K {d.get('iops_4k')} IOPS)",
             f"RAZEM: {res['total']} pkt"]
    return "\n".join(lines)
