"""Iconos minimalistas del Ribbon dibujados con ``QPainter`` (sin SVG ni archivos externos).

Los colores salen de ``ThemeTokens``: trazo ``text_secondary``, detalle ``accent`` y estado
deshabilitado ``text_disabled``. Sin tokens explícitos se usa el tema activo.
"""
from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Final

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap

from domain.theme import ThemeTokens
from ui.styles.loader import current_tokens

LOGICAL_SIZE: Final = 32
_SCALE: Final = 2  # se dibuja al doble de resolución para que se vea nítido

_Drawer = Callable[[QPainter, QColor, QColor], None]


def _pen(color: QColor, width: float = 1.8) -> QPen:
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def _line(p: QPainter, x1: float, y1: float, x2: float, y2: float) -> None:
    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))


def _poly(p: QPainter, *points: tuple[float, float]) -> None:
    path = QPainterPath(QPointF(*points[0]))
    for x, y in points[1:]:
        path.lineTo(x, y)
    p.drawPath(path)


def _page(p: QPainter, ink: QColor, x: float = 8, y: float = 4, w: float = 16, h: float = 24) -> None:
    p.setPen(_pen(ink))
    p.drawRoundedRect(QRectF(x, y, w, h), 2, 2)


def _arrow_head(p: QPainter, x: float, y: float, dx: float, dy: float) -> None:
    """Punta de flecha en (x, y) apuntando en la dirección (dx, dy) (valores -1, 0 o 1)."""
    _poly(p, (x - 4 * dx - 4 * dy, y - 4 * dy + 4 * dx), (x, y), (x - 4 * dx + 4 * dy, y - 4 * dy - 4 * dx))


def _open(p: QPainter, ink: QColor, accent: QColor) -> None:
    p.setPen(_pen(ink))
    _poly(p, (4, 25), (4, 8), (12, 8), (14.5, 11), (26, 11), (26, 14))
    p.setPen(_pen(accent))
    _poly(p, (4, 25), (8, 14), (29, 14), (25, 25), (4, 25))


def _add(p: QPainter, ink: QColor, accent: QColor) -> None:
    p.setPen(_pen(accent, 2.4))
    _line(p, 16, 7, 16, 25)
    _line(p, 7, 16, 25, 16)


def _remove(p: QPainter, ink: QColor, accent: QColor) -> None:
    p.setPen(_pen(ink, 2.2))
    _line(p, 9, 9, 23, 23)
    _line(p, 23, 9, 9, 23)


def _remove_all(p: QPainter, ink: QColor, accent: QColor) -> None:
    """Papelera con tapa: vaciar la lista de una vez."""
    p.setPen(_pen(ink, 1.8))
    _line(p, 6, 9, 26, 9)
    _poly(p, (12, 9), (12, 5), (20, 5), (20, 9))
    _poly(p, (8, 9), (9.5, 27), (22.5, 27), (24, 9))
    p.setPen(_pen(accent, 1.8))
    _line(p, 13, 14, 13, 22)
    _line(p, 16, 14, 16, 22)
    _line(p, 19, 14, 19, 22)


def _merge(p: QPainter, ink: QColor, accent: QColor) -> None:
    _page(p, ink, 4, 4, 13, 18)
    _page(p, ink, 15, 10, 13, 18)
    p.setPen(_pen(accent))
    _line(p, 9, 14, 21, 14)
    _line(p, 9, 18, 21, 18)


def _merge_pages(p: QPainter, ink: QColor, accent: QColor) -> None:
    """Hoja con unas líneas y una marca de selección: elegir qué páginas entran."""
    _page(p, ink, 5, 4, 17, 24)
    p.setPen(_pen(ink, 1.4))
    _line(p, 9, 10, 18, 10)
    _line(p, 9, 14, 15, 14)
    p.setPen(_pen(accent, 2.4))
    _poly(p, (14, 21), (18, 25), (27, 15))


def _split(p: QPainter, ink: QColor, accent: QColor) -> None:
    _page(p, ink)
    pen = _pen(accent, 2.0)
    pen.setStyle(Qt.PenStyle.DashLine)
    p.setPen(pen)
    _line(p, 3, 16, 29, 16)


