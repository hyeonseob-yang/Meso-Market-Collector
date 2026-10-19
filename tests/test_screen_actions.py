"""ScreenActions with pyautogui, pygetwindow and time faked."""
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, call, create_autospec

import pytest

from meso_market_collector import config, storage
from meso_market_collector.api_client import TrackerUnavailable

try:
    from meso_market_collector import screen_actions
except RuntimeError:  # pyautogui can't import without a display
    pytest.skip("screen_actions needs a display to import", allow_module_level=True)


class FakeClock:
    """Stands in for the time module: sleep() just advances monotonic()."""

    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakeWindow:
    def __init__(self):
        self.isMinimized = False
        self.activated = 0

    def activate(self):
        self.activated += 1


@pytest.fixture
def clock(monkeypatch):
    fake = FakeClock()
    monkeypatch.setattr(screen_actions, "time", fake)
    return fake


@pytest.fixture
def screenshots(monkeypatch, tmp_path):
    """Each snapshot saved, as (name, image)."""
    saved = []

    def save_snapshot(item, image):
        saved.append((item, image))
        return tmp_path / f"{item}.png"

    monkeypatch.setattr(
        screen_actions, "save_snapshot", create_autospec(screen_actions.save_snapshot, side_effect=save_snapshot)
    )
    monkeypatch.setattr(screen_actions, "pyautogui", SimpleNamespace(screenshot=lambda: "the screen"))
    return saved


def _fake_gw(monkeypatch, active=None):
    gw = MagicMock(PyGetWindowException=Exception)
    gw.getActiveWindow.return_value = active
    monkeypatch.setattr(screen_actions, "gw", gw)
    return gw


def test_focus_window_waits_for_window_to_appear(monkeypatch, clock):
    window = FakeWindow()
    gw = _fake_gw(monkeypatch, active=window)
    # Not there for the first two polls (game still loading), then appears.
    gw.getWindowsWithTitle.side_effect = [[], [], [window]]

    screen_actions.ScreenActions(poll_interval=0.5, timeout=10).focus_window("MapleStory")

    assert window.activated == 1
    assert clock.now >= 1.0  # waited through the two empty polls


def test_focus_window_times_out_if_window_never_appears(monkeypatch, clock, screenshots):
    _fake_gw(monkeypatch).getWindowsWithTitle.return_value = []

    with pytest.raises(TimeoutError, match="MapleStory"):
        screen_actions.ScreenActions(poll_interval=0.5, timeout=3).focus_window("MapleStory")

    assert clock.now >= 3
    assert screenshots == []  # run_routine takes the failure screenshot


def test_record_failure_saves_a_failure_screenshot(screenshots):
    screen_actions.ScreenActions().record_failure("wait_for_image_login_button")

    assert screenshots == [("timeout_wait_for_image_login_button", "the screen")]


def _running(monkeypatch, *names):
    monkeypatch.setattr(screen_actions.ScreenActions, "_is_running", lambda self, name: name in names)


def test_record_leftovers_screenshots_what_a_previous_run_left_open(monkeypatch, screenshots, capsys):
    _running(monkeypatch, "nexon_client.exe")

    screen_actions.ScreenActions().record_leftovers(["MapleStory.exe", "nexon_client.exe"])

    assert screenshots == [("timeout_leftover", "the screen")]
    out = capsys.readouterr().out
    assert "nexon_client.exe" in out
    assert "MapleStory.exe" not in out


def test_record_leftovers_names_every_process_still_running(monkeypatch, screenshots, capsys):
    _running(monkeypatch, "MapleStory.exe", "nexon_client.exe")

    screen_actions.ScreenActions().record_leftovers(["MapleStory.exe", "nexon_client.exe"])

    out = capsys.readouterr().out
    assert "MapleStory.exe" in out and "nexon_client.exe" in out


def test_record_leftovers_does_nothing_when_nothing_is_running(monkeypatch, screenshots, capsys):
    _running(monkeypatch)

    screen_actions.ScreenActions().record_leftovers(["MapleStory.exe", "nexon_client.exe"])

    assert screenshots == []
    assert capsys.readouterr().out == ""


