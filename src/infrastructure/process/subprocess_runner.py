"""Subprocesos reales: siempre lista de argumentos, nunca ``shell=True``."""
from __future__ import annotations

import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from application.ports.process import ProcessHandle

_CREATE_NO_WINDOW = 0x08000000


class _PopenHandle:
    def __init__(self, process: subprocess.Popen[bytes]) -> None:
        self._process = process

    def poll(self) -> int | None:
        return self._process.poll()

    def terminate(self) -> None:
        self._process.terminate()

    def kill(self) -> None:
        self._process.kill()

    def communicate(self, input: bytes | None, timeout_s: float) -> tuple[bytes, bytes]:
        """Lanza ``subprocess.TimeoutExpired`` si se supera ``timeout_s``."""
        stdout, stderr = self._process.communicate(input=input, timeout=timeout_s)
        return stdout, stderr


class SubprocessRunner:
    def start(self, argv: Sequence[str], *, cwd: Path | None) -> ProcessHandle:
        if isinstance(argv, str) or not argv:
            raise ValueError("argv debe ser una lista de argumentos no vacía")
        flags = _CREATE_NO_WINDOW if sys.platform == "win32" else 0
        process = subprocess.Popen(  # noqa: S603 - lista de argumentos, sin shell
            list(argv),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd,
            shell=False,
            creationflags=flags,
        )
        return _PopenHandle(process)
