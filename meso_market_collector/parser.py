"""Reads prices from captured screen regions with OCR."""
from __future__ import annotations

import shutil
from pathlib import Path

from PIL import Image, ImageOps, ImageStat

try:
    import pytesseract
except ImportError:
    pytesseract = None
else:
    if shutil.which("tesseract") is None:
        # Often not on PATH right after installing.
        _default_windows_path = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
        if _default_windows_path.exists():
            pytesseract.pytesseract.tesseract_cmd = str(_default_windows_path)

# Digits and separators only, so Tesseract can't read a 0 as the letter O.
_TESSERACT_CONFIG = "--psm 7 -c tessedit_char_whitelist=0123456789,."

# Small grey-on-grey digits are misread at their native size.
_UPSCALE = 3

# Digits touching the crop's edge get dropped (427 read as 42).
_PADDING = 6


def _prepare_image(image: Image.Image) -> Image.Image:
    gray = ImageOps.grayscale(image)
    background = ImageStat.Stat(gray).median[0]
    padded = ImageOps.expand(gray, border=_PADDING, fill=background)
    return padded.resize((padded.width * _UPSCALE, padded.height * _UPSCALE), Image.LANCZOS)


def _parse_price_text(text: str) -> int | None:
    """None unless the text is cleanly a number: a wrong price is worse than a missing one."""
    text = text.strip()
    if not text:
        return None
    text = text.replace(",", "")
    text = text.rstrip(".")  # OCR noise, not a decimal point
    if not text.isdigit():
        return None
    return int(text)


_BUY_TIERS = ("buy100M", "buy1B", "buy10B")
_SELL_TIERS = ("sell100M", "sell1B", "sell10B")

# Compared within a side only: Buy and Sell can genuinely differ by 16%.
_MAX_TIER_DEVIATION = 0.10


def find_implausible_prices(row: dict[str, int | None]) -> list[str]:
    """Columns whose value is almost certainly an OCR misread, e.g. 427 read as 42."""
    def median(values):
        values = sorted(values)
        mid = len(values) // 2
        return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2

    present = {column: value for column, value in row.items() if isinstance(value, int)}
    if not present:
        return []
    overall = median(present.values())
    bad = [c for c, v in present.items() if not overall / 2 <= v <= overall * 2]

    for side in (_BUY_TIERS, _SELL_TIERS):
        tiers = {c: present[c] for c in side if c in present and c not in bad}
        if len(tiers) < 2:
            continue
        side_median = median(tiers.values())
        bad += [c for c, v in tiers.items() if abs(v - side_median) > side_median * _MAX_TIER_DEVIATION]
    return bad


def parse_price(image: Image.Image) -> int | None:
    if pytesseract is None:
        return None
    text = pytesseract.image_to_string(_prepare_image(image), config=_TESSERACT_CONFIG)
    return _parse_price_text(text)
