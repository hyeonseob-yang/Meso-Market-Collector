"""The collection routine as data, run against ScreenActions (or a test fake)."""

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Step:
    action: str
    template: str | None = None
    regions: dict[str, str] | None = None
    window_title: str | None = None
    task_name: str | None = None
    message: str | None = None
    max_age_days: float | None = None
    failure_max_age_days: float | None = None
    confidence: float | None = None
    processes: list[str] | None = None
    until: str | None = None
    attempts: int | None = None
    retry_seconds: float | None = None
    seconds: float | None = None
    always: bool = False
    skip_if_updating: bool = False


def load_steps(path: Path) -> list[Step]:
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    return [Step(**entry) for entry in raw]


def run_routine(steps: list[Step], task_name: str, actions, retry_disconnect: bool = True) -> None:
    """After a step fails, only `always` steps (e.g. closing the game) still run; then the failure is raised.

    A failure caused by the game dropping its connection to Nexon's login
    server is retried once from the start: the drops are brief and passing.
    """
    failure = None
    disconnected = False
    for step in steps:
        if failure and not step.always:
            continue
        if step.action == "stop_if_updating":
            # Ends the run outright, `always` steps included: they would close the
            # launcher and throw its unfinished download away.
            if actions.is_updating():
                print("The launcher is updating the game - skipping this run", flush=True)
                return
            continue
        if step.skip_if_updating and actions.is_updating():
            print(f"Leaving {step.task_name or step.action} alone while the launcher updates the game", flush=True)
            continue
        try:
            _run_step(step, task_name, actions)
        except Exception as exc:
            if failure is None:
                failure = exc
                _record_failure(step, actions)
                disconnected = _is_disconnected(actions)
            else:
                # The first failure is the one worth raising; this one is only reported.
                print(f"WARNING: {step.action} also failed during cleanup: {exc!r}", flush=True)

    if failure and disconnected and retry_disconnect:
        print("Disconnected from the login server - running the routine once more", flush=True)
        run_routine(steps, task_name, actions, retry_disconnect=False)
        return
    if failure:
        raise failure


def _is_disconnected(actions) -> bool:
    # Checked before the `always` steps close the game and its box with it.
    try:
        return actions.is_disconnected()
    except Exception as exc:
        print(f"WARNING: couldn't check for a login server disconnect: {exc!r}", flush=True)
        return False


def _record_failure(step: Step, actions) -> None:
    # Taken before the `always` steps close the game, so it shows what went wrong.
    label = f"{step.action}_{Path(step.template).stem}" if step.template else step.action
    try:
        actions.record_failure(label)
    except Exception as exc:
        print(f"WARNING: couldn't save a screenshot of the failure: {exc!r}", flush=True)


def _run_step(step: Step, task_name: str, actions) -> None:
    if step.action == "launch":
        actions.run_task(task_name)
    elif step.action == "wait_for_image":
        actions.wait_for_image(step.template, step.message, step.confidence)
    elif step.action == "wait_for_stable_image":
        actions.wait_for_stable_image(step.template)
    elif step.action == "click_image":
        actions.click_image(step.template, step.confidence)
    elif step.action == "click_image_if_present":
        timing = {} if step.seconds is None else {"seconds": step.seconds}
        actions.click_image_if_present(step.template, confidence=step.confidence, **timing)
    elif step.action == "click_until_image":
        # Only pass what the step sets, so the implementation's defaults apply.
        tuning = {
            name: value
            for name, value in (("attempts", step.attempts), ("retry_seconds", step.retry_seconds))
            if value is not None
        }
        actions.click_until_image(
            step.template, step.until, step.message, step.confidence, **tuning
        )
    elif step.action == "record_prices":
        actions.record_prices(step.regions)
    elif step.action == "focus_window":
        actions.focus_window(step.window_title)
    elif step.action == "run_task":
        actions.run_task(step.task_name)
    elif step.action == "wait_for_process_exit":
        actions.wait_for_process_exit(step.processes)
    elif step.action == "record_leftovers":
        actions.record_leftovers(step.processes)
    elif step.action == "wait":
        actions.wait(step.seconds)
    elif step.action == "save_price_row":
        actions.save_price_row()
    elif step.action == "post_price_row":
        actions.post_price_row()
    elif step.action == "clear_old_snapshots":
        limits = (
            {} if step.failure_max_age_days is None else {"failure_max_age_days": step.failure_max_age_days}
        )
        actions.clear_old_snapshots(step.max_age_days, **limits)
    else:
        raise ValueError(f"Unknown action: {step.action!r}")
