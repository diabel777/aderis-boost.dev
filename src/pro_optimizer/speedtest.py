"""Profesjonalny test internetu: opóźnienie (ping), jitter, utrata pakietów, pobieranie, wysyłanie i opóźnienie pod obciążeniem
(bufferbloat) - czyli to, co naprawdę decyduje o grach online i streamingu. Serwery: wyłącznie speed.cloudflare.com (HTTPS)
- adres jest stały, nic z zewnątrz nie zmienia celu testu. Ruch jest ograniczony limitem bajtów i czasu."""
from __future__ import annotations

import statistics
import threading
import time
import urllib.request
from typing import Callable, Optional

HOST = "speed.cloudflare.com"
DOWN = f"https://{HOST}/__down?bytes="
UP = f"https://{HOST}/__up"
UA = "AderisBoost-SpeedTest/1"
MAX_BYTES = 600 * 1024 * 1024            # twardy limit całego testu


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):          # przekierowanie = podejrzane, test przerywamy
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def mbps(nbytes: int, seconds: float) -> float:
    return (nbytes * 8 / 1_000_000) / seconds if seconds > 0 else 0.0


def jitter(samples: list[float]) -> float:
    """Średnia różnica kolejnych pomiarów (jak w RFC 3550)."""
    if len(samples) < 2:
        return 0.0
    return statistics.mean(abs(b - a) for a, b in zip(samples, samples[1:]))


def grade(res: dict) -> dict:
    """Zamienia liczby na ocenę dla zwykłego człowieka: gry, wideorozmowy, streaming 4K."""
    ping, jit = res.get("ping"), res.get("jitter", 0)
    down, up, loss, loaded = res.get("down", 0), res.get("up", 0), res.get("loss", 0), res.get("loaded_ping")

    def lvl(ok_good, ok_mid):
        return "Świetnie" if ok_good else ("Dobrze" if ok_mid else "Słabo")
    gaming = lvl(ping is not None and ping < 35 and jit < 8 and loss == 0, ping is not None and ping < 70 and jit < 20 and loss < 2)
    video = lvl(up >= 8 and jit < 15 and loss == 0, up >= 3 and loss < 3)
    stream = lvl(down >= 50, down >= 20)
    bloat = None
    if ping is not None and loaded is not None:
        extra = loaded - ping
        bloat = "Brak problemu" if extra < 30 else ("Lekki" if extra < 100 else "Duży - włącz QoS/SQM w routerze")
    return {"Gry online": gaming, "Rozmowy wideo": video, "Streaming 4K": stream, "Opóźnienie pod obciążeniem": bloat or "-"}


def _ping_once(timeout: float = 4.0) -> Optional[float]:
    t = time.perf_counter()
    try:
        req = urllib.request.Request(DOWN + "0", headers={"User-Agent": UA, "Cache-Control": "no-cache"})
        with _opener.open(req, timeout=timeout) as r:
            r.read(1)
        return (time.perf_counter() - t) * 1000
    except Exception:
        return None


def measure_ping(n: int = 12, progress: Optional[Callable[[float], None]] = None) -> dict:
    ok, lost = [], 0
    for i in range(n):
        v = _ping_once()
        if v is None:
            lost += 1
        else:
            ok.append(v)
        if progress:
            progress((i + 1) / n)
    if not ok:
        return {"ping": None, "jitter": 0.0, "loss": 100.0, "ping_samples": [], "ping_min": None, "ping_max": None}
    return {"ping": statistics.median(ok), "jitter": jitter(ok), "loss": round(lost / n * 100, 1), "ping_samples": [round(x, 1) for x in ok],
            "ping_min": min(ok), "ping_max": max(ok)}


class _Counter:
    def __init__(self):
        self.bytes = 0
        self.lock = threading.Lock()

    def add(self, n: int) -> None:
        with self.lock:
            self.bytes += n


