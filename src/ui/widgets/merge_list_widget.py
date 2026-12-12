"""Lista de PDFs a unir: de 2 a 50 archivos, como fichas en una fila (izquierda = 1.º)."""
from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Final

from PySide6.QtCore import QEvent, QModelIndex, QPersistentModelIndex, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPen
from PySide6.QtWidgets import QListWidgetItem, QStyle, QStyleOptionViewItem, QWidget

from domain.operations import MAX_MERGE_FILES, MIN_MERGE_FILES
from domain.page_range import format_page_ranges, format_page_selection
from ui import strings_es
from ui.ribbon.icons import make_icon
from ui.styles.loader import current_tokens, is_theme_change
from ui.widgets.reorderable_file_list import PATH_ROLE, CardDelegate, CardStyle, ReorderableFileList

PDF_SUFFIXES: Final = frozenset({".pdf"})
MERGE_CARD: Final = CardStyle(width=176, height=84, icon=QSize(32, 32), wrapping=False)
MERGE_LIST_HEIGHT: Final = MERGE_CARD.height + 26  # tarjeta + barra horizontal + margen
SELECTION_ROLE: Final = Qt.ItemDataRole.UserRole + 1
"""Páginas elegidas de la tarjeta (base 0); sin valor son todas."""
TOTAL_ROLE: Final = Qt.ItemDataRole.UserRole + 2
"""Total de páginas del PDF, si se conoce (sirve para escribir el rango)."""
BADGE_ROLE: Final = Qt.ItemDataRole.UserRole + 3
"""Texto de las páginas elegidas; vacío cuando entran todas las páginas."""

_INSET: Final = 4  # margen alrededor del borde de la tarjeta (igual que ``CardDelegate``)
_ICON_COLUMN: Final = 46  # columna izquierda: número de orden e icono PDF
_ORDER_BADGE: Final = 20
_LINE_GAP: Final = 4
_PILL_PADDING: Final = 6
PILL_TEXT_WIDTH: Final = (
    MERGE_CARD.width - 2 * _INSET - _ICON_COLUMN - 4 - 6 - 1 - 2 * _PILL_PADDING
)  # el mismo cálculo que hace el delegado al pintar (``QRect.right`` es inclusivo)
"""Ancho útil para el texto de la píldora de páginas dentro de una ficha."""


def compact_pages_text(count: int, total: int | None) -> str:
    """Resumen sin rango: «60 de 200», «3 págs.» o «1 pág.» (sin el total)."""
    ribbon = strings_es.Ribbon
    if total is not None:
        return ribbon.MERGE_PILL_COUNT.format(count=count, total=total)
    return ribbon.MERGE_PILL_PAGE if count == 1 else ribbon.MERGE_PILL_PAGES.format(count=count)


def fit_pill_text(
    label: str, count: int, total: int | None, metrics: QFontMetrics, available: int
) -> str:
    """El rango entero si cabe; si no, el resumen compacto. ``…`` solo como último recurso."""
    if metrics.horizontalAdvance(label) <= available:
        return label
    compact = compact_pages_text(count, total)
    if metrics.horizontalAdvance(compact) <= available:
        return compact
    return metrics.elidedText(compact, Qt.TextElideMode.ElideRight, available)


