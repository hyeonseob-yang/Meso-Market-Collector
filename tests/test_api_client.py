from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
import requests

from meso_market_collector.api_client import (
    RECORD_PRICE_MUTATION,
    TrackerUnavailable,
    build_price_payload,
    post_price_row,
)
from meso_market_collector.storage import AVERAGE_SHOWED_0

PRICES = {
    "average": 310,
    "buy100M": 313,
    "buy1B": 313,
    "buy10B": 313,
    "sell100M": 311,
    "sell1B": 311,
    "sell10B": 307,
}
COMPLETE_ROW = {"datetime": datetime(2026, 10, 1, 6, 19, 51, tzinfo=timezone.utc), **PRICES}


@pytest.fixture(autouse=True)
def no_secret(monkeypatch):
    # Never read this machine's real .env file or environment variable.
    monkeypatch.setattr("meso_market_collector.api_client.get_record_price_secret", lambda: None)


def test_build_price_payload_wraps_the_row_in_the_record_price_mutation():
    payload = build_price_payload(COMPLETE_ROW)

    assert payload == {
        "query": RECORD_PRICE_MUTATION,
        "variables": {"price": {**PRICES, "datetime": "2026-10-01T06:19:51+00:00", "notes": ""}},
    }


def test_build_price_payload_sends_ints_not_floats():
    row = {**COMPLETE_ROW, **{field: float(value) for field, value in PRICES.items()}}

    price = build_price_payload(row)["variables"]["price"]

    assert {field: (type(price[field]), price[field]) for field in PRICES} == {
        field: (int, value) for field, value in PRICES.items()
    }


@patch("meso_market_collector.api_client.requests.post")
def test_a_row_cannot_be_built_or_posted_without_its_collection_time(mock_post):
    row = dict(PRICES)

    with pytest.raises(ValueError, match="datetime"):
        build_price_payload(row)
    with pytest.raises(ValueError, match="datetime"):
        post_price_row(row, url="https://tracker.example/graphql")

    assert mock_post.call_count == 0


def test_build_price_payload_sends_the_collection_time_in_utc():
    row = {**COMPLETE_ROW, "datetime": datetime(2026, 9, 30, 23, 19, 51, tzinfo=timezone(timedelta(hours=-7)))}

    payload = build_price_payload(row)

    assert payload["variables"]["price"]["datetime"] == "2026-10-01T06:19:51+00:00"


def test_build_price_payload_rejects_a_collection_time_without_a_time_zone():
    row = {**COMPLETE_ROW, "datetime": datetime(2026, 9, 30, 23, 19, 51)}

    with pytest.raises(ValueError, match="timezone-aware"):
        build_price_payload(row)


def test_build_price_payload_raises_on_missing_price(capsys):
    # A `None` price (ScreenActions.record_prices' value when OCR couldn't
    # read a box) must never silently become a fabricated 0 sent to Tracker.
    row = dict(COMPLETE_ROW, **{"buy100M": None})

    with pytest.raises(ValueError, match="buy100M"):
        build_price_payload(row)

    assert "buy100M" in capsys.readouterr().err


def test_build_price_payload_raises_on_missing_price_key():
    # Same as an explicit None - a column absent from the row entirely
    # (e.g. a routine.json authoring gap) is just as unreadable.
    row = {k: v for k, v in COMPLETE_ROW.items() if k != "sell10B"}

    with pytest.raises(ValueError, match="sell10B"):
        build_price_payload(row)


def test_build_price_payload_sends_null_when_the_game_showed_an_average_of_0():
    row = dict(COMPLETE_ROW, average=None, notes=f"manual; {AVERAGE_SHOWED_0}")

    price = build_price_payload(row)["variables"]["price"]

    assert price["average"] is None
    assert {field: price[field] for field in PRICES if field != "average"} == {
        field: value for field, value in PRICES.items() if field != "average"
    }


def test_build_price_payload_refuses_an_unreadable_average():
    row = dict(COMPLETE_ROW, average=None)

    with pytest.raises(ValueError, match="average"):
        build_price_payload(row)


def test_build_price_payload_reports_all_missing_fields_at_once():
    row = {"average": 377}

    with pytest.raises(ValueError) as exc_info:
        build_price_payload(row)

    message = str(exc_info.value)
    for field in COMPLETE_ROW.keys() - {"average"}:
        assert field in message


def test_build_price_payload_passes_through_notes():
    row = dict(COMPLETE_ROW, notes="Fluctuating rapidly")

    payload = build_price_payload(row)

    assert payload["variables"]["price"]["notes"] == "Fluctuating rapidly"


def test_build_price_payload_defaults_notes_to_empty_string():
    payload = build_price_payload(COMPLETE_ROW)

    assert payload["variables"]["price"]["notes"] == ""


def _fake_response(body, raise_for_status_error=None):
    response = MagicMock()
    response.json.return_value = body
    response.raise_for_status.side_effect = raise_for_status_error
    return response


@patch("meso_market_collector.api_client.requests.post")
def test_post_price_row_sends_secret_header_when_configured(mock_post, monkeypatch, capsys):
    monkeypatch.setattr("meso_market_collector.api_client.get_record_price_secret", lambda: "s3cret")
    mock_post.return_value = _fake_response({"data": {"recordPrice": "42"}})

    post_price_row(COMPLETE_ROW, url="https://tracker.example/graphql")

    assert mock_post.call_args.kwargs["headers"] == {"x-record-price-secret": "s3cret"}
    out = capsys.readouterr()
    assert "s3cret" not in out.out + out.err  # never logged


