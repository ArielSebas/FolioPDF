"""Lista de PDFs a unir: de 2 a 50 archivos, como tarjetas en una fila (izquierda = 1.º)."""
from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Final

from PySide6.QtCore import QEvent, QSize, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QWidget

from domain.operations import MAX_MERGE_FILES, MIN_MERGE_FILES
from ui import strings_es
from ui.ribbon.icons import make_icon
from ui.styles.loader import is_theme_change
from ui.widgets.reorderable_file_list import CardStyle, ReorderableFileList

PDF_SUFFIXES: Final = frozenset({".pdf"})
MERGE_CARD: Final = CardStyle(width=108, height=84, icon=QSize(36, 36), wrapping=False)
MERGE_LIST_HEIGHT: Final = MERGE_CARD.height + 26  # tarjeta + barra horizontal + margen




class MergeListWidget(ReorderableFileList):
    """Cola de PDFs con selección múltiple.

    Gestos que conviven: clic simple, Ctrl + clic y Shift + clic seleccionan; arrastrar desde una
    tarjeta la reordena (el arrastre mueve la tarjeta pulsada, aunque haya varias seleccionadas);
    arrastrar desde el fondo vacío dibuja un recuadro de selección. Qt decide por el punto de
    partida: si el clic cae sobre un elemento inicia el arrastre de reordenamiento y si cae en el
    fondo inicia el recuadro, así que no se pisan.
    """

    encrypted_rejected = Signal(list)  # list[str]: nombres de los PDFs protegidos que no entraron

    def __init__(
        self,
        max_files: int = MAX_MERGE_FILES,
        parent: QWidget | None = None,
        is_encrypted: Callable[[Path], bool] | None = None,
    ) -> None:
        super().__init__(PDF_SUFFIXES, MIN_MERGE_FILES, max_files, parent, cards=MERGE_CARD)
        self._is_encrypted = is_encrypted
        self.setToolTip(strings_es.Ribbon.MERGE_LIST_HINT)
        self.setFixedHeight(MERGE_LIST_HEIGHT)
        self._pdf_icon = make_icon("pdf_document")

    def set_encryption_check(self, check: Callable[[Path], bool] | None) -> None:
        """``check(ruta)`` dice si un PDF está cifrado; los cifrados no entran a la lista."""
        self._is_encrypted = check

    def add_paths(self, paths: Iterable[Path]) -> int:
        """Agrega los PDFs permitidos y avisa (``encrypted_rejected``) de los protegidos.

        Vale para el arrastre y para el botón «Agregar». Si un archivo no se puede inspeccionar
        aquí, pasa: ``MergePdfs`` lo vuelve a validar al unir.
        """
        check = self._is_encrypted
        if check is None:
            return super().add_paths(paths)
        allowed: list[Path] = []
        rejected: list[str] = []
        for path in paths:
            if path.suffix.lower() in PDF_SUFFIXES and self._encrypted(check, path):
                if path.name not in rejected:
                    rejected.append(path.name)
                continue
            allowed.append(path)
        added = super().add_paths(allowed)
        if rejected:
            self.encrypted_rejected.emit(rejected)
        return added

    @staticmethod
    def _encrypted(check: Callable[[Path], bool], path: Path) -> bool:
        try:
            return bool(check(path))
        except Exception:
            return False

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if is_theme_change(event):
            self._pdf_icon = make_icon("pdf_document")  # sigue los colores del tema
            for row in range(self.count()):
                self.item(row).setIcon(self._pdf_icon)


    def icon_for(self, path: Path) -> QIcon | None:
        return self._pdf_icon
