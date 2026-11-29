"""«Comprimir PDF»: clic directo en el deslizador, peso objetivo («1 MB», «875 KB») y tarjeta
destacada del peso estimado."""
from __future__ import annotations

import threading
import time
from collections.abc import Mapping

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox
from pytestqt.qtbot import QtBot

from application.cancellation import CancellationToken
from domain.compression import (
    CompressionEstimate,
    TargetSearchResult,
    TargetSearchStatus,
    next_strength_to_probe,
)
from domain.errors import OperationCancelledError
from tests.unit.ui.test_compress_custom import check_compact
from tests.unit.ui.test_compress_estimate import (
    MIB,
    SIZE,
    TIMEOUT,
    FakeEstimator,
    custom,
    idle,
    shown,
    styled,  # noqa: F401 - fixture
    summary_of,
    wait_for_text,
)
from ui import strings_es
from ui.dialogs.compress_options_dialog import CompressOptionsDialog


def fake_size(strength: int) -> int:
    return int(SIZE * (0.9 - 0.008 * strength))  # 3 MiB * 0,892 ... 0,1


class FakeSearcher:
    """Búsqueda real sobre pesos simulados (los mismos pasos que el caso de uso)."""

    def __init__(self) -> None:
        self.calls: list[tuple[int, dict[int, CompressionEstimate]]] = []
        self.cancelled = False
        self.gate: threading.Event | None = None
        self.ignore_cancel = False

    def __call__(
        self, target: int, known: Mapping[int, CompressionEstimate], token: CancellationToken
    ) -> TargetSearchResult:
        self.calls.append((target, dict(known)))
        if self.gate is not None:
            deadline = time.monotonic() + 10
            while not self.gate.is_set() and time.monotonic() < deadline:
                if not self.ignore_cancel and token.is_cancelled():
                    self.cancelled = True
                    raise OperationCancelledError
                time.sleep(0.005)
        if target >= SIZE:
            return TargetSearchResult(
                TargetSearchStatus.ALREADY_FITS, target, CompressionEstimate(SIZE, SIZE)
            )
        probes = dict(known)
        while (
            probe := next_strength_to_probe({s: e.estimated_bytes for s, e in probes.items()}, target)
        ) is not None:
            probes[probe] = CompressionEstimate(SIZE, fake_size(probe))
        if probes[100].estimated_bytes > target:
            return TargetSearchResult(
                TargetSearchStatus.UNREACHABLE, target, probes[100], probes=probes
            )
        best = min(s for s, e in probes.items() if e.estimated_bytes <= target)
        return TargetSearchResult(TargetSearchStatus.FOUND, target, probes[best], best, probes)


class SlideEstimator(FakeEstimator):
    def __call__(self, choice, token):  # type: ignore[no-untyped-def,override]
        super().__call__(choice, token)
        if choice.custom_strength is not None:
            return CompressionEstimate(SIZE, fake_size(choice.custom_strength))
        return CompressionEstimate(SIZE, int(SIZE * 0.4))


def make_dialog(
    qtbot: QtBot,
    estimator: FakeEstimator,
    searcher: FakeSearcher | None = None,
    **kwargs: object,
) -> CompressOptionsDialog:
    dialog = CompressOptionsDialog(
        "informe.pdf", 7, kwargs.pop("size", SIZE), estimator=estimator, searcher=searcher, **kwargs  # type: ignore[arg-type]
    )
    qtbot.addWidget(dialog)
    return dialog


def custom_dialog(
    qtbot: QtBot, searcher: FakeSearcher | None = None, **kwargs: object
) -> tuple[CompressOptionsDialog, FakeEstimator]:
    estimator = SlideEstimator()
    dialog = make_dialog(qtbot, estimator, searcher, **kwargs)
    dialog.show()
    wait_for_text(qtbot, dialog)
    dialog.custom_radio.setChecked(True)
    qtbot.waitUntil(lambda: custom(75) in estimator.calls and idle(dialog), timeout=TIMEOUT)
    return dialog, estimator


# --- clic directo en el riel -------------------------------------------------------------------


