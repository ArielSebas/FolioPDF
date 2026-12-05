"""Piezas visuales para reordenar páginas y bloques arrastrando (vista previa de Cortar y Extraer).

- ``PageThumb``: miniatura seleccionable y arrastrable con el número de página original debajo.
- ``BlockHeader``: cabecera de un bloque (un PDF de salida); se arrastra para reordenar los
  bloques y ofrece los botones ↑ / ↓ como alternativa precisa.
- ``BlockFrame``: tarjeta de un bloque con su cabecera y su cuadrícula de miniaturas; dibuja
  la barra de inserción, se resalta como destino y ofrece un recuadro de selección desde su
  espacio vacío.
- ``NewBlockZone``: zona al final de la lista donde se sueltan páginas para crear un PDF nuevo.
- ``BlocksContainer``: único destino de los arrastres y dueño de la selección (siempre de un
  solo bloque a la vez). Distingue el arrastre de páginas (``PAGE_DRAG_MIME``) del de un bloque
  (``BLOCK_DRAG_MIME``) para que nunca se confundan, y avisa del resultado con señales; no
  modifica ningún dato.

Las cargas de arrastre solo contienen números enteros (bloque y posiciones): nunca rutas ni
contenido. La vista previa del arrastre se compone con el ``devicePixelRatio`` de la captura y
se mide en píxeles lógicos, igual que en ``reorderable_file_list`` (de donde se reutiliza la
pila con insignia para varias páginas).
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Final, NamedTuple

from PySide6.QtCore import QByteArray, QMimeData, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QDrag,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QRubberBand,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui.styles.loader import current_tokens
from ui.widgets.reorderable_file_list import compose_drag_pixmap as compose_stack_pixmap
from ui.widgets.reorderable_file_list import drag_layout

PAGE_DRAG_MIME: Final = "application/x-foliopdf-page"
BLOCK_DRAG_MIME: Final = "application/x-foliopdf-block"

INDICATOR_WIDTH_PX: Final = 3
INDICATOR_GAP_PX: Final = 5
BLOCK_GAP_PX: Final = 10
FRAME_MARGINS_PX: Final = (14, 10, 14, 22)
"""Izquierda, arriba, derecha y abajo: fondo vacío que sirve para iniciar el recuadro."""
GRID_SPACING_PX: Final = 10
DRAG_OPACITY: Final = 0.9
AUTOSCROLL_MARGIN_PX: Final = 28
AUTOSCROLL_STEP_PX: Final = 18
DEFAULT_GRID_COLUMNS: Final = 6


def _accent() -> QColor:
    return QColor(current_tokens().accent)


def _card_bg() -> QColor:
    return QColor(current_tokens().surface)


_CTRL: Final = Qt.KeyboardModifier.ControlModifier
_SHIFT: Final = Qt.KeyboardModifier.ShiftModifier


# -- Cargas de arrastre y geometría (funciones puras) ----------------------------------------


def _raw(data: QByteArray | bytes) -> bytes:
    return bytes(data.data()) if isinstance(data, QByteArray) else data


def encode_page_payload(block: int, *positions: int) -> QByteArray:
    """Bloque de origen y una o más posiciones de página dentro de él."""
    return QByteArray(",".join(str(number) for number in (block, *positions)).encode("ascii"))


def decode_pages_payload(data: QByteArray | bytes) -> tuple[int, tuple[int, ...]] | None:
    """``(bloque, posiciones)`` con al menos una posición, o ``None`` si no es válida."""
    parts = _raw(data).split(b",")
    if len(parts) < 2 or not all(part.isdigit() for part in parts):
        return None
    return int(parts[0]), tuple(int(part) for part in parts[1:])


def decode_page_payload(data: QByteArray | bytes) -> tuple[int, int] | None:
    """``(bloque, posición)`` de una carga de una sola página, o ``None``."""
    decoded = decode_pages_payload(data)
    if decoded is None or len(decoded[1]) != 1:
        return None
    return decoded[0], decoded[1][0]


def encode_block_payload(block: int) -> QByteArray:
    return QByteArray(str(block).encode("ascii"))


def decode_block_payload(data: QByteArray | bytes) -> int | None:
    raw = _raw(data)
    return int(raw) if raw.isdigit() else None


def slot_for_point(rects: Sequence[QRect], point: QPoint) -> int:
    """Posición de inserción (0 a ``len(rects)``) más cercana a ``point`` en una cuadrícula
    de miniaturas ordenadas por filas. La barra queda antes de la primera miniatura de su fila
    cuyo centro está a la derecha del cursor, o al final de la fila."""
    if not rects:
        return 0
    rows: list[tuple[int, int]] = []  # (primer índice, último índice) de cada fila
    for index, rect in enumerate(rects):
        if rows and rect.top() == rects[rows[-1][0]].top():
            rows[-1] = (rows[-1][0], index)
        else:
            rows.append((index, index))
    first, last = rows[-1]
    for row_first, row_last in rows:
        if point.y() <= max(rects[index].bottom() for index in range(row_first, row_last + 1)):
            first, last = row_first, row_last
            break
    for index in range(first, last + 1):
        if point.x() < rects[index].center().x():
            return index
    return last + 1


def indicator_rect(rects: Sequence[QRect], slot: int) -> QRect | None:
    """Barra vertical que marca la posición ``slot``; ``None`` si no hay miniaturas."""
    if not rects:
        return None
    if slot < len(rects):
        anchor = rects[slot]
        x = anchor.left() - INDICATOR_GAP_PX
    else:
        anchor = rects[-1]
        x = anchor.right() + INDICATOR_GAP_PX - INDICATOR_WIDTH_PX + 1
    return QRect(x, anchor.top(), INDICATOR_WIDTH_PX, anchor.height())


def block_slot_for_y(rects: Sequence[QRect], y: int) -> int:
    """Posición de inserción (0 a ``len(rects)``) entre bloques apilados verticalmente."""
    for index, rect in enumerate(rects):
        if y < rect.center().y():
            return index
    return len(rects)


def positions_in_rect(rects: Sequence[QRect], area: QRect) -> tuple[int, ...]:
    """Posiciones de las miniaturas que toca el recuadro de selección ``area``."""
    return tuple(index for index, rect in enumerate(rects) if rect.intersects(area))


def range_positions(anchor: int, position: int, count: int) -> tuple[int, ...]:
    """Posiciones contiguas entre ``anchor`` y ``position`` (ambas incluidas) dentro de ``count``."""
    low, high = sorted((anchor, position))
    return tuple(range(max(0, low), min(count - 1, high) + 1))


def compose_drag_pixmap(card: QPixmap) -> QPixmap:
    """Vista previa del arrastre de una página a partir de una captura (con su ``devicePixelRatio``).

    El lienzo se crea en píxeles físicos (lógico × dpr) con el mismo dpr que la captura y se
    pinta en coordenadas lógicas; así, al 125 %, 150 % o 200 % de Windows el tamaño lógico es el
    del widget y el punto de agarre coincide con el cursor.
    """
    dpr = card.devicePixelRatio()
    logical = card.deviceIndependentSize()
    canvas = QPixmap(max(1, round(logical.width() * dpr)), max(1, round(logical.height() * dpr)))
    canvas.setDevicePixelRatio(dpr)
    canvas.fill(Qt.GlobalColor.transparent)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setOpacity(DRAG_OPACITY)
    painter.setBrush(_card_bg())
    painter.setPen(QPen(_accent(), 1))
    painter.drawRoundedRect(QRectF(0.5, 0.5, logical.width() - 1, logical.height() - 1), 4, 4)
    painter.drawPixmap(QPoint(0, 0), card)
    painter.end()
    return canvas


def build_pages_drag_pixmap(card: QPixmap, count: int) -> QPixmap:
    """Una página: su tarjeta. Varias: pila compacta con insignia azul con ``count``, con la
    misma composición (y el mismo ``devicePixelRatio``) que el arrastre de archivos."""
    if count <= 1:
        return compose_drag_pixmap(card)
    return compose_stack_pixmap(card, count)


def pages_drag_hotspot(card_size: QSize, count: int, press: QPoint) -> QPoint:
    """Punto de agarre (píxeles lógicos): el clic dentro de la tarjeta frontal, que en la pila
    está desplazada para dejar sitio a la insignia."""
    return drag_layout(card_size, count).card.topLeft() + press


def _start_drag(
    source: QWidget, mime_type: str, payload: QByteArray, pixmap: QPixmap, hotspot: QPoint
) -> None:
    mime = QMimeData()
    mime.setData(mime_type, payload)
    # El arrastre cuelga de la ventana (que sigue viva) y no del widget de origen: la vista
    # previa reconstruye los widgets al soltar y el origen puede destruirse.
    drag = QDrag(source.window())
    drag.setMimeData(mime)
    drag.setPixmap(pixmap)
    drag.setHotSpot(hotspot)  # píxeles lógicos, en el mismo sistema que la captura
    drag.exec(Qt.DropAction.MoveAction)


def _set_drop_target(widget: QWidget, active: bool) -> None:
    """Propiedad ``dropTarget`` para el estilo QSS."""
    if bool(widget.property("dropTarget")) != active:
        widget.setProperty("dropTarget", active)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


class _DragSource(QWidget):
    """Base: inicia un arrastre al mover el ratón más allá de la distancia del sistema."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._press: QPoint | None = None
        self._can_drag = False

    def set_draggable(self, draggable: bool) -> None:
        self._can_drag = draggable
        self.setCursor(Qt.CursorShape.OpenHandCursor if draggable else Qt.CursorShape.ArrowCursor)

    def is_draggable(self) -> bool:
        return self._can_drag

    def begin_drag(self, press: QPoint) -> None:
        raise NotImplementedError

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._can_drag and event.button() == Qt.MouseButton.LeftButton:
            self._press = event.position().toPoint()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        press = self._press
        if (
            press is not None
            and event.buttons() & Qt.MouseButton.LeftButton
            and (event.position().toPoint() - press).manhattanLength() >= QApplication.startDragDistance()
        ):
            self._press = None
            self.begin_drag(press)  # no se toca ``self`` después: puede destruirse al soltar
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._press = None
        super().mouseReleaseEvent(event)