class MergeCardDelegate(CardDelegate):
    """Ficha horizontal: número de orden e icono PDF a la izquierda; a la derecha, el nombre y,
    debajo, qué páginas entran. Nada se dibuja encima del icono.

    Las páginas elegidas («Págs. 1-3», «Pág. 2») van en una píldora con el color de acento para
    verse de un vistazo; «Todas» va en texto secundario discreto. Todo sale de ``current_tokens()``,
    así que sigue al tema claro u oscuro."""

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        tokens = current_tokens()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect: QRect = option.rect.adjusted(_INSET, _INSET, -_INSET, -_INSET)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        painter.setPen(QPen(QColor(tokens.accent if selected else tokens.border), 2 if selected else 1))
        painter.setBrush(QColor(tokens.ribbon_bg if hovered and not selected else tokens.surface))
        painter.drawRoundedRect(QRectF(rect), 6, 6)

        # Columna izquierda: número de orden arriba y el icono debajo, sin solaparse.
        number = str(index.row() + 1)
        badge = QRect(rect.left() + 5, rect.top() + 5, max(_ORDER_BADGE, 10 + 7 * len(number)), _ORDER_BADGE)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(tokens.accent))
        painter.drawRoundedRect(QRectF(badge), _ORDER_BADGE / 2, _ORDER_BADGE / 2)
        font = QFont(option.font)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(tokens.on_accent))
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, number)
        icon_size = MERGE_CARD.icon
        icon_top = max(badge.bottom() + 4, rect.center().y() - icon_size.height() // 2 + 6)
        icon_rect = QRect(
            rect.left() + (_ICON_COLUMN - icon_size.width()) // 2 + 2,
            min(icon_top, rect.bottom() - icon_size.height() - 4),
            icon_size.width(),
            icon_size.height(),
        )
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        if isinstance(icon, QIcon) and not icon.isNull():
            painter.drawPixmap(icon_rect, icon.pixmap(icon_size))

        # Columna derecha: nombre arriba y páginas debajo, alineados a la izquierda.
        metrics = QFontMetrics(option.font)
        line = metrics.height()
        text_left = rect.left() + _ICON_COLUMN + 4
        width = rect.right() - 6 - text_left
        block = line * 2 + _LINE_GAP + 4
        top = rect.top() + (rect.height() - block) // 2
        name_font = QFont(option.font)
        name_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(name_font)
        name_metrics = QFontMetrics(name_font)
        name = name_metrics.elidedText(
            str(index.data(Qt.ItemDataRole.DisplayRole) or ""), Qt.TextElideMode.ElideMiddle, width
        )
        painter.setPen(QColor(tokens.accent if selected else tokens.text_primary))
        name_rect = QRect(text_left, top, width, line)
        painter.drawText(name_rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), name)

        painter.setFont(option.font)
        chosen = str(index.data(BADGE_ROLE) or "")
        pages_top = name_rect.bottom() + 1 + _LINE_GAP
        if chosen:
            pages = index.data(SELECTION_ROLE) or ()
            total = index.data(TOTAL_ROLE)
            label = fit_pill_text(
                chosen,
                len(pages),
                int(total) if total is not None else None,
                metrics,
                width - 2 * _PILL_PADDING,
            )
            pill = QRect(
                text_left - 1,
                pages_top,
                min(width + 1, metrics.horizontalAdvance(label) + 2 * _PILL_PADDING),
                line + 4,
            )
            painter.setPen(QPen(QColor(tokens.accent_soft_border), 1))
            painter.setBrush(QColor(tokens.accent_soft))
            painter.drawRoundedRect(QRectF(pill), pill.height() / 2, pill.height() / 2)
            painter.setPen(QColor(tokens.accent))
            painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, label)
        else:
            label = metrics.elidedText(strings_es.Ribbon.MERGE_SEL_ALL, Qt.TextElideMode.ElideRight, width)
            painter.setPen(QColor(tokens.text_secondary))
            painter.drawText(
                QRect(text_left, pages_top, width, line + 4),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                label,
            )
        painter.restore()


