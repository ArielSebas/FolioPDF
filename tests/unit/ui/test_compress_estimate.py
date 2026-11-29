"""Estimación del peso en «Comprimir PDF»: automática hasta un umbral, con caché, cancelación,
sin cálculos mientras se arrastra el deslizador y cierre limpio del hilo."""
from __future__ import annotations

import threading
import time
from collections.abc import Iterator

import pytest
from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QWidget
from pytestqt.qtbot import QtBot

from application.cancellation import CancellationToken
from domain.compression import CompressionEstimate, CompressionLevel
from domain.errors import OperationCancelledError
from tests.unit.ui.test_compress_custom import check_compact
from ui import strings_es
from ui.compression_text import estimate_parts, estimate_text
from ui.dialogs.compress_choice import CompressChoice
from ui.dialogs.compress_options_dialog import DIALOG_WIDTH, CompressOptionsDialog
from ui.styles.loader import apply_stylesheet

MIB = 1024 * 1024
SIZE = 3 * MIB
TIMEOUT = 5000
MEDIUM = CompressChoice(CompressionLevel.MEDIUM)
HIGH = CompressChoice(CompressionLevel.HIGH)
LOW = CompressChoice(CompressionLevel.LOW)


def custom(strength: int) -> CompressChoice:
    return CompressChoice(CompressionLevel.HIGH, strength)


class FakeEstimator:
    """Calcula ``SIZE * 0.4`` (o lo que diga ``ratio``). Puede bloquearse en ``gate`` por opción."""

    def __init__(self) -> None:
        self.calls: list[CompressChoice] = []
        self.cancelled: list[CompressChoice] = []
        self.blocked: dict[CompressChoice, threading.Event] = {}
        self.ignore_cancel = False
        self.fail = False
        self._lock = threading.Lock()

    def block(self, choice: CompressChoice) -> threading.Event:
        gate = threading.Event()
        self.blocked[choice] = gate
        return gate

    def __call__(self, choice: CompressChoice, token: CancellationToken) -> CompressionEstimate:
        with self._lock:
            self.calls.append(choice)
        gate = self.blocked.get(choice)
        if gate is not None:
            deadline = time.monotonic() + 10
            while not gate.is_set() and time.monotonic() < deadline:
                if not self.ignore_cancel and token.is_cancelled():
                    self.cancelled.append(choice)
                    raise OperationCancelledError
                time.sleep(0.005)
        if self.fail:
            raise RuntimeError("boom")
        strength = choice.custom_strength
        ratio = 0.4 if strength is None else 0.9 - strength / 200
        return CompressionEstimate(SIZE, int(SIZE * ratio))


def make(
    qtbot: QtBot,
    estimator: FakeEstimator | None,
    size: int = SIZE,
    **kwargs: object,
) -> CompressOptionsDialog:
    dialog = CompressOptionsDialog("informe.pdf", 7, size, estimator=estimator, **kwargs)  # type: ignore[arg-type]
    qtbot.addWidget(dialog)
    return dialog


def shown(dialog: CompressOptionsDialog) -> str:
    return dialog.estimate_summary()


def summary_of(estimate: CompressionEstimate | None) -> str:
    assert estimate is not None
    size, detail, _good = estimate_parts(estimate)
    return f"{size} · {detail}"


def wait_for_text(qtbot: QtBot, dialog: CompressOptionsDialog, prefix: str = "") -> None:
    """Espera un resultado (o, con ``prefix``, un mensaje de estado que empiece así)."""
    if prefix:
        qtbot.waitUntil(lambda: shown(dialog).startswith(prefix), timeout=TIMEOUT)
    else:
        qtbot.waitUntil(lambda: dialog.estimate_stack.currentIndex() == 1, timeout=TIMEOUT)


def idle(dialog: CompressOptionsDialog) -> bool:
    return dialog._runner is not None and not dialog._runner.busy