class PageThumb(_DragSource):
    """Miniatura de una página con su número original debajo."""

    pressed = Signal(int, int, object)  # (bloque, posición, modificadores) al pulsar
    clicked = Signal(int, int, object)  # igual, al soltar sin haber arrastrado
    drag_started = Signal(int, int, QPoint)  # (bloque, posición, punto pulsado en la miniatura)

    def __init__(
        self,
        block: int,
        position: int,
        page: int,
        caption: str,
        image_size: tuple[int, int],
        box_size: tuple[int, int],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.block = block
        self.position = position
        self.page = page
        self._selected = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self.image_label = QLabel()
        self.image_label.setObjectName("previewThumb")
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setFixedSize(*image_size)
        self.caption_label = QLabel(caption)
        self.caption_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.caption_label.setObjectName("hintText")
        layout.addWidget(self.image_label)
        layout.addWidget(self.caption_label)
        self.setFixedSize(*box_size)

    def has_pixmap(self) -> bool:
        return not self.image_label.pixmap().isNull()

    def is_selected(self) -> bool:
        return self._selected

    def set_selected(self, selected: bool) -> None:
        """Marca la miniatura como elegida (propiedad ``selected`` para el estilo QSS)."""
        if selected != self._selected:
            self._selected = selected
            self.image_label.setProperty("selected", selected)
            style = self.image_label.style()
            style.unpolish(self.image_label)
            style.polish(self.image_label)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self.is_draggable() and event.button() == Qt.MouseButton.LeftButton:
            self.pressed.emit(self.block, self.position, event.modifiers())
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        was_click = self._press is not None and event.button() == Qt.MouseButton.LeftButton
        super().mouseReleaseEvent(event)
        if was_click:
            self.clicked.emit(self.block, self.position, event.modifiers())

    def begin_drag(self, press: QPoint) -> None:
        self.drag_started.emit(self.block, self.position, press)


class BlockHeader(_DragSource):
    """Título del bloque, con botones ↑ / ↓ cuando los bloques se pueden reordenar."""

    move_requested = Signal(int, int)  # (bloque, desplazamiento -1 o +1)

    def __init__(
        self,
        block: int,
        title: str,
        *,
        movable: bool,
        is_first: bool,
        is_last: bool,
        up: tuple[str, str] = ("", ""),
        down: tuple[str, str] = ("", ""),
        drag_tooltip: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.block = block
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self.title_label = QLabel(title)
        layout.addWidget(self.title_label, 1)
        self.up_button: QToolButton | None = None
        self.down_button: QToolButton | None = None
        if movable:
            self.up_button = self._make_button(up, -1, enabled=not is_first)
            self.down_button = self._make_button(down, +1, enabled=not is_last)
            layout.addWidget(self.up_button)
            layout.addWidget(self.down_button)
            self.set_draggable(not (is_first and is_last))
            if self.is_draggable():
                self.setToolTip(drag_tooltip)

    def _make_button(self, text: tuple[str, str], delta: int, *, enabled: bool) -> QToolButton:
        glyph, tooltip = text
        button = QToolButton()
        button.setObjectName("previewMoveButton")
        button.setText(glyph)
        button.setToolTip(tooltip)
        button.setAccessibleName(tooltip)
        button.setAutoRaise(True)
        button.setEnabled(enabled)
        button.setCursor(Qt.CursorShape.ArrowCursor)
        button.clicked.connect(lambda: self.move_requested.emit(self.block, delta))
        return button

    def begin_drag(self, press: QPoint) -> None:
        card = self.grab()
        _start_drag(
            self, BLOCK_DRAG_MIME, encode_block_payload(self.block), compose_drag_pixmap(card), press
        )


def columns_for_width(available_width: int, item_width: int, spacing: int, *, minimum: int = 1) -> int:
    """Cuántas miniaturas de ancho ``item_width`` caben en ``available_width`` con ``spacing`` entre
    ellas: ``(ancho + espacio) // (miniatura + espacio)``, nunca menos de ``minimum``."""
    step = item_width + spacing
    if step <= 0:
        return minimum
    return max(minimum, (available_width + spacing) // step)


class BlockFrame(QFrame):
    """Tarjeta de un bloque: cabecera, cuadrícula de miniaturas y barra de inserción.

    Pulsar y arrastrar desde su espacio vacío dibuja un recuadro de selección.
    """

    band_started = Signal(int, bool)  # (bloque, ¿se suma a la selección? con Ctrl)
    band_changed = Signal(int, object)  # (bloque, posiciones tocadas por el recuadro)
    background_clicked = Signal(int, bool)  # clic sin arrastre en el espacio vacío

    def __init__(
        self,
        object_name: str,
        header: BlockHeader,
        block: int = 0,
        parent: QWidget | None = None,
        *,
        comfortable: bool = False,
        columns: int = DEFAULT_GRID_COLUMNS,
    ) -> None:
        super().__init__(parent)
        self.setObjectName(object_name)
        self.header = header
        self.block = block
        self.thumbs: list[PageThumb] = []
        self._trailing: QWidget | None = None  # rótulo «+N más», siempre la última celda
        self._columns = max(1, columns)
        self._slot: int | None = None
        self._selectable = False
        self._band_origin: QPoint | None = None
        self._band_additive = False
        self._band: QRubberBand | None = None
        layout = QVBoxLayout(self)
        spacing = GRID_SPACING_PX if comfortable else 8
        if comfortable:
            layout.setContentsMargins(*FRAME_MARGINS_PX)
            layout.setSpacing(spacing)
        layout.addWidget(header)
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(spacing)
        self.grid.setVerticalSpacing(spacing)
        layout.addWidget(self.grid_host)
        layout.addStretch(1)  # si la tarjeta crece, el vacío queda debajo de las miniaturas
        self.grid.setColumnStretch(self._columns, 1)  # el sobrante va a la derecha, sin estirar

    @property
    def columns(self) -> int:
        """Columnas con las que está colocada la cuadrícula ahora."""
        return self._columns

    def _cells(self) -> list[QWidget]:
        cells: list[QWidget] = list(self.thumbs)
        if self._trailing is not None:
            cells.append(self._trailing)
        return cells

    def _place(self, widget: QWidget, index: int) -> None:
        self.grid.addWidget(widget, index // self._columns, index % self._columns)

    def add_thumb(self, thumb: PageThumb, row: int | None = None, column: int | None = None) -> None:
        """Añade una miniatura. Sin ``row`` y ``column`` ocupa la siguiente celda libre."""
        self.thumbs.append(thumb)
        if row is not None and column is not None:
            self.grid.addWidget(thumb, row, column)
        elif self._trailing is None:
            self._place(thumb, len(self.thumbs) - 1)
        else:
            self._reflow()  # el rótulo «+N más» sigue siendo la última celda

    def set_trailing_widget(self, widget: QWidget) -> None:
        """Rótulo que va después de las miniaturas (resumen «+N más»)."""
        self._trailing = widget
        self._place(widget, len(self.thumbs))

    def relayout_grid(self, columns: int) -> None:
        """Recoloca las miniaturas y el rótulo final en ``columns`` columnas sin destruir nada
        (conservan su imagen y su estado de selección). No hace nada si el número no cambió."""
        columns = max(1, columns)
        if columns == self._columns:
            return
        self._columns = columns
        self._reflow()

    def _reflow(self) -> None:
        cells = self._cells()
        for widget in cells:
            self.grid.removeWidget(widget)  # sale del layout, no se destruye
        for column in range(self.grid.columnCount()):
            self.grid.setColumnStretch(column, 0)
        for index, widget in enumerate(cells):
            self._place(widget, index)
        self.grid.setColumnStretch(self._columns, 1)
        self.grid.invalidate()
        self.updateGeometry()
        self.update()  # la barra de inserción depende de la posición de las miniaturas

    def set_selectable(self, selectable: bool) -> None:
        self._selectable = selectable

    def thumb_rects(self) -> list[QRect]:
        """Rectángulos de las miniaturas en coordenadas de la tarjeta."""
        return [QRect(thumb.mapTo(self, QPoint(0, 0)), thumb.size()) for thumb in self.thumbs]

    def slot_at(self, point: QPoint) -> int:
        return slot_for_point(self.thumb_rects(), point)

    def set_drop_slot(self, slot: int | None) -> None:
        if slot != self._slot:
            self._slot = slot
            self.update()

    def drop_slot(self) -> int | None:
        return self._slot

    def set_drop_target(self, active: bool) -> None:
        """Resalta la tarjeta como destino (propiedad ``dropTarget`` para el estilo QSS)."""
        _set_drop_target(self, active)

    # -- recuadro de selección --------------------------------------------------------------
    def mousePressEvent(self, event: QMouseEvent) -> None:
        point = event.position().toPoint()
        if (
            self._selectable
            and event.button() == Qt.MouseButton.LeftButton
            and not self.header.geometry().contains(point)
        ):
            self._band_origin = point
            self._band_additive = bool(event.modifiers() & _CTRL)
            self.band_started.emit(self.block, self._band_additive)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        origin = self._band_origin
        if origin is None:
            super().mouseMoveEvent(event)
            return
        point = event.position().toPoint()
        if self._band is None and (point - origin).manhattanLength() < QApplication.startDragDistance():
            return
        if self._band is None:
            self._band = QRubberBand(QRubberBand.Shape.Rectangle, self)
        area = QRect(origin, point).normalized().intersected(self.rect())
        self._band.setGeometry(area)
        self._band.show()
        self.band_changed.emit(self.block, positions_in_rect(self.thumb_rects(), area))

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._band_origin is None:
            super().mouseReleaseEvent(event)
            return
        if self._band is None:
            self.background_clicked.emit(self.block, self._band_additive)
        else:
            self._band.hide()
            self._band.deleteLater()
            self._band = None
        self._band_origin = None

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        if self._slot is None:
            return
        bar = indicator_rect(self.thumb_rects(), self._slot)
        if bar is None:
            return
        painter = QPainter(self)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_accent())
        painter.drawRoundedRect(QRectF(bar), 1.5, 1.5)
        painter.end()


class NewBlockZone(QFrame):
    """Zona discreta al final de la lista: soltar páginas aquí crea un PDF nuevo."""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("previewNewBlockZone")
        layout = QVBoxLayout(self)
        self.label = QLabel(text)
        self.label.setObjectName("previewNewBlockText")
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.label)

    def set_drop_target(self, active: bool) -> None:
        _set_drop_target(self, active)


class _Target(NamedTuple):
    """Destino de un arrastre. ``kind``: ``page`` (``index`` = tarjeta, ``slot`` = posición
    dentro de ella), ``new`` (zona de PDF nuevo) o ``block`` (``slot`` = posición entre
    tarjetas). ``source`` es el bloque de origen y ``positions`` las páginas arrastradas."""

    kind: str
    source: int
    positions: tuple[int, ...]
    frame: int
    slot: int


class BlocksContainer(QWidget):
    """Contenedor de las tarjetas, único destino de arrastre y dueño de la selección.

    ``pages_dropped(origen, posiciones, bloque_destino, insertar_antes)``,
    ``new_block_dropped(origen, posiciones)`` y ``block_dropped(bloque, insertar_antes)`` solo
    informan; quien los recibe decide.
    """

    pages_dropped = Signal(int, object, int, int)
    new_block_dropped = Signal(int, object)
    block_dropped = Signal(int, int)
    selection_changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.frames: list[BlockFrame] = []
        self.new_zone: NewBlockZone | None = None
        self.autoscroll: Callable[[int], None] | None = None
        self._block_slot: int | None = None
        self._sel_block: int | None = None
        self._sel: tuple[int, ...] = ()
        self._anchor: int | None = None
        self._band_base: frozenset[int] = frozenset()

    def set_reorder_enabled(self, enabled: bool) -> None:
        self.setAcceptDrops(enabled)

    def set_frames(self, frames: Sequence[BlockFrame], selectable: bool = False) -> None:
        """Usa las tarjetas nuevas (las anteriores se destruyen) y limpia la selección."""
        self.frames = list(frames)
        self._sel_block, self._sel, self._anchor = None, (), None
        for frame in self.frames:
            frame.set_selectable(selectable)
            frame.band_started.connect(self._on_band_started)
            frame.band_changed.connect(self._on_band_changed)
            frame.background_clicked.connect(self._on_background_clicked)
            for thumb in frame.thumbs:
                thumb.pressed.connect(self._on_thumb_pressed)
                thumb.clicked.connect(self._on_thumb_clicked)
                thumb.drag_started.connect(self._begin_page_drag)
        self.selection_changed.emit()

    # -- selección (siempre dentro de un solo bloque) -------------------------------------------
    def selection(self) -> tuple[int, tuple[int, ...]] | None:
        """``(bloque, posiciones ordenadas)`` de las páginas elegidas, o ``None``."""
        if self._sel_block is None or not self._sel:
            return None
        return self._sel_block, self._sel

    def clear_selection(self) -> None:
        self.select(None, ())

    def select(self, block: int | None, positions: Sequence[int], anchor: int | None = None) -> None:
        """Elige ``positions`` de ``block``; elegir en otro bloque limpia la selección anterior."""
        count = len(self.frames[block].thumbs) if block is not None and block < len(self.frames) else 0
        chosen = tuple(sorted({p for p in positions if 0 <= p < count}))
        self._sel_block = block if chosen else None
        self._sel = chosen
        if anchor is not None:
            self._anchor = anchor
        elif not chosen:
            self._anchor = None
        marked = set(chosen)
        for index, frame in enumerate(self.frames):
            for position, thumb in enumerate(frame.thumbs):
                thumb.set_selected(index == self._sel_block and position in marked)
        self.selection_changed.emit()

    def _on_thumb_pressed(self, block: int, position: int, modifiers: object) -> None:
        mods = Qt.KeyboardModifier(modifiers) if not isinstance(modifiers, Qt.KeyboardModifier) else modifiers
        same = self._sel_block == block
        if mods & _SHIFT and same and self._anchor is not None:
            count = len(self.frames[block].thumbs)
            self.select(block, range_positions(self._anchor, position, count))
        elif mods & _CTRL:
            current = set(self._sel) if same else set()
            current.symmetric_difference_update({position})
            self.select(block, sorted(current), anchor=position)
        elif not (same and position in self._sel):
            self.select(block, [position], anchor=position)
        # Pulsar sin teclas una página ya elegida espera al soltar: puede ser un arrastre.

    def _on_thumb_clicked(self, block: int, position: int, modifiers: object) -> None:
        mods = Qt.KeyboardModifier(modifiers) if not isinstance(modifiers, Qt.KeyboardModifier) else modifiers
        if not mods & (_CTRL | _SHIFT) and self._sel_block == block and len(self._sel) > 1:
            self.select(block, [position], anchor=position)

    def _on_band_started(self, block: int, additive: bool) -> None:
        self._band_base = frozenset(self._sel) if additive and self._sel_block == block else frozenset()

    def _on_band_changed(self, block: int, positions: object) -> None:
        touched = set(positions) if isinstance(positions, tuple) else set()
        self.select(block, sorted(self._band_base | touched))

    def _on_background_clicked(self, block: int, additive: bool) -> None:
        if not additive:
            self.clear_selection()

    def drag_positions(self, block: int, position: int) -> tuple[int, ...]:
        """Páginas que viajan al arrastrar ``position``: toda la selección si la incluye."""
        if self._sel_block == block and position in self._sel:
            return self._sel
        return (position,)

    def _begin_page_drag(self, block: int, position: int, press: QPoint) -> None:
        positions = self.drag_positions(block, position)
        frame = self.frames[block]
        front = frame.thumbs[min(positions)]  # al frente, la primera por orden visual
        card = front.grab()
        count = len(positions)
        _start_drag(
            front,
            PAGE_DRAG_MIME,
            encode_page_payload(block, *positions),
            build_pages_drag_pixmap(card, count),
            pages_drag_hotspot(card.deviceIndependentSize().toSize(), count, press),
        )

    # -- geometría -------------------------------------------------------------------------
    def _frame_index_at(self, y: int) -> int | None:
        for index, frame in enumerate(self.frames):
            if y <= frame.geometry().bottom():
                return index
        return len(self.frames) - 1 if self.frames else None

    def _over_new_zone(self, y: int) -> bool:
        zone = self.new_zone
        return zone is not None and y >= zone.geometry().top() - BLOCK_GAP_PX // 2

    def block_slot_at(self, y: int) -> int:
        return block_slot_for_y([frame.geometry() for frame in self.frames], y)

    def _block_bar(self) -> QRect | None:
        slot = self._block_slot
        if slot is None or not self.frames:
            return None
        if slot < len(self.frames):
            y = self.frames[slot].geometry().top() - BLOCK_GAP_PX // 2 - INDICATOR_WIDTH_PX // 2
        else:
            y = self.frames[-1].geometry().bottom() + BLOCK_GAP_PX // 2 - INDICATOR_WIDTH_PX // 2
        return QRect(0, y, self.width(), INDICATOR_WIDTH_PX)

    # -- arrastre --------------------------------------------------------------------------
    def clear_indicators(self) -> None:
        for frame in self.frames:
            frame.set_drop_slot(None)
            frame.set_drop_target(False)
        if self.new_zone is not None:
            self.new_zone.set_drop_target(False)
        if self._block_slot is not None:
            self._block_slot = None
            self.update()

    def _target(self, mime: QMimeData, point: QPoint) -> _Target | None:
        if mime.hasFormat(PAGE_DRAG_MIME):
            payload = decode_pages_payload(mime.data(PAGE_DRAG_MIME))
            if payload is None or not self.frames:
                return None
            if self._over_new_zone(point.y()):
                return _Target("new", payload[0], payload[1], -1, -1)
            index = self._frame_index_at(point.y())
            if index is None:
                return None
            frame = self.frames[index]
            return _Target("page", payload[0], payload[1], index, frame.slot_at(frame.mapFrom(self, point)))
        if mime.hasFormat(BLOCK_DRAG_MIME):
            block = decode_block_payload(mime.data(BLOCK_DRAG_MIME))
            if block is None or not self.frames or self._over_new_zone(point.y()):
                return None  # la zona de PDF nuevo solo acepta páginas
            return _Target("block", block, (), -1, self.block_slot_at(point.y()))
        return None

    def _show_target(self, mime: QMimeData, point: QPoint) -> bool:
        target = self._target(mime, point)
        if target is None:
            self.clear_indicators()
            return False
        for position, frame in enumerate(self.frames):
            here = target.kind == "page" and position == target.frame
            frame.set_drop_slot(target.slot if here else None)
            frame.set_drop_target(here and position != target.source)
        if self.new_zone is not None:
            self.new_zone.set_drop_target(target.kind == "new")
        block_slot = target.slot if target.kind == "block" else None
        if self._block_slot != block_slot:
            self._block_slot = block_slot
            self.update()
        if self.autoscroll is not None:
            self.autoscroll(point.y())
        return True

    def _accept_or_ignore(self, event: QDragEnterEvent | QDragMoveEvent) -> None:
        if self._show_target(event.mimeData(), event.position().toPoint()):
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
        else:
            event.ignore()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        self._accept_or_ignore(event)

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        self._accept_or_ignore(event)

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self.clear_indicators()
        event.accept()

    def dropEvent(self, event: QDropEvent) -> None:
        target = self._target(event.mimeData(), event.position().toPoint())
        self.clear_indicators()
        if target is None:
            event.ignore()
            return
        if target.kind == "page":
            self.pages_dropped.emit(target.source, target.positions, target.frame, target.slot)
        elif target.kind == "new":
            self.new_block_dropped.emit(target.source, target.positions)
        else:
            self.block_dropped.emit(target.source, target.slot)
        event.setDropAction(Qt.DropAction.MoveAction)
        event.accept()

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        bar = self._block_bar()
        if bar is None:
            return
        painter = QPainter(self)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_accent())
        painter.drawRoundedRect(QRectF(bar), 1.5, 1.5)
        painter.end()
