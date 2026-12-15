"""Klipy: nagrywanie ekranu (powtórka ostatnich sekund jak w konsolach + zwykłe nagrywanie), biblioteka, podgląd i przycinanie.

Jak to działa i dlaczego jest bezpieczne:
  * Używamy ffmpeg (pobieranym przy pierwszym użyciu z oficjalnych wydań BtbN na GitHubie, z weryfikacją sumy SHA-256) i przechwytywania
    obrazu przez GDI (gdigrab) - to ten sam zwykły mechanizm, co w programach do nagrywania ekranu. Żadnych sterowników,
    żadnego wstrzykiwania do gier - anty-cheaty tego nie dotykają.
  * Kodowanie na karcie graficznej (NVENC / AMF / QuickSync), a gdy jej nie ma - na procesorze (x264, szybki preset).
  * Powtórka: ffmpeg zapisuje ciągle krótkie 5-sekundowe segmenty w pętli (np. ostatnie 60 s). Skrót klawiszowy skleja z nich klip.
Logika jest czysta (budowanie poleceń, wybór segmentów), więc da się ją testować bez Windowsa."""
from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from typing import Callable, Optional

from . import paths, security

log = logging.getLogger(__name__)
NT = os.name == "nt"
NO_WINDOW = 0x08000000 if NT else 0

FFMPEG_ZIP = "ffmpeg-master-latest-win64-gpl.zip"
FFMPEG_BASE = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/"
MAX_ZIP = 400 * 1024 * 1024
SEG_SECONDS = 5

ENCODERS = ("h264_nvenc", "h264_amf", "h264_qsv", "libx264")
ENCODERS_BY = {"h264": ENCODERS, "hevc": ("hevc_nvenc", "hevc_amf", "hevc_qsv", "libx265")}


def is_hevc(enc: str) -> bool:
    return "hevc" in enc or "265" in enc
QUALITY = {"low": ("6M", 28), "normal": ("12M", 24), "high": ("20M", 20)}


# --------------------------------------------------------------------------- ścieżki
def tools_dir() -> Path:
    return paths.install_root() / "tools" / "ffmpeg"


_folder: Optional[Path] = None


def set_folder(path: str) -> None:
    """Własny folder na klipy (z ustawień). Pusty tekst = domyślny."""
    global _folder
    _folder = Path(path) if path else None


def clips_dir() -> Path:
    return _folder or (paths.install_root() / "Clips")


def thumbs_dir() -> Path:
    return paths.install_root() / "ClipThumbs"


def buffer_dir() -> Path:
    return Path(tempfile.gettempdir()) / "aderis-replay-buffer"


def ffmpeg_exe() -> Optional[Path]:
    exe = tools_dir() / "bin" / ("ffmpeg.exe" if NT else "ffmpeg")
    if exe.exists():
        return exe
    found = shutil.which("ffmpeg")
    return Path(found) if found else None


def _run(cmd: list, timeout: int = 120, **kw) -> subprocess.CompletedProcess:
    return subprocess.run([str(x) for x in cmd], capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW,
                          encoding="utf-8", errors="replace", **kw)


# --------------------------------------------------------------------------- pobranie ffmpeg
def parse_checksums(text: str, name: str) -> Optional[str]:
    for line in text.splitlines():
        m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$", line)
        if m and m.group(2).strip() == name:
            return m.group(1).lower()
    return None


def install_ffmpeg(progress: Optional[Callable[[str, float], None]] = None, policy=None) -> Path:
    """Pobiera ffmpeg z oficjalnych wydań, sprawdza SHA-256 z pliku checksums.sha256 i rozpakowuje tylko ffmpeg/ffprobe."""
    say = progress or (lambda *_: None)
    policy = policy or security.DEFAULT_POLICY
    say("Pobieranie sumy kontrolnej…", 0.02)
    sums = security.fetch_bytes(FFMPEG_BASE + "checksums.sha256", policy, max_bytes=256 * 1024).decode("utf-8", "replace")
    want = parse_checksums(sums, FFMPEG_ZIP)
    if not want:
        raise RuntimeError("Nie znaleziono sumy kontrolnej ffmpeg - przerywam (bezpieczeństwo).")
    dest = tools_dir()
    dest.mkdir(parents=True, exist_ok=True)
    zpath = dest / "download.zip"

    def dl(done: int, total: int) -> None:
        say(f"Pobieranie ffmpeg… {done / 1048576:.0f} MB", 0.05 + 0.80 * min(1.0, done / (total or MAX_ZIP)))
    got = security.download_file(FFMPEG_BASE + FFMPEG_ZIP, zpath, policy, max_bytes=MAX_ZIP, progress=dl, timeout=30)
    if got != want:
        zpath.unlink(missing_ok=True)
        raise RuntimeError("Suma kontrolna ffmpeg się nie zgadza - plik odrzucony.")
    say("Rozpakowywanie…", 0.92)
    (dest / "bin").mkdir(exist_ok=True)
    wanted = {"ffmpeg.exe", "ffprobe.exe"}
    with zipfile.ZipFile(zpath) as z:
        for info in z.infolist():
            base = info.filename.rsplit("/", 1)[-1]
            if base in wanted and "/bin/" in "/" + info.filename:
                with z.open(info) as src, open(dest / "bin" / base, "wb") as out:
                    shutil.copyfileobj(src, out)
    zpath.unlink(missing_ok=True)
    exe = dest / "bin" / "ffmpeg.exe"
    if not exe.exists():
        raise RuntimeError("W paczce nie było ffmpeg.exe.")
    say("Gotowe", 1.0)
    return exe


