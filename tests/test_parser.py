from PIL import Image

import pytest

from meso_market_collector.parser import _parse_price_text, _prepare_image, find_implausible_prices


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
    ],
)
def test_find_implausible_prices_accepts_real_rows(row):
    assert find_implausible_prices(row) == []


def test_find_implausible_prices_catches_dropped_trailing_digit():
    row = _row(419, (42, 427, 427), (418, 418, 418))

    assert find_implausible_prices(row) == ["buy100M"]


def test_find_implausible_prices_catches_both_sides_at_once():
    row = _row(419, (42, 427, 427), (41, 417, 417))

    assert sorted(find_implausible_prices(row)) == ["buy100M", "sell100M"]


def test_find_implausible_prices_catches_wrong_digit_within_a_side():
    row = _row(424, (472, 427, 427), (420, 420, 420))

    assert find_implausible_prices(row) == ["buy100M"]


def test_find_implausible_prices_catches_misread_average():
    row = _row(41, (420, 420, 420), (417, 417, 417))

    assert find_implausible_prices(row) == ["average"]


def test_find_implausible_prices_ignores_missing_values():
    row = _row(None, (None, 427, 427), (418, 418, None))

    assert find_implausible_prices(row) == []


def test_prepare_image_grayscales_pads_and_upscales_3x():
    prepared = _prepare_image(Image.new("RGB", (65, 20), (120, 130, 140)))

    assert prepared.mode == "L"
    # (65 + 2 * 6) * 3 by (20 + 2 * 6) * 3
    assert prepared.size == (231, 96)


def test_prepare_image_pads_with_the_background_colour():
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
    assert isinstance(result, int)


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
    assert _parse_price_text("37b") is None


def test_ignores_trailing_punctuation_noise():
    assert _parse_price_text("377.") == 377
