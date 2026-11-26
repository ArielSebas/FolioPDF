from __future__ import annotations

from domain.ocr_selection import (
    OcrFallback,
    OcrMode,
    OperationKind,
    offered_ocr_fallbacks,
    scanned_pages_in,
    select_pages_for_ocr,
)
from domain.scan_policy import PageClass

T, S, E = PageClass.TEXT, PageClass.SCANNED, PageClass.EMPTY
CLASSES = {4: S, 0: T, 2: E, 1: S, 3: T}


def test_auto_selects_only_scanned_pages_in_order() -> None:
    assert select_pages_for_ocr(OcrMode.AUTO, CLASSES) == [1, 4]


def test_force_ocr_selects_every_page_except_empty() -> None:
    assert select_pages_for_ocr(OcrMode.FORCE_OCR, CLASSES) == [0, 1, 3, 4]


def test_disabled_selects_nothing() -> None:
    assert select_pages_for_ocr(OcrMode.DISABLED, CLASSES) == []


def test_selection_only_considers_the_given_pages() -> None:
    assert select_pages_for_ocr(OcrMode.AUTO, {5: S, 6: T}) == [5]
    assert select_pages_for_ocr(OcrMode.AUTO, {}) == []


def test_word_and_other_operations_offer_continue_without_ocr_and_cancel() -> None:
    both = frozenset({OcrFallback.CONTINUE_WITHOUT_OCR, OcrFallback.CANCEL})
    for operation in OperationKind:
        if operation is not OperationKind.MAKE_SEARCHABLE:
            assert offered_ocr_fallbacks(operation) == both


def test_make_searchable_only_offers_cancel() -> None:
    assert offered_ocr_fallbacks(OperationKind.MAKE_SEARCHABLE) == frozenset({OcrFallback.CANCEL})


def test_keep_as_image_pages_never_receive_ocr_in_auto_mode() -> None:
    assert select_pages_for_ocr(OcrMode.AUTO, CLASSES, frozenset({1})) == [4]
    assert select_pages_for_ocr(OcrMode.AUTO, CLASSES, frozenset({1, 4})) == []


def test_keep_as_image_also_excludes_pages_in_force_ocr_mode() -> None:
    assert select_pages_for_ocr(OcrMode.FORCE_OCR, CLASSES, frozenset({0, 4})) == [1, 3]


def test_keep_as_image_ignores_pages_that_are_not_candidates() -> None:
    assert select_pages_for_ocr(OcrMode.AUTO, CLASSES, frozenset({0, 2, 99})) == [1, 4]
    assert select_pages_for_ocr(OcrMode.DISABLED, CLASSES, frozenset({1})) == []


def test_scanned_pages_in_filters_by_class_and_range() -> None:
    assert scanned_pages_in(CLASSES) == [1, 4]
    assert scanned_pages_in(CLASSES, [0, 1, 2]) == [1]
    assert scanned_pages_in(CLASSES, range(2, 5)) == [4]
    assert scanned_pages_in(CLASSES, []) == []
    assert scanned_pages_in({}, [1, 2]) == []