def rail_point(dialog: CompressOptionsDialog, fraction: float) -> QPoint:
    slider = dialog.slider
    return QPoint(round(slider.width() * fraction), slider.height() // 2)


@pytest.mark.parametrize("fraction", [0.0, 0.2, 0.5, 0.9, 1.0])
def test_a_click_on_the_rail_jumps_to_that_value_and_calculates_on_release(
    qtbot: QtBot, fraction: float
) -> None:
    dialog, estimator = custom_dialog(qtbot, debounce_ms=60_000)  # sin retardo posible
    calls = len(estimator.calls)
    point = rail_point(dialog, fraction)
    expected = dialog.slider.value_at(point.x())
    assert expected != 75
    QTest.mouseClick(dialog.slider, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
    assert dialog.slider.value() == expected  # salto exacto, no de a ``pageStep``
    assert dialog.strength_label.text() == f"Intensidad: {expected} %"
    qtbot.waitUntil(lambda: custom(expected) in estimator.calls and idle(dialog), timeout=TIMEOUT)
    assert estimator.calls[calls:] == [custom(expected)]  # un solo cálculo, ya al soltar
    assert shown(dialog) == summary_of(dialog.cached_estimate(custom(expected)))


def test_the_click_position_maps_to_the_whole_range(qtbot: QtBot) -> None:
    dialog, _ = custom_dialog(qtbot)
    slider = dialog.slider
    assert slider.value_at(0) == 1 and slider.value_at(slider.width()) == 100
    values = [slider.value_at(x) for x in range(0, slider.width(), 5)]
    assert values == sorted(values) and 40 <= slider.value_at(slider.width() / 2) <= 60


def mouse_event(
    slider: object, kind: QEvent.Type, point: QPoint, buttons: Qt.MouseButton
) -> QMouseEvent:
    local = QPointF(point)
    button = Qt.MouseButton.LeftButton if kind != QEvent.Type.MouseMove else Qt.MouseButton.NoButton
    return QMouseEvent(
        kind, local, slider.mapToGlobal(local), button, buttons, Qt.KeyboardModifier.NoModifier  # type: ignore[attr-defined]
    )


def test_after_the_jump_the_knob_can_be_dragged_without_calculating_until_release(
    qtbot: QtBot,
) -> None:
    dialog, estimator = custom_dialog(qtbot, debounce_ms=60_000)
    slider = dialog.slider
    calls = len(estimator.calls)
    left = Qt.MouseButton.LeftButton
    QApplication.sendEvent(slider, mouse_event(slider, QEvent.Type.MouseButtonPress, rail_point(dialog, 0.2), left))
    assert slider.isSliderDown() and slider.value() == slider.value_at(rail_point(dialog, 0.2).x())
    for fraction in (0.3, 0.4, 0.6, 0.7):
        point = rail_point(dialog, fraction)
        QApplication.sendEvent(slider, mouse_event(slider, QEvent.Type.MouseMove, point, left))
        assert slider.value() == slider.value_at(point.x())
    qtbot.wait(100)
    assert len(estimator.calls) == calls  # nada mientras se mantiene pulsado
    assert shown(dialog) == strings_es.CompressDialog.ESTIMATE_RELEASE
    final = slider.value()
    end = rail_point(dialog, 0.7)
    QApplication.sendEvent(slider, mouse_event(slider, QEvent.Type.MouseButtonRelease, end, Qt.MouseButton.NoButton))
    assert not slider.isSliderDown()
    qtbot.waitUntil(lambda: custom(final) in estimator.calls and idle(dialog), timeout=TIMEOUT)
    assert estimator.calls[calls:] == [custom(final)]


def test_keyboard_and_wheel_still_wait_for_the_debounce(qtbot: QtBot) -> None:
    dialog, estimator = custom_dialog(qtbot, debounce_ms=120)
    calls = len(estimator.calls)
    QTest.keyClick(dialog.slider, Qt.Key.Key_Left)
    assert dialog.slider.value() == 74 and len(estimator.calls) == calls
    assert shown(dialog) == strings_es.CompressDialog.ESTIMATE_CALCULATING
    qtbot.waitUntil(lambda: custom(74) in estimator.calls and idle(dialog), timeout=TIMEOUT)
    assert estimator.calls[calls:] == [custom(74)]


# --- peso objetivo ---------------------------------------------------------------------------------


def adjust(dialog: CompressOptionsDialog, text: str) -> None:
    dialog.target_edit.setText(text)
    dialog.target_button.click()


def expected_strength(target: int) -> int:
    return min(s for s in range(1, 101) if fake_size(s) <= target)


@pytest.mark.parametrize(("text", "target"), [("1 MB", MIB), ("875 KB", 875 * 1024), ("1,5 MB", int(1.5 * MIB))])
def test_adjusting_to_a_target_moves_the_slider_and_fills_the_card(
    qtbot: QtBot, text: str, target: int
) -> None:
    searcher = FakeSearcher()
    dialog, estimator = custom_dialog(qtbot, searcher)
    calls = len(estimator.calls)
    adjust(dialog, text)
    qtbot.waitUntil(lambda: dialog.estimate_stack.currentIndex() == 1 and bool(searcher.calls) and idle(dialog) and dialog.detail_label.text().startswith("ajustado"), timeout=TIMEOUT)
    strength = expected_strength(target)
    assert dialog.slider.value() == strength
    assert dialog.strength_label.text() == f"Intensidad: {strength} %"
    assert dialog.size_label.text() == summary_of(CompressionEstimate(SIZE, fake_size(strength))).split(" · ")[0]
    wanted = text.upper().replace(",0", "").replace(" ", " ")
    assert dialog.detail_label.text().startswith("ajustado a ≤ ")
    assert searcher.calls[0][0] == target
    assert 75 in searcher.calls[0][1]  # la estimación ya conocida se reutiliza
    assert dialog.cached_estimate(custom(strength)) is not None
    assert len(searcher.calls) == 1 and len(estimator.calls) == calls  # sin cálculos sueltos
    assert dialog.result() == 0 and wanted


def test_the_adjusted_result_text_mentions_the_target(qtbot: QtBot) -> None:
    searcher = FakeSearcher()
    dialog, _ = custom_dialog(qtbot, searcher)
    adjust(dialog, "1 MB")
    qtbot.waitUntil(lambda: dialog.detail_label.text() == "ajustado a ≤ 1 MB", timeout=TIMEOUT)
    assert dialog.estimate_summary().endswith(" · ajustado a ≤ 1 MB")


def test_enter_in_the_field_adjusts_and_does_not_press_compress(qtbot: QtBot) -> None:
    searcher = FakeSearcher()
    dialog, _ = custom_dialog(qtbot, searcher)
    dialog.target_edit.setFocus()
    dialog.target_edit.setText("875 KB")
    QTest.keyClick(dialog.target_edit, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: dialog.detail_label.text().startswith("ajustado"), timeout=TIMEOUT)
    assert dialog.result() != dialog.DialogCode.Accepted and dialog.isVisible()
    assert dialog.slider.value() == expected_strength(875 * 1024)
    QTest.keyClick(dialog.target_edit, Qt.Key.Key_Enter)  # también el Enter del teclado numérico
    qtbot.wait(100)
    assert dialog.isVisible() and dialog.result() != dialog.DialogCode.Accepted


@pytest.mark.parametrize("text", ["abc", "", "0", "-5 MB", "1", "1.500 MB"])
def test_an_invalid_target_shows_an_inline_error_without_searching(qtbot: QtBot, text: str) -> None:
    searcher = FakeSearcher()
    dialog, _ = custom_dialog(qtbot, searcher)
    before = dialog.estimate_summary()
    adjust(dialog, text)
    assert dialog.target_error_label.text() == strings_es.CompressDialog.TARGET_INVALID
    assert searcher.calls == [] and dialog.isVisible()
    assert dialog.estimate_summary() == before
    adjust(dialog, "1 MB")  # al corregirlo, el mensaje desaparece
    assert dialog.target_error_label.text() == ""


def test_an_unreachable_target_keeps_the_highlighted_minimum_in_the_card(qtbot: QtBot) -> None:
    searcher = FakeSearcher()
    dialog, _ = custom_dialog(qtbot, searcher)
    adjust(dialog, "10 KB")
    qtbot.waitUntil(lambda: "no llega" in dialog.detail_label.text(), timeout=TIMEOUT)
    minimum = summary_of(CompressionEstimate(SIZE, fake_size(100))).split(" · ")[0]
    assert dialog.estimate_stack.currentIndex() == 1  # sigue siendo la tarjeta de resultado
    assert dialog.caption_label.text() == "Peso estimado"
    assert dialog.size_label.text() == minimum
    assert dialog.detail_label.text() == "mínimo al 100 % · no llega a ≤ 10 KB"
    assert dialog.detail_label.property("state") == "warn"
    assert dialog.slider.value() == 100
    assert dialog.cached_estimate(custom(100)) is not None  # lo medido queda en la caché


def test_the_unreachable_card_keeps_size_bold_and_does_not_overflow(
    qtbot: QtBot, styled: None
) -> None:
    searcher = FakeSearcher()
    dialog, _ = custom_dialog(qtbot, searcher)
    qtbot.wait(20)
    card, size = dialog.estimate_box.height(), dialog.size()
    adjust(dialog, "300 KB")
    qtbot.waitUntil(lambda: "no llega" in dialog.detail_label.text(), timeout=TIMEOUT)
    qtbot.wait(30)
    assert dialog.size_label.font().bold()
    assert dialog.size_label.fontMetrics().height() > dialog.detail_label.fontMetrics().height()
    assert dialog.estimate_box.height() == card and dialog.size() == size
    stack = dialog.estimate_stack
    for label in (dialog.caption_label, dialog.size_label, dialog.detail_label):
        bottom_right = label.mapTo(stack, label.rect().bottomRight())
        assert bottom_right.x() <= stack.width() and bottom_right.y() <= stack.height()
    assert dialog.detail_label.palette().windowText().color().name() == "#92400e"
    check_compact(dialog)


@pytest.mark.parametrize("text", ["abv", "0mb"])
def test_an_invalid_field_gets_a_red_border_and_a_gap_from_the_warning(
    qtbot: QtBot, styled: None, text: str
) -> None:
    searcher = FakeSearcher()
    dialog, _ = custom_dialog(qtbot, searcher)
    qtbot.wait(20)
    normal_height = dialog.height()
    adjust(dialog, text)
    qtbot.wait(20)
    assert dialog.target_edit.property("state") == "error"
    assert dialog.target_error_label.isVisibleTo(dialog)
    assert dialog.target_error_label.objectName() == "fieldError"
    stylesheet = QApplication.instance().styleSheet()  # type: ignore[union-attr]
    assert 'QLineEdit[state="error"]' in stylesheet and "#dc2626" in stylesheet
    # El error va justo debajo del campo y separado del aviso de calidad.
    edit_bottom = dialog.target_edit.mapTo(dialog, dialog.target_edit.rect().bottomLeft()).y()
    error_top = dialog.target_error_label.mapTo(dialog, QPoint(0, 0)).y()
    error_bottom = error_top + dialog.target_error_label.height()
    banner_top = dialog.warning_box.mapTo(dialog, QPoint(0, 0)).y()
    assert 0 <= error_top - edit_bottom <= 8
    assert banner_top - error_bottom >= 6
    assert dialog.warning_label.isVisibleTo(dialog)
    assert dialog.width() == 520 and dialog.minimumSize() == dialog.maximumSize()
    assert dialog.height() > normal_height  # el alto fijo se recalculó para el error
    check_compact(dialog)
    dialog.target_edit.setText(text + "x")  # basta con editar: se limpian el error y el borde
    assert dialog.target_edit.property("state") == ""
    assert not dialog.target_error_label.isVisibleTo(dialog)
    qtbot.wait(20)
    assert dialog.height() == normal_height  # sin huecos raros al ocultarlo
    check_compact(dialog)


def test_a_target_the_pdf_already_meets_is_reported(qtbot: QtBot) -> None:
    searcher = FakeSearcher()
    dialog, _ = custom_dialog(qtbot, searcher)
    adjust(dialog, "5 MB")
    qtbot.waitUntil(lambda: "ya pesa" in shown(dialog), timeout=TIMEOUT)
    assert shown(dialog) == "Este PDF ya pesa 3,0 MB: cumple ≤ 5 MB sin comprimirlo."
    assert dialog.slider.value() == 75  # no se toca la intensidad


def test_the_search_shows_its_state_and_a_slider_change_cancels_it(qtbot: QtBot) -> None:
    searcher = FakeSearcher()
    searcher.gate = threading.Event()
    dialog, estimator = custom_dialog(qtbot, searcher)
    adjust(dialog, "1 MB")
    assert shown(dialog) == "Buscando intensidad para ≤ 1 MB…"
    assert not dialog.target_button.isEnabled()
    qtbot.waitUntil(lambda: len(searcher.calls) == 1, timeout=TIMEOUT)
    dialog.slider.setValue(30)  # el usuario cambia de idea: la búsqueda se cancela
    qtbot.waitUntil(lambda: searcher.cancelled, timeout=TIMEOUT)
    assert dialog.target_button.isEnabled() is True or dialog._searching is False
    qtbot.waitUntil(lambda: custom(30) in estimator.calls and idle(dialog), timeout=TIMEOUT)
    assert dialog.slider.value() == 30  # el resultado de la búsqueda no movió nada
    assert shown(dialog) == summary_of(dialog.cached_estimate(custom(30)))


def test_a_late_search_result_is_discarded(qtbot: QtBot) -> None:
    searcher = FakeSearcher()
    searcher.gate = threading.Event()
    searcher.ignore_cancel = True
    dialog, _ = custom_dialog(qtbot, searcher, debounce_ms=30)
    adjust(dialog, "1 MB")
    qtbot.waitUntil(lambda: len(searcher.calls) == 1, timeout=TIMEOUT)
    dialog.radios[next(iter(dialog.radios))].setChecked(True)  # otra opción
    searcher.gate.set()
    qtbot.wait(150)
    assert dialog.slider.value() == 75 and "ajustado" not in dialog.estimate_summary()


def test_adjusting_cancels_a_running_estimate(qtbot: QtBot) -> None:
    searcher = FakeSearcher()
    estimator = SlideEstimator()
    gate = estimator.block(custom(75))
    dialog = make_dialog(qtbot, estimator, searcher)
    dialog.show()
    wait_for_text(qtbot, dialog)
    dialog.custom_radio.setChecked(True)
    qtbot.waitUntil(lambda: custom(75) in estimator.calls, timeout=TIMEOUT)
    adjust(dialog, "1 MB")
    qtbot.waitUntil(lambda: dialog.detail_label.text().startswith("ajustado"), timeout=TIMEOUT)
    assert estimator.cancelled == [custom(75)]
    gate.set()


@pytest.mark.parametrize("how", ["accept", "reject", "close"])
def test_closing_during_a_search_cancels_it_and_frees_the_thread(qtbot: QtBot, how: str) -> None:
    searcher = FakeSearcher()
    searcher.gate = threading.Event()
    dialog, _ = custom_dialog(qtbot, searcher)
    adjust(dialog, "1 MB")
    qtbot.waitUntil(lambda: len(searcher.calls) == 1, timeout=TIMEOUT)
    ok = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
    assert ok is not None and ok.isEnabled()
    {"accept": dialog.accept, "reject": dialog.reject, "close": dialog.close}[how]()
    runner = dialog._runner
    assert runner is not None and runner._pool.activeThreadCount() == 0 and not runner.busy
    assert searcher.cancelled
    assert dialog.choice() == custom(75)


def test_without_a_searcher_the_target_row_is_hidden(qtbot: QtBot) -> None:
    dialog, _ = custom_dialog(qtbot, None)
    assert not dialog.target_box.isVisibleTo(dialog)
    assert dialog.is_custom() and dialog.slider.isVisibleTo(dialog)
    adjust(dialog, "1 MB")  # no hace nada
    assert dialog.target_error_label.text() == ""


def test_the_target_controls_have_short_tooltips(qtbot: QtBot) -> None:
    dialog, _ = custom_dialog(qtbot, FakeSearcher())
    for widget in (dialog.target_button, dialog.target_edit, dialog.slider):
        assert 0 < len(widget.toolTip()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
    assert dialog.target_button.text() == "Ajustar"
    assert dialog.target_edit.placeholderText() == "Ej: 1 MB o 875 KB"


# --- tarjeta destacada y diseño fijo ------------------------------------------------------------------


def test_the_estimate_card_is_highlighted_with_a_clear_hierarchy(qtbot: QtBot, styled: None) -> None:
    dialog, _ = custom_dialog(qtbot)
    dialog.radios[next(iter(dialog.radios))].setChecked(True)
    wait_for_text(qtbot, dialog)
    qtbot.wait(40)
    assert dialog.estimate_box.objectName() == "estimateCard"
    assert dialog.caption_label.text() == "Peso estimado"
    assert dialog.size_label.font().bold()
    assert dialog.size_label.fontMetrics().height() > dialog.detail_label.fontMetrics().height()
    assert dialog.size_label.fontMetrics().height() > dialog.caption_label.fontMetrics().height()
    assert dialog.detail_label.property("state") == "good"  # hay reducción: tono verde
    color = dialog.estimate_box.grab().toImage().pixelColor(10, dialog.estimate_box.height() // 2)
    assert color.name() == "#eff6ff"  # fondo tintado, distinto del fondo del diálogo
    assert color != dialog.palette().window().color()
    stylesheet = QApplication.instance().styleSheet()  # type: ignore[union-attr]
    assert "QFrame#estimateCard" in stylesheet and "border-radius" in stylesheet


def test_the_card_uses_a_neutral_tone_when_nothing_is_saved(qtbot: QtBot, styled: None) -> None:
    class NoSaving(FakeEstimator):
        def __call__(self, choice, token):  # type: ignore[no-untyped-def,override]
            super().__call__(choice, token)
            return CompressionEstimate(SIZE, SIZE)

    dialog = make_dialog(qtbot, NoSaving())
    dialog.show()
    wait_for_text(qtbot, dialog)
    assert dialog.detail_label.text() == "no se reduciría más"
    assert dialog.detail_label.property("state") == ""


def test_the_card_and_the_dialog_keep_a_fixed_size_through_every_state(
    qtbot: QtBot, styled: None
) -> None:
    searcher = FakeSearcher()
    dialog, estimator = custom_dialog(qtbot, searcher)
    qtbot.wait(30)
    size, card = dialog.size(), dialog.estimate_box.height()
    assert size.width() == 520 and dialog.minimumSize() == dialog.maximumSize() == size
    check_compact(dialog)
    seen: list[str] = [shown(dialog)]
    for text in ("1 MB", "10 KB", "5 MB", "abc", "875 KB"):
        adjust(dialog, text)
        qtbot.waitUntil(lambda: idle(dialog) and not dialog._searching, timeout=TIMEOUT)
        seen.append(shown(dialog))
        assert dialog.width() == 520 and dialog.minimumSize() == dialog.maximumSize()
        assert dialog.estimate_box.height() == card
        if not dialog.target_error_label.isVisibleTo(dialog):
            assert dialog.size() == size  # solo el error del campo cambia el alto
        check_compact(dialog)
    adjust(dialog, "1 MB")  # un valor válido: el alto vuelve al de siempre
    qtbot.waitUntil(lambda: idle(dialog) and not dialog._searching, timeout=TIMEOUT)
    estimator.fail = True
    dialog.slider.setValue(33)
    qtbot.waitUntil(lambda: shown(dialog).startswith("No se pudo calcular"), timeout=TIMEOUT)
    assert dialog.size() == size and dialog.estimate_box.height() == card
    assert len(set(seen)) >= 4  # recorrió estados distintos: resultado, error, aviso…
    dialog.resize(1100, 900)
    qtbot.wait(20)
    assert dialog.size() == size
    for label in (dialog.status_label, dialog.target_error_label, dialog.warning_label):
        if label.isVisibleTo(dialog) and label.wordWrap():
            assert label.height() >= label.heightForWidth(label.width())
