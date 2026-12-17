"""Opciones de conversión a Markdown: rango, separadores de página y páginas escaneadas.

Mismo patrón que el diálogo de Word. Sin páginas escaneadas solo se pide el rango y si se separan
las páginas con una línea. Con páginas escaneadas se ofrecen dos caminos claros (reconocer su
texto con OCR u omitirlas, porque sin OCR no aportan texto al ``.md``) y, si se elige OCR, una
cuadrícula de miniaturas para destildar las páginas que se omiten. "Forzar OCR en todas las
páginas" vive en "Opciones avanzadas", colapsado por defecto.
"""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QRadioButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from application.messages_es import MessageCatalog
from application.ports.pdf_engine import PdfEnginePort
from domain.errors import FolioError
from domain.ocr_selection import OcrMode
from domain.page_range import format_page_selection, parse_page_ranges
from ui import strings_es
from ui.dialogs.markdown_choice import MarkdownChoice
from ui.validators import page_range_validator
from ui.widgets.page_picker_widget import PagePickerWidget, initial_selection
from ui.widgets.scanned_pages_picker import ScannedPagesPicker

SCANNED_LIST_MIN_HEIGHT = 110
SCREEN_MARGIN_PX = 80


class MarkdownOptionsDialog(QDialog):
    """``scanned_pages`` son los índices base 0 de las páginas escaneadas de todo el documento
    (vacío = ninguna: no se muestra el selector). ``engine`` y ``source`` sirven para las
    miniaturas; sin ellos el selector funciona igual, con marcadores grises.

    ``texts`` es el grupo de textos de ``strings_es`` (por defecto ``MarkdownDialog``): ``PDF a
    EPUB`` reutiliza este diálogo con los suyos. ``show_page_breaks=False`` quita la casilla de
    separar páginas con una línea, que solo tiene sentido en Markdown."""

    def __init__(
        self,
        total_pages: int,
        scanned_pages: Sequence[int] = (),
        *,
        engine: PdfEnginePort | None = None,
        source: Path | None = None,
        initial_pages: Sequence[int] = (),
        catalog: MessageCatalog | None = None,
        parent: QWidget | None = None,
        texts: Any = None,
        show_page_breaks: bool = True,
    ) -> None:
        super().__init__(parent)
        text = texts if texts is not None else strings_es.MarkdownDialog
        self._total = total_pages
        self._scanned = sorted(set(scanned_pages))
        self._catalog = catalog if catalog is not None else MessageCatalog()
        self.setWindowTitle(text.TITLE)
        self.setModal(True)
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        self.root_layout = layout

        layout.addWidget(QLabel(text.RANGE_LABEL))
        self.range_edit = QLineEdit()
        self.range_edit.setPlaceholderText(strings_es.Ribbon.RANGE_PLACEHOLDER)
        self.range_edit.setClearButtonEnabled(True)
        self.range_edit.setValidator(page_range_validator(self.range_edit))
        layout.addWidget(self.range_edit)
        hint = QLabel(strings_es.RangeDialog.TOTAL_HINT.format(total=total_pages))
        hint.setObjectName("hintText")
        layout.addWidget(hint)
        chosen = initial_selection(initial_pages, total_pages)
        if chosen:
            self.range_edit.setText(format_page_selection(chosen, total_pages))
        # Único elemento que crece al estirar el diálogo: el resto queda compacto y agrupado.
        self.page_picker = PagePickerWidget(total_pages, engine, source, chosen)
        self.page_picker.bind_line_edit(self.range_edit)
        layout.addWidget(self.page_picker, 1)
        self.error_label = QLabel()
        self.error_label.setObjectName("errorText")
        self.error_label.setWordWrap(True)
        layout.addWidget(self.error_label)

        self.page_breaks_check: QCheckBox | None = None
        if show_page_breaks:
            self.page_breaks_check = QCheckBox(text.PAGE_BREAKS.label)
            self.page_breaks_check.setToolTip(text.PAGE_BREAKS.tooltip)
            self.page_breaks_check.setChecked(False)
            layout.addWidget(self.page_breaks_check)

        self.ocr_radio: QRadioButton | None = None
        self.skip_radio: QRadioButton | None = None
        self.picker: ScannedPagesPicker | None = None
        if self._scanned:
            count = len(self._scanned)
            intro = QLabel(
                text.SCANNED_INTRO_ONE if count == 1 else text.SCANNED_INTRO.format(count=count)
            )
            intro.setWordWrap(True)
            layout.addWidget(intro)
            self.ocr_radio = QRadioButton(text.OPTION_OCR.label)
            self.ocr_radio.setToolTip(text.OPTION_OCR.tooltip)
            self.ocr_radio.setChecked(True)
            self.skip_radio = QRadioButton(text.OPTION_SKIP.label)
            self.skip_radio.setToolTip(text.OPTION_SKIP.tooltip)
            self._group = QButtonGroup(self)
            self._group.addButton(self.ocr_radio)
            self._group.addButton(self.skip_radio)
            layout.addWidget(self.ocr_radio)
            layout.addWidget(self.skip_radio)
            self.picker = ScannedPagesPicker(engine, source, self._scanned, texts=text)
            self.picker.list.setMinimumHeight(SCANNED_LIST_MIN_HEIGHT)
            layout.addWidget(self.picker)
            self._group.buttonToggled.connect(lambda *_: self._refresh_state())
            self.range_edit.textChanged.connect(lambda _text: self._on_range_changed())

        self.advanced_toggle = QToolButton()
        self.advanced_toggle.setText(text.ADVANCED)
        self.advanced_toggle.setCheckable(True)
        self.advanced_toggle.setChecked(False)
        self.advanced_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.advanced_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.advanced_toggle.setAutoRaise(True)
        layout.addWidget(self.advanced_toggle)
        self.advanced_box = QWidget()
        advanced_layout = QVBoxLayout(self.advanced_box)
        advanced_layout.setContentsMargins(18, 0, 0, 0)
        self.force_check = QCheckBox(text.FORCE_OCR.label)
        self.force_check.setToolTip(text.FORCE_OCR.tooltip)
        advanced_layout.addWidget(self.force_check)
        self.force_note = QLabel(text.FORCE_OCR_NOTE)
        self.force_note.setObjectName("hintText")
        self.force_note.setWordWrap(True)
        advanced_layout.addWidget(self.force_note)
        self.advanced_box.setVisible(False)
        layout.addWidget(self.advanced_box)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        cancel = self.buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if ok is not None:
            ok.setText(text.CONVERT)
        if cancel is not None:
            cancel.setText(strings_es.Dialogs.CANCEL)
        layout.addWidget(self.buttons)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.advanced_toggle.toggled.connect(self._toggle_advanced)
        self.force_check.toggled.connect(lambda _checked: self._refresh_state())
        self._on_range_changed()
        self._refresh_state()
        self._fit_to_screen()

    # -- resultado ----------------------------------------------------------------------------

    @property
    def force_ocr(self) -> bool:
        return self.force_check.isChecked()

    @property
    def include_page_breaks(self) -> bool:
        return self.page_breaks_check is not None and self.page_breaks_check.isChecked()

    @property
    def ocr_mode(self) -> OcrMode:
        return OcrMode.FORCE_OCR if self.force_ocr else OcrMode.AUTO

    def range_text(self) -> str:
        """Rango escrito; vacío significa todas las páginas."""
        return self.range_edit.text().strip()

    def scanned_in_range(self) -> list[int]:
        """Páginas escaneadas del rango actual (base 0)."""
        return self.picker.visible_pages() if self.picker is not None else []

    def skip_ocr_pages(self) -> frozenset[int]:
        """Páginas escaneadas del rango que se omiten (sin OCR y sin texto en el archivo)."""
        if self.force_ocr or self.picker is None or self.skip_radio is None:
            return frozenset()
        if self.skip_radio.isChecked():
            return frozenset(self.picker.visible_pages())
        return self.picker.keep_as_image()

    def choice(self) -> MarkdownChoice:
        return MarkdownChoice(
            self.ocr_mode,
            self.range_text() or None,
            self.skip_ocr_pages(),
            self.include_page_breaks,
        )

    # -- comportamiento ------------------------------------------------------------------------

    def accept(self) -> None:
        text = self.range_text()
        if text:
            try:
                parse_page_ranges(text, self._total)
            except FolioError as error:
                self.error_label.setText(self._catalog.message_for(error))
                return
        self.error_label.clear()
        self._stop_thumbnails()
        super().accept()

    def done(self, result: int) -> None:
        self._stop_thumbnails()
        super().done(result)

    def _stop_thumbnails(self) -> None:
        self.page_picker.shutdown()
        if self.picker is not None:
            self.picker.shutdown()

    def _toggle_advanced(self, expanded: bool) -> None:
        self.advanced_box.setVisible(expanded)
        self.advanced_toggle.setArrowType(
            Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
        )

    def _on_range_changed(self) -> None:
        """Muestra solo las escaneadas del rango. Mientras el texto no sea un rango válido
        se mantiene la lista anterior (por ejemplo, a medio escribir "1-")."""
        if self.picker is None:
            return
        text = self.range_text()
        if not text:
            self.picker.set_visible_pages(None)
            return
        try:
            indices = parse_page_ranges(text, self._total)
        except FolioError:
            return
        self.picker.set_visible_pages(indices)

    def _refresh_state(self) -> None:
        forced = self.force_ocr
        self.force_note.setVisible(forced)
        if self.ocr_radio is None or self.skip_radio is None or self.picker is None:
            return
        self.ocr_radio.setEnabled(not forced)
        self.skip_radio.setEnabled(not forced)
        self.picker.setEnabled(not forced)
        self.picker.setVisible(self.ocr_radio.isChecked())

    def _fit_to_screen(self) -> None:
        """Abre con el tamaño natural, sin pasar del alto disponible de la pantalla."""
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        limit = screen.availableGeometry().height() - SCREEN_MARGIN_PX
        hint = self.sizeHint()
        if hint.height() > limit:
            self.resize(hint.width(), max(self.minimumSizeHint().height(), limit))