def _run_parallel(worker, threads: int, seconds: float, on_tick: Callable[[float, float], None], stop: threading.Event,
                  series: Optional[list] = None) -> tuple[int, float]:
    ctr = _Counter()
    deadline = time.perf_counter() + seconds
    ts = [threading.Thread(target=worker, args=(ctr, deadline, stop), daemon=True) for _ in range(threads)]
    start = time.perf_counter()
    for t in ts:
        t.start()
    last_b, last_t = 0, start
    while time.perf_counter() < deadline and not stop.is_set():
        time.sleep(0.2)
        now = time.perf_counter()
        b = ctr.bytes
        cur = mbps(b - last_b, now - last_t)
        if series is not None:
            series.append((round(now - start, 2), round(cur, 2)))
        on_tick(cur, min(1.0, (now - start) / seconds))
        last_b, last_t = b, now
    stop_flag = time.perf_counter()
    for t in ts:
        t.join(timeout=3)
    # średnia po pierwszej sekundzie (rozbieg TCP) daje uczciwszy wynik
    elapsed = max(0.5, stop_flag - start)
    return ctr.bytes, elapsed


def measure_download(seconds: float, on_tick, stop: threading.Event, threads: int = 4, series: Optional[list] = None, total: Optional[list] = None) -> float:
    def worker(ctr, deadline, stop):
        while time.perf_counter() < deadline and not stop.is_set() and ctr.bytes < MAX_BYTES:
            try:
                req = urllib.request.Request(DOWN + str(25_000_000), headers={"User-Agent": UA})
                with _opener.open(req, timeout=8) as r:
                    while time.perf_counter() < deadline and not stop.is_set():
                        chunk = r.read(65536)
                        if not chunk:
                            break
                        ctr.add(len(chunk))
            except Exception:
                time.sleep(0.2)
    b, el = _run_parallel(worker, threads, seconds, on_tick, stop, series)
    if total is not None:
        total.append(b)
    return mbps(b, el)


def measure_upload(seconds: float, on_tick, stop: threading.Event, threads: int = 3, series: Optional[list] = None, total: Optional[list] = None) -> float:
    payload = bytes(2_000_000)

    def worker(ctr, deadline, stop):
        while time.perf_counter() < deadline and not stop.is_set() and ctr.bytes < MAX_BYTES:
            try:
                req = urllib.request.Request(UP, data=payload, method="POST",
                                             headers={"User-Agent": UA, "Content-Type": "application/octet-stream"})
                with _opener.open(req, timeout=10) as r:
                    r.read(1)
                ctr.add(len(payload))
            except Exception:
                time.sleep(0.2)
    b, el = _run_parallel(worker, threads, seconds, on_tick, stop, series)
    if total is not None:
        total.append(b)
    return mbps(b, el)


def server_info() -> dict:
    """Skąd odpowiada serwer testu (miasto/centrum danych) i kto jest dostawcą łącza - to informacja z Cloudflare, bez adresu IP."""
    out: dict = {}
    try:
        import json
        req = urllib.request.Request(f"https://{HOST}/meta", headers={"User-Agent": UA})
        with _opener.open(req, timeout=5) as r:
            d = json.loads(r.read(20000).decode("utf-8", "replace"))
        col = d.get("colo") if isinstance(d.get("colo"), dict) else {}
        out = {"colo": col.get("iata") or d.get("colo") if not isinstance(d.get("colo"), dict) else col.get("iata"),
               "colo_city": col.get("city"), "isp": d.get("asOrganization"), "asn": d.get("asn"),
               "country": d.get("country"), "city": d.get("city"), "protocol": d.get("httpProtocol")}
    except Exception:
        try:
            req = urllib.request.Request(f"https://{HOST}/cdn-cgi/trace", headers={"User-Agent": UA})
            with _opener.open(req, timeout=5) as r:
                for line in r.read(4000).decode("utf-8", "replace").splitlines():
                    k, _, v = line.partition("=")
                    if k in ("colo", "loc", "http"):
                        out[{"colo": "colo", "loc": "country", "http": "protocol"}[k]] = v
        except Exception:
            pass
    return {k: v for k, v in out.items() if v not in (None, "")}


