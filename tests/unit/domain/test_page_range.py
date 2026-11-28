from __future__ import annotations

import pytest

from domain.errors import (
    EmptyRange,
    InvalidRangeSyntax,
    InvalidTotalPages,
    InvertedRange,
    PageOutOfBounds,
)
from domain.page_range import format_page_ranges, format_page_selection, parse_page_ranges


@pytest.mark.parametrize(
    "text,total,expected",
    [
        ("1-3,5", 10, [0, 1, 2, 4]),
        (" 1 - 3 , 5 ", 10, [0, 1, 2, 4]),
        ("\t1\t-\t3\t,\t5\t", 10, [0, 1, 2, 4]),
        ("1-4,3-6,5", 10, [0, 1, 2, 3, 4, 5]),
        ("5,1,3", 10, [0, 2, 4]),
        ("2,2,2", 5, [1]),
        ("3-3", 5, [2]),
        ("007", 10, [6]),
        ("1-100000", 100_000, list(range(100_000))),
    ],
)
def test_valid_ranges(text: str, total: int, expected: list[int]) -> None:
    assert parse_page_ranges(text, total) == expected


def test_inverted_range_reports_the_range_without_spaces() -> None:
    with pytest.raises(InvertedRange) as info:
        parse_page_ranges("1, 5 - 2", 10)
    assert info.value.range_text == "5-2"
    assert info.value.params == {"range": "5-2"}


@pytest.mark.parametrize(
    "text,total,page",
    [("0", 10, 0), ("11", 10, 11), ("1-11", 10, 11), ("0-3", 10, 0), ("1,2,99", 10, 99)],
)
def test_page_out_of_bounds_reports_page_and_total(text: str, total: int, page: int) -> None:
    with pytest.raises(PageOutOfBounds) as info:
        parse_page_ranges(text, total)
    assert (info.value.page, info.value.total) == (page, total)


@pytest.mark.parametrize("text", ["", " ", "   ", "\t", " \t \t"])
def test_empty_text_is_rejected(text: str) -> None:
    with pytest.raises(EmptyRange):
        parse_page_ranges(text, 10)


@pytest.mark.parametrize(
    "text,position",
    [
        ("1-", 2),
        ("1,", 2),
        ("1 - ", 3),
        (",3", 1),
        ("-3", 1),
        ("1--3", 3),
        ("1,,3", 3),
        ("1-2-3", 4),
        ("1 2", 3),
        ("a", 1),
        ("1-3x", 4),
        ("1.5", 2),
        ("1;2", 2),
        ("1\n2", 2),
        ("²", 1),
        ("٣", 1),
    ],
)
def test_syntax_errors_report_one_based_position(text: str, position: int) -> None:
    with pytest.raises(InvalidRangeSyntax) as info:
        parse_page_ranges(text, 10)
    assert info.value.position == position


@pytest.mark.parametrize("total", [0, -1, 100_001])
def test_invalid_total_is_rejected(total: int) -> None:
    with pytest.raises(InvalidTotalPages) as info:
        parse_page_ranges("1", total)
    assert info.value.total == total


def test_invalid_total_takes_precedence_over_the_text() -> None:
    with pytest.raises(InvalidTotalPages):
        parse_page_ranges("", 0)


def test_syntax_is_checked_before_bounds() -> None:
    with pytest.raises(InvalidRangeSyntax) as info:
        parse_page_ranges("99,x", 10)
    assert info.value.position == 4


def test_text_of_exactly_1000_characters_is_accepted() -> None:
    text = "1" + " " * 998 + "2"
    assert len(text) == 1000
    with pytest.raises(InvalidRangeSyntax):  # "1 2" no es sintaxis válida
        parse_page_ranges(text, 10)
    text = "1," + " " * 997 + "2"
    assert len(text) == 1000
    assert parse_page_ranges(text, 10) == [0, 1]


def test_text_longer_than_1000_characters_is_rejected_at_position_1001() -> None:
    text = "1," + " " * 998 + "2"
    assert len(text) == 1001
    with pytest.raises(InvalidRangeSyntax) as info:
        parse_page_ranges(text, 10)
    assert info.value.position == 1001


def test_syntax_error_before_the_limit_wins_over_the_length() -> None:
    with pytest.raises(InvalidRangeSyntax) as info:
        parse_page_ranges("1,x" + " " * 1100, 10)
    assert info.value.position == 3


def test_parse_does_not_return_partial_results_on_error() -> None:
    with pytest.raises(PageOutOfBounds):
        parse_page_ranges("1-3,50", 10)


@pytest.mark.parametrize(
    "indices,total,expected",
    [
        ([0, 1, 2, 4], 10, "1-3,5"),
        ([0], 10, "1"),
        ([0, 1], 10, "1-2"),
        ([0, 2, 4], 10, "1,3,5"),
        ([0, 1, 3, 4, 5, 9], 10, "1-2,4-6,10"),
        ([], 10, ""),
        ([4, 0, 1, 1], 10, "1-2,5"),
        (list(range(100_000)), 100_000, "1-100000"),
    ],
)
def test_format_examples(indices: list[int], total: int, expected: str) -> None:
    assert format_page_ranges(indices, total) == expected


def test_format_rejects_out_of_bounds_indices_and_invalid_total() -> None:
    with pytest.raises(PageOutOfBounds):
        format_page_ranges([0, 10], 10)
    with pytest.raises(PageOutOfBounds):
        format_page_ranges([-1], 10)
    with pytest.raises(InvalidTotalPages):
        format_page_ranges([0], 0)


def test_format_then_parse_round_trip_example() -> None:
    indices = [0, 1, 2, 4, 7, 8]
    assert parse_page_ranges(format_page_ranges(indices, 10), 10) == indices


@pytest.mark.parametrize(
    ("indices", "expected"),
    [
        ([], ""),
        ([0], "1"),
        ([0, 1, 2, 4, 5], "1-3, 5-6"),
        ([5, 4, 2, 1, 0, 1], "1-3, 5-6"),
        ([0, 2, 4], "1, 3, 5"),
        ([9], "10"),
    ],
)
def test_format_page_selection_is_compact_and_readable(indices: list[int], expected: str) -> None:
    assert format_page_selection(indices, 10) == expected


def test_format_page_selection_round_trips_through_parse() -> None:
    indices = [0, 1, 2, 4, 5, 8]
    assert parse_page_ranges(format_page_selection(indices, 10), 10) == indices


def test_format_page_selection_rejects_out_of_bounds_indices() -> None:
    with pytest.raises(PageOutOfBounds):
        format_page_selection([10], 10)
