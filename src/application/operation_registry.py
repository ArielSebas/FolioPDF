"""Exclusión mutua de operaciones de escritura por conjunto de rutas."""
from __future__ import annotations

import ntpath
import threading
from collections.abc import Iterable

from application.operation_state import OperationStateMachine


def normalize_key(path: str) -> str:
    """Clave de comparación: separadores unificados y sin distinguir mayúsculas."""
    return ntpath.normcase(ntpath.normpath(path))


class OperationRegistry:
    """Rechaza una operación si sus rutas intersectan las de otra activa.

    Las rutas se liberan solas cuando la máquina de estados llega a un estado terminal.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active: dict[int, tuple[OperationStateMachine, frozenset[str]]] = {}

    def try_acquire(self, machine: OperationStateMachine, paths: Iterable[str]) -> bool:
        keys = frozenset(normalize_key(path) for path in paths)
        with self._lock:
            if id(machine) in self._active:
                return False
            if any(keys & held for _, held in self._active.values()):
                return False
            self._active[id(machine)] = (machine, keys)
        machine.add_terminal_listener(lambda: self.release(machine))
        if machine.state.is_terminal:
            self.release(machine)
        return True

    def release(self, machine: OperationStateMachine) -> None:
        """Libera las rutas de ``machine``; idempotente."""
        with self._lock:
            self._active.pop(id(machine), None)

    def is_busy(self, path: str) -> bool:
        key = normalize_key(path)
        with self._lock:
            return any(key in held for _, held in self._active.values())