def test_wait_for_process_exit_returns_once_the_processes_are_gone(monkeypatch, clock):
    monkeypatch.setattr(screen_actions.ScreenActions, "_is_running", lambda self, name: clock.now < 1.0)

    screen_actions.ScreenActions(poll_interval=0.5, timeout=10).wait_for_process_exit(["MapleStory.exe"])

    assert 1.0 <= clock.now < 10


def test_wait_for_process_exit_times_out_naming_what_is_still_running(monkeypatch, clock):
    _running(monkeypatch, "MapleStory.exe")

    with pytest.raises(TimeoutError, match=r"\['MapleStory.exe'\]"):
        screen_actions.ScreenActions(poll_interval=0.5, timeout=3).wait_for_process_exit(
            ["MapleStory.exe", "nexon_client.exe"]
        )

    assert clock.now >= 3


class FocusableWindow(FakeWindow):
    """A window that actually takes focus when activated (unless `stuck`)."""

    def __init__(self, focus, title, stuck=False):
        super().__init__()
        self.focus, self.title, self.stuck = focus, title, stuck

    def activate(self):
        super().activate()
        if not self.stuck:
            self.focus["active"] = self


class ClickPyautogui:
    def __init__(self, focus):
        self.focus = focus
        self.clicked_with_focus_on = []

    def center(self, box):
        return box

    def moveTo(self, point):
        pass

    def mouseDown(self, _pause=True):
        self.clicked_with_focus_on.append(self.focus["active"])

    def mouseUp(self):
        pass

    def keyDown(self, key, _pause=True):
        pass

    def keyUp(self, key, _pause=True):
        pass

    PAUSE = 0


@pytest.fixture
def focus_setup(monkeypatch, clock):
    focus = {}
    game = FocusableWindow(focus, "MapleStory")
    other = FocusableWindow(focus, "Visual Studio Code")
    monkeypatch.setattr(
        screen_actions,
        "gw",
        SimpleNamespace(
            getWindowsWithTitle=lambda title: [game],
            getActiveWindow=lambda: focus.get("active"),
            PyGetWindowException=Exception,
        ),
    )
    fake = ClickPyautogui(focus)
    monkeypatch.setattr(screen_actions, "pyautogui", fake)
    actions = screen_actions.ScreenActions()
    actions.focus_window("MapleStory")
    return actions, focus, game, other, fake


def test_click_refocuses_game_if_focus_moved_away(focus_setup):
    actions, focus, game, other, fake = focus_setup
    focus["active"] = other  # e.g. the user switched windows mid-run

    actions._click_box((10, 10))

    assert fake.clicked_with_focus_on == [game]


def test_click_does_not_reactivate_when_game_already_focused(focus_setup):
    actions, focus, game, other, fake = focus_setup
    activations = game.activated

    actions._click_box((10, 10))

    assert game.activated == activations
    assert fake.clicked_with_focus_on == [game]


def test_click_refuses_if_game_cannot_be_refocused(focus_setup):
    actions, focus, game, other, fake = focus_setup
    focus["active"] = other
    game.stuck = True  # Windows won't hand focus back

    with pytest.raises(RuntimeError, match="MapleStory"):
        actions._click_box((10, 10))

    assert fake.clicked_with_focus_on == []  # never clicked into the wrong window


class FakePyautogui:
    class ImageNotFoundException(Exception):
        pass

    def __init__(self, found=None):
        self.located: list[str] = []
        self.grayscale: list[bool] = []
        self.found = found  # box to "find" for every template, or None
        self.events: list[tuple] = []

    def locateOnScreen(self, path, confidence, grayscale):
        self.located.append(path)
        self.grayscale.append(grayscale)
        if self.found is None:
            raise self.ImageNotFoundException
        return self.found

    def center(self, box):
        return ("center", box)

    def moveTo(self, point):
        self.events.append(("moveTo", point))

    def mouseDown(self, _pause=True):
        self.events.append(("mouseDown",))

    def mouseUp(self):
        self.events.append(("mouseUp",))


