"""Opciones de «Detectar texto (escaneados)»: explicación breve y páginas opcionales (selector visual)."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from application.messages_es import MessageCatalog
from application.ports.pdf_engine import PdfEnginePort
from domain.errors import FolioError
from domain.page_range import format_page_selection, parse_page_ranges
from ui import strings_es
from ui.dialogs.searchable_choice import SearchableChoice
from ui.validators import page_range_validator
from ui.widgets.page_picker_widget import PagePickerWidget, initial_selection


class SearchableOptionsDialog(QDialog):
    """Solo el selector de páginas crece al estirar el diálogo; el resto queda compacto."""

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
    ) -> None:
        super().__init__(parent)
        text = strings_es.SearchableDialog
        self._total = total_pages
        self.scanned_pages = sorted({p for p in scanned_pages if 0 <= p < total_pages})
        self._catalog = catalog if catalog is not None else MessageCatalog()
        self.setWindowTitle(text.TITLE)
        self.setModal(True)
        self.setMinimumWidth(480)

        self.explanation_label = QLabel(text.EXPLANATION)
        self.explanation_label.setWordWrap(True)
        self.range_edit = QLineEdit()
        self.range_edit.setPlaceholderText(strings_es.Ribbon.RANGE_PLACEHOLDER)
        self.range_edit.setClearButtonEnabled(True)
        self.range_edit.setValidator(page_range_validator(self.range_edit))
        total_hint = QLabel(strings_es.RangeDialog.TOTAL_HINT.format(total=total_pages))
        total_hint.setObjectName("hintText")
        self.note_label = QLabel(text.RANGE_NOTE)
        self.note_label.setObjectName("hintText")
        self.note_label.setWordWrap(True)
        self.error_label = QLabel()
        self.error_label.setObjectName("errorText")
        self.error_label.setWordWrap(True)

        chosen = initial_selection(initial_pages, total_pages)
        if chosen:
            self.range_edit.setText(format_page_selection(chosen, total_pages))
        self.page_picker = PagePickerWidget(total_pages, engine, source, chosen)
        self.page_picker.bind_line_edit(self.range_edit)
        # Qué páginas son escaneadas (el análisis ya se hizo antes de abrir este diálogo).
        self.scanned_summary_label = QLabel()
        self.scanned_summary_label.setWordWrap(True)
        self.select_scanned_button = QPushButton(text.SELECT_SCANNED.label)
        self.select_scanned_button.setToolTip(text.SELECT_SCANNED.tooltip)
        self.select_scanned_button.clicked.connect(self.select_scanned)
        if self.scanned_pages:
            pages = format_page_selection(self.scanned_pages, total_pages)
            count = len(self.scanned_pages)
            self.scanned_summary_label.setText(
                text.SCANNED_SUMMARY_ONE.format(pages=pages)
                if count == 1
                else text.SCANNED_SUMMARY.format(count=count, pages=pages)
            )
        self.scanned_summary_label.setVisible(bool(self.scanned_pages))
        self.select_scanned_button.setVisible(bool(self.scanned_pages))

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        cancel = self.buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if ok is not None:
            ok.setText(text.CREATE)
        if cancel is not None:
            cancel.setText(strings_es.Dialogs.CANCEL)

        layout = QVBoxLayout(self)
        layout.addWidget(self.explanation_label)
        layout.addWidget(QLabel(text.RANGE_LABEL))
        layout.addWidget(self.range_edit)
        layout.addWidget(total_hint)
        layout.addWidget(self.note_label)
        layout.addWidget(self.scanned_summary_label)
        layout.addWidget(self.select_scanned_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.page_picker, 1)  # lo único que absorbe el espacio sobrante
        layout.addWidget(self.error_label)
        layout.addWidget(self.buttons)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

    def select_scanned(self) -> None:
        """Marca en el selector (y en el campo de rango) las páginas escaneadas detectadas."""
        if not self.scanned_pages:
            return
        self.page_picker.set_selected_pages(self.scanned_pages)
        self.range_edit.setText(self.page_picker.range_text())

    def range_text(self) -> str:
        """Rango escrito; vacío significa todas las páginas."""
        return self.range_edit.text().strip()

    def choice(self) -> SearchableChoice:
        return SearchableChoice(self.range_text() or None)

    def accept(self) -> None:
        text = self.range_text()
        if text:
            try:
                parse_page_ranges(text, self._total)
            except FolioError as error:
                self.error_label.setText(self._catalog.message_for(error))
                return
        self.error_label.clear()
        self.page_picker.shutdown()
        super().accept()

    def done(self, result: int) -> None:
        self.page_picker.shutdown()
        super().done(result)
