"""Panel de progreso: barra con porcentaje, etapa actual y botón "Cancelar"."""
from __future__ import annotations

from typing import Final

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget

from domain.progress import MAX_STAGE_CHARS, ProgressUpdate
from ui import strings_es
from ui.workers.qt_operation_runner import OperationHandle

_ELLIPSIS: Final = "…"


def fit_stage_text(stage: str) -> str:
    """Texto de etapa de 1 a 80 caracteres (req. 12.2)."""
    text = stage.strip()
    if not text:
        return strings_es.Dialogs.PROGRESS_STARTING
    if len(text) > MAX_STAGE_CHARS:
        return text[: MAX_STAGE_CHARS - 1] + _ELLIPSIS
    return text


class ProgressPanel(QFrame):
    """Se muestra de forma síncrona con ``start()`` antes de lanzar el trabajo (req. 12.1).

    "Cancelar" se deshabilita en cuanto se pulsa, para evitar activaciones repetidas.
    """

    cancel_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._handle: OperationHandle | None = None
        self.setObjectName("progressPanel")
        text = strings_es.Dialogs
        self.title_label = QLabel(text.PROGRESS_TITLE)
        self.title_label.setObjectName("confirmationTitle")
        self.stage_label = QLabel(text.PROGRESS_STARTING)
        self.stage_label.setWordWrap(True)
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

        self.cancel_button.clicked.connect(self._on_cancel_clicked)
        self.hide()

    # -- ciclo de vida --------------------------------------------------------------------

    def start(self, stage: str | None = None) -> None:
        """Muestra el panel en 0 % con "Cancelar" habilitado."""
        self.bar.setValue(0)
        self.stage_label.setText(fit_stage_text(stage or ""))
        self.cancel_button.setText(strings_es.Dialogs.CANCEL_OPERATION.label)
        self.cancel_button.setEnabled(True)
        self.show()

    def finish(self) -> None:
        """Oculta el panel (éxito, error o cancelación)."""
        self.hide()

    def update_progress(self, update: ProgressUpdate) -> None:
        """El porcentaje nunca retrocede; la etapa se ajusta a 1-80 caracteres."""
        self.bar.setValue(max(self.bar.value(), update.percent))
        self.stage_label.setText(fit_stage_text(update.stage))

    def set_cancel_enabled(self, enabled: bool) -> None:
        self.cancel_button.setEnabled(enabled)
        if not enabled:
            self.cancel_button.setText(strings_es.Dialogs.CANCELLING)

    def bind(self, handle: OperationHandle) -> None:
        """Conecta el panel con una operación en curso del ejecutor."""
        if self._handle is not None:
            self.cancel_requested.disconnect(self._handle.request_cancel)
        self._handle = handle
        signals = handle.signals
        signals.progress.connect(self.update_progress)
        signals.cancel_enabled_changed.connect(self.set_cancel_enabled)
        self.cancel_requested.connect(handle.request_cancel)

    # -- interno -----------------------------------------------------------------------------

    def _on_cancel_clicked(self) -> None:
        self.set_cancel_enabled(False)
        self.cancel_requested.emit()
