"""Panel de progreso: barra, etapa con página actual, tiempos y botón "Cancelar"."""
from __future__ import annotations

import math
import time
from collections.abc import Callable
from typing import Final

from PySide6.QtCore import QTimer, Signal
from PySide6.QtGui import QCloseEvent, QHideEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget

from domain.progress import MAX_STAGE_CHARS, EtaEstimator, ProgressUpdate, TimeEstimate
from ui import strings_es
from ui.workers.qt_operation_runner import OperationHandle

_ELLIPSIS: Final = "…"
TICK_INTERVAL_MS: Final = 1_000
"""El tiempo transcurrido avanza cada segundo aunque no lleguen avances: prueba de que sigue vivo."""

_SECONDS_PER_MINUTE: Final = 60
_SECONDS_PER_HOUR: Final = 3_600
_ROUND_SECONDS_TO: Final = 5
_MAX_SECONDS_SHOWN: Final = 55  # por encima se muestran minutos ("60 s" se leería mal)


def fit_stage_text(stage: str) -> str:
    """Texto de etapa de 1 a 80 caracteres (req. 12.2)."""
    text = stage.strip()
    if not text:
        return strings_es.Dialogs.PROGRESS_STARTING
    if len(text) > MAX_STAGE_CHARS:
        return text[: MAX_STAGE_CHARS - 1] + _ELLIPSIS
    return text


def stage_text(update: ProgressUpdate) -> str:
    """Etapa y, si hay varias páginas, "Página X de N" (sin cortar nunca los números).

    Con ``step_done == 0`` (aviso de inicio de etapa) o una sola página solo se muestra la etapa.
    """
    stage = fit_stage_text(update.stage)
    done, total = update.step_done, update.step_total
    if not done or total is None or total <= 1:
        return stage
    template = strings_es.Dialogs.PROGRESS_PAGE_OF
    suffix_length = len(template.format(stage="", done=done, total=total))
    room = MAX_STAGE_CHARS - suffix_length
    if len(stage) > room:
        stage = stage[: max(room - 1, 1)] + _ELLIPSIS
    return template.format(stage=stage, done=done, total=total)


def format_elapsed(seconds: float) -> str:
    """``mm:ss``, o ``h:mm:ss`` desde la primera hora."""
    whole = max(0, int(seconds))
    hours, rest = divmod(whole, _SECONDS_PER_HOUR)
    minutes, secs = divmod(rest, _SECONDS_PER_MINUTE)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_remaining(seconds: float) -> str:
    """Tiempo aproximado: segundos de 5 en 5, luego minutos y, desde 1 h, horas y minutos."""
    text = strings_es.Dialogs
    if seconds <= _MAX_SECONDS_SHOWN:
        rounded = max(_ROUND_SECONDS_TO, math.ceil(seconds / _ROUND_SECONDS_TO) * _ROUND_SECONDS_TO)
        return text.PROGRESS_REMAINING_SECONDS.format(seconds=rounded)
    total_minutes = max(1, round(seconds / _SECONDS_PER_MINUTE))
    if total_minutes < _SECONDS_PER_MINUTE:
        return text.PROGRESS_REMAINING_MINUTES.format(minutes=total_minutes)
    hours, minutes = divmod(total_minutes, _SECONDS_PER_MINUTE)
    return text.PROGRESS_REMAINING_HOURS.format(hours=hours, minutes=minutes)


def time_text(estimate: TimeEstimate, *, cancelling: bool = False) -> str:
    """Línea de tiempos: transcurrido limpio salvo que haya (o vaya a haber) una estimación."""
    text = strings_es.Dialogs
    elapsed = format_elapsed(estimate.elapsed_s)
    if cancelling:
        return text.PROGRESS_CANCELLING_NOTE.format(elapsed=elapsed)
    if estimate.remaining_s is not None and estimate.remaining_s > 0:
        remaining = format_remaining(estimate.remaining_s)
        return text.PROGRESS_ELAPSED_REMAINING.format(elapsed=elapsed, remaining=remaining)
    if estimate.calculating:
        return text.PROGRESS_ELAPSED_CALCULATING.format(elapsed=elapsed)
    return text.PROGRESS_ELAPSED.format(elapsed=elapsed)


