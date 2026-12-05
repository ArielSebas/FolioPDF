"""Lectura nocturna: versión oscura de una página solo para mostrarla en pantalla.

Se invierte la luminosidad conservando el matiz (un verde sigue siendo verde, no morado) y se
acota el resultado a ``[NIGHT_BACKGROUND, NIGHT_TEXT]``: la hoja blanca queda en
``NIGHT_BACKGROUND`` y el texto negro en ``NIGHT_TEXT``, sin negro ni blanco puros, que cansan la
vista. La imagen original nunca se modifica: el PDF, la caché de páginas, la impresión y las
exportaciones no se ven afectados.

``filter_rgb_bytes`` trabaja solo con bytes (sin objetos de Qt) para poder ejecutarse en un
hilo secundario. Con numpy es una inversión por canal con tablas de consulta (sin aritmética
flotante por píxel); sin numpy se usa un método equivalente de Qt, que invierte los colores.
"""
from __future__ import annotations

from typing import Any, Final

from PySide6.QtGui import QColor, QImage, QPainter

try:
    import numpy as np
except ImportError:  # pragma: no cover - numpy llega con PyMuPDF y pdf2docx
    np = None  # type: ignore[assignment]

NIGHT_BACKGROUND: Final = QColor("#181E29")
NIGHT_TEXT: Final = QColor("#E2E8F0")
NIGHT_PLACEHOLDER_TEXT: Final = QColor("#94A3B8")
NIGHT_ERROR_TEXT: Final = QColor("#F87171")
# Resaltados de búsqueda sobre página oscura: translúcidos (SourceOver) para no tapar el texto
# claro. El texto E2E8F0 conserva un contraste de al menos 4.5:1 sobre ambos.
NIGHT_MATCH_FILL: Final = QColor(250, 204, 21, 95)
NIGHT_MATCH_ACTIVE_FILL: Final = QColor(251, 146, 60, 120)

HAS_NUMPY: Final = np is not None


def _channel_lut(low: int, high: int) -> Any:
    """Tabla de 256 bytes: ``0..255`` -> ``low..high`` (enteros, con redondeo)."""
    return np.array([low + (value * (high - low) + 127) // 255 for value in range(256)], dtype=np.uint8)


_LUT_R: Any = None
_LUT_G: Any = None
_LUT_B: Any = None
if np is not None:
    _LUT_R = _channel_lut(NIGHT_BACKGROUND.red(), NIGHT_TEXT.red())
    _LUT_G = _channel_lut(NIGHT_BACKGROUND.green(), NIGHT_TEXT.green())
    _LUT_B = _channel_lut(NIGHT_BACKGROUND.blue(), NIGHT_TEXT.blue())


def filter_rgb_bytes(
    pixels: bytes, width_px: int, height_px: int, bytes_per_line: int | None = None
) -> bytes:
    """Filtro nocturno sobre píxeles RGB de 3 bytes. Devuelve las filas sin relleno.

    ``bytes_per_line`` permite filas con relleno (como ``QImage.bytesPerLine()``). Lanza
    ``ValueError`` si los bytes no alcanzan para el tamaño indicado. No lo usa ningún objeto de
    Qt, así que es seguro en un hilo secundario.
    """
    row = width_px * 3
    stride = row if bytes_per_line is None else bytes_per_line
    if width_px <= 0 or height_px <= 0 or stride < row or len(pixels) < stride * height_px:
        raise ValueError("tamaño de imagen no válido para los bytes recibidos")
    if np is None:
        return _filter_bytes_without_numpy(pixels, width_px, height_px, stride)
    flat = np.frombuffer(pixels, dtype=np.uint8, count=stride * height_px)
    rgb = flat.reshape(height_px, stride)[:, :row].reshape(height_px, width_px, 3)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    inverted_max = 255 - mx  # uint8: nunca baja de 0
    out = np.empty((height_px, width_px, 3), dtype=np.uint8)
    # inv_c = (255 - max) + (c - min): invierte la luminosidad y deja igual la diferencia entre
    # canales (el matiz). Nunca pasa de 255 - min, así que no desborda.
    out[..., 0] = _LUT_R[inverted_max + (r - mn)]
    out[..., 1] = _LUT_G[inverted_max + (g - mn)]
    out[..., 2] = _LUT_B[inverted_max + (b - mn)]
    return out.tobytes()


def _filter_bytes_without_numpy(pixels: bytes, width_px: int, height_px: int, stride: int) -> bytes:
    image = QImage(pixels, width_px, height_px, stride, QImage.Format.Format_RGB888)
    filtered = _filter_with_qt(image)
    data, line = bytes(filtered.constBits()), filtered.bytesPerLine()
    return b"".join(data[y * line : y * line + width_px * 3] for y in range(height_px))


def _filter_with_qt(image: QImage) -> QImage:
    """Método de reserva con operaciones nativas de Qt: invierte y acota a ``[fondo, texto]``."""
    result = image.convertToFormat(QImage.Format.Format_RGB32)  # siempre una copia propia
    result.invertPixels(QImage.InvertMode.InvertRgb)
    painter = QPainter(result)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Lighten)
    painter.fillRect(result.rect(), NIGHT_BACKGROUND)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Darken)
    painter.fillRect(result.rect(), NIGHT_TEXT)
    painter.end()
    return result.convertToFormat(QImage.Format.Format_RGB888)


def image_from_rgb_bytes(pixels: bytes, width_px: int, height_px: int, device_pixel_ratio: float) -> QImage:
    """``QImage`` propia (sin compartir memoria) a partir de filas RGB sin relleno."""
    image = QImage(pixels, width_px, height_px, width_px * 3, QImage.Format.Format_RGB888).copy()
    image.setDevicePixelRatio(device_pixel_ratio)
    return image


def apply_night_reading_filter(image: QImage) -> QImage:
    """Copia de ``image`` en modo nocturno; ``image`` no cambia y conserva su ``devicePixelRatio``."""
    if image.isNull():
        return QImage(image)
    ratio = image.devicePixelRatio()
    if np is None:
        result = _filter_with_qt(image)
        result.setDevicePixelRatio(ratio)
        return result
    rgb = image.convertToFormat(QImage.Format.Format_RGB888)
    width, height = rgb.width(), rgb.height()
    data = filter_rgb_bytes(bytes(rgb.constBits()), width, height, rgb.bytesPerLine())
    return image_from_rgb_bytes(data, width, height, ratio)