@pytest.fixture
def template_dirs(tmp_path, monkeypatch):
    shared, local = tmp_path / "templates", tmp_path / "templates.local"
    shared.mkdir()
    local.mkdir()
    for name in ("login_button.png", "quick_move_button.png"):
        (shared / name).write_bytes(b"shared")
    (local / "login_button.png").write_bytes(b"local")
    monkeypatch.setattr(config, "TEMPLATES_DIR", shared)
    monkeypatch.setattr(config, "LOCAL_TEMPLATES_DIR", local)
    return shared, local


def test_locate_uses_local_template_when_present_else_shared(monkeypatch, template_dirs):
    shared, local = template_dirs
    fake = FakePyautogui()
    monkeypatch.setattr(screen_actions, "pyautogui", fake)
    actions = screen_actions.ScreenActions()

    assert actions._locate("login_button.png") is None  # not found -> None, not an exception
    actions._locate("quick_move_button.png")

    assert fake.located == [str(local / "login_button.png"), str(shared / "quick_move_button.png")]


def test_locate_explicit_templates_dir_bypasses_local_lookup(monkeypatch, template_dirs, tmp_path):
    fake = FakePyautogui()
    monkeypatch.setattr(screen_actions, "pyautogui", fake)
    explicit = tmp_path / "explicit"

    screen_actions.ScreenActions(templates_dir=explicit)._locate("login_button.png")

    assert fake.located == [str(explicit / "login_button.png")]


def test_locate_matches_in_color_not_grayscale(monkeypatch, template_dirs):
    """In grayscale the Sell tab's "Request Sale" and the Buy tab's "Request
    Purchase" buttons match each other, so the tab checks can't tell the
    tabs apart - matching has to be in color."""
    fake = FakePyautogui()
    monkeypatch.setattr(screen_actions, "pyautogui", fake)

    screen_actions.ScreenActions()._locate("login_button.png")

    assert fake.grayscale == [False]


def test_click_image_if_present_clicks_when_template_shows(monkeypatch, template_dirs, clock):
    fake = FakePyautogui(found="box")
    monkeypatch.setattr(screen_actions, "pyautogui", fake)

    screen_actions.ScreenActions().click_image_if_present("login_button.png", seconds=10)

    assert fake.events == [("moveTo", ("center", "box")), ("mouseDown",), ("mouseUp",)]


def test_click_image_if_present_carries_on_when_template_never_shows(monkeypatch, template_dirs, clock):
    fake = FakePyautogui()
    monkeypatch.setattr(screen_actions, "pyautogui", fake)

    screen_actions.ScreenActions(poll_interval=0.5).click_image_if_present("login_button.png", seconds=10)

    assert fake.events == []  # no click, and no exception
    assert clock.now >= 10  # gave it the full time before moving on


def _readings(buy_100m):
    return {
        "average": 420,
        "buy100M": buy_100m,
        "buy1B": 427,
        "buy10B": 427,
        "sell100M": 418,
        "sell1B": 418,
        "sell10B": 418,
    }


def _without_time(row):
    return {field: value for field, value in row.items() if field != "datetime"}


@pytest.fixture
def saved_rows(monkeypatch):
    saved = []
    monkeypatch.setattr(
        screen_actions,
        "append_price_row",
        create_autospec(screen_actions.append_price_row, side_effect=lambda row: saved.append(dict(row))),
    )
    return saved


def test_save_price_row_saves_and_posts_the_same_row_with_its_collection_time(saved_rows):
    actions = screen_actions.ScreenActions()
    actions._readings = _readings(buy_100m=427)

    actions.save_price_row()

    assert saved_rows == [actions._last_saved_row]
    assert saved_rows[0]["datetime"].tzinfo is not None


def test_save_price_row_keeps_an_implausible_price_and_notes_it(saved_rows):
    """A price that doesn't fit the row (427 read as 42) is kept as read and
    named in the notes - a blank would stop the row being posted to Tracker."""
    actions = screen_actions.ScreenActions()
    actions._readings = _readings(buy_100m=42)

    actions.save_price_row()

    note = "Possible OCR misread: buy100M=42"
    assert [_without_time(row) for row in saved_rows] == [{**_readings(buy_100m=42), "notes": note}]