# --------------------------------------------------------------------------- kodery
def encoder_args(enc: str, quality: str = "normal") -> list:
    br, crf = QUALITY.get(quality, QUALITY["normal"])
    if enc == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p3", "-rc", "vbr", "-cq", str(crf), "-b:v", br, "-maxrate", br]
    if enc == "h264_amf":
        return ["-c:v", "h264_amf", "-quality", "speed", "-rc", "vbr_peak", "-b:v", br]
    if enc == "h264_qsv":
        return ["-c:v", "h264_qsv", "-preset", "veryfast", "-b:v", br]
    if enc == "hevc_nvenc":
        return ["-c:v", "hevc_nvenc", "-preset", "p3", "-rc", "vbr", "-cq", str(crf), "-b:v", br, "-maxrate", br]
    if enc == "hevc_amf":
        return ["-c:v", "hevc_amf", "-quality", "speed", "-rc", "vbr_peak", "-b:v", br]
    if enc == "hevc_qsv":
        return ["-c:v", "hevc_qsv", "-preset", "veryfast", "-b:v", br]
    if enc == "libx265":
        return ["-c:v", "libx265", "-preset", "ultrafast", "-crf", str(crf + 4)]
    return ["-c:v", "libx264", "-preset", "ultrafast", "-crf", str(crf + 2), "-tune", "zerolatency"]


def detect_encoder(ffmpeg: Path, codec: str = "h264") -> str:
    """Pierwszy koder danego kodeka, który naprawdę działa na tym komputerze (krótki test kodowania)."""
    cands = ENCODERS_BY.get(codec, ENCODERS)
    soft = cands[-1]
    try:
        listed = _run([ffmpeg, "-hide_banner", "-encoders"], 20).stdout
    except Exception:
        return soft
    for enc in cands:
        if enc not in listed:
            continue
        if enc == soft:
            return enc
        try:
            r = _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=s=640x360:d=0.3:r=30",
                      "-c:v", enc, "-f", "null", "-"], 25)
            if r.returncode == 0:
                return enc
        except Exception:
            continue
    return soft


# --------------------------------------------------------------------------- ekrany
def monitors() -> list[dict]:
    """Lista ekranów (Windows): [{'name','x','y','w','h','primary'}]. Pusta poza Windowsem."""
    if not NT:
        return []
    import ctypes
    from ctypes import wintypes
    out: list[dict] = []
    Proc = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    def cb(_h, _dc, rect, _l):
        r = rect.contents
        out.append({"x": r.left, "y": r.top, "w": r.right - r.left, "h": r.bottom - r.top, "primary": r.left == 0 and r.top == 0})
        return 1
    try:
        ctypes.windll.user32.EnumDisplayMonitors(None, None, Proc(cb), 0)
    except Exception:
        return []
    for i, m in enumerate(out, 1):
        m["name"] = f"Ekran {i} ({m['w']}x{m['h']})" + (" - główny" if m["primary"] else "")
    return out


# --------------------------------------------------------------------------- budowanie poleceń
def capture_input(fps: int = 30, source: str = "desktop", draw_mouse: bool = False, rect: Optional[dict] = None) -> list:
    cmd = ["-f", "gdigrab", "-framerate", str(fps), "-draw_mouse", "1" if draw_mouse else "0"]
    if rect:                                                # jeden z kilku ekranów
        cmd += ["-offset_x", str(rect["x"]), "-offset_y", str(rect["y"]), "-video_size", f"{rect['w']}x{rect['h']}"]
    return cmd + ["-i", source]


def replay_command(ffmpeg: Path, outdir: Path, enc: str, *, fps: int = 30, seconds: int = 60, quality: str = "normal",
                   height: int = 0, source: str = "desktop", audio: str = "", input_args: Optional[list] = None) -> list:
    """Ciągłe zapisywanie segmentów w pętli (pierścień). seconds - jak daleko wstecz można zapisać klip."""
    nseg = max(3, int(seconds / SEG_SECONDS) + 2)
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
    cmd += input_args if input_args is not None else capture_input(fps, source)
    if audio:
        cmd += ["-f", "dshow", "-i", f"audio={audio}"]
    if height:
        cmd += ["-vf", f"scale=-2:{int(height)}"]
    cmd += encoder_args(enc, quality) + ["-pix_fmt", "yuv420p", "-g", str(fps * 2)]
    if audio:
        cmd += ["-c:a", "aac", "-b:a", "160k"]
    cmd += ["-f", "segment", "-segment_time", str(SEG_SECONDS), "-segment_wrap", str(nseg), "-reset_timestamps", "1",
            "-segment_format", "mpegts", str(Path(outdir) / "seg%03d.ts")]
    return cmd


