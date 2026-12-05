"""Pulido final: diálogos de tamaño fijo, atajos, entradas del índice y selección en «Unir»."""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QColor, QDropEvent, QFontMetrics, QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel
from pytestqt.qtbot import QtBot

from application.use_cases.send_feedback import CopyFeedback, SendFeedback
from domain.toc import TocEntry
from tests.unit.ui.test_feedback_dialog_modes import Clipboard, Port
from ui import strings_es
from ui.dialogs.about_dialog import AboutDialog
from ui.dialogs.feedback_dialog import FeedbackDialog
from ui.dialogs.shortcuts_dialog import ShortcutsDialog
from ui.ribbon.icons import ICON_NAMES, make_icon
from ui.styles.loader import current_tokens
from ui.ribbon.tab_merge import MergeTab
from ui.viewer.toc_panel import TocPanel, toc_row_layout
from ui.widgets.merge_list_widget import MergeListWidget

NO_MOD = Qt.KeyboardModifier.NoModifier
LEFT = Qt.MouseButton.LeftButton

# -- 1 y 2. Diálogos de atajos y «Acerca de» ---------------------------------------------------


def _assert_fixed(dialog: AboutDialog | ShortcutsDialog) -> None:
    dialog.show()
    QApplication.processEvents()
    size = dialog.size()
    assert dialog.minimumSize() == dialog.maximumSize() == size  # tamaño fijo
    dialog.resize(size.width() + 600, size.height() + 600)
    QApplication.processEvents()
    assert dialog.size() == size  # no se estira


def test_about_dialog_has_a_fixed_size_and_does_not_clip_its_texts(qtbot: QtBot) -> None:
    dialog = AboutDialog("1.0", lambda url: True)
    qtbot.addWidget(dialog)
    _assert_fixed(dialog)
    for label in dialog.findChildren(QLabel):
        if label.wordWrap() and label.isVisible() and label.text():
            assert label.height() >= label.heightForWidth(label.width())
    assert dialog.close_button.isVisible() and dialog.shortcuts_button.isVisible()
    assert dialog.close_button.geometry().bottom() <= dialog.rect().bottom()


def test_shortcuts_dialog_has_a_fixed_size_that_fits_the_screen(qtbot: QtBot) -> None:
    dialog = ShortcutsDialog()
    qtbot.addWidget(dialog)
    _assert_fixed(dialog)
    screen = QGuiApplication.primaryScreen()
    assert screen is not None
    assert dialog.height() <= screen.availableGeometry().height()
    assert dialog.close_button.geometry().bottom() <= dialog.rect().bottom()
    for label in dialog.key_labels:  # las teclas caben enteras en su columna
        assert label.sizeHint().width() <= label.parentWidget().width()  # type: ignore[union-attr]


def test_feedback_dialog_stays_resizable(qtbot: QtBot) -> None:
    dialog = FeedbackDialog(
        SendFeedback(Port()), CopyFeedback(Clipboard()), "1.0", mail_configured=True
    )
    qtbot.addWidget(dialog)
    dialog.show()
    before = dialog.size()
    dialog.resize(before.width() + 120, before.height() + 90)
    QApplication.processEvents()
    assert dialog.size().width() > before.width()
    assert dialog.minimumSize() != dialog.maximumSize()


def test_shortcut_categories_are_headings_and_keys_are_badges(qtbot: QtBot) -> None:
    dialog = ShortcutsDialog()
    qtbot.addWidget(dialog)
    assert [label.text() for label in dialog.group_labels] == [
        "Visor y zoom",
        "Búsqueda",
        "Miniaturas y selección",
        "Unir e Imágenes a PDF",
    ]
    assert all(label.objectName() == "shortcutGroup" for label in dialog.group_labels)
    assert all(label.objectName() == "shortcutKey" for label in dialog.key_labels)
    assert all(row.objectName() == "shortcutRow" for row in dialog.rows)
    assert len(dialog.rows) == len(dialog.key_labels) == len(dialog.action_labels)
    merge = dict(strings_es.Shortcuts.GROUPS)["Unir e Imágenes a PDF"]
    keys = [k for k, _action in merge]
    assert {"Ctrl + clic", "Shift + clic", "Supr  /  Backspace"} <= set(keys)
    text = "\n".join(label.text() for label in dialog.action_labels)
    assert "Quitar de la lista los archivos seleccionados" in text


