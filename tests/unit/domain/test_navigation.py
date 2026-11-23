from __future__ import annotations

import pytest

from domain.errors import ErrorCode, InvalidPageInputError, InvalidTotalPages
from domain.navigation import clamp_page, parse_page_input


@pytest.mark.parametrize(
    "page,total,expected",
    [(1, 10, 1), (10, 10, 10), (5, 10, 5), (0, 10, 1), (-3, 10, 1), (11, 10, 10), (99, 1, 1)],
)
def test_clamp_page(page: int, total: int, expected: int) -> None:
    assert clamp_page(page, total) == expected


def test_previous_on_the_first_page_and_next_on_the_last_keep_the_page() -> None:
    assert clamp_page(1 - 1, 10) == 1
    assert clamp_page(10 + 1, 10) == 10


def test_clamp_page_rejects_a_document_without_pages() -> None:
    with pytest.raises(InvalidTotalPages):
        clamp_page(1, 0)


@pytest.mark.parametrize(
    "text,expected",
    [("1", 1), ("10", 10), ("5", 5), (" 7 ", 7), ("\t3\t", 3), ("007", 7)],
)
def test_valid_page_input(text: str, expected: int) -> None:
    assert parse_page_input(text, 10) == expected


@pytest.mark.parametrize(
    "text",
    ["0", "11", "-1", "", "  ", "abc", "1.5", "1,5", "+3", "1 2", "٣", "²", "1e1", "99999999999999999999999"],
)
def test_invalid_page_input_reports_the_valid_range(text: str) -> None:
    with pytest.raises(InvalidPageInputError) as info:
        parse_page_input(text, 10)
    assert info.value.code is ErrorCode.INVALID_PAGE_INPUT
    assert info.value.params == {"minimum": 1, "maximum": 10}


def test_page_zero_and_total_plus_one_are_rejected() -> None:
    with pytest.raises(InvalidPageInputError):
        parse_page_input("0", 25)
    with pytest.raises(InvalidPageInputError):
        parse_page_input("26", 25)
    assert parse_page_input("25", 25) == 25


def test_parse_rejects_a_document_without_pages() -> None:
    with pytest.raises(InvalidTotalPages):
        parse_page_input("1", 0)