def record_command(ffmpeg: Path, out: Path, enc: str, *, fps: int = 30, quality: str = "normal", height: int = 0,
                   source: str = "desktop", audio: str = "", input_args: Optional[list] = None) -> list:
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
    cmd += input_args if input_args is not None else capture_input(fps, source)
    if audio:
        cmd += ["-f", "dshow", "-i", f"audio={audio}"]
    if height:
        cmd += ["-vf", f"scale=-2:{int(height)}"]
    cmd += encoder_args(enc, quality) + ["-pix_fmt", "yuv420p", "-g", str(fps * 2)]
    if audio:
        cmd += ["-c:a", "aac", "-b:a", "160k"]
    if is_hevc(enc):
        cmd += ["-tag:v", "hvc1"]
    cmd += ["-movflags", "+faststart", str(out)]
    return cmd


def pick_segments(files: list[tuple[Path, float]], seconds: int) -> list[Path]:
    """Z segmentów (ścieżka, czas modyfikacji) wybiera te z ostatnich `seconds` sekund, w kolejności nagrania."""
    ordered = sorted(files, key=lambda t: t[1])
    need = max(1, -(-int(seconds) // SEG_SECONDS) + 1)
    return [p for p, _ in ordered[-need:]]


def concat_list(segs: list[Path]) -> str:
    return "".join("file '" + str(p).replace("\\", "/").replace("'", r"'\''") + "'\n" for p in segs)


def save_replay(ffmpeg: Path, outdir: Path, out: Path, seconds: int, has_audio: bool = False, hevc: bool = False) -> Path:
    files = [(p, p.stat().st_mtime) for p in Path(outdir).glob("seg*.ts") if p.stat().st_size > 0]
    segs = pick_segments(files, seconds)
    if not segs:
        raise RuntimeError("Bufor jest pusty - poczekaj kilka sekund po włączeniu powtórki.")
    lst = Path(outdir) / "list.txt"
    lst.write_text(concat_list(segs), encoding="utf-8")
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy"]
    if has_audio:
        cmd += ["-bsf:a", "aac_adtstoasc"]
    if hevc:
        cmd += ["-tag:v", "hvc1"]
    cmd += ["-movflags", "+faststart", out]
    r = _run(cmd, 120)
    if r.returncode != 0 or not out.exists():
        raise RuntimeError("Nie udało się zapisać klipu: " + (r.stderr or "")[-300:])
    return out


def trim_command(ffmpeg: Path, src: Path, out: Path, start: float, end: float, *, exact: bool = False, enc: str = "libx264",
                 quality: str = "normal") -> list:
    """Przycięcie. exact=False: szybkie (bez ponownego kodowania, cięcie na klatkach kluczowych - bywa o ułamek sekundy
    nieprecyzyjne); exact=True: dokładne, z ponownym kodowaniem."""
    start, end = max(0.0, float(start)), float(end)
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{start:.3f}", "-to", f"{end:.3f}", "-i", src]
    if exact:
        cmd += encoder_args(enc, quality) + ["-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k"]
    else:
        cmd += ["-c", "copy"]
    cmd += ["-movflags", "+faststart", out]
    return cmd


def trim(ffmpeg: Path, src: Path, out: Path, start: float, end: float, exact: bool = False, enc: str = "libx264") -> Path:
    if end - start < 0.2:
        raise RuntimeError("Zaznaczony fragment jest za krótki.")
    r = _run(trim_command(ffmpeg, src, out, start, end, exact=exact, enc=enc), 600)
    if r.returncode != 0 or not out.exists():
        raise RuntimeError("Przycinanie nie powiodło się: " + (r.stderr or "")[-300:])
    return out


def atempo_chain(speed: float) -> str:
    """atempo przyjmuje 0.5-2.0 na raz, więc większe/mniejsze tempo łączymy w łańcuch."""
    parts, sp = [], float(speed)
    while sp > 2.0:
        parts.append("atempo=2.0")
        sp /= 2.0
    while sp < 0.5:
        parts.append("atempo=0.5")
        sp /= 0.5
    parts.append(f"atempo={sp:.4f}")
    return ",".join(parts)


def edit_command(ffmpeg: Path, src: Path, out: Path, start: float, end: float, *, speed: float = 1.0, height: int = 0,
                 mute: bool = False, volume: float = 1.0, fmt: str = "mp4", enc: str = "libx264", quality: str = "normal",
                 has_audio: bool = True, exact: bool = False, tracks: Optional[list] = None, music: Optional[dict] = None) -> list:
    """Jedno polecenie eksportu: przycięcie + tempo + rozmiar + dźwięk + format (MP4 / GIF).
    tracks=[(indeks_ścieżki, głośność)] i music={'path','start','vol'} włączają edycję dźwięku z miksem ścieżek i muzyką."""
    speed = max(0.25, min(4.0, float(speed)))
    if tracks is not None or music:
        if fmt != "gif":
            return _edit_mix_command(ffmpeg, src, out, start, end, speed, height, tracks or [], music, enc, quality)
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{max(0.0, start):.3f}", "-to", f"{end:.3f}", "-i", src]
    vf = []
    if speed != 1.0:
        vf.append(f"setpts=PTS/{speed:.4f}")
    if fmt == "gif":
        vf.append("fps=15")
        vf.append(f"scale=-2:{min(int(height) or 480, 480)}:flags=lanczos")
        vf.append("split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse")
        return cmd + ["-vf", ",".join(vf[:-1]) + "," + vf[-1], "-an", "-loop", "0", out]
    if height:
        vf.append(f"scale=-2:{int(height)}")
    plain = (speed == 1.0 and not height and volume == 1.0 and not exact)
    if plain:
        cmd += ["-c", "copy"] + (["-an"] if mute else [])
    else:
        if vf:
            cmd += ["-vf", ",".join(vf)]
        cmd += encoder_args(enc, quality) + ["-pix_fmt", "yuv420p"]
        if mute or not has_audio:
            cmd += ["-an"]
        else:
            af = []
            if speed != 1.0:
                af.append(atempo_chain(speed))
            if volume != 1.0:
                af.append(f"volume={volume:.2f}")
            if af:
                cmd += ["-af", ",".join(af)]
            cmd += ["-c:a", "aac", "-b:a", "160k"]
    if is_hevc(enc) and not plain:
        cmd += ["-tag:v", "hvc1"]
    return cmd + ["-movflags", "+faststart", out]


def _edit_mix_command(ffmpeg, src, out, start, end, speed, height, tracks, music, enc, quality) -> list:
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{max(0.0, start):.3f}", "-to", f"{end:.3f}", "-i", src]
    if music:
        cmd += ["-i", music["path"]]
    vf = ["null"]
    if speed != 1.0:
        vf = [f"setpts=PTS/{speed:.4f}"]
    if height:
        vf.append(f"scale=-2:{int(height)}")
    graph = [f"[0:v]{','.join(vf)}[v]"]
    g = audio_graph(tracks, music, start, end, speed)
    if g:
        graph.append(g[0])
    cmd += ["-filter_complex", ";".join(graph), "-map", "[v]"]
    if g:
        cmd += ["-map", g[1]]
    cmd += encoder_args(enc, quality) + ["-pix_fmt", "yuv420p"]
    if g:
        cmd += ["-c:a", "aac", "-b:a", "160k", "-t", f"{max(0.1, (end - start) / speed):.3f}"]
    if is_hevc(enc):
        cmd += ["-tag:v", "hvc1"]
    return cmd + ["-movflags", "+faststart", out]


def export(ffmpeg: Path, src: Path, out: Path, start: float, end: float, **kw) -> Path:
    if end - start < 0.2:
        raise RuntimeError("Zaznaczony fragment jest za krótki.")
    kw.setdefault("has_audio", has_audio(ffmpeg, src))
    r = _run(edit_command(ffmpeg, src, out, start, end, **kw), 1800)
    if r.returncode != 0 or not out.exists():
        raise RuntimeError("Eksport nie powiódł się: " + (r.stderr or "")[-300:])
    return out


def parse_audio_tracks(stderr: str) -> list[dict]:
    """Z wyjścia `ffmpeg -i`: lista ścieżek audio [{'idx': numer wśród audio, 'title': nazwa}]."""
    tracks, cur = [], None
    for line in (stderr or "").splitlines():
        if re.search(r"Stream #\d+:\d+.*Audio:", line):
            cur = {"idx": len(tracks), "title": ""}
            tracks.append(cur)
        elif re.search(r"Stream #\d+:\d+", line):
            cur = None
        elif cur is not None:
            m = re.match(r"\s+(?:title|handler_name)\s*:\s*(.+)", line)
            if m and m.group(1).strip() not in ("SoundHandler", "VideoHandler", "Core Media Audio"):
                cur["title"] = cur["title"] or m.group(1).strip()
    for t in tracks:
        t["title"] = t["title"] or ("Dźwięk" if len(tracks) == 1 else f"Ścieżka {t['idx'] + 1}")
    return tracks


def audio_tracks(ffmpeg: Path, f: Path) -> list[dict]:
    return parse_audio_tracks(_run([ffmpeg, "-hide_banner", "-i", f], 30).stderr)


def waveform(ffmpeg: Path, f: Path, width: int = 1600, height: int = 56) -> Optional[Path]:
    """Obrazek fali dźwięku (ścieżka 1 = miks) do osi czasu edytora."""
    thumbs_dir().mkdir(parents=True, exist_ok=True)
    out = thumbs_dir() / (f.stem + ".wave.png")
    if out.exists() and out.stat().st_mtime >= f.stat().st_mtime:
        return out
    fc = f"[0:a:0]aformat=channel_layouts=mono,showwavespic=s={width}x{height}:scale=sqrt:colors=0x64D2FF[w]"
    r = _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", f, "-filter_complex", fc, "-map", "[w]", "-frames:v", "1", out], 120)
    return out if r.returncode == 0 and out.exists() else None


def audio_graph(tracks: list, music: Optional[dict], a: float, b: float, speed: float = 1.0, music_input: int = 1) -> Optional[tuple[str, str]]:
    """Graf filtrów ffmpeg dla dźwięku: wybrane ścieżki klipu (indeks, głośność) + opcjonalna muzyka
    {'start': sekunda na osi klipu, 'vol': mnożnik}. Zwraca (filtr, etykieta wyjścia) albo None, gdy nic nie ma grać."""
    parts, labels = [], []
    sp = atempo_chain(speed) if speed != 1.0 else ""
    for k, (idx, vol) in enumerate(tracks):
        chain = [f"volume={max(0.0, vol):.3f}"] + ([sp] if sp else [])
        parts.append(f"[0:a:{idx}]{','.join(chain)}[t{k}]")
        labels.append(f"[t{k}]")
    if music:
        rel = float(music.get("start", 0.0)) - a
        chain = [f"atrim=start={max(0.0, -rel):.3f}", "asetpts=PTS-STARTPTS"]
        if rel > 0:
            ms = int(rel / max(speed, 0.01) * 1000)
            chain.append(f"adelay={ms}|{ms}")
        chain.append(f"volume={max(0.0, float(music.get('vol', 1.0))):.3f}")
        parts.append(f"[{music_input}:a]{','.join(chain)}[mu]")
        labels.append("[mu]")
    if not labels:
        return None
    if len(labels) == 1:
        parts.append(f"{labels[0]}alimiter=limit=0.97[aout]")
    else:
        parts.append(f"{''.join(labels)}amix=inputs={len(labels)}:duration=longest:normalize=0,alimiter=limit=0.97[aout]")
    return ";".join(parts), "[aout]"


def preview_wav(ffmpeg: Path, src: Path, start: float, end: float, tracks: list, music: Optional[dict], out: Path) -> Optional[Path]:
    """Plik WAV z dźwiękiem do podglądu w edytorze (od `start`), z aktualnymi głośnościami i muzyką."""
    g = audio_graph(tracks, music, start, end)
    if not g:
        return None
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{start:.3f}", "-to", f"{end:.3f}", "-i", src]
    if music:
        cmd += ["-i", music["path"]]
    cmd += ["-filter_complex", g[0], "-map", g[1], "-ac", "2", "-ar", "44100", "-t", f"{max(0.1, end - start):.3f}", "-f", "wav", out]
    r = _run(cmd, 120)
    return out if r.returncode == 0 and out.exists() else None


def has_audio(ffmpeg: Path, f: Path) -> bool:
    return bool(re.search(r"Stream #\d+:\d+.*Audio:", _run([ffmpeg, "-hide_banner", "-i", f], 30).stderr or ""))


def save_frame(ffmpeg: Path, src: Path, t: float, out: Path) -> Path:
    r = _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{max(0.0, t):.3f}", "-i", src, "-frames:v", "1", out], 30)
    if r.returncode != 0 or not out.exists():
        raise RuntimeError("Nie udało się zapisać klatki.")
    return out


# --------------------------------------------------------------------------- biblioteka
def probe_duration(ffmpeg: Path, f: Path) -> float:
    r = _run([ffmpeg, "-hide_banner", "-i", f], 30)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr or "")
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0


audio_note = ""          # krótki opis ostatniego doklejania dźwięku (do powiadomienia po zapisie klipu)


def attach_app_audio(ffmpeg: Path, video: Path, apps, t_to: float) -> bool:
    """Dokleja do gotowego pliku wideo dźwięk wybranych aplikacji (każda z własną głośnością). Zwraca True, gdy się udało.
    Gdy nic nie było słychać albo coś pójdzie nie tak, plik zostaje bez zmian."""
    global audio_note
    audio_note = ""
    try:
        from . import appaudio as aa
        dur = probe_duration(ffmpeg, video)
        if dur < 0.5:
            return False
        tmp = Path(tempfile.mkdtemp(prefix="aderis-mix-"))
        try:
            tracks = apps.build_tracks(t_to - dur, t_to, tmp)
            log.info("Dźwięk aplikacji: statusy=%s, ścieżek=%d", apps.status_all(), len(tracks))
            if not tracks:
                audio_note = "bez dźwięku aplikacji - w tym czasie nic nie grało albo nagrywanie dźwięku nie działa (zobacz Ustawienia → Sprawdź dźwięk)"
                return False
            out = tmp / "mixed.mp4"
            r = _run(aa.mix_command(ffmpeg, video, tracks, out), 300)
            if r.returncode != 0 or not out.exists() or out.stat().st_size < 1000:
                log.warning("Miks dźwięku aplikacji nie wyszedł: %s", (r.stderr or "")[-300:])
                audio_note = "nie udało się dokleić dźwięku (szczegóły w logu)"
                return False
            os.replace(out, video)
            audio_note = "z dźwiękiem: " + ", ".join(t[2] for t in tracks)
            return True
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    except Exception:
        log.warning("attach_app_audio", exc_info=True)
        return False


def thumbnail(ffmpeg: Path, f: Path, at: float = 0.5) -> Optional[Path]:
    thumbs_dir().mkdir(parents=True, exist_ok=True)
    out = thumbs_dir() / (f.stem + ".jpg")
    if out.exists() and out.stat().st_mtime >= f.stat().st_mtime:
        return out
    r = _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{at:.2f}", "-i", f, "-frames:v", "1", "-vf", "scale=320:-2", out], 30)
    return out if r.returncode == 0 and out.exists() else None


def list_clips() -> list[Path]:
    d = clips_dir()
    if not d.is_dir():
        return []
    return sorted((p for p in d.iterdir() if p.suffix.lower() in (".mp4", ".mkv", ".gif") and not p.name.startswith(".")),
                  key=lambda p: p.stat().st_mtime, reverse=True)


current_game = ""                 # nazwa wykrytej gry - trafia do nazwy klipu (jak „tag gry” w Medalu)


def _safe(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "", name).strip()[:40]


def new_clip_path(prefix: str = "Klip") -> Path:
    clips_dir().mkdir(parents=True, exist_ok=True)
    game = _safe(current_game)
    return clips_dir() / f"{game + ' - ' if game else ''}{prefix} {time.strftime('%Y-%m-%d %H-%M-%S')}.mp4"


def screenshots_dir() -> Path:
    return clips_dir() / "Zrzuty ekranu"


def screenshot(ffmpeg: Path, input_args: Optional[list] = None) -> Path:
    """Zrzut całego ekranu (albo wybranego monitora) do PNG - tym samym mechanizmem co nagrywanie."""
    screenshots_dir().mkdir(parents=True, exist_ok=True)
    game = _safe(current_game)
    out = screenshots_dir() / f"{game + ' - ' if game else ''}Zrzut {time.strftime('%Y-%m-%d %H-%M-%S')}.png"
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"] + (input_args if input_args is not None else capture_input(1, "desktop", False)) + ["-frames:v", "1", out]
    r = _run(cmd, 30)
    if r.returncode != 0 or not out.exists():
        raise RuntimeError("Nie udało się zrobić zrzutu: " + (r.stderr or "")[-200:])
    return out


def filmstrip(ffmpeg: Path, f: Path, duration: float, n: int = 16, height: int = 48) -> Optional[Path]:
    """Pasek miniatur całego klipu (jak oś czasu w edytorach) - jeden obrazek JPEG."""
    if duration <= 0:
        return None
    thumbs_dir().mkdir(parents=True, exist_ok=True)
    out = thumbs_dir() / (f.stem + ".strip.jpg")
    if out.exists() and out.stat().st_mtime >= f.stat().st_mtime:
        return out
    vf = f"fps={n / duration:.5f},scale=-2:{height},tile={n}x1"
    r = _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", f, "-vf", vf, "-frames:v", "1", "-q:v", "5", out], 120)
    return out if r.returncode == 0 and out.exists() else None


def delete_clip(f: Path) -> None:
    f = Path(f)
    if f.parent != clips_dir():
        raise RuntimeError("To nie jest klip z biblioteki.")
    f.unlink(missing_ok=True)
    (thumbs_dir() / (f.stem + ".jpg")).unlink(missing_ok=True)


def rename_clip(f: Path, new_name: str) -> Path:
    f = Path(f)
    safe = re.sub(r'[\\/:*?"<>|]', "", new_name).strip().strip(".")[:80]
    if not safe:
        raise RuntimeError("Podaj nazwę klipu.")
    dest = f.with_name(safe + f.suffix)
    if dest.exists() and dest != f:
        raise RuntimeError("Klip o takiej nazwie już istnieje.")
    f.rename(dest)
    old = thumbs_dir() / (f.stem + ".jpg")
    if old.exists():
        old.unlink(missing_ok=True)
    return dest


def prune(max_gb: float, keep: Optional[set] = None) -> list[str]:
    """Usuwa najstarsze klipy, gdy biblioteka przekracza limit. 0 = bez limitu. Zwraca nazwy usuniętych."""
    removed: list[str] = []
    if not max_gb:
        return removed
    limit = int(max_gb * 2 ** 30)
    keep = keep or set()                                                  # ulubione nigdy nie są usuwane
    files = sorted((p for p in list_clips() if p.name not in keep), key=lambda p: p.stat().st_mtime)
    total = sum(p.stat().st_size for p in list_clips())
    while files and total > limit and len(files) > 1:
        f = files.pop(0)
        total -= f.stat().st_size
        removed.append(f.name)
        delete_clip(f)
    return removed


def disk_usage() -> int:
    return sum(p.stat().st_size for p in list_clips())


# --------------------------------------------------------------------------- odtwarzacz (klatki do wyświetlenia w aplikacji)
class FramePlayer:
    """Dekoduje klatki ffmpeg-iem (rawvideo przez rurę) i oddaje je funkcji on_frame(PIL.Image). Bez dźwięku - dźwięk jest w
    odtwarzaczu systemowym („Otwórz w odtwarzaczu”)."""

    def __init__(self, ffmpeg: Path, f: Path, width: int, on_frame: Callable, fps: int = 24, duration: float = 0.0):
        self.ffmpeg, self.f, self.w, self.on_frame, self.fps, self.duration = ffmpeg, Path(f), int(width) // 2 * 2, on_frame, fps, duration
        self._proc: Optional[subprocess.Popen] = None
        self._stop = threading.Event()
        self.h = 0

    def _size(self) -> tuple[int, int]:
        r = _run([self.ffmpeg, "-hide_banner", "-i", self.f], 30)
        m = re.search(r"Video:.*?,\s*(\d{2,5})x(\d{2,5})", r.stderr or "")
        sw, sh = (int(m.group(1)), int(m.group(2))) if m else (1920, 1080)
        return self.w, max(2, round(self.w * sh / sw / 2) * 2)

    def play(self, start: float = 0.0, on_end: Optional[Callable] = None) -> None:
        self.stop()
        self._stop.clear()
        w, h = self._size()
        self.h = h
        cmd = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", f"{start:.3f}", "-i", self.f, "-an",
               "-vf", f"fps={self.fps},scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        self._proc = subprocess.Popen([str(x) for x in cmd], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                      stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        threading.Thread(target=self._pump, args=(w, h, start, on_end), daemon=True).start()

    def _pump(self, w: int, h: int, start: float, on_end) -> None:
        from PIL import Image
        size, n, t0 = w * h * 3, 0, time.perf_counter()
        proc = self._proc
        while not self._stop.is_set() and proc is not None:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            n += 1
            due = t0 + n / self.fps                              # tempo odtwarzania w czasie rzeczywistym
            delay = due - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            self.on_frame(Image.frombuffer("RGB", (w, h), buf, "raw", "RGB", 0, 1), start + n / self.fps)
        if not self._stop.is_set() and on_end:
            on_end()

    def stop(self) -> None:
        self._stop.set()
        p, self._proc = self._proc, None
        if p and p.poll() is None:
            try:
                p.kill()
            except OSError:
                pass


# --------------------------------------------------------------------------- rejestrator (powtórka / nagrywanie)
class Recorder:
    """Zarządza procesem ffmpeg: tryb 'replay' (pętla segmentów) albo 'record' (ciągłe nagrywanie do pliku)."""

    def __init__(self):
        self.proc: Optional[subprocess.Popen] = None
        self.mode = ""
        self.out: Optional[Path] = None
        self.enc = ""
        self.cfg: dict = {}
        self.started = 0.0
        self.error = ""
        self.apps = None                                      # appaudio.AppAudio, gdy włączony dźwięk aplikacji

    def _start_apps(self, cfg: dict) -> None:
        from . import appaudio as aa
        if self.apps:
            self.apps.stop()
            self.apps = None
        if cfg.get("app_audio_on") and aa.supported():
            self.apps = aa.AppAudio()
            self.apps.start(buffer_dir().parent / "aderis-app-audio", cfg.get("app_audio") or {}, cfg.get("game_exes") or [])

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, mode: str, cfg: dict) -> None:
        ff = ffmpeg_exe()
        if not ff:
            raise RuntimeError("Brak ffmpeg - pobierz go najpierw.")
        if self.running:
            return
        self.cfg, self.mode, self.error = dict(cfg), mode, ""
        self.enc = cfg.get("encoder") or detect_encoder(ff, cfg.get("codec", "h264"))
        kw = dict(fps=cfg.get("fps", 30), quality=cfg.get("quality", "normal"), height=cfg.get("height", 0),
                  source=cfg.get("source", "desktop"), audio=cfg.get("audio", ""), input_args=cfg.get("input_args"))
        if mode == "replay":
            d = buffer_dir()
            shutil.rmtree(d, ignore_errors=True)
            d.mkdir(parents=True, exist_ok=True)
            cmd = replay_command(ff, d, self.enc, seconds=cfg.get("seconds", 60), **kw)
        else:
            self.out = new_clip_path("Nagranie")
            cmd = record_command(ff, self.out, self.enc, **kw)
        log.info("Start nagrywania (%s, %s)", mode, self.enc)
        self._start_apps(self.cfg)
        self.proc = subprocess.Popen([str(x) for x in cmd], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                     creationflags=NO_WINDOW)
        self.started = time.time()
        time.sleep(0.8)
        if self.proc.poll() is not None:                      # padło od razu (np. zły koder) - spróbuj procesorem
            err = (self.proc.stderr.read() or b"").decode("utf-8", "replace")[-400:]
            self.proc = None
            if not self.enc.startswith("lib"):
                log.warning("Koder %s nie działa (%s) - przełączam na procesor", self.enc, err)
                self.cfg["encoder"] = ENCODERS_BY.get(cfg.get("codec", "h264"), ENCODERS)[-1]
                return self.start(mode, self.cfg)
            raise RuntimeError("Nagrywanie nie wystartowało: " + err)

    def stop(self) -> Optional[Path]:
        p, self.proc = self.proc, None
        if not p:
            if self.apps:
                self.apps.stop()
            return None
        try:
            if p.poll() is None and p.stdin:
                p.stdin.write(b"q")                           # łagodne zakończenie - plik MP4 dostaje poprawny koniec
                p.stdin.flush()
        except OSError:
            pass
        try:
            p.wait(timeout=12)
        except subprocess.TimeoutExpired:
            p.kill()
        t_end = time.time()
        res = self.out if self.mode == "record" and self.out and self.out.exists() else None
        if self.apps:
            if res:
                attach = attach_app_audio(ffmpeg_exe(), res, self.apps, t_end)
                log.info("Dźwięk aplikacji w nagraniu: %s", attach)
            self.apps.stop()
            self.apps = None
        return res

    def save_replay(self) -> Path:
        ff = ffmpeg_exe()
        if not ff or self.mode != "replay" or not self.running:
            raise RuntimeError("Powtórka nie jest włączona.")
        global audio_note
        audio_note = ""
        t_end = time.time()
        out = save_replay(ff, buffer_dir(), new_clip_path("Powtórka"), self.cfg.get("seconds", 60), bool(self.cfg.get("audio")), is_hevc(self.enc))
        if self.apps and self.apps.active:
            ok = attach_app_audio(ff, out, self.apps, t_end)
            log.info("Dźwięk aplikacji w powtórce: %s", ok)
        return out