@pytest.fixture
def styled() -> Iterator[None]:
    app = QApplication.instance()
    assert isinstance(app, QApplication) and apply_stylesheet(app)
    try:
        yield
    finally:
        app.setStyleSheet("")


# --- texto -------------------------------------------------------------------------------


def test_the_estimate_text_covers_the_three_outcomes() -> None:
    reduced = CompressionEstimate(int(2.6 * MIB), 727 * 1024)
    assert estimate_text(reduced) == "Peso estimado: 727 KB (-73 % · ahorro de 1,9 MB)"
    same = CompressionEstimate(int(2.6 * MIB), int(2.6 * MIB))
    assert estimate_text(same) == "Peso estimado: 2,6 MB (no se reduciría más)"
    assert "menos de 1 %" in estimate_text(CompressionEstimate(10 * MIB, 10 * MIB - 1024))
    for text in (strings_es.CompressDialog.ESTIMATE_BUTTON.tooltip,):
        assert len(text) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS


# --- cálculo automático ------------------------------------------------------------------------


def test_it_calculates_on_open_for_the_balanced_option(qtbot: QtBot) -> None:
    estimator = FakeEstimator()
    dialog = make(qtbot, estimator)
    assert dialog.estimate_box.isVisibleTo(dialog)
    wait_for_text(qtbot, dialog)
    assert estimator.calls == [MEDIUM]
    assert shown(dialog) == "1,2 MB · -60 % · ahorro de 1,8 MB"
    assert not dialog.estimate_button.isVisibleTo(dialog)


def test_without_an_estimator_the_line_is_hidden(qtbot: QtBot) -> None:
    dialog = make(qtbot, None)
    assert not dialog.estimate_box.isVisibleTo(dialog)


def test_it_recalculates_when_the_level_changes_and_the_cache_answers_instantly(qtbot: QtBot) -> None:
    estimator = FakeEstimator()
    dialog = make(qtbot, estimator)
    wait_for_text(qtbot, dialog)
    dialog.radios[CompressionLevel.HIGH].setChecked(True)
    qtbot.waitUntil(lambda: HIGH in estimator.calls and idle(dialog), timeout=TIMEOUT)
    assert dialog.cached_estimate(HIGH) is not None
    dialog.radios[CompressionLevel.MEDIUM].setChecked(True)
    assert shown(dialog) == summary_of(dialog.cached_estimate(MEDIUM))  # al instante: sin esperar
    dialog.radios[CompressionLevel.HIGH].setChecked(True)
    assert shown(dialog) == summary_of(dialog.cached_estimate(HIGH))
    qtbot.wait(120)
    assert estimator.calls == [MEDIUM, HIGH]  # ningún trabajo nuevo


def test_choosing_custom_calculates_with_the_slider_value(qtbot: QtBot) -> None:
    estimator = FakeEstimator()
    dialog = make(qtbot, estimator)
    wait_for_text(qtbot, dialog)
    dialog.custom_radio.setChecked(True)
    qtbot.waitUntil(lambda: custom(75) in estimator.calls and idle(dialog), timeout=TIMEOUT)
    assert shown(dialog) == summary_of(dialog.cached_estimate(custom(75)))


# --- deslizador --------------------------------------------------------------------------------


def custom_ready(qtbot: QtBot, estimator: FakeEstimator, **kwargs: object) -> CompressOptionsDialog:
    dialog = make(qtbot, estimator, **kwargs)
    wait_for_text(qtbot, dialog)
    dialog.custom_radio.setChecked(True)
    qtbot.waitUntil(lambda: custom(75) in estimator.calls and idle(dialog), timeout=TIMEOUT)
    return dialog


