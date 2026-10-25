"""Posts collected price rows to Meso-Market-Tracker's GraphQL API."""

import sys

import requests

from .config import get_record_price_secret, get_tracker_api_url
from .storage import AVERAGE_SHOWED_0, PRICE_FIELDS, utc_timestamp

RECORD_PRICE_SECRET_HEADER = "x-record-price-secret"

RECORD_PRICE_MUTATION = """
mutation RecordPrice($price: PriceInput!) {
  recordPrice(price: $price)
}
"""

class TrackerUnavailable(Exception):
    """Tracker couldn't take the row right now, so posting it again later may work."""


# What a failed insert can return in place of an id, e.g. str(None).
_PLACEHOLDER_IDS = {"none", "null", "nan", "undefined"}


def build_price_payload(row: dict) -> dict:
    """Raises if the time or any price is missing, rather than send a made-up value.

    The exception is an average the game showed as 0, which is sent as null.
    """
    required = ["datetime", *PRICE_FIELDS]
    if AVERAGE_SHOWED_0 in (row.get("notes") or ""):
        required.remove("average")
    missing = [field for field in required if row.get(field) is None]
    if missing:
        message = (
            "Refusing to post price row to Tracker - missing/unreadable "
            f"field(s): {', '.join(missing)} (would otherwise be sent as a "
            "fabricated value)"
        )
        print(message, file=sys.stderr, flush=True)
        raise ValueError(message)

    price = {"datetime": utc_timestamp(row["datetime"]), "notes": row.get("notes") or ""}
    for field in PRICE_FIELDS:
        price[field] = None if row.get(field) is None else int(row[field])
    return {"query": RECORD_PRICE_MUTATION, "variables": {"price": price}}


def _post(url: str, payload: dict, timeout: float) -> dict:
    headers = {}
    secret = get_record_price_secret()
    if secret:
        headers[RECORD_PRICE_SECRET_HEADER] = secret
    else:
        print(
            "WARNING: no Tracker secret configured "
            "(MESO_TRACKER_RECORD_PRICE_SECRET, e.g. in .env) - posting without one",
            flush=True,
        )
    try:
        response = requests.post(url, json=payload, headers=headers, timeout=timeout)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise TrackerUnavailable(f"Couldn't reach Tracker: {exc}") from exc
    return response.json()


def post_price_row(row: dict, url: str | None = None, timeout: float = 10.0) -> None:
    if url is None:
        url = get_tracker_api_url()
    body = _post(url, build_price_payload(row), timeout)

    # GraphQL reports a rejected mutation as HTTP 200 with the failure in
    # the body, which raise_for_status() can't see.
    errors = body.get("errors")
    if errors:
        message = f"Tracker rejected the price row - GraphQL errors: {errors}"
        print(message, file=sys.stderr, flush=True)
        raise ValueError(message)
    # recordPrice returns the new row's id; an empty or placeholder id
    # means nothing was recorded.
    price_id = body.get("data", {}).get("recordPrice")
    if not price_id or str(price_id).strip().lower() in _PLACEHOLDER_IDS:
        # Seen when Tracker's database is paused, which clears once it's resumed.
        message = f"Tracker did not confirm the price row was recorded - response: {body!r}"
        print(message, file=sys.stderr, flush=True)
        raise TrackerUnavailable(message)
    print(f"Recorded on Tracker as price id={price_id}", flush=True)