@patch("meso_market_collector.api_client.requests.post")
def test_post_price_row_posts_without_header_and_warns_when_no_secret(mock_post, capsys):
    mock_post.return_value = _fake_response({"data": {"recordPrice": "42"}})

    post_price_row(COMPLETE_ROW, url="https://tracker.example/graphql")

    assert mock_post.call_args.kwargs["headers"] == {}
    assert "no Tracker secret configured" in capsys.readouterr().out


@patch("meso_market_collector.api_client.requests.post")
def test_post_price_row_succeeds_when_recordPrice_returns_an_id(mock_post, capsys):
    mock_post.return_value = _fake_response({"data": {"recordPrice": "42"}})

    post_price_row(COMPLETE_ROW, url="https://tracker.example/graphql")  # must not raise

    args, kwargs = mock_post.call_args
    assert args[0] == "https://tracker.example/graphql"
    assert kwargs["json"]["variables"]["price"]["average"] == COMPLETE_ROW["average"]
    assert "42" in capsys.readouterr().out


UNKNOWN_DATETIME_FIELD = {
    "errors": [{"message": "Field 'datetime' is not defined by type 'PriceInput'."}],
    "data": None,
}


@patch("meso_market_collector.api_client.requests.post")
def test_post_price_row_posts_to_the_configured_address_by_default(mock_post, monkeypatch):
    monkeypatch.setattr(
        "meso_market_collector.api_client.get_tracker_api_url", lambda: "https://configured.example/graphql"
    )
    mock_post.return_value = _fake_response({"data": {"recordPrice": "42"}})

    post_price_row(COMPLETE_ROW)

    assert mock_post.call_args.args[0] == "https://configured.example/graphql"


@patch("meso_market_collector.api_client.requests.post")
def test_post_price_row_sends_the_rows_collection_time(mock_post):
    mock_post.return_value = _fake_response({"data": {"recordPrice": "42"}})

    post_price_row(COMPLETE_ROW, url="https://tracker.example/graphql")

    assert mock_post.call_count == 1
    sent = mock_post.call_args.kwargs["json"]["variables"]["price"]
    assert sent["datetime"] == "2026-10-01T06:19:51+00:00"


@patch("meso_market_collector.api_client.requests.post")
def test_post_price_row_raises_when_tracker_rejects_the_datetime(mock_post):
    mock_post.return_value = _fake_response(UNKNOWN_DATETIME_FIELD)

    with pytest.raises(ValueError, match="datetime"):
        post_price_row(COMPLETE_ROW, url="https://tracker.example/graphql")

    assert mock_post.call_count == 1


@patch("meso_market_collector.api_client.requests.post")
def test_post_price_row_raises_on_graphql_errors(mock_post, capsys):
    # HTTP 200 (raise_for_status doesn't fire) but the body carries a
    # GraphQL-level error.
    mock_post.return_value = _fake_response(
        {"errors": [{"message": "average must be a positive integer"}], "data": None}
    )

    with pytest.raises(ValueError, match="average must be a positive integer"):
        post_price_row(COMPLETE_ROW, url="https://tracker.example/graphql")

    assert "average must be a positive integer" in capsys.readouterr().err


@patch("meso_market_collector.api_client.requests.post")
def test_post_price_row_raises_when_recordPrice_id_is_empty(mock_post):
    # No `errors`, but the mutation didn't actually return an id either -
    # still shouldn't be treated as a successful write.
    mock_post.return_value = _fake_response({"data": {"recordPrice": ""}})

    with pytest.raises(TrackerUnavailable, match="did not confirm"):
        post_price_row(COMPLETE_ROW, url="https://tracker.example/graphql")


@patch("meso_market_collector.api_client.requests.post")
def test_post_price_row_raises_when_data_missing_entirely(mock_post):
    mock_post.return_value = _fake_response({})

    with pytest.raises(TrackerUnavailable, match="did not confirm"):
        post_price_row(COMPLETE_ROW, url="https://tracker.example/graphql")


@patch("meso_market_collector.api_client.requests.post")
@pytest.mark.parametrize("placeholder", ["None", "null", "NaN", "undefined", "  none  "])
def test_post_price_row_raises_on_placeholder_id(mock_post, placeholder):
    # An insert that returned `None` comes back as the string "None" -
    # non-empty, so a bare truthiness check would pass it. Covers case and
    # surrounding whitespace too.
    mock_post.return_value = _fake_response({"data": {"recordPrice": placeholder}})

    with pytest.raises(TrackerUnavailable, match="did not confirm"):
        post_price_row(COMPLETE_ROW, url="https://tracker.example/graphql")


@patch("meso_market_collector.api_client.requests.post")
def test_post_price_row_reports_http_level_errors_as_unavailable(mock_post):
    mock_post.return_value = _fake_response(
        {"unreachable": "body should never be read"},
        raise_for_status_error=requests.HTTPError("500 Server Error"),
    )

    with pytest.raises(TrackerUnavailable, match="500 Server Error"):
        post_price_row(COMPLETE_ROW, url="https://tracker.example/graphql")


@patch("meso_market_collector.api_client.requests.post")
def test_post_price_row_reports_no_connection_as_unavailable(mock_post):
    mock_post.side_effect = requests.ConnectionError("Name or service not known")

    with pytest.raises(TrackerUnavailable, match="Name or service not known"):
        post_price_row(COMPLETE_ROW, url="https://tracker.example/graphql")


@patch("meso_market_collector.api_client.requests.post")
def test_a_rejected_row_is_not_reported_as_unavailable(mock_post):
    mock_post.return_value = _fake_response({"errors": [{"message": "average must be a positive integer"}]})

    with pytest.raises(ValueError) as exc_info:
        post_price_row(COMPLETE_ROW, url="https://tracker.example/graphql")

    assert not isinstance(exc_info.value, TrackerUnavailable)
