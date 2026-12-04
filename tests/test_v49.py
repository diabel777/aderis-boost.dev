import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import json
import time
from pathlib import Path

import pytest

from pro_optimizer import autobackup, cloud, downloadlog, paths, sensors, speedreport, speedtest as st, storage


class FakeSettings(dict):
    def get(self, k, d=None):
        return super().get(k, d)

    def set(self, k, v):
        self[k] = v


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "install_root", lambda: tmp_path)
    monkeypatch.setattr(paths, "logs_dir", lambda: tmp_path / "logs")
    return tmp_path


def test_download_log_roundtrip_and_clear(home):
    downloadlog.add("update", "Aktualizacja 4.9.0", "ok", "Serwer", 1234)
    downloadlog.add("report", "Raport", "", "Dysk + Chmura", 10, ok=False)
    e = downloadlog.entries()
    assert [x["title"] for x in e] == ["Raport", "Aktualizacja 4.9.0"]       # najnowszy pierwszy
    assert e[0]["ok"] is False and e[1]["size"] == 1234
    downloadlog.clear()
    assert downloadlog.entries() == []


def test_download_log_ignores_garbage(home):
    f = home / "logs" / "downloads.jsonl"
    f.parent.mkdir(parents=True)
    f.write_text("nie json\n{\"t\": 1, \"title\": \"x\"}\n[1]\n", encoding="utf-8")
    assert len(downloadlog.entries()) == 1


def test_storage_modes(monkeypatch):
    s = FakeSettings()
    monkeypatch.setattr(cloud, "is_linked", lambda: True)
    assert storage.mode(s) == "both" and storage.plan(s) == (True, True)
    s["storage_mode"] = "cloud"
    assert storage.plan(s) == (False, True)
    s["storage_mode"] = "disk"
    assert storage.plan(s) == (True, False)
    monkeypatch.setattr(cloud, "is_linked", lambda: False)
    s["storage_mode"] = "cloud"
    assert storage.plan(s) == (True, False)          # bez logowania nic nie ginie - zostaje dysk
    assert "Nie jesteś zalogowany" in storage.mode_note(s)
    assert storage.where_label(True, True) == "Dysk + Chmura"


def _fake_snapshot(tmp_path, monkeypatch):
    from pro_optimizer import snapshot
    d = tmp_path / "Snapshots" / "2026-12-01_10-00-00"
    d.mkdir(parents=True)
    (d / "manifest.json").write_text("{}")
    s = snapshot.Snapshot(path=d, id=d.name, created=time.time(), label="x", parts=["windows"], files=[{"name": "a", "size": 5}])
    monkeypatch.setattr(autobackup.snapshot, "create", lambda *a, **k: s)
    monkeypatch.setattr(autobackup.roblox, "find_installs", lambda: {})
    return s


@pytest.mark.parametrize("mode,linked,upload_ok,exp_disk,exp_cloud", [
    ("both", True, True, True, True), ("disk", True, True, True, False), ("cloud", True, True, False, True),
    ("cloud", True, False, True, False), ("both", False, True, True, False)])
def test_autobackup_modes(home, monkeypatch, mode, linked, upload_ok, exp_disk, exp_cloud):
    s = _fake_snapshot(home, monkeypatch)
    uploads, deleted = [], []
    monkeypatch.setattr(cloud, "is_linked", lambda: linked)

    def up(snap):
        if not upload_ok:
            raise cloud.CloudError("brak sieci")
        uploads.append(snap)
        return 1
    monkeypatch.setattr(cloud, "sync_snapshot", up)
    monkeypatch.setattr(autobackup.snapshot, "delete", lambda snap: deleted.append(snap))
    monkeypatch.setattr(autobackup.snapshot, "prune", lambda n: None)
    st_ = FakeSettings(storage_mode=mode)
    res = autobackup.create(st_, [], "Test")
    assert res["disk"] is exp_disk and res["cloud"] is exp_cloud
    assert bool(deleted) == (not exp_disk)               # tryb „tylko chmura”: lokalna kopia znika po udanym wysłaniu
    assert st_["auto_backup_last"] > 0
    assert not autobackup.due(st_)
    assert downloadlog.entries()[0]["where"] in ("Dysk", "Chmura", "Dysk + Chmura")


def test_due_logic():
    s = FakeSettings()
    assert autobackup.due(s)
    s["auto_backup_last"] = time.time() - 8 * 86400
    assert autobackup.due(s)
    s["auto_backup"] = False
    assert not autobackup.due(s)


