import json
from pathlib import Path
from unittest.mock import call, create_autospec

import pytest

from meso_market_collector.routine import Step, load_steps, run_routine
from meso_market_collector.storage import PRICE_FIELDS


@pytest.fixture
def actions():
    """A mock with ScreenActions' real methods and signatures, recording each call."""
    try:
        from meso_market_collector.screen_actions import ScreenActions
    except RuntimeError:  # pyautogui can't import without a display
        pytest.skip("screen_actions needs a display to import")
    mock = create_autospec(ScreenActions, instance=True)
    mock.is_disconnected.return_value = False
    return mock


def _real_steps():
    return load_steps(Path(__file__).resolve().parent.parent / "config" / "routine.json")


def test_real_routine_cleans_up_then_focuses_game_before_any_screen_check():
    """Screenshots only see the top window, so focus must come before any image wait."""
    steps = _real_steps()
    actions = [s.action for s in steps]

    launch = actions.index("launch")
    assert [s.task_name for s in steps[:launch] if s.action == "run_task"] == [
        "MesoMarketCollector_KillMapleStory",
        "MesoMarketCollector_KillNexonLauncher",
    ]
    assert steps[launch + 1] == Step(action="focus_window", window_title="MapleStory")
    screen_checks = {"wait_for_image", "wait_for_stable_image", "click_image", "click_until_image", "record_prices"}
    assert not screen_checks & set(actions[: launch + 1])


def test_load_steps_parses_json(tmp_path):
    routine_file = tmp_path / "routine.json"
    routine_file.write_text(
        json.dumps(
            [
                {"action": "launch"},
                {"action": "focus_window", "window_title": "MapleStory"},
                {"action": "wait_for_image", "template": "login_button.png", "confidence": 0.986},
                {"action": "wait", "seconds": 25},
                {"action": "record_prices", "regions": {"meso_1": "average", "meso_2": "sell100M"}},
                {"action": "save_price_row"},
                {"action": "post_price_row"},
                {"action": "clear_old_snapshots", "max_age_days": 7},
                {"action": "run_task", "task_name": "MesoMarketCollector_KillMapleStory"},
            ]
        )
    )

    steps = load_steps(routine_file)

    assert steps == [
        Step(action="launch"),
        Step(action="focus_window", window_title="MapleStory"),
        Step(action="wait_for_image", template="login_button.png", confidence=0.986),
        Step(action="wait", seconds=25),
        Step(action="record_prices", regions={"meso_1": "average", "meso_2": "sell100M"}),
        Step(action="save_price_row"),
        Step(action="post_price_row"),
        Step(action="clear_old_snapshots", max_age_days=7),
        Step(action="run_task", task_name="MesoMarketCollector_KillMapleStory"),
    ]


def test_run_routine_dispatches_each_step_in_order(actions):
    sell_regions = {"meso_1": "average", "meso_2": "sell100M", "meso_3": "sell1B", "meso_4": "sell10B"}
    buy_regions = {"meso_2": "buy100M", "meso_3": "buy1B", "meso_4": "buy10B"}
    steps = [
        Step(action="launch"),
        Step(action="focus_window", window_title="MapleStory"),
        Step(action="wait_for_image", template="login_button.png"),
        Step(
            action="wait_for_image",
            template="sell_mesos_active.png",
            message="Log in and navigate to the Meso Market Sell tab",
        ),
        Step(action="record_prices", regions=sell_regions),
        Step(
            action="wait_for_image",
            template="buy_mesos_active.png",
            message="Click the Buy Mesos tab",
        ),
        Step(action="record_prices", regions=buy_regions),
        Step(action="save_price_row"),
        Step(action="post_price_row"),
        Step(action="run_task", task_name="MesoMarketCollector_KillMapleStory"),
        Step(action="run_task", task_name="MesoMarketCollector_KillNexonLauncher"),
    ]
    run_routine(steps, task_name="MesoMarketCollector_MapleStoryViaLauncher", actions=actions)

    assert actions.mock_calls == [
        call.run_task("MesoMarketCollector_MapleStoryViaLauncher"),
        call.focus_window("MapleStory"),
        call.wait_for_image("login_button.png", None, None),
        call.wait_for_image("sell_mesos_active.png", "Log in and navigate to the Meso Market Sell tab", None),
        call.record_prices(sell_regions),
        call.wait_for_image("buy_mesos_active.png", "Click the Buy Mesos tab", None),
        call.record_prices(buy_regions),
        call.save_price_row(),
        call.post_price_row(),
        call.run_task("MesoMarketCollector_KillMapleStory"),
        call.run_task("MesoMarketCollector_KillNexonLauncher"),
    ]


