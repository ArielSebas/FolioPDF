"""Contenedor del Ribbon: cinco pestañas y, a la derecha, "Cambiar PDF", "Sugerencias" y "?" (Acerca de)."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QTabWidget, QWidget

from ui import strings_es
from ui.ribbon.tool_button import RibbonToolButton

_CHANGE_PDF_ICON_PX = 18
_SHORTCUTS_ICON_PX = 18
_APPEARANCE_ICON_PX = 18
_ABOUT_BUTTON_PX = 28  # botón compacto "?" (ancho fijo mínimo para no ensanchar la ventana)


class RibbonWidget(QTabWidget):
    """Las pestañas van en el orden exacto de ``strings_es.Ribbon.TABS``.

    La esquina derecha del ``QTabWidget`` se ve en las cinco pestañas (req. 14.2) y reúne
    "Cambiar PDF" (solo con un documento abierto) y "Sugerencias". Va dentro de un contenedor
    transparente con márgenes para que se integre sobre la barra clara.
    """

    feedback_requested = Signal()
    open_requested = Signal()
    about_requested = Signal()
    shortcuts_requested = Signal()
    appearance_requested = Signal()

    def __init__(
        self,
        home: QWidget,
        merge: QWidget,
        organize: QWidget,
        convert: QWidget,
        tools: QWidget,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ribbonTabs")
        self.setDocumentMode(True)
        self.setUsesScrollButtons(False)
        for page, title in zip(
            (home, merge, organize, convert, tools), strings_es.Ribbon.TABS, strict=True
        ):
            self.addTab(page, title)
        self.corner = QWidget()
        self.corner.setObjectName("ribbonCorner")
        corner_layout = QHBoxLayout(self.corner)
        corner_layout.setContentsMargins(8, 3, 10, 3)
        self.change_pdf_button = RibbonToolButton(strings_es.Ribbon.CHANGE_PDF, "open")
        self.change_pdf_button.setObjectName("changePdfButton")
        self.change_pdf_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.change_pdf_button.setIconSize(QSize(_CHANGE_PDF_ICON_PX, _CHANGE_PDF_ICON_PX))
        self.change_pdf_button.setMinimumWidth(0)
        self.change_pdf_button.setVisible(False)  # sin documento, la bienvenida ya ofrece "Abrir PDF"
        self.change_pdf_button.clicked.connect(self.open_requested)
        corner_layout.addWidget(self.change_pdf_button)
        self.feedback_button = RibbonToolButton(strings_es.Ribbon.FEEDBACK)
        self.feedback_button.setObjectName("feedbackButton")
        self.feedback_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.feedback_button.setMinimumWidth(0)
        self.feedback_button.clicked.connect(self.feedback_requested)
        corner_layout.addWidget(self.feedback_button)
        self.about_button = RibbonToolButton(strings_es.Ribbon.ABOUT)
        self.about_button.setObjectName("aboutButton")
        self.about_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.about_button.setAccessibleName(strings_es.About.TITLE)
        self.about_button.setFixedSize(_ABOUT_BUTTON_PX, _ABOUT_BUTTON_PX)
        self.about_button.clicked.connect(self.about_requested)
        self.shortcuts_button = RibbonToolButton(strings_es.Shortcuts.BUTTON, "keyboard")
        self.shortcuts_button.setObjectName("aboutButton")  # mismo estilo compacto que «?»
        self.shortcuts_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.shortcuts_button.setIconSize(QSize(_SHORTCUTS_ICON_PX, _SHORTCUTS_ICON_PX))
        self.shortcuts_button.setAccessibleName(strings_es.Shortcuts.TITLE)
        self.shortcuts_button.setFixedSize(_ABOUT_BUTTON_PX, _ABOUT_BUTTON_PX)
        self.shortcuts_button.clicked.connect(self.shortcuts_requested)
        corner_layout.addWidget(self.shortcuts_button)
        self.appearance_button = RibbonToolButton(strings_es.Ribbon.APPEARANCE, "appearance")
        self.appearance_button.setObjectName("aboutButton")  # mismo estilo compacto que «?»
        self.appearance_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.appearance_button.setIconSize(QSize(_APPEARANCE_ICON_PX, _APPEARANCE_ICON_PX))
        self.appearance_button.setAccessibleName(strings_es.Appearance.TITLE)
        self.appearance_button.setFixedSize(_ABOUT_BUTTON_PX, _ABOUT_BUTTON_PX)
        self.appearance_button.clicked.connect(self.appearance_requested)
        corner_layout.addWidget(self.appearance_button)
        corner_layout.addWidget(self.about_button)

        self.setCornerWidget(self.corner, Qt.Corner.TopRightCorner)
        self.corner.show()

    def tab_titles(self) -> list[str]:
        return [self.tabText(index) for index in range(self.count())]

    def set_document_open(self, document_open: bool) -> None:
        """"Cambiar PDF" solo se ve cuando hay un documento abierto."""
        self.change_pdf_button.setVisible(document_open)

    def set_tools_enabled(self, enabled: bool) -> None:
        """Habilita o bloquea el contenido de las pestañas y "Cambiar PDF" (con el motivo como
        ayuda); "Sugerencias", "Atajos", "Apariencia" y "?" (Acerca de) siempre quedan activos."""
        for index in range(self.count()):
            page = self.widget(index)
            if page is not None:
                page.setEnabled(enabled)
        self.change_pdf_button.set_blocked(
            None if enabled else strings_es.Ribbon.OPERATION_RUNNING_TOOLTIP
        )
