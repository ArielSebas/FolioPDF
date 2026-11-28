"""Lista de archivos reordenable con arrastrar y soltar, con límites de cantidad.

En modo tarjetas cada archivo se dibuja con su icono (o miniatura) arriba, un número de orden
bien visible y el nombre debajo. El número sale de la posición en la lista, así que se
actualiza solo al reordenar.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from PySide6.QtCore import (
    QModelIndex,
    QPersistentModelIndex,
    QPoint,
    QRect,
    QRectF,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QDragEnterEvent, QDragMoveEvent, QDropEvent, QIcon, QPainter, QPen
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

from domain.operations import move_item

PATH_ROLE: Final = Qt.ItemDataRole.UserRole

_CARD_BG: Final = QColor("#FFFFFF")
_CARD_BORDER: Final = QColor("#CBD5E1")
_CARD_HOVER: Final = QColor("#EEF2F6")
_ACCENT: Final = QColor("#1D4ED8")
_TEXT: Final = QColor("#1E293B")
_BADGE_TEXT: Final = QColor("#FFFFFF")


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
        painter.setPen(QPen(_ACCENT if selected else _CARD_BORDER, 2 if selected else 1))
        painter.setBrush(_CARD_HOVER if hovered and not selected else _CARD_BG)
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
        painter.setBrush(_ACCENT)
        painter.drawRoundedRect(QRectF(badge), 10, 10)
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(_BADGE_TEXT)
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, number)

        font.setBold(False)
        painter.setFont(font)
        painter.setPen(_ACCENT if selected else _TEXT)
        name_rect = QRect(rect.left() + 6, rect.bottom() - name_height - 2, rect.width() - 12, name_height)
        name = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        elided = option.fontMetrics.elidedText(
            name, Qt.TextElideMode.ElideMiddle, name_rect.width()
        )
        painter.drawText(name_rect, Qt.AlignmentFlag.AlignCenter, elided)
        painter.restore()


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
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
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

    # -- arrastrar y soltar --------------------------------------------------------------------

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
        source_row = self.currentRow()
        # Se atiende el movimiento aquí; "ignorar" evita que Qt borre el elemento de origen.
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()
        if source_row < 0 or self.count() == 0:
            return
        insert_before = self.target_row_for(event.position().toPoint())
        destination = insert_before - 1 if insert_before > source_row else insert_before
        destination = max(0, min(destination, self.count() - 1))
        self.move_to(source_row, destination)