def test_stylesheet_styles_shortcut_headings_rows_and_keys() -> None:
    sheet = (Path(__file__).parents[3] / "src" / "ui" / "styles" / "folio.qss").read_text(
        encoding="utf-8"
    )
    for selector in ("QLabel#shortcutGroup", "QFrame#shortcutRow", "QLabel#shortcutKey"):
        assert selector in sheet
    assert "border-bottom" in sheet.split("QLabel#shortcutGroup", 1)[1].split("}", 1)[0]
    assert "border-radius" in sheet.split("QLabel#shortcutKey", 1)[1].split("}", 1)[0]


# -- 3. Panel de índice ------------------------------------------------------------------------

LONG_TITLE = "Un título de capítulo muy largo que no cabe en una sola línea del panel del índice"


def _toc_panel(qtbot: QtBot, width: int = 260) -> TocPanel:
    panel = TocPanel()
    qtbot.addWidget(panel)
    panel.resize(width, 400)
    panel.set_entries(
        [
            TocEntry(level=1, title="Corto", page_index=0),
            TocEntry(level=1, title=LONG_TITLE, page_index=11),
            TocEntry(level=2, title="Sub", page_index=122),
        ]
    )
    panel.show()
    QApplication.processEvents()
    return panel


@pytest.mark.parametrize("width", [120, 180, 260, 400])
@pytest.mark.parametrize("page", ["1", "42", "1234"])
def test_title_column_and_page_number_never_overlap(qtbot: QtBot, width: int, page: str) -> None:
    metrics = QFontMetrics(QApplication.font())
    row = toc_row_layout(width, metrics, LONG_TITLE, page)
    # [margen][título][hueco + número][margen] cabe en el ancho (salvo el mínimo del título)
    assert row.title_width + row.page_width + 16 <= width or row.title_width == 40
    assert row.page_width >= metrics.horizontalAdvance(page) + 10
    one_line = toc_row_layout(width, metrics, "A", page)
    assert row.row_height >= one_line.row_height


def test_toc_rows_are_separated_and_taller_when_the_title_wraps(qtbot: QtBot) -> None:
    panel = _toc_panel(qtbot)
    tree = panel.tree
    short, long, sub = tree.topLevelItem(0), tree.topLevelItem(1), tree.topLevelItem(1).child(0)
    assert short is not None and long is not None and sub is not None
    assert tree.visualItemRect(long).height() > tree.visualItemRect(short).height()
    metrics = tree.fontMetrics()
    # Una sola línea: altura = texto + relleno vertical claro (más aire que antes).
    assert tree.visualItemRect(short).height() >= metrics.height() + 12
    # Línea inferior sutil (token ``border_subtle``) al pie de cada entrada.
    image = tree.viewport().grab().toImage()
    for item in (short, long):
        rect = tree.visualItemRect(item)
        assert image.pixelColor(rect.left() + 30, rect.bottom()) == QColor(current_tokens().border_subtle)


