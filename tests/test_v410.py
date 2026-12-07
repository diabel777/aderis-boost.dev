import unittest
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


class TestPadsStageC(unittest.TestCase):
    def test_palette_and_custom_modes(self):
        from pro_optimizer import gamepad as gp
        cfg = gp.sanitize({"mode": "palette", "palette": [[255, 0, 0], [0, 0, 255], "x", [1, 2]], "palette_style": "bad",
                           "steps": [{"c": [0, 255, 0], "ms": 5, "fade": False}, {"c": [9, 9, 9], "ms": 99999}, 7]})
        self.assertEqual(cfg["mode"], "palette")
        self.assertEqual(len(cfg["palette"]), 2)
        self.assertEqual(cfg["palette_style"], "fade")
        self.assertEqual([s["ms"] for s in cfg["steps"]], [50, 10000])
        a = gp.frame_color(cfg, 0.0)
        b = gp.frame_color(cfg, 3.0)
        self.assertEqual(len(a), 3)
        self.assertNotEqual(a, b)
        cfg["mode"] = "custom"
        self.assertEqual(gp.frame_color(cfg, 0.01), [0, 255, 0])        # krok 1 skokowy
        self.assertEqual(gp.frame_color(cfg, 0.06), [9, 9, 9])          # po 50 ms krok 2
        big = gp.sanitize({"palette": [[i, 0, 0] for i in range(20)], "steps": [{"c": [1, 1, 1]}] * 30})
        self.assertEqual(len(big["palette"]), gp.MAX_PALETTE)
        self.assertEqual(len(big["steps"]), gp.MAX_STEPS)

    def test_battery_estimate_fallback_and_measured(self):
        from pro_optimizer import padbattery as pb
        t = pb.Tracker()
        t.add(80, "discharging", now=1000)
        self.assertIsNotNone(t.minutes_left())           # orientacyjnie od pierwszej próbki
        self.assertIn("orientacyjnie", pb.describe(t))
        t.add(78, "discharging", now=1000 + 120)
        self.assertTrue(t.is_measured())
        self.assertEqual(t.minutes_left(), 78)           # 1 %/min -> 78 min
        c = pb.Tracker()
        c.add(50, "charging", now=0)
        self.assertIn("naładowania", pb.describe(c))

    def test_player_leds_and_report(self):
        from pro_optimizer import gamepad as gp
        self.assertEqual(gp.player_mask(100), 0x1F)
        self.assertEqual(gp.player_mask(15), 0x04)
        self.assertNotEqual(gp.player_mask(50, True, 0.0), gp.player_mask(50, True, 0.6))
        rep = gp.build_dualsense({"_player": 0x0E, "color": [1, 2, 3]}, bluetooth=False, mode="keep")
        self.assertEqual(rep[0], 0x02)
        self.assertTrue(rep[2] & 0x10)          # valid_flag1: diody gracza
        self.assertEqual(rep[1 + 43], 0x0E)
        rep2 = gp.build_dualsense({"color": [1, 2, 3]}, bluetooth=False, mode="keep")
        self.assertFalse(rep2[2] & 0x10)