PROCESSES = ["MapleStory.exe", "nexon_client.exe"]


@pytest.mark.parametrize(
    "step, expected",
    [
        pytest.param(Step(action="launch"), call.run_task("the-launch-task"), id="launch"),
        pytest.param(
            Step(action="focus_window", window_title="MapleStory"), call.focus_window("MapleStory"), id="focus_window"
        ),
        pytest.param(Step(action="run_task", task_name="SomeOtherTask"), call.run_task("SomeOtherTask"), id="run_task"),
        pytest.param(Step(action="wait", seconds=25), call.wait(25), id="wait"),
        pytest.param(Step(action="save_price_row"), call.save_price_row(), id="save_price_row"),
        pytest.param(Step(action="post_price_row"), call.post_price_row(), id="post_price_row"),
        pytest.param(
            Step(action="wait_for_process_exit", processes=PROCESSES),
            call.wait_for_process_exit(PROCESSES),
            id="wait_for_process_exit",
        ),
        pytest.param(
            Step(action="record_leftovers", processes=PROCESSES),
            call.record_leftovers(PROCESSES),
            id="record_leftovers",
        ),
        pytest.param(
            Step(action="wait_for_stable_image", template="a.png"),
            call.wait_for_stable_image("a.png"),
            id="wait_for_stable_image",
        ),
        pytest.param(
            Step(action="wait_for_image", template="a.png"),
            call.wait_for_image("a.png", None, None),
            id="wait_for_image",
        ),
        pytest.param(
            Step(action="wait_for_image", template="a.png", message="do the thing", confidence=0.986),
            call.wait_for_image("a.png", "do the thing", 0.986),
            id="wait_for_image_with_message_and_confidence",
        ),
        pytest.param(
            Step(action="click_image", template="a.png", confidence=0.95),
            call.click_image("a.png", 0.95),
            id="click_image",
        ),
        pytest.param(
            Step(action="click_image_if_present", template="a.png"),
            call.click_image_if_present("a.png", confidence=None),
            id="click_image_if_present",
        ),
        pytest.param(
            Step(action="click_image_if_present", template="a.png", seconds=10),
            call.click_image_if_present("a.png", confidence=None, seconds=10),
            id="click_image_if_present_with_seconds",
        ),
        pytest.param(
            Step(action="click_until_image", template="a.png", until="b.png"),
            call.click_until_image("a.png", "b.png", None, None),
            id="click_until_image",
        ),
        pytest.param(
            Step(
                action="click_until_image",
                template="a.png",
                until="b.png",
                message="click it by hand",
                confidence=0.986,
                attempts=5,
                retry_seconds=10,
            ),
            call.click_until_image("a.png", "b.png", "click it by hand", 0.986, attempts=5, retry_seconds=10),
            id="click_until_image_with_tuning",
        ),
        pytest.param(
            Step(action="clear_old_snapshots", max_age_days=7),
            call.clear_old_snapshots(7),
            id="clear_old_snapshots",
        ),
        pytest.param(
            Step(action="clear_old_snapshots", max_age_days=7, failure_max_age_days=90),
            call.clear_old_snapshots(7, failure_max_age_days=90),
            id="clear_old_snapshots_with_failure_limit",
        ),
    ],
)
def test_run_routine_dispatches_each_action(actions, step, expected):
    run_routine([step], task_name="the-launch-task", actions=actions)

    assert actions.mock_calls == [expected]


def test_real_routine_tab_clicks_use_a_strict_confidence():
    """The Sell and Buy tabs cross-match at up to ~0.94; an exact match scores ~1.0."""
    steps = _real_steps()
    tab_clicks = [s for s in steps if s.template in ("sell_mesos_tab.png", "buy_mesos_tab.png")]

    assert len(tab_clicks) == 2
    assert all(s.confidence is not None and s.confidence >= 0.95 for s in tab_clicks)


