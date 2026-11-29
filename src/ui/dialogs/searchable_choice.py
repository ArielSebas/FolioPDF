"""Resultado del diálogo «Detectar texto (escaneados)»."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SearchableChoice:
    """``range_text=None`` significa todas las páginas."""

    range_text: str | None = None
