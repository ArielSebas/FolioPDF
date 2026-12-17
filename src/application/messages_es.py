"""Catálogo de mensajes en español: ``ErrorCode`` + parámetros -> Mensaje_Humano.

Cada mensaje dice qué ocurrió y qué hacer. Nunca incluye códigos, nombres de excepción ni
trazas. Los parámetros técnicos (``reason`` de lectura, ``cause`` de OCR) no se muestran.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Final

from application.ports.feedback import DeliveryStatus
from application.use_cases.common import ResultNotice
from domain.epub_to_pdf import LIMIT_KIND_EPUB_CONTENT
from domain.errors import ErrorCode, ErrorParams, FolioError
from application.input_problems import InputProblemsError
from domain.file_policy import LIMIT_KIND_PAGES, LIMIT_KIND_SIZE, InputProblem
from domain.paths import PathProblem

_Builder = Callable[[ErrorParams], str]

_KIB: Final = 1024
_MIB: Final = 1024 * 1024
_GIB: Final = 1024 * 1024 * 1024


def format_size(size_bytes: int) -> str:
    """Tamaño legible, redondeado hacia arriba para no subestimar el espacio necesario."""
    if size_bytes >= _GIB:
        return f"{-(-size_bytes * 10 // _GIB) / 10:.1f} GB".replace(".", ",")
    if size_bytes >= _MIB:
        return f"{-(-size_bytes // _MIB)} MB"
    return f"{max(1, -(-size_bytes // _KIB))} KB"


def _text(params: ErrorParams, key: str, default: str) -> str:
    value = params.get(key)
    return default if value is None or value == "" else str(value)


def _name(params: ErrorParams) -> str:
    return _text(params, "name", "el archivo")


def _quoted(params: ErrorParams) -> str:
    return f"«{_name(params)}»" if params.get("name") else "El archivo"


def _int(params: ErrorParams, key: str) -> int | None:
    value = params.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _pages(count: int) -> str:
    return "1 página" if count == 1 else f"{count} páginas"


def _page_out_of_bounds(params: ErrorParams) -> str:
    total = _int(params, "total")
    page = _int(params, "page")
    if total is None:
        return "Alguna página indicada no existe en el documento. Revisa los números de página."
    shown = f"La página {page}" if page is not None else "Alguna página indicada"
    return (
        f"{shown} no existe: el documento tiene {_pages(total)}. "
        f"Indica páginas entre 1 y {total}."
    )


def _total_hint(params: ErrorParams) -> str:
    total = _int(params, "total")
    if total is None:
        return ""
    return f" El documento tiene {_pages(total)}: indica páginas entre 1 y {total}."


def _empty_range(params: ErrorParams) -> str:
    return (
        "No indicaste ningún rango de páginas. Escribe las páginas, por ejemplo: 1-3, 5."
        + _total_hint(params)
    )


def _inverted_range(params: ErrorParams) -> str:
    rng = params.get("range")
    shown = f" «{rng}»" if rng else ""
    return (
        f"El rango{shown} está al revés: la primera página debe ser menor o igual que la última."
        + _total_hint(params)
    )


def _range_syntax(params: ErrorParams) -> str:
    position = _int(params, "position")
    where = f" en el carácter {position}" if position is not None else ""
    return (
        f"No se entiende el rango de páginas{where}. "
        "Usa números, guiones y comas, por ejemplo: 1-3, 5."
        + _total_hint(params)
    )

def _invalid_total(params: ErrorParams) -> str:
    return "El documento no tiene páginas que procesar. Abre otro archivo."


def _invalid_merge_count(params: ErrorParams) -> str:
    minimum = _int(params, "minimum")
    maximum = _int(params, "maximum")
    if minimum is None or maximum is None:
        return "La cantidad de archivos a unir no es válida. Revisa la lista."
    return f"Para unir necesitas entre {minimum} y {maximum} archivos PDF. Ajusta la lista."


def _invalid_image_count(params: ErrorParams) -> str:
    minimum = _int(params, "minimum")
    maximum = _int(params, "maximum")
    if minimum is None or maximum is None:
        return "La cantidad de imágenes no es válida. Revisa la lista."
    return f"Para crear el PDF necesitas entre {minimum} y {maximum} imágenes. Ajusta la lista."


def _invalid_jpg_quality(params: ErrorParams) -> str:
    minimum = _int(params, "minimum")
    maximum = _int(params, "maximum")
    if minimum is None or maximum is None:
        return "La calidad JPG no es válida. Elige un número entero."
    return f"La calidad JPG debe ser un número entero entre {minimum} y {maximum}."


def _invalid_page_input(params: ErrorParams) -> str:
    maximum = _int(params, "maximum")
    if maximum is None:
        return "Escribe un número de página válido."
    return f"Escribe un número entero de página entre 1 y {maximum}."


def _invalid_angle(params: ErrorParams) -> str:
    allowed = _text(params, "allowed", "90, 180, 270, -90, -180, -270")
    return f"El ángulo de giro no es válido. Elige uno de estos: {allowed}."


def _feedback_too_long(params: ErrorParams) -> str:
    maximum = _int(params, "maximum")
    excess = _int(params, "excess")
    if maximum is None or excess is None:
        return "El mensaje es demasiado largo. Acórtalo e inténtalo de nuevo."
    unit = "carácter" if excess == 1 else "caracteres"
    return f"El mensaje es demasiado largo: el máximo es {maximum} caracteres y sobran {excess} {unit}. Acórtalo."


def _invalid_metrics(params: ErrorParams) -> str:
    return "No se pudo analizar una página del documento. Inténtalo de nuevo con otro archivo."


def _invalid_threshold(params: ErrorParams) -> str:
    return "El umbral de detección de texto no es válido. Restablece la configuración."


def _file_empty(params: ErrorParams) -> str:
    return f"{_quoted(params)} está vacío. Elige un archivo con contenido."


def _not_a_pdf(params: ErrorParams) -> str:
    return f"{_quoted(params)} no es un PDF válido o está dañado. Elige otro archivo."


def _not_a_text_file(params: ErrorParams) -> str:
    return (
        f"{_quoted(params)} no es un archivo de texto Markdown válido. "
        "Guárdalo con codificación UTF-8 o elige otro archivo."
    )


def _invalid_epub(params: ErrorParams) -> str:
    return (
        f"{_quoted(params)} no es un libro EPUB válido o está dañado. "
        "Descárgalo de nuevo o elige otro archivo."
    )


def _epub_drm_protected(params: ErrorParams) -> str:
    return (
        f"{_quoted(params)} tiene protección anticopia (DRM) y no se puede convertir. "
        "Usa una copia del libro sin DRM."
    )


def _password_protected(params: ErrorParams) -> str:
    return (
        f"{_quoted(params)} está protegido con contraseña. "
        "Ábrelo con «Abrir PDF» e ingresa la contraseña, o usa «Quitar contraseña» "
        "en la pestaña Herramientas."
    )


def _password_too_long(params: ErrorParams) -> str:
    maximum = _int(params, "maximum")
    limit = f" de {maximum} caracteres" if maximum is not None else ""
    return f"La contraseña es demasiado larga: el máximo es{limit}. Escribe una más corta."


def _subject(params: ErrorParams) -> str:
    return f"El archivo {_quoted(params)}" if params.get("name") else "El archivo"


def _merge_encrypted(params: ErrorParams) -> str:
    return (
        f"{_subject(params)} está protegido con contraseña. "
        "Usa primero «Quitar contraseña» si deseas unirlo."
    )


def _insert_encrypted(params: ErrorParams) -> str:
    return (
        f"{_subject(params)} está protegido con contraseña o con restricciones, "
        "así que no se pueden insertar sus páginas. "
        "Usa primero «Quitar contraseña» si deseas insertarlo."
    )


def _pdf_not_protected(params: ErrorParams) -> str:
    return "Este PDF no tiene contraseña. No hay nada que quitar."


def _limit_exceeded(params: ErrorParams) -> str:
    kind = params.get("kind")
    limit = _int(params, "limit")
    who = _quoted(params)
    if kind == LIMIT_KIND_SIZE and limit is not None:
        return f"{who} supera el tamaño máximo permitido de {format_size(limit)}. Elige un archivo más pequeño."
    if kind == LIMIT_KIND_EPUB_CONTENT:
        return f"{who} contiene demasiados archivos o datos para abrirlo de forma segura. Elige otro archivo."
    if kind == LIMIT_KIND_PAGES and limit is not None:
        return f"{who} supera el máximo de {limit} páginas. Divide el documento o elige otro."
    return f"{who} supera el límite permitido. Elige otro archivo."


def _input_unreadable(params: ErrorParams) -> str:
    who = _quoted(params)
    reason = params.get("reason")
    if reason == InputProblem.NOT_FOUND:
        return f"{who} no existe. Comprueba que no se haya movido o borrado."
    if reason == InputProblem.NOT_A_FILE:
        return f"{who} no es un archivo (es una carpeta u otro elemento). Elige un archivo PDF."
    if reason == InputProblem.NO_PERMISSION:
        return f"No tienes permiso para leer {who}. Revisa los permisos o elige otro archivo."
    return f"No se pudo leer {who}. Comprueba que existe y que no está abierto en otro programa."

def _path_invalid(params: ErrorParams) -> str:
    reason = params.get("reason")
    detail = _text(params, "detail", "")
    if reason == PathProblem.EMPTY:
        return "Falta la ruta del archivo. Indica dónde guardarlo."
    if reason == PathProblem.INVALID_CHARACTER:
        shown = f" «{detail}»" if detail else ""
        return f"La ruta contiene un carácter no permitido{shown}. Quítalo e inténtalo de nuevo."
    if reason == PathProblem.RESERVED_NAME:
        shown = f" «{detail}»" if detail else ""
        return f"El nombre{shown} está reservado por Windows. Elige otro nombre."
    if reason == PathProblem.TOO_LONG:
        return "La ruta es demasiado larga. Elige una carpeta más cercana o un nombre más corto."
    if reason == PathProblem.NETWORK_PATH:
        return "El archivo está en una carpeta de red. Cópialo primero a tu equipo e inténtalo de nuevo."
    return "La ruta no es válida. Elige otra ubicación o nombre."


def _destination_exists(params: ErrorParams) -> str:
    who = f"«{_name(params)}»" if params.get("name") else "El archivo de destino"
    return f"{who} ya existe. Elige reemplazarlo, usar un nombre alternativo o cancelar."


def _insufficient_space(params: ErrorParams) -> str:
    needed = _int(params, "needed_bytes")
    if needed is None:
        return "No hay espacio suficiente en el disco. Libera espacio o elige otra unidad."
    return (
        f"No hay espacio suficiente en el disco: se necesitan unos {format_size(needed)}. "
        "Libera espacio o elige otra unidad."
    )


def _ocr_failed(params: ErrorParams) -> str:
    page = _int(params, "page")
    where = f"la página {page}" if page is not None else "una página"
    return (
        f"No se pudo reconocer el texto de {where}. "
        "Inténtalo de nuevo o continúa sin reconocimiento de texto si la opción está disponible."
    )


def _image_decode(params: ErrorParams) -> str:
    which = f"la imagen «{_name(params)}»" if params.get("name") else "una de las imágenes"
    return f"No se pudo abrir {which}. Comprueba que no esté dañada y que sea un formato admitido."


def _page_too_large(params: ErrorParams) -> str:
    page = _int(params, "page")
    which = f"La página {page}" if page is not None else "Una página"
    return (
        f"{which} es demasiado grande para procesarla de forma segura. "
        "En el visor, reduce el zoom. Si estás usando PDF a Word, puedes dejar esa "
        "página como imagen sin reconocer su texto."
    )


def _out_of_range(label: str, fallback: str) -> _Builder:
    def build(params: ErrorParams) -> str:
        minimum, maximum = _int(params, "minimum"), _int(params, "maximum")
        if minimum is None or maximum is None:
            return fallback
        return f"{label} debe ser un número entero entre {minimum} y {maximum}."

    return build


def _watermark_too_long(params: ErrorParams) -> str:
    maximum = _int(params, "maximum")
    limit = f" de {maximum} caracteres" if maximum is not None else ""
    return f"El texto de la marca de agua es demasiado largo: el máximo es{limit}. Acórtalo."


def _constant(text: str) -> _Builder:
    return lambda _params: text


_BUILDERS: Final[dict[ErrorCode, _Builder]] = {
    ErrorCode.EMPTY_RANGE: _empty_range,
    ErrorCode.INVERTED_RANGE: _inverted_range,
    ErrorCode.PAGE_OUT_OF_BOUNDS: _page_out_of_bounds,
    ErrorCode.RANGE_SYNTAX: _range_syntax,
    ErrorCode.INVALID_TOTAL_PAGES: _invalid_total,
    ErrorCode.CANNOT_DELETE_ALL: _constant(
        "No se pueden eliminar todas las páginas: el documento quedaría vacío. "
        "Deja al menos una página."
    ),
    ErrorCode.INVALID_ANGLE: _invalid_angle,
    ErrorCode.INVALID_MERGE_COUNT: _invalid_merge_count,
    ErrorCode.INVALID_JPG_QUALITY: _invalid_jpg_quality,
    ErrorCode.INVALID_PAGE_INPUT: _invalid_page_input,
    ErrorCode.INVALID_IMAGE_COUNT: _invalid_image_count,
    ErrorCode.INVALID_COMPRESSION_LEVEL: _constant(
        "El nivel de compresión elegido no es válido. Elige Ligera, Equilibrada o Máxima."
    ),
    ErrorCode.INVALID_COMPRESSION_STRENGTH: _constant(
        "La intensidad de compresión debe estar entre 1 y 100. "
        "Mueve el deslizador e inténtalo de nuevo."
    ),
    ErrorCode.INVALID_TARGET_SIZE: _constant(
        "No se entendió el peso objetivo. Escribe un número con su unidad, "
        "por ejemplo «1 MB» o «875 KB»."
    ),
    ErrorCode.CLIPBOARD_FAILED: _constant(
        "No se pudo copiar el mensaje al portapapeles. Inténtalo de nuevo o escríbelo a mano."
    ),
    ErrorCode.INVALID_START_NUMBER: _out_of_range(
        "El número inicial", "El número inicial no es válido. Escribe un número entero desde 1."
    ),
    ErrorCode.INVALID_FONT_SIZE: _out_of_range(
        "El tamaño de letra", "El tamaño de letra no es válido. Elige otro valor."
    ),
    ErrorCode.INVALID_MARGIN: _out_of_range("El margen", "El margen no es válido. Elige otro valor."),
    ErrorCode.INVALID_OPACITY: _out_of_range(
        "La opacidad", "La opacidad no es válida. Elige un porcentaje de la lista."
    ),
    ErrorCode.NO_PAGES_SELECTED: _constant(
        "No hay páginas para numerar con esa elección. Elige otro alcance o un rango distinto."
    ),
    ErrorCode.WATERMARK_TEXT_EMPTY: _constant(
        "Escribe el texto de la marca de agua. No puede estar vacío ni tener solo espacios."
    ),
    ErrorCode.WATERMARK_TEXT_TOO_LONG: _watermark_too_long,
    ErrorCode.WATERMARK_TEXT_UNSUPPORTED: _constant(
        "El texto de la marca de agua tiene caracteres que no se pueden dibujar. "
        "Usa letras, números y signos comunes."
    ),
    ErrorCode.FEEDBACK_EMPTY: _constant("Escribe tu sugerencia antes de enviarla."),
    ErrorCode.FEEDBACK_TOO_LONG: _feedback_too_long,
    ErrorCode.FEEDBACK_CATEGORY_INVALID: _constant(
        "La categoría elegida no es válida. Selecciona una de la lista."
    ),
    ErrorCode.INVALID_METRICS: _invalid_metrics,
    ErrorCode.INVALID_THRESHOLD: _invalid_threshold,
    ErrorCode.FILE_EMPTY: _file_empty,
    ErrorCode.NOT_A_PDF: _not_a_pdf,
    ErrorCode.NOT_A_TEXT_FILE: _not_a_text_file,
    ErrorCode.INVALID_EPUB: _invalid_epub,
    ErrorCode.EPUB_DRM_PROTECTED: _epub_drm_protected,
    ErrorCode.PASSWORD_PROTECTED: _password_protected,
    ErrorCode.MERGE_ENCRYPTED_NOT_ALLOWED: _merge_encrypted,
    ErrorCode.INSERT_ENCRYPTED_NOT_ALLOWED: _insert_encrypted,
    ErrorCode.PASSWORD_EMPTY: _constant(
        "Escribe una contraseña. No puede estar vacía ni tener solo espacios."
    ),
    ErrorCode.PASSWORD_TOO_LONG: _password_too_long,
    ErrorCode.PASSWORD_MISMATCH: _constant(
        "Las contraseñas no coinciden. Escríbelas de nuevo, igual en los dos campos."
    ),
    ErrorCode.PASSWORD_WRONG: _constant(
        "Contraseña incorrecta. Verifica mayúsculas y vuelve a intentarlo."
    ),
    ErrorCode.PDF_NOT_PROTECTED: _pdf_not_protected,
    ErrorCode.LIMIT_EXCEEDED: _limit_exceeded,
    ErrorCode.INPUT_UNREADABLE: _input_unreadable,
    ErrorCode.PATH_INVALID: _path_invalid,
    ErrorCode.DESTINATION_IS_SOURCE: _constant(
        "El destino es el mismo archivo de origen. Elige otro nombre o carpeta para no sobrescribirlo."
    ),
    ErrorCode.DESTINATION_EXISTS: _destination_exists,
    ErrorCode.DESTINATION_LOCKED: _constant(
        "No se puede escribir en el destino porque está en uso o protegido. "
        "Ciérralo en otros programas, elige otro nombre o cancela."
    ),
    ErrorCode.INSUFFICIENT_SPACE: _insufficient_space,
    ErrorCode.MERGE_VERIFICATION: _constant(
        "La unión no salió bien: el resultado no tiene todas las páginas esperadas. "
        "No se guardó nada. Inténtalo de nuevo."
    ),
    ErrorCode.OCR_UNAVAILABLE: _constant(
        "El reconocimiento de texto (OCR) no está disponible en este equipo. "
        "Instálalo o continúa sin él si la opción está disponible."
    ),
    ErrorCode.OCR_FAILED: _ocr_failed,
    ErrorCode.SEARCHABLE_NEEDS_OCR: _constant(
        "Para crear un PDF con texto buscable hace falta el reconocimiento de texto (OCR), "
        "y no está disponible. Instálalo e inténtalo de nuevo."
    ),
    ErrorCode.NO_SCANNED_PAGES: _constant(
        "El documento no tiene páginas escaneadas que necesiten reconocimiento de texto. "
        "Puedes cancelar o continuar."
    ),
    ErrorCode.IMAGE_DECODE: _image_decode,
    ErrorCode.PAGE_TOO_LARGE: _page_too_large,
    ErrorCode.IMAGE_TOO_LARGE_DPI: _constant(
        "Con esa resolución las imágenes serían demasiado grandes. "
        "Elige una resolución menor (DPI) e inténtalo de nuevo."
    ),
    ErrorCode.OPERATION_CANCELLED: _constant(
        "Operación cancelada. No se guardó ningún archivo."
    ),
    ErrorCode.UNEXPECTED: _constant(
        "La operación falló por un problema inesperado. No se guardó ningún archivo. "
        "Inténtalo de nuevo y, si se repite, envíanos una sugerencia."
    ),
}

_DELIVERY: Final[dict[DeliveryStatus, str]] = {
    DeliveryStatus.OPENED: "Se abrió tu programa de correo con el mensaje listo para enviar.",
    DeliveryStatus.URL_TOO_LONG: (
        "El mensaje es demasiado largo para abrirlo en el correo. "
        "Usa «Copiar mensaje» y pégalo en un correo nuevo."
    ),
    DeliveryStatus.NO_MAIL_CLIENT: (
        "No se encontró un programa de correo. Usa «Copiar mensaje» y envíalo desde tu correo."
    ),
    DeliveryStatus.NOT_CONFIGURED: (
        "El envío de sugerencias no está configurado. Usa «Copiar mensaje» para guardarlo."
    ),
    DeliveryStatus.NO_BROWSER: (
        "No se pudo abrir el navegador. Usa «Copiar mensaje» y pégalo en "
        "github.com/ArielSebas/FolioPDF/issues."
    ),
}


_NOTICES: Final[dict[ResultNotice, str]] = {
    ResultNotice.SCANNED_PAGES_MAY_BE_IMAGES: (
        "Algunas páginas están escaneadas y, sin reconocimiento de texto, "
        "podrían quedar como imágenes en el documento de Word."
    ),
    ResultNotice.SCANNED_PAGES_WITHOUT_TEXT: (
        "Algunas páginas están escaneadas y, sin reconocimiento de texto, "
        "no aparecerán en el archivo convertido (Markdown o EPUB)."
    ),
    ResultNotice.PROTECTION_NOT_KEPT: (
        "El PDF original tenía contraseña, pero esta copia no la conserva. "
        "Usa «Proteger PDF» si quieres protegerla."
    ),
    ResultNotice.COMPLETED_WITHOUT_OCR: (
        "La operación se completó sin reconocimiento de texto (OCR). "
        "El texto de las páginas escaneadas puede no ser editable."
    ),
}


class MessageCatalog:
    """Convierte códigos de error y estados de entrega en mensajes para la persona usuaria."""

    def message(self, code: ErrorCode, params: ErrorParams | None = None) -> str:
        return _BUILDERS[code](params if params is not None else {})

    def message_for(self, error: FolioError) -> str:
        if isinstance(error, InputProblemsError):
            return "\n".join(self.message_for(problem) for problem in error.problems)
        return self.message(error.code, error.params)

    def delivery_message(self, status: DeliveryStatus) -> str:
        return _DELIVERY[status]

    def notice_message(self, notice: ResultNotice) -> str:
        return _NOTICES[notice]
