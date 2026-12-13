"""Bezpieczne podkręcanie - tylko tym, co daje sam Windows i oficjalna biblioteka NVIDIA (NVML), bez własnych sterowników:
  * karta NVIDIA: limit mocy oraz przesunięcie taktowania rdzenia / pamięci (z twardymi ograniczeniami);
  * procesor: plan zasilania (stan minimalny/maksymalny, tryb boost, parkowanie rdzeni);
  * pamięć RAM: tylko diagnoza, czy działa profil EXPO/XMP (włącza się w BIOS-ie).
Wszystko jest odwracalne jednym przyciskiem, a ustawienia karty znikają same po restarcie komputera."""
from __future__ import annotations

import ctypes
import logging
import re
from typing import Optional

from . import hw, winsys

log = logging.getLogger(__name__)

CORE_OFFSET_RANGE = (-150, 200)       # MHz - ostrożnie, wystarcza na kilka % wydajności
MEM_OFFSET_RANGE = (-300, 800)        # MHz (wartość „efektywna” NVML)
POWER_MIN_PCT = 60                    # nigdy niżej niż 60% domyślnego limitu


def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


# --------------------------------------------------------------------------- GPU (NVML)
def gpu_state(idx: int = 0) -> Optional[dict]:
    n = hw.nvml()
    if not n.available or idx >= len(n.handles):
        return None
    h, lib = n.handles[idx], n.lib
    out = {"name": "", "power_w": None, "limit_w": None, "default_w": None, "min_w": None, "max_w": None,
           "core_off": None, "mem_off": None, "temp_c": None, "can_power": False, "can_offset": False}
    s = n.sample(idx)
    if s:
        out["name"], out["power_w"], out["temp_c"] = s.name, s.power_w, s.temp
    def mw(fn):
        try:
            v = ctypes.c_uint()
            return v.value / 1000 if getattr(lib, fn)(h, ctypes.byref(v)) == 0 else None
        except Exception:
            return None
    out["limit_w"] = mw("nvmlDeviceGetPowerManagementLimit")
    out["default_w"] = mw("nvmlDeviceGetPowerManagementDefaultLimit")
    try:
        lo, hi = ctypes.c_uint(), ctypes.c_uint()
        if lib.nvmlDeviceGetPowerManagementLimitConstraints(h, ctypes.byref(lo), ctypes.byref(hi)) == 0:
            out["min_w"], out["max_w"] = lo.value / 1000, hi.value / 1000
    except Exception:
        pass
    out["can_power"] = out["limit_w"] is not None and out["min_w"] is not None
    for key, fn in (("core_off", "nvmlDeviceGetGpcClkVfOffset"), ("mem_off", "nvmlDeviceGetMemClkVfOffset")):
        try:
            v = ctypes.c_int()
            if getattr(lib, fn)(h, ctypes.byref(v)) == 0:
                out[key] = v.value
        except Exception:
            pass
    out["can_offset"] = out["core_off"] is not None
    return out


def _rc_msg(rc: int) -> str:
    return {4: "Sterownik odmówił (uruchom aplikację jako administrator).", 3: "Ta karta nie obsługuje tej funkcji.",
            2: "Niedozwolona wartość."}.get(rc, f"Sterownik odrzucił zmianę (kod {rc}).")


def set_power_limit(watts: float, idx: int = 0) -> tuple[bool, str]:
    st = gpu_state(idx)
    if not st or not st["can_power"]:
        return False, "Ta karta nie pozwala zmieniać limitu mocy."
    default = st["default_w"] or st["limit_w"]
    watts = clamp(watts, max(st["min_w"], default * POWER_MIN_PCT / 100), st["max_w"])
    n = hw.nvml()
    rc = n.lib.nvmlDeviceSetPowerManagementLimit(n.handles[idx], int(watts * 1000))
    return rc == 0, (f"Limit mocy: {watts:.0f} W" if rc == 0 else _rc_msg(rc))


