"""Caché LRU acotada para páginas renderizadas (sin Qt)."""
from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Generic, TypeVar

from domain.config import DEFAULT_PAGE_CACHE_SIZE, MAX_PAGE_CACHE_SIZE, MIN_PAGE_CACHE_SIZE

PageKey = tuple[int, int]
"""Clave ``(page_index, zoom_key)``; ``zoom_key`` es el zoom en centésimas de porcentaje."""

K = TypeVar("K", bound=PageKey)
V = TypeVar("V")


def validated_capacity(value: object) -> int:
    """``value`` si es un entero entre 5 y 200; si falta o es inválido, 20."""
    if type(value) is int and MIN_PAGE_CACHE_SIZE <= value <= MAX_PAGE_CACHE_SIZE:
        return value
    return DEFAULT_PAGE_CACHE_SIZE


class LruPageCache(Generic[K, V]):
    """Desaloja la entrada menos reciente al superar la capacidad. Seguro entre hilos."""

    def __init__(self, capacity: object = None) -> None:
        self._capacity = validated_capacity(capacity)
        self._items: OrderedDict[K, V] = OrderedDict()
        self._lock = threading.Lock()

    @property
    def capacity(self) -> int:
        return self._capacity

    def get(self, key: K) -> V | None:
        """Devuelve el valor y lo marca como el más reciente; ``None`` si no está."""
        with self._lock:
            if key not in self._items:
                return None
            self._items.move_to_end(key)
            return self._items[key]

    def put(self, key: K, value: V) -> None:
        with self._lock:
            self._items[key] = value
            self._items.move_to_end(key)
            while len(self._items) > self._capacity:
                self._items.popitem(last=False)

    def invalidate_except(self, zoom_key: int) -> None:
        """Elimina las entradas de cualquier zoom distinto de ``zoom_key``."""
        with self._lock:
            for key in [k for k in self._items if k[1] != zoom_key]:
                del self._items[key]

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)

    def keys_in_lru_order(self) -> list[K]:
        """Claves de la menos reciente a la más reciente."""
        with self._lock:
            return list(self._items)
