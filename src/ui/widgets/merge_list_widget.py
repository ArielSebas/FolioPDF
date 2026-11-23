"""Lista de PDFs a unir: de 2 a 50 archivos."""
from __future__ import annotations

from typing import Final

from PySide6.QtWidgets import QWidget

from domain.operations import MAX_MERGE_FILES, MIN_MERGE_FILES
from ui import strings_es
from ui.widgets.reorderable_file_list import ReorderableFileList

PDF_SUFFIXES: Final = frozenset({".pdf"})


class MergeListWidget(ReorderableFileList):
    def __init__(self, max_files: int = MAX_MERGE_FILES, parent: QWidget | None = None) -> None:
        super().__init__(PDF_SUFFIXES, MIN_MERGE_FILES, max_files, parent)
        self.setToolTip(strings_es.Ribbon.MERGE_LIST_HINT)