def set_offsets(core: int, mem: int, idx: int = 0) -> tuple[bool, str]:
    st = gpu_state(idx)
    if not st or not st["can_offset"]:
        return False, "Ten sterownik/karta nie udostępnia przesunięcia taktowania (tylko limit mocy)."
    core = int(clamp(core, *CORE_OFFSET_RANGE))
    mem = int(clamp(mem, *MEM_OFFSET_RANGE))
    n = hw.nvml()
    h = n.handles[idx]
    rc = n.lib.nvmlDeviceSetGpcClkVfOffset(h, core)
    if rc != 0:
        return False, _rc_msg(rc)
    rc = n.lib.nvmlDeviceSetMemClkVfOffset(h, mem)
    if rc != 0:
        n.lib.nvmlDeviceSetGpcClkVfOffset(h, 0)             # nie zostawiamy połowicznej zmiany
        return False, _rc_msg(rc)
    return True, f"Taktowanie: rdzeń {core:+d} MHz, pamięć {mem:+d} MHz"


def reset_gpu(idx: int = 0) -> tuple[bool, str]:
    st = gpu_state(idx)
    if not st:
        return False, "Brak karty NVIDIA."
    n = hw.nvml()
    h = n.handles[idx]
    msgs = []
    if st["default_w"]:
        n.lib.nvmlDeviceSetPowerManagementLimit(h, int(st["default_w"] * 1000))
        msgs.append("limit mocy")
    if st["can_offset"]:
        n.lib.nvmlDeviceSetGpcClkVfOffset(h, 0)
        n.lib.nvmlDeviceSetMemClkVfOffset(h, 0)
        msgs.append("taktowanie")
    return True, "Przywrócono: " + ", ".join(msgs) if msgs else "Nic do przywrócenia."


# --------------------------------------------------------------------------- procesor (plan zasilania)
SUB = "SUB_PROCESSOR"
CPU_KEYS = {"min": "PROCTHROTTLEMIN", "max": "PROCTHROTTLEMAX", "boost": "PERFBOOSTMODE", "park": "CPMINCORES"}
CPU_GUIDS = {"boost": "be337238-0d82-4146-a960-4f3749d470c7", "park": "0cc5b647-c1df-4637-891a-dec35c318583"}
BOOST_NAMES = {0: "wyłączony", 1: "włączony", 2: "agresywny", 3: "wydajny włączony", 4: "wydajny agresywny", 5: "aggressive at guaranteed", 6: "efficient aggressive at guaranteed"}
BOOST_MODES = {"Wyłączony": 0, "Włączony": 1, "Agresywny": 2, "Wydajny agresywny": 4}


def parse_power_index(text: str) -> Optional[int]:
    """Niezależne od języka Windows: na końcu wyniku powercfg /query są dwie wartości - bieżąca z sieci (AC) i z baterii (DC)."""
    vals = re.findall(r"0x([0-9a-fA-F]{8})\b", text)
    return int(vals[-2], 16) if len(vals) >= 2 else None


def cpu_read() -> dict:
    out = {}
    for k, alias in CPU_KEYS.items():
        val = None
        for name in (alias, CPU_GUIDS.get(k)):
            if not name:
                continue
            rc, txt = winsys._run(["powercfg", "/query", "SCHEME_CURRENT", SUB if name == alias else "54533251-82be-4824-96c1-47b60b740d00", name])
            if rc == 0:
                val = parse_power_index(txt)
                if val is not None:
                    break
        out[k] = val
    return out


def cpu_apply(values: dict, backup: dict) -> tuple[bool, str]:
    """values: {'min':100,'max':100,'boost':2,'park':100}. W backup zapisuje poprzednie wartości (do przywrócenia)."""
    if not backup:
        backup.update({k: v for k, v in cpu_read().items() if v is not None})
    for k, v in values.items():
        if k not in CPU_KEYS:
            continue
        v = int(clamp(v, 0, 100)) if k != "boost" else int(v)
        rc, out = winsys._run(["powercfg", "/setacvalueindex", "SCHEME_CURRENT", SUB, CPU_KEYS[k], str(v)])
        if rc != 0:
            return False, out.strip()[:160] or "powercfg odmówił zmiany."
    rc, out = winsys._run(["powercfg", "/setactive", "SCHEME_CURRENT"])
    return rc == 0, "Ustawienia procesora zastosowane." if rc == 0 else out.strip()[:160]


