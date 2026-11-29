"""Piezas visuales para reordenar páginas y bloques arrastrando (vista previa de Cortar y Extraer).

- ``PageThumb``: miniatura arrastrable con el número de página original debajo.
- ``BlockHeader``: cabecera de un bloque (un PDF de salida); se arrastra para reordenar los
  bloques y ofrece los botones ↑ / ↓ como alternativa precisa.
- ``BlockFrame``: tarjeta de un bloque con su cabecera y su cuadrícula de miniaturas; dibuja
  la barra de inserción y se resalta cuando es el destino de una página de otro bloque.
- ``BlocksContainer``: único destino de los arrastres. Distingue el arrastre de una página
  (``PAGE_DRAG_MIME``) del de un bloque (``BLOCK_DRAG_MIME``) para que nunca se confundan, y
  avisa del resultado con señales; no modifica ningún dato.

Las cargas de arrastre solo contienen números enteros (bloque y posición): nunca rutas ni
contenido. La vista previa del arrastre se compone con el ``devicePixelRatio`` de la captura y
se mide en píxeles lógicos, igual que en ``reorderable_file_list``.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Final

from PySide6.QtCore import QByteArray, QMimeData, QPoint, QRect, QRectF, Qt, Signal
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
    QToolButton,
    QVBoxLayout,
    QWidget,
)

PAGE_DRAG_MIME: Final = "application/x-foliopdf-page"
BLOCK_DRAG_MIME: Final = "application/x-foliopdf-block"

INDICATOR_WIDTH_PX: Final = 3
INDICATOR_GAP_PX: Final = 5
BLOCK_GAP_PX: Final = 10
DRAG_OPACITY: Final = 0.9
AUTOSCROLL_MARGIN_PX: Final = 28
AUTOSCROLL_STEP_PX: Final = 18
_ACCENT: Final = QColor("#1D4ED8")
_CARD_BG: Final = QColor("#FFFFFF")


# -- Cargas de arrastre y geometría (funciones puras) ----------------------------------------


def _raw(data: QByteArray | bytes) -> bytes:
    return bytes(data.data()) if isinstance(data, QByteArray) else data


def encode_page_payload(block: int, position: int) -> QByteArray:
    return QByteArray(f"{block},{position}".encode("ascii"))


def decode_page_payload(data: QByteArray | bytes) -> tuple[int, int] | None:
    """``(bloque, posición)`` o ``None`` si la carga no es válida (nunca lanza)."""
    parts = _raw(data).split(b",")
    if len(parts) != 2 or not all(part.isdigit() for part in parts):
        return None
    return int(parts[0]), int(parts[1])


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


def compose_drag_pixmap(card: QPixmap) -> QPixmap:
    """Vista previa del arrastre a partir de una captura (con su ``devicePixelRatio``).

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
    painter.setBrush(_CARD_BG)
    painter.setPen(QPen(_ACCENT, 1))
    painter.drawRoundedRect(QRectF(0.5, 0.5, logical.width() - 1, logical.height() - 1), 4, 4)
    painter.drawPixmap(QPoint(0, 0), card)
    painter.end()
    return canvas


def _start_drag(source: QWidget, mime_type: str, payload: QByteArray, press: QPoint, card: QPixmap) -> None:
    mime = QMimeData()
    mime.setData(mime_type, payload)
    # El arrastre cuelga de la ventana (que sigue viva) y no del widget de origen: la vista
    # previa reconstruye los widgets al soltar y el origen puede destruirse.
    drag = QDrag(source.window())
    drag.setMimeData(mime)
    drag.setPixmap(compose_drag_pixmap(card))
    drag.setHotSpot(press)  # píxeles lógicos, en el mismo sistema que la captura
    drag.exec(Qt.DropAction.MoveAction)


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

    def begin_drag(self, press: QPoint) -> None:
        _start_drag(
            self, PAGE_DRAG_MIME, encode_page_payload(self.block, self.position), press, self.grab()
        )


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
        _start_drag(self, BLOCK_DRAG_MIME, encode_block_payload(self.block), press, self.grab())