def test_real_routine_selects_each_tab_before_recording_it():
    """The market can open on either tab."""
    steps = _real_steps()
    described = [(s.action, s.template) for s in steps]
    sell_record, buy_record = [i for i, s in enumerate(steps) if s.action == "record_prices"]

    assert described[sell_record - 2 : sell_record] == [
        ("click_image_if_present", "sell_mesos_tab.png"),
        ("wait_for_image", "sell_mesos_active.png"),
    ]
    assert described[buy_record - 2 : buy_record] == [
        ("click_image", "buy_mesos_tab.png"),
        ("wait_for_image", "buy_mesos_active.png"),
    ]


def test_real_routine_pauses_between_seeing_and_clicking_log_in():
    """The Log In button shows before the game accepts clicks."""
    steps = _real_steps()
    seen = next(i for i, s in enumerate(steps) if s.action == "wait_for_image" and s.template == "login_button.png")
    clicked = next(i for i, s in enumerate(steps) if s.action == "click_until_image" and s.template == "login_button.png")

    assert any(s.action == "wait" and s.seconds for s in steps[seen + 1 : clicked])


def test_a_failed_step_skips_the_rest_but_still_runs_always_steps(actions):
    actions.click_image.side_effect = TimeoutError("button never appeared")
    steps = [
        Step(action="click_image", template="a.png"),
        Step(action="save_price_row"),
        Step(action="run_task", task_name="Kill", always=True),
    ]

    with pytest.raises(TimeoutError, match="button never appeared"):
        run_routine(steps, task_name="x", actions=actions)

    assert actions.mock_calls == [
        call.click_image("a.png", None),
        call.record_failure("click_image_a"),
        call.is_disconnected(),
        call.run_task("Kill"),
    ]


def test_a_failed_step_without_a_template_is_screenshotted_under_its_action(actions):
    actions.post_price_row.side_effect = ValueError("Tracker did not confirm")

    with pytest.raises(ValueError):
        run_routine([Step(action="post_price_row")], task_name="x", actions=actions)

    actions.record_failure.assert_called_once_with("post_price_row")


def test_a_failed_screenshot_does_not_hide_the_failure_or_skip_cleanup(actions):
    actions.click_image.side_effect = TimeoutError("button never appeared")
    actions.record_failure.side_effect = OSError("screen grab failed")
    steps = [Step(action="click_image", template="a.png"), Step(action="run_task", task_name="Kill", always=True)]

    with pytest.raises(TimeoutError, match="button never appeared"):
        run_routine(steps, task_name="x", actions=actions)

    actions.run_task.assert_called_once_with("Kill")


def test_always_steps_run_in_order_when_nothing_fails(actions):
    steps = [Step(action="save_price_row"), Step(action="run_task", task_name="Kill", always=True)]

    run_routine(steps, task_name="x", actions=actions)

    assert actions.mock_calls == [call.save_price_row(), call.run_task("Kill")]


def test_a_failing_always_step_does_not_stop_the_others_or_hide_the_first_error(actions):
    actions.click_image.side_effect = TimeoutError("button never appeared")
    actions.run_task.side_effect = [RuntimeError("taskkill failed"), None]
    steps = [
        Step(action="click_image", template="a.png"),
        Step(action="run_task", task_name="KillGame", always=True),
        Step(action="run_task", task_name="KillLauncher", always=True),
    ]

    with pytest.raises(TimeoutError, match="button never appeared"):
        run_routine(steps, task_name="x", actions=actions)

    assert actions.run_task.mock_calls == [call("KillGame"), call("KillLauncher")]
    actions.record_failure.assert_called_once_with("click_image_a")


DISCONNECT_STEPS = [
    Step(action="click_image", template="a.png"),
    Step(action="save_price_row"),
    Step(action="run_task", task_name="Kill", always=True),
]


def test_a_run_cut_off_by_a_login_server_disconnect_is_run_again_once(actions):
    actions.click_image.side_effect = [TimeoutError("button never appeared"), None]
    actions.is_disconnected.return_value = True

    run_routine(DISCONNECT_STEPS, task_name="x", actions=actions)

    assert actions.mock_calls == [
        call.click_image("a.png", None),
        call.record_failure("click_image_a"),
        call.is_disconnected(),
        call.run_task("Kill"),
        call.click_image("a.png", None),
        call.save_price_row(),
        call.run_task("Kill"),
    ]


def test_a_second_disconnect_ends_the_run(actions):
    actions.click_image.side_effect = TimeoutError("button never appeared")
    actions.is_disconnected.return_value = True

    with pytest.raises(TimeoutError, match="button never appeared"):
        run_routine(DISCONNECT_STEPS, task_name="x", actions=actions)

    assert actions.click_image.call_count == 2
    assert actions.run_task.call_count == 2


