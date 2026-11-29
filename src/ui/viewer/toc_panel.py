"""Panel de índice / marcadores del documento: árbol jerárquico y mensaje si no hay índice."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Final, NamedTuple

from PySide6.QtCore import (
    QModelIndex,
    QPersistentModelIndex,
    QRect,
    QSignalBlocker,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QResizeEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QLabel,
    QStyle,
    QStackedLayout,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTreeWidget,
    QTreeWidgetItem,
    QWidget,
)

from domain.toc import TocEntry
from ui import strings_es

_PAGE_ROLE: Final = int(Qt.ItemDataRole.UserRole)
_INDENTATION_PX: Final = 10
_ROW_PAD_X_PX: Final = 8
_ROW_PAD_Y_PX: Final = 6  # aire entre una entrada y la siguiente (el interlineado interno no cambia)
_PAGE_GAP_PX: Final = 10  # separación mínima entre el título y el número de página
_WRAP_FLAGS: Final = int(Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere)
_TITLE_COLOR: Final = QColor("#334155")
_TITLE_SELECTED: Final = QColor("#1d4ed8")
_PAGE_COLOR: Final = QColor("#94a3b8")
_PAGE_SELECTED: Final = QColor("#6b8ae0")
_SEPARATOR_COLOR: Final = QColor("#e8edf5")
_TREE_PAGE: Final = 0
_EMPTY_PAGE: Final = 1


class TocRowLayout(NamedTuple):
    """Medidas de una fila del índice: columna del título, columna del número y altura total."""

    title_width: int
    page_width: int
    text_height: int
    row_height: int


def toc_row_layout(row_width: int, metrics: QFontMetrics, text: str, page_text: str) -> TocRowLayout:
    """Reparte el ancho de la fila: el número de página a la derecha y el título (con salto de
    línea) en el ancho que queda a su izquierda, sin que se toquen."""
    page_width = metrics.horizontalAdvance(page_text) + _PAGE_GAP_PX if page_text else 0
    title_width = max(40, row_width - 2 * _ROW_PAD_X_PX - page_width)
    wrapped = metrics.boundingRect(QRect(0, 0, title_width, 0), _WRAP_FLAGS, text)
    text_height = max(metrics.height(), wrapped.height())
    return TocRowLayout(title_width, page_width, text_height, text_height + 2 * _ROW_PAD_Y_PX + 1)


class _WrapDelegate(QStyledItemDelegate):
    """Dibuja cada entrada: título con ajuste de línea a la izquierda, número de página gris a la
    derecha y una línea inferior sutil que separa una entrada de la siguiente."""

    def __init__(self, tree: QTreeWidget) -> None:
        super().__init__(tree)
        self._tree = tree

    def _row_width(self, index: QModelIndex | QPersistentModelIndex) -> int:
        depth = 0
        parent = index.parent()
        while parent.isValid():
            depth += 1
            parent = parent.parent()
        return max(
            40 + 2 * _ROW_PAD_X_PX,
            self._tree.viewport().width() - (depth + 1) * self._tree.indentation(),
        )

    @staticmethod
    def _page_text(index: QModelIndex | QPersistentModelIndex) -> str:
        page = index.data(_PAGE_ROLE)
        return str(page) if isinstance(page, int) else ""

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex) -> QSize:
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        row = toc_row_layout(self._row_width(index), option.fontMetrics, text, self._page_text(index))
        return QSize(0, row.row_height)

    def paint(
        self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex
    ) -> None:
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        page_text = self._page_text(index)
        background = QStyleOptionViewItem(option)
        self.initStyleOption(background, index)
        background.text = ""  # el fondo (hover / selección) lo dibuja el QSS; el texto, aquí
        style = option.widget.style() if option.widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, background, painter, option.widget)
        metrics = option.fontMetrics
        row = toc_row_layout(option.rect.width(), metrics, text, page_text)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        left = option.rect.left() + _ROW_PAD_X_PX
        top = option.rect.top() + _ROW_PAD_Y_PX
        painter.save()
        painter.setFont(option.font)
        painter.setPen(_TITLE_SELECTED if selected else _TITLE_COLOR)
        painter.drawText(QRect(left, top, row.title_width, row.text_height), _WRAP_FLAGS, text)
        if page_text:
            page_rect = QRect(
                option.rect.right() - _ROW_PAD_X_PX - row.page_width + _PAGE_GAP_PX + 1,
                top,
                row.page_width - _PAGE_GAP_PX,
                metrics.height(),
            )
            painter.setPen(_PAGE_SELECTED if selected else _PAGE_COLOR)
            painter.drawText(
                page_rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop, page_text
            )
        painter.setPen(_SEPARATOR_COLOR)
        painter.drawLine(option.rect.left(), option.rect.bottom(), option.rect.right(), option.rect.bottom())
        painter.restore()

class _WrappingTree(QTreeWidget):
    """Árbol que vuelve a calcular la altura de las filas al cambiar el ancho (ajuste de línea)."""

    def __init__(self) -> None:
        super().__init__()
        self.setItemDelegate(_WrapDelegate(self))

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.scheduleDelayedItemsLayout()


class TocPanel(QWidget):
    """Muestra las entradas con su jerarquía; un clic pide ir a su página (base 1)."""

    page_requested = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("tocPanel")
        self.tree = _WrappingTree()
        self.tree.setObjectName("tocTree")
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(_INDENTATION_PX)
        self.tree.setUniformRowHeights(False)  # los títulos largos ocupan varias líneas
        self.tree.setWordWrap(True)
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.tree.setToolTip(strings_es.Viewer.TOC_TOOLTIP)
        self.tree.setAccessibleName(strings_es.Viewer.TOC_PANEL_TITLE)
        self.empty_label = QLabel(strings_es.Viewer.TOC_EMPTY)
        self.empty_label.setObjectName("tocEmptyLabel")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setWordWrap(True)
        self._stack = QStackedLayout(self)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self._stack.addWidget(self.tree)
        self._stack.addWidget(self.empty_label)
        self._stack.setCurrentIndex(_EMPTY_PAGE)
        self._flat: list[tuple[int, QTreeWidgetItem]] = []  # (página base 1, ítem) en orden del árbol
        self.tree.itemClicked.connect(self._on_item)
        self.tree.itemActivated.connect(self._on_item)

    @property
    def entry_count(self) -> int:
        root = self.tree.invisibleRootItem()
        return self._count_items(root) if root is not None else 0

    @property
    def is_empty_message_visible(self) -> bool:
        return self._stack.currentIndex() == _EMPTY_PAGE

    def set_entries(self, entries: Sequence[TocEntry]) -> None:
        """Reemplaza el contenido. Sin entradas se muestra «Este documento no tiene índice»."""
        self.tree.setUpdatesEnabled(False)
        try:
            self.tree.clear()
            self._flat = []
            parents: list[QTreeWidgetItem] = []  # parents[n] = último ítem del nivel n + 1
            for entry in entries:
                item = QTreeWidgetItem([entry.title])
                item.setData(0, _PAGE_ROLE, entry.page_index + 1)
                item.setToolTip(0, strings_es.Viewer.TOC_ITEM_TOOLTIP.format(title=entry.title, page=entry.page_index + 1))
                depth = min(entry.level - 1, len(parents))
                del parents[depth:]
                if parents:
                    parents[-1].addChild(item)
                else:
                    self.tree.addTopLevelItem(item)
                parents.append(item)
                self._flat.append((entry.page_index + 1, item))
            self.tree.expandToDepth(0)
        finally:
            self.tree.setUpdatesEnabled(True)
        self._stack.setCurrentIndex(_TREE_PAGE if entries else _EMPTY_PAGE)

    def clear(self) -> None:
        self.set_entries(())

    def highlight_page(self, page: int) -> None:
        """Resalta la última entrada (en orden del árbol) cuya página sea <= ``page`` (base 1).

        Solo marca la selección y desplaza el árbol hasta ella: no emite ``page_requested`` ni
        mueve el documento, así que el visor puede llamarlo sin provocar bucles. Si la entrada
        marcada ya tiene la misma página que la candidata se conserva (p. ej. la que se acaba de
        pulsar). Sin ninguna entrada anterior, quita la selección.
        """
        best: QTreeWidgetItem | None = None
        for entry_page, item in self._flat:
            if entry_page <= page:
                best = item
        current = self.tree.currentItem()
        if best is not None and current is not None and current is not best:
            current_page = current.data(0, _PAGE_ROLE)
            best_page = best.data(0, _PAGE_ROLE)
            if current_page == best_page and current_page <= page:
                best = current
        blocker = QSignalBlocker(self.tree)
        try:
            if best is None:
                self.tree.setCurrentIndex(QModelIndex())
                self.tree.clearSelection()
                return
            ancestor = best.parent()
            while ancestor is not None:
                ancestor.setExpanded(True)
                ancestor = ancestor.parent()
            self.tree.setCurrentItem(best)
            self.tree.scrollToItem(best, QAbstractItemView.ScrollHint.EnsureVisible)
        finally:
            blocker.unblock()

    def highlighted_title(self) -> str | None:
        """Título de la entrada resaltada (para pruebas y accesibilidad)."""
        item = self.tree.currentItem()
        return item.text(0) if item is not None and item.isSelected() else None

    def _on_item(self, item: QTreeWidgetItem, _column: int = 0) -> None:
        page = item.data(0, _PAGE_ROLE)
        if isinstance(page, int):
            self.page_requested.emit(page)

    def _count_items(self, parent: QTreeWidgetItem) -> int:
        total = 0
        for index in range(parent.childCount()):
            child = parent.child(index)
            total += 1 + (self._count_items(child) if child is not None else 0)
        return total