def test_save_price_row_leaves_notes_blank_for_a_plausible_row(saved_rows):
    actions = screen_actions.ScreenActions()
    actions._readings = _readings(buy_100m=427)

    actions.save_price_row()

    assert [_without_time(row) for row in saved_rows] == [{**_readings(buy_100m=427), "notes": ""}]


def test_save_price_row_records_the_runs_notes(saved_rows):
    actions = screen_actions.ScreenActions(notes="manual")
    actions._readings = _readings(buy_100m=427)

    actions.save_price_row()

    assert [_without_time(row) for row in saved_rows] == [{**_readings(buy_100m=427), "notes": "manual"}]


def test_save_price_row_keeps_the_runs_notes_alongside_a_misread_note(saved_rows):
    actions = screen_actions.ScreenActions(notes="manual")
    actions._readings = _readings(buy_100m=42)

    actions.save_price_row()

    note = "manual; Possible OCR misread: buy100M=42"
    assert [_without_time(row) for row in saved_rows] == [{**_readings(buy_100m=42), "notes": note}]


def test_clear_old_snapshots_passes_the_failure_limit_through(monkeypatch):
    clear = create_autospec(screen_actions.clear_old_snapshots)
    monkeypatch.setattr(screen_actions, "clear_old_snapshots", clear)

    screen_actions.ScreenActions().clear_old_snapshots(7, failure_max_age_days=90)

    clear.assert_called_once_with(7, failure_max_age_days=90)


def _row(hour):
    return {"datetime": datetime(2026, 10, 19, hour, 1, tzinfo=timezone.utc), **_readings(buy_100m=427), "notes": ""}


@pytest.fixture
def queue_file(monkeypatch, tmp_path):
    path = tmp_path / "unposted.json"
    monkeypatch.setattr(screen_actions, "load_unposted_rows", lambda: storage.load_unposted_rows(path=path))
    monkeypatch.setattr(screen_actions, "save_unposted_rows", lambda rows: storage.save_unposted_rows(rows, path=path))
    return path


@pytest.fixture
def tracker(monkeypatch):
    fake = create_autospec(screen_actions.post_price_row_api)
    monkeypatch.setattr(screen_actions, "post_price_row_api", fake)
    return fake


def _post(row):
    actions = screen_actions.ScreenActions()
    actions._last_saved_row = row
    actions.post_price_row()


def test_a_row_tracker_cannot_take_is_queued_and_the_run_carries_on(queue_file, tracker, capsys):
    tracker.side_effect = TrackerUnavailable("Couldn't reach Tracker")

    _post(_row(10))

    assert storage.load_unposted_rows(path=queue_file) == [_row(10)]
    assert "WARNING" in capsys.readouterr().out


def test_queued_rows_are_posted_oldest_first_before_the_new_row(queue_file, tracker):
    storage.save_unposted_rows([_row(8), _row(9)], path=queue_file)

    _post(_row(10))

    assert tracker.call_args_list == [call(_row(8)), call(_row(9)), call(_row(10))]
    assert not queue_file.exists()


def test_rows_not_yet_posted_stay_queued_in_order(queue_file, tracker):
    storage.save_unposted_rows([_row(8), _row(9)], path=queue_file)
    tracker.side_effect = [None, TrackerUnavailable("Couldn't reach Tracker")]

    _post(_row(10))

    assert storage.load_unposted_rows(path=queue_file) == [_row(9), _row(10)]


def test_a_rejected_row_fails_the_run_and_is_dropped_but_the_rest_stay_queued(queue_file, tracker):
    storage.save_unposted_rows([_row(9)], path=queue_file)
    tracker.side_effect = ValueError("Tracker rejected the price row")

    with pytest.raises(ValueError, match="rejected"):
        _post(_row(10))

    assert storage.load_unposted_rows(path=queue_file) == [_row(10)]