def _extract(p: QPainter, ink: QColor, accent: QColor) -> None:
    _page(p, ink, 4, 4, 15, 22)
    p.setPen(_pen(accent, 2.0))
    _line(p, 12, 15, 28, 15)
    _arrow_head(p, 28, 15, 1, 0)


def _insert_pages(p: QPainter, ink: QColor, accent: QColor) -> None:
    """Página con un «+»: páginas nuevas que entran en el documento."""
    _page(p, ink, 4, 4, 15, 22)
    p.setPen(_pen(ink, 1.4))
    _line(p, 8, 11, 15, 11)
    _line(p, 8, 15, 12, 15)
    p.setPen(_pen(accent, 2.4))
    _line(p, 23, 17, 23, 27)
    _line(p, 18, 22, 28, 22)


def _delete(p: QPainter, ink: QColor, accent: QColor) -> None:
    p.setPen(_pen(ink))
    _line(p, 7, 9, 25, 9)
    _poly(p, (13, 9), (13, 6), (19, 6), (19, 9))
    _poly(p, (9.5, 9), (10.5, 26), (21.5, 26), (22.5, 9))
    p.setPen(_pen(accent))
    _line(p, 14, 13, 14, 22)
    _line(p, 18, 13, 18, 22)


def _rotate(p: QPainter, ink: QColor, accent: QColor) -> None:
    p.setPen(_pen(accent, 2.0))
    p.drawArc(QRectF(6, 6, 20, 20), 40 * 16, 270 * 16)
    _poly(p, (22, 4), (24.5, 9.5), (19, 11.5))
    _page(p, ink, 12, 12, 8, 9)


def _word(p: QPainter, ink: QColor, accent: QColor) -> None:
    _page(p, ink)
    p.setPen(_pen(accent, 2.0))
    _poly(p, (10.5, 11), (13, 21), (16, 13.5), (19, 21), (21.5, 11))


def _markdown(p: QPainter, ink: QColor, accent: QColor) -> None:
    _page(p, ink)
    p.setPen(_pen(accent, 2.0))
    _poly(p, (10.5, 21), (10.5, 11), (16, 17), (21.5, 11), (21.5, 21))


def _epub(p: QPainter, ink: QColor, accent: QColor) -> None:
    """Hoja con un libro abierto: el libro electrónico."""
    _page(p, ink)
    p.setPen(_pen(accent, 1.8))
    _poly(p, (16, 22), (10.5, 20.5), (10.5, 11), (16, 12.5), (16, 22))
    _poly(p, (16, 22), (21.5, 20.5), (21.5, 11), (16, 12.5))


def _searchable(p: QPainter, ink: QColor, accent: QColor) -> None:
    _page(p, ink, 5, 4, 16, 24)
    p.setPen(_pen(ink))
    _line(p, 9, 10, 17, 10)
    _line(p, 9, 14, 14, 14)
    p.setPen(_pen(accent, 2.0))
    p.drawEllipse(QRectF(15, 15, 9, 9))
    _line(p, 23, 23, 28, 28)


def _frame(p: QPainter, ink: QColor, accent: QColor, x: float, y: float, w: float, h: float) -> None:
    p.setPen(_pen(ink))
    p.drawRoundedRect(QRectF(x, y, w, h), 2, 2)
    p.setPen(_pen(accent))
    _poly(p, (x + 2, y + h - 3), (x + w * 0.4, y + h * 0.45), (x + w * 0.6, y + h * 0.7), (x + w * 0.75, y + h * 0.55), (x + w - 2, y + h - 3))


def _to_images(p: QPainter, ink: QColor, accent: QColor) -> None:
    _frame(p, ink, accent, 4, 6, 24, 20)
    p.drawEllipse(QRectF(20, 9, 4, 4))


