"""Opciones de «Comprimir PDF»: datos del archivo y elección del nivel (Equilibrada por defecto).

Además de los tres niveles ofrece «Personalizada — forzar compresión», con un deslizador de
intensidad y una advertencia en rojo que solo aparecen al elegirla. El diálogo tiene tamaño
fijo (sin estirarse al maximizar): se recalcula solo cuando aparece o se oculta la parte
personalizada, así los controles quedan siempre juntos y sin recortes.

Con un ``estimator`` muestra el peso real estimado de la opción elegida, calculado en un hilo
aparte y guardado en una caché en memoria. Hasta ``auto_estimate_max_bytes`` se calcula solo
(al abrir, al cambiar de opción y al soltar o asentarse el deslizador); con PDFs mayores solo
a petición, con el botón «Calcular peso». «Comprimir» nunca espera a la estimación.
"""
from __future__ import annotations

from typing import Final

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from domain.compression import (
    AUTO_ESTIMATE_MAX_BYTES,
    DEFAULT_COMPRESSION_LEVEL,
    DEFAULT_CUSTOM_STRENGTH,
    MAX_CUSTOM_STRENGTH,
    MIN_CUSTOM_STRENGTH,
    CompressionEstimate,
    CompressionLevel,
)
from ui import strings_es
from ui.compression_text import estimate_text, format_file_info
from ui.dialogs.compress_choice import CompressChoice
from ui.strings_es import ToolText
from ui.workers.estimate_runner import CompressionEstimator, EstimateRunner

DIALOG_WIDTH: Final = 520
DEBOUNCE_MS: Final = 400


def level_texts() -> dict[CompressionLevel, ToolText]:
    text = strings_es.CompressDialog
    return {
        CompressionLevel.LOW: text.LEVEL_LOW,
        CompressionLevel.MEDIUM: text.LEVEL_MEDIUM,
        CompressionLevel.HIGH: text.LEVEL_HIGH,
    }


