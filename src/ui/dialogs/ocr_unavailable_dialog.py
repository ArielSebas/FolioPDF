"""OCR no disponible o fallido: "Continuar sin OCR" (si procede) y "Cancelar"."""
from __future__ import annotations

from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from application.messages_es import MessageCatalog
from domain.errors import ErrorCode
from domain.ocr_selection import OcrFallback, OperationKind, offered_ocr_fallbacks
from ui import strings_es


class OcrUnavailableDialog(QDialog):
    """Ofrece exactamente las opciones que permite ``offered_ocr_fallbacks``.

    "Crear PDF buscable" solo ofrece "Cancelar" (req. 19.7). Cerrar la ventana equivale a
    "Cancelar".
    """

    def __init__(
        self,
        operation: OperationKind,
        message: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        text = strings_es.OcrUnavailableDialog
        self.setWindowTitle(text.TITLE)
        self.setModal(True)
        self.choice = OcrFallback.CANCEL
        offered = offered_ocr_fallbacks(operation)
        body = message if message else MessageCatalog().message(ErrorCode.OCR_UNAVAILABLE)

        label = QLabel(body)
        label.setWordWrap(True)
        row = QHBoxLayout()
        self.continue_button: QPushButton | None = None
        if OcrFallback.CONTINUE_WITHOUT_OCR in offered:
            self.continue_button = QPushButton(text.CONTINUE_WITHOUT_OCR)
            self.continue_button.clicked.connect(self._continue_without_ocr)
            row.addWidget(self.continue_button)
        self.cancel_button = QPushButton(text.CANCEL)
        self.cancel_button.setDefault(True)
        self.cancel_button.clicked.connect(self.reject)
        row.addWidget(self.cancel_button)
        layout = QVBoxLayout(self)
        layout.addWidget(label)
        layout.addLayout(row)

    def button_labels(self) -> list[str]:
        """Etiquetas de los botones mostrados, de izquierda a derecha."""
        buttons = [self.continue_button, self.cancel_button]
        return [button.text() for button in buttons if button is not None]

    def _continue_without_ocr(self) -> None:
        self.choice = OcrFallback.CONTINUE_WITHOUT_OCR
        self.accept()