def _from_images(p: QPainter, ink: QColor, accent: QColor) -> None:
    _frame(p, ink, accent, 2, 9, 14, 12)
    p.setPen(_pen(accent, 1.8))
    _line(p, 17, 15, 21, 15)
    _arrow_head(p, 21, 15, 1, 0)
    _page(p, ink, 23, 7, 7, 17)


def _fit_width(p: QPainter, ink: QColor, accent: QColor) -> None:
    p.setPen(_pen(ink, 2.0))
    _line(p, 4, 8, 4, 24)
    _line(p, 28, 8, 28, 24)
    p.setPen(_pen(accent, 2.0))
    _line(p, 8, 16, 24, 16)
    _arrow_head(p, 8, 16, -1, 0)
    _arrow_head(p, 24, 16, 1, 0)


def _save_rotation(p: QPainter, ink: QColor, accent: QColor) -> None:
    """Disquete con una flecha de giro: guardar la orientación."""
    p.setPen(_pen(ink, 1.8))
    disk = QPainterPath(QPointF(4, 6))
    disk.lineTo(20, 6)
    disk.lineTo(25, 11)
    disk.lineTo(25, 28)
    disk.lineTo(4, 28)
    disk.closeSubpath()
    p.drawPath(disk)
    p.drawRect(QRectF(9, 6, 10, 6))
    p.drawRoundedRect(QRectF(8, 18, 13, 10), 1, 1)
    p.setPen(_pen(accent, 2.0))
    p.drawArc(QRectF(19, 2, 11, 11), 60 * 16, 250 * 16)
    _poly(p, (27.5, 1.5), (28.8, 5.5), (24.8, 6.2))


_PDF_RED: Final = QColor("#DC2626")  # la etiqueta PDF es roja en cualquier tema
_PDF_LABEL_TEXT: Final = QColor("#FFFFFF")


def _pdf_document(
    p: QPainter, ink: QColor, accent: QColor, *, surface: QColor, disabled: bool
) -> None:
    """Hoja (del color de superficie del tema) con esquina doblada y una etiqueta roja "PDF"."""
    body = QPainterPath(QPointF(8, 3))
    body.lineTo(19, 3)
    body.lineTo(25, 9)
    body.lineTo(25, 29)
    body.lineTo(8, 29)
    body.closeSubpath()
    p.setPen(_pen(ink, 1.6))
    p.setBrush(surface)
    p.drawPath(body)
    p.setBrush(Qt.BrushStyle.NoBrush)
    _poly(p, (19, 3), (19, 9), (25, 9))
    red = accent if disabled else _PDF_RED
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(red)
    p.drawRoundedRect(QRectF(4, 15, 18, 9), 2, 2)
    p.setBrush(Qt.BrushStyle.NoBrush)
    font = QFont(p.font())
    font.setPixelSize(7)
    font.setBold(True)
    p.setFont(font)
    p.setPen(surface if disabled else _PDF_LABEL_TEXT)
    p.drawText(QRectF(4, 15, 18, 9), Qt.AlignmentFlag.AlignCenter, "PDF")


def _recent(p: QPainter, ink: QColor, accent: QColor) -> None:
    """Reloj con la manecilla marcando el paso del tiempo: lo último que abriste."""
    _page(p, ink, 4, 4, 14, 20)
    p.setPen(_pen(accent, 2.0))
    p.drawEllipse(QRectF(14, 14, 14, 14))
    _poly(p, (21, 17.5), (21, 21), (24, 23))


def _search(p: QPainter, ink: QColor, accent: QColor) -> None:
    """Lupa sobre una hoja con líneas de texto: buscar dentro del documento."""
    _page(p, ink, 4, 4, 16, 22)
    p.setPen(_pen(ink))
    _line(p, 8, 10, 16, 10)
    _line(p, 8, 14, 13, 14)
    p.setPen(_pen(accent, 2.2))
    p.drawEllipse(QRectF(14, 14, 10, 10))
    _line(p, 22, 22, 28, 28)


