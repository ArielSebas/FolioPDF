"""Catálogo único de textos de interfaz en español, agrupado por vista.

Ningún otro módulo de ``ui`` define textos visibles. Los mensajes de error y de entrega
salen de ``application.messages_es``. Los textos no incluyen códigos ni jerga técnica.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Final

RIBBON_TOOLTIP_MAX_CHARS: Final = 80
OCR_TOOLTIP_MAX_CHARS: Final = 120

APP_NAME: Final = "FolioPDF"


@dataclass(frozen=True)
class ToolText:
    """Etiqueta de un botón, su tooltip y el atajo de teclado (si tiene)."""

    label: str
    tooltip: str
    shortcut: str | None = None

    def tooltip_with_shortcut(self) -> str:
        """Tooltip que muestra el atajo entre paréntesis cuando existe (req. 15.12)."""
        if self.shortcut is None:
            return self.tooltip
        return f"{self.tooltip} ({self.shortcut})"


class Ribbon:
    TAB_HOME: Final = "Inicio / Ver"
    TAB_MERGE: Final = "Unir"
    TAB_ORGANIZE: Final = "Cortar y Organizar"
    TAB_CONVERT: Final = "Convertir"
    TABS: Final = (TAB_HOME, TAB_MERGE, TAB_ORGANIZE, TAB_CONVERT)

    FEEDBACK: Final = ToolText("Sugerencias", "Cuéntanos una idea o un problema")
    NEEDS_DOCUMENT_TOOLTIP: Final = "Primero abre un PDF para usar esta herramienta"

    OPEN: Final = ToolText("Abrir", "Abre un archivo PDF", "Ctrl+O")
    PREVIOUS_PAGE: Final = ToolText("Anterior", "Va a la página anterior")
    NEXT_PAGE: Final = ToolText("Siguiente", "Va a la página siguiente")
    ZOOM_IN: Final = ToolText("Acercar", "Aumenta el tamaño de la página", "Ctrl++")
    ZOOM_OUT: Final = ToolText("Alejar", "Reduce el tamaño de la página", "Ctrl+-")
    FIT_WIDTH: Final = ToolText("Ajustar al ancho", "Ajusta la página al ancho de la ventana")

    MERGE: Final = ToolText("Unir PDFs", "Junta varios PDF en un solo archivo")
    MOVE_UP: Final = ToolText("Subir", "Sube el archivo seleccionado en la lista")
    MOVE_DOWN: Final = ToolText("Bajar", "Baja el archivo seleccionado en la lista")
    REMOVE_FILE: Final = ToolText("Quitar", "Quita el archivo seleccionado de la lista")

    SPLIT: Final = ToolText("Cortar páginas", "Divide el PDF en archivos por rangos de páginas")
    EXTRACT: Final = ToolText("Extraer páginas", "Guarda en un PDF nuevo solo las páginas elegidas")
    DELETE: Final = ToolText("Eliminar páginas", "Quita las páginas elegidas y guarda una copia")
    ROTATE: Final = ToolText("Girar páginas", "Gira las páginas elegidas y guarda una copia")

    TO_WORD: Final = ToolText("PDF a Word", "Convierte el PDF en un documento de Word")
    MAKE_SEARCHABLE: Final = ToolText("PDF buscable", "Reconoce el texto de un PDF escaneado")
    TO_IMAGES: Final = ToolText("PDF a imágenes", "Guarda cada página como imagen PNG o JPG")
    FROM_IMAGES: Final = ToolText("Imágenes a PDF", "Crea un PDF a partir de imágenes PNG o JPG")

    TOOLS: Final = (
        OPEN, PREVIOUS_PAGE, NEXT_PAGE, ZOOM_IN, ZOOM_OUT, FIT_WIDTH,
        MERGE, MOVE_UP, MOVE_DOWN, REMOVE_FILE,
        SPLIT, EXTRACT, DELETE, ROTATE,
        TO_WORD, MAKE_SEARCHABLE, TO_IMAGES, FROM_IMAGES,
        FEEDBACK,
    )  # fmt: skip


class Welcome:
    TITLE: Final = "Bienvenido a FolioPDF"
    DROP_AREA: Final = "Arrastra aquí tus archivos PDF para abrirlos"
    OPEN_PDF: Final = ToolText("Abrir PDF", "Elige un PDF de tu equipo")
    TO_WORD: Final = ToolText("PDF a Word", "Elige un PDF y conviértelo a Word")
    MERGE: Final = ToolText("Unir PDFs", "Junta varios PDF en uno solo")
    SPLIT: Final = ToolText("Cortar páginas", "Elige un PDF y sepáralo por páginas")
    UNSUPPORTED_FILES: Final = (
        "Ese archivo no se puede abrir. Los formatos aceptados son PDF, PNG y JPG."
    )


class Viewer:
    PAGE_OF: Final = "Página {current} de {total}"
    ZOOM_PERCENT: Final = "{percent} %"
    ZOOM_LABEL: Final = "Zoom"
    THUMBNAILS: Final = "Miniaturas"
    PAGE_PLACEHOLDER: Final = "Cargando página…"
    OPEN_DIALOG_TITLE: Final = "Abrir PDF"
    OPEN_DIALOG_FILTER: Final = "Archivos PDF (*.pdf)"
    PAGE_RANGE_LABEL: Final = "Páginas"
    PAGE_RANGE_HINT: Final = "El documento tiene {total} páginas"


class OcrOptions:
    TITLE: Final = "Opciones de conversión a Word"
    AUTO: Final = ToolText(
        "Automático (recomendado)",
        "Reconoce el texto solo en las páginas escaneadas. Es lo más rápido.",
    )
    FORCE: Final = ToolText(
        "Forzar OCR",
        "Reconoce el texto en todas las páginas con contenido. Es más lento.",
    )
    DISABLED: Final = ToolText(
        "Sin OCR",
        "No reconoce texto. Las páginas escaneadas quedarán como imágenes.",
    )
    OPTIONS: Final = (AUTO, FORCE, DISABLED)


class Dialogs:
    ACCEPT: Final = "Aceptar"
    CANCEL: Final = "Cancelar"
    CLOSE: Final = "Cerrar"
    CHOOSE_FOLDER: Final = "Elegir carpeta"
    CHOOSE_FILE: Final = "Elegir archivo"
    SAVE_AS_TITLE: Final = "Guardar como"
    FILE_EXISTS_TITLE: Final = "El archivo ya existe"
    FILE_EXISTS_REPLACE: Final = "Reemplazar"
    FILE_EXISTS_KEEP_BOTH: Final = "Guardar con otro nombre"
    ERROR_TITLE: Final = "No se pudo completar"
    INFO_TITLE: Final = "Aviso"
    OPERATION_BUSY: Final = (
        "Ya hay una operación en curso con ese archivo. Espera a que termine o cancélala."
    )
    OPERATION_CANCELLED: Final = "La operación se canceló. Tus archivos originales no cambiaron."
    OPERATION_FAILED_PREFIX: Final = "La operación falló."
    CANCEL_OPERATION: Final = ToolText("Cancelar", "Detiene la operación en curso")
    CANCELLING: Final = "Cancelando…"
    PROGRESS_TITLE: Final = "Trabajando"
    PROGRESS_STARTING: Final = "Preparando…"
    PROGRESS_PERCENT: Final = "{percent} %"


class Confirmation:
    SUCCESS: Final = "Listo. La operación terminó correctamente."
    PATH_LABEL: Final = "Se guardó en:"
    OPEN_FILE: Final = ToolText("Abrir archivo", "Abre el resultado con su aplicación")
    OPEN_FOLDER: Final = ToolText("Abrir carpeta", "Abre la carpeta donde se guardó")
    CANNOT_OPEN: Final = (
        "No se pudo abrir el resultado. Comprueba que el archivo siga en su carpeta."
    )


class Feedback:
    TITLE: Final = "Enviar sugerencia"
    CATEGORY_LABEL: Final = "Tipo de mensaje"
    CATEGORY_IDEA: Final = "Idea"
    CATEGORY_PROBLEM: Final = "Problema"
    CATEGORY_IMPROVEMENT: Final = "Mejora"
    MESSAGE_PLACEHOLDER: Final = "Cuéntanos qué te gustaría mejorar o qué salió mal"
    COUNTER: Final = "{used} / {max}"
    COUNTER_EXCESS: Final = "Sobran {excess} caracteres"
    EMPTY_HINT: Final = "Escribe un mensaje"
    SEND_BY_MAIL: Final = ToolText("Enviar por correo", "Abre tu programa de correo con el mensaje")
    COPY: Final = ToolText("Copiar mensaje", "Copia el mensaje para que lo pegues donde quieras")
    COPIED: Final = "Mensaje copiado"
    NOT_CONFIGURED: Final = (
        "El envío por correo no está disponible en este equipo. Usa «Copiar mensaje»."
    )
    PRIVACY_NOTE: Final = "Solo se envía lo que escribes y la versión de la aplicación."
    COPIED_VISIBLE_MS: Final = 3000
