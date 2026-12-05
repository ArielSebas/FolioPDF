"""Lectura nocturna: filtro de imagen, visor, botón, atajo y aislamiento de otras vistas."""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtGui import QColor, QImage, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from domain.ocr_geometry import BoundingBox
from domain.theme import contrast_ratio
from tests.unit.ui.test_search_and_toc import TIMEOUT_MS, _ready
from ui import strings_es
from ui.main_window import MainWindow
from ui.printing.print_preview import PrintPreview, SheetGeometry
from ui.ribbon.icons import ICON_NAMES, make_icon
from ui.viewer.night_reading import (
    NIGHT_BACKGROUND,
    NIGHT_MATCH_ACTIVE_FILL,
    NIGHT_MATCH_FILL,
    NIGHT_TEXT,
    apply_night_reading_filter,
    filter_rgb_bytes,
)
from ui.viewer.viewer_widget import ViewerWidget
from ui.widgets.stamp_preview import PageNumberPreview

BG, FG = NIGHT_BACKGROUND.name(), NIGHT_TEXT.name()
assert (BG, FG) == ("#181e29", "#e2e8f0")


def two_tone(width: int = 20, height: int = 10) -> QImage:
    """Mitad izquierda blanca (hoja) y mitad derecha negra (texto)."""
    image = QImage(width, height, QImage.Format.Format_RGB888)
    image.fill(QColor("#FFFFFF"))
    for x in range(width // 2, width):
        for y in range(height):
            image.setPixelColor(x, y, QColor("#000000"))
    return image


# -- filtro puro ------------------------------------------------------------------------------------


def test_filter_maps_white_and_black_to_the_soft_night_colors() -> None:
    out = apply_night_reading_filter(two_tone())
    assert out.pixelColor(2, 5).name() == BG  # hoja blanca -> fondo oscuro suave
    assert out.pixelColor(17, 5).name() == FG  # texto negro -> claro suave
    colors = {out.pixelColor(x, y).name() for x in range(out.width()) for y in range(out.height())}
    assert "#000000" not in colors and "#ffffff" not in colors  # sin extremos puros


def test_filter_never_mutates_the_original() -> None:
    original = two_tone()
    snapshot = original.copy()
    out = apply_night_reading_filter(original)
    assert original == snapshot and out is not original
    assert original.pixelColor(2, 5).name() == "#ffffff"


def test_filter_keeps_size_and_pixel_ratio_and_handles_odd_inputs() -> None:
    image = two_tone(31, 17)
    image.setDevicePixelRatio(2.0)
    out = apply_night_reading_filter(image)
    assert out.size() == image.size() and out.devicePixelRatio() == 2.0
    assert apply_night_reading_filter(QImage()).isNull()
    argb = QImage(4, 4, QImage.Format.Format_ARGB32)
    argb.fill(QColor("#FFFFFF"))
    assert apply_night_reading_filter(argb).pixelColor(1, 1).name() == BG


def reference_pixel(r: int, g: int, b: int) -> tuple[int, int, int]:
    """Inversión de luminosidad con matiz conservado, escrita en Python puro (referencia)."""
    mx, mn = max(r, g, b), min(r, g, b)
    low = (NIGHT_BACKGROUND.red(), NIGHT_BACKGROUND.green(), NIGHT_BACKGROUND.blue())
    high = (NIGHT_TEXT.red(), NIGHT_TEXT.green(), NIGHT_TEXT.blue())
    return tuple(  # type: ignore[return-value]
        low[i] + (((255 - mx) + (c - mn)) * (high[i] - low[i]) + 127) // 255
        for i, c in enumerate((r, g, b))
    )


SAMPLES = [
    (0x33, 0x66, 0x99), (0xF0, 0xF0, 0xF0), (0x1E, 0x8C, 0x32), (0x1D, 0x4E, 0xD8),
    (0xDC, 0x26, 0x26), (0, 0, 0), (255, 255, 255), (255, 0, 0), (0, 255, 0), (0, 0, 255),
    (128, 128, 128), (1, 2, 3), (254, 253, 252), (200, 100, 0), (0, 100, 200),
]  # fmt: skip


def test_filter_matches_the_reference_formula_for_many_colors() -> None:
    image = QImage(len(SAMPLES), 1, QImage.Format.Format_RGB888)
    for x, (r, g, b) in enumerate(SAMPLES):
        image.setPixelColor(x, 0, QColor(r, g, b))
    out = apply_night_reading_filter(image)
    for x, (r, g, b) in enumerate(SAMPLES):
        pixel = out.pixelColor(x, 0)
        assert (pixel.red(), pixel.green(), pixel.blue()) == reference_pixel(r, g, b), (r, g, b)


@pytest.mark.parametrize(
    ("color", "dominant"),
    [("#1E8C32", "g"), ("#1D4ED8", "b"), ("#DC2626", "r")],
)
def test_saturated_colors_keep_their_dominant_channel(color: str, dominant: str) -> None:
    image = QImage(1, 1, QImage.Format.Format_RGB888)
    image.setPixelColor(0, 0, QColor(color))
    pixel = apply_night_reading_filter(image).pixelColor(0, 0)
    channels = {"r": pixel.red(), "g": pixel.green(), "b": pixel.blue()}
    assert max(channels, key=lambda key: channels[key]) == dominant  # lo verde sigue verde, no morado
    others = [value for key, value in channels.items() if key != dominant]
    assert channels[dominant] - max(others) >= 40  # y se nota (no queda grisáceo)


def test_pure_white_and_black_map_exactly_to_the_night_palette() -> None:
    out = apply_night_reading_filter(two_tone())
    assert out.pixelColor(0, 0) == NIGHT_BACKGROUND and out.pixelColor(19, 9) == NIGHT_TEXT


def test_filter_rgb_bytes_is_pure_and_returns_tight_rows() -> None:
    pixels = bytes([255, 255, 255, 0, 0, 0, 0x1E, 0x8C, 0x32, 1, 2, 3])  # 2x2
    out = filter_rgb_bytes(pixels, 2, 2)
    assert isinstance(out, bytes) and len(out) == 12
    assert out[0:3] == bytes([0x18, 0x1E, 0x29]) and out[3:6] == bytes([0xE2, 0xE8, 0xF0])
    assert tuple(out[6:9]) == reference_pixel(0x1E, 0x8C, 0x32)
    assert pixels == bytes([255, 255, 255, 0, 0, 0, 0x1E, 0x8C, 0x32, 1, 2, 3])  # entrada intacta


def test_filter_rgb_bytes_skips_row_padding() -> None:
    row = bytes([255, 255, 255, 0, 0, 0])  # 2 píxeles
    padded = (row + b"\xAA\xAA") * 2  # filas de 8 bytes, 2 de relleno
    assert filter_rgb_bytes(padded, 2, 2, bytes_per_line=8) == filter_rgb_bytes(row * 2, 2, 2)


@pytest.mark.parametrize(
    "args",
    [(b"\x00" * 5, 1, 2), (b"\x00" * 12, 0, 2), (b"\x00" * 12, 2, 0), (b"", 1, 1), (b"\x00" * 12, -1, 2)],
)
def test_filter_rgb_bytes_rejects_inconsistent_sizes(args: tuple[bytes, int, int]) -> None:
    with pytest.raises(ValueError):
        filter_rgb_bytes(*args)
    with pytest.raises(ValueError):
        filter_rgb_bytes(b"\x00" * 12, 2, 2, bytes_per_line=3)  # stride menor que la fila


def test_qimage_with_padded_rows_is_handled() -> None:
    image = QImage(3, 2, QImage.Format.Format_RGB888)  # 9 bytes por fila, Qt rellena hasta 12
    assert image.bytesPerLine() > 3 * 3
    for x in range(3):
        for y in range(2):
            image.setPixelColor(x, y, QColor(*SAMPLES[x + 3 * y]))
    out = apply_night_reading_filter(image)
    for x in range(3):
        for y in range(2):
            pixel = out.pixelColor(x, y)
            assert (pixel.red(), pixel.green(), pixel.blue()) == reference_pixel(*SAMPLES[x + 3 * y])


def test_qt_fallback_without_numpy_keeps_the_white_black_invariants(monkeypatch: pytest.MonkeyPatch) -> None:
    from ui.viewer import night_reading

    monkeypatch.setattr(night_reading, "np", None)
    out = apply_night_reading_filter(two_tone())
    assert out.pixelColor(2, 5).name() == BG and out.pixelColor(17, 5).name() == FG
    data = filter_rgb_bytes(bytes([255, 255, 255, 0, 0, 0]), 2, 1)
    assert data[0:3] == bytes([0x18, 0x1E, 0x29]) and data[3:6] == bytes([0xE2, 0xE8, 0xF0])
    original = two_tone()
    snapshot = original.copy()
    apply_night_reading_filter(original)
    assert original == snapshot


# -- visor ------------------------------------------------------------------------------------------


def _viewer(qtbot: QtBot, tmp_path: Path) -> tuple[MainWindow, ViewerWidget]:
    window = _ready(qtbot, tmp_path, texts=["uno dos", "tres"])
    viewer = window.viewer
    assert viewer is not None
    qtbot.waitUntil(lambda: 0 in viewer._images, timeout=TIMEOUT_MS)
    return window, viewer


def _page_pixel(viewer: ViewerWidget, x_ratio: float, y: int) -> QColor:
    image = viewer.viewport().grab().toImage()
    return image.pixelColor(round(image.width() * x_ratio), y)


def test_viewer_starts_without_night_mode_and_emits_changes(qtbot: QtBot, tmp_path: Path) -> None:
    _window, viewer = _viewer(qtbot, tmp_path)
    assert viewer.night_mode is False
    with qtbot.waitSignal(viewer.night_mode_changed, timeout=1000) as blocker:
        viewer.set_night_mode(True)
    assert blocker.args == [True] and viewer.night_mode
    with qtbot.assertNotEmitted(viewer.night_mode_changed):
        viewer.set_night_mode(True)  # sin cambio: no emite
    viewer.set_night_mode(False)
    assert not viewer.night_mode


def test_night_mode_darkens_the_page_and_restores_it(qtbot: QtBot, tmp_path: Path) -> None:
    _window, viewer = _viewer(qtbot, tmp_path)
    normal = viewer.viewport().grab().toImage()
    assert normal.pixelColor(normal.width() // 2, 20).name() == "#ffffff"
    viewer.set_night_mode(True)
    viewer.flush_night_filter()
    night = viewer.viewport().grab().toImage()
    assert night.pixelColor(night.width() // 2, 20).name() == BG
    lightest = max(
        night.pixelColor(x, y).lightness()
        for x in range(night.width() // 4, night.width() * 3 // 4)
        for y in range(10, 200)
    )
    assert lightest >= 0xC0  # el texto pasa a claro
    viewer.set_night_mode(False)
    assert viewer.viewport().grab().toImage() == normal  # idéntico al original


def test_cache_and_loaded_images_keep_the_original_pixels(qtbot: QtBot, tmp_path: Path) -> None:
    _window, viewer = _viewer(qtbot, tmp_path)
    original = viewer._images[0].copy()
    cached = viewer._cache.get((0, viewer.render_key))
    assert cached is not None
    pixels = bytes(cached.pixels)
    viewer.set_night_mode(True)
    viewer.flush_night_filter()
    viewer.viewport().grab()
    assert 0 in viewer._night_images
    assert viewer._images[0] == original  # el original no se tocó
    assert viewer._night_images[0][0] is viewer._images[0] and viewer._night_images[0][1] != original
    after = viewer._cache.get((0, viewer.render_key))
    assert after is not None and bytes(after.pixels) == pixels
    viewer.set_night_mode(False)
    assert viewer._night_images == {}  # la copia filtrada se libera


def test_night_copies_are_dropped_on_zoom_and_close(qtbot: QtBot, tmp_path: Path) -> None:
    _window, viewer = _viewer(qtbot, tmp_path)
    viewer.set_night_mode(True)
    viewer.flush_night_filter()
    assert viewer._night_images
    viewer.zoom_in()
    qtbot.waitUntil(lambda: viewer._images.get(0) is not None, timeout=TIMEOUT_MS)
    viewer.flush_night_filter()
    assert 0 in viewer._night_images
    assert all(entry[0] is viewer._images.get(page) for page, entry in viewer._night_images.items())
    viewer.close_document()
    assert viewer._night_images == {} and viewer.night_mode  # el modo es de la sesión


def test_placeholder_pages_use_the_dark_background_in_night_mode(qtbot: QtBot, tmp_path: Path) -> None:
    _window, viewer = _viewer(qtbot, tmp_path)
    viewer._images.clear()
    viewer._night_images.clear()
    viewer.set_night_mode(True)
    viewer._failed.add(0)  # página con error
    image = viewer.viewport().grab().toImage()
    assert image.pixelColor(image.width() // 2, 20).name() == BG
    viewer.set_night_mode(False)
    assert viewer.viewport().grab().toImage().pixelColor(image.width() // 2, 20).name() == "#ffffff"


def _highlight_pixel(viewer: ViewerWidget, active: tuple[int, int] | None) -> QColor:
    """Color en el centro de una coincidencia puesta en una zona vacía de la primera página."""
    viewer.flush_night_filter()
    scale = viewer._zoom.scale
    box = BoundingBox(left=100 / scale, top=300 / scale, right=300 / scale, bottom=340 / scale)
    viewer.set_search_highlights([(0, box)], active=active)
    image = viewer.viewport().grab().toImage()
    layout = viewer._layout
    assert layout is not None
    page_left = (image.width() - viewer._widths_px[0]) // 2
    top = 12 + layout.tops[0] - viewer.verticalScrollBar().value()
    return image.pixelColor(page_left + 200, top + 320)


@pytest.mark.parametrize("active", [None, (0, 0)], ids=["coincidencia", "activa"])
def test_search_highlights_stay_visible_and_readable_in_night_mode(
    qtbot: QtBot, tmp_path: Path, active: tuple[int, int] | None
) -> None:
    _window, viewer = _viewer(qtbot, tmp_path)
    viewer.set_night_mode(True)
    pixel = _highlight_pixel(viewer, active)
    assert pixel.name() != BG  # el resaltado se ve sobre la página oscura
    assert contrast_ratio(pixel.name(), FG) >= 4.5  # y el texto claro sigue legible encima


def test_night_highlight_colors_keep_text_contrast() -> None:
    for fill in (NIGHT_MATCH_FILL, NIGHT_MATCH_ACTIVE_FILL):
        alpha = fill.alphaF()
        blended = QColor(
            *(round(base * (1 - alpha) + over * alpha) for base, over in zip(
                (NIGHT_BACKGROUND.red(), NIGHT_BACKGROUND.green(), NIGHT_BACKGROUND.blue()),
                (fill.red(), fill.green(), fill.blue()),
                strict=True,
            ))
        )
        assert contrast_ratio(blended.name(), FG) >= 4.5


def test_normal_mode_highlights_are_unchanged(qtbot: QtBot, tmp_path: Path) -> None:
    _window, viewer = _viewer(qtbot, tmp_path)
    pixel = _highlight_pixel(viewer, None)
    assert pixel.red() > 200 and pixel.green() > 180 and pixel.blue() < 140  # amarillo sobre blanco


# -- otras vistas no cambian -------------------------------------------------------------------------


def test_print_and_stamp_previews_ignore_night_mode(qtbot: QtBot, tmp_path: Path) -> None:
    preview = PrintPreview()
    stamp = PageNumberPreview()
    for widget in (preview, stamp):
        qtbot.addWidget(widget)
    preview.resize(400, 560)
    sheet = QImage(60, 80, QImage.Format.Format_RGB32)
    sheet.fill(QColor("#336699"))
    preview.show_page(SheetGeometry(595, 842, preview.rect().toRectF()), sheet)
    preview.show()
    stamp.show()
    before = (preview.grab().toImage(), stamp.grab().toImage())
    _window, viewer = _viewer(qtbot, tmp_path)
    viewer.set_night_mode(True)
    assert (preview.grab().toImage(), stamp.grab().toImage()) == before
    sheet_rect = preview.sheet_rect()
    assert sheet_rect is not None
    assert before[0].pixelColor(round(sheet_rect.left()) + 2, round(sheet_rect.top()) + 2).name() == "#ffffff"


# -- botón y atajo -----------------------------------------------------------------------------------------


def test_night_button_starts_unchecked_and_disabled_without_a_document(qtbot: QtBot) -> None:
    from tests.unit.ui.test_search_and_toc import _window

    window = _window(qtbot)
    button = window.home_tab.night_button
    assert not button.isChecked() and button.isCheckable() and not button.isEnabled()
    assert button.text().replace("\n", " ") == "Lectura nocturna"
    tooltip = button.tool.tooltip_with_shortcut()
    assert "no modifica el PDF" in tooltip and "Ctrl+Shift+N" in tooltip
    assert 0 < len(strings_es.Ribbon.NIGHT_READING.tooltip) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
    assert not button.icon().isNull() and "night_reading" in ICON_NAMES


def test_night_button_toggles_the_viewer(qtbot: QtBot, tmp_path: Path) -> None:
    window, viewer = _viewer(qtbot, tmp_path)
    button = window.home_tab.night_button
    assert button.isEnabled() and not button.isChecked() and not viewer.night_mode
    button.click()
    assert button.isChecked() and viewer.night_mode
    button.click()
    assert not button.isChecked() and not viewer.night_mode


def test_shortcut_toggles_and_keeps_the_button_in_sync(qtbot: QtBot, tmp_path: Path) -> None:
    window, viewer = _viewer(qtbot, tmp_path)
    assert window.shortcut_night.key() == QKeySequence("Ctrl+Shift+N")
    window.shortcut_night.activated.emit()
    assert viewer.night_mode and window.home_tab.night_button.isChecked()
    window.shortcut_night.activated.emit()
    assert not viewer.night_mode and not window.home_tab.night_button.isChecked()


def test_shortcut_does_nothing_without_a_document(qtbot: QtBot) -> None:
    from tests.unit.ui.test_search_and_toc import _window

    window = _window(qtbot)
    window.shortcut_night.activated.emit()
    assert window.viewer is not None and not window.viewer.night_mode
    assert not window.home_tab.night_button.isChecked()


def test_the_shortcut_is_listed_in_the_shortcuts_dialog() -> None:
    viewer_group = dict(dict(strings_es.Shortcuts.GROUPS)[strings_es.Shortcuts.GROUP_VIEWER])
    assert "Ctrl+Shift+N" in viewer_group and "nocturna" in viewer_group["Ctrl+Shift+N"].lower()


def test_night_state_is_never_saved(qtbot: QtBot, tmp_path: Path) -> None:
    from domain.config import AppConfig, AppearanceConfig

    assert "night" not in " ".join(AppearanceConfig.model_fields) + " ".join(AppConfig.model_fields)


def test_night_icon_follows_the_theme(qtbot: QtBot) -> None:
    from domain.config import AppearanceConfig
    from domain.theme import resolve_theme_tokens

    light = make_icon("night_reading").pixmap(32, 32).toImage()
    dark = make_icon("night_reading", resolve_theme_tokens(AppearanceConfig(theme_mode="dark"))).pixmap(32, 32).toImage()
    assert light != dark and not light.isNull()


@pytest.fixture(autouse=True)
def _leave_clean(qapp: QApplication) -> Iterator[None]:
    yield
    qapp.setStyleSheet("")


def test_every_registered_shortcut_is_a_qshortcut(qtbot: QtBot) -> None:
    from tests.unit.ui.test_search_and_toc import _window

    window = _window(qtbot)
    keys = {shortcut.key().toString() for shortcut in window.findChildren(QShortcut)}
    assert "Ctrl+Shift+N" in keys


# -- filtrado asíncrono -------------------------------------------------------------------------------------


def test_the_viewer_never_filters_while_painting(qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from ui.viewer import viewer_widget

    assert not hasattr(viewer_widget, "apply_night_reading_filter")  # el visor ni lo importa
    _window, viewer = _viewer(qtbot, tmp_path)
    monkeypatch.setattr(viewer._night_scheduler, "submit", lambda *a, **k: False)  # el filtro no llega
    viewer.set_night_mode(True)
    image = viewer.viewport().grab().toImage()
    assert viewer._night_images == {}  # pintar no genera copias
    assert image.pixelColor(image.width() // 2, 20).name() == BG  # sin destello blanco mientras espera
    assert image.pixelColor(image.width() // 2, 200).name() == BG  # ni siquiera el texto original


def test_filtering_runs_in_a_worker_thread_on_the_original_bytes(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading

    from ui.viewer import night_filter

    threads: list[str] = []
    real = night_filter.filter_rgb_bytes

    def spy(pixels: bytes, width: int, height: int, stride: int | None = None) -> bytes:
        threads.append(threading.current_thread().name)
        assert isinstance(pixels, bytes | bytearray | memoryview)
        return real(pixels, width, height, stride)

    monkeypatch.setattr(night_filter, "filter_rgb_bytes", spy)
    _window, viewer = _viewer(qtbot, tmp_path)
    viewer.set_night_mode(True)
    viewer.flush_night_filter()
    assert threads and threading.main_thread().name not in threads
    assert 0 in viewer._night_images


def test_visible_pages_and_buffer_are_prefiltered_in_priority_order(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = _ready(qtbot, tmp_path, texts=[f"página {n}" for n in range(1, 9)])
    viewer = window.viewer
    assert viewer is not None
    window_pages = list(viewer.requested_window() or [])
    qtbot.waitUntil(lambda: all(page in viewer._images for page in window_pages), timeout=TIMEOUT_MS)
    order: list[int] = []
    monkeypatch.setattr(
        viewer._night_scheduler, "submit", lambda page, *a, **k: order.append(page) or False
    )
    viewer.set_night_mode(True)
    assert order and set(order) == set(viewer._images)  # visibles y búfer
    assert order[0] == 0  # la primera visible va primero
    monkeypatch.undo()
    viewer.set_night_mode(False)
    viewer.set_night_mode(True)
    viewer.flush_night_filter()
    assert set(viewer._night_images) == set(viewer._images)  # el scroll siguiente ya los tiene


def test_pages_arriving_while_night_mode_is_active_are_filtered(qtbot: QtBot, tmp_path: Path) -> None:
    window = _ready(qtbot, tmp_path, texts=[f"p {n}" for n in range(1, 4)])
    viewer = window.viewer
    assert viewer is not None
    viewer.set_night_mode(True)  # antes de que lleguen todas las páginas
    qtbot.waitUntil(lambda: len(viewer._images) >= 3, timeout=TIMEOUT_MS)
    viewer.flush_night_filter()
    assert set(viewer._night_images) == set(viewer._images)


def test_filter_results_for_old_generations_are_discarded(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    import threading

    from PySide6.QtCore import QObject

    from ui.viewer import night_filter
    from ui.viewer.night_filter import NightFilterScheduler

    gate, started = threading.Event(), threading.Event()
    computed: list[int] = []
    delivered: list[int] = []
    real = night_filter.filter_rgb_bytes

    def slow(pixels: bytes, width: int, height: int, stride: int | None = None) -> bytes:
        computed.append(width)
        started.set()
        gate.wait(5)
        return real(pixels, width, height, stride)

    monkeypatch.setattr(night_filter, "filter_rgb_bytes", slow)
    parent = QObject()
    scheduler = NightFilterScheduler(lambda page, token, image: delivered.append(page), parent)
    pixels = bytes(3 * 4 * 4)
    first, second = object(), object()
    assert scheduler.submit(0, first, pixels, 4, 4, 12, 1.0)
    assert not scheduler.submit(0, first, pixels, 4, 4, 12, 1.0)  # mismo token: no se repite
    started.wait(5)
    assert scheduler.submit(1, second, pixels, 3, 4, 12, 1.0)  # queda en cola detrás de la primera
    assert scheduler.pending == 2 and scheduler.is_pending(1, second)
    scheduler.bump()  # cambió el zoom, se apagó el modo o se cerró el documento
    assert scheduler.pending == 0
    gate.set()
    scheduler.flush(wait=True)
    assert delivered == []  # nada obsoleto llega a la interfaz
    assert computed == [4]  # y lo que estaba en cola ni siquiera se calculó
    assert scheduler.submit(2, object(), pixels, 4, 4, 12, 1.0)  # la nueva generación sí funciona
    scheduler.flush(wait=True)
    assert delivered == [2]
    assert scheduler.shutdown() is True


def test_toggling_night_mode_off_discards_pending_work(qtbot: QtBot, tmp_path: Path) -> None:
    _window, viewer = _viewer(qtbot, tmp_path)
    viewer.set_night_mode(True)
    viewer.set_night_mode(False)
    viewer.flush_night_filter()
    assert viewer._night_images == {} and viewer._night_scheduler.pending == 0


def test_shutdown_waits_for_and_cleans_the_night_filter(qtbot: QtBot, tmp_path: Path) -> None:
    _window, viewer = _viewer(qtbot, tmp_path)
    viewer.set_night_mode(True)
    viewer.shutdown()
    assert viewer._night_scheduler.pending == 0 and viewer._night_images == {}
    assert viewer._night_scheduler._pool.activeThreadCount() == 0
    viewer.flush_night_filter()  # tras cerrar sigue siendo seguro


# -- miniaturas ----------------------------------------------------------------------------------------------


class _NoEngine:
    def open(self, path: Path) -> object:
        raise RuntimeError("sin motor: las miniaturas se entregan a mano")


def _panel(qtbot: QtBot, pages: int = 3) -> Any:
    from ui.viewer.thumbnail_panel import ThumbnailPanel

    panel = ThumbnailPanel(_NoEngine())  # type: ignore[arg-type]
    qtbot.addWidget(panel)
    panel.resize(170, 600)
    panel.show()
    panel.set_document(Path("a.pdf"), [(595.0, 842.0)] * pages)
    return panel


def _deliver_color(panel: Any, page: int, color: QColor) -> None:
    from application.ports.pdf_engine import RenderedPage

    width, height = 60, 84
    pixels = bytes([color.red(), color.green(), color.blue()]) * (width * height)
    panel._on_ready(panel._generation.value, page, RenderedPage(page, 1, width, height, pixels))


def _icon_image(panel: Any, row: int) -> QImage:
    from ui.viewer.thumbnail_panel import THUMB_HEIGHT, THUMB_WIDTH

    return panel.item(row).icon().pixmap(THUMB_WIDTH, THUMB_HEIGHT).toImage()


def test_thumbnails_follow_night_mode_and_restore_exactly(qtbot: QtBot) -> None:
    panel = _panel(qtbot)
    _deliver_color(panel, 0, QColor("#FFFFFF"))
    original_icon = _icon_image(panel, 0)
    placeholder_icon = _icon_image(panel, 1)
    assert not panel.night_mode
    panel.set_night_mode(True)
    assert panel.night_mode
    night_icon = _icon_image(panel, 0)
    assert night_icon != original_icon
    assert night_icon.pixelColor(night_icon.width() // 2, night_icon.height() // 2).name() == BG
    assert _icon_image(panel, 1).pixelColor(5, 5).name() == BG  # placeholder oscuro
    panel.set_night_mode(False)
    assert _icon_image(panel, 0) == original_icon  # píxeles originales exactos
    assert _icon_image(panel, 1) == placeholder_icon


def test_thumbnails_arriving_in_night_mode_are_filtered(qtbot: QtBot) -> None:
    panel = _panel(qtbot)
    panel.set_night_mode(True)
    _deliver_color(panel, 2, QColor("#000000"))  # texto negro -> claro
    icon = _icon_image(panel, 2)
    assert icon.pixelColor(icon.width() // 2, icon.height() // 2).name() == FG
    panel.set_night_mode(False)
    icon = _icon_image(panel, 2)
    assert icon.pixelColor(icon.width() // 2, icon.height() // 2).name() == "#000000"


def test_new_documents_start_with_night_placeholders_and_drop_the_originals(qtbot: QtBot) -> None:
    panel = _panel(qtbot)
    _deliver_color(panel, 0, QColor("#FFFFFF"))
    panel.set_night_mode(True)
    panel.set_document(Path("b.pdf"), [(595.0, 842.0)] * 2)  # otro PDF: la sesión sigue en modo nocturno
    assert panel._originals == {} and panel.night_mode
    assert _icon_image(panel, 0).pixelColor(5, 5).name() == BG
    panel.clear_document()
    assert panel._originals == {}


def test_main_window_keeps_viewer_and_thumbnails_in_sync(qtbot: QtBot, tmp_path: Path) -> None:
    window, viewer = _viewer(qtbot, tmp_path)
    thumbnails = window.thumbnails
    assert thumbnails is not None and not thumbnails.night_mode
    window.home_tab.night_button.click()
    assert viewer.night_mode and thumbnails.night_mode
    window.shortcut_night.activated.emit()
    assert not viewer.night_mode and not thumbnails.night_mode


def test_other_views_keep_the_real_colors_when_thumbnails_go_night(qtbot: QtBot) -> None:
    from ui.welcome.recent_card import RecentCard

    panel = _panel(qtbot)
    preview = PrintPreview()
    stamp = PageNumberPreview()
    card = RecentCard(Path("a.pdf"))
    for widget in (preview, stamp, card):
        qtbot.addWidget(widget)
        widget.show()
    before = [w.grab().toImage() for w in (preview, stamp, card)]
    panel.set_night_mode(True)
    assert [w.grab().toImage() for w in (preview, stamp, card)] == before

