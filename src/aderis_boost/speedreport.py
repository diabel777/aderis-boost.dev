"""Rozbudowany raport z testu internetu: wersja tekstowa (do wklejenia dostawcy) i HTML (do przeglądania, druku, PDF).
HTML jest samodzielny: bez skryptów i bez zewnętrznych plików, wykresy to wbudowane SVG. Każda wartość jest escapowana."""
from __future__ import annotations

import html as _h
import statistics
import time
from typing import Optional

from . import speedtest as st

DICT = [
    ("Pobieranie (Mb/s)", "Jak szybko komputer ściąga dane: filmy, gry, strony. Im więcej, tym lepiej."),
    ("Wysyłanie (Mb/s)", "Jak szybko komputer wysyła dane: rozmowy wideo, streamy, kopie w chmurze."),
    ("Ping (ms)", "Czas, w jakim serwer odpowiada. W grach najważniejszy: poniżej 35 ms to świetnie, powyżej 70 ms już czuć opóźnienie."),
    ("Jitter (ms)", "Jak bardzo ping „skacze”. Duży jitter = zacięcia w grze i rozmowie, nawet gdy średni ping jest niski."),
    ("Utrata pakietów (%)", "Ile danych gubi się po drodze. Powinno być 0%. Już 1-2% psuje grę online."),
    ("Ping pod obciążeniem", "Ping w trakcie pobierania. Gdy mocno rośnie, router „zapycha się” (bufferbloat) i gra tnie, gdy ktoś coś pobiera."),
    ("DNS / TCP / TLS", "Trzy kroki nawiązania połączenia: znalezienie adresu (DNS), połączenie z serwerem (TCP), szyfrowanie (TLS). Pokazują, gdzie jest wolno."),
    ("Ping do routera", "Opóźnienie do Twojego routera. Gdy już ono jest wysokie (>5 ms), problemem jest Wi-Fi lub kabel w domu, nie dostawca."),
]


def _f(v, unit="", nd=1) -> str:
    return "brak" if v is None else f"{v:.{nd}f}{unit}"


def _eta(down: float, gb: float) -> str:
    if not down:
        return "-"
    sec = gb * 8000 / down
    return f"{int(sec // 3600)} godz. {int(sec % 3600 // 60)} min" if sec >= 3600 else f"{max(1, int(sec // 60))} min"


def stats_of(series: list) -> dict:
    vals = [v for _t, v in series] or [0.0]
    return {"avg": statistics.mean(vals), "min": min(vals), "max": max(vals), "stdev": statistics.pstdev(vals) if len(vals) > 1 else 0.0}


def uses(res: dict) -> list[tuple[str, str, str]]:
    """(zastosowanie, ocena, wyjaśnienie)."""
    g = st.grade(res)
    down, up = res.get("down") or 0, res.get("up") or 0
    return [
        ("Gry online", g["Gry online"], "Liczy się głównie ping, jitter i brak gubienia pakietów."),
        ("Rozmowy wideo", g["Rozmowy wideo"], "Potrzebne stabilne wysyłanie (min. 3-8 Mb/s) i niski jitter."),
        ("Streaming 4K", g["Streaming 4K"], "Wystarczy ok. 25-50 Mb/s pobierania."),
        ("Praca zdalna / chmura", "Świetnie" if up >= 20 and down >= 50 else ("Dobrze" if up >= 5 and down >= 20 else "Słabo"),
         "Wysyłanie plików i wideokonferencje wymagają dobrego uploadu."),
        ("Gra 50 GB pobierze się w", _eta(down, 50), "Przy prędkości pobierania z tego testu."),
        ("Opóźnienie pod obciążeniem", g["Opóźnienie pod obciążeniem"], "Czy gra tnie, gdy ktoś w domu coś pobiera."),
    ]


