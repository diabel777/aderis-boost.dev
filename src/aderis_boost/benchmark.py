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


METHOD = 2                       # wersja metody pomiaru - wyników różnych metod nie porównujemy
Emit = Callable[[str, float], None]      # (etap, bieżąca wartość) - do wykresu na żywo


# --------------------------------------------------------------------------- procesor
def _hash_worker(deadline: float, out: list, idx: int, buf: bytes) -> None:
    h = hashlib.sha256
    n = 0
    while time.perf_counter() < deadline:
        h(buf).digest()
        n += 1
        out[idx] = n


def _cpu_run(seconds: float, threads: int, emit: Optional[Emit] = None, stage: str = "") -> float:
    """SHA-256 na wielu wątkach (hashlib zwalnia GIL, więc to prawdziwe obciążenie rdzeni). Zwraca MB/s; co 0,25 s melduje próbkę."""
    buf = os.urandom(1 << 20)
    out = [0] * threads
    t0 = time.perf_counter()
    deadline = t0 + seconds
    ts = [threading.Thread(target=_hash_worker, args=(deadline, out, i, buf)) for i in range(threads)]
    for t in ts:
        t.start()
    last_n, last_t = 0, t0
    while any(t.is_alive() for t in ts):
        time.sleep(0.25)
        now, n = time.perf_counter(), sum(out)
        if emit and now > last_t:
            emit(stage, (n - last_n) / (now - last_t))        # 1 MiB na hash -> MB/s
        last_n, last_t = n, now
    for t in ts:
        t.join()
    return sum(out) / (time.perf_counter() - t0)


def bench_cpu(seconds: float = 3.0, progress: Optional[Progress] = None, emit: Optional[Emit] = None) -> dict:
    cores = os.cpu_count() or 1
    if progress:
        progress("Procesor: jeden wątek (SHA-256)…", 0.05)
    single = _cpu_run(seconds, 1, emit, "cpu1")
    if progress:
        progress(f"Procesor: wszystkie {cores} wątków…", 0.20)
    multi = _cpu_run(seconds, cores, emit, "cpuN")
    return {"single_mbps": round(single * 1.048576, 1), "multi_mbps": round(multi * 1.048576, 1), "threads": cores,
            "score": round(single * 1.048576 * 0.5 + multi * 1.048576 * 0.1, 0)}


# --------------------------------------------------------------------------- pamięć
def bench_ram(size_mb: int = 192, passes: int = 6, progress: Optional[Progress] = None, emit: Optional[Emit] = None) -> dict:
    if progress:
        progress("Pamięć RAM: kopiowanie bloków 192 MB…", 0.45)
    n = size_mb << 20
    a = bytearray(os.urandom(1 << 20)) * size_mb
    b = bytearray(n)
    mv_a, mv_b = memoryview(a), memoryview(b)
    best = 0.0
    for _ in range(passes):
        t0 = time.perf_counter()
        mv_b[:] = mv_a                                              # memcpy w C
        dt = time.perf_counter() - t0
        v = (2 * n) / dt / 1e9                                       # odczyt + zapis
        best = max(best, v)
        if emit:
            emit("ram", v)
    del a, b, mv_a, mv_b
    return {"gbps": round(best, 1), "score": round(best * 40, 0)}


