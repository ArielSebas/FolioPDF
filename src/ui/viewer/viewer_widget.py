"""Visor con renderizado perezoso: solo se renderizan las páginas visibles más un búfer."""
from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Final

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFocusEvent,
    QHideEvent,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPolygonF,
    QResizeEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import QAbstractScrollArea, QWidget

from application.ports.page_cache import PageCachePort
from application.ports.pdf_engine import PdfEnginePort, RenderedPage
from domain.config import ZoomConfig
from domain.ocr_geometry import BoundingBox
from domain.navigation import clamp_page
from domain.theme import default_light_tokens
from domain.viewport import (
    PageLayout,
    ZoomLevel,
    clamp_zoom,
    fit_width_zoom,
    visible_window,
    zoom_in,
    zoom_out,
)
from ui import strings_es
from ui.styles.loader import current_tokens
from ui.viewer.night_reading import (
    NIGHT_BACKGROUND,
    NIGHT_ERROR_TEXT,
    NIGHT_MATCH_ACTIVE_FILL,
    NIGHT_MATCH_FILL,
    NIGHT_PLACEHOLDER_TEXT,
)
from ui.viewer.night_filter import NightFilterScheduler
from ui.viewer.render_scheduler import RenderScheduler, should_store

MARGIN_PX: Final = 12
GAP_PX: Final = 12
SCROLL_STEP_PX: Final = 40
DEFAULT_ZOOM_CENTI: Final = 10_000
_PAGE_FILL: Final = QColor("#ffffff")  # la hoja es siempre blanca (el modo nocturno es otra función)
_AUTO_FILL_ALPHA: Final = 215
_AUTO_BORDER_ALPHA: Final = 230
MATCH_PADDING_PX: Final = 1.5  # respiro alrededor de cada coincidencia
MATCH_RADIUS_PX: Final = 2.5
_MATCH_FILL: Final = QColor(255, 226, 61, 170)  # amarillo suave; con Multiply no lava el texto
_MATCH_ACTIVE_FILL: Final = QColor(255, 140, 20, 210)  # ámbar vivo para la coincidencia activa


AUTOSCROLL_DEAD_ZONE_PX: Final = 9
"""Radio central (px) donde el desplazamiento rápido no se mueve: permite detenerse sin salir."""
AUTOSCROLL_INTERVAL_MS: Final = 16
AUTOSCROLL_GAIN: Final = 0.16
"""Parte lineal: píxeles por tick por cada píxel fuera de la zona muerta (control fino cerca)."""
AUTOSCROLL_ACCEL: Final = 0.0018
"""Parte cuadrática: domina al alejarse mucho, para recorrer documentos largos rápido."""
AUTOSCROLL_MAX_STEP_PX: Final = 240
AUTOSCROLL_RADIUS_PX: Final = 16
MAX_HIDPI_RENDER_CENTI: Final = 30_000
"""Tope del refuerzo por pantalla HiDPI: escala de render 3,0 (300 %)."""
MAX_RENDER_SIDE_PX: Final = 4096
"""Tope del refuerzo por lado de la página más grande, para no disparar la memoria."""


def autoscroll_velocity(distance: int) -> float:
    """Píxeles por tick para una distancia (con signo) al punto de origen.

    Cero dentro de la zona muerta. Fuera crece de forma progresiva: casi lineal y suave cerca
    del origen, y cada vez más rápido al alejarse (término cuadrático), con un tope.
    """
    excess = abs(distance) - AUTOSCROLL_DEAD_ZONE_PX
    if excess <= 0:
        return 0.0
    speed = min(
        excess * AUTOSCROLL_GAIN + excess * excess * AUTOSCROLL_ACCEL,
        float(AUTOSCROLL_MAX_STEP_PX),
    )
    return speed if distance > 0 else -speed


def render_zoom_key(
    zoom_centi: int,
    device_pixel_ratio: float,
    largest_side_pt: float,
    *,
    max_hidpi_centi: int = MAX_HIDPI_RENDER_CENTI,
    max_side_px: int = MAX_RENDER_SIDE_PX,
) -> int:
    """Escala de render (centésimas de porcentaje) para que la página se vea nítida.

    Se renderiza a ``zoom × DPR`` para que cada píxel de la imagen sea un píxel físico. El
    refuerzo por DPR se limita a ``max_hidpi_centi`` y a ``max_side_px`` en el lado más grande,
    pero nunca baja del zoom lógico (en pantallas normales el resultado es el de siempre).
    """
    wanted = round(zoom_centi * max(1.0, device_pixel_ratio))
    limit = max_hidpi_centi
    if largest_side_pt > 0:
        limit = min(limit, int(max_side_px * 10_000 / largest_side_pt))
    return max(zoom_centi, min(wanted, limit))


def _to_image(page: RenderedPage, device_pixel_ratio: float = 1.0) -> QImage:
    """Copia los bytes en un ``QImage`` propio (los bytes del motor pueden liberarse)."""
    image = QImage(
        page.pixels, page.width_px, page.height_px, page.width_px * 3, QImage.Format.Format_RGB888
    ).copy()
    image.setDevicePixelRatio(device_pixel_ratio)
    return image