def connect_timings() -> dict:
    """Rozbicie pierwszego połączenia: DNS, TCP, TLS (ms) - pokazuje, czy problem jest w DNS, trasie czy szyfrowaniu."""
    import socket
    import ssl
    out: dict = {}
    try:
        t0 = time.perf_counter()
        addr = socket.getaddrinfo(HOST, 443, type=socket.SOCK_STREAM)[0][4]
        out["dns_ms"] = (time.perf_counter() - t0) * 1000
        t1 = time.perf_counter()
        sock = socket.create_connection(addr[:2], timeout=5)
        out["tcp_ms"] = (time.perf_counter() - t1) * 1000
        t2 = time.perf_counter()
        ctx = ssl.create_default_context()
        with ctx.wrap_socket(sock, server_hostname=HOST) as tls:
            out["tls_ms"] = (time.perf_counter() - t2) * 1000
            out["tls_version"] = tls.version()
    except Exception:
        pass
    return out


def score(res: dict) -> int:
    """Ogólna ocena 0-100: ping, jitter, utrata, bufferbloat i prędkość (wagi dla grania i codziennego użycia)."""
    pts = 0.0
    ping, jit, loss = res.get("ping"), res.get("jitter") or 0, res.get("loss") or 0
    if ping is None:
        return 0
    pts += max(0, 30 - max(0, ping - 15) * 0.4)                  # do 30 pkt za ping
    pts += max(0, 15 - jit * 0.75)                               # do 15 za jitter
    pts += max(0, 15 - loss * 5)                                 # do 15 za brak strat
    lp = res.get("loaded_ping")
    pts += 15 if lp is None else max(0, 15 - max(0, lp - ping) * 0.1)
    pts += min(15, (res.get("down") or 0) / 100 * 15)            # do 15 za pobieranie (100 Mb/s = max)
    pts += min(10, (res.get("up") or 0) / 20 * 10)               # do 10 za wysyłanie (20 Mb/s = max)
    return int(round(max(0, min(100, pts))))


def score_label(sc: int) -> tuple[str, str]:
    if sc >= 85:
        return "Doskonałe", "success"
    if sc >= 65:
        return "Dobre", "success"
    if sc >= 40:
        return "Przeciętne", "warning"
    return "Słabe", "danger"


def run(on_phase: Callable[[str, float, Optional[float]], None], stop: Optional[threading.Event] = None) -> dict:
    """Pełny test. on_phase(nazwa, postęp 0-1, bieżąca prędkość Mb/s lub None). Zwraca też serie do wykresów i szczegóły serwera."""
    stop = stop or threading.Event()
    started = time.perf_counter()
    res: dict = {"time": int(time.time())}
    on_phase("ping", 0.0, None)
    res["timings"] = connect_timings()
    res["server"] = server_info()
    res.update(measure_ping(12, lambda p: on_phase("ping", p, None)))
    if res["ping"] is None:
        res.update({"down": 0.0, "up": 0.0, "error": "Brak połączenia z serwerem testu."})
        return res
    if stop.is_set():
        return res
    on_phase("down", 0.0, 0.0)
    loaded: list[float] = []
    pinger_stop = threading.Event()

    def loaded_pinger():
        time.sleep(1.5)
        while not pinger_stop.is_set():
            v = _ping_once(3.0)
            if v is not None:
                loaded.append(v)
            time.sleep(0.4)
    threading.Thread(target=loaded_pinger, daemon=True).start()
    dseries: list = []
    dtotal: list = []
    res["down"] = measure_download(8, lambda s, p: on_phase("down", p, s), stop, series=dseries, total=dtotal)
    pinger_stop.set()
    res["loaded_ping"] = statistics.median(loaded) if loaded else None
    res["loaded_samples"] = [round(x, 1) for x in loaded]
    res["down_series"] = dseries
    res["down_peak"] = max((v for _t, v in dseries), default=res["down"])
    if stop.is_set():
        return res
    on_phase("up", 0.0, 0.0)
    useries: list = []
    utotal: list = []
    res["up"] = measure_upload(6, lambda s, p: on_phase("up", p, s), stop, series=useries, total=utotal)
    res["up_series"] = useries
    res["up_peak"] = max((v for _t, v in useries), default=res["up"])
    res["data_mb"] = round((sum(dtotal) + sum(utotal)) / 1e6, 1)
    res["duration"] = round(time.perf_counter() - started, 1)
    res["grade_score"] = score(res)
    on_phase("done", 1.0, None)
    return res


