"""Confirmación visual antes de Cortar o Extraer, con miniaturas reales de las páginas.

- Cortar: una tarjeta por cada PDF que se creará ("PDF 1 · Páginas 1–2").
- Extraer: una sola tarjeta con todas las páginas juntas, en orden.

Las miniaturas se renderizan en un hilo secundario que abre su propio manejador del documento
y lo cierra en ``finally``. El hilo no toca Qt: deja cada página en un ``UiDispatcher`` y el
``QPixmap`` se crea en la interfaz.
"""
from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from enum import StrEnum
from pathlib import Path
from typing import Final

from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from application.ports.pdf_engine import PdfEnginePort, RenderedPage
from ui import strings_es
from ui.viewer.thumbnail_panel import thumbnail_zoom_key
from ui.workers.ui_dispatcher import DispatchedTask, UiDispatcher

MAX_THUMBNAILS_PER_GROUP: Final = 12
"""Más páginas en un grupo se resumen con "+N más" (el resto no se renderiza)."""
THUMBS_PER_ROW: Final = 6
THUMB_BOX_WIDTH: Final = 104
THUMB_BOX_HEIGHT: Final = 136
WAIT_ON_CLOSE_MS: Final = 5000


class PreviewMode(StrEnum):
    SPLIT = "SPLIT"
    EXTRACT = "EXTRACT"
    DELETE = "DELETE"


def count_pages(count: int) -> str:
    text = strings_es.RangePreview
    return text.COUNT_ONE_PAGE if count == 1 else text.COUNT_PAGES.format(count=count)


def describe_pages(indices: Sequence[int]) -> str:
    """"Página 3" o "Páginas 1–2, 5" (números base 1, series con guion largo)."""
    ordered = sorted(set(indices))
    runs: list[tuple[int, int]] = []
    for index in ordered:
        if runs and index == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], index)
        else:
            runs.append((index, index))
    text = ", ".join(
        str(first + 1) if first == last else f"{first + 1}–{last + 1}" for first, last in runs
    )
    template = strings_es.RangePreview.PAGE_ONE if len(ordered) == 1 else strings_es.RangePreview.PAGE_MANY
    return template.format(pages=text)


def group_titles(mode: PreviewMode, groups: Sequence[Sequence[int]]) -> list[str]:
    """Títulos de las tarjetas según el modo."""
    text = strings_es.RangePreview
    if mode is PreviewMode.DELETE:
        return [text.GROUP_DELETE.format(pages=describe_pages(groups[0]))] if groups else []
    if mode is PreviewMode.SPLIT:
        return [
            text.GROUP_SPLIT.format(number=number, pages=describe_pages(pages))
            for number, pages in enumerate(groups, start=1)
        ]
    count = len(groups[0]) if groups else 0
    return [text.GROUP_EXTRACT_ONE if count == 1 else text.GROUP_EXTRACT.format(count=count)]


class _Cancel:
    def __init__(self) -> None:
        self._event = threading.Event()

    def set(self) -> None:
        self._event.set()

    def is_set(self) -> bool:
        return self._event.is_set()


