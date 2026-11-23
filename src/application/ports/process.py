"""Puerto de subprocesos (nunca ``shell=True``)."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol


class ProcessHandle(Protocol):
    def poll(self) -> int | None: ...

    def terminate(self) -> None: ...

    def kill(self) -> None: ...

    def communicate(self, input: bytes | None, timeout_s: float) -> tuple[bytes, bytes]: ...


class SubprocessRunnerPort(Protocol):
    def start(self, argv: Sequence[str], *, cwd: Path | None) -> ProcessHandle: ...