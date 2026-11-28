"""Validadores de entrada compartidos: bloquean al teclear lo que nunca puede ser válido.

Solo filtran caracteres. La validación real (rango, orden, total de páginas) sigue en ``domain``.
"""
from __future__ import annotations

from typing import Final

from PySide6.QtCore import QObject, QRegularExpression
from PySide6.QtGui import QRegularExpressionValidator

DIGITS_PATTERN: Final = r"^[0-9]*$"
PAGE_RANGE_PATTERN: Final = r"^[0-9,\-\s]*$"


def digits_validator(parent: QObject | None = None) -> QRegularExpressionValidator:
    """Solo dígitos (número de página)."""
    return QRegularExpressionValidator(QRegularExpression(DIGITS_PATTERN), parent)


def page_range_validator(parent: QObject | None = None) -> QRegularExpressionValidator:
    """Dígitos, comas, guiones y espacios (rango de páginas como "1-3, 5")."""
    return QRegularExpressionValidator(QRegularExpression(PAGE_RANGE_PATTERN), parent)
