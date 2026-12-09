"""Awatar konta: wybór zdjęcia, przycięcie do kwadratu, zapis lokalny i (gdy strona to obsłuży) wysyłanie do konta.
Strona jest osobnym projektem - dopóki nie obsługuje awatarów, zdjęcie zostaje w aplikacji, a wysyłka jest ponawiana po zalogowaniu."""
from __future__ import annotations

import base64
import io
import logging
from pathlib import Path
from typing import Optional

from . import paths

log = logging.getLogger(__name__)
SIZE = 256
MAX_SOURCE = 12 * 1024 * 1024
MAX_DATA_URL = 700 * 1024
ALLOWED = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}


def avatar_file() -> Path:
    return paths.install_root() / "avatar.png"


def process(src: Path) -> bytes:
    """Wczytuje obraz, przycina do środka w kwadrat, skaluje do 256x256 i zwraca PNG (bez metadanych EXIF)."""
    from PIL import Image
    src = Path(src)
    if src.suffix.lower() not in ALLOWED:
        raise ValueError("Wybierz zdjęcie PNG, JPG, WEBP, GIF lub BMP.")
    if src.stat().st_size > MAX_SOURCE:
        raise ValueError("Zdjęcie jest za duże (maks. 12 MB).")
    with Image.open(src) as im:
        im.load()
        im = im.convert("RGBA")
    side = min(im.size)
    left, top = (im.width - side) // 2, (im.height - side) // 2
    im = im.crop((left, top, left + side, top + side)).resize((SIZE, SIZE), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def save_local(png: bytes) -> Path:
    f = avatar_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_bytes(png)
    tmp.replace(f)
    return f


def remove_local() -> None:
    avatar_file().unlink(missing_ok=True)


def circle(size: int = 72):
    """Okrągły awatar jako PIL.Image (RGBA) albo None."""
    from PIL import Image, ImageDraw
    f = avatar_file()
    if not f.exists():
        return None
    try:
        im = Image.open(f).convert("RGBA").resize((size * 2, size * 2), Image.LANCZOS)
        mask = Image.new("L", im.size, 0)
        ImageDraw.Draw(mask).ellipse((0, 0, im.width - 1, im.height - 1), fill=255)
        im.putalpha(mask)
        return im.resize((size, size), Image.LANCZOS)
    except Exception:
        log.debug("avatar", exc_info=True)
        return None


DEFAULT_COLORS = ("#F4A62A", "#5865F2", "#3BA55D", "#ED4245", "#EB459E", "#1ABC9C", "#9B59B6", "#E67E22")


def default_image(nick: str, size: int = 72, online: Optional[bool] = None):
    """Domyślny awatar, gdy użytkownik nie ustawił własnego (jak w komunikatorach): logo Aderis na kolorowym tle.
    Kolor zależy od nicku, więc ten sam użytkownik zawsze ma ten sam awatar."""
    from PIL import Image, ImageDraw
    big = size * 4
    col = DEFAULT_COLORS[sum(ord(ch) for ch in (nick or "?")) % len(DEFAULT_COLORS)]
    im = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((0, 0, big - 1, big - 1), fill=col)
    try:
        logo = Image.open(paths.resource_dir() / "assets" / "logo_mark.png").convert("RGBA")
        white = Image.new("RGBA", logo.size, (255, 255, 255, 255))
        bright = logo.convert("RGB").point(lambda v: v).split()           # logo ma ciemne tło: maska = jasność koloru
        from PIL import ImageChops
        mask = ImageChops.lighter(ImageChops.lighter(bright[0], bright[1]), bright[2]).point(lambda v: max(0, min(255, (v - 40) * 4)))
        white.putalpha(mask)                                       # biała sylwetka logo - jak ikona na kolorowym tle
        lw = int(big * 0.58)
        white = white.resize((lw, int(lw * logo.height / logo.width)), Image.LANCZOS)
        im.alpha_composite(white, ((big - white.width) // 2, (big - white.height) // 2))
    except Exception:
        log.debug("logo do awatara", exc_info=True)
    if online is not None:                                         # znacznik statusu w rogu
        r = big // 6
        cx = cy = big - r - big // 14
        d = ImageDraw.Draw(im)
        d.ellipse((cx - r - big // 28, cy - r - big // 28, cx + r + big // 28, cy + r + big // 28), fill=(24, 26, 31, 255))
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(52, 209, 122, 255) if online else (128, 132, 142, 255))
    return im.resize((size, size), Image.LANCZOS)


def to_data_url(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def from_data_url(text: str) -> Optional[bytes]:
    """Dekoduje awatar odesłany przez serwer (data URL), z limitem rozmiaru i sprawdzeniem, że to naprawdę obraz."""
    if not isinstance(text, str) or not text.startswith("data:image/") or len(text) > MAX_DATA_URL:
        return None
    try:
        raw = base64.b64decode(text.split(",", 1)[1], validate=True)
        from PIL import Image
        with Image.open(io.BytesIO(raw)) as im:
            im.verify()
        return raw
    except Exception:
        return None


def initials(nick: str) -> str:
    return (nick or "?").strip()[:1].upper() or "?"