class RangePreviewDialog(QDialog):
    """Acepta con "Elegir carpeta…" (Cortar) o "Guardar PDF…" (Extraer); si no, cancela."""

    def __init__(
        self,
        engine: PdfEnginePort | None,
        source: Path,
        groups: Sequence[Sequence[int]],
        mode: PreviewMode,
        page_sizes_pt: Sequence[tuple[float, float]] | None = None,
        parent: QWidget | None = None,
        *,
        total_pages: int | None = None,
    ) -> None:
        super().__init__(parent)
        text = strings_es.RangePreview
        self.mode = mode
        self._total_pages = total_pages
        # Extraer y Eliminar reúnen las páginas en un solo bloque, en orden y sin repetidos.
        if mode is not PreviewMode.SPLIT:
            merged = sorted({page for group in groups for page in group})
            self.groups: list[list[int]] = [merged]
        else:
            self.groups = [list(group) for group in groups]
        self._sizes = list(page_sizes_pt) if page_sizes_pt else []
        self._labels: dict[tuple[int, int], QLabel] = {}
        self._cancel = _Cancel()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._dispatcher = UiDispatcher(parent=self)
        titles = {
            PreviewMode.SPLIT: text.TITLE_SPLIT,
            PreviewMode.EXTRACT: text.TITLE_EXTRACT,
            PreviewMode.DELETE: text.TITLE_DELETE,
        }
        self.setWindowTitle(titles[mode])
        self.setModal(True)
        self.setMinimumSize(720, 480)

        self.header_label = QLabel(self._header())
        self.header_label.setObjectName("previewHeader")
        self.header_label.setWordWrap(True)

        container = QWidget()
        container.setObjectName("previewGroups")
        groups_layout = QVBoxLayout(container)
        groups_layout.setSpacing(10)
        self.group_frames: list[QFrame] = []
        self.group_title_labels: list[QLabel] = []
        for group_number, (title, pages) in enumerate(zip(group_titles(mode, self.groups), self.groups, strict=True)):
            groups_layout.addWidget(self._build_group(group_number, title, pages))
        if mode is PreviewMode.DELETE:
            note = QLabel(text.DELETE_NOTE)
            note.setObjectName("hintText")
            note.setWordWrap(True)
            groups_layout.addWidget(note)
        groups_layout.addStretch(1)
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setWidget(container)

        confirm_text = text.CHOOSE_FOLDER if mode is PreviewMode.SPLIT else text.SAVE_PDF
        self.confirm_button = QPushButton(confirm_text)
        self.confirm_button.setObjectName("primaryButton")
        self.confirm_button.setDefault(True)
        self.cancel_button = QPushButton(text.CANCEL)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.confirm_button)
        buttons.addWidget(self.cancel_button)

        layout = QVBoxLayout(self)
        layout.addWidget(self.header_label)
        layout.addWidget(self.scroll_area, 1)
        layout.addLayout(buttons)
        self.confirm_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)

        if engine is not None:
            self._start_rendering(engine, source)

    # -- construcción --------------------------------------------------------------------------

    def _header(self) -> str:
        text = strings_es.RangePreview
        if self.mode is PreviewMode.EXTRACT:
            return text.HEADER_EXTRACT
        if self.mode is PreviewMode.DELETE:
            removed = len(self.groups[0]) if self.groups else 0
            kept = max(0, (self._total_pages or removed) - removed)
            return text.HEADER_DELETE.format(removed=count_pages(removed), kept=count_pages(kept))
        count = len(self.groups)
        return text.HEADER_SPLIT_ONE if count == 1 else text.HEADER_SPLIT.format(count=count)

    def _build_group(self, group_number: int, title: str, pages: Sequence[int]) -> QFrame:
        frame = QFrame()
        frame.setObjectName("previewGroupDanger" if self.mode is PreviewMode.DELETE else "previewGroup")
        layout = QVBoxLayout(frame)
        title_label = QLabel(title)
        title_label.setObjectName(
            "previewGroupTitleDanger" if self.mode is PreviewMode.DELETE else "previewGroupTitle"
        )
        layout.addWidget(title_label)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        shown = list(pages)[:MAX_THUMBNAILS_PER_GROUP]
        for position, page in enumerate(shown):
            grid.addWidget(self._build_thumb(group_number, page), position // THUMBS_PER_ROW, position % THUMBS_PER_ROW)
        hidden = len(pages) - len(shown)
        if hidden > 0:
            more = QLabel(strings_es.RangePreview.MORE_PAGES.format(count=hidden))
            more.setObjectName("hintText")
            more.setAlignment(Qt.AlignmentFlag.AlignCenter)
            more.setFixedSize(THUMB_BOX_WIDTH, THUMB_BOX_HEIGHT)
            position = len(shown)
            grid.addWidget(more, position // THUMBS_PER_ROW, position % THUMBS_PER_ROW)
        grid.setColumnStretch(THUMBS_PER_ROW, 1)
        layout.addLayout(grid)
        self.group_frames.append(frame)
        self.group_title_labels.append(title_label)
        return frame

    def _build_thumb(self, group_number: int, page: int) -> QWidget:
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        image = QLabel()
        image.setObjectName("previewThumb")
        image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        image.setFixedSize(THUMB_BOX_WIDTH, THUMB_BOX_HEIGHT - 22)
        caption = QLabel(strings_es.RangePreview.THUMB_CAPTION.format(page=page + 1))
        caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        caption.setObjectName("hintText")
        layout.addWidget(image)
        layout.addWidget(caption)
        self._labels[(group_number, page)] = image
        return box

    # -- miniaturas en segundo plano -------------------------------------------------------------

    def _pages_to_render(self) -> list[int]:
        # Orden de aparición y sin repetidos: una página compartida se renderiza una sola vez.
        return list(dict.fromkeys(page for _group, page in self._labels))

    def _start_rendering(self, engine: PdfEnginePort, source: Path) -> None:
        pages = self._pages_to_render()
        widths = {page: (self._sizes[page][0] if page < len(self._sizes) else 0.0) for page in pages}
        cancel = self._cancel
        dispatcher = self._dispatcher

        def work() -> None:
            handle = engine.open(source)
            try:
                for page in pages:
                    if cancel.is_set():
                        return
                    width = widths[page] or engine.page_size_pt(handle, page)[0]
                    try:
                        rendered: RenderedPage | None = engine.render_page(
                            handle, page, thumbnail_zoom_key(width)
                        )
                    except Exception:
                        rendered = None
                    dispatcher.post(self._deliverer(page, rendered))
            finally:
                handle.close()

        dispatcher.begin()
        self._pool.start(DispatchedTask(work, dispatcher))

    def _deliverer(self, page: int, rendered: RenderedPage | None) -> Callable[[], None]:
        """Función que muestra la miniatura; se ejecuta en el hilo de la interfaz."""
        return lambda: self._show(page, rendered)

    def _show(self, page: int, rendered: RenderedPage | None) -> None:
        if rendered is None or self._cancel.is_set():
            return
        image = QImage(
            rendered.pixels,
            rendered.width_px,
            rendered.height_px,
            rendered.width_px * 3,
            QImage.Format.Format_RGB888,
        ).copy()
        for (_group, label_page), label in self._labels.items():
            if label_page != page:
                continue
            pixmap = QPixmap.fromImage(image).scaled(
                label.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            label.setPixmap(pixmap)

    def loaded_thumbnails(self) -> int:
        return sum(1 for label in self._labels.values() if not label.pixmap().isNull())

    def thumbnail_pages(self, group_number: int) -> list[int]:
        """Páginas (base 0) con miniatura en la tarjeta ``group_number``."""
        return [page for (group, page) in self._labels if group == group_number]

    def wait_for_thumbnails(self, timeout_ms: int = WAIT_ON_CLOSE_MS) -> bool:
        finished = self._pool.waitForDone(timeout_ms)
        self._dispatcher.flush()
        return finished

    def done(self, result: int) -> None:
        # Se detiene el render y se espera al hilo antes de cerrar (luego se destruye).
        self._cancel.set()
        self._pool.waitForDone(WAIT_ON_CLOSE_MS)
        super().done(result)