def test_dragging_the_slider_does_not_launch_calculations_until_it_is_released(
    qtbot: QtBot,
) -> None:
    estimator = FakeEstimator()
    dialog = custom_ready(qtbot, estimator)
    calls = len(estimator.calls)
    dialog.slider.setSliderDown(True)
    for value in (10, 20, 30, 40, 50):
        dialog.slider.setValue(value)
    qtbot.wait(150)  # más que el retardo de asentamiento
    assert len(estimator.calls) == calls
    assert shown(dialog) == "Suelta para calcular el peso…"
    dialog.slider.setSliderDown(False)  # suelta el ratón
    qtbot.waitUntil(lambda: custom(50) in estimator.calls and idle(dialog), timeout=TIMEOUT)
    assert estimator.calls[calls:] == [custom(50)]  # un único cálculo, del valor final
    assert shown(dialog) == summary_of(dialog.cached_estimate(custom(50)))


def test_a_cached_value_is_shown_even_while_dragging(qtbot: QtBot) -> None:
    estimator = FakeEstimator()
    dialog = custom_ready(qtbot, estimator)
    calls = len(estimator.calls)
    dialog.slider.setSliderDown(True)
    dialog.slider.setValue(30)
    assert shown(dialog) == "Suelta para calcular el peso…"
    dialog.slider.setValue(75)  # ya calculado
    assert shown(dialog) == summary_of(dialog.cached_estimate(custom(75)))
    dialog.slider.setSliderDown(False)
    qtbot.wait(100)
    assert len(estimator.calls) == calls


def test_keyboard_or_click_changes_wait_for_the_debounce_and_collapse_into_one_job(
    qtbot: QtBot,
) -> None:
    estimator = FakeEstimator()
    dialog = custom_ready(qtbot, estimator, debounce_ms=80)
    calls = len(estimator.calls)
    for value in (41, 42, 43, 44):
        dialog.slider.setValue(value)
    assert shown(dialog) == "Calculando peso estimado…"
    assert len(estimator.calls) == calls  # todavía nada: se espera a que el valor se asiente
    qtbot.waitUntil(lambda: custom(44) in estimator.calls and idle(dialog), timeout=TIMEOUT)
    assert estimator.calls[calls:] == [custom(44)]
    assert shown(dialog) == summary_of(dialog.cached_estimate(custom(44)))


# --- cancelación y resultados obsoletos ------------------------------------------------------------


def test_changing_the_option_cancels_the_running_calculation_and_shows_the_new_one(
    qtbot: QtBot,
) -> None:
    estimator = FakeEstimator()
    gate = estimator.block(MEDIUM)
    dialog = make(qtbot, estimator)
    qtbot.waitUntil(lambda: estimator.calls == [MEDIUM], timeout=TIMEOUT)
    assert shown(dialog) == "Calculando peso estimado…"
    dialog.radios[CompressionLevel.HIGH].setChecked(True)
    qtbot.waitUntil(lambda: HIGH in estimator.calls, timeout=TIMEOUT)
    assert estimator.cancelled == [MEDIUM]  # el anterior recibió la cancelación
    wait_for_text(qtbot, dialog)
    assert dialog.cached_estimate(MEDIUM) is None
    assert shown(dialog) == summary_of(dialog.cached_estimate(HIGH))
    gate.set()


def test_a_late_result_for_an_old_selection_is_discarded(qtbot: QtBot) -> None:
    estimator = FakeEstimator()
    estimator.ignore_cancel = True  # termina tarde aunque se le pida parar
    gate = estimator.block(MEDIUM)
    dialog = make(qtbot, estimator)
    qtbot.waitUntil(lambda: estimator.calls == [MEDIUM], timeout=TIMEOUT)
    dialog.radios[CompressionLevel.LOW].setChecked(True)
    gate.set()  # llega el resultado viejo
    qtbot.waitUntil(lambda: LOW in estimator.calls and idle(dialog), timeout=TIMEOUT)
    qtbot.wait(100)
    assert dialog.cached_estimate(MEDIUM) is None  # descartado
    assert shown(dialog) == summary_of(dialog.cached_estimate(LOW))


