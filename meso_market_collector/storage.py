"""Append-only CSV storage for collected price points, plus raw snapshots."""

import csv
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image

from .config import CSV_PATH, DATA_DIR, UNPOSTED_PATH

# Captures the timestamp from save_snapshot's "<item>_<timestamp>.png".
_SNAPSHOT_TIMESTAMP_RE = re.compile(r"_(\d{8}T\d{12})\.png$")

FAILURE_SNAPSHOT_PREFIX = "timeout_"

# Crops from a row flagged as a possible misread. Kept as long as failure
# screenshots: the crop is the only way to see what OCR got wrong.
SUSPECT_SNAPSHOT_PREFIX = "suspect_"

# Named as in Tracker's PriceInput, so a row is posted as-is.
PRICE_FIELDS = ["average", "buy100M", "buy1B", "buy10B", "sell100M", "sell1B", "sell10B"]
PRICE_ROW_FIELDNAMES = ["datetime", *PRICE_FIELDS, "notes"]


def utc_timestamp(collected_at: datetime | None) -> str:
    """A row's `datetime` as the UTC text stored in the CSV and sent to Tracker."""
    if collected_at is None:
        raise ValueError("Row has no datetime (collection time)")
    if collected_at.tzinfo is None:
        raise ValueError("A row's datetime must be timezone-aware")
    return collected_at.astimezone(timezone.utc).isoformat()


def append_price_row(row: dict, csv_path: Path = CSV_PATH) -> None:
    line = {**row, "datetime": utc_timestamp(row.get("datetime")), "notes": row.get("notes") or ""}

    csv_path.parent.mkdir(parents=True, exist_ok=True)
    is_new = not csv_path.exists()
    with open(csv_path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=PRICE_ROW_FIELDNAMES)
        if is_new:
            writer.writeheader()
        writer.writerow(line)


def save_unposted_rows(rows: list[dict], path: Path = UNPOSTED_PATH) -> None:
    if not rows:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    # Written beside the queue and swapped in, so an interrupted write (e.g.
    # power loss) leaves the previous queue rather than an unreadable file.
    temp = path.with_suffix(".tmp")
    temp.write_text(
        json.dumps([{**row, "datetime": utc_timestamp(row.get("datetime"))} for row in rows], indent=1),
        encoding="utf-8",
    )
    temp.replace(path)


def load_unposted_rows(path: Path = UNPOSTED_PATH) -> list[dict]:
    if not path.exists():
        return []
    rows = json.loads(path.read_text(encoding="utf-8"))
    return [{**row, "datetime": datetime.fromisoformat(row["datetime"])} for row in rows]


def save_snapshot(item: str, image: Image.Image, snapshot_dir: Path = DATA_DIR / "snapshots") -> Path:
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    path = snapshot_dir / f"{item}_{timestamp}.png"
    image.save(path)
    return path


def clear_old_snapshots(
    max_age_days: float,
    snapshot_dir: Path = DATA_DIR / "snapshots",
    now: datetime | None = None,
    failure_max_age_days: float | None = None,
) -> list[Path]:
    """Age comes from the filename's timestamp: a copy or backup can reset file mtime."""
    if now is None:
        now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=max_age_days)
    failure_cutoff = cutoff if failure_max_age_days is None else now - timedelta(days=failure_max_age_days)

    deleted: list[Path] = []
    if not snapshot_dir.exists():
        return deleted
    for path in sorted(snapshot_dir.glob("*.png")):
        match = _SNAPSHOT_TIMESTAMP_RE.search(path.name)
        if not match:
            continue
        taken_at = datetime.strptime(match.group(1), "%Y%m%dT%H%M%S%f").replace(tzinfo=timezone.utc)
        kept_longer = path.name.startswith((FAILURE_SNAPSHOT_PREFIX, SUSPECT_SNAPSHOT_PREFIX))
        if taken_at < (failure_cutoff if kept_longer else cutoff):
            path.unlink()
            deleted.append(path)
    return deleted


def mark_snapshots_suspect(paths: list[Path]) -> list[Path]:
    return [path.rename(path.with_name(SUSPECT_SNAPSHOT_PREFIX + path.name)) for path in paths]


def files_changed_within(directory: Path, seconds: float, now: float | None = None) -> bool:
    if not directory.exists():
        return False
    cutoff = (time.time() if now is None else now) - seconds
    # Folders count too: a file being created or deleted changes its folder's
    # time, while writing into an existing file only changes the file's. Files
    # directly in `directory` don't: the open launcher rewrites its manifest
    # there without any update running.
    paths = [directory, *(path for path in directory.rglob("*") if path.parent != directory or path.is_dir())]
    return any(path.stat().st_mtime >= cutoff for path in paths)
