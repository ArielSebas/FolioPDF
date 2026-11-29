"""«Comprimir PDF»: opción personalizada (deslizador y advertencia) y diálogo de tamaño fijo."""
from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QWidget
from pytestqt.qtbot import QtBot

from domain.compression import CompressionLevel
from ui import strings_es
from ui.dialogs.compress_choice import CompressChoice
from ui.dialogs.compress_options_dialog import DIALOG_WIDTH, CompressOptionsDialog
from ui.styles.loader import apply_stylesheet
from tests.unit.ui.test_compress_flow import MIB, _Dialogs, _Recorder, make_controller

WARNING = (
    "Advertencia: la compresión forzada puede hacer que fotos y escaneos se vean borrosos "
    "o con baja calidad. Úsala bajo tu responsabilidad y revisa el resultado."
)


def make_dialog(qtbot: QtBot) -> CompressOptionsDialog:
    dialog = CompressOptionsDialog("informe.pdf", 7, int(12.4 * MIB))
    qtbot.addWidget(dialog)
    return dialog


@pytest.fixture
def styled() -> Iterator[None]:
    app = QApplication.instance()
    assert isinstance(app, QApplication) and apply_stylesheet(app)
    try:
        yield
    finally:
        app.setStyleSheet("")


# --- opción y deslizador -----------------------------------------------------------------------


def test_balanced_stays_the_default_and_custom_is_hidden(qtbot: QtBot) -> None:
    dialog = make_dialog(qtbot)
    dialog.show()
    assert dialog.radios[CompressionLevel.MEDIUM].isChecked()
    assert not dialog.custom_radio.isChecked()
    assert not dialog.custom_box.isVisible() and not dialog.warning_label.isVisible()
    assert dialog.choice() == CompressChoice(CompressionLevel.MEDIUM, None)
    assert dialog.custom_radio.text() == "Personalizada — forzar compresión"


def test_choosing_custom_shows_the_slider_and_the_red_warning(qtbot: QtBot) -> None:
    dialog = make_dialog(qtbot)
    dialog.show()
    dialog.custom_radio.setChecked(True)
    assert dialog.custom_box.isVisible() and dialog.slider.isEnabled()
    assert (dialog.slider.minimum(), dialog.slider.maximum(), dialog.slider.value()) == (1, 100, 75)
    assert dialog.soft_label.text() == "Suave" and dialog.extreme_label.text() == "Extrema"
    assert dialog.strength_label.text() == "Intensidad: 75 %"
    assert dialog.warning_label.isVisible() and dialog.warning_label.text() == WARNING
    assert dialog.warning_label.objectName() == "warningText"
    assert 0 < len(dialog.slider.toolTip()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
    dialog.radios[CompressionLevel.LOW].setChecked(True)
    assert not dialog.custom_box.isVisible() and not dialog.warning_label.isVisible()


def test_the_slider_value_updates_the_label_and_the_choice(qtbot: QtBot) -> None:
    dialog = make_dialog(qtbot)
    dialog.custom_radio.setChecked(True)
    dialog.slider.setValue(100)
    assert dialog.strength_label.text() == "Intensidad: 100 %"
    assert dialog.choice().custom_strength == 100
    dialog.slider.setValue(1)
    assert dialog.choice().custom_strength == 1
    dialog.radios[CompressionLevel.HIGH].setChecked(True)
    assert dialog.choice() == CompressChoice(CompressionLevel.HIGH, None)


def test_no_invented_size_estimates_are_shown(qtbot: QtBot) -> None:
    dialog = make_dialog(qtbot)
    dialog.custom_radio.setChecked(True)
    texts = [label.text() for label in dialog.findChildren(QLabel)]
    assert [t for t in texts if "MB" in t or "KB" in t] == [dialog.file_label.text()]


# --- tamaño fijo y diseño compacto ---------------------------------------------------------------


def labels_fit(dialog: CompressOptionsDialog) -> None:
    for label in dialog.findChildren(QLabel):
        if label.isVisibleTo(dialog) and label.wordWrap():
            needed = label.heightForWidth(label.width())
            assert label.height() >= needed, label.text()


def check_compact(dialog: CompressOptionsDialog) -> None:
    rect = dialog.rect()
    for widget in dialog.findChildren(QWidget):
        if widget.isVisibleTo(dialog):
            top_left = widget.mapTo(dialog, widget.rect().topLeft())
            bottom_right = widget.mapTo(dialog, widget.rect().bottomRight())
            assert rect.contains(top_left) and rect.contains(bottom_right), widget
    labels_fit(dialog)
    for radio in [*dialog.radios.values(), dialog.custom_radio]:
        description = next(
            label
            for label in dialog.findChildren(QLabel)
            if label.text() == radio.toolTip() and label.isVisibleTo(dialog)
        )
        gap = description.y() - (radio.y() + radio.height())
        assert 0 <= gap <= 8, (radio.text(), gap)  # la descripción queda pegada a su opción
    ok_y = dialog.buttons.y()
    assert dialog.note_label.y() + dialog.note_label.height() <= ok_y
    assert ok_y + dialog.buttons.height() <= dialog.height()


@pytest.mark.parametrize("custom", [False, True])
def test_the_dialog_has_a_fixed_compact_size_in_both_states(
    qtbot: QtBot, styled: None, custom: bool
) -> None:
    dialog = make_dialog(qtbot)
    dialog.custom_radio.setChecked(custom)
    dialog.show()
    qtbot.wait(20)
    size = dialog.size()
    assert dialog.minimumSize() == dialog.maximumSize() == size
    assert size.width() == DIALOG_WIDTH
    dialog.resize(1200, 900)  # maximizar o arrastrar el borde no estira nada
    qtbot.wait(20)
    assert dialog.size() == size
    check_compact(dialog)
    if custom:
        warning = dialog.warning_label
        assert warning.height() >= warning.heightForWidth(warning.width())  # sin recortes
        assert dialog.custom_box.y() > dialog.custom_radio.y()


def test_the_dialog_grows_just_enough_for_the_custom_part_and_shrinks_back(
    qtbot: QtBot, styled: None
) -> None:
    dialog = make_dialog(qtbot)
    dialog.show()
    qtbot.wait(20)
    compact = dialog.height()
    dialog.custom_radio.setChecked(True)
    qtbot.wait(20)
    assert dialog.height() > compact
    assert dialog.minimumSize() == dialog.maximumSize()
    check_compact(dialog)
    dialog.radios[CompressionLevel.MEDIUM].setChecked(True)
    qtbot.wait(20)
    assert dialog.height() == compact


# --- el valor llega al caso de uso -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("choice", "strength"),
    [
        (CompressChoice(CompressionLevel.HIGH, 90), 90),
        (CompressChoice(CompressionLevel.LOW), None),
    ],
)
def test_the_slider_value_reaches_the_use_case(
    qtbot: QtBot, choice: CompressChoice, strength: int | None
) -> None:
    dialogs, recorder = _Dialogs(choice), _Recorder()
    _window, controller = make_controller(qtbot, dialogs, recorder)
    controller.compress()
    qtbot.waitUntil(lambda: bool(recorder.requests) and not controller.is_running, timeout=5000)
    request = recorder.requests[0]
    assert request.custom_strength == strength
    assert request.level is choice.level