def test_a_failed_calculation_shows_a_short_message_and_keeps_the_dialog_usable(
    qtbot: QtBot,
) -> None:
    estimator = FakeEstimator()
    estimator.fail = True
    dialog = make(qtbot, estimator)
    wait_for_text(qtbot, dialog, "No se pudo calcular")
    assert shown(dialog) == strings_es.CompressDialog.ESTIMATE_FAILED
    assert dialog.cached_estimate(MEDIUM) is None  # los fallos no se guardan
    ok = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
    assert ok is not None and ok.isEnabled()
    estimator.fail = False
    dialog.radios[CompressionLevel.HIGH].setChecked(True)
    wait_for_text(qtbot, dialog)


# --- PDFs grandes --------------------------------------------------------------------------------


def test_a_big_pdf_never_calculates_on_its_own_and_offers_a_manual_button(qtbot: QtBot) -> None:
    estimator = FakeEstimator()
    dialog = make(qtbot, estimator, size=30 * MIB)
    dialog.show()
    qtbot.wait(150)
    assert estimator.calls == []
    assert shown(dialog) == strings_es.CompressDialog.ESTIMATE_MANUAL_HINT
    button = dialog.estimate_button
    assert button.isVisibleTo(dialog) and button.text() == "Calcular peso"
    assert 0 < len(button.toolTip()) <= strings_es.RIBBON_TOOLTIP_MAX_CHARS
    dialog.radios[CompressionLevel.HIGH].setChecked(True)
    dialog.custom_radio.setChecked(True)
    dialog.slider.setValue(33)
    qtbot.wait(150)
    assert estimator.calls == []  # ni al cambiar de opción ni al mover el deslizador
    button.click()
    qtbot.waitUntil(lambda: estimator.calls == [custom(33)], timeout=TIMEOUT)
    wait_for_text(qtbot, dialog)
    assert not button.isVisibleTo(dialog)  # ya calculado: se ve el resultado
    dialog.radios[CompressionLevel.LOW].setChecked(True)
    assert button.isVisibleTo(dialog) and estimator.calls == [custom(33)]


def test_the_threshold_is_injectable(qtbot: QtBot) -> None:
    estimator = FakeEstimator()
    manual = make(qtbot, estimator, size=2 * MIB, auto_estimate_max_bytes=MIB)
    qtbot.wait(100)
    assert estimator.calls == [] and manual.estimate_button.isVisibleTo(manual)
    automatic = make(qtbot, estimator, size=MIB, auto_estimate_max_bytes=MIB)  # justo en el umbral
    wait_for_text(qtbot, automatic)
    assert estimator.calls == [MEDIUM]


# --- «Comprimir» y cierre limpio ---------------------------------------------------------------------


def stop_check(dialog: CompressOptionsDialog) -> None:
    runner = dialog._runner
    assert runner is not None
    assert runner._pool.activeThreadCount() == 0 and not runner.busy


@pytest.mark.parametrize("how", ["accept", "reject", "close"])
def test_closing_in_any_way_cancels_and_releases_the_thread(qtbot: QtBot, how: str) -> None:
    estimator = FakeEstimator()
    estimator.block(MEDIUM)
    dialog = make(qtbot, estimator)
    dialog.show()
    qtbot.waitUntil(lambda: estimator.calls == [MEDIUM], timeout=TIMEOUT)
    ok = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
    assert ok is not None and ok.isEnabled()  # «Comprimir» no espera a la estimación
    {"accept": dialog.accept, "reject": dialog.reject, "close": dialog.close}[how]()
    stop_check(dialog)
    assert estimator.cancelled == [MEDIUM]
    assert dialog.choice() == MEDIUM
    qtbot.wait(100)  # no queda ninguna señal colgando
    assert not dialog.isVisible()