# ----------------------------------------------------------------------------- kontekst, porady, raport
def _private(ip: str) -> bool:
    return ip.startswith(("10.", "192.168.", "127.", "169.254.")) or (ip.startswith("172.") and ip.split(".")[1:2] and 16 <= int(ip.split(".")[1]) <= 31)


def connection_info() -> dict:
    """Co wiemy o łączu komputera: typ (kabel/Wi-Fi), szybkość karty, sygnał Wi-Fi, obciążenie. Tylko odczyt, bez wysyłania."""
    info: dict = {"type": "nieznane", "adapter": "", "link_mbps": None, "wifi_signal": None, "wifi_band": "",
                  "cpu": None, "ram": None, "os": ""}
    try:
        import platform
        import psutil
        info["os"] = f"{platform.system()} {platform.release()}"
        info["cpu"] = psutil.cpu_percent(interval=0.3)
        info["ram"] = psutil.virtual_memory().percent
    except Exception:
        pass
    try:
        from . import ps
        if ps.IS_WINDOWS:
            ok, data = ps.run_json("Get-NetAdapter | Where-Object {$_.Status -eq 'Up' -and -not $_.Virtual} | "
                                   "Select-Object Name,InterfaceDescription,LinkSpeed,PhysicalMediaType,NdisPhysicalMedium | ConvertTo-Json", 20)
            if ok and data:
                a = data[0]
                media = f"{a.get('PhysicalMediaType', '')} {a.get('Name', '')} {a.get('InterfaceDescription', '')}".lower()
                info["type"] = "Wi-Fi" if ("802.11" in media or "wi-fi" in media or "wireless" in media or "wlan" in media) else "kabel (Ethernet)"
                info["adapter"] = str(a.get("InterfaceDescription") or "")
                ls = str(a.get("LinkSpeed") or "")
                num = "".join(ch for ch in ls.split()[0] if ch.isdigit() or ch == ".") if ls else ""
                if num:
                    mult = 1000 if "Gb" in ls else (0.001 if "Kb" in ls else 1)
                    info["link_mbps"] = float(num) * mult
            ok, data = ps.run_json("Get-NetIPConfiguration | Where-Object {$_.NetAdapter.Status -eq 'Up' -and $_.IPv4DefaultGateway} | "
                                   "Select-Object -First 1 | ForEach-Object { [pscustomobject]@{gw=$_.IPv4DefaultGateway.NextHop; "
                                   "dns=@($_.DNSServer.ServerAddresses | Where-Object {$_ -notmatch ':'})} } | ConvertTo-Json", 20)
            if ok and data and isinstance(data[0], dict):
                gw = str(data[0].get("gw") or "")
                dns = data[0].get("dns") or []
                dns = [dns] if isinstance(dns, str) else list(dns)
                info["dns"] = [d if not _private(d) else "router (adres lokalny)" for d in dns][:3]
                if gw and all(ch.isdigit() or ch == "." for ch in gw):
                    rc, out = ps.run(f"ping -n 4 {gw}", 15)
                    import re
                    m = re.findall(r"(?:=|<)\s*(\d+)\s*(?:ms|ms)", out)
                    vals = [float(x) for x in m]
                    if vals:
                        info["gateway_ms"] = sum(vals) / len(vals)
            if info["type"] == "Wi-Fi":
                rc, out = ps.run("netsh wlan show interfaces", 10)
                for line in out.splitlines():
                    k, _, v = line.partition(":")
                    k, v = k.strip().lower(), v.strip()
                    if k in ("signal", "sygnał") and v.endswith("%"):
                        info["wifi_signal"] = int(v[:-1] or 0)
                    if k in ("radio type", "typ radia"):
                        info["wifi_band"] = v
    except Exception:
        pass
    return info


