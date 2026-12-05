"""Opciones de «Comprimir PDF»: datos del archivo y elección del nivel (Equilibrada por defecto).

Además de los tres niveles ofrece «Personalizada — forzar compresión», con un deslizador de
intensidad (un clic salta al punto elegido), un peso objetivo opcional («1 MB», «875 KB») que
busca la intensidad adecuada y una advertencia en rojo. Todo eso solo aparece al elegirla. El
diálogo tiene tamaño fijo (sin estirarse al maximizar): se recalcula solo cuando aparece o se
oculta la parte personalizada, así los controles quedan siempre juntos y sin recortes.

Con un ``estimator`` muestra, en una tarjeta destacada de altura fija, el peso real estimado
de la opción elegida, calculado en un hilo aparte y guardado en una caché en memoria. Hasta
``auto_estimate_max_bytes`` se calcula solo (al abrir, al cambiar de opción y al soltar o
asentarse el deslizador); con PDFs mayores solo a petición, con «Calcular peso». «Comprimir»
nunca espera a la estimación ni a la búsqueda.
"""
from __future__ import annotations

from typing import Final

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent, QShowEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QStackedWidget,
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
    TargetSearchResult,
    TargetSearchStatus,
    parse_target_size_bytes,
)
from domain.errors import FolioError
from domain.progress import ProgressUpdate
from ui import strings_es
from ui.compression_text import (
    estimate_parts,
    format_file_info,
    format_file_size,
    format_target_size,
)
from ui.dialogs.compress_choice import CompressChoice
from ui.strings_es import ToolText
from ui.widgets.jump_slider import JumpSlider
from ui.workers.estimate_runner import (
    CompressionEstimator,
    EstimateRunner,
    ProgressCompressionEstimator,
    ProgressTargetSearcher,
    TargetSearcher,
)

DIALOG_WIDTH: Final = 520
DEBOUNCE_MS: Final = 400
START_DELAY_MS: Final = 80
"""Pausa antes de lanzar un cálculo automático: deja que Qt pinte primero la geometría nueva
(p. ej. al mostrar «Personalizada») y evita que el hilo compita con el repintado."""
_CARD_PADDING: Final = 10
_PANEL_PADDING: Final = 12
_PROGRESS_HEIGHT: Final = 6  # barra delgada de la tarjeta de estimación
_PROGRESS_GAP: Final = 4
_PAGE_STATUS: Final = 0
_PAGE_RESULT: Final = 1


def level_texts() -> dict[CompressionLevel, ToolText]:
    text = strings_es.CompressDialog
    return {
        CompressionLevel.LOW: text.LEVEL_LOW,
        CompressionLevel.MEDIUM: text.LEVEL_MEDIUM,
        CompressionLevel.HIGH: text.LEVEL_HIGH,
    }


def level_descriptions() -> dict[CompressionLevel, str]:
    text = strings_es.CompressDialog
    return {
        CompressionLevel.LOW: text.DESC_LOW,
        CompressionLevel.MEDIUM: text.DESC_MEDIUM,
        CompressionLevel.HIGH: text.DESC_HIGH,
    }


