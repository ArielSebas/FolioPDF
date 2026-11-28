"""Búsqueda de texto: consulta normalizada y modelos inmutables de coincidencias. Módulo puro."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from domain.ocr_geometry import BoundingBox

MAX_QUERY_CHARS = 200
"""Largo máximo de la consulta; una más larga se recorta."""
MAX_SEARCH_MATCHES = 2000
"""Tope de coincidencias que se reúnen en un documento (defensa ante PDFs enormes)."""


def normalize_query(raw: str) -> str:
    """Quita espacios en los extremos, caracteres de control y recorta a ``MAX_QUERY_CHARS``.

    Los espacios internos se conservan: la búsqueda de frases funciona tal cual se escriben.
    """
    cleaned = "".join(char for char in raw if char.isprintable())
    return cleaned.strip()[:MAX_QUERY_CHARS]


class SearchMatch(BaseModel):
    """Una coincidencia: página (base 0, como en el resto del proyecto) y su rectángulo.

    ``rect`` está en puntos PDF, con origen arriba a la izquierda y en las coordenadas de la
    página tal como se muestra (con su rotación ya aplicada).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    page_index: int = Field(ge=0)
    rect: BoundingBox


class SearchResult(BaseModel):
    """Coincidencias en orden de documento. ``truncated`` indica que se alcanzó el tope."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    query: str
    matches: tuple[SearchMatch, ...] = ()
    truncated: bool = False
