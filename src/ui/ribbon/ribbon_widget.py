"""Contenedor del Ribbon: cuatro pestañas y el botón "Sugerencias" a la derecha."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QTabWidget, QWidget

from ui import strings_es
from ui.ribbon.tool_button import RibbonToolButton


class RibbonWidget(QTabWidget):
    """Las pestañas van en el orden exacto de ``strings_es.Ribbon.TABS``.

    "Sugerencias" es el widget de esquina derecha del ``QTabWidget``, así que se ve en las
    cuatro pestañas (req. 14.2).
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
        self.feedback_button = RibbonToolButton(strings_es.Ribbon.FEEDBACK, parent=self)
        self.feedback_button.setObjectName("feedbackButton")
        self.feedback_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.feedback_button.clicked.connect(self.feedback_requested)
        self.setCornerWidget(self.feedback_button, Qt.Corner.TopRightCorner)
        self.feedback_button.show()

    def tab_titles(self) -> list[str]:
        return [self.tabText(index) for index in range(self.count())]

    def set_tools_enabled(self, enabled: bool) -> None:
        """Habilita o bloquea el contenido de las pestañas; "Sugerencias" siempre queda activo."""
        for index in range(self.count()):
            page = self.widget(index)
            if page is not None:
                page.setEnabled(enabled)
