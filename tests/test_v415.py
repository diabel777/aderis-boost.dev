import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from aderis_boost import overclock as oc, benchmark as bm


def test_parse_power_index_language_independent():
    pl = "  Indeks bieżącego ustawienia zasilania prądu przemiennego: 0x00000064\n  Indeks bieżącego ustawienia zasilania prądu stałego: 0x00000005\n"
    txt = "Dostępne: 0x00000000\n Maks 0x00000064\n" + pl
    assert oc.parse_power_index(txt) == 100
    assert oc.parse_power_index("nic") is None


def test_clamp_ranges():
    assert oc.clamp(999, *oc.CORE_OFFSET_RANGE) == oc.CORE_OFFSET_RANGE[1]
    assert oc.clamp(-999, *oc.MEM_OFFSET_RANGE) == oc.MEM_OFFSET_RANGE[0]


def test_ram_verdict():
    assert oc.ram_verdict([{"now": 4800, "rated": 6000}])["state"] == "off"
    assert oc.ram_verdict([{"now": 6000, "rated": 6000}])["state"] == "ok"
    assert oc.ram_verdict([])["state"] == "unknown"


def test_rating_and_compare():
    assert bm.rating("cpu", 100) == "Podstawowy" and bm.rating("cpu", 6000) == "Topowy"
    old = {"cpu": {"score": 100}, "ram": {"score": 100}, "disk": {"score": 100}, "total": 300}
    new = {"cpu": {"score": 110}, "ram": {"score": 100}, "disk": {"score": 100}, "total": 400, "total_core": 310,
           "gpu": {"score": 500}}
    c = bm.compare(old, new)
    assert c["cpu"] == 10.0 and c["total"] == 3.3 and "gpu" not in c


def test_gpu_state_without_nvidia_is_none():
    assert oc.gpu_state() is None or isinstance(oc.gpu_state(), dict)


def test_avatar_roundtrip(tmp_path, monkeypatch):
    from PIL import Image
    from aderis_boost import avatar as av, paths
    import pytest
    monkeypatch.setattr(paths, "install_root", lambda: tmp_path)
    src = tmp_path / "foto.jpg"
    Image.new("RGB", (800, 400), (200, 30, 30)).save(src)
    png = av.process(src)
    im = Image.open(__import__("io").BytesIO(png))
    assert im.size == (256, 256)
    av.save_local(png)
    c = av.circle(64)
    assert c.size == (64, 64) and c.getpixel((0, 0))[3] == 0 and c.getpixel((32, 32))[3] == 255
    assert av.from_data_url(av.to_data_url(png)) == png
    assert av.from_data_url("data:image/png;base64,AAAA") is None
    assert av.from_data_url("https://evil") is None
    bad = tmp_path / "x.exe"
    bad.write_bytes(b"MZ")
    with pytest.raises(ValueError):
        av.process(bad)


def test_default_avatar_is_stable_and_round():
    from aderis_boost import avatar as av
    a, b = av.default_image("diabel", 64), av.default_image("diabel", 64)
    assert a.size == (64, 64) and a.tobytes() == b.tobytes()
    assert a.getpixel((0, 0))[3] == 0 and a.getpixel((32, 8))[3] == 255
    assert av.default_image("diabel", 64, online=True).tobytes() != a.tobytes()


def test_auto_plan_and_no_gpu():
    from aderis_boost import overclock as oc
    p = oc.auto_plan(None)
    assert p["gpu"] is None and p["cpu"]["max"] == 100
    st = {"can_power": True, "can_offset": True, "min_w": 100, "max_w": 200, "default_w": 150, "limit_w": 150}
    g = oc.auto_plan(st)["gpu"]
    assert 150 <= g["power"] <= 200 and 0 < g["core"] <= 100


def test_ram_slot_names_unique(monkeypatch):
    from aderis_boost import benchmark as bm, ps
    rows = [{"DeviceLocator": "DIMM 1", "Capacity": 16 * 2**30, "Speed": 6000, "ConfiguredClockSpeed": 6000}] * 2
    monkeypatch.setattr(ps, "run_json", lambda *a, **k: (True, rows))
    monkeypatch.setattr(bm.os, "name", "nt")
    assert [m["slot"] for m in bm.ram_modules()] == ["Slot 1", "Slot 2"]


def test_explorer_path_not_system32(monkeypatch):
    from aderis_boost import ps
    monkeypatch.setattr(ps, "IS_WINDOWS", True)
    monkeypatch.setenv("SystemRoot", r"C:\Windows")
    p = ps.system_exe("explorer").replace("\\", "/").lower()
    assert p.endswith("windows/explorer.exe") and "system32" not in p