def test_score_and_labels():
    great = {"ping": 12, "jitter": 1, "loss": 0, "loaded_ping": 25, "down": 300, "up": 60}
    bad = {"ping": 180, "jitter": 60, "loss": 6, "loaded_ping": 600, "down": 5, "up": 1}
    assert st.score(great) >= 90 and st.score(bad) <= 20
    assert st.score({"ping": None}) == 0
    assert st.score_label(95)[0] == "Doskonałe" and st.score_label(10)[1] == "danger"


def test_report_escapes_and_has_all_sections():
    res = {"time": 1700000000, "down": 100.0, "up": 20.0, "ping": 20, "jitter": 2, "loss": 0, "loaded_ping": 50,
           "ping_samples": [20, 21], "loaded_samples": [50], "down_series": [(0, 90), (1, 110), (2, 100)], "up_series": [(0, 19), (1, 21)],
           "server": {"isp": "<script>alert(1)</script>", "colo": "WAW"}, "timings": {"dns_ms": 5, "tcp_ms": 9, "tls_ms": 20},
           "data_mb": 100, "duration": 20}
    info = {"type": "Wi-Fi", "adapter": "<img src=x onerror=1>", "wifi_signal": 55, "dns": ["1.1.1.1"]}
    h = speedreport.html(res, info, {}, "4.9.0")
    assert "<script>" not in h and "<img src=x" not in h and "&lt;script&gt;" in h
    assert "<svg" in h and "Słownik" in h and "Dla dostawcy" in h
    t = speedreport.text(res, info, {}, "4.9.0")
    for sec in ("1. WYNIKI", "2. OCENA", "3. SERWER", "4. ROZBICIE", "5. KOMPUTER", "6. CO RADZIMY", "7. SŁOWNIK", "8. DLA DOSTAWCY"):
        assert sec in t
    assert "adresu IP" in t


def test_report_handles_missing_data():
    res = {"time": 1, "down": 0.0, "up": 0.0, "ping": None, "jitter": 0, "loss": 100.0}
    assert speedreport.html(res, {}, None, "")
    assert speedreport.text(res, {}, None, "")


def test_sensor_levels():
    assert sensors.temp_level("cpu", 60) == sensors.OK and sensors.temp_level("cpu", 80) == sensors.WARN
    assert sensors.temp_level("gpu", 84) == sensors.HOT and sensors.temp_level("disk", None) == sensors.OK
    assert sensors.load_level(99) == sensors.HOT and sensors.load_level(50) == sensors.OK


def test_sensor_hub_reads_without_crash():
    r = sensors.Hub().read()
    assert r.ram_total > 0 and r.cpu_threads > 0


def test_usage_parsing():
    assert cloud._usage({"used": "5", "limit": 100, "resets_at": 123}) == {"used": 5, "limit": 100, "resets_at": 123}
    assert cloud._usage(None)["used"] == 0 and cloud._usage("x")["limit"] == 15000


def test_ask_ai_includes_usage(monkeypatch):
    seen = {}

    def fake(method, path, body=None, **k):
        seen["body"] = body
        return {"ok": True, "reply": "hej", "actions": [{"id": "x", "label": "L"}, "zle"], "usage": {"used": 10, "limit": 20}}
    monkeypatch.setattr(cloud, "_authed", fake)
    out = cloud.ask_ai([{"role": "user", "content": "a"}] * 12, {})
    assert out["usage"]["used"] == 10 and len(out["actions"]) == 1 and len(seen["body"]["messages"]) == 8


def test_shell_is_sandboxed_during_tests(tmp_path, monkeypatch):
    """Regresja: testy nie mogą dotykać prawdziwego pulpitu / Menu Start / rejestru (psuły skróty użytkownika po każdym buildzie)."""
    from pro_optimizer import shell
    monkeypatch.setenv("PRO_OPT_HOME", str(tmp_path / "home"))
    assert shell.sandbox()
    for p in shell.shortcut_paths().values():
        assert str(tmp_path) in str(p)
    assert shell.uninstall_key().endswith("-TEST")
    shell.stop_running_app()                      # w sandboksie nic nie robi (nie zabija prawdziwej aplikacji)
    monkeypatch.delenv("PRO_OPT_HOME")
    assert not shell.sandbox() and not shell.uninstall_key().endswith("-TEST")