class CompressOptionsDialog(QDialog):
    """Muestra solo el nombre del archivo (nunca la ruta), sus páginas y su tamaño actual."""

    def __init__(
        self,
        file_name: str,
        page_count: int,
        size_bytes: int,
        parent: QWidget | None = None,
        *,
        estimator: CompressionEstimator | None = None,
        auto_estimate_max_bytes: int = AUTO_ESTIMATE_MAX_BYTES,
        debounce_ms: int = DEBOUNCE_MS,
    ) -> None:
        super().__init__(parent)
        text = strings_es.CompressDialog
        self._cache: dict[CompressChoice, CompressionEstimate] = {}
        self._manual = estimator is not None and size_bytes > auto_estimate_max_bytes
        self._runner = EstimateRunner(estimator, self) if estimator is not None else None
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(debounce_ms)
        self.setWindowTitle(text.TITLE)
        self.setModal(True)
        layout = QVBoxLayout(self)
        layout.setSpacing(4)
        self.intro_label = QLabel(text.INTRO)
        self.intro_label.setWordWrap(True)
        layout.addWidget(self.intro_label)
        self.file_label = QLabel(format_file_info(file_name, page_count, size_bytes))
        self.file_label.setObjectName("confirmationPath")
        self.file_label.setWordWrap(True)
        layout.addWidget(self.file_label)
        layout.addSpacing(6)
        layout.addWidget(QLabel(text.LEVEL_LABEL))
        self._group = QButtonGroup(self)
        self.radios: dict[CompressionLevel, QRadioButton] = {}
        for level, tool in level_texts().items():
            radio = QRadioButton(tool.label)
            radio.setToolTip(tool.tooltip)
            radio.setChecked(level is DEFAULT_COMPRESSION_LEVEL)
            self._group.addButton(radio)
            self.radios[level] = radio
            layout.addWidget(radio)
            layout.addWidget(self._description(tool.tooltip))
        self.custom_radio = QRadioButton(text.LEVEL_CUSTOM.label)
        self.custom_radio.setToolTip(text.LEVEL_CUSTOM.tooltip)
        self._group.addButton(self.custom_radio)
        layout.addWidget(self.custom_radio)
        layout.addWidget(self._description(text.LEVEL_CUSTOM.tooltip))
        self._build_custom_box(layout)
        self._build_estimate_box(layout)
        layout.addSpacing(6)
        self.note_label = QLabel(text.NOTE)
        self.note_label.setObjectName("hintText")
        self.note_label.setWordWrap(True)
        layout.addWidget(self.note_label)
        layout.addStretch(1)  # el espacio sobrante (si lo hubiera) va antes de los botones
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        cancel = self.buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if ok is not None:
            ok.setText(text.COMPRESS)
        if cancel is not None:
            cancel.setText(strings_es.Dialogs.CANCEL)
        layout.addWidget(self.buttons)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.custom_radio.toggled.connect(self._on_custom_toggled)
        self.slider.valueChanged.connect(self._on_strength_changed)
        self._on_strength_changed(self.slider.value())
        self._group.buttonToggled.connect(self._on_option_toggled)
        self.slider.valueChanged.connect(self._on_slider_value)
        self.slider.sliderReleased.connect(self._on_slider_released)
        self._debounce.timeout.connect(self._request_estimate)
        self.estimate_button.clicked.connect(lambda: self._request_estimate(manual=True))
        if self._runner is not None:
            self._runner.finished.connect(self._on_estimate_finished)
        self._reserve_estimate_height()
        self._fit()
        self._request_estimate()

    @staticmethod
    def _description(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("hintText")
        label.setWordWrap(True)
        label.setContentsMargins(24, 0, 0, 6)
        return label

    def _build_custom_box(self, layout: QVBoxLayout) -> None:
        text = strings_es.CompressDialog
        self.custom_box = QWidget()
        box = QVBoxLayout(self.custom_box)
        box.setContentsMargins(24, 0, 0, 0)
        box.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.soft_label = QLabel(text.CUSTOM_SOFT)
        self.soft_label.setObjectName("hintText")
        self.extreme_label = QLabel(text.CUSTOM_EXTREME)
        self.extreme_label.setObjectName("hintText")
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(MIN_CUSTOM_STRENGTH, MAX_CUSTOM_STRENGTH)
        self.slider.setValue(DEFAULT_CUSTOM_STRENGTH)
        self.slider.setToolTip(text.CUSTOM_SLIDER_TOOLTIP)
        self.slider.setAccessibleName(text.CUSTOM_STRENGTH.format(value=""))
        row.addWidget(self.soft_label)
        row.addWidget(self.slider, 1)
        row.addWidget(self.extreme_label)
        box.addLayout(row)
        self.strength_label = QLabel()
        self.strength_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        box.addWidget(self.strength_label)
        self.warning_label = QLabel(text.CUSTOM_WARNING)
        self.warning_label.setObjectName("errorText")  # rojo del tema para errores y avisos
        self.warning_label.setWordWrap(True)
        box.addWidget(self.warning_label)
        self.custom_box.setVisible(False)
        layout.addWidget(self.custom_box)

    def _build_estimate_box(self, layout: QVBoxLayout) -> None:
        text = strings_es.CompressDialog
        self.estimate_box = QWidget()
        row = QHBoxLayout(self.estimate_box)
        row.setContentsMargins(0, 2, 0, 2)
        self.estimate_label = QLabel()
        self.estimate_label.setObjectName("estimateText")
        self.estimate_label.setWordWrap(True)
        self.estimate_button = QPushButton(text.ESTIMATE_BUTTON.label)
        self.estimate_button.setToolTip(text.ESTIMATE_BUTTON.tooltip)
        self.estimate_button.setAutoDefault(False)
        self.estimate_button.setVisible(False)
        row.addWidget(self.estimate_label, 1)
        row.addWidget(self.estimate_button)
        self.estimate_box.setVisible(self._runner is not None)
        layout.addWidget(self.estimate_box)

    def _reserve_estimate_height(self) -> None:
        """Altura fija para dos líneas (o el botón): el texto cambia sin mover nada."""
        lines = 2 * self.estimate_label.fontMetrics().lineSpacing() + 4
        self.estimate_box.setFixedHeight(max(lines, self.estimate_button.sizeHint().height()) + 4)

    # -- tamaño fijo ---------------------------------------------------------------------

    def _fit(self) -> None:
        """Ancho fijo y alto justo para el contenido visible: no se estira ni se recorta."""
        layout = self.layout()
        if layout is None:
            return
        layout.activate()
        height = max(layout.totalHeightForWidth(DIALOG_WIDTH), layout.totalMinimumSize().height())
        self.setFixedSize(DIALOG_WIDTH, height)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._reserve_estimate_height()  # con la hoja de estilos ya aplicada las fuentes miden lo real
        self._fit()

    # -- estado --------------------------------------------------------------------------

    def _on_custom_toggled(self, checked: bool) -> None:
        self.custom_box.setVisible(checked)
        self._fit()

    def _on_strength_changed(self, value: int) -> None:
        self.strength_label.setText(strings_es.CompressDialog.CUSTOM_STRENGTH.format(value=value))

    def is_custom(self) -> bool:
        return self.custom_radio.isChecked()

    def level(self) -> CompressionLevel:
        for level, radio in self.radios.items():
            if radio.isChecked():
                return level
        return DEFAULT_COMPRESSION_LEVEL

    def choice(self) -> CompressChoice:
        if self.is_custom():
            return CompressChoice(CompressionLevel.HIGH, self.slider.value())
        return CompressChoice(self.level())

    # -- estimación del peso -------------------------------------------------------------

    def cached_estimate(self, choice: CompressChoice | None = None) -> CompressionEstimate | None:
        return self._cache.get(choice if choice is not None else self.choice())

    def _show_estimate(self, text: str, *, error: bool = False) -> None:
        self.estimate_label.setText(text)
        self.estimate_label.setProperty("state", "error" if error else "")
        style = self.estimate_label.style()
        style.unpolish(self.estimate_label)
        style.polish(self.estimate_label)

    def _refresh_button(self) -> None:
        busy = self._runner is not None and self._runner.busy
        self.estimate_button.setVisible(self._manual and self.choice() not in self._cache)
        self.estimate_button.setEnabled(not busy)

    def _request_estimate(self, manual: bool = False) -> None:
        """Muestra la estimación de la opción actual: de la caché al instante o lanzando un
        cálculo. En PDFs grandes solo se calcula a petición (``manual``)."""
        runner = self._runner
        if runner is None:
            return
        self._debounce.stop()
        text = strings_es.CompressDialog
        choice = self.choice()
        cached = self._cache.get(choice)
        if cached is not None:
            runner.cancel()
            self._show_estimate(estimate_text(cached))
        elif self._manual and not manual:
            runner.cancel()
            self._show_estimate(text.ESTIMATE_MANUAL_HINT)
        elif self.is_custom() and self.slider.isSliderDown():
            runner.cancel()
            self._show_estimate(text.ESTIMATE_RELEASE)
        else:
            self._show_estimate(text.ESTIMATE_CALCULATING)
            runner.start(choice)
        self._refresh_button()

    def _on_option_toggled(self, _button: object, checked: bool) -> None:
        if checked:
            self._request_estimate()

    def _on_slider_value(self, _value: int) -> None:
        runner = self._runner
        if runner is None or not self.is_custom():
            return
        if self.slider.isSliderDown() or self._manual or self.choice() in self._cache:
            self._request_estimate()  # arrastrando: nada de cálculos por cada píxel
            return
        runner.cancel()  # teclado o clic en la barra: se espera a que el valor se asiente
        self._show_estimate(strings_es.CompressDialog.ESTIMATE_CALCULATING)
        self._debounce.start()
        self._refresh_button()

    def _on_slider_released(self) -> None:
        if self._runner is not None and self.is_custom():
            self._request_estimate()

    def _on_estimate_finished(self, choice: CompressChoice, estimate: object) -> None:
        if not isinstance(estimate, CompressionEstimate):
            if choice == self.choice():
                self._show_estimate(strings_es.CompressDialog.ESTIMATE_FAILED, error=True)
            self._refresh_button()
            return
        self._cache[choice] = estimate
        if choice == self.choice():
            self._show_estimate(estimate_text(estimate))
        self._refresh_button()

    def done(self, result: int) -> None:
        """Aceptar, cancelar o cerrar: detiene el cálculo y libera el hilo antes de cerrar."""
        self._debounce.stop()
        if self._runner is not None:
            self._runner.shutdown()
        super().done(result)