class ViewerWidget(QAbstractScrollArea):
    """Dibuja las páginas directamente en el viewport; no crea un widget por página."""

    current_page_changed = Signal(int)  # base 1
    zoom_changed = Signal(int)  # centésimas de porcentaje
    document_loaded = Signal(int, list)  # total de páginas, tamaños en puntos
    document_failed = Signal(object)  # excepción
    document_closed = Signal()
    rotation_preview_changed = Signal(bool)  # True mientras haya una vista previa de giro
    night_mode_changed = Signal(bool)  # lectura nocturna activada o desactivada


    def __init__(
        self,
        engine: PdfEnginePort,
        cache: PageCachePort,
        zoom: ZoomConfig | None = None,
        render_buffer: int = 2,
        scheduler: RenderScheduler | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._cache = cache
        self._zoom_cfg = zoom if zoom is not None else ZoomConfig()
        self._buffer = render_buffer
        self._scheduler = scheduler if scheduler is not None else RenderScheduler(engine, self)
        self._zoom = clamp_zoom(ZoomLevel(centi_percent=DEFAULT_ZOOM_CENTI), self._zoom_cfg)
        self._sizes_pt: list[tuple[float, float]] = []
        self._preview: dict[int, int] = {}  # página (base 0) -> giro de vista previa (90/180/270)
        self._layout: PageLayout | None = None
        self._widths_px: list[int] = []
        self._images: dict[int, QImage] = {}
        # Lectura nocturna: estado de la sesión (no se guarda). ``_images`` y la caché de páginas
        # conservan siempre los píxeles originales; aquí solo van las copias filtradas de las
        # páginas visibles, junto con la imagen original de la que salieron.
        self._night_mode = False
        self._night_images: dict[int, tuple[QImage, QImage]] = {}
        # Al cambiar el zoom, la última imagen pintable de cada página de la ventana se queda aquí
        # (con el modo en que se hizo) y se dibuja escalada hasta que llega la nítida: el texto
        # nunca desaparece ni hay destellos blancos en modo nocturno.
        self._fallback_images: dict[int, tuple[bool, QImage]] = {}
        self._night_scheduler = NightFilterScheduler(self._on_night_ready, self)
        self._pending: set[tuple[int, int, int]] = set()
        self._failed: set[int] = set()
        self._current_page = 0
        self._open_token = 0
        self._programmatic_scroll = False
        self._render_key = 0
        self._zoom_locked = False
        self._pan_origin: QPoint | None = None
        self._pan_scroll = (0, 0)
        self._auto_origin: QPoint | None = None  # desplazamiento rápido (botón central)
        self._auto_pos = QPoint()
        self._auto_held = False
        self._auto_moved = False
        self._auto_rest = QPointF(0.0, 0.0)
        self._auto_timer = QTimer(self)
        self._auto_timer.setInterval(AUTOSCROLL_INTERVAL_MS)
        self._auto_timer.timeout.connect(self.autoscroll_step)
        self._match_rects: dict[int, list[BoundingBox]] = {}  # página (base 0) -> rectángulos
        self._active_match: tuple[int, int] | None = None  # (página base 0, posición en ella)

        self.setObjectName("viewer")
        self.viewport().setMouseTracking(True)
        # Barra vertical siempre visible: el ancho útil no cambia al aparecer o no.
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.verticalScrollBar().setSingleStep(SCROLL_STEP_PX)
        self.horizontalScrollBar().setSingleStep(SCROLL_STEP_PX)
        self.verticalScrollBar().valueChanged.connect(self._on_scrolled)
        self.horizontalScrollBar().valueChanged.connect(lambda _: self.viewport().update())
        self._scheduler.opened.connect(self._on_opened)
        self._scheduler.open_failed.connect(self._on_open_failed)
        self._scheduler.rendered.connect(self._on_rendered)

    # -- estado de solo lectura -------------------------------------------------------------

    @property
    def total_pages(self) -> int:
        return len(self._sizes_pt)

    @property
    def current_page(self) -> int:
        return self._current_page

    @property
    def zoom_centi_percent(self) -> int:
        return self._zoom.centi_percent

    @property
    def scheduler(self) -> RenderScheduler:
        return self._scheduler

    def has_document(self) -> bool:
        return self._layout is not None

    @property
    def night_mode(self) -> bool:
        return self._night_mode

    def set_night_mode(self, enabled: bool) -> None:
        """Activa o desactiva la lectura nocturna (solo cambia lo que se ve en pantalla)."""
        if enabled == self._night_mode:
            return
        self._night_mode = enabled
        self._drop_night()
        self._fallback_images.clear()  # su modo ya no coincide
        if enabled:
            self._schedule_night(self._window_to_request())
        self.viewport().update()
        self.night_mode_changed.emit(enabled)

    def _save_fallbacks(self) -> None:
        """Guarda, antes de descartar imágenes por un cambio de zoom, lo que ya se ve en las
        páginas de la ventana. Si una página aún no recibió su imagen nítida (zooms seguidos),
        conserva su respaldo anterior del mismo modo."""
        keep: dict[int, tuple[bool, QImage]] = {}
        for page in self.requested_window() or ():
            image = self._page_image(page)
            if image is not None:
                keep[page] = (self._night_mode, image)
                continue
            old = self._fallback_images.get(page)
            if old is not None and old[0] == self._night_mode:
                keep[page] = old
        self._fallback_images = keep

    def _drop_night(self) -> None:
        """Descarta las copias filtradas y el trabajo pendiente (cambió el modo, el zoom o el documento)."""
        self._night_scheduler.bump()
        self._night_images.clear()

    def flush_night_filter(self) -> None:
        """Espera al filtro en segundo plano y entrega ya sus resultados (pruebas y cierre)."""
        self._night_scheduler.flush(wait=True)

    def _page_image(self, page: int) -> QImage | None:
        """Imagen a dibujar. En modo nocturno, solo la copia filtrada ya lista: el filtro nunca
        se ejecuta al pintar. ``None`` mientras la copia no llega (se pinta el fondo oscuro)."""
        image = self._images.get(page)
        if image is None or not self._night_mode:
            return image
        cached = self._night_images.get(page)
        return cached[1] if cached is not None and cached[0] is image else None

    def _schedule_night(self, pages: Iterable[int]) -> None:
        """Pide filtrar en segundo plano las páginas cargadas que aún no tienen copia nocturna.

        ``pages`` va en orden de prioridad (visibles primero, luego el búfer).
        """
        if not self._night_mode or self._layout is None:
            return
        ratio = self._render_key / self._zoom.centi_percent if self._render_key else 1.0
        for page in pages:
            image = self._images.get(page)
            if image is None:
                continue
            ready = self._night_images.get(page)
            if ready is not None and ready[0] is image:
                continue
            rendered = self._cache.get((page, self._render_key))
            if rendered is not None:  # bytes originales del motor, sin copiar nada de Qt
                args = (rendered.pixels, rendered.width_px, rendered.height_px, rendered.width_px * 3)
            else:
                args = (bytes(image.constBits()), image.width(), image.height(), image.bytesPerLine())
            self._night_scheduler.submit(page, image, *args, ratio)

    def _on_night_ready(self, page: int, token: object, filtered: QImage) -> None:
        if not self._night_mode or self._images.get(page) is not token:
            return  # la página cambió mientras se filtraba
        assert isinstance(token, QImage)
        self._night_images[page] = (token, filtered)
        self._fallback_images.pop(page, None)  # llegó la versión nítida y ya filtrada
        self.viewport().update()

    def page_size_px(self, page_index: int) -> tuple[int, int]:
        """Tamaño de la página al zoom actual: el del marcador de posición."""
        width_pt, height_pt = self._display_size_pt(page_index)
        scale = self._zoom.scale
        return max(1, round(width_pt * scale)), max(1, round(height_pt * scale))

    def requested_window(self) -> range | None:
        """Páginas que el visor pide ahora (visibles ± búfer); ``None`` sin documento."""
        layout = self._layout
        if layout is None:
            return None
        first, last = layout.visible_range(
            self.verticalScrollBar().value() - MARGIN_PX, self.viewport().height()
        )
        return visible_window(first, last, self.total_pages, self._buffer)

    # -- documento ---------------------------------------------------------------------------

    def open_document(self, path: Path) -> None:
        self._reset_state()
        self._open_token = self._scheduler.open(path)

    def close_document(self) -> None:
        """Vacía la caché y libera el documento del motor (req. 13.10)."""
        had_document = self._layout is not None or self._open_token != 0
        if had_document:
            self._scheduler.close()
        self._open_token = 0
        self._reset_state()
        if had_document:
            self.document_closed.emit()

    def shutdown(self) -> None:
        self.close_document()
        self._night_scheduler.shutdown()
        self._scheduler.shutdown()

    def _reset_state(self) -> None:
        self.stop_autoscroll()
        self._cache.clear()
        self._render_key = 0
        self._sizes_pt = []
        had_preview = bool(self._preview)
        self._preview = {}
        if had_preview:
            self.rotation_preview_changed.emit(False)
        self._layout = None
        self._widths_px = []
        self._images.clear()
        self._fallback_images.clear()
        self._drop_night()
        self._pending.clear()
        self._failed.clear()
        self._match_rects = {}
        self._active_match = None
        self._current_page = 0
        self._update_scrollbars()
        self.viewport().update()

    def _on_opened(self, token: int, sizes: list[tuple[float, float]]) -> None:
        if token != self._open_token:
            return
        self._sizes_pt = list(sizes)
        self._rebuild_layout()
        self._current_page = 1
        self._set_scroll(0)
        self.document_loaded.emit(len(sizes), list(sizes))
        self.current_page_changed.emit(1)
        self._refresh()

    def _on_open_failed(self, token: int, error: object) -> None:
        if token == self._open_token:
            self.document_failed.emit(error)

    # -- disposición y desplazamiento ---------------------------------------------------------

    def _rebuild_layout(self) -> None:
        if not self._sizes_pt:
            self._layout = None
            self._widths_px = []
        else:
            scale = self._zoom.scale
            sizes = [self._display_size_pt(index) for index in range(len(self._sizes_pt))]
            heights = [max(1, round(h * scale)) for _, h in sizes]
            self._widths_px = [max(1, round(w * scale)) for w, _ in sizes]
            self._layout = PageLayout(tuple(heights), gap_px=GAP_PX)
        self._update_scrollbars()
        self.viewport().update()

    def _content_size(self) -> tuple[int, int]:
        if self._layout is None:
            return 0, 0
        return (
            max(self._widths_px) + 2 * MARGIN_PX,
            self._layout.total_height_px + 2 * MARGIN_PX,
        )

    def _update_scrollbars(self) -> None:
        width, height = self._content_size()
        viewport = self.viewport()
        vbar, hbar = self.verticalScrollBar(), self.horizontalScrollBar()
        vbar.setRange(0, max(0, height - viewport.height()))
        vbar.setPageStep(max(1, viewport.height()))
        hbar.setRange(0, max(0, width - viewport.width()))
        hbar.setPageStep(max(1, viewport.width()))
        self._refresh_cursor()

    def _set_scroll(self, value: int) -> None:
        self._programmatic_scroll = True
        try:
            self.verticalScrollBar().setValue(value)
        finally:
            self._programmatic_scroll = False

    def _page_at_scroll(self) -> int:
        """Página (base 1) que contiene el borde superior del viewport."""
        layout = self._layout
        if layout is None:
            return 0
        vbar = self.verticalScrollBar()
        if vbar.maximum() > 0 and vbar.value() >= vbar.maximum():
            return self.total_pages
        first, _ = layout.visible_range(vbar.value() - MARGIN_PX, 1)
        return first + 1

    def _on_scrolled(self, _value: int) -> None:
        if self._layout is None:
            return
        if not self._programmatic_scroll:
            page = self._page_at_scroll()
            if page != self._current_page:
                self._current_page = page
                self.current_page_changed.emit(page)
        self._refresh()
        self.viewport().update()

    # -- rueda y arrastre -------------------------------------------------------------------

    def set_zoom_locked(self, locked: bool) -> None:
        """Bloquea el zoom con Ctrl+rueda (por ejemplo, mientras hay una operación activa)."""
        self._zoom_locked = locked

    def can_pan(self) -> bool:
        """``True`` si la página no cabe en el área visible y se puede arrastrar."""
        return self.horizontalScrollBar().maximum() > 0 or self.verticalScrollBar().maximum() > 0

    def wheelEvent(self, event: QWheelEvent) -> None:
        modifiers = event.modifiers()
        delta = event.angleDelta()
        steps = delta.y() or delta.x()
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            # Ctrl+rueda: zoom un paso por cada muesca, dentro de los límites de ZoomConfig.
            if not self._zoom_locked and self._layout is not None and steps:
                (self.zoom_in if steps > 0 else self.zoom_out)()
            event.accept()
            return
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            # Shift+rueda: desplazamiento horizontal (Windows deja el giro en el eje vertical).
            bar = self.horizontalScrollBar()
            bar.setValue(bar.value() - steps)
            event.accept()
            return
        super().wheelEvent(event)

    def _refresh_cursor(self) -> None:
        if self._pan_origin is not None:
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
        elif self.can_pan():
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.viewport().unsetCursor()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._auto_origin is not None:  # cualquier clic detiene el desplazamiento rápido
            self.stop_autoscroll()
            event.accept()
            return
        if event.button() is Qt.MouseButton.MiddleButton and self._layout is not None:
            self.start_autoscroll(event.position().toPoint())
            self._auto_held = True
            event.accept()
            return
        if event.button() is Qt.MouseButton.LeftButton and self.can_pan():
            self._pan_origin = event.position().toPoint()
            self._pan_scroll = (
                self.horizontalScrollBar().value(),
                self.verticalScrollBar().value(),
            )
            self._refresh_cursor()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._auto_origin is not None:
            self._auto_pos = event.position().toPoint()
            delta = self._auto_pos - self._auto_origin
            if self._auto_held and max(abs(delta.x()), abs(delta.y())) > AUTOSCROLL_DEAD_ZONE_PX:
                self._auto_moved = True
            self.viewport().update()
            event.accept()
            return
        origin = self._pan_origin
        if origin is not None:
            offset = event.position().toPoint() - origin
            self.horizontalScrollBar().setValue(self._pan_scroll[0] - offset.x())
            self.verticalScrollBar().setValue(self._pan_scroll[1] - offset.y())
            event.accept()
            return
        self._refresh_cursor()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() is Qt.MouseButton.MiddleButton and self._auto_origin is not None:
            # Clic corto: sigue activo (se detiene con otro clic). Mantenido y movido: al soltar.
            self._auto_held = False
            if self._auto_moved:
                self.stop_autoscroll()
            event.accept()
            return
        if event.button() is Qt.MouseButton.LeftButton and self._pan_origin is not None:
            self._pan_origin = None
            self._refresh_cursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    # -- desplazamiento rápido con el botón central --------------------------------------------
    @property
    def autoscroll_active(self) -> bool:
        return self._auto_origin is not None

    def start_autoscroll(self, origin: QPoint) -> None:
        """Fija el origen en `origin` (coordenadas del viewport) y empieza a desplazar."""
        self._auto_origin = origin
        self._auto_pos = origin
        self._auto_held = False
        self._auto_moved = False
        self._auto_rest = QPointF(0.0, 0.0)
        self.setFocus(Qt.FocusReason.MouseFocusReason)  # para recibir Esc
        self.viewport().setCursor(Qt.CursorShape.SizeAllCursor)
        self._auto_timer.start()
        self.viewport().update()

    def stop_autoscroll(self) -> None:
        if self._auto_origin is None:
            return
        self._auto_origin = None
        self._auto_held = False
        self._auto_moved = False
        self._auto_timer.stop()
        self._refresh_cursor()
        self.viewport().update()

    def autoscroll_step(self) -> None:
        """Un paso del temporizador: mueve el scroll según la distancia al origen."""
        origin = self._auto_origin
        if origin is None:
            return
        delta = self._auto_pos - origin
        for bar, distance, vertical in (
            (self.verticalScrollBar(), delta.y(), True),
            (self.horizontalScrollBar(), delta.x(), False),
        ):
            speed = autoscroll_velocity(distance)
            if speed == 0.0 or bar.maximum() <= 0:
                continue
            rest = (self._auto_rest.y() if vertical else self._auto_rest.x()) + speed
            whole = int(rest)  # trunca hacia 0: conserva el resto fraccionario
            rest -= whole
            if vertical:
                self._auto_rest.setY(rest)
            else:
                self._auto_rest.setX(rest)
            if whole:
                bar.setValue(bar.value() + whole)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self._auto_origin is not None and event.key() == Qt.Key.Key_Escape:
            self.stop_autoscroll()
            event.accept()
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event: QFocusEvent) -> None:
        # También cubre perder el foco la ventana (ActiveWindowFocusReason).
        self.stop_autoscroll()
        super().focusOutEvent(event)

    def hideEvent(self, event: QHideEvent) -> None:
        self.stop_autoscroll()
        super().hideEvent(event)

    def _paint_autoscroll(self, painter: QPainter) -> None:
        origin = self._auto_origin
        if origin is None:
            return
        tokens = current_tokens()
        auto_fill, auto_border = QColor(tokens.surface), QColor(tokens.accent)
        auto_fill.setAlpha(_AUTO_FILL_ALPHA)
        auto_border.setAlpha(_AUTO_BORDER_ALPHA)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(auto_border, 1.5))
        painter.setBrush(auto_fill)
        painter.drawEllipse(origin, AUTOSCROLL_RADIUS_PX, AUTOSCROLL_RADIUS_PX)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(auto_border)
        c = QPointF(origin)
        reach, half = 11.0, 4.0
        directions = [(0.0, -1.0), (0.0, 1.0)]
        if self.horizontalScrollBar().maximum() > 0:
            directions += [(-1.0, 0.0), (1.0, 0.0)]
        for dx, dy in directions:
            tip = QPointF(c.x() + dx * reach, c.y() + dy * reach)
            base = QPointF(c.x() + dx * (reach - 5.0), c.y() + dy * (reach - 5.0))
            side = QPointF(-dy * half, dx * half)
            painter.drawPolygon(QPolygonF([tip, base + side, base - side]))
        painter.drawEllipse(origin, 2, 2)
        painter.restore()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._update_scrollbars()
        self._refresh()

    def go_to_page(self, page: int) -> None:
        """Desplaza hasta la página ``page`` (base 1), limitada al documento."""
        layout = self._layout
        if layout is None:
            return
        page = clamp_page(page, self.total_pages)
        self._set_scroll(layout.tops[page - 1])
        if page != self._current_page:
            self._current_page = page
            self.current_page_changed.emit(page)
        self._refresh()
        self.viewport().update()

    # -- vista previa del giro -----------------------------------------------------------------

    @property
    def rotation_preview(self) -> dict[int, int]:
        """Páginas (base 0) con giro de vista previa; el archivo en disco no cambia."""
        return dict(self._preview)

    def set_rotation_preview(self, pages: Iterable[int], angle: int) -> None:
        """Muestra ``pages`` giradas ``angle`` grados (0, 90, 180 o 270) solo en pantalla."""
        normalized = angle % 360
        preview = (
            {page: normalized for page in pages if 0 <= page < self.total_pages}
            if normalized
            else {}
        )
        if preview == self._preview:
            return
        anchor = self._anchor()
        was_active = bool(self._preview)
        self._preview = preview
        self._rebuild_layout()
        self._restore_anchor(anchor)
        self._refresh()
        if bool(preview) != was_active or preview:
            self.rotation_preview_changed.emit(bool(preview))

    def clear_rotation_preview(self) -> None:
        self.set_rotation_preview((), 0)

    def _display_size_pt(self, page_index: int) -> tuple[float, float]:
        width, height = self._sizes_pt[page_index]
        if self._preview.get(page_index, 0) in (90, 270):
            return height, width
        return width, height

    # -- zoom ---------------------------------------------------------------------------------

    def set_zoom(self, centi_percent: int) -> None:
        """Cambia el zoom: descarta la caché de otros zooms y los trabajos en curso."""
        level = clamp_zoom(ZoomLevel(centi_percent=max(1, centi_percent)), self._zoom_cfg)
        if level == self._zoom:
            return
        anchor = self._anchor()
        self._save_fallbacks()
        self._zoom = level
        self._scheduler.bump_generation()
        self._render_key = 0  # _refresh recalcula la escala de render y descarta otros zooms
        self._cache.invalidate_except(self._desired_render_key())
        self._images.clear()
        self._drop_night()
        self._pending.clear()
        self._failed.clear()
        self._rebuild_layout()
        self._restore_anchor(anchor)
        self.zoom_changed.emit(level.centi_percent)
        self._refresh()

    def zoom_in(self) -> None:
        self.set_zoom(zoom_in(self._zoom, self._zoom_cfg).centi_percent)

    def zoom_out(self) -> None:
        self.set_zoom(zoom_out(self._zoom, self._zoom_cfg).centi_percent)

    def fit_width(self) -> None:
        """Ajusta el ancho de la página actual al ancho disponible del viewport."""
        if self._layout is None:
            return
        page_index = max(0, self._current_page - 1)
        available = max(1, self.viewport().width() - 2 * MARGIN_PX)
        level = fit_width_zoom(self._display_size_pt(page_index)[0], available, self._zoom_cfg)
        self.set_zoom(level.centi_percent)

    def _anchor(self) -> tuple[int, float] | None:
        """Página superior y fracción ya recorrida de ella, para conservar la posición."""
        layout = self._layout
        if layout is None:
            return None
        page = max(0, self._current_page - 1)
        offset = self.verticalScrollBar().value() - layout.tops[page]
        return page, offset / layout.page_heights_px[page]

    def _restore_anchor(self, anchor: tuple[int, float] | None) -> None:
        layout = self._layout
        if layout is None or anchor is None:
            return
        page, fraction = anchor
        self._set_scroll(round(layout.tops[page] + fraction * layout.page_heights_px[page]))

    # -- renderizado perezoso ------------------------------------------------------------------

    def _window_to_request(self) -> list[int]:
        """Visibles primero, luego el búfer; nunca más páginas que la capacidad de la caché."""
        layout = self._layout
        if layout is None:
            return []
        first, last = layout.visible_range(
            self.verticalScrollBar().value() - MARGIN_PX, self.viewport().height()
        )
        window = visible_window(first, last, self.total_pages, self._buffer)
        center = (first + last) / 2
        ordered = sorted(window, key=lambda page: (not first <= page <= last, abs(page - center)))
        return ordered[: max(1, self._cache.capacity)]

    def _refresh(self) -> None:
        if self._layout is None:
            return
        wanted = self._window_to_request()
        keep = set(wanted)
        for page in [page for page in self._images if page not in keep]:
            del self._images[page]
        for page in [page for page in self._night_images if page not in self._images]:
            del self._night_images[page]
        zoom_key = self._sync_render_key()
        image_ratio = zoom_key / self._zoom.centi_percent
        generation = self._scheduler.generation
        # Páginas que salieron de la ventana sin renderizarse: pueden volver a pedirse al regresar.
        self._pending = {job for job in self._pending if job[0] in keep}
        jobs: list[tuple[int, int, int]] = []
        for page in wanted:
            if page in self._failed:
                continue
            cached = self._cache.get((page, zoom_key))  # también la marca como reciente
            if cached is not None:
                if page not in self._images:
                    self._images[page] = _to_image(cached, image_ratio)
                    if not self._night_mode:
                        self._fallback_images.pop(page, None)  # ya hay imagen nítida
                    self.viewport().update()
            elif page in self._images:
                continue
            else:
                jobs.append((page, zoom_key, generation))  # visibles primero, luego el búfer
        self._request_renders(jobs)
        self._schedule_night(wanted)  # prefiltra visibles y búfer para que el scroll no espere

    def _request_renders(self, jobs: list[tuple[int, int, int]]) -> None:
        """Pide al planificador las páginas faltantes, en orden de prioridad. Con
        ``replace_queue`` la cola entera se reemplaza (lo que ya no se ve se descarta); un
        planificador sin ella (dobles de prueba) recibe solo lo que aún no estaba pedido."""
        replace = getattr(self._scheduler, "replace_queue", None)
        if callable(replace):
            replace(jobs)
            self._pending.update(jobs)
            return
        for job in jobs:
            if job not in self._pending:
                self._pending.add(job)
                self._scheduler.submit(*job)

    @property
    def render_key(self) -> int:
        """Escala a la que se piden las páginas al motor (incluye el refuerzo HiDPI)."""
        return self._render_key

    def _desired_render_key(self) -> int:
        largest = max((max(w, h) for w, h in self._sizes_pt), default=0.0)
        return render_zoom_key(self._zoom.centi_percent, self.devicePixelRatioF(), largest)

    def _sync_render_key(self) -> int:
        """Si cambió la escala de render (zoom o pantalla con otro DPR), descarta lo anterior."""
        key = self._desired_render_key()
        if key != self._render_key:
            self._render_key = key
            self._save_fallbacks()
            self._scheduler.bump_generation()
            self._cache.invalidate_except(key)
            self._images.clear()
            self._drop_night()
            self._pending.clear()
        return key

    def _on_rendered(
        self, page: int, zoom_key: int, generation: int, result: RenderedPage | None
    ) -> None:
        self._pending.discard((page, zoom_key, generation))
        if self._layout is None or zoom_key != self._render_key:
            return
        failed = result is None
        if should_store(
            failed=failed,
            result_generation=generation,
            current_generation=self._scheduler.generation,
        ):
            assert result is not None
            self._cache.put((page, zoom_key), result)
            window = self.requested_window()
            if window is not None and page in window:
                self._images[page] = _to_image(result, zoom_key / self._zoom.centi_percent)
                if not self._night_mode:
                    self._fallback_images.pop(page, None)
                self._schedule_night([page])
        elif failed and generation == self._scheduler.generation:
            self._failed.add(page)  # se muestra el indicador de error; no se guarda
        self.viewport().update()

    # -- resaltado de búsqueda ----------------------------------------------------------------

    def set_search_highlights(
        self,
        matches: Iterable[tuple[int, BoundingBox]],
        active: tuple[int, int] | None = None,
    ) -> None:
        """Marca coincidencias (página base 0 y rectángulo en puntos de la página mostrada).

        ``active`` es (página base 0, posición entre las coincidencias de esa página) de la
        coincidencia destacada. Los rectángulos se escalan con el zoom al pintar.
        """
        grouped: dict[int, list[BoundingBox]] = {}
        for page, rect in matches:
            grouped.setdefault(page, []).append(rect)
        self._match_rects = grouped
        self._active_match = active
        self.viewport().update()

    def clear_search_highlights(self) -> None:
        if self._match_rects or self._active_match is not None:
            self._match_rects = {}
            self._active_match = None
            self.viewport().update()

    @property
    def has_search_highlights(self) -> bool:
        return bool(self._match_rects)

    def reveal_rect(self, page_index: int, rect: BoundingBox) -> None:
        """Desplaza el visor hasta que ``rect`` (puntos de la página mostrada) quede a la vista."""
        layout = self._layout
        if layout is None or not 0 <= page_index < self.total_pages:
            return
        scale = self._zoom.scale
        top = layout.tops[page_index] + round(rect.top * scale)
        bottom = layout.tops[page_index] + round(rect.bottom * scale)
        vbar = self.verticalScrollBar()
        view_h = max(1, self.viewport().height())
        if top < vbar.value() or bottom + 2 * MARGIN_PX > vbar.value() + view_h:
            self._set_scroll(max(0, top - view_h // 3))
        hbar = self.horizontalScrollBar()
        if hbar.maximum() > 0:
            left_pad = (max(self._widths_px) - self._widths_px[page_index]) // 2 + MARGIN_PX
            left = left_pad + round(rect.left * scale)
            right = left_pad + round(rect.right * scale)
            if left < hbar.value() or right > hbar.value() + self.viewport().width():
                hbar.setValue(max(0, (left + right - self.viewport().width()) // 2))
        page = page_index + 1  # la página actual es la de la coincidencia, aunque se vea parte de otra
        if page != self._current_page:
            self._current_page = page
            self.current_page_changed.emit(page)
        self._refresh()
        self.viewport().update()

    def _paint_matches(self, painter: QPainter, page: int, target: QRect) -> None:
        """Resaltado tipo marcador: ``Multiply`` sobre la hoja deja el texto negro intacto.

        Sin bordes: las coincidencias van en amarillo suave y la activa en ámbar más vivo, con
        esquinas redondeadas y un pequeño margen de respiro alrededor de cada palabra.
        """
        rects = self._match_rects.get(page)
        if not rects or self._preview.get(page, 0):
            return
        scale = self._zoom.scale
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        night = self._night_mode
        # Hoja clara: Multiply deja el texto negro intacto. Hoja nocturna: translúcido normal.
        painter.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_SourceOver
            if night
            else QPainter.CompositionMode.CompositionMode_Multiply
        )
        match_fill = NIGHT_MATCH_FILL if night else _MATCH_FILL
        active_fill = NIGHT_MATCH_ACTIVE_FILL if night else _MATCH_ACTIVE_FILL
        painter.setPen(Qt.PenStyle.NoPen)
        active_area: QRectF | None = None
        for position, box in enumerate(rects):
            area = QRectF(
                target.left() + box.left * scale,
                target.top() + box.top * scale,
                max(2.0, (box.right - box.left) * scale),
                max(2.0, (box.bottom - box.top) * scale),
            ).adjusted(-MATCH_PADDING_PX, -MATCH_PADDING_PX, MATCH_PADDING_PX, MATCH_PADDING_PX)
            if self._active_match == (page, position):
                active_area = area
            else:
                painter.setBrush(match_fill)
                painter.drawRoundedRect(area, MATCH_RADIUS_PX, MATCH_RADIUS_PX)
        if active_area is not None:  # la activa se pinta al final, por encima de las demás
            painter.setBrush(active_fill)
            painter.drawRoundedRect(active_area, MATCH_RADIUS_PX, MATCH_RADIUS_PX)
        painter.restore()
    # -- pintado --------------------------------------------------------------------------------

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self.viewport())
        # Suaviza solo cuando la imagen no coincide 1:1 con los píxeles físicos (DPR fraccionario
        # o tope de resolución alcanzado); a escala exacta no cambia nada.
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.fillRect(event.rect(), QColor(current_tokens().viewer_bg))
        layout = self._layout
        if layout is None:
            return
        scroll_y = self.verticalScrollBar().value()
        scroll_x = self.horizontalScrollBar().value()
        width, _ = self._content_size()
        left_pad = max(0, (self.viewport().width() - width) // 2)
        first, last = layout.visible_range(scroll_y - MARGIN_PX, self.viewport().height())
        for page in range(first, last + 1):
            page_w = self._widths_px[page]
            page_h = layout.page_heights_px[page]
            x = left_pad + (width - page_w) // 2 - scroll_x
            y = MARGIN_PX + layout.tops[page] - scroll_y
            self._paint_page(painter, page, QRect(x, y, page_w, page_h))
        self._paint_autoscroll(painter)
        painter.end()

    def _paint_page(self, painter: QPainter, page: int, target: QRect) -> None:
        # Sombra suave y borde alrededor de la hoja para que destaque sobre el fondo.
        tokens = current_tokens()
        light = default_light_tokens()  # el texto de relleno va sobre la hoja, que siempre es blanca
        painter.fillRect(target.translated(2, 2), QColor(tokens.border))
        image = self._page_image(page)
        angle = self._preview.get(page, 0)
        night = self._night_mode
        if image is None:  # sin imagen nítida: el respaldo del zoom anterior, si es del mismo modo
            fallback = self._fallback_images.get(page)
            if fallback is not None and fallback[0] == night:
                image = fallback[1]  # se escala suave al nuevo tamaño
        if image is not None and angle:
            self._paint_rotated(painter, image, target, angle)
        elif image is not None:
            painter.drawImage(target, image)
        else:
            painter.fillRect(target, NIGHT_BACKGROUND if night else _PAGE_FILL)
            # Si la página ya cargó y solo falta su copia nocturna, basta el fondo oscuro (sin
            # destello blanco ni texto); el repintado llega cuando el filtro termina.
            if not (night and page in self._images):
                if page in self._failed:
                    painter.setPen(NIGHT_ERROR_TEXT if night else QColor(light.error))
                    text = strings_es.Viewer.PAGE_ERROR.format(page=page + 1)
                else:
                    painter.setPen(NIGHT_PLACEHOLDER_TEXT if night else QColor(light.text_hint))
                    text = strings_es.Viewer.PAGE_PLACEHOLDER
                painter.drawText(target, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, text)
        self._paint_matches(painter, page, target)
        painter.setPen(QColor(tokens.accent if angle else tokens.border_strong))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(target.adjusted(0, 0, -1, -1))
        if angle:
            self._paint_preview_badge(painter, target)

    @staticmethod
    def _paint_rotated(painter: QPainter, image: QImage, target: QRect, angle: int) -> None:
        """Dibuja la página girada ``angle`` grados dentro de ``target`` (ya con lados cambiados)."""
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.translate(target.center().x() + 0.5, target.center().y() + 0.5)
        painter.rotate(angle)
        if angle in (90, 270):
            width, height = target.height(), target.width()
        else:
            width, height = target.width(), target.height()
        painter.drawImage(QRect(-width // 2, -height // 2, width, height), image)
        painter.restore()

    @staticmethod
    def _paint_preview_badge(painter: QPainter, target: QRect) -> None:
        text = strings_es.Ribbon.VIEWER_PREVIEW_BADGE
        tokens = current_tokens()
        metrics = painter.fontMetrics()
        badge = QRect(target.left() + 8, target.top() + 8, metrics.horizontalAdvance(text) + 16, 22)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(tokens.accent))
        painter.drawRoundedRect(badge, 11, 11)
        painter.setPen(QColor(tokens.on_accent))
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()