def advice(res: dict, info: dict, context: Optional[dict] = None) -> list[dict]:
    """Lista porad: {'title','text','page'} - page to strona aplikacji, na którą można przeskoczyć (lub None)."""
    context = context or {}
    out: list[dict] = []
    ping, jit, loss = res.get("ping"), res.get("jitter", 0) or 0, res.get("loss", 0) or 0
    down, up, loaded = res.get("down", 0) or 0, res.get("up", 0) or 0, res.get("loaded_ping")
    wifi = (context.get("conn") or info.get("type") or "").lower().startswith("wi")
    link = info.get("link_mbps")

    def add(title, text, page=None):
        out.append({"title": title, "text": text, "page": page})

    if wifi:
        if (info.get("wifi_signal") or 100) < 60:
            add("Słaby sygnał Wi-Fi", f"Sygnał to tylko {info.get('wifi_signal')}%. Podejdź bliżej routera albo podłącz komputer kablem - "
                "to najpewniejszy sposób na niższy ping.")
        if ping and (ping > 40 or jit > 15):
            add("Wi-Fi zwiększa ping", "Wi-Fi zawsze dodaje opóźnienia i skoki. W grach najlepiej użyć kabla sieciowego. Jeśli się nie da: "
                "sieć 5 GHz zamiast 2,4 GHz i brak ścian między komputerem a routerem.")
    if link and down and link < 150 and down > link * 0.8:
        add("Karta sieciowa ogranicza prędkość", f"Karta pracuje na {link:.0f} Mb/s - to Twój sufit. Sprawdź kabel (powinien być kat. 5e lub lepszy) i port w routerze.")
    if ping and ping > 70:
        add("Wysoki ping", "Zrestartuj router (wyjmij zasilanie na 30 s). Jeśli się nie poprawi, zmień serwery DNS w „Szybszy Windows i internet”. "
            "Przy stałym pingu >70 ms zgłoś to dostawcy z raportem poniżej.", "system")
    if jit > 20:
        add("Niestabilne połączenie (jitter)", "Skoki opóźnienia psują grę i rozmowy. Zamknij programy, które pobierają w tle (aktualizacje, torrent, chmura).")
    if loss and loss > 1:
        add("Gubienie pakietów", "To zwykle wina kabla, gniazdka lub dostawcy. Wymień kabel i zrób test ponownie. Jeśli dalej gubi - zgłoś awarię z raportem.")
    if loaded is not None and ping is not None and loaded - ping > 100:
        add("Bufferbloat: łącze się „zapycha”", f"Pod obciążeniem ping rośnie z {ping:.0f} do {loaded:.0f} ms. W routerze włącz QoS / SQM (Smart Queue), "
            "a limit prędkości ustaw na ok. 90% wyniku testu.")
    if (info.get("cpu") or 0) > 85 or (info.get("ram") or 0) > 90:
        add("Komputer był mocno obciążony", "Podczas testu procesor lub pamięć były prawie pełne - wynik może być zaniżony. Zamknij programy i powtórz test.", "dashboard")
    if context.get("others") == "tak":
        add("Inni korzystali z internetu", "Gdy ktoś ogląda filmy lub pobiera, Twoje łącze jest dzielone. Powtórz test, gdy nikt inny nie korzysta.")
    if down and down < 20:
        add("Niska prędkość pobierania", "Sprawdź w umowie, jaką prędkość masz zapłaconą. Jeśli wynik jest wyraźnie niższy (poniżej ~70%), reklamuj usługę z raportem.")
    if not out:
        add("Wszystko w porządku", "Łącze wygląda zdrowo. Jeśli coś mimo to się tnie, problem jest raczej po stronie serwera gry niż Twojego internetu.")
    return out


def report_text(res: dict, info: dict, context: Optional[dict] = None, app_version: str = "") -> str:
    from . import speedreport
    return speedreport.text(res, info, context, app_version)

