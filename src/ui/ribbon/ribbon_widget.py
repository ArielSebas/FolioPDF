"""Contenedor del Ribbon: cuatro pestañas y el botón "Sugerencias" a la derecha."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QTabWidget, QWidget

from ui import strings_es
from ui.ribbon.tool_button import RibbonToolButton


class RibbonWidget(QTabWidget):
    """Las pestañas van en el orden exacto de ``strings_es.Ribbon.TABS``.

    "Sugerencias" es el widget de esquina derecha del ``QTabWidget``, así que se ve en las
    cuatro pestañas (req. 14.2). Va dentro de un contenedor transparente con márgenes para
    que se integre sobre la barra clara.
    """

    feedback_requested = Signal()

    def __init__(
        self,
        home: QWidget,
        merge: QWidget,
        organize: QWidget,
        convert: QWidget,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ribbonTabs")
        self.setDocumentMode(True)
        self.setUsesScrollButtons(False)
        for page, title in zip(
            (home, merge, organize, convert), strings_es.Ribbon.TABS, strict=True
        ):
            self.addTab(page, title)
        self.corner = QWidget()
        self.corner.setObjectName("ribbonCorner")
        corner_layout = QHBoxLayout(self.corner)
        corner_layout.setContentsMargins(8, 3, 10, 3)
        self.feedback_button = RibbonToolButton(strings_es.Ribbon.FEEDBACK)
        self.feedback_button.setObjectName("feedbackButton")
        self.feedback_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.feedback_button.setMinimumWidth(0)
        self.feedback_button.clicked.connect(self.feedback_requested)
        corner_layout.addWidget(self.feedback_button)
        self.setCornerWidget(self.corner, Qt.Corner.TopRightCorner)
        self.corner.show()

    def tab_titles(self) -> list[str]:
        return [self.tabText(index) for index in range(self.count())]

    def set_tools_enabled(self, enabled: bool) -> None:
        """Habilita o bloquea el contenido de las pestañas; "Sugerencias" siempre queda activo."""
        for index in range(self.count()):
            page = self.widget(index)
            if page is not None:
                page.setEnabled(enabled)