# --------------------------------------------------------------------------- tekst
def text(res: dict, info: dict, context: Optional[dict] = None, app_version: str = "") -> str:
    context = context or {}
    ds, us = stats_of(res.get("down_series") or []), stats_of(res.get("up_series") or [])
    sc = res.get("grade_score")
    if sc is None:
        sc = st.score(res)
    label, _ = st.score_label(sc)
    sv, tm = res.get("server") or {}, res.get("timings") or {}
    L: list[str] = []
    add = L.append
    bar = "=" * 70
    add(bar)
    add("RAPORT Z TESTU INTERNETU  -  Aderis Boost" + (f" {app_version}" if app_version else ""))
    add(bar)
    add("Data testu:      " + time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(res.get("time") or time.time())))
    add(f"Czas trwania:    {_f(res.get('duration'), ' s')}      Przesłano danych: {_f(res.get('data_mb'), ' MB')}")
    add("")
    add(f"OGÓLNA OCENA:  {sc}/100  ({label})")
    add("")
    add("1. WYNIKI GŁÓWNE")
    add(f"   Pobieranie     średnio {_f(res.get('down'), ' Mb/s')}   (szczyt {_f(res.get('down_peak'), ' Mb/s')}, min {_f(ds['min'], ' Mb/s')}, odchylenie {_f(ds['stdev'], ' Mb/s')})")
    add(f"   Wysyłanie      średnio {_f(res.get('up'), ' Mb/s')}   (szczyt {_f(res.get('up_peak'), ' Mb/s')}, min {_f(us['min'], ' Mb/s')}, odchylenie {_f(us['stdev'], ' Mb/s')})")
    add(f"   Ping           mediana {_f(res.get('ping'), ' ms')}   (min {_f(res.get('ping_min'), ' ms')}, max {_f(res.get('ping_max'), ' ms')})")
    add(f"   Jitter         {_f(res.get('jitter'), ' ms')}")
    add(f"   Utrata pakietów {_f(res.get('loss'), ' %')}")
    lp, pg = res.get("loaded_ping"), res.get("ping")
    add(f"   Ping pod obciążeniem {_f(lp, ' ms')}" + (f"  (wzrost o {lp - pg:.0f} ms)" if lp is not None and pg is not None else ""))
    add("")
    add("2. OCENA DLA ZASTOSOWAŃ")
    for name, val, why in uses(res):
        add(f"   {name:<30} {val:<12} {why}")
    add("")
    add("3. SERWER TESTU I DOSTAWCA")
    add(f"   Serwer:   speed.cloudflare.com (HTTPS), centrum danych: {sv.get('colo_city') or '-'} {('(' + str(sv['colo']) + ')') if sv.get('colo') else ''}")
    add(f"   Dostawca łącza (wg Cloudflare): {sv.get('isp') or 'brak danych'}" + (f"  AS{sv['asn']}" if sv.get("asn") else ""))
    add(f"   Lokalizacja: {sv.get('city') or '-'}, {sv.get('country') or '-'}   Protokół: {sv.get('protocol') or '-'}")
    add("")
    add("4. ROZBICIE POŁĄCZENIA")
    add(f"   DNS {_f(tm.get('dns_ms'), ' ms')}   TCP {_f(tm.get('tcp_ms'), ' ms')}   TLS {_f(tm.get('tls_ms'), ' ms')}  ({tm.get('tls_version') or '-'})")
    add(f"   Ping do routera: {_f(info.get('gateway_ms'), ' ms') if info.get('gateway_ms') is not None else 'brak danych'}")
    add(f"   Serwery DNS: {', '.join(info.get('dns') or []) or 'brak danych'}")
    add("")
    add("5. KOMPUTER I ŁĄCZE")
    add(f"   Typ połączenia (wykryty / podany): {info.get('type')} / {context.get('conn') or 'nie podano'}")
    add(f"   Karta sieciowa: {info.get('adapter') or 'brak danych'}   Szybkość karty: {_f(info.get('link_mbps'), ' Mb/s', 0) if info.get('link_mbps') else 'brak danych'}")
    if info.get("type") == "Wi-Fi":
        add(f"   Sygnał Wi-Fi: {info.get('wifi_signal') if info.get('wifi_signal') is not None else 'brak'} %   Standard: {info.get('wifi_band') or '-'}")
    add(f"   System: {info.get('os') or '-'}   Obciążenie CPU / RAM podczas testu: {_f(info.get('cpu'), ' %', 0)} / {_f(info.get('ram'), ' %', 0)}")
    add(f"   Inni korzystali z sieci: {context.get('others') or 'nie podano'}   Restart routera: {context.get('restarted') or 'nie podano'}")
    add("")
    add("6. CO RADZIMY")
    for a in st.advice(res, info, context):
        add(f"   * {a['title']}: {a['text']}")
    add("")
    add("7. SŁOWNIK - CO ZNACZĄ TE LICZBY")
    for k, v in DICT:
        add(f"   {k}: {v}")
    add("")
    add("8. DLA DOSTAWCY INTERNETU (do wklejenia w zgłoszeniu)")
    add(f"   Test z {time.strftime('%d.%m.%Y %H:%M', time.localtime(res.get('time') or time.time()))}: pobieranie {_f(res.get('down'), ' Mb/s', 0)}, wysyłanie {_f(res.get('up'), ' Mb/s', 0)}, "
        f"ping {_f(res.get('ping'), ' ms', 0)}, jitter {_f(res.get('jitter'), ' ms', 0)}, utrata pakietów {_f(res.get('loss'), ' %')}, "
        f"połączenie: {info.get('type')}. Proszę o sprawdzenie linii i porównanie z prędkością z umowy.")
    add("")
    add("Raport nie zawiera nazwy komputera, kont ani adresu IP. Wygenerowany przez Aderis Boost.")
    return "\n".join(L)