def test_a_failure_without_a_disconnect_is_not_retried(actions):
    actions.click_image.side_effect = TimeoutError("button never appeared")

    with pytest.raises(TimeoutError):
        run_routine(DISCONNECT_STEPS, task_name="x", actions=actions)

    actions.click_image.assert_called_once()


def test_a_failed_disconnect_check_does_not_hide_the_failure_or_skip_cleanup(actions):
    actions.click_image.side_effect = TimeoutError("button never appeared")
    actions.is_disconnected.side_effect = OSError("screen grab failed")

    with pytest.raises(TimeoutError, match="button never appeared"):
        run_routine(DISCONNECT_STEPS, task_name="x", actions=actions)

    actions.run_task.assert_called_once_with("Kill")
    actions.click_image.assert_called_once()


def test_real_routine_closes_the_game_and_launcher_even_after_a_failure():
    steps = _real_steps()
    closing = [s.task_name for s in steps[-3:] if s.action == "run_task" and s.always]

    assert closing == ["MesoMarketCollector_KillMapleStory", "MesoMarketCollector_KillNexonLauncher"]


@pytest.mark.parametrize("action", ["teleport", "wait_and_click_image", "wait_for_user", "press_key", "hotkey"])
def test_run_routine_rejects_unknown_action(actions, action):
    with pytest.raises(ValueError, match="Unknown action"):
        run_routine([Step(action=action)], task_name="x", actions=actions)


def test_real_routine_keeps_failure_screenshots_longer_than_ordinary_snapshots():
    steps = _real_steps()
    (cleanup,) = [s for s in steps if s.action == "clear_old_snapshots"]

    assert cleanup.failure_max_age_days is not None
    assert cleanup.failure_max_age_days > cleanup.max_age_days


def test_real_routine_records_leftovers_before_closing_anything():
    steps = _real_steps()

    assert steps[1] == Step(action="record_leftovers", processes=["MapleStory.exe", "nexon_client.exe"])


def test_real_routine_records_every_price_field_once():
    recorded = [field for s in _real_steps() if s.action == "record_prices" for field in s.regions.values()]

    assert sorted(recorded) == sorted(PRICE_FIELDS)


def test_stop_if_updating_ends_the_run_without_closing_anything(actions):
    actions.is_updating.return_value = True
    steps = [
        Step(action="stop_if_updating"),
        Step(action="launch"),
        Step(action="run_task", task_name="KillLauncher", always=True),
    ]

    run_routine(steps, task_name="Launch", actions=actions)

    assert actions.mock_calls == [call.is_updating()]


def test_stop_if_updating_lets_the_run_go_ahead_when_nothing_is_updating(actions):
    actions.is_updating.return_value = False

    run_routine([Step(action="stop_if_updating"), Step(action="launch")], task_name="Launch", actions=actions)

    assert actions.mock_calls == [call.is_updating(), call.run_task("Launch")]


def test_a_skip_if_updating_cleanup_step_leaves_an_update_running_after_a_failure(actions):
    actions.focus_window.side_effect = TimeoutError("no game window")
    actions.is_updating.return_value = True
    steps = [
        Step(action="focus_window", window_title="MapleStory"),
        Step(action="run_task", task_name="KillGame", always=True),
        Step(action="run_task", task_name="KillLauncher", always=True, skip_if_updating=True),
    ]

    with pytest.raises(TimeoutError):
        run_routine(steps, task_name="x", actions=actions)

    assert actions.run_task.mock_calls == [call("KillGame")]


def test_a_skip_if_updating_step_runs_when_nothing_is_updating(actions):
    actions.is_updating.return_value = False
    steps = [Step(action="run_task", task_name="KillLauncher", always=True, skip_if_updating=True)]

    run_routine(steps, task_name="x", actions=actions)

    actions.run_task.assert_called_once_with("KillLauncher")


def test_real_routine_checks_for_an_update_before_closing_anything():
    assert _real_steps()[0] == Step(action="stop_if_updating")


def test_real_routine_leaves_the_launcher_open_after_a_failure_while_updating():
    closing = {s.task_name: s.skip_if_updating for s in _real_steps() if s.action == "run_task" and s.always}

    assert closing == {"MesoMarketCollector_KillMapleStory": False, "MesoMarketCollector_KillNexonLauncher": True}