class MergeListWidget(ReorderableFileList):
    """Cola de PDFs con selección múltiple.

    Gestos que conviven: clic simple, Ctrl + clic y Shift + clic seleccionan; arrastrar desde una
    tarjeta la reordena (el arrastre mueve la tarjeta pulsada, aunque haya varias seleccionadas);
    arrastrar desde el fondo vacío dibuja un recuadro de selección. Qt decide por el punto de
    partida: si el clic cae sobre un elemento inicia el arrastre de reordenamiento y si cae en el
    fondo inicia el recuadro, así que no se pisan.
    """

    encrypted_rejected = Signal(list)  # list[str]: nombres de los PDFs protegidos que no entraron

    def __init__(
        self,
        max_files: int = MAX_MERGE_FILES,
        parent: QWidget | None = None,
        is_encrypted: Callable[[Path], bool] | None = None,
    ) -> None:
        super().__init__(PDF_SUFFIXES, MIN_MERGE_FILES, max_files, parent, cards=MERGE_CARD)
        self._is_encrypted = is_encrypted
        self.setToolTip(strings_es.Ribbon.MERGE_LIST_HINT)
        self.setFixedHeight(MERGE_LIST_HEIGHT)
        self._pdf_icon = make_icon("pdf_document")
        self.setItemDelegate(MergeCardDelegate(MERGE_CARD, self))

    # -- páginas elegidas por tarjeta ----------------------------------------------------------
    # Los roles viven en el propio elemento: al reordenar se reutiliza el mismo ``QListWidgetItem``,
    # así que la selección viaja con su tarjeta (y el mismo PDF puede estar dos veces con rangos
    # distintos).

    def selection_at(self, row: int) -> tuple[int, ...] | None:
        """Páginas elegidas (base 0) de la tarjeta ``row``; ``None`` son todas."""
        value = self.item(row).data(SELECTION_ROLE)
        if value is None:
            return None
        return tuple(int(page) for page in value)

    def page_selections(self) -> list[tuple[int, ...] | None]:
        """Selección de cada tarjeta, en el orden exacto de la lista."""
        return [self.selection_at(row) for row in range(self.count())]

    def selection_label_at(self, row: int) -> str:
        """«Todas», «Pág. 2» o «Págs. 1-3», según lo elegido."""
        text = strings_es.Ribbon
        pages = self.selection_at(row)
        if pages is None:
            return text.MERGE_SEL_ALL
        if len(pages) == 1:
            return text.MERGE_SEL_PAGE.format(page=pages[0] + 1)
        total = self.item(row).data(TOTAL_ROLE)
        known = int(total) if total is not None else max(pages) + 1
        return text.MERGE_SEL_PAGES.format(range=format_page_ranges(pages, max(known, max(pages) + 1)))

    def set_selection_at(
        self, row: int, pages: tuple[int, ...] | None, total_pages: int | None = None
    ) -> None:
        """Guarda las páginas de la tarjeta (``None`` = todas) y refresca insignia y tooltip."""
        item = self.item(row)
        if pages is not None and len(pages) == 0:
            raise ValueError("una selección vacía no es válida: usa None para todas las páginas")
        item.setData(SELECTION_ROLE, None if pages is None else list(pages))
        if total_pages is not None:
            item.setData(TOTAL_ROLE, total_pages)
        label = self.selection_label_at(row)
        item.setData(BADGE_ROLE, "" if pages is None else label)
        item.setToolTip(self._tooltip(row))
        self.viewport().update()

    def on_item_added(self, item: QListWidgetItem, path: Path) -> None:
        """Toda ficha nueva entra con todas sus páginas y su tooltip ya lo dice."""
        item.setToolTip(strings_es.Ribbon.MERGE_CARD_TIP_ALL.format(path=str(path)))

    def pill_text_at(self, row: int) -> str:
        """Texto que muestra la píldora de la ficha ``row`` (vacío si entran todas)."""
        pages = self.selection_at(row)
        if pages is None:
            return ""
        total = self.item(row).data(TOTAL_ROLE)
        return fit_pill_text(
            self.selection_label_at(row),
            len(pages),
            int(total) if total is not None else None,
            QFontMetrics(self.font()),
            PILL_TEXT_WIDTH,
        )

    def _tooltip(self, row: int) -> str:
        """Ruta y selección completa, sin repetir «páginas»."""
        ribbon = strings_es.Ribbon
        item = self.item(row)
        path = str(item.data(PATH_ROLE))
        pages = self.selection_at(row)
        if pages is None:
            return ribbon.MERGE_CARD_TIP_ALL.format(path=path)
        total = item.data(TOTAL_ROLE)
        known = max(int(total) if total is not None else 0, max(pages) + 1)
        ranges = format_page_selection(pages, known)
        if total is not None:
            return ribbon.MERGE_CARD_TIP_SOME.format(
                path=path, count=len(pages), total=int(total), ranges=ranges
            )
        return ribbon.MERGE_CARD_TIP_SOME_UNKNOWN.format(
            path=path, pages=compact_pages_text(len(pages), None), ranges=ranges
        )

    def set_encryption_check(self, check: Callable[[Path], bool] | None) -> None:
        """``check(ruta)`` dice si un PDF está cifrado; los cifrados no entran a la lista."""
        self._is_encrypted = check

    def add_paths(self, paths: Iterable[Path]) -> int:
        """Agrega los PDFs permitidos y avisa (``encrypted_rejected``) de los protegidos.

        Vale para el arrastre y para el botón «Agregar». Si un archivo no se puede inspeccionar
        aquí, pasa: ``MergePdfs`` lo vuelve a validar al unir.
        """
        check = self._is_encrypted
        if check is None:
            return super().add_paths(paths)
        allowed: list[Path] = []
        rejected: list[str] = []
        for path in paths:
            if path.suffix.lower() in PDF_SUFFIXES and self._encrypted(check, path):
                if path.name not in rejected:
                    rejected.append(path.name)
                continue
            allowed.append(path)
        added = super().add_paths(allowed)
        if rejected:
            self.encrypted_rejected.emit(rejected)
        return added

    @staticmethod
    def _encrypted(check: Callable[[Path], bool], path: Path) -> bool:
        try:
            return bool(check(path))
        except Exception:
            return False

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if is_theme_change(event):
            self._pdf_icon = make_icon("pdf_document")  # sigue los colores del tema
            for row in range(self.count()):
                self.item(row).setIcon(self._pdf_icon)


    def icon_for(self, path: Path) -> QIcon | None:
        return self._pdf_icon
