"""Lanzador de FolioPDF para los ejecutables empaquetados (PyInstaller y Nuitka).

En el ejecutable de ventana Windows no asigna consola: ``sys.stdout`` y ``sys.stderr`` son
``None``. Se redirigen a ``os.devnull`` para que ``print`` no falle.
"""
from __future__ import annotations

import os
import sys


def _ensure_streams() -> None:
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        if stream is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115
        elif hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")


if __name__ == "__main__":
    _ensure_streams()
    from folio_app.__main__ import main

    sys.exit(main())