def test_toc_page_numbers_are_kept_tooltips_and_click_still_work(qtbot: QtBot) -> None:
    panel = _toc_panel(qtbot)
    tree = panel.tree
    long = tree.topLevelItem(1)
    assert long is not None
    assert LONG_TITLE in long.toolTip(0) and "12" in long.toolTip(0)
    assert long.data(0, Qt.ItemDataRole.UserRole) == 12
    assert len(tree.toolTip()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
    pages: list[int] = []
    panel.page_requested.connect(pages.append)
    QTest.mouseClick(tree.viewport(), LEFT, NO_MOD, tree.visualItemRect(long).center())
    assert pages == [12]
    assert tree.horizontalScrollBar().maximum() == 0


def test_toc_page_number_is_painted_on_the_right_side(qtbot: QtBot) -> None:
    panel = _toc_panel(qtbot)
    tree = panel.tree
    sub = tree.topLevelItem(1).child(0)  # «Sub», página 123
    assert sub is not None
    image = tree.viewport().grab().toImage()
    rect = tree.visualItemRect(sub)

    def ink(x_from: int, x_to: int) -> bool:
        return any(
            image.pixelColor(x, y).lightness() < 205
            for x in range(x_from, x_to)
            for y in range(rect.top() + 3, rect.bottom() - 3)
        )

    right = rect.right()
    assert ink(right - 30, right)  # el número de página está pegado a la derecha
    assert not ink(rect.left() + 60, right - 40)  # y entre título y número hay espacio libre


# -- 4. Selección múltiple y borrado en «Unir» -------------------------------------------------


def _names(widget: MergeListWidget) -> list[str]:
    return [path.name for path in widget.paths()]


def _tab(qtbot: QtBot, count: int = 5) -> MergeTab:
    tab = MergeTab()
    qtbot.addWidget(tab)
    tab.resize(1100, 160)
    tab.show()
    tab.add_files([Path(f"{n}.pdf") for n in "abcdefghij"[:count]])
    QApplication.processEvents()
    return tab


def _center(widget: MergeListWidget, row: int) -> QPoint:
    return widget.visualItemRect(widget.item(row)).center()


def _selected_rows(widget: MergeListWidget) -> list[int]:
    return sorted(widget.row(item) for item in widget.selectedItems())


def test_ctrl_click_and_shift_click_select_multiple_pdfs(qtbot: QtBot) -> None:
    tab = _tab(qtbot)
    widget = tab.list_widget
    view = widget.viewport()
    QTest.mouseClick(view, LEFT, NO_MOD, _center(widget, 0))
    QTest.mouseClick(view, LEFT, Qt.KeyboardModifier.ControlModifier, _center(widget, 2))
    QTest.mouseClick(view, LEFT, Qt.KeyboardModifier.ControlModifier, _center(widget, 4))
    assert _selected_rows(widget) == [0, 2, 4]
    QTest.mouseClick(view, LEFT, Qt.KeyboardModifier.ControlModifier, _center(widget, 2))
    assert _selected_rows(widget) == [0, 4]  # Ctrl + clic también quita
    QTest.mouseClick(view, LEFT, NO_MOD, _center(widget, 1))
    QTest.mouseClick(view, LEFT, Qt.KeyboardModifier.ShiftModifier, _center(widget, 3))
    assert _selected_rows(widget) == [1, 2, 3]


def test_rubber_band_from_the_empty_background_selects_cards(qtbot: QtBot) -> None:
    tab = _tab(qtbot, 4)
    widget = tab.list_widget
    view = widget.viewport()
    last = widget.visualItemRect(widget.item(3))
    start = QPoint(last.right() + 80, 4)  # fondo vacío a la derecha de las tarjetas
    end = QPoint(widget.visualItemRect(widget.item(1)).center().x(), last.bottom() - 4)
    QTest.mousePress(view, LEFT, NO_MOD, start)
    for step in range(1, 11):
        point = QPoint(
            start.x() + (end.x() - start.x()) * step // 10,
            start.y() + (end.y() - start.y()) * step // 10,
        )
        QTest.mouseMove(view, point)
        QApplication.processEvents()
    QTest.mouseRelease(view, LEFT, NO_MOD, end)
    assert _selected_rows(widget) == [1, 2, 3]


def test_pressing_on_a_card_selects_it_and_does_not_start_a_rubber_band(qtbot: QtBot) -> None:
    tab = _tab(qtbot, 4)
    widget = tab.list_widget
    QTest.mouseClick(widget.viewport(), LEFT, NO_MOD, _center(widget, 1))
    QTest.mousePress(widget.viewport(), LEFT, NO_MOD, _center(widget, 2))
    assert _selected_rows(widget) == [2]
    assert widget.state() is not widget.State.DragSelectingState
    QTest.mouseRelease(widget.viewport(), LEFT, NO_MOD, _center(widget, 2))
    assert widget.dragEnabled() and widget.acceptDrops()


def test_remove_button_removes_every_selected_pdf(qtbot: QtBot) -> None:
    tab = _tab(qtbot)
    assert not tab.remove_button.isEnabled()
    widget = tab.list_widget
    widget.item(1).setSelected(True)
    widget.item(3).setSelected(True)
    assert tab.remove_button.isEnabled()
    changes: list[int] = []
    tab.order_changed.connect(lambda: changes.append(1))
    tab.remove_button.click()
    assert _names(widget) == ["a.pdf", "c.pdf", "e.pdf"]
    assert len(changes) == 1
    assert not tab.remove_button.isEnabled()
    widget.item(0).setSelected(True)
    tab.remove_button.click()  # un solo PDF sigue funcionando
    assert _names(widget) == ["c.pdf", "e.pdf"]


@pytest.mark.parametrize("key", [Qt.Key.Key_Delete, Qt.Key.Key_Backspace])
def test_delete_and_backspace_remove_selected_pdfs_when_the_list_has_focus(
    qtbot: QtBot, key: Qt.Key
) -> None:
    tab = _tab(qtbot)
    widget = tab.list_widget
    widget.setFocus()
    widget.item(0).setSelected(True)
    widget.item(2).setSelected(True)
    QTest.keyClick(widget, key)
    assert _names(widget) == ["b.pdf", "d.pdf", "e.pdf"]
    QTest.keyClick(widget, key)  # sin selección no hace nada
    assert _names(widget) == ["b.pdf", "d.pdf", "e.pdf"]


def test_remove_all_button_state_and_effect(qtbot: QtBot) -> None:
    tab = MergeTab()
    qtbot.addWidget(tab)
    tab.show()
    button = tab.remove_all_button
    assert button.text() == "Quitar todo" and not button.icon().isNull()
    assert "remove_all" in ICON_NAMES and not make_icon("remove_all").isNull()
    assert 0 < len(button.toolTip()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
    assert not button.isEnabled()  # lista vacía
    tab.add_files([Path("a.pdf"), Path("b.pdf"), Path("c.pdf")])
    assert button.isEnabled()
    tab.set_operation_enabled(False)  # operación en curso
    assert not button.isEnabled() and not tab.remove_button.isEnabled()
    tab.set_operation_enabled(True)
    assert button.isEnabled()
    changes: list[int] = []
    tab.order_changed.connect(lambda: changes.append(1))
    button.click()
    assert tab.files() == [] and tab.list_widget.count() == 0
    assert changes == [1]
    assert not button.isEnabled() and not tab.merge_button.isEnabled()


def test_remove_all_keeps_the_open_viewer_document(qtbot: QtBot, tmp_path: Path) -> None:
    from tests.unit.ui.test_search_and_toc import _ready

    window = _ready(qtbot, tmp_path)
    document = window.document_path
    assert document is not None
    window.ribbon.setCurrentWidget(window.merge_tab)
    window.merge_tab.add_files([Path("a.pdf"), Path("b.pdf")])
    window.merge_tab.remove_all_button.click()
    assert window.merge_tab.files() == []
    assert window.document_path == document and window.viewer is not None


def test_reordering_cards_still_works_with_multi_selection(qtbot: QtBot) -> None:
    tab = _tab(qtbot, 4)
    widget = tab.list_widget
    moves: list[int] = []
    widget.order_changed.connect(lambda: moves.append(1))
    widget.move_to(0, 2)
    assert _names(widget) == ["b.pdf", "c.pdf", "a.pdf", "d.pdf"]
    assert moves == [1]
    rect = widget.visualItemRect(widget.item(0))
    assert widget.target_row_for(QPoint(rect.left() + 2, rect.center().y())) == 0
    assert widget.target_row_for(QPoint(rect.right() - 2, rect.center().y())) == 1


def test_internal_drop_moves_every_selected_card_as_a_block(qtbot: QtBot) -> None:
    tab = _tab(qtbot, 4)
    widget = tab.list_widget
    widget.item(0).setSelected(True)
    widget.item(1).setSelected(True)
    widget.setCurrentRow(0, widget.selectionModel().SelectionFlag.NoUpdate)
    assert widget.currentRow() == 0
    target = widget.visualItemRect(widget.item(3))
    widget._drop_internal(_internal_drop(QPoint(target.right() - 2, target.center().y())))
    assert _names(widget) == ["c.pdf", "d.pdf", "a.pdf", "b.pdf"]


def _internal_drop(position: QPoint) -> QDropEvent:
    return QDropEvent(
        QPointF(position),
        Qt.DropAction.MoveAction,
        QMimeData(),
        Qt.MouseButton.LeftButton,
        NO_MOD,
    )


def test_external_pdf_drop_still_appends_to_the_queue(qtbot: QtBot, tmp_path: Path) -> None:
    tab = _tab(qtbot, 2)
    widget = tab.list_widget
    mime = QMimeData()
    extra = tmp_path / "x.pdf"
    ignored = tmp_path / "nota.txt"
    mime.setUrls([QUrl.fromLocalFile(str(extra)), QUrl.fromLocalFile(str(ignored))])
    event = QDropEvent(
        QPointF(5, 5), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, NO_MOD
    )
    widget.dropEvent(event)
    assert _names(widget) == ["a.pdf", "b.pdf", "x.pdf"]
    assert tab.remove_all_button.isEnabled()