def test_the_warning_is_a_soft_banner_distinct_from_the_field_error(qtbot: QtBot, styled: None) -> None:
    dialog = make_dialog(qtbot)
    dialog.show()
    dialog.custom_radio.setChecked(True)
    qtbot.wait(20)
    assert dialog.warning_label.objectName() == "warningText"
    assert dialog.warning_box.objectName() == "warningBanner"
    assert dialog.warning_label.objectName() != dialog.target_error_label.objectName()
    box = dialog.warning_box.grab().toImage()
    assert box.pixelColor(5, box.height() // 2).name() == "#fef2f2"  # fondo rojizo tenue
    assert dialog.warning_label.palette().windowText().color().name() == "#991b1b"
    stylesheet = QApplication.instance().styleSheet()  # type: ignore[union-attr]
    for rule in ("QFrame#warningBanner", "#fecaca", "border-radius: 6px", "QFrame#customPanel"):
        assert rule in stylesheet
    assert dialog.warning_label.height() >= dialog.warning_label.heightForWidth(dialog.warning_label.width())
    assert dialog.warning_box.isVisibleTo(dialog) and dialog.custom_panel.isVisibleTo(dialog)


def test_the_custom_controls_live_inside_a_padded_panel(qtbot: QtBot, styled: None) -> None:
    dialog = make_dialog(qtbot)
    dialog.show()
    dialog.custom_radio.setChecked(True)
    qtbot.wait(20)
    panel = dialog.custom_panel
    for widget in (dialog.slider, dialog.strength_label, dialog.warning_box):
        top_left = widget.mapTo(panel, widget.rect().topLeft())
        bottom_right = widget.mapTo(panel, widget.rect().bottomRight())
        assert top_left.x() >= 10 and top_left.y() >= 10  # padding cómodo de ~12 px
        assert bottom_right.x() <= panel.width() - 10 and bottom_right.y() <= panel.height() - 10
    assert dialog.width() == 520 and dialog.minimumSize() == dialog.maximumSize()
    check_compact(dialog)
