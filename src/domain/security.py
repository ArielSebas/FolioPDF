"""Seguridad de PDFs: contraseña, permisos y resultados de proteger y quitar contraseña.

Módulo puro. La contraseña vive solo en memoria y siempre dentro de ``Password``, que nunca se
muestra en ``repr``, ``str`` ni en f-strings y no se puede serializar. Ningún error de dominio
lleva la contraseña en su texto ni en sus parámetros.

Reglas de una contraseña *nueva* (proteger):
- No puede estar vacía ni ser solo espacios (bloquea).
- Máximo ``MAX_PASSWORD_LENGTH`` caracteres: es el límite del motor de cifrado (bloquea).
- Debe coincidir con su confirmación (bloquea).
- Una contraseña corta o simple se acepta, pero ``password_strength`` la califica como débil
  para que la interfaz lo avise sin impedirlo.
Al abrir o quitar la contraseña no se aplican estas reglas: cualquier texto es un intento válido.
"""
from __future__ import annotations

import hmac
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Final, NoReturn

from domain.errors import PasswordEmptyError, PasswordMismatchError, PasswordTooLongError

MAX_PASSWORD_LENGTH: Final = 40
"""Máximo de caracteres que admite el cifrado del motor PDF."""

WEAK_PASSWORD_LENGTH: Final = 8
"""Por debajo de esta longitud la contraseña se considera débil."""

STRONG_PASSWORD_LENGTH: Final = 12
_STRONG_CLASSES: Final = 3
_FAIR_CLASSES: Final = 2


class Password:
    """Contraseña en memoria. ``reveal()`` es la única forma de leer el texto."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        if not isinstance(value, str):
            raise TypeError("la contraseña debe ser texto")
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "Password(***)"

    __str__ = __repr__

    def __format__(self, format_spec: str) -> str:
        return repr(self)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Password):
            return NotImplemented
        return hmac.compare_digest(self._value.encode("utf-8"), other._value.encode("utf-8"))

    def __hash__(self) -> int:
        raise TypeError("una contraseña no se puede usar como clave")

    def __reduce__(self) -> NoReturn:
        raise TypeError("una contraseña no se puede serializar")


class PasswordStrength(StrEnum):
    WEAK = "WEAK"
    FAIR = "FAIR"
    STRONG = "STRONG"


def _character_classes(text: str) -> int:
    kinds = (
        any(char.islower() for char in text),
        any(char.isupper() for char in text),
        any(char.isdigit() for char in text),
        any(not char.isalnum() for char in text),
    )
    return sum(kinds)


def password_strength(text: str) -> PasswordStrength:
    """Calificación orientativa: no sustituye a una contraseña única y larga.

    Débil: menos de 8 caracteres o un solo carácter repetido. Fuerte: 12 o más caracteres con
    al menos tres tipos (minúsculas, mayúsculas, números, símbolos). El resto es media.
    """
    if len(text) < WEAK_PASSWORD_LENGTH or len(set(text)) == 1:
        return PasswordStrength.WEAK
    classes = _character_classes(text)
    if len(text) >= STRONG_PASSWORD_LENGTH and classes >= _STRONG_CLASSES:
        return PasswordStrength.STRONG
    if classes >= _FAIR_CLASSES or len(text) >= STRONG_PASSWORD_LENGTH:
        return PasswordStrength.FAIR
    return PasswordStrength.WEAK


def check_new_password(text: str) -> None:
    """Lanza el error de dominio si ``text`` no sirve como contraseña nueva."""
    if not text or not text.strip():
        raise PasswordEmptyError
    if len(text) > MAX_PASSWORD_LENGTH:
        raise PasswordTooLongError(MAX_PASSWORD_LENGTH)


def validate_new_password(text: str, confirmation: str) -> Password:
    """Contraseña nueva ya validada y confirmada."""
    check_new_password(text)
    if not hmac.compare_digest(text.encode("utf-8"), confirmation.encode("utf-8")):
        raise PasswordMismatchError
    return Password(text)


@dataclass(frozen=True)
class PdfPermissions:
    """Lo que se permite hacer con el PDF protegido. Todo lo demás (ver, anotar, rellenar
    formularios, accesibilidad) queda permitido para mantener la opción sencilla."""

    allow_print: bool = True
    allow_copy: bool = True


@dataclass(frozen=True)
class ProtectPdfOptions:
    password: Password
    permissions: PdfPermissions = PdfPermissions()

    def __post_init__(self) -> None:
        if not isinstance(self.password, Password):
            raise TypeError("password debe ser una Password")
        check_new_password(self.password.reveal())

    @classmethod
    def create(
        cls,
        password: str,
        confirmation: str,
        *,
        allow_print: bool = True,
        allow_copy: bool = True,
    ) -> ProtectPdfOptions:
        """Valida contraseña y confirmación y arma las opciones."""
        return cls(
            validate_new_password(password, confirmation),
            PdfPermissions(allow_print=allow_print, allow_copy=allow_copy),
        )


@dataclass(frozen=True)
class ProtectPdfResult:
    output_path: Path
    pages_processed: int
    permissions: PdfPermissions

    def __post_init__(self) -> None:
        if self.pages_processed < 0:
            raise ValueError("pages_processed no puede ser negativo")


@dataclass(frozen=True)
class UnlockPdfResult:
    output_path: Path
    pages_processed: int

    def __post_init__(self) -> None:
        if self.pages_processed < 0:
            raise ValueError("pages_processed no puede ser negativo")
