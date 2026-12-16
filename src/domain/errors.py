"""Errores del dominio.

Los errores son datos: llevan un ``ErrorCode`` y parámetros tipados, sin texto de usuario.
La conversión a mensajes en español vive en ``application/messages_es.py``.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum, unique

ErrorParams = Mapping[str, str | int]


@unique
class ErrorCode(StrEnum):
    EMPTY_RANGE = "EMPTY_RANGE"
    INVERTED_RANGE = "INVERTED_RANGE"
    PAGE_OUT_OF_BOUNDS = "PAGE_OUT_OF_BOUNDS"
    RANGE_SYNTAX = "RANGE_SYNTAX"
    INVALID_TOTAL_PAGES = "INVALID_TOTAL_PAGES"
    CANNOT_DELETE_ALL = "CANNOT_DELETE_ALL"
    INVALID_ANGLE = "INVALID_ANGLE"
    INVALID_MERGE_COUNT = "INVALID_MERGE_COUNT"
    INVALID_JPG_QUALITY = "INVALID_JPG_QUALITY"
    INVALID_IMAGE_COUNT = "INVALID_IMAGE_COUNT"
    INVALID_PAGE_INPUT = "INVALID_PAGE_INPUT"
    INVALID_COMPRESSION_LEVEL = "INVALID_COMPRESSION_LEVEL"
    INVALID_COMPRESSION_STRENGTH = "INVALID_COMPRESSION_STRENGTH"
    INVALID_TARGET_SIZE = "INVALID_TARGET_SIZE"
    INVALID_START_NUMBER = "INVALID_START_NUMBER"
    INVALID_FONT_SIZE = "INVALID_FONT_SIZE"
    INVALID_MARGIN = "INVALID_MARGIN"
    NO_PAGES_SELECTED = "NO_PAGES_SELECTED"
    WATERMARK_TEXT_EMPTY = "WATERMARK_TEXT_EMPTY"
    WATERMARK_TEXT_TOO_LONG = "WATERMARK_TEXT_TOO_LONG"
    WATERMARK_TEXT_UNSUPPORTED = "WATERMARK_TEXT_UNSUPPORTED"
    INVALID_OPACITY = "INVALID_OPACITY"
    FEEDBACK_EMPTY = "FEEDBACK_EMPTY"
    FEEDBACK_TOO_LONG = "FEEDBACK_TOO_LONG"
    FEEDBACK_CATEGORY_INVALID = "FEEDBACK_CATEGORY_INVALID"
    INVALID_METRICS = "INVALID_METRICS"
    INVALID_THRESHOLD = "INVALID_THRESHOLD"
    FILE_EMPTY = "FILE_EMPTY"
    NOT_A_PDF = "NOT_A_PDF"
    NOT_A_TEXT_FILE = "NOT_A_TEXT_FILE"
    INVALID_EPUB = "INVALID_EPUB"
    EPUB_DRM_PROTECTED = "EPUB_DRM_PROTECTED"
    PASSWORD_PROTECTED = "PASSWORD_PROTECTED"
    MERGE_ENCRYPTED_NOT_ALLOWED = "MERGE_ENCRYPTED_NOT_ALLOWED"
    INSERT_ENCRYPTED_NOT_ALLOWED = "INSERT_ENCRYPTED_NOT_ALLOWED"
    PASSWORD_EMPTY = "PASSWORD_EMPTY"
    PASSWORD_TOO_LONG = "PASSWORD_TOO_LONG"
    PASSWORD_MISMATCH = "PASSWORD_MISMATCH"
    PASSWORD_WRONG = "PASSWORD_WRONG"
    PDF_NOT_PROTECTED = "PDF_NOT_PROTECTED"
    LIMIT_EXCEEDED = "LIMIT_EXCEEDED"
    INPUT_UNREADABLE = "INPUT_UNREADABLE"
    PATH_INVALID = "PATH_INVALID"
    DESTINATION_IS_SOURCE = "DESTINATION_IS_SOURCE"
    DESTINATION_EXISTS = "DESTINATION_EXISTS"
    DESTINATION_LOCKED = "DESTINATION_LOCKED"
    INSUFFICIENT_SPACE = "INSUFFICIENT_SPACE"
    MERGE_VERIFICATION = "MERGE_VERIFICATION"
    OCR_UNAVAILABLE = "OCR_UNAVAILABLE"
    OCR_FAILED = "OCR_FAILED"
    SEARCHABLE_NEEDS_OCR = "SEARCHABLE_NEEDS_OCR"
    NO_SCANNED_PAGES = "NO_SCANNED_PAGES"
    IMAGE_DECODE = "IMAGE_DECODE"
    IMAGE_TOO_LARGE_DPI = "IMAGE_TOO_LARGE_DPI"
    PAGE_TOO_LARGE = "PAGE_TOO_LARGE"
    CLIPBOARD_FAILED = "CLIPBOARD_FAILED"
    OPERATION_CANCELLED = "OPERATION_CANCELLED"
    UNEXPECTED = "UNEXPECTED"


class FolioError(Exception):
    """Base de todos los errores de la aplicación."""

    code: ErrorCode
    params: ErrorParams

    def __init__(self, code: ErrorCode, params: ErrorParams | None = None) -> None:
        self.code = code
        self.params = dict(params) if params is not None else {}
        super().__init__(code.value)


class DomainError(FolioError):
    """Error de una regla de negocio."""


# --- Rangos de páginas -------------------------------------------------------------


class EmptyRange(DomainError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.EMPTY_RANGE)


class InvertedRange(DomainError):
    def __init__(self, range_text: str) -> None:
        self.range_text = range_text
        super().__init__(ErrorCode.INVERTED_RANGE, {"range": range_text})


class PageOutOfBounds(DomainError):
    def __init__(self, page: int, total: int) -> None:
        """``page`` es el número de página base 1 pedido; ``total`` las páginas del documento."""
        self.page = page
        self.total = total
        super().__init__(ErrorCode.PAGE_OUT_OF_BOUNDS, {"page": page, "total": total})


class InvalidRangeSyntax(DomainError):
    def __init__(self, position: int) -> None:
        """``position`` es la posición base 1 del primer carácter infractor."""
        self.position = position
        super().__init__(ErrorCode.RANGE_SYNTAX, {"position": position})


class InvalidTotalPages(DomainError):
    def __init__(self, total: int) -> None:
        self.total = total
        super().__init__(ErrorCode.INVALID_TOTAL_PAGES, {"total": total})


# --- Operaciones sobre páginas -----------------------------------------------------


class CannotDeleteAllPagesError(DomainError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.CANNOT_DELETE_ALL)


ALLOWED_ANGLES_TEXT = "90, 180, 270, -90, -180, -270"
_MAX_ANGLE_REPR_CHARS = 40


class InvalidAngleError(DomainError):
    def __init__(self, angle: object) -> None:
        """``angle`` es el valor rechazado: un entero no múltiplo de 90 o cualquier otro tipo.

        ``params["allowed"]`` lista los giros permitidos (y sus múltiplos de 90).
        """
        self.angle = angle
        shown: str | int = angle if type(angle) is int else repr(angle)[:_MAX_ANGLE_REPR_CHARS]
        super().__init__(
            ErrorCode.INVALID_ANGLE, {"angle": shown, "allowed": ALLOWED_ANGLES_TEXT}
        )


class InvalidMergeCountError(DomainError):
    def __init__(self, count: int, minimum: int, maximum: int) -> None:
        self.count = count
        self.minimum = minimum
        self.maximum = maximum
        super().__init__(
            ErrorCode.INVALID_MERGE_COUNT,
            {"count": count, "minimum": minimum, "maximum": maximum},
        )

class InvalidMetricsError(DomainError):
    def __init__(self, metric: str, value: int) -> None:
        """``metric`` es el nombre de la métrica inválida y ``value`` su valor."""
        self.metric = metric
        self.value = value
        super().__init__(ErrorCode.INVALID_METRICS, {"metric": metric, "value": value})

class InvalidThresholdError(DomainError):
    def __init__(self, threshold: int) -> None:
        self.threshold = threshold
        super().__init__(ErrorCode.INVALID_THRESHOLD, {"threshold": threshold})


# --- Archivos de entrada -----------------------------------------------------------


class FileEmptyError(DomainError):
    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(ErrorCode.FILE_EMPTY, {"name": name})


class NotAPdfError(DomainError):
    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(ErrorCode.NOT_A_PDF, {"name": name})


class NotATextFileError(DomainError):
    """El archivo Markdown es binario o no está codificado en UTF-8."""

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(ErrorCode.NOT_A_TEXT_FILE, {"name": name})


class InvalidEpubError(DomainError):
    """El archivo no es un EPUB válido: no es un ZIP, falta su estructura o está dañado."""

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(ErrorCode.INVALID_EPUB, {"name": name})


class EpubDrmProtectedError(DomainError):
    """El EPUB tiene protección anticopia (DRM): su contenido está cifrado y no se puede leer."""

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(ErrorCode.EPUB_DRM_PROTECTED, {"name": name})


class PasswordProtectedError(DomainError):
    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(ErrorCode.PASSWORD_PROTECTED, {"name": name})


class EncryptedMergeNotAllowedError(DomainError):
    """Unir rechaza todo PDF cifrado (con contraseña de apertura o solo de permisos), aunque la
    sesión recuerde su contraseña: así nunca se desprotege un archivo sin querer."""

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(ErrorCode.MERGE_ENCRYPTED_NOT_ALLOWED, {"name": name})


class EncryptedInsertNotAllowedError(DomainError):
    """Insertar páginas rechaza todo PDF externo cifrado (con contraseña de apertura o solo de
    permisos), aunque la sesión recuerde su contraseña: nunca se desprotege un archivo sin querer."""

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(ErrorCode.INSERT_ENCRYPTED_NOT_ALLOWED, {"name": name})


# --- Contraseñas de PDF (nunca llevan la contraseña: ni en el texto ni en los parámetros) ---
class PasswordEmptyError(DomainError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.PASSWORD_EMPTY)


class PasswordTooLongError(DomainError):
    def __init__(self, maximum: int) -> None:
        self.maximum = maximum
        super().__init__(ErrorCode.PASSWORD_TOO_LONG, {"maximum": maximum})


class PasswordMismatchError(DomainError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.PASSWORD_MISMATCH)


class WrongPasswordError(DomainError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.PASSWORD_WRONG)


class PdfNotProtectedError(DomainError):
    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(ErrorCode.PDF_NOT_PROTECTED, {"name": name})


class LimitExceededError(DomainError):
    def __init__(self, name: str, kind: str, limit: int) -> None:
        self.name = name
        self.kind = kind
        self.limit = limit
        super().__init__(ErrorCode.LIMIT_EXCEEDED, {"name": name, "kind": kind, "limit": limit})


class InputUnreadableError(DomainError):
    def __init__(self, name: str, reason: str) -> None:
        self.name = name
        self.reason = reason
        super().__init__(ErrorCode.INPUT_UNREADABLE, {"name": name, "reason": reason})


# --- Rutas y destinos --------------------------------------------------------------


class PathInvalidError(DomainError):
    def __init__(self, reason: str, detail: str | int = "") -> None:
        """``reason`` es un identificador estable (p. ej. ``TOO_LONG``) y ``detail`` el dato
        que lo explica: el carácter, el nombre reservado o la longitud."""
        self.reason = reason
        self.detail = detail
        super().__init__(ErrorCode.PATH_INVALID, {"reason": reason, "detail": detail})

class DestinationIsSourceError(DomainError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.DESTINATION_IS_SOURCE)


class DestinationExistsError(DomainError):
    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(ErrorCode.DESTINATION_EXISTS, {"name": name})


class DestinationLockedError(DomainError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.DESTINATION_LOCKED)


class InsufficientSpaceError(DomainError):
    def __init__(self, needed_bytes: int) -> None:
        self.needed_bytes = needed_bytes
        super().__init__(ErrorCode.INSUFFICIENT_SPACE, {"needed_bytes": needed_bytes})


class MergeVerificationError(DomainError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.MERGE_VERIFICATION)


# --- OCR e imágenes ----------------------------------------------------------------


class OcrUnavailableError(DomainError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.OCR_UNAVAILABLE)


class OcrPageError(DomainError):
    def __init__(self, page: int, cause: str) -> None:
        """``page`` es el número de página base 1; ``cause`` es la causa técnica abreviada."""
        self.page = page
        self.cause = cause
        super().__init__(ErrorCode.OCR_FAILED, {"page": page, "cause": cause})


class SearchableNeedsOcrError(DomainError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.SEARCHABLE_NEEDS_OCR)


class NoScannedPagesError(DomainError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.NO_SCANNED_PAGES)


class ImageDecodeError(DomainError):
    def __init__(self, name: str, reason: str) -> None:
        self.name = name
        self.reason = reason
        super().__init__(ErrorCode.IMAGE_DECODE, {"name": name, "reason": reason})


class ImageTooLargeDpiError(DomainError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.IMAGE_TOO_LARGE_DPI)


class PageTooLargeError(DomainError):
    def __init__(self, page: int) -> None:
        """``page`` es el número de página base 1 que superaría el límite de píxeles."""
        self.page = page
        super().__init__(ErrorCode.PAGE_TOO_LARGE, {"page": page})


class InvalidJpgQualityError(DomainError):
    def __init__(self, value: object, minimum: int, maximum: int) -> None:
        """``value`` es la calidad JPG rechazada; ``minimum`` y ``maximum`` el rango permitido."""
        self.value = value
        self.minimum = minimum
        self.maximum = maximum
        shown: str | int = value if type(value) is int else repr(value)[:_MAX_ANGLE_REPR_CHARS]
        super().__init__(
            ErrorCode.INVALID_JPG_QUALITY,
            {"value": shown, "minimum": minimum, "maximum": maximum},
        )


class InvalidImageCountError(DomainError):
    def __init__(self, count: int, minimum: int, maximum: int) -> None:
        self.count = count
        self.minimum = minimum
        self.maximum = maximum
        super().__init__(
            ErrorCode.INVALID_IMAGE_COUNT,
            {"count": count, "minimum": minimum, "maximum": maximum},
        )


class InvalidPageInputError(DomainError):
    def __init__(self, total: int) -> None:
        """La entrada de página no es un entero entre 1 y ``total`` (ambos incluidos)."""
        self.total = total
        super().__init__(
            ErrorCode.INVALID_PAGE_INPUT, {"minimum": 1, "maximum": total}
        )


class InvalidCompressionLevelError(DomainError):
    def __init__(self, value: object) -> None:
        """``value`` es el nivel rechazado (cualquier tipo); solo se conserva un resumen."""
        self.value = value
        super().__init__(
            ErrorCode.INVALID_COMPRESSION_LEVEL, {"value": repr(value)[:_MAX_ANGLE_REPR_CHARS]}
        )


class InvalidCompressionStrengthError(DomainError):
    def __init__(self, value: object) -> None:
        """``value`` es la intensidad rechazada (debe ser un entero de 1 a 100)."""
        self.value = value
        super().__init__(
            ErrorCode.INVALID_COMPRESSION_STRENGTH, {"value": repr(value)[:_MAX_ANGLE_REPR_CHARS]}
        )


class InvalidTargetSizeError(DomainError):
    def __init__(self, text: str) -> None:
        """``text`` es el peso objetivo escrito que no se entendió (o es 0 o enorme)."""
        self.text = text
        super().__init__(ErrorCode.INVALID_TARGET_SIZE, {"text": text[:_MAX_ANGLE_REPR_CHARS]})


# --- Numeración de páginas y marca de agua ---------------------------------------------
def _shown(value: object) -> str | int:
    return value if type(value) is int else repr(value)[:_MAX_ANGLE_REPR_CHARS]


def _range_params(value: object, minimum: int, maximum: int) -> dict[str, str | int]:
    return {"value": _shown(value), "minimum": minimum, "maximum": maximum}


class InvalidStartNumberError(DomainError):
    def __init__(self, value: object, minimum: int, maximum: int) -> None:
        """``value`` es el número inicial rechazado; ``minimum`` y ``maximum`` el rango válido."""
        self.value = value
        super().__init__(ErrorCode.INVALID_START_NUMBER, _range_params(value, minimum, maximum))


class InvalidFontSizeError(DomainError):
    def __init__(self, value: object, minimum: int, maximum: int) -> None:
        self.value = value
        super().__init__(ErrorCode.INVALID_FONT_SIZE, _range_params(value, minimum, maximum))


class InvalidMarginError(DomainError):
    def __init__(self, value: object, minimum: int, maximum: int) -> None:
        self.value = value
        super().__init__(ErrorCode.INVALID_MARGIN, _range_params(value, minimum, maximum))


class InvalidOpacityError(DomainError):
    def __init__(self, value: object, minimum: int, maximum: int) -> None:
        self.value = value
        super().__init__(ErrorCode.INVALID_OPACITY, _range_params(value, minimum, maximum))

class NoPagesSelectedError(DomainError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.NO_PAGES_SELECTED)


class WatermarkTextEmptyError(DomainError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.WATERMARK_TEXT_EMPTY)


class WatermarkTextTooLongError(DomainError):
    def __init__(self, length: int, maximum: int) -> None:
        self.length = length
        self.maximum = maximum
        super().__init__(ErrorCode.WATERMARK_TEXT_TOO_LONG, {"length": length, "maximum": maximum})


class WatermarkTextUnsupportedError(DomainError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.WATERMARK_TEXT_UNSUPPORTED)


# --- Sugerencias -------------------------------------------------------------------


class EmptyFeedbackError(DomainError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.FEEDBACK_EMPTY)


class FeedbackTooLongError(DomainError):
    def __init__(self, length: int, maximum: int) -> None:
        """``length`` son los caracteres tras sanitizar; ``excess`` los que sobran."""
        self.length = length
        self.maximum = maximum
        self.excess = length - maximum
        super().__init__(
            ErrorCode.FEEDBACK_TOO_LONG,
            {"length": length, "maximum": maximum, "excess": self.excess},
        )


class InvalidFeedbackCategoryError(DomainError):
    def __init__(self, category: object) -> None:
        self.category = category
        super().__init__(
            ErrorCode.FEEDBACK_CATEGORY_INVALID, {"category": repr(category)[:40]}
        )


class ClipboardError(DomainError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.CLIPBOARD_FAILED)


# --- Control de ejecución ----------------------------------------------------------


class OperationCancelledError(DomainError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.OPERATION_CANCELLED)


class UnexpectedError(DomainError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.UNEXPECTED)
