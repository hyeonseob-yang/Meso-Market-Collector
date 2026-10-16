"""The collection routine as data, run against ScreenActions (or a test fake)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Step:
    action: str
    template: str | None = None
    regions: dict[str, str] | None = None
    key: str | None = None
    keys: list[str] | None = None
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


def load_steps(path: Path) -> list[Step]:
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    return [Step(**entry) for entry in raw]


def run_routine(steps: list[Step], task_name: str, actions) -> None:
    for step in steps:
        if step.action == "launch":
            actions.launch(task_name)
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
        elif step.action == "press_key":
            actions.press_key(step.key)
        elif step.action == "hotkey":
            actions.hotkey(step.keys)
        elif step.action == "focus_window":
            actions.focus_window(step.window_title)
        elif step.action == "run_task":
            actions.run_task(step.task_name)
        elif step.action == "wait_for_process_exit":
            actions.wait_for_process_exit(step.processes)
        elif step.action == "record_leftovers":
            actions.record_leftovers(step.processes)
        elif step.action == "wait_for_user":
            actions.wait_for_user(step.message)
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
