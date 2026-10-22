"""capture_region with pyautogui faked."""
from types import SimpleNamespace

import pytest

from meso_market_collector.config import Region

try:
    from meso_market_collector import capture
except RuntimeError:  # pyautogui can't import without a display
    pytest.skip("capture needs a display to import", allow_module_level=True)


def test_capture_region_grabs_the_regions_box(monkeypatch):
    grabbed = []
    monkeypatch.setattr(
        capture, "pyautogui", SimpleNamespace(screenshot=lambda region: grabbed.append(region) or "crop")
    )

    assert capture.capture_region(Region("meso_1", left=10, top=100, width=150, height=30)) == "crop"
    assert grabbed == [(10, 100, 150, 30)]