# --------------------------------------------------------------------------- SVG
def _line_svg(series: list, color: str, title: str, unit: str = "Mb/s", w: int = 720, h: int = 220) -> str:
    if len(series) < 2:
        return f'<div class="muted">{_h.escape(title)}: brak danych</div>'
    pad_l, pad_b, pad_t, pad_r = 48, 26, 16, 12
    tmax = max(t for t, _ in series) or 1
    vmax = max(v for _, v in series) * 1.15 or 1
    X = lambda t: pad_l + t / tmax * (w - pad_l - pad_r)
    Y = lambda v: h - pad_b - v / vmax * (h - pad_b - pad_t)
    pts = " ".join(f"{X(t):.1f},{Y(v):.1f}" for t, v in series)
    area = f"{X(series[0][0]):.1f},{h - pad_b} " + pts + f" {X(series[-1][0]):.1f},{h - pad_b}"
    grid = "".join(f'<line x1="{pad_l}" x2="{w - pad_r}" y1="{Y(vmax * f):.1f}" y2="{Y(vmax * f):.1f}" class="g"/>'
                   f'<text x="{pad_l - 6}" y="{Y(vmax * f) + 4:.1f}" text-anchor="end" class="ax">{vmax * f:.0f}</text>' for f in (0, .25, .5, .75, 1))
    xs = "".join(f'<text x="{X(tmax * f):.1f}" y="{h - 8}" text-anchor="middle" class="ax">{tmax * f:.0f} s</text>' for f in (0, .5, 1))
    peak = max(series, key=lambda p: p[1])
    return (f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{_h.escape(title)}"><style>.g{{stroke:#8883;stroke-width:1}}.ax{{fill:#889;font:11px sans-serif}}</style>'
            f'{grid}{xs}<polygon points="{area}" fill="{color}" opacity=".18"/><polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2.5" stroke-linejoin="round"/>'
            f'<circle cx="{X(peak[0]):.1f}" cy="{Y(peak[1]):.1f}" r="4" fill="{color}"/>'
            f'<text x="{min(X(peak[0]) + 8, w - 90):.1f}" y="{Y(peak[1]) - 6:.1f}" class="ax" style="fill:{color};font-weight:700">szczyt {peak[1]:.0f} {unit}</text></svg>')


