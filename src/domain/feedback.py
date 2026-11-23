"""Mensaje de sugerencia: categoría, sanitización y validación. Módulo puro."""

from __future__ import annotations

import unicodedata
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator

from domain.errors import (
    EmptyFeedbackError,
    FeedbackTooLongError,
    InvalidFeedbackCategoryError,
)

MAX_FEEDBACK_CHARS = 2000


class FeedbackCategory(StrEnum):
    IDEA = "Idea"
    PROBLEM = "Problema"
    IMPROVEMENT = "Mejora"


def sanitize_text(raw: str) -> str:
    """Elimina los caracteres de control (Cc) salvo ``\\n`` y recorta los extremos.

    Es idempotente: el resultado no contiene Cc salvo ``\\n`` ni espacios al inicio o al final.
    """
    kept = "".join(
        char for char in raw if char == "\n" or unicodedata.category(char) != "Cc"
    )
    return kept.strip()


def is_valid_email(value: str) -> bool:
    """Una parte local no vacía, un único ``@`` y un dominio con al menos un punto."""
    local, separator, domain = value.partition("@")
    return bool(separator) and bool(local) and "@" not in domain and "." in domain


class FeedbackMessage(BaseModel):
    """Sugerencia válida: categoría conocida y texto sanitizado de 1 a 2000 caracteres.

    Los errores son de dominio: ``InvalidFeedbackCategoryError``, ``EmptyFeedbackError`` y
    ``FeedbackTooLongError`` (con los caracteres excedentes). El texto recibido nunca se trunca.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    category: FeedbackCategory
    text: str

    @field_validator("category", mode="before")
    @classmethod
    def _known_category(cls, value: Any) -> FeedbackCategory:
        if isinstance(value, FeedbackCategory):
            return value
        if isinstance(value, str):
            try:
                return FeedbackCategory(value)
            except ValueError:
                pass
        raise InvalidFeedbackCategoryError(value)

    @field_validator("text", mode="before")
    @classmethod
    def _sanitized_text_within_limits(cls, value: Any) -> str:
        if not isinstance(value, str):
            raise EmptyFeedbackError()
        sanitized = sanitize_text(value)
        if not sanitized:
            raise EmptyFeedbackError()
        if len(sanitized) > MAX_FEEDBACK_CHARS:
            raise FeedbackTooLongError(len(sanitized), MAX_FEEDBACK_CHARS)
        return sanitized
