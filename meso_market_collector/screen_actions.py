"""Real screen/process I/O for routine.run_routine.

Needs a real display and game; tests swap in fakes (see
tests/test_screen_actions.py).
"""

import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from .api_client import TrackerUnavailable
from .api_client import post_price_row as post_price_row_api
from .capture import capture_region
from .config import get_patch_dir, get_template_path, load_regions
from .parser import find_implausible_prices, parse_price
from .storage import (
    FAILURE_SNAPSHOT_PREFIX,
    append_price_row,
    clear_old_snapshots,
    files_changed_within,
    load_unposted_rows,
    mark_snapshots_suspect,
    save_snapshot,
    save_unposted_rows,
)

try:
    import pyautogui
    import pygetwindow as gw
except Exception as exc:  # pragma: no cover - environment dependent
    raise RuntimeError(
        "pyautogui could not find a display. Run this from a session that "
        "has GUI/screen access (e.g. the machine actually running the "
        "game), not a headless shell."
    ) from exc


# How recently a patch file must have changed for an update to count as in progress.
UPDATE_ACTIVITY_SECONDS = 120


class ScreenActions:
    def __init__(
        self,
        poll_interval: float = 0.5,
        timeout: float = 180.0,
        stable_seconds: float = 1.0,
        confidence: float = 0.8,
        templates_dir: Path | None = None,
        hold_seconds: float = 0.05,
        notes: str = "",
    ):
        self.poll_interval = poll_interval
        self.timeout = timeout
        self.stable_seconds = stable_seconds
        self.confidence = confidence
        self.templates_dir = templates_dir
        self.hold_seconds = hold_seconds
        self.notes = notes  # e.g. "manual"
        self._readings: dict[str, int | None] = {}
        self._crops: list[Path] = []
        self._last_saved_row: dict = {}
        self._focus_target = None  # set by focus_window

    def _poll_until(self, check, seconds: float):
        """check()'s first truthy result within `seconds`, or None."""
        deadline = time.monotonic() + seconds
        while True:
            result = check()
            if result:
                return result
            if time.monotonic() >= deadline:
                return None
            time.sleep(self.poll_interval)

    def record_failure(self, label: str) -> None:
        path = save_snapshot(f"{FAILURE_SNAPSHOT_PREFIX}{label}", pyautogui.screenshot())
        print(f"Saved a screenshot of the failure to {path}", flush=True)

    # --- Processes ---

    def run_task(self, task_name: str) -> None:
        # Elevated, via a Scheduled Task: launching without a UAC prompt, and
        # closing the elevated game, both need it.
        subprocess.run(["schtasks", "/run", "/tn", task_name], check=True)

    def wait_for_process_exit(self, processes: list[str]) -> None:
        # schtasks /run returns when a task starts, not when it finishes.
        if self._poll_until(lambda: not any(self._is_running(p) for p in processes), self.timeout):
            return
        running = [p for p in processes if self._is_running(p)]
        raise TimeoutError(f"Timed out waiting for {running} to exit")

    def is_updating(self) -> bool:
        # The launcher writes patch files continuously while it downloads an update;
        # closing it then throws the unfinished download away.
        return files_changed_within(get_patch_dir(), UPDATE_ACTIVITY_SECONDS)

    def is_disconnected(self) -> bool:
        """Whether the game's "disconnected from the login server" box is on screen."""
        return self._locate("disconnected_dialog.png") is not None

    def record_leftovers(self, processes: list[str]) -> None:
        running = [p for p in processes if self._is_running(p)]
        if not running:
            return
        path = save_snapshot(f"{FAILURE_SNAPSHOT_PREFIX}leftover", pyautogui.screenshot())
        print(f"Still running from before this run: {', '.join(running)} - screenshot {path.name}", flush=True)

    def _is_running(self, process: str) -> bool:
        out = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH", "/FI", f"IMAGENAME eq {process}"],
            capture_output=True, text=True, check=True,
        ).stdout
        # No match prints an "INFO: ..." line instead of a CSV row.
        return f'"{process.lower()}"' in out.lower()

    # --- Window focus ---

    def focus_window(self, window_title: str) -> bool:
        # Clicks and screenshots only reach the window in front.
        windows = self._poll_until(lambda: gw.getWindowsWithTitle(window_title), self.timeout)
        if not windows:
            raise TimeoutError(f"Timed out waiting for a window with title containing {window_title!r}")
        window = windows[0]
        self._focus_target = window  # for _ensure_focus
        return self._activate(window)

    def _activate(self, window) -> bool:
        if window.isMinimized:
            window.restore()
        for attempt in range(3):
            if attempt:
                # A held Alt gets past Windows' foreground lock.
                self._hotkey(["alt"])
            try:
                window.activate()
            except gw.PyGetWindowException as exc:
                # pygetwindow raises even on success (error code 0).
                if "Error code from Windows: 0" not in str(exc):
                    raise
            time.sleep(0.3)
            if gw.getActiveWindow() == window:
                return True
        active = gw.getActiveWindow()
        print(
            f"WARNING: couldn't focus {window.title!r} - "
            f"{active.title if active else 'nothing'!r} has focus instead",
            flush=True,
        )
        return False

    def _hotkey(self, keys: list[str]) -> None:
        for key in keys:
            pyautogui.keyDown(key, _pause=False)
        time.sleep(self.hold_seconds)
        for key in reversed(keys):
            pyautogui.keyUp(key, _pause=False)
        time.sleep(pyautogui.PAUSE)

    def _ensure_focus(self) -> None:
        """Refocus the game window if something else took focus, and refuse
        to click if that fails rather than click into another window.
        Compared by window handle, since other windows can share the title."""
        if self._focus_target is None or gw.getActiveWindow() == self._focus_target:
            return
        if not self._activate(self._focus_target):
            raise RuntimeError(
                f"Couldn't bring {self._focus_target.title!r} back into focus before clicking"
            )

    # --- Finding and clicking things on screen ---

    def _locate(self, template: str, confidence: float | None = None):
        path = self.templates_dir / template if self.templates_dir else get_template_path(template)
        try:
            # In grayscale the Sell and Buy tab buttons match each other.
            return pyautogui.locateOnScreen(
                str(path),
                confidence=confidence if confidence is not None else self.confidence,
                grayscale=False,
            )
        except pyautogui.ImageNotFoundException:
            return None

    def wait_for_image(
        self, template: str, message: str | None = None, confidence: float | None = None
    ):
        if message:
            print(f"\n{message}\n(waiting for {template!r} to appear on screen...)", flush=True)
        box = self._poll_for(template, self.timeout, confidence)
        if box:
            return box
        raise TimeoutError(f"Timed out waiting for {template!r} to appear")

    def _poll_for(self, template: str, seconds: float, confidence: float | None = None):
        return self._poll_until(lambda: self._locate(template, confidence), seconds)

    def wait_for_stable_image(self, template: str):
        """Wait until the template has been found continuously for `stable_seconds`, so it's safe to click."""
        deadline = time.monotonic() + self.timeout
        stable_since = None
        while time.monotonic() < deadline:
            box = self._locate(template)
            now = time.monotonic()
            if box:
                if stable_since is None:
                    stable_since = now
                elif now - stable_since >= self.stable_seconds:
                    return box
            else:
                stable_since = None
            time.sleep(self.poll_interval)
        raise TimeoutError(f"Timed out waiting for {template!r} to stabilize")

    def click_image(self, template: str, confidence: float | None = None) -> None:
        self._click_box(self.wait_for_image(template, confidence=confidence))

    def click_image_if_present(
        self, template: str, seconds: float = 10.0, confidence: float | None = None
    ) -> None:
        """Click `template` if it shows up within `seconds`; otherwise carry
        on. For a click that's only sometimes needed, e.g. the Sell tab
        when the market opened on the Buy tab."""
        box = self._poll_for(template, seconds, confidence)
        if box:
            self._click_box(box)

    def _click_box(self, box) -> None:
        # Held, not pyautogui.click(): games miss an instant down/up.
        self._ensure_focus()
        pyautogui.moveTo(pyautogui.center(box))
        pyautogui.mouseDown(_pause=False)
        time.sleep(self.hold_seconds)
        pyautogui.mouseUp()

    def click_until_image(
        self,
        template: str,
        until: str,
        message: str | None = None,
        confidence: float | None = None,
        attempts: int = 3,
        retry_seconds: float = 20.0,
    ) -> None:
        """Click `template`, then wait for `until`, re-clicking every
        `retry_seconds` (up to `attempts` clicks) while `template` is still
        showing. After the last click, waits normally, printing `message`
        so the step can be finished by hand."""
        box = self.wait_for_image(template, confidence=confidence)
        self._record_click(template, 1)
        self._click_box(box)
        clicks = 1

        for _ in range(attempts - 1):
            if self._poll_for(until, retry_seconds):
                print(f"{until!r} appeared after click {clicks}", flush=True)
                return
            box = self._locate(template, confidence)
            if box:
                print(
                    f"{until!r} not showing after {retry_seconds:.0f}s - clicking {template!r} again",
                    flush=True,
                )
                clicks += 1
                self._record_click(template, clicks)
                self._click_box(box)

        self.wait_for_image(until, message)
        print(f"{until!r} appeared after click {clicks}", flush=True)

    def _record_click(self, template: str, n: int) -> None:
        # Diagnostic: the screen just before each click.
        path = save_snapshot(f"click{n}_{Path(template).stem}", pyautogui.screenshot())
        active = gw.getActiveWindow()
        print(
            f"[{time.strftime('%H:%M:%S')}] click {n} on {template!r}: "
            f"cursor at {tuple(pyautogui.position())}, "
            f"focused {active.title if active else None!r}, screenshot {path.name}",
            flush=True,
        )

    # --- Prices ---

    def record_prices(self, regions: dict[str, str]) -> None:
        # Readings accumulate until save_price_row: one row spans both tabs.
        regions_by_name = {r.name: r for r in load_regions()}
        for name, label in regions.items():
            region = regions_by_name[name]
            image = capture_region(region)
            price = parse_price(image)
            # Saved every time, named with the OCR result: a misread digit
            # still parses, so the crop is the only way to check it.
            self._crops.append(save_snapshot(f"{label}_{price if price is not None else 'unreadable'}", image))
            self._readings[label] = price

    def save_price_row(self) -> None:
        # A suspect price is flagged, not blanked: a blank would block the post.
        suspect = find_implausible_prices(self._readings)
        notes = self.notes
        if self._readings.get("average") == 0:
            notes = "; ".join(filter(None, [notes, "Average showed 0"]))
        if suspect:
            misread = "Possible OCR misread: " + ", ".join(f"{c}={self._readings[c]}" for c in suspect)
            print(f"WARNING: {misread} - doesn't fit the rest of the row; noted on the row", flush=True)
            notes = "; ".join(filter(None, [notes, misread]))

        row = {"datetime": datetime.now(timezone.utc), **self._readings, "notes": notes}
        append_price_row(row)
        self._last_saved_row = row

        if suspect:
            try:
                mark_snapshots_suspect(self._crops)
            except OSError as exc:
                print(f"WARNING: couldn't keep this row's crops for checking: {exc!r}", flush=True)
        self._readings = {}
        self._crops = []

    def post_price_row(self) -> None:
        """Post this run's row, after first posting any queued rows from earlier runs that failed to post."""
        rows = [*load_unposted_rows(), self._last_saved_row]
        for i, row in enumerate(rows):
            try:
                post_price_row_api(row)
            except TrackerUnavailable as exc:
                save_unposted_rows(rows[i:])
                print(f"WARNING: {exc} - {len(rows) - i} row(s) queued for the next run", flush=True)
                return
            except Exception:
                save_unposted_rows(rows[i + 1:])  # drops the rejected row; it's still in the CSV
                raise
        save_unposted_rows([])

    def clear_old_snapshots(self, max_age_days: float, failure_max_age_days: float | None = None) -> None:
        clear_old_snapshots(max_age_days, failure_max_age_days=failure_max_age_days)

    # --- Pauses ---

    def wait(self, seconds: float) -> None:
        # For something that's visible before it's usable.
        time.sleep(seconds)