def _ping_svg(samples: list, loaded: list, w: int = 720, h: int = 200) -> str:
    allv = list(samples) + list(loaded)
    if not allv:
        return '<div class="muted">Brak próbek pingu</div>'
    vmax = max(allv) * 1.2 or 1
    n = len(allv)
    bw = (w - 60) / max(n, 1)
    bars = []
    for i, v in enumerate(allv):
        hh = v / vmax * (h - 40)
        col = "#8B5CF6" if i < len(samples) else "#F59E0B"
        bars.append(f'<rect x="{50 + i * bw:.1f}" y="{h - 24 - hh:.1f}" width="{max(2, bw - 3):.1f}" height="{hh:.1f}" rx="2" fill="{col}"/>')
    return (f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="Ping"><style>.ax{{fill:#889;font:11px sans-serif}}</style>{"".join(bars)}'
            f'<text x="50" y="14" class="ax">fiolet = ping w spoczynku ({len(samples)} próbek), pomarańcz = ping pod obciążeniem ({len(loaded)} próbek); najwyższy słupek = {max(allv):.0f} ms</text></svg>')


def _chip(val: str) -> str:
    cls = "good" if val in ("Świetnie", "Brak problemu") else ("mid" if val in ("Dobrze", "Lekki") else ("bad" if val in ("Słabo",) or val.startswith("Duży") else "neutral"))
    return f'<span class="chip {cls}">{_h.escape(val)}</span>'


# --------------------------------------------------------------------------- HTML
def html(res: dict, info: dict, context: Optional[dict] = None, app_version: str = "") -> str:
    context = context or {}
    e = _h.escape
    sc = res.get("grade_score")
    if sc is None:
        sc = st.score(res)
    label, tone = st.score_label(sc)
    sv, tm = res.get("server") or {}, res.get("timings") or {}
    ds, us = stats_of(res.get("down_series") or []), stats_of(res.get("up_series") or [])
    when = time.strftime("%d.%m.%Y %H:%M:%S", time.localtime(res.get("time") or time.time()))
    lp, pg = res.get("loaded_ping"), res.get("ping")
    tiles = [("Pobieranie", _f(res.get("down"), "", 1), "Mb/s", f"szczyt {_f(res.get('down_peak'), '', 0)} • min {_f(ds['min'], '', 0)}"),
             ("Wysyłanie", _f(res.get("up"), "", 1), "Mb/s", f"szczyt {_f(res.get('up_peak'), '', 0)} • min {_f(us['min'], '', 0)}"),
             ("Ping", _f(pg, "", 0), "ms", f"min {_f(res.get('ping_min'), '', 0)} • max {_f(res.get('ping_max'), '', 0)}"),
             ("Jitter", _f(res.get("jitter"), "", 1), "ms", "stabilność pingu"),
             ("Utrata pakietów", _f(res.get("loss"), "", 1), "%", "powinno być 0"),
             ("Ping pod obciążeniem", _f(lp, "", 0), "ms", f"wzrost o {lp - pg:.0f} ms" if lp is not None and pg is not None else "brak")]
    tiles_html = "".join(f'<div class="tile"><div class="tl">{e(a)}</div><div class="tv">{e(b)}<small> {e(c_)}</small></div><div class="ts">{e(d)}</div></div>'
                         for a, b, c_, d in tiles)
    uses_html = "".join(f'<tr><td>{e(n)}</td><td>{_chip(v)}</td><td class="muted">{e(why)}</td></tr>' for n, v, why in uses(res))
    kv = lambda rows: "".join(f"<tr><td class='k'>{e(k)}</td><td>{e(str(v))}</td></tr>" for k, v in rows)
    server_rows = kv([("Serwer", "speed.cloudflare.com (HTTPS)"),
                      ("Centrum danych", f"{sv.get('colo_city') or '-'} {('(' + str(sv['colo']) + ')') if sv.get('colo') else ''}"),
                      ("Dostawca łącza (wg Cloudflare)", (sv.get("isp") or "brak danych") + (f" AS{sv['asn']}" if sv.get("asn") else "")),
                      ("Lokalizacja", f"{sv.get('city') or '-'}, {sv.get('country') or '-'}"), ("Protokół", sv.get("protocol") or "-"),
                      ("Czas trwania / dane", f"{_f(res.get('duration'), ' s')} / {_f(res.get('data_mb'), ' MB')}")])
    conn_rows = kv([("DNS (rozwiązanie nazwy)", _f(tm.get("dns_ms"), " ms")), ("TCP (połączenie)", _f(tm.get("tcp_ms"), " ms")),
                    ("TLS (szyfrowanie)", f"{_f(tm.get('tls_ms'), ' ms')} ({tm.get('tls_version') or '-'})"),
                    ("Ping do routera", _f(info.get("gateway_ms"), " ms") if info.get("gateway_ms") is not None else "brak danych"),
                    ("Serwery DNS", ", ".join(info.get("dns") or []) or "brak danych")])
    pc_rows = kv([("Typ połączenia (wykryty)", info.get("type")), ("Typ połączenia (podany)", context.get("conn") or "nie podano"),
                  ("Karta sieciowa", info.get("adapter") or "brak danych"),
                  ("Szybkość karty", _f(info.get("link_mbps"), " Mb/s", 0) if info.get("link_mbps") else "brak danych"),
                  ("Sygnał Wi-Fi", f"{info.get('wifi_signal')} % ({info.get('wifi_band') or '-'})" if info.get("type") == "Wi-Fi" and info.get("wifi_signal") is not None else "nie dotyczy"),
                  ("System", info.get("os") or "-"), ("CPU / RAM podczas testu", f"{_f(info.get('cpu'), ' %', 0)} / {_f(info.get('ram'), ' %', 0)}"),
                  ("Inni korzystali z sieci", context.get("others") or "nie podano"), ("Restart routera", context.get("restarted") or "nie podano")])
    adv = "".join(f"<li><b>{e(a['title'])}</b> - {e(a['text'])}</li>" for a in st.advice(res, info, context))
    gloss = "".join(f"<tr><td class='k'>{e(k)}</td><td>{e(v)}</td></tr>" for k, v in DICT)
    isp = (f"Test z {time.strftime('%d.%m.%Y %H:%M', time.localtime(res.get('time') or time.time()))}: pobieranie {_f(res.get('down'), ' Mb/s', 0)}, "
           f"wysyłanie {_f(res.get('up'), ' Mb/s', 0)}, ping {_f(pg, ' ms', 0)}, jitter {_f(res.get('jitter'), ' ms', 0)}, utrata pakietów {_f(res.get('loss'), ' %')}, "
           f"połączenie: {info.get('type')}. Proszę o sprawdzenie linii i porównanie z prędkością z umowy.")
    ring = f'<svg viewBox="0 0 120 120" class="ring"><circle cx="60" cy="60" r="52" fill="none" stroke="#8883" stroke-width="10"/><circle cx="60" cy="60" r="52" fill="none" stroke="var({"--ok" if tone == "success" else ("--warn" if tone == "warning" else "--bad")})" stroke-width="10" stroke-linecap="round" stroke-dasharray="{sc / 100 * 326.7:.1f} 400" transform="rotate(-90 60 60)"/><text x="60" y="66" text-anchor="middle" font-size="32" font-weight="800" fill="currentColor">{sc}</text></svg>'
    return f"""<!doctype html><html lang="pl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Raport z testu internetu - {e(when)}</title><style>
:root{{--bg:#0f0b1e;--card:#1a1433;--tx:#ece8ff;--mu:#9b93c4;--ac:#8B5CF6;--ok:#34D399;--warn:#FBBF24;--bad:#F43F5E;--bd:#2c2552}}
@media(prefers-color-scheme:light){{:root{{--bg:#f5f3ff;--card:#fff;--tx:#1e1b4b;--mu:#6b6890;--bd:#ddd6fe}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--tx);font:15px/1.5 "Segoe UI",system-ui,sans-serif}}
.wrap{{max-width:900px;margin:0 auto;padding:28px 18px 60px}}h1{{font-size:26px;margin:0}}h2{{font-size:18px;margin:30px 0 10px;color:var(--ac)}}
.muted{{color:var(--mu)}}.card{{background:var(--card);border:1px solid var(--bd);border-radius:16px;padding:18px 20px;margin-top:12px}}
.hero{{display:flex;gap:22px;align-items:center;flex-wrap:wrap}}.ring{{width:130px;height:130px}}.big{{font-size:30px;font-weight:800}}
.tiles{{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin-top:12px}}.tile{{background:var(--card);border:1px solid var(--bd);border-radius:14px;padding:14px 16px}}
.tl{{font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--mu);font-weight:700}}.tv{{font-size:30px;font-weight:800}}.tv small{{font-size:14px;color:var(--mu)}}.ts{{font-size:12px;color:var(--mu)}}
table{{width:100%;border-collapse:collapse}}td{{padding:7px 6px;border-bottom:1px solid var(--bd);vertical-align:top}}td.k{{color:var(--mu);width:42%}}
.chip{{padding:2px 10px;border-radius:99px;font-weight:700;font-size:13px}}.good{{background:#34D39930;color:var(--ok)}}.mid{{background:#FBBF2430;color:var(--warn)}}.bad{{background:#F43F5E30;color:var(--bad)}}.neutral{{background:#8B5CF630}}
svg{{width:100%;height:auto}}pre{{white-space:pre-wrap;background:#0003;border-radius:10px;padding:12px;font:13px/1.45 Consolas,monospace}}
li{{margin:6px 0}}footer{{margin-top:34px;font-size:12px;color:var(--mu)}}@media print{{body{{background:#fff;color:#000}}.card,.tile{{border-color:#ccc}}}}
</style></head><body><div class="wrap">
<h1>Raport z testu internetu</h1><div class="muted">Aderis Boost {e(app_version)} • {e(when)}</div>
<div class="card hero">{ring}<div><div class="big">{e(label)}</div><div class="muted">Ogólna ocena łącza: {sc} / 100. To uwzględnia ping, stabilność, gubienie pakietów, zachowanie pod obciążeniem i prędkość.</div></div></div>
<div class="tiles">{tiles_html}</div>
<h2>Pobieranie i wysyłanie w czasie</h2><div class="card">{_line_svg(res.get('down_series') or [], '#8B5CF6', 'Pobieranie')}<div class="muted">Pobieranie: średnio {_f(res.get('down'), ' Mb/s')}, min {_f(ds['min'], ' Mb/s', 0)}, max {_f(ds['max'], ' Mb/s', 0)}.</div></div>
<div class="card">{_line_svg(res.get('up_series') or [], '#22D3EE', 'Wysyłanie')}<div class="muted">Wysyłanie: średnio {_f(res.get('up'), ' Mb/s')}, min {_f(us['min'], ' Mb/s', 0)}, max {_f(us['max'], ' Mb/s', 0)}.</div></div>
<h2>Ping</h2><div class="card">{_ping_svg(res.get('ping_samples') or [], res.get('loaded_samples') or [])}</div>
<h2>Do czego to łącze się nadaje</h2><div class="card"><table>{uses_html}</table></div>
<h2>Serwer testu i dostawca</h2><div class="card"><table>{server_rows}</table></div>
<h2>Rozbicie połączenia</h2><div class="card"><table>{conn_rows}</table></div>
<h2>Komputer i łącze</h2><div class="card"><table>{pc_rows}</table></div>
<h2>Co radzimy</h2><div class="card"><ul>{adv}</ul></div>
<h2>Dla dostawcy internetu</h2><div class="card"><div class="muted">Skopiuj do zgłoszenia lub reklamacji:</div><pre>{e(isp)}</pre></div>
<h2>Słownik - co znaczą te liczby</h2><div class="card"><table>{gloss}</table></div>
<footer>Raport nie zawiera nazwy komputera, kont ani adresu IP. Serwer testu: speed.cloudflare.com. Wygenerowany przez Aderis Boost.</footer>
</div></body></html>"""
