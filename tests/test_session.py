"""session.main's command-line handling, with the routine itself faked."""
import sys
from types import SimpleNamespace
from unittest.mock import create_autospec

import pytest

try:
    from meso_market_collector import session
except RuntimeError:  # pyautogui can't import without a display
    pytest.skip("session needs a display to import", allow_module_level=True)


@pytest.fixture
def screen_actions_class(monkeypatch):
    """A mock of the ScreenActions class, recording how main() creates it."""
    fake = create_autospec(session.ScreenActions)
    monkeypatch.setattr(session, "ScreenActions", fake)
    monkeypatch.setattr(session, "load_steps", create_autospec(session.load_steps, return_value=[]))
    monkeypatch.setattr(session, "run_routine", create_autospec(session.run_routine))
    return fake


def test_notes_option_is_passed_to_the_run(monkeypatch, screen_actions_class):
    monkeypatch.setattr(sys, "argv", ["session", "--task-name", "Launch", "--notes", "manual"])

    session.main()

    screen_actions_class.assert_called_once_with(notes="manual")


def test_notes_default_to_blank(monkeypatch, screen_actions_class):
    monkeypatch.setattr(sys, "argv", ["session", "--task-name", "Launch"])

    session.main()

    screen_actions_class.assert_called_once_with(notes="")


def _elevated(monkeypatch, is_admin):
    shell32 = SimpleNamespace(IsUserAnAdmin=lambda: is_admin)
    monkeypatch.setattr(session, "ctypes", SimpleNamespace(windll=SimpleNamespace(shell32=shell32)))
    monkeypatch.setattr(sys, "argv", ["session", "--task-name", "Launch"])


def test_warns_when_not_running_elevated(monkeypatch, screen_actions_class, capsys):
    _elevated(monkeypatch, is_admin=0)

    session.main()

    assert "not running elevated" in capsys.readouterr().out


def test_no_warning_when_running_elevated(monkeypatch, screen_actions_class, capsys):
    _elevated(monkeypatch, is_admin=1)

    session.main()

    assert "not running elevated" not in capsys.readouterr().out