# --------------------------------------------------------------------------- skróty klawiszowe (RegisterHotKey - zwykłe API okna)
VK = {f"F{i}": 0x70 + i - 1 for i in range(1, 13)}
MODS = {"ALT": 0x1, "CTRL": 0x2, "SHIFT": 0x4}


def parse_hotkey(text: str) -> Optional[tuple[int, int]]:
    mods, vk = 0, None
    for part in str(text).upper().replace(" ", "").split("+"):
        if part in MODS:
            mods |= MODS[part]
        elif part in VK:
            vk = VK[part]
        elif len(part) == 1 and part.isalnum():
            vk = ord(part)
    return (mods, vk) if vk else None


def format_hotkey(mods: int, key: str) -> str:
    return "+".join([n.title() if n != "CTRL" else "Ctrl" for n, v in MODS.items() if mods & v] + [key.upper() if len(key) == 1 else key.upper()])


class Hotkeys:
    """Wątek z pętlą komunikatów: skróty globalne działają także, gdy okno aplikacji jest w tle (np. w grze)."""

    def __init__(self, bindings: dict[str, Callable[[], None]]):
        self.bindings = bindings                 # {"F9": fn, "F10": fn}
        self._tid = 0
        self._t: Optional[threading.Thread] = None
        self.failed: list[str] = []

    def start(self) -> None:
        if not NT or self._t:
            return
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    def _loop(self) -> None:
        import ctypes
        from ctypes import wintypes
        u, k = ctypes.windll.user32, ctypes.windll.kernel32
        self._tid = k.GetCurrentThreadId()
        ids = {}
        for i, (text, fn) in enumerate(self.bindings.items(), start=1):
            parsed = parse_hotkey(text)
            if parsed and u.RegisterHotKey(None, i, parsed[0] | 0x4000, parsed[1]):     # MOD_NOREPEAT
                ids[i] = fn
            else:
                self.failed.append(text)
        msg = wintypes.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312 and msg.wParam in ids:                              # WM_HOTKEY
                try:
                    threading.Thread(target=ids[msg.wParam], daemon=True).start()
                except Exception:
                    log.debug("hotkey", exc_info=True)
        for i in ids:
            u.UnregisterHotKey(None, i)

    def stop(self) -> None:
        if NT and self._tid:
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)            # WM_QUIT
        self._t = None


def list_audio_devices(ffmpeg: Path) -> list[str]:
    """Nazwy urządzeń audio DirectShow (mikrofon, „Stereo Mix” itp.) - do opcjonalnego dźwięku w klipach."""
    if not NT:
        return []
    try:
        r = _run([ffmpeg, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"], 20)
    except Exception:
        return []
    out, audio = [], False
    for line in (r.stderr or "").splitlines():
        if "DirectShow audio devices" in line:
            audio = True
        elif "DirectShow video devices" in line:
            audio = False
        m = re.search(r'"([^"]+)"', line)
        if audio and m and "Alternative name" not in line:
            out.append(m.group(1))
    return out