def _print(p: QPainter, ink: QColor, accent: QColor) -> None:
    """Impresora con la hoja que sale por abajo y la que espera arriba."""
    p.setPen(_pen(ink))
    _poly(p, (10, 12), (10, 4), (22, 4), (22, 12))
    p.drawRoundedRect(QRectF(4, 12, 24, 10), 3, 3)
    p.drawRect(QRectF(10, 19, 12, 9))
    p.setPen(_pen(accent, 2.0))
    _line(p, 13, 23, 19, 23)
    _line(p, 13, 26, 17, 26)
    _line(p, 8, 16, 8.1, 16)


def _keyboard(p: QPainter, ink: QColor, accent: QColor) -> None:
    """Teclado con tres filas de teclas: atajos de teclado."""
    p.setPen(_pen(ink, 1.8))
    p.drawRoundedRect(QRectF(2.5, 7.5, 27, 17), 3, 3)
    p.setPen(_pen(accent, 2.2))
    for y, xs in ((12.5, (7, 12, 17, 22)), (17, (7, 12, 17, 22))):
        for x in xs:
            _line(p, x, y, x + 0.1, y)
    _line(p, 10, 21, 22, 21)


def _compress(p: QPainter, ink: QColor, accent: QColor) -> None:
    """Hoja apretada desde arriba y desde abajo por dos flechas: reducir el peso."""
    _page(p, ink, 7, 3, 18, 26)
    p.setPen(_pen(ink, 1.6))
    _line(p, 11, 16, 21, 16)
    p.setPen(_pen(accent, 2.0))
    _line(p, 16, 6, 16, 12)
    _arrow_head(p, 16, 12.5, 0, 1)
    _line(p, 16, 26, 16, 20)
    _arrow_head(p, 16, 19.5, 0, -1)


def _lock_body(p: QPainter, ink: QColor, accent: QColor) -> None:
    """Cuerpo del candado con el ojo de la cerradura (compartido por abierto y cerrado)."""
    p.setPen(_pen(ink, 1.9))
    p.drawRoundedRect(QRectF(7, 14, 18, 14), 3, 3)
    p.setPen(_pen(accent, 2.2))
    p.drawEllipse(QRectF(14.6, 18.6, 2.8, 2.8))
    _line(p, 16, 21.5, 16, 24)


def _lock_closed(p: QPainter, ink: QColor, accent: QColor) -> None:
    """Candado cerrado: el arco se apoya en el cuerpo por los dos lados."""
    p.setPen(_pen(ink, 1.9))
    p.drawArc(QRectF(10, 4, 12, 12), 0, 180 * 16)
    _line(p, 10, 10, 10, 14)
    _line(p, 22, 10, 22, 14)
    _lock_body(p, ink, accent)


def _lock_open(p: QPainter, ink: QColor, accent: QColor) -> None:
    """Candado abierto: el arco se levanta y su lado derecho queda suelto."""
    p.setPen(_pen(ink, 1.9))
    p.drawArc(QRectF(10, 1, 12, 12), 0, 180 * 16)
    _line(p, 10, 7, 10, 14)
    _line(p, 22, 7, 22, 9)
    _lock_body(p, ink, accent)


def _number_pages(p: QPainter, ink: QColor, accent: QColor) -> None:
    """Hoja con un par de líneas de texto y un «1» destacado al pie."""
    _page(p, ink, 6, 3, 20, 26)
    p.setPen(_pen(ink, 1.6))
    _line(p, 10, 9, 22, 9)
    _line(p, 10, 13, 22, 13)
    _line(p, 10, 17, 18, 17)
    p.setPen(_pen(accent, 2.0))
    _poly(p, (14, 23), (16.5, 21), (16.5, 27))


def _watermark(p: QPainter, ink: QColor, accent: QColor) -> None:
    """Hoja con una gota translúcida al centro (marca de agua)."""
    _page(p, ink, 6, 3, 20, 26)
    path = QPainterPath(QPointF(16, 10))
    path.cubicTo(23, 17, 22, 25, 16, 25)
    path.cubicTo(10, 25, 9, 17, 16, 10)
    p.setPen(_pen(accent, 2.0))
    p.drawPath(path)
    p.setPen(_pen(accent, 1.6))
    _line(p, 12.5, 19, 15, 22)


