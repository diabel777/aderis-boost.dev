"""Dźwięk pojedynczych aplikacji w klipach (Discord, gra, przeglądarka…) z osobną głośnością.

Jak to działa (bez sterowników, bez dotykania gier):
 - Windows 10 (2004+) / 11 ma oficjalny „Process Loopback" - pozwala nagrać dźwięk tylko jednego programu (z jego procesami
   potomnymi, np. wszystkich kart Chrome). Dla każdej aplikacji uruchamiamy mały proces pomocniczy, który zapisuje surowy dźwięk
   w kawałkach po 5 s, dopasowanych do zegara (każdy kawałek ma numer = czas / 5 s, więc wszystkie aplikacje są zgrane w czasie).
 - Przy zapisie klipu miksujemy kawałki z ostatnich sekund, każdy z własną głośnością, i doklejamy do obrazu (ffmpeg).
 - Głośność działa TYLKO w klipie - w twoich słuchawkach nic się nie zmienia.
Gdy pomocnik się wywali albo system jest za stary, klip powstaje po prostu bez dźwięku - aplikacja się nie zawiesza."""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger(__name__)
NT = os.name == "nt"
NO_WINDOW = 0x08000000 if NT else 0

RATE, CHANNELS, SAMPLE_BYTES = 48000, 2, 2
FRAME_BYTES = CHANNELS * SAMPLE_BYTES
SLOT_SECONDS = 5
SLOT_FRAMES = RATE * SLOT_SECONDS
SLOT_BYTES = SLOT_FRAMES * FRAME_BYTES

# (plik exe, nazwa, domyślna głośność w %, domyślnie włączone)
KNOWN_APPS = [
    ("RobloxPlayerBeta.exe", "Roblox", 100, True),
    ("Discord.exe", "Discord", 70, True),
    ("chrome.exe", "Google Chrome", 100, False),
    ("opera.exe", "Opera", 100, False),
    ("opera_gx.exe", "Opera GX", 100, False),
    ("msedge.exe", "Microsoft Edge", 100, False),
    ("firefox.exe", "Firefox", 100, False),
    ("brave.exe", "Brave", 100, False),
    ("Spotify.exe", "Spotify", 40, False),
]
FRIENDLY = {e.lower(): n for e, n, _v, _on in KNOWN_APPS}


SYSTEM = "__system__.exe"            # pseudo-program: cały dźwięk systemu (plan awaryjny)


def friendly(exe: str) -> str:
    if exe == SYSTEM:
        return "Cały dźwięk systemu"
    return FRIENDLY.get(exe.lower(), exe[:-4] if exe.lower().endswith(".exe") else exe)


def default_apps() -> dict:
    """{exe_małymi: {"on": bool, "vol": %}}"""
    return {e.lower(): {"on": on, "vol": v} for e, _n, v, on in KNOWN_APPS}


def supported() -> bool:
    """Process Loopback działa od Windows 10 build 19041 (2004)."""
    if not NT:
        return False
    try:
        return sys.getwindowsversion().build >= 19041
    except Exception:
        return False


# --------------------------------------------------------------------------- procesy
def running_exes() -> dict[str, int]:
    """{exe_małymi: pid głównego procesu} - główny = taki, którego rodzic nie jest tym samym programem (korzeń drzewa)."""
    try:
        import psutil
    except ImportError:
        return {}
    procs: dict[str, list] = {}
    for p in psutil.process_iter(["pid", "ppid", "name", "create_time"]):
        try:
            n = (p.info["name"] or "").lower()
            if n.endswith(".exe"):
                procs.setdefault(n, []).append(p.info)
        except Exception:
            continue
    out: dict[str, int] = {}
    for n, lst in procs.items():
        pids = {i["pid"] for i in lst}
        roots = [i for i in lst if i["ppid"] not in pids] or lst
        out[n] = min(roots, key=lambda i: i.get("create_time") or 0)["pid"]
    return out


def _alive(pid: int) -> bool:
    try:
        import psutil
        return psutil.pid_exists(pid)
    except ImportError:
        return True


# --------------------------------------------------------------------------- kawałki dźwięku na dysku
def slot_path(d: Path, slot: int) -> Path:
    return Path(d) / f"a_{slot}.pcm"


