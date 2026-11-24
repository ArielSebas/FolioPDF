""""Abrir carpeta" con rutas difíciles y nitidez del visor en pantallas HiDPI."""
from __future__ import annotations

import ntpath
from pathlib import Path

import pytest
from PySide6.QtCore import QUrl
from pytestqt.qtbot import QtBot

from application.ports.pdf_engine import PdfInfo, RenderedPage
from ui.adapters.qt_shell_opener import EXPLORER, QtShellOpener, reveal_command_line, windows_path
from ui.viewer.viewer_widget import (
    MAX_HIDPI_RENDER_CENTI,
    MAX_RENDER_SIDE_PX,
    ViewerWidget,
    render_zoom_key,
)
from ui.widgets.confirmation_panel import ConfirmationPanel

DIFFICULT_NAMES = (
    "Informe anual (unido).pdf",
    "Contratos 2025 (copia) [final].pdf",
    "Presentación añadida – versión ñ.pdf",
)


class _Launcher:
    def __init__(self, started: bool = True) -> None:
        self.calls: list[tuple[str, str]] = []
        self._started = started

    def __call__(self, program: str, native_arguments: str) -> bool:
        self.calls.append((program, native_arguments))
        return self._started


class _UrlOpener:
    def __init__(self) -> None:
        self.urls: list[QUrl] = []

    def __call__(self, url: QUrl) -> bool:
        self.urls.append(url)
        return True


def _opener() -> tuple[QtShellOpener, _Launcher, _UrlOpener]:
    launcher, urls = _Launcher(), _UrlOpener()
    return QtShellOpener(launcher=launcher, url_opener=urls), launcher, urls


@pytest.mark.parametrize("name", DIFFICULT_NAMES)
def test_reveal_file_selects_it_with_the_switch_outside_the_quotes(tmp_path: Path, name: str) -> None:
    folder = tmp_path / "Mis descargas (trabajo) ñ"
    folder.mkdir()
    target = folder / name
    target.write_bytes(b"%PDF-")
    opener, launcher, urls = _opener()
    opener.reveal_in_folder(target)
    assert urls.urls == []
    [(program, arguments)] = launcher.calls
    assert program == EXPLORER
    # Forma que entiende el Explorador: el modificador fuera y solo la ruta entre comillas.
    assert arguments == f'/select,"{windows_path(target)}"'
    assert arguments.startswith('/select,"') and arguments.endswith('"')
    assert "/" not in arguments.removeprefix("/select,")  # separadores de Windows
    assert name in arguments


def test_windows_path_normalises_separators(tmp_path: Path) -> None:
    mixed = Path(str(tmp_path).replace("\\", "/")) / "a b" / ".." / "c (1).pdf"
    assert windows_path(mixed) == ntpath.normpath(str(tmp_path / "c (1).pdf"))
    assert "/" not in windows_path(mixed)


@pytest.mark.parametrize("name", ["PDF cortados (2)", "Imágenes – exportación ñ", "carpeta normal"])
def test_reveal_folder_opens_that_folder_directly(tmp_path: Path, name: str) -> None:
    folder = tmp_path / name
    folder.mkdir()
    opener, launcher, urls = _opener()
    opener.reveal_in_folder(folder)
    assert launcher.calls == []
    [url] = urls.urls
    assert ntpath.normcase(url.toLocalFile().replace("/", "\\")) == ntpath.normcase(windows_path(folder))


def test_missing_items_and_launch_failures_raise(tmp_path: Path) -> None:
    opener, launcher, _urls = _opener()
    with pytest.raises(FileNotFoundError):
        opener.reveal_in_folder(tmp_path / "no existe (1).pdf")
    assert launcher.calls == []
    target = tmp_path / "x.pdf"
    target.write_bytes(b"%PDF-")
    failing = QtShellOpener(launcher=_Launcher(started=False), url_opener=_UrlOpener())
    with pytest.raises(OSError):
        failing.reveal_in_folder(target)


def test_confirmation_panel_reveals_the_real_file_and_folder(qtbot: QtBot, tmp_path: Path) -> None:
    folder = tmp_path / "Downloads (usuario)"
    folder.mkdir()
    single = folder / "Informe (unido) añadido.pdf"
    single.write_bytes(b"%PDF-")
    opener, launcher, urls = _opener()
    panel = ConfirmationPanel(opener)
    qtbot.addWidget(panel)
    panel.show_result([single])
    assert panel.open_folder()
    assert launcher.calls == [(EXPLORER, reveal_command_line(single))]
    split_dir = folder / "Informe (cortado)"
    split_dir.mkdir()
    parts = [split_dir / "Informe_001.pdf", split_dir / "Informe_002.pdf"]
    for part in parts:
        part.write_bytes(b"%PDF-")
    panel.show_result(parts)
    assert panel.open_folder()
    assert ntpath.normcase(urls.urls[-1].toLocalFile().replace("/", "\\")) == ntpath.normcase(
        windows_path(split_dir)
    )


