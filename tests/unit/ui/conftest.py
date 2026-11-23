"""Configuración de las pruebas de interfaz: Qt sin pantalla, marcador ``ui`` y ``qapp``."""
from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path

import pytest

# Debe fijarse antes de crear cualquier QApplication (la fixture ``qapp`` de pytest-qt).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_UI_DIR = Path(__file__).parent


def pytest_collection_modifyitems(items: Iterable[pytest.Item]) -> None:
    """Marca como ``ui`` toda prueba de este directorio."""
    for item in items:
        if _UI_DIR in Path(str(item.path)).parents:
            item.add_marker(pytest.mark.ui)