class SlotWriter:
    """Zapisuje strumień PCM w kawałkach po 5 s, według zegara ściennego (pozycja = czas * 48000)."""

    def __init__(self, d: Path, keep_slots: int = 40):
        self.d = Path(d)
        self.d.mkdir(parents=True, exist_ok=True)
        self.keep = keep_slots
        self.pos = int(time.time() * RATE)           # pozycja w klatkach od 1970
        self._fh = None
        self._slot = -1
        self._last_clean = 0.0

    def _open(self, slot: int):
        if self._fh:
            self._fh.close()
        p = slot_path(self.d, slot)
        self._fh = open(p, "r+b" if p.exists() else "w+b")
        self._slot = slot

    def write(self, data: bytes) -> None:
        while data:
            slot, off = divmod(self.pos, SLOT_FRAMES)
            if slot != self._slot:
                self._open(slot)
            n = min(len(data) // FRAME_BYTES, SLOT_FRAMES - off)
            if n <= 0:
                break
            self._fh.seek(off * FRAME_BYTES)
            self._fh.write(data[:n * FRAME_BYTES])
            data = data[n * FRAME_BYTES:]
            self.pos += n
        if self._fh:
            self._fh.flush()
        now = time.time()
        if now - self._last_clean > 10:
            self._last_clean = now
            self.clean()

    def pad_to_now(self, ahead_frames: int = 0, tolerance_frames: int = RATE // 25) -> None:
        """Brak próbek = cisza: wypełniamy zerami do bieżącej chwili (minus długość nadchodzącej paczki), żeby oś czasu się zgadzała."""
        gap = int(time.time() * RATE) - ahead_frames - self.pos
        if gap > tolerance_frames:
            self.write(b"\x00" * (min(gap, RATE * 2) * FRAME_BYTES))

    def clean(self) -> None:
        cur = int(time.time() // SLOT_SECONDS)
        for p in self.d.glob("a_*.pcm"):
            try:
                if int(p.stem[2:]) < cur - self.keep:
                    p.unlink()
            except (ValueError, OSError):
                pass

    def close(self) -> None:
        if self._fh:
            self._fh.close()
            self._fh = None


def read_range(d: Path, t_from: float, t_to: float) -> bytes:
    """Zwraca surowy PCM z przedziału czasu [t_from, t_to] (cisza tam, gdzie nic nie nagrano)."""
    start = int(t_from * RATE)
    frames = max(0, int(t_to * RATE) - start)
    out = bytearray()
    pos, left = start, frames
    while left > 0:
        slot, off = divmod(pos, SLOT_FRAMES)
        n = min(left, SLOT_FRAMES - off)
        chunk = b""
        p = slot_path(d, slot)
        try:
            with open(p, "rb") as fh:
                fh.seek(off * FRAME_BYTES)
                chunk = fh.read(n * FRAME_BYTES)
        except OSError:
            pass
        if len(chunk) < n * FRAME_BYTES:
            chunk += b"\x00" * (n * FRAME_BYTES - len(chunk))
        out += chunk
        pos += n
        left -= n
    return bytes(out)


def has_sound(pcm: bytes) -> bool:
    """Czy w nagraniu cokolwiek słychać (do pominięcia pustych ścieżek)."""
    return bool(pcm.strip(b"\x00"))


def mix_command(ffmpeg, video: Path, tracks: list, out: Path) -> list:
    """ffmpeg: obraz z `video` + dźwięk aplikacji -> `out` (AAC). tracks = [(plik_pcm, głośność, nazwa)].
    Ścieżka 1 = gotowy miks (to słychać w każdym odtwarzaczu), kolejne = osobne ścieżki programów w oryginalnej głośności -
    dzięki nim można je potem ściszać/wyciszać w edytorze."""
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", video]
    for t in tracks:
        cmd += ["-f", "s16le", "-ar", str(RATE), "-ac", str(CHANNELS), "-i", t[0]]
    parts, mixin, raws = [], [], []
    for i, t in enumerate(tracks, start=1):
        parts.append(f"[{i}:a]asplit=2[raw{i}][mi{i}]")
        parts.append(f"[mi{i}]volume={max(0.0, t[1]):.3f}[a{i}]")
        mixin.append(f"[a{i}]")
        raws.append(f"[raw{i}]")
    if len(tracks) == 1:
        parts.append(f"{mixin[0]}alimiter=limit=0.97[aout]")
    else:
        parts.append(f"{''.join(mixin)}amix=inputs={len(tracks)}:duration=longest:normalize=0,alimiter=limit=0.97[aout]")
    cmd += ["-filter_complex", ";".join(parts), "-map", "0:v", "-map", "[aout]", "-metadata:s:a:0", "handler_name=Miks"]
    if len(tracks) > 1:
        for k, t in enumerate(tracks, start=1):
            name = t[2] if len(t) > 2 else f"Ścieżka {k}"
            cmd += ["-map", raws[k - 1], f"-metadata:s:a:{k}", f"handler_name={name}"]
    return [*cmd, "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", out]


# --------------------------------------------------------------------------- menedżer (po stronie aplikacji)
class AppAudio:
    """Pilnuje procesów pomocniczych: po jednym na każdą włączoną i uruchomioną aplikację."""

    def __init__(self):
        self.base: Optional[Path] = None
        self.apps: dict = {}                     # {exe: {"on":..., "vol":...}}
        self.extra: set[str] = set()             # np. exe wykrytej gry - zawsze 100 %
        self._procs: dict[str, tuple[int, subprocess.Popen]] = {}
        self._stop = threading.Event()
        self._t: Optional[threading.Thread] = None
        self.errors: dict[str, str] = {}
        self._failed_logged: set[str] = set()

    def start(self, base: Path, apps: dict, extra=()) -> None:
        self.stop()
        if not supported():
            return
        self.base, self.apps, self.extra = Path(base), dict(apps), {e.lower() for e in extra}
        self.base.mkdir(parents=True, exist_ok=True)
        self._stop.clear()
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    def _targets(self) -> dict[str, float]:
        t = {e: max(0, int(v.get("vol", 100))) / 100.0 for e, v in self.apps.items() if v.get("on")}
        for e in self.extra:
            t.setdefault(e, 1.0)
        return t

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._sync()
            except Exception:
                log.debug("appaudio sync", exc_info=True)
            self._stop.wait(4)

    def _sync(self) -> None:
        want = self._targets()
        live = running_exes()
        self._maybe_system(want, live)
        for exe in list(self._procs):
            pid, pr = self._procs[exe]
            if exe == SYSTEM:
                if pr.poll() is not None:
                    self._procs.pop(exe, None)
                continue
            if exe not in want or pr.poll() is not None or exe not in live or (live[exe] != pid and not _alive(pid)):
                self._kill(exe)
        for exe in want:
            if exe in live and exe not in self._procs:
                self._spawn(exe, live[exe])

    def _maybe_system(self, want: dict, live: dict) -> None:
        """Plan awaryjny: gdy nagrywanie pojedynczych programów nie działa (błąd), nagrywamy cały dźwięk systemu, żeby klip nie był niemy."""
        st = self.status()
        failed = [e for e, v in st.items() if v.startswith("błąd") and e != SYSTEM]
        working = [e for e, v in st.items() if v.startswith("ok") and e != SYSTEM]
        if failed and not working and SYSTEM not in self._procs:
            self._spawn(SYSTEM, 0)
        elif working and SYSTEM in self._procs:
            self._kill(SYSTEM)

    def _spawn(self, exe: str, pid: int) -> None:
        d = self.base / exe.replace(".exe", "")
        try:
            (d / "status.txt").unlink()
        except OSError:
            pass
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--app-audio", str(pid), str(d)]
        else:
            cmd = [sys.executable, "-m", "aderis_boost.appaudio", str(pid), str(d)]
        try:
            pr = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  creationflags=NO_WINDOW, close_fds=True)
            self._procs[exe] = (pid, pr)
            log.info("Dźwięk aplikacji: start %s (pid %s)", exe, pid)
        except OSError as e:
            self.errors[exe] = str(e)

    def _failed_seen(self) -> list[str]:
        return [e for e in self._targets() if e not in self._procs and (self.base / e.replace(".exe", "") / "status.txt").exists()]

    def _kill(self, exe: str) -> None:
        pid, pr = self._procs.pop(exe, (0, None))
        if pr and pr.poll() is None:
            try:
                pr.kill()
            except OSError:
                pass

    def stop(self) -> None:
        self._stop.set()
        for exe in list(self._procs):
            self._kill(exe)

    @property
    def active(self) -> bool:
        return bool(self._procs)

    def status_all(self) -> dict[str, str]:
        """Status każdego programu, także tych, które się zakończyły błędem (pliki zostają na dysku)."""
        out = {}
        if not self.base:
            return out
        for exe in list(self._targets()) + [SYSTEM]:
            f = (self.base / exe.replace(".exe", "")) / "status.txt"
            try:
                out[exe] = f.read_text(encoding="utf-8").strip()
            except OSError:
                pass
        return out

    def status(self) -> dict[str, str]:
        """{exe: 'ok...'|'błąd...'} na podstawie plików statusu pomocników (także tych, które już padły)."""
        out = {}
        for exe in list(self._procs) + [e for e in self._failed_seen()]:
            f = (self.base / exe.replace(".exe", "")) / "status.txt"
            try:
                out[exe] = f.read_text(encoding="utf-8").strip() or "start"
            except OSError:
                out[exe] = "start"
        return out

    def build_tracks(self, t_from: float, t_to: float, tmp: Path) -> list[tuple[Path, float, str]]:
        """Przygotowuje ścieżki PCM (tylko te, w których coś słychać) z głośnością."""
        tracks = []
        tmp.mkdir(parents=True, exist_ok=True)
        targets = self._targets()
        sys_dir = self.base / SYSTEM.replace(".exe", "")
        others_ok = any(v.startswith("ok") for e, v in self.status().items() if e != SYSTEM)
        if sys_dir.exists() and not others_ok:
            targets[SYSTEM] = 1.0
        for exe, vol in targets.items():
            d = self.base / exe.replace(".exe", "")
            if not d.exists() or vol <= 0:
                continue
            pcm = read_range(d, t_from, t_to)
            if pcm and has_sound(pcm):
                p = tmp / f"{exe.replace('.exe', '')}.pcm"
                p.write_bytes(pcm)
                tracks.append((p, vol, friendly(exe)))
        return tracks


# --------------------------------------------------------------------------- proces pomocniczy: WASAPI (ctypes)
def _capture(pid: int, outdir: Path, status: Callable[[str], None]) -> None:
    """pid > 0: Process Loopback jednego programu; pid == 0: cały dźwięk systemu (plan awaryjny)."""
    import ctypes
    import uuid
    from ctypes import POINTER, WINFUNCTYPE, byref, c_long, c_uint, c_uint32, c_uint64, c_ulong, c_ushort, c_void_p

    ole, mm, k32 = ctypes.OleDLL("ole32"), ctypes.WinDLL("mmdevapi"), ctypes.WinDLL("kernel32")

    class GUID(ctypes.Structure):
        _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]

    def guid(text: str) -> GUID:
        u = uuid.UUID(text)
        g = GUID()
        g.a, g.b, g.c = u.time_low, u.time_mid, u.time_hi_version
        for i, v in enumerate(u.bytes[8:]):
            g.d[i] = v
        return g

    IID_CLIENT = guid("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2")
    IID_CAPTURE = guid("C8ADBD64-E71E-48a0-A4DE-185C395CD317")
    IID_HANDLER = guid("41D949AB-9862-444A-80F6-C261334DA5EB")
    IID_AGILE = guid("94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90")
    IID_UNKNOWN = guid("00000000-0000-0000-C000-000000000046")
    CLSID_ENUM = guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
    IID_ENUM = guid("A95664D2-9614-4F35-A746-DE8DB63617E6")

    class WAVEFORMATEX(ctypes.Structure):
        _pack_ = 2
        _fields_ = [("tag", c_ushort), ("ch", c_ushort), ("rate", c_ulong), ("bps", c_ulong), ("align", c_ushort), ("bits", c_ushort), ("cb", c_ushort)]

    class LoopbackParams(ctypes.Structure):
        _fields_ = [("ActivationType", c_ulong), ("TargetProcessId", c_ulong), ("ProcessLoopbackMode", c_ulong)]

    class Blob(ctypes.Structure):
        _fields_ = [("cbSize", c_ulong), ("pBlobData", c_void_p)]

    class PropVariant(ctypes.Structure):
        _fields_ = [("vt", c_ushort), ("r1", c_ushort), ("r2", c_ushort), ("r3", c_ushort), ("blob", Blob)]

    def vcall(obj, index, argtypes, *args):
        vtbl = ctypes.cast(obj, POINTER(c_void_p))[0]
        fn = ctypes.cast(ctypes.cast(vtbl, POINTER(c_void_p))[index], WINFUNCTYPE(c_long, c_void_p, *argtypes))
        return fn(obj, *args)

    def check(hr, what):
        if hr < 0:
            raise OSError(f"{what}: 0x{hr & 0xFFFFFFFF:08X}")

    ole.CoInitializeEx(None, 0)
    client = c_void_p()

    if pid > 0:
        # --- obiekt COM: IActivateAudioInterfaceCompletionHandler (+ IAgileObject)
        done = threading.Event()
        holder: dict = {}
        QI = WINFUNCTYPE(c_long, c_void_p, POINTER(GUID), POINTER(c_void_p))
        ADD = WINFUNCTYPE(c_ulong, c_void_p)
        COMPLETED = WINFUNCTYPE(c_long, c_void_p, c_void_p)

        def qi(this, riid, ppv):
            b = bytes(riid.contents)
            if b in (bytes(IID_UNKNOWN), bytes(IID_HANDLER), bytes(IID_AGILE)):
                ppv[0] = this
                return 0
            ppv[0] = None
            return -2147467262                      # E_NOINTERFACE

        def completed(this, op):
            holder["op"] = op
            done.set()
            return 0

        cbs = [QI(qi), ADD(lambda this: 2), ADD(lambda this: 1), COMPLETED(completed)]
        vtbl = (c_void_p * 4)(*[ctypes.cast(f, c_void_p) for f in cbs])

        class Obj(ctypes.Structure):
            _fields_ = [("vtbl", c_void_p)]
        obj = Obj(ctypes.cast(vtbl, c_void_p))

        params = LoopbackParams(1, pid, 0)           # PROCESS_LOOPBACK, INCLUDE_TARGET_PROCESS_TREE
        pv = PropVariant()
        pv.vt = 65                                   # VT_BLOB
        pv.blob.cbSize = ctypes.sizeof(params)
        pv.blob.pBlobData = ctypes.cast(ctypes.pointer(params), c_void_p)
        fn = mm.ActivateAudioInterfaceAsync
        fn.restype = c_long
        fn.argtypes = [ctypes.c_wchar_p, POINTER(GUID), POINTER(PropVariant), c_void_p, POINTER(c_void_p)]
        op = c_void_p()
        check(fn("VAD\\Process_Loopback", byref(IID_CLIENT), byref(pv), ctypes.cast(byref(obj), c_void_p), byref(op)), "ActivateAudioInterfaceAsync")
        if not done.wait(8):
            raise OSError("ActivateAudioInterfaceAsync: przekroczono czas")
        hr, unk = c_long(), c_void_p()
        check(vcall(holder["op"], 3, [POINTER(c_long), POINTER(c_void_p)], byref(hr), byref(unk)), "GetActivateResult")
        check(hr.value, "Aktywacja procesu")
        client = unk
    else:
        enum = c_void_p()
        check(ole.CoCreateInstance(byref(CLSID_ENUM), None, 0x17, byref(IID_ENUM), byref(enum)), "MMDeviceEnumerator")
        dev = c_void_p()
        check(vcall(enum, 4, [c_uint, c_uint, POINTER(c_void_p)], 0, 0, byref(dev)), "GetDefaultAudioEndpoint")   # eRender, eConsole
        check(vcall(dev, 3, [POINTER(GUID), c_uint32, c_void_p, POINTER(c_void_p)], byref(IID_CLIENT), 0x17, None, byref(client)), "Activate")

    # --- inicjalizacja: kilka wariantów flag (różne wersje Windows są wybredne), pierwszy działający wygrywa
    LOOP, EVENT, AUTO, SRC, NOPERSIST = 0x00020000, 0x00040000, 0x80000000, 0x08000000, 0x00080000
    variants = [("A", LOOP | EVENT | AUTO | SRC), ("B", LOOP | EVENT | NOPERSIST), ("C", LOOP | AUTO | SRC)]
    fmt = WAVEFORMATEX(1, CHANNELS, RATE, RATE * FRAME_BYTES, FRAME_BYTES, 16, 0)
    used, last = "", ""
    for name, flags in variants:
        try:
            check(vcall(client, 3, [c_uint, c_uint32, ctypes.c_int64, ctypes.c_int64, POINTER(WAVEFORMATEX), c_void_p],
                        0, flags, 200000 if flags & EVENT else 2000000, 0, byref(fmt), None), f"Initialize[{name}]")
            used = name
            break
        except OSError as e:
            last = str(e)
            if name != variants[-1][0]:
                client2 = c_void_p()
                # po nieudanym Initialize klient bywa bezużyteczny - trzeba go aktywować od nowa
                if pid > 0:
                    done.clear()
                    op = c_void_p()
                    check(fn("VAD\\Process_Loopback", byref(IID_CLIENT), byref(pv), ctypes.cast(byref(obj), c_void_p), byref(op)), "ActivateAudioInterfaceAsync")
                    if not done.wait(8):
                        raise OSError("ActivateAudioInterfaceAsync: przekroczono czas")
                    hr, unk = c_long(), c_void_p()
                    check(vcall(holder["op"], 3, [POINTER(c_long), POINTER(c_void_p)], byref(hr), byref(unk)), "GetActivateResult")
                    client2 = unk
                else:
                    check(vcall(dev, 3, [POINTER(GUID), c_uint32, c_void_p, POINTER(c_void_p)], byref(IID_CLIENT), 0x17, None, byref(client2)), "Activate")
                client = client2
    if not used:
        raise OSError(last)
    use_event = bool(dict(variants)[used] & EVENT)
    ev = None
    if use_event:
        ev = k32.CreateEventW(None, False, False, None)
        check(vcall(client, 13, [c_void_p], ev), "SetEventHandle")
    cap = c_void_p()
    check(vcall(client, 14, [POINTER(GUID), POINTER(c_void_p)], byref(IID_CAPTURE), byref(cap)), "GetService")
    check(vcall(client, 10, []), "Start")

    writer = SlotWriter(outdir)
    import psutil
    parent = psutil.Process().parent()
    last_check = last_status = 0.0
    packets, peak = 0, 0
    status(f"ok [{used}] czekam na dźwięk")
    try:
        while True:
            if ev:
                k32.WaitForSingleObject(ev, 100)
            else:
                time.sleep(0.01)
            got = False
            while True:
                n = c_uint32()
                check(vcall(cap, 5, [POINTER(c_uint32)], byref(n)), "GetNextPacketSize")
                if n.value == 0:
                    break
                data, frames, fl = c_void_p(), c_uint32(), c_uint32()
                dev_pos, qpc = c_uint64(), c_uint64()
                check(vcall(cap, 3, [POINTER(c_void_p), POINTER(c_uint32), POINTER(c_uint32), POINTER(c_uint64), POINTER(c_uint64)],
                            byref(data), byref(frames), byref(fl), byref(dev_pos), byref(qpc)), "GetBuffer")
                size = frames.value * FRAME_BYTES
                writer.pad_to_now(frames.value)
                if fl.value & 2 or not data.value:
                    chunk = b"\x00" * size
                else:
                    chunk = ctypes.string_at(data.value, size)
                    mv = memoryview(chunk).cast("h")
                    if len(mv):
                        peak = max(peak, max(abs(x) for x in mv[::37]))
                writer.write(chunk)
                packets += 1
                check(vcall(cap, 4, [c_uint32], frames.value), "ReleaseBuffer")
                got = True
            if not got:
                writer.pad_to_now()
            now = time.time()
            if now - last_status > 2:
                last_status = now
                status(f"ok [{used}] pakiety={packets} szczyt={peak}")
                peak = 0
            if now - last_check > 1.5:
                last_check = now
                if pid > 0 and not psutil.pid_exists(pid):
                    break
                try:
                    if parent is not None and not parent.is_running():
                        break
                except Exception:
                    break
    finally:
        try:
            vcall(client, 11, [])
        except Exception:
            pass
        writer.close()


def run_helper(pid: int, outdir: str) -> int:
    d = Path(outdir)
    d.mkdir(parents=True, exist_ok=True)

    def status(msg: str) -> None:
        try:
            (d / "status.txt").write_text(msg, encoding="utf-8")
        except OSError:
            pass
    try:
        status("start")
        _capture(int(pid), d, status)
        return 0
    except Exception as e:  # noqa: BLE001
        status(f"błąd: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(run_helper(int(sys.argv[1]), sys.argv[2]) if len(sys.argv) >= 3 else 2)