class _TargetEdit(QLineEdit):
    """Campo del peso objetivo: Enter ajusta y no llega al botón «Comprimir» del diálogo."""

    submitted = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.submitted.emit()
            event.accept()
            return
        super().keyPressEvent(event)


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
        searcher: TargetSearcher | None = None,
        progress_estimator: ProgressCompressionEstimator | None = None,
        progress_searcher: ProgressTargetSearcher | None = None,
        auto_estimate_max_bytes: int = AUTO_ESTIMATE_MAX_BYTES,
        debounce_ms: int = DEBOUNCE_MS,
        start_delay_ms: int = START_DELAY_MS,
        source_is_protected: bool = False,
    ) -> None:
        super().__init__(parent)
        text = strings_es.CompressDialog
        self._cache: dict[CompressChoice, CompressionEstimate] = {}
        can_estimate = estimator is not None or progress_estimator is not None
        self._manual = can_estimate and size_bytes > auto_estimate_max_bytes
        self._runner = (
            EstimateRunner(
                estimator,
                self,
                searcher,
                progress_estimator=progress_estimator,
                progress_searcher=progress_searcher,
            )
            if can_estimate
            else None
        )
        self._searching = False
        self._search_target_text = ""
        self._calculating = False  # hay un cálculo o búsqueda en marcha: la barra de progreso se ve
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(debounce_ms)
        self._start_timer = QTimer(self)  # arranque diferido del cálculo automático
        self._start_timer.setSingleShot(True)
        self._start_timer.setInterval(start_delay_ms)
        self._start_choice: CompressChoice | None = None
        self.setWindowTitle(text.TITLE)
        self.setModal(True)
        layout = QVBoxLayout(self)
        layout.setSpacing(4)
        self.file_label = QLabel(format_file_info(file_name, page_count, size_bytes))
        self.file_label.setObjectName("confirmationPath")
        self.file_label.setWordWrap(True)
        layout.addWidget(self.file_label)
        # Aviso ámbar (no confundir con la banda roja de calidad): solo si el PDF abierto tiene
        # contraseña. Nace con padre y oculto; con ``False`` no ocupa espacio.
        self.protection_box = QFrame(self)
        self.protection_box.setObjectName("protectionBanner")
        protection = QVBoxLayout(self.protection_box)
        protection.setContentsMargins(10, 8, 10, 8)
        self.protection_label = QLabel(text.PROTECTED_SOURCE_NOTICE, self.protection_box)
        self.protection_label.setObjectName("protectionText")
        self.protection_label.setWordWrap(True)
        protection.addWidget(self.protection_label)
        self.protection_box.setVisible(source_is_protected)
        layout.addWidget(self.protection_box)
        layout.addSpacing(6)
        self._group = QButtonGroup(self)
        self.radios: dict[CompressionLevel, QRadioButton] = {}
        self.descriptions: dict[QRadioButton, QLabel] = {}  # descripción corta bajo cada opción
        short = level_descriptions()
        for level, tool in level_texts().items():
            radio = QRadioButton(tool.label)
            radio.setToolTip(tool.tooltip)
            radio.setChecked(level is DEFAULT_COMPRESSION_LEVEL)
            self._group.addButton(radio)
            self.radios[level] = radio
            layout.addWidget(radio)
            self.descriptions[radio] = self._description(short[level])
            layout.addWidget(self.descriptions[radio])
        self.custom_radio = QRadioButton(text.LEVEL_CUSTOM.label)
        self.custom_radio.setToolTip(text.LEVEL_CUSTOM.tooltip)
        self._group.addButton(self.custom_radio)
        layout.addWidget(self.custom_radio)
        self.descriptions[self.custom_radio] = self._description(text.DESC_CUSTOM)
        layout.addWidget(self.descriptions[self.custom_radio])
        self._build_custom_box(layout, can_search=self._runner is not None and self._runner.can_search)
        self._build_estimate_card(layout)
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
        self._start_timer.timeout.connect(self._start_deferred)
        self.estimate_button.clicked.connect(lambda: self._request_estimate(manual=True))
        self.target_edit.submitted.connect(self._adjust_to_target)
        self.target_button.clicked.connect(self._adjust_to_target)
        self.target_edit.textChanged.connect(self._on_target_edited)
        if self._runner is not None:
            self._runner.finished.connect(self._on_estimate_finished)
            self._runner.search_finished.connect(self._on_search_finished)
            self._runner.progress_changed.connect(self._on_progress)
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

    def _build_custom_box(self, layout: QVBoxLayout, *, can_search: bool) -> None:
        text = strings_es.CompressDialog
        # Caja exterior (sangría) con un panel sutil dentro: agrupa y da respiro a los controles.
        # Todo contenedor nace con padre: un QWidget sin padre al que se le hace show() o
        # setVisible(True) se abriría como ventana independiente (la ventana «python» fantasma).
        self.custom_box = QWidget(self)
        outer = QVBoxLayout(self.custom_box)
        outer.setContentsMargins(24, 2, 0, 4)
        self.custom_panel = QFrame(self.custom_box)
        self.custom_panel.setObjectName("customPanel")
        outer.addWidget(self.custom_panel)
        box = QVBoxLayout(self.custom_panel)
        box.setContentsMargins(_PANEL_PADDING, _PANEL_PADDING, _PANEL_PADDING, _PANEL_PADDING)
        box.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.soft_label = QLabel(text.CUSTOM_SOFT)
        self.soft_label.setObjectName("hintText")
        self.extreme_label = QLabel(text.CUSTOM_EXTREME)
        self.extreme_label.setObjectName("hintText")
        self.slider = JumpSlider(Qt.Orientation.Horizontal)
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
        # Peso objetivo: una sola fila compacta, con su mensaje de error en una línea reservada.
        self.target_box = QWidget(self.custom_panel)
        target_row = QHBoxLayout(self.target_box)
        target_row.setContentsMargins(0, 0, 0, 0)
        target_row.setSpacing(6)
        target_row.addWidget(QLabel(text.TARGET_LABEL))
        self.target_edit = _TargetEdit()
        self.target_edit.setPlaceholderText(text.TARGET_PLACEHOLDER)
        self.target_edit.setToolTip(text.TARGET_FIELD_TOOLTIP)
        self.target_edit.setClearButtonEnabled(True)
        self.target_edit.setMaxLength(24)
        self.target_edit.setProperty("state", "")
        self.target_button = QPushButton(text.TARGET_BUTTON.label)
        self.target_button.setToolTip(text.TARGET_BUTTON.tooltip)
        self.target_button.setAutoDefault(False)
        target_row.addWidget(self.target_edit, 1)
        target_row.addWidget(self.target_button)
        self.target_box.setVisible(can_search)
        # El error del campo va pegado debajo de él y solo ocupa sitio mientras se muestra.
        self.target_error_label = QLabel()
        self.target_error_label.setObjectName("fieldError")
        self.target_error_label.setWordWrap(True)
        self.target_error_label.setVisible(False)
        target_group = QVBoxLayout()
        target_group.setSpacing(3)
        target_group.addWidget(self.target_box)
        target_group.addWidget(self.target_error_label)
        box.addLayout(target_group)
        # Aviso de calidad: banda suave propia, distinta del error de un campo.
        self.warning_box = QFrame(self.custom_panel)
        self.warning_box.setObjectName("warningBanner")
        banner = QVBoxLayout(self.warning_box)
        banner.setContentsMargins(10, 8, 10, 8)
        self.warning_label = QLabel(text.CUSTOM_WARNING)
        self.warning_label.setObjectName("warningText")
        self.warning_label.setWordWrap(True)
        banner.addWidget(self.warning_label)
        box.addWidget(self.warning_box)
        self.custom_box.setVisible(False)
        layout.addWidget(self.custom_box)

    def _build_estimate_card(self, layout: QVBoxLayout) -> None:
        """Tarjeta destacada de altura fija con dos páginas: mensaje de estado (calculando,
        error, aviso…) o resultado (etiqueta pequeña, tamaño grande y ahorro al lado)."""
        text = strings_es.CompressDialog
        self.estimate_box = QFrame(self)
        self.estimate_box.setObjectName("estimateCard")
        row = QHBoxLayout(self.estimate_box)
        row.setContentsMargins(14, _CARD_PADDING, 14, _CARD_PADDING)
        self.estimate_stack = QStackedWidget(self.estimate_box)
        self.status_label = QLabel()
        self.status_label.setObjectName("estimateStatus")
        self.status_label.setWordWrap(True)
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        # Página de estado: texto y, debajo, una barra fina que se ve solo mientras se calcula
        # (reserva su alto aunque esté oculta, para que la tarjeta nunca salte).
        status_page = QWidget(self.estimate_stack)
        status_layout = QVBoxLayout(status_page)
        status_layout.setContentsMargins(0, 0, 0, 0)
        status_layout.setSpacing(_PROGRESS_GAP)
        self.estimate_progress = QProgressBar(status_page)
        self.estimate_progress.setObjectName("estimateProgress")
        self.estimate_progress.setTextVisible(False)
        self.estimate_progress.setFixedHeight(_PROGRESS_HEIGHT)
        self.estimate_progress.setRange(0, 0)
        retain = self.estimate_progress.sizePolicy()
        retain.setRetainSizeWhenHidden(True)
        self.estimate_progress.setSizePolicy(retain)
        self.estimate_progress.setVisible(False)
        status_layout.addWidget(self.status_label, 1)
        status_layout.addWidget(self.estimate_progress)
        self.estimate_stack.addWidget(status_page)
        result = QWidget(self.estimate_stack)
        result_layout = QVBoxLayout(result)
        result_layout.setContentsMargins(0, 0, 0, 0)
        result_layout.setSpacing(0)
        self.caption_label = QLabel(text.ESTIMATE_CAPTION)
        self.caption_label.setObjectName("estimateCaption")
        figures = QHBoxLayout()
        figures.setSpacing(10)
        self.size_label = QLabel()
        self.size_label.setObjectName("estimateSize")
        self.detail_label = QLabel()
        self.detail_label.setObjectName("estimateDetail")
        figures.addWidget(self.size_label)
        figures.addWidget(self.detail_label, 1, Qt.AlignmentFlag.AlignBottom)
        result_layout.addWidget(self.caption_label)
        result_layout.addLayout(figures)
        self.estimate_stack.addWidget(result)
        self.estimate_button = QPushButton(text.ESTIMATE_BUTTON.label)
        self.estimate_button.setToolTip(text.ESTIMATE_BUTTON.tooltip)
        self.estimate_button.setAutoDefault(False)
        self.estimate_button.setVisible(False)
        row.addWidget(self.estimate_stack, 1)
        row.addWidget(self.estimate_button)
        self.estimate_box.setVisible(self._runner is not None)
        layout.addWidget(self.estimate_box)

    def _reserve_estimate_height(self) -> None:
        """Alto fijo para la página más alta (resultado o dos líneas de estado)."""
        status = 2 * self.status_label.fontMetrics().lineSpacing() + 4 + _PROGRESS_GAP + _PROGRESS_HEIGHT
        result = self.caption_label.sizeHint().height() + self.size_label.sizeHint().height()
        content = max(status, result, self.estimate_button.sizeHint().height())
        self.estimate_stack.setFixedHeight(content)
        self.estimate_box.setFixedHeight(content + 2 * _CARD_PADDING + 2)

    # -- tamaño fijo ---------------------------------------------------------------------

    def _fit(self) -> None:
        """Ancho fijo y alto justo para el contenido visible: no se estira ni se recorta."""
        layout = self.layout()
        if layout is None:
            return
        for inner in (self.custom_panel, self.custom_box):  # de dentro hacia fuera
            inner_layout = inner.layout()
            if inner_layout is not None:
                inner_layout.invalidate()
                inner_layout.activate()
        layout.invalidate()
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
        if self.isVisible():
            self.repaint()  # pinta la geometría nueva antes de que arranque ningún cálculo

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

    # -- tarjeta de peso estimado -------------------------------------------------------------

    def cached_estimate(self, choice: CompressChoice | None = None) -> CompressionEstimate | None:
        return self._cache.get(choice if choice is not None else self.choice())

    def estimate_summary(self) -> str:
        """Texto que muestra la tarjeta ahora (estado, o «tamaño · detalle»)."""
        if self.estimate_stack.currentIndex() == _PAGE_STATUS:
            return self.status_label.text()
        return f"{self.size_label.text()} · {self.detail_label.text()}"

    def _repolish(self, label: QLabel | QLineEdit, state: str) -> None:
        label.setProperty("state", state)
        style = label.style()
        style.unpolish(label)
        style.polish(label)

    def _show_status(self, text: str, *, state: str = "", busy: bool = False) -> None:
        """Mensaje de estado. Con ``busy`` muestra además la barra de progreso (indeterminada
        hasta el primer avance real); en cualquier otro caso la oculta."""
        self.status_label.setText(text)
        self._repolish(self.status_label, state)
        self._set_busy(busy)
        self.estimate_stack.setCurrentIndex(_PAGE_STATUS)

    def _set_busy(self, busy: bool) -> None:
        self._calculating = busy
        if busy:
            self.estimate_progress.setRange(0, 0)  # movimiento desde el primer instante
        self.estimate_progress.setVisible(busy)

    def _on_progress(self, update: object) -> None:
        """Avance real del cálculo vigente: pasa la barra a modo determinado y lo anuncia."""
        if not isinstance(update, ProgressUpdate) or not self._calculating:
            return
        text = strings_es.CompressDialog
        if self._searching:
            message = text.TARGET_PROGRESS.format(
                target=self._search_target_text,
                step=update.step_done or 1,
                total=update.step_total or 1,
                percent=update.percent,
            )
        else:
            message = text.ESTIMATE_PROGRESS.format(percent=update.percent)
        self.estimate_progress.setRange(0, 100)
        self.estimate_progress.setValue(update.percent)
        self.status_label.setText(message)

    def _show_result(
        self, estimate: CompressionEstimate, detail: str | None = None, *, warn: bool = False
    ) -> None:
        """Tarjeta de resultado. ``warn`` pinta el detalle en tono de aviso (objetivo
        inalcanzable) sin perder el tamaño destacado."""
        size, default_detail, good = estimate_parts(estimate)
        self.size_label.setText(size)
        self.detail_label.setText(detail if detail is not None else default_detail)
        self._repolish(self.detail_label, "warn" if warn else ("good" if good else ""))
        self._set_busy(False)
        self.estimate_stack.setCurrentIndex(_PAGE_RESULT)

    def _refresh_button(self) -> None:
        busy = self._runner is not None and self._runner.busy
        self.estimate_button.setVisible(
            self._manual and not self._searching and self.choice() not in self._cache
        )
        self.estimate_button.setEnabled(not busy)
        self.target_button.setEnabled(not self._searching)

    def _request_estimate(self, manual: bool = False) -> None:
        """Muestra la estimación de la opción actual: de la caché al instante o lanzando un
        cálculo. En PDFs grandes solo se calcula a petición (``manual``)."""
        runner = self._runner
        if runner is None:
            return
        self._debounce.stop()
        self._cancel_deferred_start()
        self._searching = False
        text = strings_es.CompressDialog
        choice = self.choice()
        cached = self._cache.get(choice)
        if cached is not None:
            runner.cancel()
            self._show_result(cached)
        elif self._manual and not manual:
            runner.cancel()
            self._show_status(text.ESTIMATE_MANUAL_HINT)
        elif self.is_custom() and self.slider.isSliderDown():
            runner.cancel()
            self._show_status(text.ESTIMATE_RELEASE)
        else:
            # El hilo no arranca en este mismo turno: primero se pinta lo que cambió.
            runner.cancel()
            self._show_status(text.ESTIMATE_CALCULATING, busy=True)
            self._start_choice = choice
            self._start_timer.start()
        self._refresh_button()

    def _cancel_deferred_start(self) -> None:
        self._start_timer.stop()
        self._start_choice = None

    def _start_deferred(self) -> None:
        """Lanza el cálculo pendiente si la selección sigue siendo la misma."""
        choice, self._start_choice = self._start_choice, None
        if choice is None or self._runner is None or choice != self.choice():
            return
        self._runner.start(choice)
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
        runner.cancel()  # teclado o rueda: se espera a que el valor se asiente
        self._cancel_deferred_start()
        self._searching = False
        self._show_status(strings_es.CompressDialog.ESTIMATE_CALCULATING, busy=True)
        self._debounce.start()
        self._refresh_button()

    def _on_slider_released(self) -> None:
        if self._runner is not None and self.is_custom():
            self._request_estimate()  # al soltar el ratón: de inmediato, sin retardo

    def _on_estimate_finished(self, choice: CompressChoice, estimate: object) -> None:
        if not isinstance(estimate, CompressionEstimate):
            if choice == self.choice():
                self._show_status(strings_es.CompressDialog.ESTIMATE_FAILED, state="error")
            self._refresh_button()
            return
        self._cache[choice] = estimate
        if choice == self.choice():
            self._show_result(estimate)
        self._refresh_button()

    # -- peso objetivo -----------------------------------------------------------------------

    def _adjust_to_target(self) -> None:
        runner = self._runner
        if runner is None or not runner.can_search or not self.is_custom():
            return
        text = strings_es.CompressDialog
        try:
            target = parse_target_size_bytes(self.target_edit.text())
        except FolioError:
            self._set_target_error(text.TARGET_INVALID)
            return
        self._set_target_error("")
        self._debounce.stop()
        self._cancel_deferred_start()
        known = {
            c.custom_strength: e for c, e in self._cache.items() if c.custom_strength is not None
        }
        self._searching = True
        self._search_target_text = format_target_size(target)
        self._show_status(text.TARGET_SEARCHING.format(target=self._search_target_text), busy=True)
        runner.start_search(target, known)
        self._refresh_button()

    def _set_target_error(self, message: str) -> None:
        """Muestra u oculta el error del campo (con borde rojo) y recalcula el alto fijo."""
        was_shown = self.target_error_label.isVisibleTo(self)
        self.target_error_label.setText(message)
        self.target_error_label.setVisible(bool(message))
        self._repolish(self.target_edit, "error" if message else "")
        if was_shown or message:
            self._fit()

    def _on_target_edited(self, _text: str) -> None:
        if self.target_error_label.isVisibleTo(self):
            self._set_target_error("")  # al editar, el aviso y el borde rojo desaparecen

    def _on_search_finished(self, target: int, result: object) -> None:
        text = strings_es.CompressDialog
        self._searching = False
        if not isinstance(result, TargetSearchResult):
            self._show_status(text.ESTIMATE_FAILED, state="error")
            self._refresh_button()
            return
        for strength, estimate in result.probes.items():
            self._cache[CompressChoice(CompressionLevel.HIGH, strength)] = estimate
        wanted = format_target_size(target)
        if result.status is TargetSearchStatus.ALREADY_FITS:
            size = format_file_size(result.estimate.estimated_bytes)
            self._show_status(text.TARGET_ALREADY.format(size=size, target=wanted))
        elif result.status is TargetSearchStatus.UNREACHABLE:
            self._move_slider(MAX_CUSTOM_STRENGTH)
            self._show_result(
                result.estimate, text.DETAIL_UNREACHABLE.format(target=wanted), warn=True
            )
        elif result.strength is not None:
            self._move_slider(result.strength)
            self._show_result(result.estimate, text.DETAIL_ADJUSTED.format(target=wanted))
        self._refresh_button()

    def _move_slider(self, value: int) -> None:
        """Mueve la perilla sin disparar un cálculo nuevo (la tarjeta ya tiene la respuesta)."""
        self.slider.blockSignals(True)
        self.slider.setValue(value)
        self.slider.blockSignals(False)
        self._on_strength_changed(value)

    def done(self, result: int) -> None:
        """Aceptar, cancelar o cerrar: detiene el cálculo y libera el hilo antes de cerrar."""
        self._debounce.stop()
        self._cancel_deferred_start()
        if self._runner is not None:
            self._runner.detach_and_cancel()  # sin bloquear: si el hilo tarda, termina solo
        super().done(result)
