"""Propiedades de las contraseñas de PDF: validación y ausencia de fugas."""
from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from domain.errors import (
    FolioError,
    PasswordEmptyError,
    PasswordMismatchError,
    PasswordTooLongError,
)
from domain.security import (
    MAX_PASSWORD_LENGTH,
    Password,
    PasswordStrength,
    ProtectPdfOptions,
    password_strength,
    validate_new_password,
)

_text = st.text(max_size=80)


@given(_text, _text)
def test_validation_accepts_exactly_the_valid_passwords(text: str, confirmation: str) -> None:
    try:
        password = validate_new_password(text, confirmation)
    except PasswordEmptyError:
        assert not text.strip()
    except PasswordTooLongError:
        assert text.strip() and len(text) > MAX_PASSWORD_LENGTH
    except PasswordMismatchError:
        assert text.strip() and len(text) <= MAX_PASSWORD_LENGTH and text != confirmation
    else:
        assert password.reveal() == text == confirmation
        assert text.strip() and len(text) <= MAX_PASSWORD_LENGTH


@given(_text)
def test_a_password_never_shows_in_its_text_forms(text: str) -> None:
    password = Password(text)
    shown = f"{password!r}|{password}|{password:>10}|{[password]}"
    assert shown == "Password(***)|Password(***)|Password(***)|[Password(***)]"


@given(_text, _text)
def test_errors_never_carry_the_typed_text(text: str, confirmation: str) -> None:
    try:
        ProtectPdfOptions.create(text, confirmation)
    except FolioError as error:
        # Lo único que viaja es el código y, a lo sumo, el límite numérico: nunca el texto.
        assert set(error.params) <= {"maximum"}
        assert all(isinstance(value, int) for value in error.params.values())
        assert str(error) == error.code.value


@given(_text)
def test_strength_is_total_and_deterministic(text: str) -> None:
    first = password_strength(text)
    assert first in set(PasswordStrength) and first is password_strength(text)
