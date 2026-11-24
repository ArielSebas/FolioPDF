"""Lista de PDFs a unir: de 2 a 50 archivos, como tarjetas en una fila (izquierda = 1.º)."""
from __future__ import annotations

from pathlib import Path
from typing import Final

from PySide6.QtCore import QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QWidget

from domain.operations import MAX_MERGE_FILES, MIN_MERGE_FILES
from ui import strings_es
from ui.ribbon.icons import make_icon
from ui.widgets.reorderable_file_list import CardStyle, ReorderableFileList

PDF_SUFFIXES: Final = frozenset({".pdf"})
MERGE_CARD: Final = CardStyle(width=108, height=84, icon=QSize(36, 36), wrapping=False)
MERGE_LIST_HEIGHT: Final = MERGE_CARD.height + 26  # tarjeta + barra horizontal + margen


class MergeListWidget(ReorderableFileList):
    def __init__(self, max_files: int = MAX_MERGE_FILES, parent: QWidget | None = None) -> None:
        super().__init__(PDF_SUFFIXES, MIN_MERGE_FILES, max_files, parent, cards=MERGE_CARD)
        self.setToolTip(strings_es.Ribbon.MERGE_LIST_HINT)
        self.setFixedHeight(MERGE_LIST_HEIGHT)
        self._pdf_icon = make_icon("pdf_document")

    def icon_for(self, path: Path) -> QIcon | None:
        return self._pdf_icon
