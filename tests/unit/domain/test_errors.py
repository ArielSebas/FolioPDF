from __future__ import annotations

import inspect
import typing

import pytest

from domain import errors
from domain.errors import (
    CannotDeleteAllPagesError,
    DomainError,
    EncryptedInsertNotAllowedError,
    ErrorCode,
    FolioError,
    InvalidRangeSyntax,
    InvertedRange,
    LimitExceededError,
    OcrPageError,
    PageOutOfBounds,
)


def _error_classes() -> list[type[FolioError]]:
    return [
        cls
        for _, cls in inspect.getmembers(errors, inspect.isclass)
        if issubclass(cls, DomainError) and cls is not DomainError
    ]


def test_error_codes_are_unique() -> None:
    values = [code.value for code in ErrorCode]
    assert len(values) == len(set(values))


def test_each_error_code_is_used_by_exactly_one_class() -> None:
    probes: dict[ErrorCode, int] = {}
    for cls in _error_classes():
        hints = {k: v for k, v in typing.get_type_hints(cls.__init__).items() if k != "return"}
        instance = cls(*(1 if hint is int else "x" for hint in hints.values()))
        probes[instance.code] = probes.get(instance.code, 0) + 1
    assert set(probes) == set(ErrorCode)
    assert all(count == 1 for count in probes.values())


def test_errors_keep_their_typed_parameters() -> None:
    err = PageOutOfBounds(page=7, total=5)
    assert (err.code, err.page, err.total) == (ErrorCode.PAGE_OUT_OF_BOUNDS, 7, 5)
    assert err.params == {"page": 7, "total": 5}

    assert InvalidRangeSyntax(position=3).params == {"position": 3}
    assert InvertedRange("5-2").params == {"range": "5-2"}
    assert OcrPageError(page=2, cause="timeout").params == {"page": 2, "cause": "timeout"}
    assert LimitExceededError("a.pdf", "páginas", 2000).params == {
        "name": "a.pdf",
        "kind": "páginas",
        "limit": 2000,
    }


def test_errors_without_parameters_have_empty_params() -> None:
    assert CannotDeleteAllPagesError().params == {}


def test_errors_are_exceptions_in_one_hierarchy() -> None:
    with pytest.raises(FolioError) as info:
        raise PageOutOfBounds(page=1, total=0)
    assert isinstance(info.value, DomainError)
    assert info.value.code is ErrorCode.PAGE_OUT_OF_BOUNDS


def test_encrypted_insert_error_keeps_the_file_name_and_has_its_own_code() -> None:
    err = EncryptedInsertNotAllowedError("externo.pdf")
    assert err.code is ErrorCode.INSERT_ENCRYPTED_NOT_ALLOWED
    assert err.params == {"name": "externo.pdf"} and err.name == "externo.pdf"
    assert ErrorCode.INSERT_ENCRYPTED_NOT_ALLOWED is not ErrorCode.MERGE_ENCRYPTED_NOT_ALLOWED
    assert isinstance(err, DomainError)