def test_pressing_compress_while_calculating_returns_the_current_choice(qtbot: QtBot) -> None:
    estimator = FakeEstimator()
    estimator.block(custom(75))
    dialog = make(qtbot, estimator)
    wait_for_text(qtbot, dialog)
    dialog.custom_radio.setChecked(True)
    qtbot.waitUntil(lambda: custom(75) in estimator.calls, timeout=TIMEOUT)
    ok = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
    assert ok is not None and ok.isEnabled()
    ok.click()
    assert dialog.result() == dialog.DialogCode.Accepted
    assert dialog.choice() == custom(75)
    stop_check(dialog)


# --- diseño de ancho fijo ---------------------------------------------------------------------------


def test_the_width_stays_520_and_the_height_never_jumps_between_states(
    qtbot: QtBot, styled: None
) -> None:
    estimator = FakeEstimator()
    gate = estimator.block(MEDIUM)
    dialog = make(qtbot, estimator)
    dialog.show()
    qtbot.waitUntil(lambda: estimator.calls == [MEDIUM], timeout=TIMEOUT)
    calculating = dialog.size()
    assert calculating.width() == DIALOG_WIDTH == 520
    assert dialog.minimumSize() == dialog.maximumSize() == calculating
    check_compact(dialog)
    gate.set()
    wait_for_text(qtbot, dialog)
    assert dialog.size() == calculating  # con resultado: mismo alto
    estimator.fail = True
    dialog.radios[CompressionLevel.HIGH].setChecked(True)
    wait_for_text(qtbot, dialog, "No se pudo calcular")
    assert dialog.size() == calculating  # con error: mismo alto
    check_compact(dialog)
    dialog.resize(1200, 900)
    qtbot.wait(20)
    assert dialog.size() == calculating


@pytest.mark.parametrize("big", [False, True])
def test_custom_state_with_the_estimate_line_is_compact(
    qtbot: QtBot, styled: None, big: bool
) -> None:
    estimator = FakeEstimator()
    dialog = make(qtbot, estimator, size=30 * MIB if big else SIZE)
    dialog.show()
    dialog.custom_radio.setChecked(True)
    qtbot.wait(60)
    assert dialog.width() == 520
    assert dialog.minimumSize() == dialog.maximumSize()
    check_compact(dialog)
    label = dialog.status_label
    assert label.height() >= label.heightForWidth(label.width())
    for widget in (dialog.estimate_box, dialog.warning_label):
        assert widget.isVisibleTo(dialog)
    assert dialog.warning_label.y() + dialog.warning_label.height() <= dialog.estimate_box.y() + 40



# --- arranque diferido (sin parpadeo al expandir «Personalizada») ---------------------------------


def test_the_worker_never_starts_in_the_same_turn_as_the_layout_change(qtbot: QtBot) -> None:
    estimator = FakeEstimator()
    dialog = make(qtbot, estimator, start_delay_ms=300)
    dialog.show()
    assert estimator.calls == []  # ni siquiera al abrir: primero se pinta
    assert shown(dialog) == "Calculando peso estimado…"
    wait_for_text(qtbot, dialog)
    assert estimator.calls == [MEDIUM]
    closed_height = dialog.height()
    dialog.custom_radio.setChecked(True)
    assert dialog.custom_box.isVisible() and dialog.height() > closed_height  # geometría ya nueva
    assert estimator.calls == [MEDIUM]  # y el hilo todavía no arrancó
    assert shown(dialog) == "Calculando peso estimado…"
    qtbot.waitUntil(lambda: custom(75) in estimator.calls, timeout=TIMEOUT)
    wait_for_text(qtbot, dialog)


def test_changing_the_option_before_the_deferred_start_cancels_it(qtbot: QtBot) -> None:
    estimator = FakeEstimator()
    dialog = make(qtbot, estimator, start_delay_ms=250)
    dialog.show()
    wait_for_text(qtbot, dialog)
    dialog.custom_radio.setChecked(True)  # arranque pendiente de 75 %
    dialog.radios[CompressionLevel.HIGH].setChecked(True)  # cambia antes de que dispare
    qtbot.wait(450)
    assert custom(75) not in estimator.calls  # ningún cálculo huérfano
    assert estimator.calls == [MEDIUM, HIGH]
    assert shown(dialog) == summary_of(dialog.cached_estimate(HIGH))


