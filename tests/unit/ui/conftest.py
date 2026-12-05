"""Configuración de las pruebas de interfaz: Qt sin pantalla, marcador ``ui`` y ``qapp``."""
from __future__ import annotations

import gc
import os
from collections.abc import Iterable, Iterator
from pathlib import Path

import pytest

# Debe fijarse antes de crear cualquier QApplication (la fixture ``qapp`` de pytest-qt).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_WINDOWS_FONTS = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
if os.path.isdir(_WINDOWS_FONTS):
    os.environ.setdefault("QT_QPA_FONTDIR", _WINDOWS_FONTS)

_UI_DIR = Path(__file__).parent


def pytest_collection_modifyitems(items: Iterable[pytest.Item]) -> None:
    """Marca como ``ui`` toda prueba de este directorio."""
    for item in items:
        if _UI_DIR in Path(str(item.path)).parents:
            item.add_marker(pytest.mark.ui)


@pytest.fixture(autouse=True)
def _default_light_theme() -> Iterator[None]:
    """Cada prueba parte del tema claro por defecto (``current_tokens()`` es estado global)."""
    from ui.styles.loader import reset_current_tokens

    reset_current_tokens()
    yield
    reset_current_tokens()


@pytest.fixture(autouse=True)
def _gc_only_on_the_ui_thread(request: pytest.FixtureRequest) -> Iterator[None]:
    """Misma política que la app (``ui.gc_guard.MainThreadGarbageCollector``): sin recolección
    automática mientras corre la prueba y una recolección completa al final, en el hilo de la
    interfaz. Sin esto, la recolección puede dispararse en un hilo de miniaturas o de
    renderizado y destruir envoltorios de widgets fuera del hilo de la interfaz (el proceso
    aborta). ``test_ui_threading`` prueba justamente ese mecanismo y queda fuera."""
    if request.module.__name__.endswith("test_ui_threading"):
        yield
        return
    was_enabled = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        gc.collect()
        if was_enabled:
            gc.enable()
