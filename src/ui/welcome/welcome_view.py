"""Pantalla de bienvenida: zona de arrastre y accesos rápidos."""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from PySide6.QtCore import Qt, Signal, SignalInstance
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDropEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui import strings_es
from ui.welcome.recent_card import RecentCard
from ui.welcome.recent_thumbnails import RecentThumbnailLoader

PDF_SUFFIXES: Final = frozenset({".pdf"})
IMAGE_SUFFIXES: Final = frozenset({".png", ".jpg", ".jpeg"})
DROP_ZONE_STRETCH: Final = 5  # frente a 1 de los botones: la zona ocupa ~83 % (>= 40 %, req. 14.5)
BUTTONS_STRETCH: Final = 1
MAX_WELCOME_RECENT: Final = 5  # la bienvenida muestra solo las últimas; el menú «Recientes» todas
CARD_SPACING: Final = 10
RECENT_SECTION_MIN_WIDTH: Final = 300
DROP_ZONE_MIN_HEIGHT: Final = 110  # las tarjetas nunca aplastan la zona de arrastre


@dataclass(frozen=True)
class DropClassification:
    """Archivos soltados separados por tipo, conservando el orden en que llegaron."""

    pdfs: tuple[Path, ...]
    images: tuple[Path, ...]
    unsupported: tuple[Path, ...]


def classify_dropped(paths: Iterable[Path]) -> DropClassification:
    pdfs: list[Path] = []
    images: list[Path] = []
    unsupported: list[Path] = []
    for path in paths:
        suffix = path.suffix.lower()
        if suffix in PDF_SUFFIXES:
            pdfs.append(path)
        elif suffix in IMAGE_SUFFIXES:
            images.append(path)
        else:
            unsupported.append(path)
    return DropClassification(tuple(pdfs), tuple(images), tuple(unsupported))


