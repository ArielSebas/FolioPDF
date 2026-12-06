"""Confirmación visual antes de Cortar, Extraer o Eliminar, con miniaturas reales de las páginas.

- Cortar: una tarjeta por cada PDF que se creará ("PDF 1 · Páginas 1–2"). Las páginas se pueden
  reordenar dentro de una tarjeta, pasar de una tarjeta a otra y las tarjetas se pueden
  reordenar entre sí (arrastrando su cabecera o con los botones ↑ / ↓).
- Extraer: una sola tarjeta con todas las páginas juntas; se arrastran para cambiar su orden.
- Eliminar: solo muestra las páginas que se quitarán (el orden no aplica).

El resultado (``final_groups``) es exactamente lo que se ve: el orden de las páginas y de los
bloques en pantalla es el que se escribe. Las miniaturas se renderizan en un hilo secundario
que abre su propio manejador del documento y lo cierra en ``finally``. El hilo no toca Qt: deja
cada página en un ``UiDispatcher`` y el ``QPixmap`` se crea en la interfaz. Las tarjetas se
reconstruyen tras cada cambio reutilizando las imágenes ya renderizadas.
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Final

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QThreadPool, QTimer
from PySide6.QtGui import QGuiApplication, QImage, QPixmap, QShowEvent
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from application.ports.pdf_engine import PdfEnginePort, RenderedPage
from domain.page_blocks import (
    move_pages_between_blocks,
    move_pages_to_new_block,
    reorder_blocks,
    reorder_pages_in_block,
)
from ui import strings_es
from ui.viewer.thumbnail_panel import thumbnail_zoom_key
from ui.widgets.page_reorder import (
    AUTOSCROLL_MARGIN_PX,
    AUTOSCROLL_STEP_PX,
    BLOCK_GAP_PX,
    GRID_SPACING_PX,
    BlockFrame,
    BlockHeader,
    BlocksContainer,
    NewBlockZone,
    PageThumb,
    columns_for_width,
)
from ui.workers.thread_priority import use_low_priority
from ui.workers.ui_dispatcher import DispatchedTask, UiDispatcher

MAX_THUMBNAILS_PER_GROUP: Final = 12
"""Eliminar: más páginas en un grupo se resumen con "+N más" (el resto no se renderiza)."""
MAX_REORDERABLE_THUMBNAILS: Final = 48
"""Cortar y Extraer: páginas arrastrables por grupo. Las demás se resumen con "+N más" y se
quedan al final de su grupo, en su orden."""
THUMBS_PER_ROW: Final = 6
"""Columnas iniciales, antes de mostrar el diálogo; después se ajustan al ancho disponible."""
COMPACT_GRID_SPACING_PX: Final = 8
FALLBACK_FRAME_EXTRA_PX: Final = 33  # márgenes (14 + 14) y borde de una tarjeta, sin medir aún
THUMB_BOX_WIDTH: Final = 104
THUMB_BOX_HEIGHT: Final = 136
THUMB_CAPTION_HEIGHT: Final = 22
WAIT_ON_CLOSE_MS: Final = 5000
RENDER_YIELD_S: Final = 0.003  # pausa entre miniaturas: devuelve el GIL a la interfaz
MIN_HEIGHT: Final = 480
MIN_HEIGHT_DELETE: Final = 300  # «Eliminar» muestra pocas filas: no necesita tanto alto
SCREEN_HEIGHT_SHARE: Final = 0.9
FIT_SAFETY_PX: Final = 3  # holgura para que no aparezca una barra vertical cuando todo cabe


class PreviewMode(StrEnum):
    SPLIT = "SPLIT"
    EXTRACT = "EXTRACT"
    DELETE = "DELETE"


@dataclass(frozen=True)
class PreviewDecision:
    """Respuesta de la vista previa: si la persona continúa y los grupos finales (en el orden
    en que los dejó; para Eliminar son los mismos que se mostraron)."""

    accepted: bool
    groups: tuple[tuple[int, ...], ...]


def count_pages(count: int) -> str:
    text = strings_es.RangePreview
    return text.COUNT_ONE_PAGE if count == 1 else text.COUNT_PAGES.format(count=count)


def describe_pages_in_order(indices: Sequence[int]) -> str:
    """"Página 3" o "Páginas 6, 1, 5": respeta el orden dado (números base 1).

    Solo se agrupan con guion largo las páginas consecutivas y ascendentes ("1–2, 5"); una
    secuencia reordenada nunca se presenta como un rango ascendente falso.
    """
    runs: list[tuple[int, int]] = []
    for index in indices:
        if runs and index == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], index)
        else:
            runs.append((index, index))
    text = ", ".join(
        str(first + 1) if first == last else f"{first + 1}–{last + 1}" for first, last in runs
    )
    template = strings_es.RangePreview.PAGE_ONE if len(indices) == 1 else strings_es.RangePreview.PAGE_MANY
    return template.format(pages=text)


def describe_pages(indices: Sequence[int]) -> str:
    """"Página 3" o "Páginas 1–2, 5" (números base 1, ordenadas y sin repetidas)."""
    return describe_pages_in_order(sorted(set(indices)))


def group_titles(mode: PreviewMode, groups: Sequence[Sequence[int]]) -> list[str]:
    """Títulos de las tarjetas según el modo."""
    text = strings_es.RangePreview
    if mode is PreviewMode.DELETE:
        return [text.GROUP_DELETE.format(pages=describe_pages(groups[0]))] if groups else []
    if mode is PreviewMode.SPLIT:
        return [
            text.GROUP_SPLIT.format(number=number, pages=describe_pages_in_order(pages))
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
        self.reorderable = mode is not PreviewMode.DELETE
        self._engine = engine
        self._source = source
        self._sizes = list(page_sizes_pt) if page_sizes_pt else []
        self._images: dict[int, QImage] = {}
        self._requested: set[int] = set()
        self._thumbs: list[list[PageThumb]] = []
        self._columns = THUMBS_PER_ROW
        self._syncing_columns = False
        self._yield_s = RENDER_YIELD_S
        self.new_block_zone: NewBlockZone | None = None
        self.group_frames: list[BlockFrame] = []
        self.group_title_labels: list[QLabel] = []
        self.move_up_buttons: list[QToolButton | None] = []
        self.move_down_buttons: list[QToolButton | None] = []
        self._cancel = _Cancel()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        use_low_priority(self._pool)
        self._dispatcher = UiDispatcher(parent=self)
        titles = {
            PreviewMode.SPLIT: text.TITLE_SPLIT,
            PreviewMode.EXTRACT: text.TITLE_EXTRACT,
            PreviewMode.DELETE: text.TITLE_DELETE,
        }
        self.setWindowTitle(titles[mode])
        self.setModal(True)
        self.setMinimumSize(800, MIN_HEIGHT_DELETE if mode is PreviewMode.DELETE else MIN_HEIGHT)

        self.header_label = QLabel(self._header())
        self.header_label.setObjectName("previewHeader")
        self.header_label.setWordWrap(True)
        self.hint_label = QLabel(
            text.HINT_SPLIT_REORDER if mode is PreviewMode.SPLIT else text.HINT_EXTRACT_REORDER
        )
        self.hint_label.setObjectName("hintText")
        self.hint_label.setWordWrap(True)

        self._container = BlocksContainer()
        self._container.setObjectName("previewGroups")
        self._groups_layout = QVBoxLayout(self._container)
        self._groups_layout.setSpacing(BLOCK_GAP_PX)
        self._container.autoscroll = self._autoscroll
        self._container.set_reorder_enabled(self.reorderable)
        self._container.pages_dropped.connect(self._on_pages_dropped)
        self._container.new_block_dropped.connect(self._on_new_block_dropped)
        self._container.block_dropped.connect(self._on_block_dropped)

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setWidget(self._container)
        # El ancho útil cambia al redimensionar y cuando aparece o desaparece la barra vertical.
        self.scroll_area.viewport().installEventFilter(self)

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
        self._root_layout = layout
        layout.addWidget(self.header_label)
        layout.addWidget(self.hint_label)
        layout.addWidget(self.scroll_area, 1)
        layout.addLayout(buttons)
        self.confirm_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)

        self._rebuild_groups()
        self._compact_height()  # Eliminar nace ya con el alto de su contenido (sin abrir inflado)
        # El diálogo aparece al instante: el render de miniaturas empieza en el siguiente turno.
        QTimer.singleShot(0, self._render_missing)

    # -- resultado -------------------------------------------------------------------------
    def final_groups(self) -> tuple[tuple[int, ...], ...]:
        """Páginas de cada bloque en el orden exacto que se ve en pantalla."""
        return tuple(tuple(group) for group in self.groups)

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

    def _visible_limit(self) -> int:
        return MAX_REORDERABLE_THUMBNAILS if self.reorderable else MAX_THUMBNAILS_PER_GROUP

    def _can_reorder_pages(self) -> bool:
        return self.reorderable and sum(len(group) for group in self.groups) > 1

    def _rebuild_groups(self) -> None:
        """Vuelve a crear las tarjetas a partir de ``self.groups`` conservando el scroll."""
        bar = self.scroll_area.verticalScrollBar()
        keep = bar.value()
        if self.isVisible():
            self._columns = self._target_columns()
        self.setUpdatesEnabled(False)
        try:
            layout = self._groups_layout
            while (item := layout.takeAt(0)) is not None:
                widget = item.widget()
                if widget is not None:
                    widget.hide()
                    widget.setParent(None)
                    widget.deleteLater()
            self.group_frames = []
            self.group_title_labels = []
            self.new_block_zone = None
            self.move_up_buttons = []
            self.move_down_buttons = []
            self._thumbs = []
            titles = group_titles(self.mode, self.groups)
            for number, (title, pages) in enumerate(zip(titles, self.groups, strict=True)):
                # Extraer: la única tarjeta ocupa el alto visible; el vacío de abajo sirve
                # para iniciar el recuadro de selección.
                grow = 1 if self.mode is PreviewMode.EXTRACT else 0
                layout.addWidget(self._build_group(number, title, pages), grow)
                if self.mode is PreviewMode.SPLIT and number == len(self.groups) - 1:
                    self.new_block_zone = NewBlockZone(strings_es.RangePreview.NEW_PDF_ZONE)
                    layout.addWidget(self.new_block_zone)
            if self.mode is PreviewMode.DELETE:
                note = QLabel(strings_es.RangePreview.DELETE_NOTE)
                note.setObjectName("hintText")
                note.setWordWrap(True)
                layout.addWidget(note)
            if self.mode is PreviewMode.SPLIT:
                layout.addStretch(1)  # Eliminar abraza su contenido: no necesita relleno abajo
            self._container.new_zone = self.new_block_zone
            self._container.set_frames(self.group_frames, selectable=self._can_reorder_pages())
            self.header_label.setText(self._header())
            self.hint_label.setVisible(self._can_reorder_pages())
        finally:
            self.setUpdatesEnabled(True)
        layout.activate()
        QTimer.singleShot(0, lambda: self._restore_scroll(keep))

    # -- columnas según el ancho ------------------------------------------------------------------
    def grid_columns(self) -> int:
        """Columnas de miniaturas con las que están colocadas las tarjetas ahora."""
        return self._columns

    def _target_columns(self) -> int:
        """Columnas que caben en el ancho útil del área de desplazamiento."""
        margins = self._groups_layout.contentsMargins()
        extra = FALLBACK_FRAME_EXTRA_PX
        spacing = GRID_SPACING_PX if self.reorderable else COMPACT_GRID_SPACING_PX
        if self.group_frames:
            frame = self.group_frames[0]
            inner = frame.layout()
            frame_margins = inner.contentsMargins() if inner is not None else None
            extra = frame.width() - frame.contentsRect().width()  # borde propio de la tarjeta
            if frame_margins is not None:
                extra += frame_margins.left() + frame_margins.right()
            spacing = frame.grid.horizontalSpacing()
        available = self.scroll_area.viewport().width() - margins.left() - margins.right() - extra
        return columns_for_width(available, THUMB_BOX_WIDTH, spacing)

    def _sync_columns(self) -> None:
        """Recoloca las miniaturas si cambió el número de columnas: no reconstruye tarjetas ni
        vuelve a renderizar nada."""
        if self._syncing_columns or self._cancel.is_set() or not self.isVisible():
            return
        self._syncing_columns = True
        try:
            columns = self._target_columns()
            if columns == self._columns:
                return
            self._columns = columns
            for frame in self.group_frames:
                frame.relayout_grid(columns)
        finally:
            self._syncing_columns = False
        self._compact_height()  # otras columnas: otras filas, otro alto
        QTimer.singleShot(0, self._sync_columns)  # la barra vertical puede haber cambiado el ancho

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._sync_columns()
        self._compact_height()
        QTimer.singleShot(0, self._sync_columns)  # con el diseño ya asentado

    def _compact_height(self) -> None:
        """Eliminar: fija el alto exacto del contenido (encabezado, tarjeta, nota y botones), sin
        franja vacía abajo y limitado a la pantalla. Solo se fija el alto; el ancho sigue libre.

        El marco del diálogo se mide sumando sus partes, nunca restando el alto del área de
        desplazamiento al del diálogo: ese valor no es fiable antes de que Qt asiente la ventana.
        """
        if self.mode is not PreviewMode.DELETE or self._cancel.is_set():
            return
        wanted = self._chrome_height() + self._content_height() + FIT_SAFETY_PX
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            wanted = min(wanted, int(screen.availableGeometry().height() * SCREEN_HEIGHT_SHARE))
        wanted = max(MIN_HEIGHT_DELETE, wanted)
        if (self.minimumHeight(), self.maximumHeight()) != (wanted, wanted):
            self.setFixedHeight(wanted)

    def _chrome_height(self) -> int:
        """Alto de todo lo que rodea al área de desplazamiento: márgenes del diálogo, encabezado,
        ayuda (si se ve), fila de botones, espaciados y el marco del área."""
        root = self._root_layout
        margins = root.contentsMargins()
        width = max(1, max(self.width(), self.minimumWidth()) - margins.left() - margins.right())
        parts = 1  # el área de desplazamiento
        height = margins.top() + margins.bottom()
        for label in (self.header_label, self.hint_label):
            if label.isHidden():
                continue
            parts += 1
            height += label.heightForWidth(width) if label.hasHeightForWidth() else label.sizeHint().height()
        parts += 1  # fila de botones
        height += max(self.confirm_button.sizeHint().height(), self.cancel_button.sizeHint().height())
        height += max(0, root.spacing()) * (parts - 1)
        return height + 2 * self.scroll_area.frameWidth()

    def _viewport_width(self) -> int:
        """Ancho útil del área de desplazamiento; antes de mostrarse se deduce del diálogo."""
        if self.isVisible():
            return self.scroll_area.viewport().width()
        margins = self._root_layout.contentsMargins()
        return max(self.width(), self.minimumWidth()) - margins.left() - margins.right() - 2 * self.scroll_area.frameWidth()

    def _content_height(self) -> int:
        """Alto real de las tarjetas y la nota dentro del contenedor, sumando lo visible (sin el
        ``stretch`` sobrante) con los márgenes y espaciados del layout. Antes se invalidan los
        layouts: tras recolocar las miniaturas en otras columnas los tamaños guardados son viejos."""
        layout = self._groups_layout
        for frame in self.group_frames:
            frame.grid.invalidate()
            frame.grid.activate()
            inner = frame.layout()
            if inner is not None:
                inner.invalidate()
                inner.activate()
            frame.updateGeometry()
        layout.invalidate()
        layout.activate()
        margins = layout.contentsMargins()
        width = max(1, self._viewport_width() - margins.left() - margins.right())
        heights: list[int] = []
        for index in range(layout.count()):
            item = layout.itemAt(index)
            widget = item.widget() if item is not None else None
            if widget is None or widget.isHidden():
                continue  # el espacio flexible final no cuenta
            if isinstance(widget, BlockFrame):
                heights.append(widget.sizeHint().height())  # incluye su borde propio
            elif widget.hasHeightForWidth():
                heights.append(widget.heightForWidth(width))
            else:
                heights.append(widget.sizeHint().height())
        spacing = layout.spacing() * max(0, len(heights) - 1)
        return margins.top() + margins.bottom() + sum(heights) + spacing

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Resize and watched is self.scroll_area.viewport():
            self._sync_columns()
        return super().eventFilter(watched, event)

    def _restore_scroll(self, value: int) -> None:
        if self._cancel.is_set():
            return
        try:
            self.scroll_area.verticalScrollBar().setValue(value)
        except RuntimeError:  # el diálogo ya se destruyó
            return

    def _build_group(self, group_number: int, title: str, pages: Sequence[int]) -> BlockFrame:
        text = strings_es.RangePreview
        danger = self.mode is PreviewMode.DELETE
        count = len(self.groups)
        movable = self.mode is PreviewMode.SPLIT and count > 1
        header = BlockHeader(
            group_number,
            title,
            movable=movable,
            is_first=group_number == 0,
            is_last=group_number == count - 1,
            up=(text.MOVE_UP_GLYPH, text.BLOCK_MOVE_UP),
            down=(text.MOVE_DOWN_GLYPH, text.BLOCK_MOVE_DOWN),
            drag_tooltip=text.BLOCK_DRAG_TOOLTIP,
        )
        header.title_label.setObjectName("previewGroupTitleDanger" if danger else "previewGroupTitle")
        header.move_requested.connect(self._on_move_requested)
        frame = BlockFrame(
            "previewGroupDanger" if danger else "previewGroup",
            header,
            group_number,
            comfortable=self.reorderable,
            columns=self._columns,
        )
        shown = list(pages)[: self._visible_limit()]
        thumbs: list[PageThumb] = []
        for position, page in enumerate(shown):
            thumb = self._build_thumb(group_number, position, page)
            frame.add_thumb(thumb)
            thumbs.append(thumb)
        hidden = len(pages) - len(shown)
        if hidden > 0:
            more = QLabel(text.MORE_PAGES.format(count=hidden))
            more.setObjectName("hintText")
            more.setAlignment(Qt.AlignmentFlag.AlignCenter)
            more.setFixedSize(THUMB_BOX_WIDTH, THUMB_BOX_HEIGHT)
            frame.set_trailing_widget(more)
        self._thumbs.append(thumbs)
        self.group_frames.append(frame)
        self.group_title_labels.append(header.title_label)
        self.move_up_buttons.append(header.up_button)
        self.move_down_buttons.append(header.down_button)
        return frame

    def _build_thumb(self, group_number: int, position: int, page: int) -> PageThumb:
        text = strings_es.RangePreview
        thumb = PageThumb(
            group_number,
            position,
            page,
            text.THUMB_CAPTION.format(page=page + 1),
            (THUMB_BOX_WIDTH, THUMB_BOX_HEIGHT - THUMB_CAPTION_HEIGHT),
            (THUMB_BOX_WIDTH, THUMB_BOX_HEIGHT),
        )
        if self._can_reorder_pages():
            thumb.set_draggable(True)
            thumb.setToolTip(text.THUMB_TOOLTIP)
        image = self._images.get(page)
        if image is not None:
            self._apply_image(thumb, image)
        return thumb

    # -- reordenamiento (el modelo es ``self.groups``) --------------------------------------------
    def _set_groups(self, new_groups: Sequence[Sequence[int]]) -> None:
        if [list(group) for group in new_groups] == self.groups:
            return
        self.groups = [list(group) for group in new_groups]
        self._rebuild_groups()
        self._render_missing()

    def move_pages(
        self, source_group: int, positions: Sequence[int], target_group: int, insert_before: int
    ) -> None:
        """Mueve juntas varias páginas (en su orden relativo) dentro de su grupo o a otro; el
        grupo de origen se elimina si queda vacío. ``insert_before`` es la posición de
        inserción (0 a ``len(grupo destino)``) sobre el orden actual. Lanza ``IndexError``
        con índices fuera de rango."""
        if not self.reorderable:
            return
        if source_group == target_group:
            new = reorder_pages_in_block(self.groups, source_group, positions, insert_before)
        else:
            new = move_pages_between_blocks(
                self.groups, source_group, positions, target_group, insert_before
            )
        self._set_groups(new)

    def move_page(self, source_group: int, position: int, target_group: int, insert_before: int) -> None:
        """Como ``move_pages`` con una sola página."""
        self.move_pages(source_group, [position], target_group, insert_before)

    def move_pages_to_new_group(self, source_group: int, positions: Sequence[int]) -> None:
        """Crea un PDF nuevo al final con las páginas indicadas (solo en Dividir)."""
        if self.mode is not PreviewMode.SPLIT:
            return
        self._set_groups(move_pages_to_new_block(self.groups, source_group, positions))
    def move_group(self, group: int, insert_before: int) -> None:
        """Mueve el bloque completo ``group`` para que quede antes de ``insert_before``."""
        if self.mode is not PreviewMode.SPLIT:
            return
        self._set_groups(reorder_blocks(self.groups, group, insert_before))

    def move_group_up(self, group: int) -> None:
        if group > 0:
            self.move_group(group, group - 1)

    def move_group_down(self, group: int) -> None:
        if 0 <= group < len(self.groups) - 1:
            self.move_group(group, group + 2)

    def _on_move_requested(self, group: int, delta: int) -> None:
        # Se aplica fuera del manejador del clic: el botón pulsado se destruye al reconstruir.
        action = self.move_group_up if delta < 0 else self.move_group_down
        QTimer.singleShot(0, lambda: self._safely(action, group))

    def _on_pages_dropped(
        self, source_group: int, positions: object, target_group: int, insert_before: int
    ) -> None:
        pages = tuple(positions) if isinstance(positions, tuple) else ()
        QTimer.singleShot(
            0,
            lambda: self._safely(self.move_pages, source_group, pages, target_group, insert_before),
        )

    def _on_new_block_dropped(self, source_group: int, positions: object) -> None:
        pages = tuple(positions) if isinstance(positions, tuple) else ()
        QTimer.singleShot(0, lambda: self._safely(self.move_pages_to_new_group, source_group, pages))
    def _on_block_dropped(self, group: int, insert_before: int) -> None:
        QTimer.singleShot(0, lambda: self._safely(self.move_group, group, insert_before))

    def _safely(self, action: Callable[..., None], *args: object) -> None:
        """Ejecuta un cambio pedido por un arrastre; ignora cargas obsoletas o ya cerradas."""
        if self._cancel.is_set():
            return
        try:
            action(*args)
        except IndexError:
            return

    def _autoscroll(self, container_y: int) -> None:
        """Desplaza la lista al arrastrar cerca del borde superior o inferior."""
        viewport = self.scroll_area.viewport()
        y = self._container.mapTo(viewport, QPoint(0, container_y)).y()
        bar = self.scroll_area.verticalScrollBar()
        if y < AUTOSCROLL_MARGIN_PX:
            bar.setValue(bar.value() - AUTOSCROLL_STEP_PX)
        elif y > viewport.height() - AUTOSCROLL_MARGIN_PX:
            bar.setValue(bar.value() + AUTOSCROLL_STEP_PX)

    # -- miniaturas en segundo plano -------------------------------------------------------------
    def _pages_to_render(self) -> list[int]:
        # Orden de aparición y sin repetidos: una página compartida se renderiza una sola vez.
        pages = dict.fromkeys(thumb.page for thumbs in self._thumbs for thumb in thumbs)
        return [page for page in pages if page not in self._requested]

    def _render_missing(self) -> None:
        if self._engine is None or self._cancel.is_set():
            return
        pages = self._pages_to_render()
        if pages:
            self._requested.update(pages)
            self._start_rendering(self._engine, self._source, pages)

    def _start_rendering(self, engine: PdfEnginePort, source: Path, pages: list[int]) -> None:
        widths = {page: (self._sizes[page][0] if page < len(self._sizes) else 0.0) for page in pages}
        cancel = self._cancel
        dispatcher = self._dispatcher
        yield_s = self._yield_s

        def work() -> None:
            handle = engine.open(source)
            try:
                for page in pages:
                    if cancel.is_set():
                        return
                    time.sleep(yield_s)  # cede el GIL: ``get_pixmap`` no lo suelta mientras renderiza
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
        self._images[page] = image
        for thumbs in self._thumbs:
            for thumb in thumbs:
                if thumb.page == page:
                    self._apply_image(thumb, image)

    @staticmethod
    def _apply_image(thumb: PageThumb, image: QImage) -> None:
        label = thumb.image_label
        label.setPixmap(
            QPixmap.fromImage(image).scaled(
                label.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def loaded_thumbnails(self) -> int:
        return sum(1 for thumbs in self._thumbs for thumb in thumbs if thumb.has_pixmap())

    def thumbnail_pages(self, group_number: int) -> list[int]:
        """Páginas (base 0) con miniatura en la tarjeta ``group_number``, en el orden mostrado."""
        return [thumb.page for thumb in self._thumbs[group_number]]

    def wait_for_thumbnails(self, timeout_ms: int = WAIT_ON_CLOSE_MS) -> bool:
        self._render_missing()  # si el arranque diferido aún no ocurrió, se hace ya
        finished = self._pool.waitForDone(timeout_ms)
        self._dispatcher.flush()
        return finished

    def done(self, result: int) -> None:
        # Se detiene el render y se espera al hilo antes de cerrar (luego se destruye).
        self._cancel.set()
        self._pool.waitForDone(WAIT_ON_CLOSE_MS)
        super().done(result)
