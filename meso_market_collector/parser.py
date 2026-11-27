"""Reads prices from captured screen regions with OCR."""

import shutil
from pathlib import Path
from statistics import median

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

# The average has come at most ~2% outside the buy and sell prices; a misread
# middle digit (406 read as 466) puts it 10% or more outside.
_MAX_AVERAGE_OUTSIDE = 0.05


def find_implausible_prices(row: dict[str, int | None]) -> list[str]:
    """Columns whose value is almost certainly an OCR misread, e.g. 427 read as 42."""
    # An average of 0 is the game saying it has none, not a misread.
    present = {
        column: value
        for column, value in row.items()
        if isinstance(value, int) and not (column == "average" and value == 0)
    }
    if not present:
        return []
    # A dropped or extra digit puts a price under half or over double the row's median.
    overall = median(present.values())
    misread = [column for column, value in present.items() if not overall / 2 <= value <= overall * 2]

    # A wrong digit that keeps the length (427 read as 472) is caught against
    # its own side's tiers, leaving out what's already flagged so it can't
    # skew the side's median.
    for side in (_BUY_TIERS, _SELL_TIERS):
        tiers = {column: present[column] for column in side if column in present and column not in misread}
        if len(tiers) < 2:
            continue
        side_median = median(tiers.values())
        misread += [
            column
            for column, value in tiers.items()
            if abs(value - side_median) > side_median * _MAX_TIER_DEVIATION
        ]

    # The average sits between the sides, so it's only judged with a good
    # price on each: one side alone can be 16% away from a correct average.
    buy, sell = ([present[c] for c in side if c in present and c not in misread] for side in (_BUY_TIERS, _SELL_TIERS))
    prices = buy + sell
    average = present.get("average")
    if buy and sell and average is not None and "average" not in misread:
        low, high = min(prices) * (1 - _MAX_AVERAGE_OUTSIDE), max(prices) * (1 + _MAX_AVERAGE_OUTSIDE)
        if not low <= average <= high:
            misread.append("average")
    return misread


def parse_price(image: Image.Image) -> int | None:
    if pytesseract is None:
        return None
    text = pytesseract.image_to_string(_prepare_image(image), config=_TESSERACT_CONFIG)
    return _parse_price_text(text)