class WelcomeView(QWidget):
    """Emite una sola señal por cada soltado: PDFs si hay alguno, si no imágenes, si no
    archivos no admitidos. La vista no abre ni valida nada."""

    pdfs_dropped = Signal(list)  # list[Path]
    images_dropped = Signal(list)  # list[Path]
    unsupported_dropped = Signal(list)  # list[Path]
    open_pdf_requested = Signal()
    to_word_requested = Signal()
    merge_requested = Signal()
    split_requested = Signal()
    recent_open_requested = Signal(object)  # Path
    clear_recent_requested = Signal()

    def __init__(
        self, parent: QWidget | None = None, *, thumbnails: RecentThumbnailLoader | None = None
    ) -> None:
        super().__init__(parent)
        self._thumbnails = thumbnails
        text = strings_es.Welcome
        self.setAcceptDrops(True)

        self.drop_zone = QFrame()
        self.drop_zone.setObjectName("dropZone")
        self.drop_zone.setMinimumHeight(DROP_ZONE_MIN_HEIGHT)
        self.drop_zone.setAcceptDrops(False)  # el soltado lo atiende la vista completa
        zone_layout = QVBoxLayout(self.drop_zone)
        self.title_label = QLabel(text.TITLE)
        self.title_label.setObjectName("welcomeTitle")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.drop_label = QLabel(text.DROP_AREA)
        self.drop_label.setObjectName("dropZoneText")
        self.drop_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.drop_label.setWordWrap(True)
        zone_layout.addStretch(1)
        zone_layout.addWidget(self.title_label)
        zone_layout.addWidget(self.drop_label)
        zone_layout.addStretch(1)

        self.open_button = self._quick_button(text.OPEN_PDF, self.open_pdf_requested)
        self.to_word_button = self._quick_button(text.TO_WORD, self.to_word_requested)
        self.merge_button = self._quick_button(text.MERGE, self.merge_requested)
        self.split_button = self._quick_button(text.SPLIT, self.split_requested)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        for button in (self.open_button, self.to_word_button, self.merge_button, self.split_button):
            buttons.addWidget(button)
        buttons.addStretch(1)

        self._recent_paths: tuple[Path, ...] = ()
        self.recent_cards: list[RecentCard] = []
        self.recent_section = self._build_recent_section()
        self.recent_section.setVisible(False)  # solo aparece si hay al menos un archivo

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.addWidget(self.drop_zone, DROP_ZONE_STRETCH)
        recent_row = QHBoxLayout()
        recent_row.addStretch(1)
        recent_row.addWidget(self.recent_section)
        recent_row.addStretch(1)
        layout.addLayout(recent_row)
        layout.addLayout(buttons, BUTTONS_STRETCH)

    def _build_recent_section(self) -> QFrame:
        section = QFrame()
        section.setObjectName("recentSection")
        section.setMinimumWidth(RECENT_SECTION_MIN_WIDTH)
        recent = strings_es.Recent
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        title = QLabel(recent.TITLE)
        title.setObjectName("recentTitle")
        self.clear_recent_button = QPushButton(recent.CLEAR.label)
        self.clear_recent_button.setObjectName("recentClear")
        self.clear_recent_button.setFlat(True)
        self.clear_recent_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_recent_button.setToolTip(recent.CLEAR.tooltip)
        self.clear_recent_button.clicked.connect(self.clear_recent_requested)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.clear_recent_button)
        self._cards_row = QHBoxLayout()
        self._cards_row.setContentsMargins(0, 0, 0, 0)
        self._cards_row.setSpacing(CARD_SPACING)
        layout = QVBoxLayout(section)
        layout.setContentsMargins(0, 6, 0, 6)
        layout.setSpacing(6)
        layout.addLayout(header)
        layout.addLayout(self._cards_row)
        return section

    def set_recent_files(self, paths: Sequence[Path]) -> None:
        """Muestra tarjetas de las últimas ``MAX_WELCOME_RECENT`` (la más reciente primero).

        Cada tarjeta nace con el ícono PDF; la miniatura llega después, en segundo plano.
        Sin archivos, la sección entera queda oculta.
        """
        self._recent_paths = tuple(paths[:MAX_WELCOME_RECENT])
        if self._thumbnails is not None:
            self._thumbnails.cancel_pending()
        for card in self.recent_cards:
            self._cards_row.removeWidget(card)
            card.hide()
            card.deleteLater()
        self.recent_cards = []
        for path in self._recent_paths:
            card = RecentCard(path)
            card.clicked.connect(
                lambda _checked=False, path=path: self.recent_open_requested.emit(path)
            )
            self._cards_row.addWidget(card)
            self.recent_cards.append(card)
            if self._thumbnails is not None:
                self._thumbnails.request(path, card.set_thumbnail)
        self.recent_section.setVisible(bool(self._recent_paths))

    @staticmethod
    def _quick_button(tool: strings_es.ToolText, signal: SignalInstance) -> QPushButton:
        button = QPushButton(tool.label)
        button.setToolTip(tool.tooltip_with_shortcut())
        button.setMinimumHeight(40)
        button.clicked.connect(signal)
        return button

    # -- arrastrar y soltar ---------------------------------------------------------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._set_drag_active(True)
        else:
            event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self._set_drag_active(False)
        event.accept()

    def dropEvent(self, event: QDropEvent) -> None:
        self._set_drag_active(False)
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        if not paths:
            event.ignore()
            return
        event.acceptProposedAction()
        self.handle_dropped(paths)

    def handle_dropped(self, paths: list[Path]) -> None:
        classified = classify_dropped(paths)
        if classified.pdfs:
            self.pdfs_dropped.emit(list(classified.pdfs))
        elif classified.images:
            self.images_dropped.emit(list(classified.images))
        else:
            self.unsupported_dropped.emit(list(classified.unsupported))

    def _set_drag_active(self, active: bool) -> None:
        self.drop_zone.setProperty("dragActive", active)
        style = self.drop_zone.style()
        if style is not None:
            style.unpolish(self.drop_zone)
            style.polish(self.drop_zone)
