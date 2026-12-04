"""Zrzuty stron 4.9 (Linux + Xvfb):  xvfb-run -s "-screen 0 1400x1000x24" python tests/ui_v49_smoke.py OUT_DIR"""
import os, random, subprocess, sys, tempfile, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
out = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()); out.mkdir(parents=True, exist_ok=True)
tmp = Path(tempfile.mkdtemp())
for k, v in {"LOCALAPPDATA": tmp / "L", "APPDATA": tmp / "R", "PRO_OPT_HOME": tmp / "L" / "P"}.items():
    os.environ[k] = str(v); Path(v).mkdir(parents=True, exist_ok=True)
from pro_optimizer import cloud, downloadlog, paths, sensors, snapshot, storage
paths.ensure_dirs()
cloud.is_linked = lambda: True
cloud.ai_usage = lambda: {"used": 4200, "limit": 15000, "resets_at": (time.time() + 5 * 3600) * 1000}
cloud.list_items = lambda kind, *a, **k: ([{"id": 7, "name": "Kopia", "size": 120000, "meta": {"created": time.time() - 86400 * 3, "label": "Automatyczna kopia", "parts": ["windows", "apps"]}}] if kind == "backup" else [])
from pro_optimizer.ui.app import App
app = App()
def pump(s):
    end = time.time() + s
    while time.time() < end: app.update(); time.sleep(0.03)
def shot(n):
    pump(0.8); subprocess.run(["import", "-window", "root", str(out / f"{n}.png")], check=True)
pump(2.0)
# --- pobrane
downloadlog.add("update", "Aktualizacja 4.9.0", "Pobrana, sprawdzona (podpis + SHA-256) i rozpakowana.", "Serwer", 31_000_000)
downloadlog.add("report", "Raport z testu internetu 02.12.2026 21:10", "", "Dysk + Chmura", 18_000)
downloadlog.add("backup", "Automatyczna kopia (42 plików)", "", "Chmura", 220_000)
app.show_page("downloads"); shot("pobrane")
# --- asystent
app.show_page("assistant"); pump(1.0)
pg = app.page("assistant"); pg.history = [{"role": "user", "content": "Jaki mam ping?"}]
pg._bubble("user", "Jaki mam ping?"); pg._bubble("assistant", "Zrób test internetu - pokażę Ci wynik.", [{"id": "open_page", "label": "Otwórz: Test internetu", "desc": "", "args": {"page": "speed"}}])
pg.entry.insert(0, "test pisania")
shot("asystent")
print("entry ok:", pg.entry.get(), "chips visible:", pg.chips.winfo_ismapped(), "entry mapped:", pg.entry.winfo_ismapped())
# --- kopie
app.show_page("backups"); pump(1.5); shot("kopie")
# --- wentylatory
app.show_page("fan"); pump(0.5)
fp = app.page("fan")
fp._reading = sensors.Reading(cpu_load=34, cpu_freq_mhz=4200, cpu_cores=8, cpu_threads=16, cpu_temp=58, ram_percent=71, ram_used=22*2**30, ram_total=32*2**30,
    disks=[sensors.Disk("C:\\", 1000*2**30, 640*2**30, 64.0)], disk_read_mbs=12, disk_write_mbs=3,
    disk_drives=[{"name": "Samsung 980 PRO", "temp": 44.0, "health": "Healthy", "media": "SSD", "size": 1, "wear": 3}],
    net_down_mbps=8.2, net_up_mbps=1.1, top_procs=[("chrome.exe", 14.0), ("RobloxPlayerBeta.exe", 6.0)])
fp._render_overview(); shot("wentylatory")
# --- test internetu
from pro_optimizer import speedtest as st
app.show_page("speed"); pump(0.5)
sp = app.page("speed")
res = {"time": int(time.time()), "down": 212.4, "up": 41.3, "ping": 14, "jitter": 2.2, "loss": 0.0, "loaded_ping": 48, "ping_samples": [14, 15, 13, 16, 14, 14, 15, 13, 14, 22, 14, 14],
       "loaded_samples": [40, 48, 55, 47, 52], "down_series": [(i * .2, 150 + random.random() * 80) for i in range(40)], "up_series": [(i * .2, 35 + random.random() * 10) for i in range(30)],
       "server": {"colo": "WAW", "colo_city": "Warsaw", "isp": "Orange Polska", "asn": 5617}, "timings": {"dns_ms": 9, "tcp_ms": 14, "tls_ms": 31, "tls_version": "TLSv1.3"},
       "down_peak": 231, "up_peak": 45, "data_mb": 410, "duration": 23.5, "_info": {"type": "kabel (Ethernet)", "adapter": "Realtek 2.5GbE", "link_mbps": 2500, "gateway_ms": 1.2, "dns": ["1.1.1.1"], "cpu": 12, "ram": 50, "os": "Windows 11"}}
res["grade_score"] = st.score(res)
sp.last = None
sp._autosave = lambda r: None
sp._finish(res); sp.reload_history(); pump(0.5)
shot("test_internetu_gora")
app.update(); sp.body._parent_canvas.yview_moveto(0.55); shot("test_internetu_srodek")
sp.body._parent_canvas.yview_moveto(1.0); shot("test_internetu_dol")
print("V49 SMOKE DONE"); app.destroy()