# --------------------------------------------------------------------------- dysk (bez pamięci podręcznej systemu)
class _Direct:
    """Plik czytany/zapisywany z OMINIĘCIEM pamięci podręcznej systemu (Windows: FILE_FLAG_NO_BUFFERING, Linux: O_DIRECT), więc
    wynik to prawdziwa prędkość dysku, a nie RAM-u. Gdy system tego nie pozwoli, działamy normalnie i oznaczamy wynik jako
    zawyżony (`direct` = False) - nie udajemy, że jest rzetelny."""

    ALIGN = 4096

    def __init__(self, path: Path, write: bool):
        import mmap
        self.path, self.direct, self.h, self.fd = path, False, None, None
        self.buf = mmap.mmap(-1, 4 << 20)                        # pamięć wyrównana do strony - wymóg bezpośrednich operacji
        if write:
            self.buf.write(os.urandom(4 << 20))
        if os.name == "nt":
            try:
                self._open_nt(write)
                self.direct = True
                return
            except Exception:
                log.debug("direct I/O (nt) niedostępne", exc_info=True)
        else:
            try:
                flags = (os.O_WRONLY | os.O_CREAT | os.O_TRUNC) if write else os.O_RDONLY
                self.fd = os.open(path, flags | getattr(os, "O_DIRECT"))
                self.direct = True
                return
            except (OSError, AttributeError):
                log.debug("direct I/O (posix) niedostępne", exc_info=True)
        flags = (os.O_WRONLY | os.O_CREAT | os.O_TRUNC) if write else os.O_RDONLY
        self.fd = os.open(path, flags)

    def _open_nt(self, write: bool) -> None:
        import ctypes
        from ctypes import wintypes
        k = ctypes.windll.kernel32
        k.CreateFileW.restype = wintypes.HANDLE
        access = 0x40000000 if write else 0x80000000                 # GENERIC_WRITE / GENERIC_READ
        disp = 2 if write else 3                                     # CREATE_ALWAYS / OPEN_EXISTING
        flags = 0x20000000 | 0x80000000                              # NO_BUFFERING | WRITE_THROUGH
        h = k.CreateFileW(str(self.path), access, 1, None, disp, flags, None)
        if h in (None, wintypes.HANDLE(-1).value, -1):
            raise OSError("CreateFileW")
        self.h = h
        self._addr = ctypes.addressof(ctypes.c_char.from_buffer(self.buf))

    def pwrite(self, n: int, off: int) -> None:
        if self.h is not None:
            import ctypes
            from ctypes import wintypes
            k = ctypes.windll.kernel32
            k.SetFilePointerEx(self.h, ctypes.c_longlong(off), None, 0)
            done = wintypes.DWORD()
            if not k.WriteFile(self.h, ctypes.c_void_p(self._addr), n, ctypes.byref(done), None):
                raise OSError("WriteFile")
        else:
            os.pwrite(self.fd, memoryview(self.buf)[:n], off)

    def pread(self, n: int, off: int) -> int:
        if self.h is not None:
            import ctypes
            from ctypes import wintypes
            k = ctypes.windll.kernel32
            k.SetFilePointerEx(self.h, ctypes.c_longlong(off), None, 0)
            done = wintypes.DWORD()
            if not k.ReadFile(self.h, ctypes.c_void_p(self._addr), n, ctypes.byref(done), None):
                raise OSError("ReadFile")
            return done.value
        return os.preadv(self.fd, [memoryview(self.buf)[:n]], off)

    def sync(self) -> None:
        if self.h is not None:
            import ctypes
            ctypes.windll.kernel32.FlushFileBuffers(self.h)
        elif self.fd is not None:
            os.fsync(self.fd)

    def close(self) -> None:
        if self.h is not None:
            import ctypes
            ctypes.windll.kernel32.CloseHandle(self.h)
            self.h = None
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
        self.buf.close()


