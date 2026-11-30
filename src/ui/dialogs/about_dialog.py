# Copyright (C) 2026 Ariel Sebastian Cuenca Paillacho
# Este archivo forma parte de FolioPDF y se distribuye bajo GNU AGPL-3.0 (ver LICENSE).
"""Diálogo «Acerca de FolioPDF»: versión, autoría, licencia, enlace y terceros."""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from domain.project_links import (
    APP_NAME,
    AUTHOR_HANDLE,
    AUTHOR_NAME,
    COPYRIGHT_LINE,
    RELEASES_URL,
    REPOSITORY_URL,
    is_allowed_github_url,
)
from ui import strings_es
from ui.app_icon import load_app_icon, load_logo_pixmap
from ui.dialogs.shortcuts_dialog import ShortcutsDialog

_LOGO_PX = 72

UrlOpener = Callable[[str], bool]
"""Abre una URL con el programa predeterminado; devuelve ``False`` si no pudo."""


class AboutDialog(QDialog):
    """Solo muestra datos fijos. Los únicos enlaces son el del repositorio y el de «Releases»;
    se validan (https y host ``github.com``) antes de abrirlos con el abridor del sistema, igual
    que «Sugerencias». «Buscar actualizaciones» no hace ninguna conexión: solo abre esa página."""

    def __init__(
        self, app_version: str, open_url: UrlOpener, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        text = strings_es.About
        self._open_url = open_url
        self.setWindowTitle(text.TITLE)
        self.setWindowIcon(load_app_icon())
        self.setModal(True)
        self.setMinimumWidth(460)

        title = QLabel(APP_NAME)
        title.setObjectName("confirmationTitle")
        version = QLabel(text.VERSION.format(version=app_version))
        tagline = QLabel(text.TAGLINE)
        tagline.setWordWrap(True)
        self.logo_label = QLabel()
        self.logo_label.setFixedSize(_LOGO_PX, _LOGO_PX)
        self.logo_label.setPixmap(load_logo_pixmap(_LOGO_PX, self.devicePixelRatioF()))
        self.logo_label.setAccessibleName(APP_NAME)
        heading = QVBoxLayout()
        for widget in (title, version, tagline):
            heading.addWidget(widget)
        header = QHBoxLayout()
        header.addWidget(self.logo_label, 0, Qt.AlignmentFlag.AlignTop)
        header.addSpacing(10)
        header.addLayout(heading, 1)
        self.author_label = QLabel(f"{text.AUTHOR_LABEL}: {AUTHOR_NAME} ({AUTHOR_HANDLE})")
        self.author_label.setWordWrap(True)
        self.copyright_label = QLabel(COPYRIGHT_LINE)
        self.license_label = QLabel(f"{text.LICENSE_LABEL}: {text.LICENSE_TEXT}")
        self.repository_label = QLabel(
            f'{text.REPOSITORY_LABEL}: <a href="{REPOSITORY_URL}">{REPOSITORY_URL}</a>'
        )
        self.repository_label.setTextFormat(Qt.TextFormat.RichText)
        self.repository_label.setOpenExternalLinks(False)
        self.repository_label.linkActivated.connect(self._on_link)
        self.status_label = QLabel()
        self.status_label.setObjectName("errorText")
        self.status_label.setWordWrap(True)
        self.status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        third_title = QLabel(f"<b>{text.THIRD_PARTY_TITLE}</b>")
        self.third_party_label = QLabel(text.THIRD_PARTY_TEXT)
        self.third_party_label.setWordWrap(True)
        self.third_party_label.setObjectName("hintText")

        self.shortcuts_button = QPushButton(text.SHORTCUTS_BUTTON)
        self.shortcuts_button.setToolTip(strings_es.Shortcuts.BUTTON.tooltip)
        self.shortcuts_button.clicked.connect(self.show_shortcuts)

        self.updates_button = QPushButton(text.UPDATES_BUTTON.label, self)
        self.updates_button.setToolTip(text.UPDATES_BUTTON.tooltip)
        self.updates_button.setAutoDefault(False)
        self.updates_button.clicked.connect(self.check_updates)
        self.close_button = QPushButton(strings_es.Dialogs.CLOSE)
        self.close_button.setObjectName("primaryButton")
        self.close_button.setDefault(True)
        self.close_button.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addWidget(self.shortcuts_button)
        buttons.addWidget(self.updates_button)
        buttons.addStretch(1)
        buttons.addWidget(self.close_button)

        layout = QVBoxLayout(self)
        layout.addLayout(header)
        layout.addSpacing(6)
        for widget in (
            self.author_label,
            self.copyright_label,
            self.license_label,
            self.repository_label,
            self.status_label,
        ):
            layout.addWidget(widget)
        layout.addSpacing(6)
        layout.addWidget(third_title)
        layout.addWidget(self.third_party_label)
        layout.addSpacing(6)
        layout.addLayout(buttons)
        # Tamaño fijo, ajustado al contenido: no se puede estirar dejando huecos vacíos.
        layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)

    def show_shortcuts(self) -> None:
        dialog = ShortcutsDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def check_updates(self) -> None:
        """Abre la página de versiones del repositorio en el navegador predeterminado."""
        self._open_allowed(RELEASES_URL)

    def _on_link(self, url: str) -> None:
        self._open_allowed(url)

    def _open_allowed(self, url: str) -> None:
        if not is_allowed_github_url(url):
            return
        try:
            opened = self._open_url(url)
        except OSError:
            opened = False
        self.status_label.setText("" if opened else strings_es.About.OPEN_FAILED.format(url=url))