# -- Nitidez HiDPI ---------------------------------------------------------------------------


def test_render_scale_multiplies_by_the_device_pixel_ratio() -> None:
    a4_side = 842.0
    assert render_zoom_key(10_000, 1.0, a4_side) == 10_000  # pantalla normal: igual que antes
    assert render_zoom_key(10_000, 1.5, a4_side) == 15_000
    assert render_zoom_key(10_000, 2.0, a4_side) == 20_000
    assert render_zoom_key(12_500, 1.25, a4_side) == 15_625


def test_render_scale_is_capped_but_never_below_the_logical_zoom() -> None:
    a4_side = 842.0
    assert render_zoom_key(20_000, 2.0, a4_side) == MAX_HIDPI_RENDER_CENTI  # 400 % pedido → 300 %
    assert render_zoom_key(40_000, 2.0, a4_side) == 40_000  # el zoom lógico manda
    poster_side = 3_000.0  # una página enorme limita por píxeles por lado
    key = render_zoom_key(10_000, 2.0, poster_side)
    assert key == int(MAX_RENDER_SIDE_PX * 10_000 / poster_side)
    assert round(poster_side * key / 10_000) <= MAX_RENDER_SIDE_PX


class _Engine:
    def __init__(self) -> None:
        self.zoom_keys: list[int] = []

    def open(self, path: Path) -> object:
        class _Handle:
            info = PdfInfo(3, False, False, True)

            def close(self) -> None:
                pass

        return _Handle()

    def page_size_pt(self, doc: object, index: int) -> tuple[float, float]:
        return 595.0, 842.0

    def render_page(self, doc: object, index: int, zoom_key: int) -> RenderedPage:
        self.zoom_keys.append(zoom_key)
        width, height = round(595 * zoom_key / 10_000), round(842 * zoom_key / 10_000)
        return RenderedPage(index, zoom_key, width, height, b"\xff" * (width * height * 3))


class _Cache:
    def __init__(self) -> None:
        self.items: dict[tuple[int, int], RenderedPage] = {}

    @property
    def capacity(self) -> int:
        return 20

    def get(self, key: tuple[int, int]) -> RenderedPage | None:
        return self.items.get(key)

    def put(self, key: tuple[int, int], value: RenderedPage) -> None:
        self.items[key] = value

    def invalidate_except(self, zoom_key: int) -> None:
        self.items = {k: v for k, v in self.items.items() if k[1] == zoom_key}

    def clear(self) -> None:
        self.items.clear()

    def __len__(self) -> int:
        return len(self.items)


def test_viewer_requests_hidpi_renders_and_keeps_logical_layout(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, cache = _Engine(), _Cache()
    viewer = ViewerWidget(engine, cache)  # type: ignore[arg-type]
    qtbot.addWidget(viewer)
    monkeypatch.setattr(viewer, "devicePixelRatioF", lambda: 2.0)
    viewer.resize(800, 600)
    viewer.show()
    viewer.open_document(Path("doc.pdf"))
    qtbot.waitUntil(lambda: viewer.has_document() and len(cache) > 0, timeout=10_000)
    assert viewer.render_key == 20_000 and set(engine.zoom_keys) == {20_000}
    assert viewer.page_size_px(0) == (595, 842)  # el tamaño en pantalla no cambia
    qtbot.waitUntil(lambda: 0 in viewer._images, timeout=10_000)
    image = viewer._images[0]
    assert image.devicePixelRatio() == pytest.approx(2.0)
    assert (image.width(), image.height()) == (1190, 1684)
    assert all(key[1] == 20_000 for key in cache.items)

    viewer.set_zoom(20_000)  # 200 % en DPR 2 pediría 400 %: se limita a 300 %
    qtbot.waitUntil(lambda: viewer.render_key == MAX_HIDPI_RENDER_CENTI, timeout=10_000)
    qtbot.waitUntil(lambda: MAX_HIDPI_RENDER_CENTI in engine.zoom_keys, timeout=10_000)
    qtbot.waitUntil(lambda: 0 in viewer._images, timeout=10_000)
    assert viewer._images[0].devicePixelRatio() == pytest.approx(1.5)
    assert all(key[1] == MAX_HIDPI_RENDER_CENTI for key in cache.items)
    viewer.shutdown()
