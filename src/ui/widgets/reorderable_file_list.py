"""Lista de archivos reordenable con arrastrar y soltar, con límites de cantidad.

En modo tarjetas cada archivo se dibuja con su icono (o miniatura) arriba, un número de orden
bien visible y el nombre debajo. El número sale de la posición en la lista, así que se
actualiza solo al reordenar.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from PySide6.QtCore import (
    QItemSelectionModel,
    QMimeData,
    QModelIndex,
    QPersistentModelIndex,
    QPoint,
    QRect,
    QRectF,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QDrag,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QIcon,
    QKeyEvent,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QListView,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QWidget,
)

from domain.operations import move_block, move_item
from ui.styles.loader import current_tokens

PATH_ROLE: Final = Qt.ItemDataRole.UserRole
_DELETE_KEYS: Final = (Qt.Key.Key_Delete, Qt.Key.Key_Backspace)
DRAG_MIME: Final = "application/x-foliopdf-rows"
STACK_OFFSET_PX: Final = 5
DRAG_BADGE_PX: Final = 24



def _card_bg() -> QColor:
    return QColor(current_tokens().surface)


def _card_border() -> QColor:
    return QColor(current_tokens().border)


def _card_hover() -> QColor:
    return QColor(current_tokens().ribbon_bg)


def _accent() -> QColor:
    return QColor(current_tokens().accent)


def _text() -> QColor:
    return QColor(current_tokens().text_primary)


def _badge_text() -> QColor:
    return QColor(current_tokens().on_accent)



@dataclass(frozen=True)
class CardStyle:
    """Medidas de una tarjeta, en píxeles."""

    width: int
    height: int
    icon: QSize
    wrapping: bool  # False: una fila con desplazamiento horizontal; True: cuadrícula


class CardDelegate(QStyledItemDelegate):
    """Dibuja icono o miniatura, número de orden (fila + 1) y nombre recortado al centro."""

    def __init__(self, style: CardStyle, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._style = style

    def sizeHint(
        self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex
    ) -> QSize:
        return QSize(self._style.width, self._style.height)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect: QRect = option.rect.adjusted(4, 4, -4, -4)
        state = option.state
        selected = bool(state & QStyle.StateFlag.State_Selected)
        hovered = bool(state & QStyle.StateFlag.State_MouseOver)
        painter.setPen(QPen(_accent() if selected else _card_border(), 2 if selected else 1))
        painter.setBrush(_card_hover() if hovered and not selected else _card_bg())
        painter.drawRoundedRect(QRectF(rect), 6, 6)

        icon_size = self._style.icon
        name_height = option.fontMetrics.height() + 4
        icon_area = QRect(rect.left(), rect.top() + 6, rect.width(), rect.height() - name_height - 10)
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        if isinstance(icon, QIcon) and not icon.isNull():
            pixmap = icon.pixmap(icon_size)
            target = pixmap.size()
            target.scale(
                min(icon_size.width(), icon_area.width()),
                min(icon_size.height(), icon_area.height()),
                Qt.AspectRatioMode.KeepAspectRatio,
            )
            x = icon_area.left() + (icon_area.width() - target.width()) // 2
            y = icon_area.top() + (icon_area.height() - target.height()) // 2
            painter.drawPixmap(QRect(x, y, target.width(), target.height()), pixmap)

        # Número de orden en una insignia redonda, arriba a la izquierda.
        number = str(index.row() + 1)
        badge = QRect(rect.left() + 5, rect.top() + 5, max(20, 10 + 7 * len(number)), 20)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_accent())
        painter.drawRoundedRect(QRectF(badge), 10, 10)
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(_badge_text())
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, number)

        font.setBold(False)
        painter.setFont(font)
        painter.setPen(_accent() if selected else _text())
        name_rect = QRect(rect.left() + 6, rect.bottom() - name_height - 2, rect.width() - 12, name_height)
        name = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        elided = option.fontMetrics.elidedText(
            name, Qt.TextElideMode.ElideMiddle, name_rect.width()
        )
        painter.drawText(name_rect, Qt.AlignmentFlag.AlignCenter, elided)
        painter.restore()


@dataclass(frozen=True)
class DragLayout:
    """Geometría de la vista previa del arrastre, en píxeles lógicos.

    Todo comparte un único sistema de coordenadas: la tarjeta frontal, las capas traseras (unos
    px detrás), la insignia con N (centrada en la esquina superior derecha visible de la tarjeta
    frontal) y el hotspot (centro de la tarjeta frontal, bajo el cursor).
    """

    canvas: QSize
    card: QRect
    layers: tuple[QRect, ...]
    badge: QRect | None
    hotspot: QPoint


_CARD_INSET: Final = 4  # margen que deja ``CardDelegate`` alrededor del borde de la tarjeta


def drag_layout(card: QSize, count: int) -> DragLayout:
    """Geometría para ``count`` elementos con una tarjeta de tamaño lógico ``card``."""
    if count <= 1:
        rect = QRect(QPoint(0, 0), card)
        return DragLayout(card, rect, (), None, rect.center())
    half = DRAG_BADGE_PX // 2
    front = QRect(0, half, card.width(), card.height())
    depth = min(count, 3) - 1
    layers = tuple(
        front.translated(STACK_OFFSET_PX * layer, STACK_OFFSET_PX * layer)
        for layer in range(depth, 0, -1)  # de la más lejana a la más cercana
    )
    corner = QPoint(front.right() - _CARD_INSET + 1, front.top() + _CARD_INSET)
    badge = QRect(corner.x() - half, corner.y() - half, DRAG_BADGE_PX, DRAG_BADGE_PX)
    right = max(front.right() + STACK_OFFSET_PX * depth, badge.right())
    bottom = front.bottom() + STACK_OFFSET_PX * depth
    canvas = QSize(right + 1, bottom + 1)
    return DragLayout(canvas, front, layers, badge, front.center())


def _logical_size(pixmap: QPixmap) -> QSize:
    return pixmap.deviceIndependentSize().toSize()


def compose_drag_pixmap(card: QPixmap, count: int) -> QPixmap:
    """Vista previa del arrastre a partir de la tarjeta capturada (con su ``devicePixelRatio``).

    El lienzo se crea en píxeles físicos (lógico × dpr) con el mismo dpr que la tarjeta y se
    pinta en coordenadas lógicas, así al 125 %, 150 % o 200 % la tarjeta frontal, la pila y la
    insignia quedan en su sitio (antes la tarjeta salía más pequeña y la insignia flotaba lejos).
    """
    if count <= 1:
        return card
    dpr = card.devicePixelRatio()
    layout = drag_layout(_logical_size(card), count)
    canvas = QPixmap(
        max(1, round(layout.canvas.width() * dpr)), max(1, round(layout.canvas.height() * dpr))
    )
    canvas.setDevicePixelRatio(dpr)
    canvas.fill(Qt.GlobalColor.transparent)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setOpacity(0.92)
    painter.setPen(QPen(_card_border(), 1))
    painter.setBrush(_card_bg())
    for rect in layout.layers:
        inset = _CARD_INSET
        painter.drawRoundedRect(QRectF(rect.adjusted(inset, inset, -inset, -inset)), 6, 6)
    painter.drawPixmap(layout.card, card)  # destino lógico: respeta el dpr de la tarjeta
    painter.setOpacity(1.0)
    if layout.badge is not None:
        painter.setPen(QPen(_badge_text(), 2))
        painter.setBrush(_accent())
        painter.drawEllipse(QRectF(layout.badge).adjusted(1, 1, -1, -1))
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(layout.badge, Qt.AlignmentFlag.AlignCenter, str(count))
    painter.end()
    return canvas

class ReorderableFileList(QListWidget):
    """El orden de la lista es el orden de la operación.

    Reordenar arrastrando usa ``domain.operations.move_item``. También acepta archivos
    soltados desde el Explorador, filtrados por extensión y limitados a ``max_items``.
    """

    order_changed = Signal()
    items_omitted = Signal(int)  # cuántos archivos no entraron por superar el máximo

    def __init__(
        self,
        suffixes: frozenset[str],
        min_items: int,
        max_items: int,
        parent: QWidget | None = None,
        *,
        cards: CardStyle | None = None,
    ) -> None:
        super().__init__(parent)
        self._suffixes = suffixes
        self.min_items = min_items
        self.max_items = max_items
        self._cards = cards
        self._drag_rows: list[int] = []
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        if cards is not None:
            self._configure_cards(cards)

    def _configure_cards(self, cards: CardStyle) -> None:
        self.setObjectName("fileCards")
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(cards.wrapping)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Snap)
        self.setUniformItemSizes(True)
        self.setSpacing(2)
        self.setGridSize(QSize(cards.width + 4, cards.height + 4))
        self.setIconSize(cards.icon)
        self.setMouseTracking(True)
        self.setItemDelegate(CardDelegate(cards, self))
        if not cards.wrapping:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)

    # -- contenido --------------------------------------------------------------------------

    def paths(self) -> list[Path]:
        """Archivos en el orden exacto en que aparecen."""
        return [Path(str(self.item(row).data(PATH_ROLE))) for row in range(self.count())]

    def has_enough(self) -> bool:
        return self.count() >= self.min_items

    def icon_for(self, path: Path) -> QIcon | None:
        """Icono inicial de un archivo (las subclases lo personalizan)."""
        return None

    def on_item_added(self, item: QListWidgetItem, path: Path) -> None:
        """Gancho para las subclases (por ejemplo, para cargar una miniatura)."""

    def add_paths(self, paths: Iterable[Path]) -> int:
        """Agrega al final los archivos con extensión admitida hasta el máximo.

        Devuelve cuántos se agregaron y emite ``items_omitted`` si alguno no cupo.
        """
        added = 0
        omitted = 0
        for path in paths:
            if path.suffix.lower() not in self._suffixes:
                continue
            if self.count() >= self.max_items:
                omitted += 1
                continue
            item = QListWidgetItem(path.name)
            item.setData(PATH_ROLE, str(path))
            item.setToolTip(str(path))
            icon = self.icon_for(path)
            if icon is not None:
                item.setIcon(icon)
            self.addItem(item)
            self.on_item_added(item, path)
            added += 1
        if omitted:
            self.items_omitted.emit(omitted)
        if added:
            self.order_changed.emit()
        return added

    def remove_selected(self) -> int:
        """Quita todos los elementos seleccionados (1 o varios). Devuelve cuántos quitó."""
        rows = sorted((self.row(item) for item in self.selectedItems()), reverse=True)
        for row in rows:
            self.takeItem(row)
        if rows:
            self.viewport().update()
            self.order_changed.emit()
        return len(rows)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Supr y Retroceso quitan de la cola los elementos seleccionados (no borran archivos)."""
        if event.key() in _DELETE_KEYS:
            self.remove_selected()
            event.accept()
            return
        super().keyPressEvent(event)

    def clear_items(self) -> None:
        self.clear()
        self.order_changed.emit()

    def move_to(self, from_row: int, to_row: int) -> None:
        """Mueve el elemento de ``from_row`` para que quede en ``to_row`` (``move_item``).

        Se reutilizan los mismos elementos, así se conservan iconos y miniaturas.
        """
        if from_row == to_row:
            return
        items = [self.item(row) for row in range(self.count())]
        ordered = move_item(items, from_row, to_row)
        self.blockSignals(True)
        while self.count():
            self.takeItem(0)
        for item in ordered:
            self.addItem(item)
        self.setCurrentRow(to_row)
        self.blockSignals(False)
        self.viewport().update()
        self.order_changed.emit()

    def move_rows(self, rows: Sequence[int], insert_before: int) -> None:
        """Mueve juntos los elementos de ``rows`` a la posición ``insert_before`` (de la lista
        original), conservando su orden relativo (``domain.operations.move_block``). Los
        elementos movidos quedan seleccionados y se renumeran las insignias."""
        chosen = sorted({row for row in rows if 0 <= row < self.count()})
        if not chosen:
            return
        items = [self.item(row) for row in range(self.count())]
        moved = [items[row] for row in chosen]
        ordered = move_block(items, chosen, max(0, min(insert_before, len(items))))
        if ordered == items:
            return
        self.blockSignals(True)
        while self.count():
            self.takeItem(0)
        for item in ordered:
            self.addItem(item)
        self.clearSelection()
        for item in moved:
            item.setSelected(True)
        self.setCurrentItem(moved[0], QItemSelectionModel.SelectionFlag.NoUpdate)
        self.blockSignals(False)
        self.viewport().update()
        self.itemSelectionChanged.emit()
        self.order_changed.emit()

    # -- arrastrar y soltar --------------------------------------------------------------------
    def drag_rows(self) -> list[int]:
        """Filas que viajan en un arrastre: la selección (o, si no hay, la fila actual)."""
        rows = sorted(self.row(item) for item in self.selectedItems())
        if not rows and self.currentRow() >= 0:
            rows = [self.currentRow()]
        return rows

    def build_drag_pixmap(self, rows: Sequence[int]) -> QPixmap:
        """Vista previa compacta del arrastre: una tarjeta, o varias apiladas con un número.

        Con una sola fila es la tarjeta tal cual. Con N > 1 se dibuja la primera tarjeta
        seleccionada (menor índice) sobre
        dos capas desplazadas y una insignia circular azul con N; así no aparecen huecos entre
        tarjetas separadas aunque la selección no sea contigua.
        """
        count = len(rows)
        if count == 0:
            return QPixmap()
        # Al frente va siempre el primero de la selección según el orden de la lista, aunque
        # el arrastre empiece desde otra tarjeta: así la pila coincide con el bloque que cae.
        main_row = min(rows)
        card = self.viewport().grab(self.visualRect(self.indexFromItem(self.item(main_row))))
        return compose_drag_pixmap(card, count)

    def startDrag(self, supportedActions: Qt.DropAction) -> None:
        rows = self.drag_rows()
        if not rows:
            return
        self._drag_rows = rows
        pixmap = self.build_drag_pixmap(rows)
        mime = QMimeData()
        mime.setData(DRAG_MIME, b",".join(str(row).encode() for row in rows))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(pixmap)
        # El hotspot va en píxeles lógicos (independientes del escalado de Windows), en el centro
        # de la tarjeta frontal.
        card = self.visualRect(self.indexFromItem(self.item(min(rows)))).size()
        drag.setHotSpot(drag_layout(card, len(rows)).hotspot)
        drag.exec(Qt.DropAction.MoveAction)
        self._drag_rows = []

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls() or event.source() is self:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if event.mimeData().hasUrls() or event.source() is self:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        if event.source() is self:
            self._drop_internal(event)
            return
        mime = event.mimeData()
        if mime.hasUrls():
            event.acceptProposedAction()
            self.add_paths(Path(url.toLocalFile()) for url in mime.urls() if url.isLocalFile())
        else:
            event.ignore()

    def target_row_for(self, position: QPoint) -> int:
        """Fila de inserción (antes de la fila devuelta) según la posición del cursor.

        En tarjetas se compara con el centro horizontal de la tarjeta; en lista, con el vertical.
        """
        index = self.indexAt(position)
        if not index.isValid():
            return self._row_near(position)
        center = self.visualRect(index).center()
        after = position.x() > center.x() if self._cards is not None else position.y() > center.y()
        return index.row() + (1 if after else 0)

    def _row_near(self, position: QPoint) -> int:
        """Fuera de cualquier elemento: antes del primero que quede a la derecha o debajo."""
        for row in range(self.count()):
            rect = self.visualItemRect(self.item(row))
            if self._cards is not None:
                same_line = rect.top() <= position.y() <= rect.bottom() or not self._cards.wrapping
                if same_line and position.x() < rect.center().x():
                    return row
            elif position.y() < rect.center().y():
                return row
        return self.count()

    def _drop_internal(self, event: QDropEvent) -> None:
        # Se atiende el movimiento aquí; "ignorar" evita que Qt borre los elementos de origen.
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()
        self.drop_selection_at(event.position().toPoint())

    def drop_selection_at(self, position: QPoint) -> None:
        """Mueve como un bloque los elementos arrastrados a donde se soltó el cursor."""
        rows = self._drag_rows or self.drag_rows()
        if not rows or self.count() == 0:
            return
        self.move_rows(rows, self.target_row_for(position))