def _appearance(p: QPainter, ink: QColor, accent: QColor) -> None:
    """Círculo mitad relleno (tema claro y oscuro), con un trazo de acento en el borde."""
    disc = QRectF(5, 5, 22, 22)
    half = QPainterPath(QPointF(16, 5))
    half.arcTo(disc, 90, 180)
    half.closeSubpath()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(accent)
    p.drawPath(half)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(_pen(ink, 1.8))
    p.drawEllipse(disc)
    _line(p, 16, 5, 16, 27)


def _night_reading(p: QPainter, ink: QColor, accent: QColor) -> None:
    """Luna creciente con una estrella: leer de noche."""
    moon = QPainterPath(QPointF(20, 5))
    moon.cubicTo(11, 5, 5, 11, 5, 18)
    moon.cubicTo(5, 25, 11, 29, 18, 29)
    moon.cubicTo(22, 29, 25.5, 27, 27.5, 24)
    moon.cubicTo(18, 24, 12, 17, 15, 9)
    moon.cubicTo(16, 7, 18, 5.5, 20, 5)
    p.setPen(_pen(ink, 1.8))
    p.drawPath(moon)
    p.setPen(_pen(accent, 2.2))
    _line(p, 23, 8, 23.1, 8)
    _line(p, 26, 13, 26.1, 13)
    _line(p, 21.5, 14, 21.6, 14)


_DRAWERS: Final[dict[str, _Drawer]] = {
    "night_reading": _night_reading,
    "appearance": _appearance,
    "number_pages": _number_pages,
    "watermark": _watermark,
    "pdf_document": partial(_pdf_document, surface=QColor("#FFFFFF"), disabled=False),
    "save_rotation": _save_rotation,
    "open": _open,
    "add": _add,
    "remove": _remove,
    "remove_all": _remove_all,
    "merge": _merge,
    "merge_pages": _merge_pages,
    "split": _split,
    "extract": _extract,
    "insert_pages": _insert_pages,
    "delete": _delete,
    "rotate": _rotate,
    "word": _word,
    "markdown": _markdown,
    "epub": _epub,
    "searchable": _searchable,
    "to_images": _to_images,
    "from_images": _from_images,
    "fit_width": _fit_width,
    "recent": _recent,
    "search": _search,
    "keyboard": _keyboard,
    "print": _print,
    "compress": _compress,
    "lock_closed": _lock_closed,
    "lock_open": _lock_open,
}

ICON_NAMES: Final = frozenset(_DRAWERS)


def _render(drawer: _Drawer, ink: QColor, accent: QColor) -> QPixmap:
    pixmap = QPixmap(LOGICAL_SIZE * _SCALE, LOGICAL_SIZE * _SCALE)
    pixmap.setDevicePixelRatio(_SCALE)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    drawer(painter, ink, accent)
    painter.end()
    return pixmap


def _drawer_for(name: str, tokens: ThemeTokens, *, disabled: bool) -> _Drawer:
    """El dibujo del icono; la hoja PDF necesita además el color de superficie del tema."""
    if name == "pdf_document":
        return partial(_pdf_document, surface=QColor(tokens.surface), disabled=disabled)
    return _DRAWERS[name]


def make_icon(name: str, tokens: ThemeTokens | None = None) -> QIcon:
    """Icono con aspecto normal y atenuado para el estado deshabilitado.

    Usa los colores de ``tokens`` o, sin ellos, los del tema activo.
    """
    if name not in _DRAWERS:
        raise KeyError(name)
    chosen = tokens if tokens is not None else current_tokens()
    ink, accent, muted = (
        QColor(chosen.text_secondary),
        QColor(chosen.accent),
        QColor(chosen.text_disabled),
    )
    icon = QIcon()
    icon.addPixmap(_render(_drawer_for(name, chosen, disabled=False), ink, accent), QIcon.Mode.Normal)
    icon.addPixmap(_render(_drawer_for(name, chosen, disabled=True), muted, muted), QIcon.Mode.Disabled)
    return icon
