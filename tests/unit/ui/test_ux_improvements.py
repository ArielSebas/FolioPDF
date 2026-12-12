"""Mejoras de UX: tooltips, tarjetas de "Unir", miniaturas de imágenes y vista previa del giro."""
from __future__ import annotations

import threading
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QPoint, QSize
from PySide6.QtWidgets import QListView, QToolButton
from pytestqt.qtbot import QtBot

from application.ports.pdf_engine import PdfInfo, RenderedPage
from ui import strings_es
from ui.main_window import MainWindow
from ui.widgets.image_list_widget import THUMBNAIL_SIZE, ImageListWidget, load_thumbnail
from ui.widgets.merge_list_widget import MergeListWidget

PAGES = 4
TIMEOUT_MS = 10_000


class _Handle:
    def __init__(self) -> None:
        self.info = PdfInfo(PAGES, False, False, True)

    def close(self) -> None:
        pass


class _Engine:
    def open(self, path: Path) -> _Handle:
        return _Handle()

    def page_size_pt(self, doc: object, index: int) -> tuple[float, float]:
        return 300.0, 400.0

    def render_page(self, doc: object, index: int, zoom_key: int) -> RenderedPage:
        width, height = 30, 40
        return RenderedPage(index, zoom_key, width, height, b"\x80" * (width * height * 3))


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


def test_split_and_extract_tooltips_are_clear_and_short() -> None:
    assert strings_es.Ribbon.SPLIT.label == "Dividir en PDFs"
    assert strings_es.Ribbon.EXTRACT.label == "Extraer a 1 PDF"
    assert "un PDF separado por cada rango" in strings_es.Ribbon.SPLIT.tooltip
    assert "único PDF nuevo" in strings_es.Ribbon.EXTRACT.tooltip
    for text in (
        strings_es.Ribbon.SPLIT.tooltip,
        strings_es.Ribbon.EXTRACT.tooltip,
        strings_es.Ribbon.ROTATE_PREVIEW_BADGE,
    ):
        assert len(text) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS


def test_merge_list_shows_horizontal_cards_with_pdf_icon(qtbot: QtBot) -> None:
    cards = MergeListWidget(max_files=3)
    qtbot.addWidget(cards)
    cards.add_paths([Path("a.pdf"), Path("b.pdf"), Path("c.pdf"), Path("d.pdf")])
    assert cards.viewMode() is QListView.ViewMode.IconMode
    assert cards.flow() is QListView.Flow.LeftToRight and not cards.isWrapping()
    assert cards.count() == 3  # respeta el máximo
    assert all(not cards.item(row).icon().isNull() for row in range(3))
    assert cards.item(0).toolTip() == f"{Path('a.pdf')}\nPáginas: Todas"  # ruta y páginas


def test_reordering_cards_keeps_icons_and_uses_horizontal_position(qtbot: QtBot) -> None:
    cards = MergeListWidget()
    qtbot.addWidget(cards)
    cards.resize(600, 120)
    cards.show()
    cards.add_paths([Path("uno.pdf"), Path("dos.pdf"), Path("tres.pdf")])
    first_icon = cards.item(0).icon().cacheKey()
    cards.move_to(0, 2)
    assert [p.name for p in cards.paths()] == ["dos.pdf", "tres.pdf", "uno.pdf"]
    assert cards.item(2).icon().cacheKey() == first_icon
    rect = cards.visualItemRect(cards.item(0))
    assert cards.target_row_for(QPoint(rect.left() + 2, rect.center().y())) == 0
    assert cards.target_row_for(QPoint(rect.right() - 2, rect.center().y())) == 1


def test_image_thumbnails_are_real_and_scaled(qtbot: QtBot, tmp_path: Path) -> None:
    paths = []
    for index, size in enumerate(((3000, 2000), (600, 900))):
        path = tmp_path / f"foto{index}.jpg"
        Image.new("RGB", size, (200, 40 * index, 60)).save(path)
        paths.append(path)
    thumb = load_thumbnail(paths[0])
    assert thumb is not None
    assert thumb.width() <= THUMBNAIL_SIZE.width() and thumb.height() <= THUMBNAIL_SIZE.height()
    images = ImageListWidget(max_images=200)
    qtbot.addWidget(images)
    images.add_paths(paths)
    assert images.wait_for_thumbnails()
    assert images.loaded_count() == 2
    assert images.item(0).icon().actualSize(QSize(200, 200)).width() <= THUMBNAIL_SIZE.width()


def test_thumbnail_loading_runs_off_the_ui_thread(qtbot: QtBot, tmp_path: Path) -> None:
    path = tmp_path / "foto.png"
    Image.new("RGB", (400, 300), (10, 120, 200)).save(path)
    seen: list[str] = []
    import ui.widgets.image_list_widget as module

    original = module.load_thumbnail

    def spy(p: Path, size: QSize = THUMBNAIL_SIZE) -> object:
        seen.append(threading.current_thread().name)
        return original(p, size)

    module.load_thumbnail = spy  # type: ignore[assignment]
    try:
        images = ImageListWidget()
        qtbot.addWidget(images)
        images.add_paths([path])
        assert images.wait_for_thumbnails()
    finally:
        module.load_thumbnail = original
    assert seen and threading.main_thread().name not in seen
    assert images.loaded_count() == 1


