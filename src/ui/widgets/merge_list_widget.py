"""Lista de PDFs a unir: de 2 a 50 archivos, como tarjetas en una fila (izquierda = 1.º)."""
from __future__ import annotations

from pathlib import Path
from typing import Final

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QKeyEvent
from PySide6.QtWidgets import QAbstractItemView, QWidget

from domain.operations import MAX_MERGE_FILES, MIN_MERGE_FILES
from ui import strings_es
from ui.ribbon.icons import make_icon
from ui.widgets.reorderable_file_list import CardStyle, ReorderableFileList

PDF_SUFFIXES: Final = frozenset({".pdf"})
MERGE_CARD: Final = CardStyle(width=108, height=84, icon=QSize(36, 36), wrapping=False)
MERGE_LIST_HEIGHT: Final = MERGE_CARD.height + 26  # tarjeta + barra horizontal + margen


_DELETE_KEYS: Final = (Qt.Key.Key_Delete, Qt.Key.Key_Backspace)


class MergeListWidget(ReorderableFileList):
    """Cola de PDFs con selección múltiple.

    Gestos que conviven: clic simple, Ctrl + clic y Shift + clic seleccionan; arrastrar desde una
    tarjeta la reordena (el arrastre mueve la tarjeta pulsada, aunque haya varias seleccionadas);
    arrastrar desde el fondo vacío dibuja un recuadro de selección. Qt decide por el punto de
    partida: si el clic cae sobre un elemento inicia el arrastre de reordenamiento y si cae en el
    fondo inicia el recuadro, así que no se pisan.
    """

    def __init__(self, max_files: int = MAX_MERGE_FILES, parent: QWidget | None = None) -> None:
        super().__init__(PDF_SUFFIXES, MIN_MERGE_FILES, max_files, parent, cards=MERGE_CARD)
        self.setToolTip(strings_es.Ribbon.MERGE_LIST_HINT)
        self.setFixedHeight(MERGE_LIST_HEIGHT)
        self._pdf_icon = make_icon("pdf_document")
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Supr y Retroceso quitan de la cola los PDFs seleccionados (no borran archivos)."""
        if event.key() in _DELETE_KEYS:
            self.remove_selected()
            event.accept()
            return
        super().keyPressEvent(event)

    def icon_for(self, path: Path) -> QIcon | None:
        return self._pdf_icon
