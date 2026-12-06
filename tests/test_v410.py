import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import os as _os
import time

import pytest

from pro_optimizer import cloud, disklimits, paths


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "install_root", lambda: tmp_path)
    monkeypatch.setattr(paths, "logs_dir", lambda: tmp_path / "logs")
    return tmp_path


def _mk(p, n, age):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * n)
    t = time.time() - age
    _os.utime(p, (t, t))


def test_enforce_removes_oldest_reports_first(home):
    rd = paths.reports_dir()
    _mk(rd / "stary.html", 700_000, 5000)
    _mk(rd / "sredni.html", 700_000, 3000)
    _mk(rd / "nowy.html", 700_000, 10)
    assert disklimits.usage()["reports"] == 2_100_000
    freed = disklimits.enforce(1)                       # limit 1 MB
    assert freed >= 700_000
    left = {f.name for f in rd.glob("*.html")}
    assert "nowy.html" in left and "stary.html" not in left


def test_enforce_zero_means_unlimited(home):
    _mk(paths.reports_dir() / "a.html", 5_000_000, 100)
    assert disklimits.enforce(0) == 0
    assert (paths.reports_dir() / "a.html").exists()


def test_limit_label():
    assert disklimits.limit_label(0) == "Bez limitu"
    assert disklimits.limit_label(512) == "512 MB"
    assert disklimits.limit_label(2048) == "2 GB"


def test_theme_derive_is_driven_by_one_color():
    from pro_optimizer.ui import theme
    a, b = theme.derive("blue"), theme.derive("pink")
    assert a["accent"] != b["accent"] and a["bg"] != b["bg"]
    assert theme.derive("nie-ma")["accent_name"] == "blue"          # nieznany kolor -> domyślny


def test_share_report_parses_and_surfaces_server_error(monkeypatch):
    monkeypatch.setattr(cloud, "_authed", lambda m, p, b=None, timeout=25.0: {"ok": True, "url": "https://x/s/" + "a" * 32, "used": 2, "limit": 3})
    r = cloud.share_report(5)
    assert r["used"] == 2 and r["limit"] == 3 and r["url"].endswith("a" * 32)

    def boom(*a, **k):
        raise cloud.CloudError("Masz już 3 aktywne udostępnienia.", 403)
    monkeypatch.setattr(cloud, "_authed", boom)
    with pytest.raises(cloud.CloudError):
        cloud.share_report(6)
