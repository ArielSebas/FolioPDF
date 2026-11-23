"""Máquina de estados del ciclo de vida de una operación.

idle -> running -> (cancelling | succeeded | failed); cancelling -> (cancelled | failed |
succeeded). ``succeeded``, ``failed`` y ``cancelled`` son terminales hasta ``reset()``.
Solo ``running`` admite ``request_cancel()``.
"""
from __future__ import annotations

import threading
from collections.abc import Callable
from enum import StrEnum


class OperationState(StrEnum):
    IDLE = "idle"
    RUNNING = "running"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"
    FAILED = "failed"
    SUCCEEDED = "succeeded"

    @property
    def is_terminal(self) -> bool:
        return self in _TERMINAL


_TERMINAL = frozenset(
    {OperationState.CANCELLED, OperationState.FAILED, OperationState.SUCCEEDED}
)


class InvalidTransitionError(RuntimeError):
    """Error de programación: transición no permitida desde el estado actual."""

    def __init__(self, action: str, state: OperationState) -> None:
        self.action = action
        self.state = state
        super().__init__(f"{action} no es válido en el estado {state.value}")


class OperationStateMachine:
    """Seguro entre hilos. Los oyentes de estado terminal se invocan fuera del bloqueo."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state = OperationState.IDLE
        self._terminal_listeners: list[Callable[[], None]] = []

    @property
    def state(self) -> OperationState:
        with self._lock:
            return self._state

    def add_terminal_listener(self, listener: Callable[[], None]) -> None:
        """Registra ``listener``; se invoca una vez al llegar a un estado terminal."""
        with self._lock:
            self._terminal_listeners.append(listener)

    def start(self) -> None:
        self._transition("start", {OperationState.IDLE}, OperationState.RUNNING)

    def request_cancel(self) -> bool:
        """Pasa de ``running`` a ``cancelling``. En otros estados no hace nada y devuelve False."""
        with self._lock:
            if self._state is not OperationState.RUNNING:
                return False
            self._state = OperationState.CANCELLING
            return True

    def finish_ok(self) -> None:
        self._transition(
            "finish_ok",
            {OperationState.RUNNING, OperationState.CANCELLING},
            OperationState.SUCCEEDED,
        )

    def finish_error(self) -> None:
        self._transition(
            "finish_error",
            {OperationState.RUNNING, OperationState.CANCELLING},
            OperationState.FAILED,
        )

    def finish_cancelled(self) -> None:
        self._transition("finish_cancelled", {OperationState.CANCELLING}, OperationState.CANCELLED)

    def reset(self) -> None:
        self._transition("reset", set(_TERMINAL), OperationState.IDLE)

    def _transition(
        self, action: str, allowed: set[OperationState], target: OperationState
    ) -> None:
        listeners: list[Callable[[], None]] = []
        with self._lock:
            if self._state not in allowed:
                raise InvalidTransitionError(action, self._state)
            self._state = target
            if target.is_terminal:
                listeners = self._terminal_listeners
                self._terminal_listeners = []
        for listener in listeners:
            listener()