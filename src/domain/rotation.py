"""Rotación de páginas con aritmética modular. Módulo puro."""

from __future__ import annotations

from domain.errors import InvalidAngleError

ROTATION_STEP = 90
FULL_TURN = 360
ALLOWED_ROTATIONS = frozenset({0, 90, 180, 270})


def normalize_angle(angle: object) -> int:
    """Lleva un ángulo entero múltiplo de 90 al conjunto {0, 90, 180, 270}.

    ``-90`` equivale a ``270``; ``0`` y los múltiplos de 360 equivalen a ``0``. Lanza
    ``InvalidAngleError`` para cualquier valor que no sea un ``int`` múltiplo de 90
    (``45``, ``90.5``, ``90.0``, ``True``, texto, ``None``...).
    """
    if type(angle) is not int or angle % ROTATION_STEP != 0:
        raise InvalidAngleError(angle)
    return angle % FULL_TURN


def apply_rotation(current: int, angle: int) -> int:
    """Devuelve ``(current + angle) mod 360``; ambos deben ser múltiplos de 90."""
    return (normalize_angle(current) + normalize_angle(angle)) % FULL_TURN