class ProgressPanel(QFrame):
    """Se muestra de forma síncrona con ``start()`` antes de lanzar el trabajo (req. 12.1).

    "Cancelar" se deshabilita en cuanto se pulsa, para evitar activaciones repetidas.

    Un ``QTimer`` de 1 s refresca el tiempo transcurrido mientras el panel está activo. Se detiene
    siempre que la operación termina (``finish``, que cubre éxito, error y cancelación), cuando el
    panel se oculta o se cierra, y se destruye con el panel (es su hijo).
    """

    cancel_requested = Signal()

    def __init__(
        self, parent: QWidget | None = None, clock: Callable[[], float] = time.monotonic
    ) -> None:
        super().__init__(parent)
        self._handle: OperationHandle | None = None
        self._clock = clock
        self._estimator: EtaEstimator | None = None
        self._cancelling = False
        self.setObjectName("progressPanel")
        text = strings_es.Dialogs
        self.title_label = QLabel(text.PROGRESS_TITLE)
        self.title_label.setObjectName("confirmationTitle")
        self.stage_label = QLabel(text.PROGRESS_STARTING)
        self.stage_label.setWordWrap(True)
        self.time_label = QLabel("")
        self.time_label.setObjectName("progressTime")
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setFormat(text.PROGRESS_PERCENT.format(percent="%p"))
        self.cancel_button = QPushButton(text.CANCEL_OPERATION.label)
        self.cancel_button.setToolTip(text.CANCEL_OPERATION.tooltip)

        row = QHBoxLayout()
        row.addWidget(self.bar, 1)
        row.addWidget(self.cancel_button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.title_label)
        layout.addWidget(self.stage_label)
        layout.addLayout(row)
        layout.addWidget(self.time_label)

        self._timer = QTimer(self)
        self._timer.setInterval(TICK_INTERVAL_MS)
        self._timer.timeout.connect(self._on_tick)

        self.cancel_button.clicked.connect(self._on_cancel_clicked)
        self.hide()

    # -- ciclo de vida --------------------------------------------------------------------

    def start(self, stage: str | None = None) -> None:
        """Muestra el panel en 0 % con "Cancelar" habilitado y arranca el reloj."""
        self.bar.setValue(0)
        self.stage_label.setText(fit_stage_text(stage or ""))
        self.cancel_button.setText(strings_es.Dialogs.CANCEL_OPERATION.label)
        self.cancel_button.setEnabled(True)
        self._cancelling = False
        self._estimator = EtaEstimator(self._clock)
        self._refresh_time()
        self.show()
        self._timer.start()

    def finish(self) -> None:
        """Detiene el reloj y oculta el panel (éxito, error o cancelación)."""
        self._stop_clock()
        self.hide()

    def update_progress(self, update: ProgressUpdate) -> None:
        """El porcentaje nunca retrocede; la etapa se ajusta a 1-80 caracteres."""
        self.bar.setValue(max(self.bar.value(), update.percent))
        self.stage_label.setText(stage_text(update))
        if self._estimator is not None:
            self._estimator.update(update)
            self._refresh_time()

    def set_cancel_enabled(self, enabled: bool) -> None:
        self.cancel_button.setEnabled(enabled)
        if not enabled:
            self.cancel_button.setText(strings_es.Dialogs.CANCELLING)
            self._cancelling = True
            self._refresh_time()

    def bind(self, handle: OperationHandle) -> None:
        """Conecta el panel con una operación en curso del ejecutor."""
        if self._handle is not None:
            self.cancel_requested.disconnect(self._handle.request_cancel)
        self._handle = handle
        signals = handle.signals
        signals.progress.connect(self.update_progress)
        signals.cancel_enabled_changed.connect(self.set_cancel_enabled)
        self.cancel_requested.connect(handle.request_cancel)

    # -- reloj ----------------------------------------------------------------------------

    @property
    def clock_is_running(self) -> bool:
        return self._timer.isActive()

    def _stop_clock(self) -> None:
        self._timer.stop()
        self._estimator = None

    def _on_tick(self) -> None:
        if self._estimator is None or self.isHidden():
            self._stop_clock()
            return
        self._refresh_time()

    def _refresh_time(self) -> None:
        if self._estimator is None:
            return
        self.time_label.setText(time_text(self._estimator.snapshot(), cancelling=self._cancelling))

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802 - firma de Qt
        # Al minimizar la ventana Qt también oculta a los hijos, pero ``isHidden`` solo es cierto
        # si se ocultó este panel; en ese caso la operación terminó y el reloj debe parar.
        if self.isHidden():
            self._stop_clock()
        super().hideEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - firma de Qt
        self._stop_clock()
        super().closeEvent(event)

    # -- interno -----------------------------------------------------------------------------

    def _on_cancel_clicked(self) -> None:
        self.set_cancel_enabled(False)
        self.cancel_requested.emit()