def cpu_revert(backup: dict) -> tuple[bool, str]:
    if not backup:
        return False, "Brak zapisanych poprzednich ustawień."
    ok, msg = cpu_apply(dict(backup), {"_": 1})
    if ok:
        backup.clear()
        return True, "Przywrócono poprzednie ustawienia procesora."
    return ok, msg


# --------------------------------------------------------------------------- RAM
def ram_verdict(mods: list) -> dict:
    """Czy pamięć pracuje z deklarowaną prędkością? (profil EXPO/XMP)."""
    mods = [m for m in mods if m.get("now")]
    if not mods:
        return {"state": "unknown", "text": "Nie udało się odczytać prędkości pamięci."}
    slow = [m for m in mods if m.get("rated") and m["now"] + 50 < m["rated"]]
    if slow:
        m = slow[0]
        return {"state": "off", "now": m["now"], "rated": m["rated"],
                "text": f"Pamięć pracuje z {m['now']} MT/s, a kości są na {m['rated']} MT/s. Profil EXPO/XMP jest wyłączony - włącz go w BIOS-ie, "
                        "to najbezpieczniejsze „podkręcenie” RAM-u."}
    return {"state": "ok", "text": f"Pamięć pracuje z pełną deklarowaną prędkością ({mods[0]['now']} MT/s)."}


# --------------------------------------------------------------------------- AUTO
# Bezpieczny, zachowawczy profil. Wszystko po stronie karty znika po restarcie, a CPU to zwykły plan zasilania.
AUTO_CORE, AUTO_MEM = 60, 200


def auto_plan(st: Optional[dict]) -> dict:
    """Co zrobi tryb automatyczny (do pokazania użytkownikowi przed i po)."""
    plan = {"cpu": {"boost": 2, "min": 100, "max": 100, "park": 100}, "gpu": None}
    if st and st.get("can_power"):
        gp = {"power": None, "core": None, "mem": None}
        target = min(st["max_w"], (st["default_w"] or st["limit_w"]) * 1.10)
        gp["power"] = round(clamp(target, st["min_w"], st["max_w"]))
        if st.get("can_offset"):
            gp["core"], gp["mem"] = AUTO_CORE, AUTO_MEM
        plan["gpu"] = gp
    return plan


def auto_apply(backup: dict, log=None, max_temp: float = 82.0) -> tuple[bool, str]:
    """Jedno kliknięcie: plan procesora na wydajność + łagodne ustawienia karty NVIDIA, z odczytem temperatury i cofnięciem w razie problemu."""
    say = log or (lambda _m: None)
    parts: list[str] = []
    ok_all = True
    say("Sprawdzam kartę graficzną…")
    st = gpu_state()
    if st is not None and (st.get("temp_c") or 0) > max_temp - 7:
        return False, f"Karta jest już gorąca ({st['temp_c']:.0f}°C) - poczekaj aż ostygnie i spróbuj ponownie."
    plan = auto_plan(st)
    say("Ustawiam procesor na pełną wydajność…")
    ok, msg = cpu_apply(plan["cpu"], backup)
    ok_all &= ok
    parts.append(msg)
    g = plan["gpu"]
    if g:
        say("Ustawiam limit mocy karty…")
        ok, msg = set_power_limit(g["power"])
        ok_all &= ok
        parts.append(msg)
        if g["core"] is None:
            parts.append("Twój sterownik nie pozwala zmieniać taktowania karty - zwiększyłem tylko limit mocy.")
        if g["core"] is not None:
            say("Ustawiam delikatne podkręcenie karty…")
            ok, msg = set_offsets(g["core"], g["mem"])
            ok_all &= ok
            parts.append(msg)
        st2 = gpu_state()
        if st2 and (st2.get("temp_c") or 0) > max_temp:
            reset_gpu()
            return False, "Karta zrobiła się zbyt gorąca - cofnąłem ustawienia karty do domyślnych."
    else:
        parts.append("Karty NVIDIA do podkręcenia nie wykryto - ustawiłem tylko procesor.")
    return ok_all, " ".join(parts)


def auto_undo(backup: dict) -> tuple[bool, str]:
    a = reset_gpu() if gpu_state() is not None else (True, "")
    b = cpu_revert(backup) if backup else (True, "")
    return a[0] and b[0], " ".join(x for x in (a[1], b[1]) if x) or "Nic do cofnięcia."
