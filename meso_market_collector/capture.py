"""Screen capture via PyAutoGUI."""
from __future__ import annotations

from PIL import Image

from .config import Region

try:
    import pyautogui
except Exception as exc:
    raise RuntimeError(
        "pyautogui could not find a display. Run the collector from a "
        "session that has GUI/screen access (e.g. the machine actually "
        "running the game), not a headless shell."
    ) from exc


def capture_region(region: Region) -> Image.Image:
    return pyautogui.screenshot(region=region.box)
