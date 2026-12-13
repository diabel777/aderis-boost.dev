import time

from aderis_boost import appaudio as aa


def test_slot_writer_and_read_range(tmp_path, monkeypatch):
    t0 = 1_800_000_003.0
    monkeypatch.setattr(aa.time, "time", lambda: t0)
    w = aa.SlotWriter(tmp_path)
    tone = (b"\x10\x00\x10\x00") * (aa.RATE * 3)          # 3 s dźwięku od t0 (przecina granicę kawałka)
    w.write(tone)
    w.close()
    got = aa.read_range(tmp_path, t0, t0 + 3)
    assert got == tone
    # przed początkiem nagrania jest cisza, a długość się zgadza
    pre = aa.read_range(tmp_path, t0 - 2, t0 + 1)
    assert len(pre) == 3 * aa.RATE * aa.FRAME_BYTES
    assert pre[: 2 * aa.RATE * aa.FRAME_BYTES] == b"\x00" * (2 * aa.RATE * aa.FRAME_BYTES)
    assert pre[2 * aa.RATE * aa.FRAME_BYTES:] == tone[: aa.RATE * aa.FRAME_BYTES]
    assert aa.has_sound(got) and not aa.has_sound(b"\x00" * 1000)


def test_pad_to_now_fills_silence(tmp_path, monkeypatch):
    now = [1_800_000_000.0]
    monkeypatch.setattr(aa.time, "time", lambda: now[0])
    w = aa.SlotWriter(tmp_path)
    now[0] += 1.0
    w.pad_to_now()
    assert w.pos == int(1_800_000_001.0 * aa.RATE)


def test_mix_command_volumes(tmp_path):
    cmd = aa.mix_command("ffmpeg", tmp_path / "v.mp4", [(tmp_path / "a.pcm", 0.5), (tmp_path / "b.pcm", 1.5)], tmp_path / "o.mp4")
    txt = " ".join(str(x) for x in cmd)
    assert "volume=0.500" in txt and "volume=1.500" in txt and "amix=inputs=2" in txt and "-map 0:v" in txt


def test_defaults_and_names():
    d = aa.default_apps()
    assert d["discord.exe"]["on"] and not d["chrome.exe"]["on"]
    assert aa.friendly("Opera.exe") == "Opera" and aa.friendly("foo.exe") == "foo"


def test_attach_app_audio_end_to_end(tmp_path, monkeypatch):
    """Prawdziwy ffmpeg: obraz + dwie 'aplikacje' z różną głośnością -> klip ma ścieżkę audio."""
    import shutil
    import subprocess

    import pytest
    ff = shutil.which("ffmpeg")
    if not ff:
        pytest.skip("brak ffmpeg")
    from aderis_boost import clips as cl
    video = tmp_path / "v.mp4"
    subprocess.run([ff, "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=160x90:d=3:r=15", "-pix_fmt", "yuv420p", str(video)], check=True)
    t_end = 1_800_000_010.0
    monkeypatch.setattr(aa.time, "time", lambda: t_end - 3)
    base = tmp_path / "aa"
    for name in ("discord", "chrome"):
        w = aa.SlotWriter(base / name)
        w.write((b"\x00\x20\x00\x20") * (aa.RATE * 3))
        w.close()
    mgr = aa.AppAudio()
    mgr.base, mgr.apps = base, {"discord.exe": {"on": True, "vol": 50}, "chrome.exe": {"on": True, "vol": 150}}
    assert cl.attach_app_audio(ff, video, mgr, t_end)
    r = subprocess.run([ff, "-hide_banner", "-i", str(video)], capture_output=True, text=True)
    assert "Audio:" in r.stderr


def test_status_all_and_system_name(tmp_path):
    mgr = aa.AppAudio()
    mgr.base, mgr.apps = tmp_path, {"discord.exe": {"on": True, "vol": 80}}
    (tmp_path / "discord").mkdir()
    (tmp_path / "discord" / "status.txt").write_text("błąd: Initialize[A]: 0x88890008", encoding="utf-8")
    st = mgr.status_all()
    assert st["discord.exe"].startswith("błąd")
    assert aa.friendly(aa.SYSTEM) == "Cały dźwięk systemu"
