"""Reglas puras de contraseñas y permisos de PDF, y errores que nunca llevan la contraseña."""
from __future__ import annotations

import copy
import pickle
from pathlib import Path

import pytest

from application.messages_es import MessageCatalog
from domain.errors import (
    ErrorCode,
    PasswordEmptyError,
    PasswordMismatchError,
    PasswordTooLongError,
    PdfNotProtectedError,
    WrongPasswordError,
)
from domain.security import (
    MAX_PASSWORD_LENGTH,
    WEAK_PASSWORD_LENGTH,
    Password,
    PasswordStrength,
    PdfPermissions,
    ProtectPdfOptions,
    ProtectPdfResult,
    UnlockPdfResult,
    check_new_password,
    password_strength,
    validate_new_password,
)

CATALOG = MessageCatalog()
SECRET = "Mi-clave-ultra-secreta-9137"


# --- Password ---------------------------------------------------------------------------------


def test_password_never_shows_its_text() -> None:
    password = Password(SECRET)
    assert password.reveal() == SECRET
    for shown in (repr(password), str(password), f"{password}", f"{password!r}", "%s" % password):
        assert SECRET not in shown
    assert "{:>20}".format(password) == "Password(***)"


def test_password_cannot_be_serialized_or_used_as_a_key() -> None:
    password = Password(SECRET)
    with pytest.raises(TypeError):
        pickle.dumps(password)
    with pytest.raises(TypeError):
        copy.deepcopy(password)
    with pytest.raises(TypeError):
        hash(password)


def test_password_equality_compares_text_and_type() -> None:
    assert Password("a") == Password("a")
    assert Password("a") != Password("b")
    assert Password("a") != "a"


def test_password_must_be_text() -> None:
    with pytest.raises(TypeError) as info:
        Password(1234)  # type: ignore[arg-type]
    assert "1234" not in str(info.value)


# --- Contraseña nueva --------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["", " ", "     ", "\t", " \n "])
def test_blank_passwords_are_rejected(text: str) -> None:
    with pytest.raises(PasswordEmptyError):
        check_new_password(text)
    with pytest.raises(PasswordEmptyError):
        validate_new_password(text, text)


def test_a_password_over_the_limit_is_rejected_and_the_limit_itself_is_fine() -> None:
    check_new_password("x" * MAX_PASSWORD_LENGTH)
    with pytest.raises(PasswordTooLongError) as info:
        check_new_password("x" * (MAX_PASSWORD_LENGTH + 1))
    assert info.value.params == {"maximum": MAX_PASSWORD_LENGTH}


def test_the_confirmation_must_match_exactly() -> None:
    assert validate_new_password(SECRET, SECRET).reveal() == SECRET
    for wrong in ("", SECRET.upper(), SECRET + " ", SECRET[:-1]):
        with pytest.raises(PasswordMismatchError):
            validate_new_password(SECRET, wrong)


def test_short_or_simple_passwords_are_accepted_but_flagged_as_weak() -> None:
    for text in ("a", "1234", "abcdefg", "aaaaaaaaaaaa"):
        assert validate_new_password(text, text).reveal() == text
        assert password_strength(text) is PasswordStrength.WEAK


def test_strength_levels() -> None:
    assert password_strength("a" * (WEAK_PASSWORD_LENGTH - 1)) is PasswordStrength.WEAK
    assert password_strength("abcdefgh") is PasswordStrength.WEAK  # un solo tipo de carácter
    assert password_strength("Abcdefg1") is PasswordStrength.FAIR
    assert password_strength("una frase larga de palabras") is PasswordStrength.FAIR
    assert password_strength("Abcdefgh1234!") is PasswordStrength.STRONG


def test_validation_order_is_empty_then_length_then_confirmation() -> None:
    with pytest.raises(PasswordEmptyError):
        validate_new_password("  ", "otra")
    with pytest.raises(PasswordTooLongError):
        validate_new_password("x" * 50, "otra")
    with pytest.raises(PasswordMismatchError):
        validate_new_password("x", "y")


# --- Opciones y permisos -----------------------------------------------------------------------


def test_permissions_default_to_everything_allowed() -> None:
    options = ProtectPdfOptions.create(SECRET, SECRET)
    assert options.permissions == PdfPermissions(allow_print=True, allow_copy=True)
    restricted = ProtectPdfOptions.create(SECRET, SECRET, allow_print=False, allow_copy=False)
    assert restricted.permissions == PdfPermissions(False, False)


def test_options_are_immutable_and_validate_on_construction() -> None:
    options = ProtectPdfOptions.create(SECRET, SECRET)
    with pytest.raises(AttributeError):
        options.permissions = PdfPermissions(False, False)  # type: ignore[misc]
    with pytest.raises(PasswordEmptyError):
        ProtectPdfOptions(Password("   "))
    with pytest.raises(PasswordTooLongError):
        ProtectPdfOptions(Password("x" * 41))
    with pytest.raises(TypeError):
        ProtectPdfOptions(SECRET)  # type: ignore[arg-type]


def test_options_and_results_do_not_leak_the_password() -> None:
    options = ProtectPdfOptions.create(SECRET, SECRET)
    result = ProtectPdfResult(Path("C:/docs/a_protegido.pdf"), 3, options.permissions)
    for shown in (repr(options), str(options), repr(result), f"{options}"):
        assert SECRET not in shown


def test_results_reject_negative_page_counts() -> None:
    with pytest.raises(ValueError):
        ProtectPdfResult(Path("a.pdf"), -1, PdfPermissions())
    with pytest.raises(ValueError):
        UnlockPdfResult(Path("a.pdf"), -1)
    assert UnlockPdfResult(Path("a.pdf"), 0).pages_processed == 0


# --- Errores -----------------------------------------------------------------------------------


def test_errors_carry_codes_and_no_secrets() -> None:
    errors = [
        PasswordEmptyError(),
        PasswordTooLongError(MAX_PASSWORD_LENGTH),
        PasswordMismatchError(),
        WrongPasswordError(),
        PdfNotProtectedError("informe.pdf"),
    ]
    assert [error.code for error in errors] == [
        ErrorCode.PASSWORD_EMPTY,
        ErrorCode.PASSWORD_TOO_LONG,
        ErrorCode.PASSWORD_MISMATCH,
        ErrorCode.PASSWORD_WRONG,
        ErrorCode.PDF_NOT_PROTECTED,
    ]
    assert WrongPasswordError().params == {} and PdfNotProtectedError("a.pdf").params == {"name": "a.pdf"}
    with pytest.raises(PasswordMismatchError) as info:
        validate_new_password(SECRET, SECRET + "x")
    assert SECRET not in repr(info.value) + str(info.value) + repr(info.value.params)


def test_the_spanish_messages_are_exact_and_human() -> None:
    assert CATALOG.message_for(WrongPasswordError()) == (
        "Contraseña incorrecta. Verifica mayúsculas y vuelve a intentarlo."
    )
    assert CATALOG.message_for(PdfNotProtectedError("a.pdf")).startswith("Este PDF no tiene contraseña")
    assert "40" in CATALOG.message_for(PasswordTooLongError(40))
    for error in (PasswordEmptyError(), PasswordMismatchError()):
        text = CATALOG.message_for(error)
        assert text and "Error" not in text and error.code.value not in text
