from __future__ import annotations

import re

import pytest

from application.cancellation import ThreadingCancellationToken
from application.operation_registry import OperationRegistry
from application.operation_state import (
    InvalidTransitionError,
    OperationState,
    OperationStateMachine,
)
from domain.errors import OperationCancelledError


def _running() -> OperationStateMachine:
    machine = OperationStateMachine()
    machine.start()
    return machine


def _cancelling() -> OperationStateMachine:
    machine = _running()
    assert machine.request_cancel()
    return machine


def test_token_cancels_and_raises() -> None:
    token = ThreadingCancellationToken()
    token.raise_if_cancelled()
    assert not token.is_cancelled()
    token.cancel()
    assert token.is_cancelled()
    with pytest.raises(OperationCancelledError):
        token.raise_if_cancelled()


def test_initial_state_is_idle() -> None:
    assert OperationStateMachine().state is OperationState.IDLE


@pytest.mark.parametrize(
    ("setup", "action", "expected"),
    [
        (OperationStateMachine, "start", OperationState.RUNNING),
        (_running, "finish_ok", OperationState.SUCCEEDED),
        (_running, "finish_error", OperationState.FAILED),
        (_running, "request_cancel", OperationState.CANCELLING),
        (_cancelling, "finish_cancelled", OperationState.CANCELLED),
        (_cancelling, "finish_error", OperationState.FAILED),
        (_cancelling, "finish_ok", OperationState.SUCCEEDED),
    ],
)
def test_valid_transitions(
    setup: type[OperationStateMachine] | object, action: str, expected: OperationState
) -> None:
    machine = setup()  # type: ignore[operator]
    getattr(machine, action)()
    assert machine.state is expected


@pytest.mark.parametrize("finish", ["finish_ok", "finish_error"])
def test_terminal_states_reset_to_idle(finish: str) -> None:
    machine = _running()
    getattr(machine, finish)()
    assert machine.state.is_terminal
    machine.reset()
    assert machine.state is OperationState.IDLE
    machine.start()


def test_cancelled_resets_to_idle() -> None:
    machine = _cancelling()
    machine.finish_cancelled()
    machine.reset()
    assert machine.state is OperationState.IDLE


@pytest.mark.parametrize(
    "action",
    ["finish_ok", "finish_error", "finish_cancelled", "reset"],
)
def test_idle_rejects_everything_but_start(action: str) -> None:
    machine = OperationStateMachine()
    with pytest.raises(InvalidTransitionError):
        getattr(machine, action)()
    assert machine.state is OperationState.IDLE


@pytest.mark.parametrize("finish", ["finish_ok", "finish_error"])
@pytest.mark.parametrize(
    "action", ["start", "finish_ok", "finish_error", "finish_cancelled"]
)
def test_terminal_states_reject_transitions_until_reset(finish: str, action: str) -> None:
    machine = _running()
    getattr(machine, finish)()
    state = machine.state
    with pytest.raises(InvalidTransitionError):
        getattr(machine, action)()
    assert machine.state is state


def test_running_rejects_start_reset_and_finish_cancelled() -> None:
    machine = _running()
    for action in ("start", "reset", "finish_cancelled"):
        with pytest.raises(InvalidTransitionError):
            getattr(machine, action)()
    assert machine.state is OperationState.RUNNING


def test_cancelling_rejects_start_and_reset() -> None:
    machine = _cancelling()
    for action in ("start", "reset"):
        with pytest.raises(InvalidTransitionError):
            getattr(machine, action)()


def test_request_cancel_only_effective_while_running() -> None:
    machine = OperationStateMachine()
    assert machine.request_cancel() is False
    assert machine.state is OperationState.IDLE
    machine.start()
    assert machine.request_cancel() is True
    assert machine.request_cancel() is False
    machine.finish_ok()
    assert machine.request_cancel() is False
    assert machine.state is OperationState.SUCCEEDED


def test_error_message_does_not_matter_but_carries_context() -> None:
    with pytest.raises(InvalidTransitionError, match=re.escape("finish_ok")):
        OperationStateMachine().finish_ok()


def test_terminal_listener_runs_once_on_terminal_state() -> None:
    machine = _running()
    calls: list[int] = []
    machine.add_terminal_listener(lambda: calls.append(1))
    machine.request_cancel()
    assert calls == []
    machine.finish_cancelled()
    machine.reset()
    machine.start()
    machine.finish_ok()
    assert calls == [1]


# --- Registro ----------------------------------------------------------------------


def test_registry_rejects_intersecting_paths_ignoring_case_and_separators() -> None:
    registry = OperationRegistry()
    first, second = _running(), _running()
    assert registry.try_acquire(first, [r"C:\Docs\A.pdf", r"C:\Docs\B.pdf"])
    assert not registry.try_acquire(second, [r"c:/docs/b.PDF"])
    assert registry.is_busy(r"C:\DOCS\a.pdf")


def test_registry_accepts_disjoint_paths() -> None:
    registry = OperationRegistry()
    assert registry.try_acquire(_running(), [r"C:\a.pdf"])
    assert registry.try_acquire(_running(), [r"C:\b.pdf"])


@pytest.mark.parametrize("finish", ["finish_ok", "finish_error"])
def test_registry_releases_on_terminal_state(finish: str) -> None:
    registry = OperationRegistry()
    first = _running()
    assert registry.try_acquire(first, [r"C:\a.pdf"])
    getattr(first, finish)()
    assert not registry.is_busy(r"C:\a.pdf")
    assert registry.try_acquire(_running(), [r"C:\a.pdf"])


def test_registry_releases_on_cancellation() -> None:
    registry = OperationRegistry()
    machine = _running()
    assert registry.try_acquire(machine, [r"C:\a.pdf"])
    machine.request_cancel()
    assert registry.is_busy(r"C:\a.pdf")
    machine.finish_cancelled()
    assert not registry.is_busy(r"C:\a.pdf")


def test_registry_rejected_request_holds_nothing() -> None:
    registry = OperationRegistry()
    registry.try_acquire(_running(), [r"C:\a.pdf"])
    assert not registry.try_acquire(_running(), [r"C:\b.pdf", r"C:\a.pdf"])
    assert not registry.is_busy(r"C:\b.pdf")


def test_registry_does_not_acquire_twice_for_same_machine() -> None:
    registry = OperationRegistry()
    machine = _running()
    assert registry.try_acquire(machine, [r"C:\a.pdf"])
    assert not registry.try_acquire(machine, [r"C:\b.pdf"])


def test_registry_release_is_idempotent() -> None:
    registry = OperationRegistry()
    machine = _running()
    registry.try_acquire(machine, [r"C:\a.pdf"])
    registry.release(machine)
    registry.release(machine)
    assert not registry.is_busy(r"C:\a.pdf")