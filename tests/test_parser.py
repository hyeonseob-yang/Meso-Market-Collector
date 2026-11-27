"""Tesseract is faked here, so these tests can't show how accurately it reads
the digits. That's checked in live runs."""
from types import SimpleNamespace

from PIL import Image

import pytest

from meso_market_collector import parser
from meso_market_collector.parser import _parse_price_text, _prepare_image, find_implausible_prices, parse_price


def _row(average, buy, sell):
    return {
        "average": average,
        "buy100M": buy[0],
        "buy1B": buy[1],
        "buy10B": buy[2],
        "sell100M": sell[0],
        "sell1B": sell[1],
        "sell10B": sell[2],
    }


@pytest.mark.parametrize(
    "row",
    [
        _row(428, (432, 432, 432), (425, 425, 425)),
        _row(424, (425, 425, 430), (423, 423, 423)),
        _row(427, (430, 430, 430), (428, 422, 422)),
        _row(488, (480, 480, 480), (413, 413, 413)),  # 16% buy/sell gap
        _row(408, (417, 417, 417), (416, 416, 416)),  # average 8 under every price, the furthest seen
    ],
)
def test_find_implausible_prices_accepts_real_rows(row):
    assert find_implausible_prices(row) == []


def test_find_implausible_prices_catches_dropped_trailing_digit():
    # Tracker id 52: Buy 100M showed 427, OCR dropped the 7.
    row = _row(419, (42, 427, 427), (418, 418, 418))

    assert find_implausible_prices(row) == ["buy100M"]


def test_find_implausible_prices_catches_both_sides_at_once():
    # Tracker id 55: both 100M boxes lost their trailing 7.
    row = _row(419, (42, 427, 427), (41, 417, 417))

    assert sorted(find_implausible_prices(row)) == ["buy100M", "sell100M"]


def test_find_implausible_prices_catches_wrong_digit_within_a_side():
    # Three digits, so the digit-count rule can't see it - but 472 is
    # more than 10% off its side's other tiers.
    row = _row(424, (472, 427, 427), (420, 420, 420))

    assert find_implausible_prices(row) == ["buy100M"]


def test_find_implausible_prices_catches_misread_average():
    row = _row(41, (420, 420, 420), (417, 417, 417))

    assert find_implausible_prices(row) == ["average"]


def test_find_implausible_prices_catches_an_average_above_every_buy_and_sell_price():
    # Tracker id 1003: the average showed 406, OCR read the 0 as a 6.
    row = _row(466, (410, 420, 420), (392, 392, 390))

    assert find_implausible_prices(row) == ["average"]


def test_find_implausible_prices_catches_an_average_below_every_buy_and_sell_price():
    row = _row(346, (410, 420, 420), (392, 392, 390))

    assert find_implausible_prices(row) == ["average"]


def test_find_implausible_prices_judges_the_average_only_against_prices_that_look_right():
    # The misread 42 mustn't stretch the range enough to let a bad average through.
    row = _row(466, (42, 420, 420), (392, 392, 390))

    assert sorted(find_implausible_prices(row)) == ["average", "buy100M"]


@pytest.mark.parametrize(
    "buy",
    [
        pytest.param((None, None, None), id="unreadable"),
        pytest.param((48, 48, 48), id="all_misread"),
    ],
)
def test_find_implausible_prices_leaves_the_average_unjudged_without_a_good_price_on_each_side(buy):
    # The average sits between the sides, so the sell prices alone would put
    # this correct 470 outside the range.
    row = _row(470, buy, (413, 413, 413))

    assert "average" not in find_implausible_prices(row)


def test_find_implausible_prices_ignores_missing_values():
    row = _row(None, (None, 427, 427), (418, 418, None))

    assert find_implausible_prices(row) == []


def test_find_implausible_prices_accepts_an_average_of_0():
    # The game shows 0 when it has no average to give.
    row = _row(0, (427, 427, 427), (418, 418, 418))

    assert find_implausible_prices(row) == []


def test_find_implausible_prices_still_flags_a_buy_or_sell_of_0():
    row = _row(420, (0, 427, 427), (418, 418, 418))

    assert find_implausible_prices(row) == ["buy100M"]


def test_find_implausible_prices_handles_a_side_with_no_readings():
    row = _row(400, (None, None, None), (398, 398, 450))

    assert find_implausible_prices(row) == ["sell10B"]


def test_find_implausible_prices_has_nothing_to_flag_when_nothing_was_read():
    assert find_implausible_prices(_row(None, (None, None, None), (None, None, None))) == []


def test_parse_price_gives_none_without_tesseract(monkeypatch):
    monkeypatch.setattr(parser, "pytesseract", None)

    assert parse_price(Image.new("RGB", (65, 20))) is None


def test_parse_price_reads_the_prepared_image(monkeypatch):
    seen = []

    def image_to_string(image, config):
        seen.append(image.size)
        return " 1,234\n"

    monkeypatch.setattr(parser, "pytesseract", SimpleNamespace(image_to_string=image_to_string))

    assert parse_price(Image.new("RGB", (65, 20))) == 1234
    assert seen == [(231, 96)]  # padded and upscaled before OCR


def test_prepare_image_grayscales_pads_and_upscales_3x():
    prepared = _prepare_image(Image.new("RGB", (65, 20), (120, 130, 140)))

    assert prepared.mode == "L"  # grayscale
    # 6px of padding on every side, then 3x: (65 + 12) * 3 by (20 + 12) * 3
    assert prepared.size == (231, 96)


def test_prepare_image_pads_with_the_background_colour():
    """Text touching the crop's edge gets clear space around it, in the
    box's own background shade (so the padding doesn't read as a border)."""
    image = Image.new("L", (65, 20), 200)
    for x in range(20, 40):
        image.putpixel((x, 0), 60)  # dark "text" touching the top edge

    prepared = _prepare_image(image)

    assert prepared.getpixel((0, 0)) == 200
    assert prepared.getpixel((prepared.width // 2, 3)) == 200
    assert prepared.getpixel(((6 + 30) * 3, 6 * 3 + 1)) < 120  # the text, below the padding


def test_parses_plain_digits():
    result = _parse_price_text("377")
    assert result == 377
    assert isinstance(result, int)  # not 377.0 - meso prices are whole numbers


def test_strips_surrounding_whitespace_and_newlines():
    assert _parse_price_text("  377\n") == 377


def test_strips_thousands_separator_commas():
    assert _parse_price_text("1,234") == 1234
    assert _parse_price_text("12,345,678") == 12345678


def test_returns_none_for_empty_string():
    assert _parse_price_text("") is None


def test_returns_none_for_whitespace_only():
    assert _parse_price_text("   \n  ") is None


def test_returns_none_for_non_numeric_garbage():
    assert _parse_price_text("abc") is None


def test_returns_none_for_mixed_garbage():
    # OCR noise that isn't cleanly a number shouldn't be guessed at -
    # better to fall back to the saved snapshot than record a wrong price.
    assert _parse_price_text("37b") is None


def test_ignores_trailing_punctuation_noise():
    assert _parse_price_text("377.") == 377