def bench_disk(folder: Optional[Path] = None, size_mb: int = 512, progress: Optional[Progress] = None, emit: Optional[Emit] = None) -> dict:
    folder = Path(folder) if folder else Path(tempfile.gettempdir())
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"aderis-bench-{os.getpid()}.tmp"
    chunk = 4 << 20
    total = size_mb << 20
    res = {"write_mbps": None, "read_mbps": None, "iops_4k": None, "direct": False, "score": 0}
    try:
        if progress:
            progress("Dysk: zapis sekwencyjny (bez pamięci podręcznej)…", 0.60)
        d = _Direct(path, True)
        res["direct"] = d.direct
        try:
            t0 = last_t = time.perf_counter()
            last_off = 0
            for off in range(0, total, chunk):
                d.pwrite(chunk, off)
                now = time.perf_counter()
                if emit and now - last_t >= 0.06:
                    emit("write", (off + chunk - last_off) / (now - last_t) / 1e6)
                    last_t, last_off = now, off + chunk
            d.sync()
            res["write_mbps"] = round(total / (time.perf_counter() - t0) / 1e6, 0)
        finally:
            d.close()
        if progress:
            progress("Dysk: odczyt sekwencyjny…", 0.74)
        d = _Direct(path, False)
        res["direct"] = res["direct"] and d.direct
        try:
            t0 = last_t = time.perf_counter()
            last_off = 0
            for off in range(0, total, chunk):
                d.pread(chunk, off)
                now = time.perf_counter()
                if emit and now - last_t >= 0.06:
                    emit("read", (off + chunk - last_off) / (now - last_t) / 1e6)
                    last_t, last_off = now, off + chunk
            res["read_mbps"] = round(total / (time.perf_counter() - t0) / 1e6, 0)
            if progress:
                progress("Dysk: losowy odczyt 4 KB (1 zapytanie naraz)…", 0.86)
            rnd = random.Random(1)
            n_ops, t0 = 0, time.perf_counter()
            last_t, last_n = t0, 0
            while time.perf_counter() - t0 < 2.5:
                d.pread(4096, rnd.randrange(0, total // 4096) * 4096)
                n_ops += 1
                now = time.perf_counter()
                if emit and now - last_t >= 0.25:
                    emit("iops", (n_ops - last_n) / (now - last_t))
                    last_t, last_n = now, n_ops
            res["iops_4k"] = round(n_ops / (time.perf_counter() - t0), 0)
        finally:
            d.close()
        res["score"] = round((res["write_mbps"] + res["read_mbps"]) / 2 * 0.8 + res["iops_4k"] * 0.01, 0)
    finally:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    return res


# --------------------------------------------------------------------------- karta graficzna i procesor przez kodowanie wideo (ffmpeg)
def _encode_fps(ffmpeg, enc: str, seconds: int = 5, size: str = "1920x1080", fps: int = 60) -> Optional[float]:
    """Ile klatek 1080p kodek koduje na sekundę. Używa zwykłego kodera (NVENC/AMF/QuickSync albo x264) - to prawdziwe obciążenie
    karty graficznej / procesora, bez sterowników i bez dotykania gier."""
    import subprocess
    from . import clips as cl
    frames = seconds * fps
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc2=s={size}:r={fps}:d={seconds}"]
    cmd += cl.encoder_args(enc, "normal")[:] + ["-pix_fmt", "yuv420p", "-f", "null", "-"]
    t0 = time.perf_counter()
    try:
        r = subprocess.run([str(x) for x in cmd], capture_output=True, timeout=120, creationflags=cl.NO_WINDOW)
    except Exception:
        return None
    dt = time.perf_counter() - t0
    return round(frames / dt, 1) if r.returncode == 0 and dt > 0 else None


def bench_gpu(progress: Optional[Progress] = None) -> dict:
    from . import clips as cl
    ff = cl.ffmpeg_exe()
    if not ff:
        return {"score": 0, "skipped": "no_ffmpeg"}
    if progress:
        progress("Karta graficzna: kodowanie wideo 1080p…", 0.72)
    enc = cl.detect_encoder(ff)
    out: dict = {"encoder": enc, "score": 0}
    fps = _encode_fps(ff, enc)
    if enc.startswith("lib"):                      # brak sprzętowego kodera: to byłby test procesora, nie karty - nie udajemy
        out["skipped"] = "no_hw_encoder"
        out["cpu_fps"] = fps
        return out
    if fps:
        out["fps"] = fps
        out["score"] = round(fps * 3, 0)
    if enc != "libx264":
        if progress:
            progress("Procesor: kodowanie wideo x264…", 0.88)
        out["cpu_fps"] = _encode_fps(ff, "libx264", 4)
    return out


def ram_modules() -> list[dict]:
    """Kości RAM: slot, pojemność, deklarowana i aktualna prędkość (czy działa EXPO/XMP)."""
    if os.name != "nt":
        return []
    try:
        from . import ps
        ok, data = ps.run_json("Get-CimInstance Win32_PhysicalMemory | Select-Object BankLabel,DeviceLocator,Capacity,Speed,ConfiguredClockSpeed,"
                               "Manufacturer,PartNumber | ConvertTo-Json", 20)
    except Exception:
        return []
    if not ok or not data:
        return []
    rows = data if isinstance(data, list) else [data]
    out = []
    for r in rows:
        try:
            out.append({"slot": str(r.get("DeviceLocator") or r.get("BankLabel") or "?"), "gb": round(int(r.get("Capacity") or 0) / 2 ** 30),
                        "rated": int(r.get("Speed") or 0), "now": int(r.get("ConfiguredClockSpeed") or 0),
                        "maker": str(r.get("Manufacturer") or "").strip(), "part": str(r.get("PartNumber") or "").strip()})
        except (TypeError, ValueError):
            continue
    if len({m["slot"] for m in out}) < len(out):          # np. dwa razy "DIMM 1" (kanał A i B) - numerujemy po kolei
        for n, m in enumerate(out, 1):
            m["slot"] = f"Slot {n}"
    return out


def rating(kind: str, value: float) -> str:
    """Słowna ocena (orientacyjna) - żeby liczba coś mówiła."""
    scale = {"cpu": (800, 2000, 3500, 5000), "ram": (600, 1000, 1400, 2000), "disk": (300, 1000, 2500, 4000),
             "gpu": (400, 1000, 2000, 3500)}.get(kind)
    if not scale or not value:
        return ""
    names = ("Podstawowy", "Dobry", "Bardzo dobry", "Świetny", "Topowy")
    return names[sum(value >= t for t in scale)]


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


def run_all(progress: Optional[Progress] = None, folder: Optional[Path] = None, emit: Optional[Emit] = None) -> dict:
    t0 = time.time()
    samples: dict[str, list] = {}

    def rec(stage: str, v: float) -> None:
        lst = samples.setdefault(stage, [])
        lst.append(round(v, 1))
        if emit:
            emit(stage, v)
    res = {"method": METHOD, "when": time.strftime("%Y-%m-%d %H:%M"), "info": system_info()}
    res["cpu"] = bench_cpu(progress=progress, emit=rec)
    res["ram"] = bench_ram(progress=progress, emit=rec)
    try:
        res["disk"] = bench_disk(folder, progress=progress, emit=rec)
    except OSError as e:
        res["disk"] = {"error": str(e), "score": 0}
    res["total_core"] = int(res["cpu"]["score"] + res["ram"]["score"] + res["disk"].get("score", 0))
    try:
        res["gpu"] = bench_gpu(progress)
    except Exception as e:  # noqa: BLE001
        log.debug("bench_gpu", exc_info=True)
        res["gpu"] = {"score": 0, "error": str(e)}
    res["ram_modules"] = ram_modules()
    res["total"] = int(res["total_core"] + res["gpu"].get("score", 0))
    res["samples"] = {k: v[-60:] for k, v in samples.items()}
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
    if not prev or prev.get("method") != cur.get("method"):          # inna metoda pomiaru = wyniki nieporównywalne
        return {}
    out = {}
    for k, get in (("cpu", lambda r: r["cpu"]["score"]), ("ram", lambda r: r["ram"]["score"]),
                   ("disk", lambda r: r["disk"].get("score", 0)), ("gpu", lambda r: r["gpu"]["score"] or None),
                   ("total", lambda r: r.get("total_core", r["total"]))):
        try:
            a, b = get(prev), get(cur)
            if a and b:
                out[k] = round((b - a) / a * 100, 1)
        except (KeyError, TypeError):
            pass
    return out


def to_text(res: dict) -> str:
    i = res.get("info", {})
    d = res.get("disk", {})
    g = res.get("gpu") or {}
    lines = [f"Aderis Boost - benchmark {res.get('when', '')}",
             f"Procesor: {i.get('cpu')} ({i.get('cores')})", f"RAM: {i.get('ram_gb')} GB",
             f"Karta graficzna: {', '.join(i.get('gpus') or []) or 'brak danych'}", "",
             f"Procesor: {res['cpu']['score']:.0f} pkt (1 wątek {res['cpu']['single_mbps']} MB/s, wszystkie {res['cpu']['multi_mbps']} MB/s)",
             f"RAM: {res['ram']['score']:.0f} pkt ({res['ram']['gbps']} GB/s)",
             f"Dysk: {d.get('score', 0):.0f} pkt (zapis {d.get('write_mbps')} MB/s, odczyt {d.get('read_mbps')} MB/s, 4K {d.get('iops_4k')} IOPS)",
             f"Karta graficzna (kodowanie 1080p, {g.get('encoder', '-')}): " + (f"{g.get('fps')} kl./s, {g.get('score'):.0f} pkt" if g.get("fps") else "nie testowano"),
             f"RAZEM: {res['total']} pkt"]
    return "\n".join(lines)
