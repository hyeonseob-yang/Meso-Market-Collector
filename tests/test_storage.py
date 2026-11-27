import csv
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from PIL import Image

from meso_market_collector.storage import (
    PRICE_ROW_FIELDNAMES,
    append_price_row,
    clear_old_snapshots,
    files_changed_within,
    load_unposted_rows,
    mark_snapshots_suspect,
    save_snapshot,
    save_unposted_rows,
)

COLLECTED_AT = datetime(2026, 2, 9, 17, 50, tzinfo=timezone.utc)


def _snapshot_filename(item: str, when: datetime) -> str:
    return f"{item}_{when.strftime('%Y%m%dT%H%M%S%f')}.png"


def test_append_price_row_fills_missing_columns_blank(tmp_path):
    csv_path = tmp_path / "price_history.csv"

    append_price_row({"datetime": COLLECTED_AT, "average": 377}, csv_path=csv_path)

    with open(csv_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    assert rows == [
        {**dict.fromkeys(PRICE_ROW_FIELDNAMES, ""), "datetime": "2026-02-09T17:50:00+00:00", "average": "377"}
    ]


def test_append_price_row_writes_the_header_only_once(tmp_path):
    csv_path = tmp_path / "price_history.csv"

    append_price_row({"datetime": COLLECTED_AT, "average": 377}, csv_path=csv_path)
    append_price_row({"datetime": COLLECTED_AT, "average": 378}, csv_path=csv_path)

    lines = csv_path.read_text(encoding="utf-8").splitlines()
    assert [line.split(",")[1] for line in lines] == ["average", "377", "378"]


def test_append_price_row_writes_tracker_named_header_and_row(tmp_path):
    csv_path = tmp_path / "price_history.csv"
    prices = {
        "average": 377,
        "buy100M": 382,
        "buy1B": 382,
        "buy10B": 382,
        "sell100M": 375,
        "sell1B": 375,
        "sell10B": 375,
    }

    append_price_row({"datetime": COLLECTED_AT, **prices}, csv_path=csv_path)

    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        assert reader.fieldnames == [
            "datetime",
            "average",
            "buy100M",
            "buy1B",
            "buy10B",
            "sell100M",
            "sell1B",
            "sell10B",
            "notes",
        ]
        rows = list(reader)

    assert rows == [{"datetime": "2026-02-09T17:50:00+00:00", **{k: str(v) for k, v in prices.items()}, "notes": ""}]


def test_append_price_row_writes_the_collection_time_in_utc(tmp_path):
    csv_path = tmp_path / "price_history.csv"
    pacific = datetime(2026, 10, 15, 3, 2, 41, tzinfo=timezone(timedelta(hours=-7)))

    append_price_row({"datetime": pacific}, csv_path=csv_path)

    with open(csv_path, newline="", encoding="utf-8") as f:
        (row,) = csv.DictReader(f)

    assert row["datetime"] == "2026-10-15T10:02:41+00:00"


def test_append_price_row_refuses_a_row_without_a_collection_time(tmp_path):
    csv_path = tmp_path / "price_history.csv"

    with pytest.raises(ValueError, match="datetime"):
        append_price_row({"average": 377}, csv_path=csv_path)

    assert not csv_path.exists()


def test_clear_old_snapshots_deletes_files_past_max_age(tmp_path):
    now = datetime(2026, 1, 30, tzinfo=timezone.utc)
    old_file = tmp_path / _snapshot_filename("sell_meso_average", datetime(2026, 1, 1, tzinfo=timezone.utc))
    old_file.write_bytes(b"fake png")

    deleted = clear_old_snapshots(max_age_days=7, snapshot_dir=tmp_path, now=now)

    assert deleted == [old_file]
    assert not old_file.exists()


def test_clear_old_snapshots_keeps_files_within_max_age(tmp_path):
    now = datetime(2026, 1, 30, tzinfo=timezone.utc)
    recent_file = tmp_path / _snapshot_filename("sell_meso_average", datetime(2026, 1, 29, tzinfo=timezone.utc))
    recent_file.write_bytes(b"fake png")

    deleted = clear_old_snapshots(max_age_days=7, snapshot_dir=tmp_path, now=now)

    assert deleted == []
    assert recent_file.exists()


def test_clear_old_snapshots_ignores_non_matching_filenames(tmp_path):
    unrelated = tmp_path / "not_a_snapshot.png"
    unrelated.write_bytes(b"fake png")

    deleted = clear_old_snapshots(max_age_days=7, snapshot_dir=tmp_path, now=datetime.now(timezone.utc))

    assert deleted == []
    assert unrelated.exists()


def test_clear_old_snapshots_handles_missing_directory(tmp_path):
    missing_dir = tmp_path / "does_not_exist"

    deleted = clear_old_snapshots(max_age_days=7, snapshot_dir=missing_dir, now=datetime.now(timezone.utc))

    assert deleted == []


def test_append_price_row_writes_notes(tmp_path):
    csv_path = tmp_path / "price_history.csv"

    append_price_row(
        {"datetime": COLLECTED_AT, "average": 420, "buy100M": 42, "notes": "Possible OCR misread: buy100M=42"},
        csv_path=csv_path,
    )

    with open(csv_path, newline="", encoding="utf-8") as f:
        (row,) = csv.DictReader(f)

    assert row["buy100M"] == "42"
    assert row["notes"] == "Possible OCR misread: buy100M=42"


def test_save_snapshot_writes_a_png_that_cleanup_can_date(tmp_path):
    path = save_snapshot("average_411", Image.new("RGB", (4, 3)), snapshot_dir=tmp_path)

    assert path.parent == tmp_path
    assert Image.open(path).size == (4, 3)
    tomorrow = datetime.now(timezone.utc) + timedelta(days=1)
    assert clear_old_snapshots(max_age_days=0.5, snapshot_dir=tmp_path, now=tomorrow) == [path]


def test_clear_old_snapshots_measures_age_from_now_by_default(tmp_path):
    old = tmp_path / _snapshot_filename("average_406", datetime(2020, 1, 1, tzinfo=timezone.utc))
    old.write_bytes(b"")

    assert clear_old_snapshots(max_age_days=7, snapshot_dir=tmp_path) == [old]


def _timeout_screenshot(tmp_path, taken_at):
    path = tmp_path / _snapshot_filename("timeout_quick_move_button", taken_at)
    path.write_bytes(b"fake png")
    return path


def test_clear_old_snapshots_keeps_failure_screenshots_for_their_own_longer_limit(tmp_path):
    now = datetime(2026, 3, 1, tzinfo=timezone.utc)
    month_old_failure = _timeout_screenshot(tmp_path, datetime(2026, 2, 1, tzinfo=timezone.utc))
    month_old_price = tmp_path / _snapshot_filename("average_406",datetime(2026, 2, 1, tzinfo=timezone.utc))
    month_old_price.write_bytes(b"fake png")

    deleted = clear_old_snapshots(max_age_days=7, snapshot_dir=tmp_path, now=now, failure_max_age_days=90)

    assert deleted == [month_old_price]
    assert month_old_failure.exists()


def test_clear_old_snapshots_deletes_failure_screenshots_past_their_own_limit(tmp_path):
    now = datetime(2026, 6, 1, tzinfo=timezone.utc)
    ancient_failure = _timeout_screenshot(tmp_path, datetime(2026, 2, 1, tzinfo=timezone.utc))

    deleted = clear_old_snapshots(max_age_days=7, snapshot_dir=tmp_path, now=now, failure_max_age_days=90)

    assert deleted == [ancient_failure]


def test_clear_old_snapshots_treats_failure_screenshots_like_any_other_without_a_separate_limit(tmp_path):
    now = datetime(2026, 3, 1, tzinfo=timezone.utc)
    month_old_failure = _timeout_screenshot(tmp_path, datetime(2026, 2, 1, tzinfo=timezone.utc))

    deleted = clear_old_snapshots(max_age_days=7, snapshot_dir=tmp_path, now=now)

    assert deleted == [month_old_failure]


def test_mark_snapshots_suspect_renames_them_so_cleanup_keeps_them_to_the_failure_limit(tmp_path):
    now = datetime(2026, 3, 1, tzinfo=timezone.utc)
    crop = tmp_path / _snapshot_filename("average_466", datetime(2026, 2, 1, tzinfo=timezone.utc))
    crop.write_bytes(b"fake png")

    (marked,) = mark_snapshots_suspect([crop])

    assert marked == tmp_path / f"suspect_{crop.name}"
    assert marked.exists() and not crop.exists()
    assert clear_old_snapshots(max_age_days=7, snapshot_dir=tmp_path, now=now, failure_max_age_days=90) == []


def test_unposted_rows_round_trip_with_their_collection_time(tmp_path):
    path = tmp_path / "unposted.json"
    rows = [
        {"datetime": COLLECTED_AT, "average": 377, "notes": ""},
        {"datetime": datetime(2026, 2, 9, 10, 51, tzinfo=timezone(timedelta(hours=-7))), "average": 378, "notes": "x"},
    ]

    save_unposted_rows(rows, path=path)

    assert load_unposted_rows(path=path) == rows
    assert all(row["datetime"].tzinfo is not None for row in load_unposted_rows(path=path))


def test_no_unposted_rows_file_means_nothing_queued(tmp_path):
    assert load_unposted_rows(path=tmp_path / "unposted.json") == []


def test_an_interrupted_save_leaves_the_previous_queue_intact(tmp_path, monkeypatch):
    path = tmp_path / "unposted.json"
    first = {"datetime": COLLECTED_AT, "average": 377}
    save_unposted_rows([first], path=path)

    def interrupted_write(self, data, encoding=None):
        with open(self, "w", encoding=encoding) as f:
            f.write(data[: len(data) // 2])
        raise OSError("power lost mid-write")

    monkeypatch.setattr(Path, "write_text", interrupted_write)
    with pytest.raises(OSError):
        save_unposted_rows([first, {"datetime": COLLECTED_AT, "average": 378}], path=path)
    monkeypatch.undo()

    assert load_unposted_rows(path=path) == [first]


def test_saving_no_unposted_rows_removes_the_file(tmp_path):
    path = tmp_path / "unposted.json"
    save_unposted_rows([{"datetime": COLLECTED_AT, "average": 377}], path=path)

    save_unposted_rows([], path=path)

    assert not path.exists()


def test_files_changed_within_spots_a_recent_write_in_a_subfolder(tmp_path):
    (tmp_path / "10100" / "62").mkdir(parents=True)
    partial = tmp_path / "10100" / "62" / "622b.download"
    partial.write_bytes(b"x")
    os.utime(partial, (1000, 1000))

    assert files_changed_within(tmp_path, seconds=120, now=1050)


def test_files_changed_within_ignores_writes_older_than_the_window(tmp_path):
    finished = tmp_path / "_Canvas_027.wz.diff"
    finished.write_bytes(b"x")
    os.utime(finished, (1000, 1000))
    os.utime(tmp_path, (1000, 1000))

    assert not files_changed_within(tmp_path, seconds=120, now=1121)


def test_files_changed_within_ignores_files_directly_in_the_folder(tmp_path):
    # An open launcher periodically rewrites its manifest in patchdata's top
    # level; an actual update writes into the game's subfolder.
    (tmp_path / "10100").mkdir()
    for manifest in ("10100.manifest.hash", "9e9b9b8d9684be5ca93750f7a3fc2a4c9c04ddaf"):
        (tmp_path / manifest).write_bytes(b"x")
    os.utime(tmp_path / "10100", (1000, 1000))
    os.utime(tmp_path, (1000, 1000))

    assert not files_changed_within(tmp_path, seconds=120)


def test_files_changed_within_spots_a_file_deleted_from_a_subfolder(tmp_path):
    # The launcher deletes temporary patch files as it applies them, leaving no
    # recent file behind - only the folder's own time records the change.
    subfolder = tmp_path / "10100"
    subfolder.mkdir()
    applied = subfolder / "622b.download"
    applied.write_bytes(b"x")
    applied.unlink()
    os.utime(tmp_path, (1000, 1000))

    assert files_changed_within(tmp_path, seconds=120)


def test_files_changed_within_is_false_for_a_missing_folder(tmp_path):
    assert not files_changed_within(tmp_path / "patchdata", seconds=120)
