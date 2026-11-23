"""Puerto de la caché de páginas renderizadas del visor."""
from __future__ import annotations

from typing import Protocol

from application.ports.pdf_engine import RenderedPage

PageKey = tuple[int, int]
"""Clave ``(page_index, zoom_key)``; ``zoom_key`` es el zoom en centésimas de porcentaje."""


class PageCachePort(Protocol):
    """Caché LRU acotada y segura entre hilos (``infrastructure.cache.LruPageCache``)."""

    @property
    def capacity(self) -> int: ...

    def get(self, key: PageKey) -> RenderedPage | None:
        """Devuelve la página y la marca como la más reciente; ``None`` si no está."""
        ...

    def put(self, key: PageKey, value: RenderedPage) -> None: ...

    def invalidate_except(self, zoom_key: int) -> None:
        """Descarta las páginas de cualquier zoom distinto de ``zoom_key``."""
        ...

    def clear(self) -> None: ...

    def __len__(self) -> int: ...