class BlockFrame(QFrame):
    """Tarjeta de un bloque: cabecera, cuadrícula de miniaturas y barra de inserción."""

    def __init__(self, object_name: str, header: BlockHeader, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(object_name)
        self.header = header
        self.thumbs: list[PageThumb] = []
        self._slot: int | None = None
        layout = QVBoxLayout(self)
        layout.addWidget(header)
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(8)
        layout.addWidget(self.grid_host)

    def add_thumb(self, thumb: PageThumb, row: int, column: int) -> None:
        self.thumbs.append(thumb)
        self.grid.addWidget(thumb, row, column)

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
        if bool(self.property("dropTarget")) != active:
            self.setProperty("dropTarget", active)
            self.style().unpolish(self)
            self.style().polish(self)

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        if self._slot is None:
            return
        bar = indicator_rect(self.thumb_rects(), self._slot)
        if bar is None:
            return
        painter = QPainter(self)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_ACCENT)
        painter.drawRoundedRect(QRectF(bar), 1.5, 1.5)
        painter.end()


class BlocksContainer(QWidget):
    """Contenedor de las tarjetas y único destino de arrastre.

    ``page_dropped(bloque_origen, posición, bloque_destino, insertar_antes)`` y
    ``block_dropped(bloque, insertar_antes)`` solo informan; quien los recibe decide.
    """

    page_dropped = Signal(int, int, int, int)
    block_dropped = Signal(int, int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.frames: list[BlockFrame] = []
        self.autoscroll: Callable[[int], None] | None = None
        self._block_slot: int | None = None

    def set_reorder_enabled(self, enabled: bool) -> None:
        self.setAcceptDrops(enabled)

    # -- geometría -------------------------------------------------------------------------
    def _frame_index_at(self, y: int) -> int | None:
        for index, frame in enumerate(self.frames):
            if y <= frame.geometry().bottom():
                return index
        return len(self.frames) - 1 if self.frames else None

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
        if self._block_slot is not None:
            self._block_slot = None
            self.update()

    def _target(self, mime: QMimeData, point: QPoint) -> tuple[int, int, int] | tuple[int, int] | None:
        """``(origen, bloque, posición)`` para una página; ``(origen, posición)`` para un bloque."""
        if mime.hasFormat(PAGE_DRAG_MIME):
            payload = decode_page_payload(mime.data(PAGE_DRAG_MIME))
            index = self._frame_index_at(point.y())
            if payload is None or index is None:
                return None
            frame = self.frames[index]
            return payload[0], index, frame.slot_at(frame.mapFrom(self, point))
        if mime.hasFormat(BLOCK_DRAG_MIME):
            block = decode_block_payload(mime.data(BLOCK_DRAG_MIME))
            if block is None or not self.frames:
                return None
            return block, self.block_slot_at(point.y())
        return None

    def _show_target(self, mime: QMimeData, point: QPoint) -> bool:
        target = self._target(mime, point)
        if target is None:
            self.clear_indicators()
            return False
        if len(target) == 3:
            source, index, slot = target
            for position, frame in enumerate(self.frames):
                frame.set_drop_slot(slot if position == index else None)
                frame.set_drop_target(position == index and position != source)
            if self._block_slot is not None:
                self._block_slot = None
                self.update()
        else:
            for frame in self.frames:
                frame.set_drop_slot(None)
                frame.set_drop_target(False)
            if self._block_slot != target[1]:
                self._block_slot = target[1]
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
        if len(target) == 3:
            source = decode_page_payload(event.mimeData().data(PAGE_DRAG_MIME))
            if source is None:
                event.ignore()
                return
            self.page_dropped.emit(source[0], source[1], target[1], target[2])
        else:
            self.block_dropped.emit(target[0], target[1])
        event.setDropAction(Qt.DropAction.MoveAction)
        event.accept()

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        bar = self._block_bar()
        if bar is None:
            return
        painter = QPainter(self)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_ACCENT)
        painter.drawRoundedRect(QRectF(bar), 1.5, 1.5)
        painter.end()
