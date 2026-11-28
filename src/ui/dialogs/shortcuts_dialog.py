"""Diálogo «Atajos de teclado»: los atajos y gestos agrupados por tema."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ui import strings_es
from ui.app_icon import load_app_icon

_KEYS_COLUMN_WIDTH = 230
_DIALOG_WIDTH = 560
_SCREEN_MARGIN_PX = 120  # espacio que se deja libre en pantalla (barra de tareas, título)


class ShortcutsDialog(QDialog):
    """Solo muestra datos fijos de ``strings_es.Shortcuts``.

    Tiene tamaño fijo, ajustado a su contenido. Si la pantalla es más baja que el contenido, la
    lista de atajos se desplaza dentro del diálogo en lugar de recortarse.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        text = strings_es.Shortcuts
        self.setWindowTitle(text.TITLE)
        self.setWindowIcon(load_app_icon())
        self.setModal(True)
        self.group_labels: list[QLabel] = []
        self.key_labels: list[QLabel] = []
        self.action_labels: list[QLabel] = []
        self.rows: list[QFrame] = []

        content = QWidget()
        content.setObjectName("shortcutsContent")
        body = QVBoxLayout(content)
        body.setContentsMargins(0, 0, 6, 0)
        body.setSpacing(0)
        for group_title, entries in text.GROUPS:
            heading = QLabel(group_title)
            heading.setObjectName("shortcutGroup")
            self.group_labels.append(heading)
            body.addWidget(heading)
            for keys, action in entries:
                body.addWidget(self._make_row(keys, action))

        title = QLabel(text.TITLE)
        title.setObjectName("confirmationTitle")
        self.close_button = QPushButton(strings_es.Dialogs.CLOSE)
        self.close_button.setObjectName("primaryButton")
        self.close_button.setDefault(True)
        self.close_button.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.close_button)

        self.scroll_area = QScrollArea()
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setWidget(content)
        content.setFixedWidth(_DIALOG_WIDTH)
        body_height = content.sizeHint().height()
        screen = QGuiApplication.primaryScreen()
        available = screen.availableGeometry().height() if screen is not None else 10_000
        self.scroll_area.setFixedHeight(min(body_height, max(240, available - _SCREEN_MARGIN_PX - 110)))
        self.scroll_area.setFixedWidth(_DIALOG_WIDTH + 8)

        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        layout.addWidget(title)
        layout.addWidget(self.scroll_area)
        layout.addSpacing(6)
        layout.addLayout(buttons)
        # Tamaño fijo = el que pide el contenido: no se puede estirar dejando huecos vacíos.
        layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)

    def _make_row(self, keys: str, action: str) -> QFrame:
        """Fila «tecla → descripción»: la tecla como insignia, en una columna alineada."""
        row = QFrame()
        row.setObjectName("shortcutRow")
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(2, 5, 2, 5)
        row_layout.setSpacing(12)
        keys_label = QLabel(keys)
        keys_label.setObjectName("shortcutKey")
        keys_label.setTextFormat(Qt.TextFormat.PlainText)
        keys_cell = QWidget()
        keys_cell.setFixedWidth(_KEYS_COLUMN_WIDTH)
        cell_layout = QHBoxLayout(keys_cell)
        cell_layout.setContentsMargins(0, 0, 0, 0)
        cell_layout.addWidget(keys_label)
        cell_layout.addStretch(1)
        action_label = QLabel(action)
        action_label.setObjectName("shortcutAction")
        row_layout.addWidget(keys_cell)
        row_layout.addWidget(action_label, 1)
        self.rows.append(row)
        self.key_labels.append(keys_label)
        self.action_labels.append(action_label)
        return row