def test_going_back_to_a_cached_option_cancels_the_pending_start(qtbot: QtBot) -> None:
    estimator = FakeEstimator()
    dialog = make(qtbot, estimator, start_delay_ms=250)
    dialog.show()
    wait_for_text(qtbot, dialog)
    dialog.custom_radio.setChecked(True)
    dialog.radios[CompressionLevel.MEDIUM].setChecked(True)  # ya en caché: respuesta instantánea
    assert shown(dialog) == summary_of(dialog.cached_estimate(MEDIUM))
    qtbot.wait(400)
    assert estimator.calls == [MEDIUM]


@pytest.mark.parametrize("how", ["accept", "reject", "close"])
def test_closing_before_the_deferred_start_launches_nothing(qtbot: QtBot, how: str) -> None:
    estimator = FakeEstimator()
    dialog = make(qtbot, estimator, start_delay_ms=250)
    dialog.show()
    {"accept": dialog.accept, "reject": dialog.reject, "close": dialog.close}[how]()
    qtbot.wait(450)
    assert estimator.calls == []
    assert not dialog._start_timer.isActive() and dialog._start_choice is None
    runner = dialog._runner
    assert runner is not None and not runner.busy and runner._pool.activeThreadCount() == 0


# --- ninguna ventana fantasma (subwidgets que se vuelven top-level) -----------------------------------


class _WindowSpy(QObject):
    """Registra toda ventana de nivel superior que llegue a mostrarse."""

    def __init__(self) -> None:
        super().__init__()
        self.shown: list[str] = []

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Show and isinstance(watched, QWidget) and watched.isWindow():
            self.shown.append(f"{type(watched).__name__}:{watched.windowTitle()}")
        return False


def test_no_extra_top_level_window_is_ever_created_or_shown(qtbot: QtBot) -> None:
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    before = set(app.topLevelWidgets())
    spy = _WindowSpy()
    app.installEventFilter(spy)
    try:
        for searcher in (None, lambda target, known, token: None):  # con y sin peso objetivo
            for size in (SIZE, 30 * MIB):  # automático y manual
                estimator = FakeEstimator()
                dialog = CompressOptionsDialog(
                    "informe.pdf", 7, size, estimator=estimator, searcher=searcher  # type: ignore[arg-type]
                )
                qtbot.addWidget(dialog)
                assert spy.shown == []  # construir no muestra nada
                dialog.show()
                dialog.custom_radio.setChecked(True)
                if searcher is not None:
                    dialog.target_edit.setText("abv")
                    dialog.target_button.click()  # error inline
                    dialog.target_edit.setText("1 MB")  # lo oculta
                dialog.radios[CompressionLevel.HIGH].setChecked(True)  # oculta «Personalizada»
                qtbot.wait(120)
                extra = [
                    w
                    for w in app.topLevelWidgets()
                    if w not in before and w is not dialog and w.isVisible()
                ]
                assert extra == []
                assert spy.shown == [f"CompressOptionsDialog:{dialog.windowTitle()}"]
                dialog.close()
                spy.shown.clear()
    finally:
        app.removeEventFilter(spy)


def test_every_subwidget_has_a_parent_and_is_not_a_window(qtbot: QtBot) -> None:
    dialog = CompressOptionsDialog(
        "informe.pdf",
        7,
        SIZE,
        estimator=FakeEstimator(),
        searcher=lambda t, k, c: None,  # type: ignore[arg-type,return-value]
    )
    qtbot.addWidget(dialog)
    windows = [w for w in dialog.findChildren(QWidget) if w.isWindow()]
    assert windows == []
    for name in ("custom_box", "custom_panel", "target_box", "warning_box", "estimate_box", "estimate_stack"):
        widget = getattr(dialog, name)
        assert widget.parentWidget() is not None and not widget.isWindow(), name