def _window_with_document(qtbot: QtBot, tmp_path: Path) -> MainWindow:
    window = MainWindow(
        validate_pdf=lambda path: PdfInfo(PAGES, False, False, True),
        pdf_engine=_Engine(),  # type: ignore[arg-type]
        page_cache=_Cache(),
        show_message=lambda text: None,
    )
    qtbot.addWidget(window)
    window.resize(1000, 700)
    window.show()
    assert window.open_pdf(tmp_path / "doc.pdf")
    assert window.viewer is not None
    qtbot.waitUntil(lambda: window.viewer is not None and window.viewer.has_document(), timeout=TIMEOUT_MS)
    return window


class _Actions:
    """Acciones falsas: registran las llamadas y simulan que la operación se lanza."""

    def __init__(self, window: MainWindow) -> None:
        self.window = window
        self.rotations: list[tuple[str, int]] = []
        self.launch = True

    def rotate(self, range_text: str, angle: int) -> None:
        self.rotations.append((range_text, angle))
        if self.launch:
            self.window.set_operation_running(True)

    def shutdown(self) -> bool:
        return True

    def __getattr__(self, name: str) -> object:
        return lambda *args, **kwargs: None


def test_typing_a_range_does_not_rotate_and_the_menu_offers_three_turns(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window = _window_with_document(qtbot, tmp_path)
    viewer = window.viewer
    assert viewer is not None
    organize = window.organize_tab
    window.ribbon.setCurrentWidget(organize)
    assert not hasattr(organize, "angle_combo")  # ya no hay selector fijo de giro
    assert organize.rotate_button.popupMode() is QToolButton.ToolButtonPopupMode.MenuButtonPopup
    assert [action.text() for action in organize.rotate_menu.actions()] == [
        "90° a la derecha",
        "180°",
        "90° a la izquierda",
    ]
    organize.range_edit.setText("1-2, 3-4")
    assert viewer.rotation_preview == {}
    assert organize.preview_box.isHidden()
    assert not organize.save_rotation_button.isEnabled()
    assert organize.save_rotation_button.toolTip() == strings_es.Ribbon.SAVE_ROTATION_NEEDS_PREVIEW


def test_rotate_button_previews_and_accumulates_on_the_same_pages(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window = _window_with_document(qtbot, tmp_path)
    viewer = window.viewer
    assert viewer is not None
    organize = window.organize_tab
    window.ribbon.setCurrentWidget(organize)
    portrait = viewer.page_size_px(0)
    organize.range_edit.setText("1-2")
    organize.rotate_button.click()
    assert viewer.rotation_preview == {0: 90, 1: 90}
    assert viewer.page_size_px(0) == (portrait[1], portrait[0])
    assert window.rotation_preview_state == ("1-2", 90)
    assert organize.save_rotation_button.isEnabled() and not organize.preview_box.isHidden()
    organize.rotate_button.click()
    assert viewer.rotation_preview == {0: 180, 1: 180}
    organize.rotate_button.click()
    organize.rotate_button.click()  # 360° = 0°: se quita la vista previa
    assert viewer.rotation_preview == {} and window.rotation_preview_state is None
    assert not organize.save_rotation_button.isEnabled()


def test_empty_range_means_all_pages_and_a_new_range_replaces(qtbot: QtBot, tmp_path: Path) -> None:
    messages: list[str] = []
    window = _window_with_document(qtbot, tmp_path)
    window._show_message = messages.append  # type: ignore[method-assign]
    viewer = window.viewer
    assert viewer is not None
    organize = window.organize_tab
    window.ribbon.setCurrentWidget(organize)
    organize.rotate_actions[-90].trigger()  # elegir en el menú gira al momento
    assert viewer.rotation_preview == {page: 270 for page in range(PAGES)}
    assert window.rotation_preview_state == ("", 270)
    organize.range_edit.setText("3")
    organize.rotate_actions[180].trigger()  # otras páginas: reemplaza
    assert viewer.rotation_preview == {2: 180}
    organize.rotate_actions[90].trigger()  # mismas páginas: acumula
    assert viewer.rotation_preview == {2: 270}
    organize.rotate_button.click()  # la parte principal suma 90°: vuelve a 0° y se quita
    assert viewer.rotation_preview == {}
    organize.rotate_button.click()
    assert viewer.rotation_preview == {2: 90}
    organize.range_edit.setText("1-99")
    organize.rotate_button.click()  # rango no válido: mensaje y la vista previa no cambia
    assert messages and "4" in messages[-1]
    assert viewer.rotation_preview == {2: 90}


def test_save_rotation_launches_the_effective_angle_and_clears_on_success(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window = _window_with_document(qtbot, tmp_path)
    actions = _Actions(window)
    window.bind_operations(actions)  # type: ignore[arg-type]
    viewer = window.viewer
    assert viewer is not None
    organize = window.organize_tab
    window.ribbon.setCurrentWidget(organize)
    organize.range_edit.setText("2")
    organize.rotate_button.click()
    organize.rotate_button.click()
    organize.range_edit.setText("1-4")  # editar el campo después no cambia lo que se guarda
    organize.save_rotation_button.click()
    assert actions.rotations == [("2", 180)]
    assert viewer.rotation_preview == {1: 180}  # sigue visible mientras se guarda
    window.set_operation_running(False)
    window.show_result([tmp_path / "girado.pdf"])
    assert viewer.rotation_preview == {} and window.rotation_preview_state is None


def test_save_rotation_keeps_preview_if_cancelled_or_failed(qtbot: QtBot, tmp_path: Path) -> None:
    window = _window_with_document(qtbot, tmp_path)
    actions = _Actions(window)
    window.bind_operations(actions)  # type: ignore[arg-type]
    viewer = window.viewer
    assert viewer is not None
    organize = window.organize_tab
    window.ribbon.setCurrentWidget(organize)
    organize.range_edit.setText("1")
    organize.rotate_button.click()
    actions.launch = False  # la persona cancela el diálogo de guardar
    organize.save_rotation_button.click()
    assert viewer.rotation_preview == {0: 90}
    actions.launch = True
    organize.save_rotation_button.click()
    window.set_operation_running(False)  # la operación falla: no llega resultado
    qtbot.wait(20)
    window.show_result([tmp_path / "otro.pdf"])  # un resultado posterior no la borra
    assert viewer.rotation_preview == {0: 90}


def test_preview_is_discarded_manually_on_tab_change_and_on_other_document(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window = _window_with_document(qtbot, tmp_path)
    viewer = window.viewer
    assert viewer is not None
    organize = window.organize_tab
    window.ribbon.setCurrentWidget(organize)
    organize.range_edit.setText("3")
    organize.rotate_button.click()
    organize.discard_button.click()
    assert viewer.rotation_preview == {} and organize.preview_box.isHidden()
    organize.rotate_button.click()
    window.ribbon.setCurrentWidget(window.home_tab)
    assert viewer.rotation_preview == {} and window.rotation_preview_state is None
    window.ribbon.setCurrentWidget(organize)
    assert viewer.rotation_preview == {}  # al volver no reaparece sola
    organize.range_edit.setText("1")
    organize.rotate_button.click()
    assert window.open_pdf(tmp_path / "otro.pdf")
    assert viewer.rotation_preview == {} and organize.range_text() == ""
    assert organize.preview_box.isHidden() and not organize.save_rotation_button.isEnabled()


def test_minimum_width_fits_every_ribbon_label_and_keeps_feedback_visible(
    qtbot: QtBot, tmp_path: Path
) -> None:
    from ui.main_window import MAX_MIN_WINDOW_WIDTH
    from ui.ribbon.tool_button import RibbonToolButton

    window = _window_with_document(qtbot, tmp_path)
    window.resize(window.minimumSize())
    qtbot.wait(20)
    assert window.minimumWidth() <= MAX_MIN_WINDOW_WIDTH
    for tab in (window.home_tab, window.merge_tab, window.organize_tab, window.convert_tab, window.tools_tab):
        window.ribbon.setCurrentWidget(tab)
        qtbot.wait(10)
        squeezed = [
            button.text()
            for button in tab.findChildren(RibbonToolButton)
            if button.width() < button.minimumSizeHint().width()
        ]
        assert squeezed == []
        feedback = window.ribbon.feedback_button
        assert feedback.isVisible()
        assert feedback.mapTo(window, feedback.rect().topRight()).x() <= window.width()

def test_split_organize_buttons_use_the_new_labels_and_tooltips(qtbot: QtBot) -> None:
    from ui.ribbon.tab_split_organize import SplitOrganizeTab
    from ui.welcome.welcome_view import WelcomeView

    tab = SplitOrganizeTab()
    qtbot.addWidget(tab)
    tab.set_document_open(True, PAGES)
    assert tab.split_button.text() == "Dividir en PDFs"
    assert tab.extract_button.text() == "Extraer a 1 PDF"
    assert tab.split_button.toolTip() == strings_es.Ribbon.SPLIT.tooltip
    assert tab.extract_button.toolTip() == strings_es.Ribbon.EXTRACT.tooltip
    assert tab.range_edit.toolTip() == strings_es.Ribbon.RANGE_TOOLTIP
    assert len(strings_es.Ribbon.RANGE_TOOLTIP) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
    welcome = WelcomeView()
    qtbot.addWidget(welcome)
    assert welcome.split_button.text() == "Dividir en PDFs"
    assert "Cortar páginas" not in {strings_es.Ribbon.SPLIT.label, strings_es.Welcome.SPLIT.label}
    assert "Extraer páginas" != strings_es.Ribbon.EXTRACT.label
