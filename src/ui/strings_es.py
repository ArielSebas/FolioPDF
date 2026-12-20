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
    TAB_TOOLS: Final = "Herramientas"
    TABS: Final = (TAB_HOME, TAB_MERGE, TAB_ORGANIZE, TAB_CONVERT, TAB_TOOLS)

    FEEDBACK: Final = ToolText("Sugerencias", "Cuéntanos una idea o un problema")
    ABOUT: Final = ToolText("?", "Acerca de FolioPDF")
    APPEARANCE: Final = ToolText(
        "Apariencia", "Cambia el tema (claro u oscuro) y el color de acento"
    )
    NEEDS_DOCUMENT_TOOLTIP: Final = "Primero abre un PDF para usar esta herramienta"

    CHANGE_PDF: Final = ToolText("Cambiar PDF", "Abre otro PDF y reemplaza el actual", "Ctrl+O")
    OPERATION_RUNNING_TOOLTIP: Final = "Espera a que termine la operación en curso"
    PREVIOUS_PAGE: Final = ToolText("Anterior", "Va a la página anterior")
    NEXT_PAGE: Final = ToolText("Siguiente", "Va a la página siguiente")
    ZOOM_IN: Final = ToolText("Acercar", "Aumenta el tamaño de la página", "Ctrl++")
    ZOOM_OUT: Final = ToolText("Alejar", "Reduce el tamaño de la página", "Ctrl+-")
    FIT_WIDTH: Final = ToolText("Ajustar al ancho", "Ajusta la página al ancho de la ventana")
    RECENT: Final = ToolText("Recientes", "Abre uno de los últimos PDF que usaste")
    SEARCH: Final = ToolText("Buscar", "Busca texto dentro del documento", "Ctrl+F")
    PRINT: Final = ToolText("Imprimir", "Imprime todo el documento o solo las páginas que elijas", "Ctrl+P")
    NIGHT_READING: Final = ToolText(
        "Lectura\nnocturna",
        "Oscurece las páginas en pantalla; no modifica el PDF",
        "Ctrl+Shift+N",
    )

    MERGE: Final = ToolText("Unir PDFs", "Junta varios PDF en un solo archivo")
    ADD_FILES: Final = ToolText("Agregar", "Agrega PDFs a la lista para unirlos")
    MOVE_UP: Final = ToolText("Subir", "Sube el archivo seleccionado en la lista")
    MOVE_DOWN: Final = ToolText("Bajar", "Baja el archivo seleccionado en la lista")
    REMOVE_FILE: Final = ToolText(
        "Quitar", "Quita de la lista los PDFs seleccionados (Supr)"
    )
    REMOVE_ALL: Final = ToolText("Quitar todo", "Vacía la lista de PDFs a unir. No borra archivos")
    MERGE_PAGES: Final = ToolText(
        "Páginas", "Elige qué páginas del PDF seleccionado se unen (por defecto, todas)"
    )
    MERGE_PAGES_NEEDS_ONE: Final = "Elige un solo PDF de la lista para escoger sus páginas"
    MERGE_PAGES_TIP_ALL: Final = "Elige qué páginas de «{name}» se unen (ahora: todas)"
    MERGE_PAGES_TIP_SOME: Final = "Elige qué páginas de «{name}» se unen (ahora: {label})"
    MERGE_SEL_ALL: Final = "Todas"
    MERGE_SEL_PAGES: Final = "Págs. {range}"
    MERGE_SEL_PAGE: Final = "Pág. {page}"
    MERGE_CARD_TIP_ALL: Final = "{path}\nPáginas: Todas"
    MERGE_CARD_TIP_SOME: Final = "{path}\nSelección: {count} de {total} págs. ({ranges})"
    MERGE_CARD_TIP_SOME_UNKNOWN: Final = "{path}\nSelección: {pages} ({ranges})"
    MERGE_PILL_COUNT: Final = "{count} de {total}"
    MERGE_PILL_PAGES: Final = "{count} págs."
    MERGE_PILL_PAGE: Final = "1 pág."

    SPLIT: Final = ToolText(
        "Dividir en PDFs", "Crea un PDF separado por cada rango indicado (1-3, 5 = 2 PDFs)"
    )
    EXTRACT: Final = ToolText(
        "Extraer a 1 PDF", "Junta todas las páginas indicadas en un único PDF nuevo"
    )
    DELETE: Final = ToolText("Eliminar páginas", "Quita las páginas elegidas y guarda una copia")
    INSERT_PAGES: Final = ToolText(
        "Insertar", "Inserta páginas de otros PDF, imágenes o capturas en este PDF"
    )
    ROTATE: Final = ToolText(
        "Girar páginas", "Gira 90° en pantalla (vacío = todas). La flecha ofrece más giros"
    )
    SAVE_ROTATION: Final = ToolText("Guardar giro", "Guarda la orientación actual en un nuevo PDF")
    DISCARD_PREVIEW: Final = ToolText("Descartar", "Descartar la vista previa del giro")
    SAVE_ROTATION_NEEDS_PREVIEW: Final = "Primero pulsa «Girar páginas» para ver el giro"

    TO_WORD: Final = ToolText("PDF a Word", "Convierte el PDF en un documento de Word")
    TO_MARKDOWN: Final = ToolText(
        "PDF a Markdown", "Convierte el PDF en un archivo de texto Markdown (.md)"
    )
    MARKDOWN: Final = ToolText("Markdown", "Convierte un PDF a Markdown o un archivo Markdown a PDF")
    FROM_MARKDOWN: Final = ToolText(
        "Markdown a PDF", "Crea un PDF a partir de un archivo Markdown (.md), sin internet"
    )
    EPUB: Final = ToolText("EPUB", "Convierte un PDF en libro EPUB o un libro EPUB en PDF")
    TO_EPUB: Final = ToolText(
        "PDF a EPUB", "Convierte el PDF en un libro EPUB para leer en un lector electrónico"
    )
    FROM_EPUB: Final = ToolText(
        "EPUB a PDF", "Crea un PDF a partir de un libro EPUB, sin internet"
    )
    MAKE_SEARCHABLE: Final = ToolText(
        "Detectar texto\n(escaneados)",  # 2 líneas en la cinta; el diálogo usa una sola
        "Agrega texto copiable y buscable a páginas escaneadas sin cambiar el PDF",
    )
    TO_IMAGES: Final = ToolText("PDF a imágenes", "Guarda cada página como imagen PNG o JPG")
    FROM_IMAGES: Final = ToolText("Imágenes a PDF", "Crea un PDF a partir de imágenes PNG o JPG")

    COMPRESS: Final = ToolText(
        "Comprimir PDF", "Reduce el peso del PDF para enviarlo por correo o WhatsApp"
    )
    PROTECT: Final = ToolText(
        "Proteger PDF", "Pone contraseña al PDF para que solo se abra con ella"
    )
    UNLOCK: Final = ToolText("Quitar contraseña", "Guarda una copia del PDF sin contraseña")
    NUMBER_PAGES: Final = ToolText(
        "Numerar páginas", "Agrega el número de página donde quieras, en una copia nueva"
    )
    WATERMARK: Final = ToolText(
        "Marca de agua", "Agrega un texto como CONFIDENCIAL o BORRADOR en las páginas"
    )
    SYMBOL_PREVIOUS: Final = "‹"
    SYMBOL_NEXT: Final = "›"
    SYMBOL_ZOOM_OUT: Final = "−"
    SYMBOL_ZOOM_IN: Final = "+"
    MERGE_NEEDS_TWO_TOOLTIP: Final = "Agrega al menos 2 PDFs a la lista para poder unirlos"
    MERGE_LIST_HINT: Final = "Arrastra aquí tus PDFs. Puedes cambiar su orden arrastrándolos."
    PAGE_INDICATOR: Final = "{current} / {total}"
    RANGE_PLACEHOLDER: Final = "Ejemplo: 1-3, 5"
    RANGE_TOTAL_HINT: Final = "de {total} páginas"
    RANGE_LABEL: Final = "Páginas:"
    RANGE_TOOLTIP: Final = "Escribe las páginas o elígelas en las miniaturas (Ctrl, Shift o arrastrar)"
    ROTATE_ANGLE_LABEL: Final = "Giro:"
    ROTATE_PREVIEW_BADGE: Final = "Vista previa sin guardar"
    ROTATE_PREVIEW_TOOLTIP: Final = (
        "El giro solo se ve en pantalla. Pulsa «Guardar giro» para guardarlo en un PDF nuevo."
    )
    VIEWER_PREVIEW_BADGE: Final = "Vista previa"
    ROTATE_OPTIONS: Final = (
        ("90° a la derecha", 90),
        ("180°", 180),
        ("90° a la izquierda", -90),
    )

    TOOLS: Final = (
        CHANGE_PDF, PREVIOUS_PAGE, NEXT_PAGE, ZOOM_IN, ZOOM_OUT, FIT_WIDTH, RECENT, SEARCH, PRINT,
        MERGE, ADD_FILES, REMOVE_FILE, REMOVE_ALL, MERGE_PAGES,
        SPLIT, EXTRACT, DELETE, INSERT_PAGES, ROTATE, SAVE_ROTATION, DISCARD_PREVIEW,
        TO_WORD, MARKDOWN, TO_MARKDOWN, FROM_MARKDOWN, EPUB, TO_EPUB, FROM_EPUB, MAKE_SEARCHABLE, TO_IMAGES, FROM_IMAGES,
        COMPRESS, PROTECT, UNLOCK, NUMBER_PAGES, WATERMARK,
        FEEDBACK,
    )  # fmt: skip

class MarkdownToPdfDialog:
    """Diálogo corto «Markdown a PDF»: tamaño de página y márgenes."""

    TITLE: Final = "Markdown a PDF"
    FILE_LABEL: Final = "Archivo:"
    PAGE_SIZE_LABEL: Final = "Tamaño de página:"
    PAGE_SIZE_A4: Final = "A4"
    PAGE_SIZE_LETTER: Final = "Carta"
    MARGINS_LABEL: Final = "Márgenes:"
    MARGINS_NARROW: Final = "Estrecho"
    MARGINS_NORMAL: Final = "Normal"
    MARGINS_WIDE: Final = "Amplio"
    OFFLINE_NOTE: Final = (
        "La conversión se hace en tu equipo, sin internet. "
        "Las imágenes de internet se omiten por seguridad."
    )
    CONVERT: Final = "Convertir a PDF"
    SKIPPED_IMAGES_ONE: Final = (
        "Se omitió 1 imagen porque era de internet o no se pudo usar. "
        "En su lugar se escribió su texto alternativo."
    )
    SKIPPED_IMAGES_MANY: Final = (
        "Se omitieron {count} imágenes porque eran de internet o no se pudieron usar. "
        "En su lugar se escribió su texto alternativo."
    )


class EpubToPdfDialog:
    """Diálogo corto «EPUB a PDF»: tamaño de página y tamaño de letra."""

    TITLE: Final = "EPUB a PDF"
    FILE_LABEL: Final = "Libro:"
    PAGE_SIZE_LABEL: Final = "Tamaño de página:"
    PAGE_SIZE_A4: Final = "A4"
    PAGE_SIZE_LETTER: Final = "Carta"
    FONT_SIZE_LABEL: Final = "Tamaño de letra:"
    FONT_SMALL: Final = "Pequeña"
    FONT_NORMAL: Final = "Normal"
    FONT_LARGE: Final = "Grande"
    OFFLINE_NOTE: Final = (
        "La conversión se hace en tu equipo, sin internet. "
        "Los libros con protección anticopia (DRM) no se pueden convertir."
    )
    CONVERT: Final = "Convertir a PDF"
    SUMMARY_PAGES_ONE: Final = "Se creó 1 página."
    SUMMARY_PAGES_MANY: Final = "Se crearon {count} páginas."
    SUMMARY_TOC_ONE: Final = "Se conservó el índice del libro (1 entrada)."
    SUMMARY_TOC_MANY: Final = "Se conservó el índice del libro ({count} entradas)."


class Appearance:
    """Diálogo «Apariencia»: tema claro u oscuro y color de acento."""

    TITLE: Final = "Apariencia"
    SECTION_THEME: Final = "Tema"
    SECTION_ACCENT: Final = "Color de acento"

    THEME_SYSTEM: Final = "Seguir a Windows (ahora: {mode})"
    SYSTEM_NOW_LIGHT: Final = "claro"
    SYSTEM_NOW_DARK: Final = "oscuro"
    THEME_LIGHT: Final = "Claro"
    THEME_DARK: Final = "Oscuro"

    ACCENT_DEFAULT: Final = "Azul de FolioPDF (predeterminado)"
    ACCENT_SYSTEM: Final = "Acento de Windows"
    ACCENT_SYSTEM_MISSING: Final = "Windows no informó un color; se usa el azul predeterminado"
    ACCENT_PRESET: Final = "Paleta predefinida"
    ACCENT_CUSTOM: Final = "Color personalizado"
    PRESET_NAMES: Final = {
        "blue": "Azul",
        "teal": "Verde azulado",
        "emerald": "Esmeralda",
        "violet": "Violeta",
        "amber": "Ámbar",
        "rose": "Rosa",
        "slate": "Gris pizarra",
    }

    CHOOSE_COLOR: Final = ToolText("Elegir color...", "Elige cualquier color de acento")
    COLOR_DIALOG_TITLE: Final = "Elige un color de acento"
    RESET: Final = ToolText("Restablecer", "Vuelve al tema de Windows y al azul de FolioPDF")
    CANCEL: Final = "Cancelar"
    SAVE: Final = ToolText("Guardar", "Guarda esta apariencia para la próxima vez")

    CONTRAST_ADJUSTED: Final = (
        "Ajustamos el color a {hex} para que el texto se lea bien sobre el fondo."
    )
    SAVE_FAILED: Final = (
        "La apariencia se aplicó mientras uses FolioPDF, pero no se pudo guardar. "
        "Cuando vuelvas a abrir el programa se verá como antes."
    )


class Print:
    """Impresión del documento actual (Ctrl+P)."""

    STAGE: Final = "Imprimiendo"
    PRINTER_UNAVAILABLE: Final = (
        "No se pudo usar la impresora. Revisa que esté encendida y conectada, "
        "o elige otra impresora, e inténtalo de nuevo."
    )
    PRINT_FAILED: Final = (
        "No se pudo terminar la impresión. Revisa la impresora e inténtalo de nuevo. "
        "Tu PDF no cambió."
    )
    TITLE: Final = "Imprimir"
    PRINTER_LABEL: Final = "Impresora"
    PAGES_LABEL: Final = "Páginas"
    PAGES_ALL: Final = "Todas las páginas (1–{total})"
    PAGES_CURRENT: Final = "Página actual (página {page})"
    PAGES_CUSTOM: Final = "Páginas personalizadas"
    CUSTOM_PLACEHOLDER: Final = "Ejemplo: 1-3, 5"
    CUSTOM_TOOLTIP: Final = "Escribe páginas sueltas o rangos separados por comas"
    COUNT_ONE: Final = "Se imprimirá 1 página"
    COUNT_MANY: Final = "Se imprimirán {count} páginas"
    RANGE_EMPTY: Final = "Escribe las páginas, por ejemplo: 1-3, 5"
    RANGE_INVALID: Final = "Rango no válido. Ejemplo: 1-3, 5 (hay {total} páginas)"
    COPIES_LABEL: Final = "Copias"
    ORIENTATION_LABEL: Final = "Orientación"
    ORIENTATION_AUTO: Final = "Automática (según cada página)"
    ORIENTATION_PORTRAIT: Final = "Vertical"
    ORIENTATION_LANDSCAPE: Final = "Horizontal"
    COLOR_LABEL: Final = "Color"
    COLOR_COLOR: Final = "Color"
    COLOR_GRAYSCALE: Final = "Escala de grises"
    NO_PRINTERS: Final = (
        "No hay impresoras disponibles. Instala o conecta una impresora para poder imprimir."
    )
    LOADING_PRINTERS: Final = "Cargando impresoras…"
    STATUS_OFFLINE: Final = "La impresora figura sin conexión en Windows."
    STATUS_PAUSED: Final = "La impresora está en pausa en Windows."
    STATUS_ATTENTION: Final = "La impresora requiere atención (sin papel, atasco o error)."
    MORE_OPTIONS: Final = ToolText(
        "Más opciones de impresora…", "Bandeja, doble cara y calidad, con las opciones de tu impresora"
    )
    PRINT_BUTTON: Final = "Imprimir"
    CANCEL_BUTTON: Final = "Cancelar"
    PREVIOUS: Final = ToolText("Anterior", "Muestra la hoja anterior de la selección")
    NEXT: Final = ToolText("Siguiente", "Muestra la hoja siguiente de la selección")
    PREVIEW_POSITION: Final = "Página {position} de {count} (hoja {page} del documento)"
    PREVIEW_NO_PAGES: Final = "No hay páginas para mostrar"
    PREVIEW_NO_PRINTER: Final = "Elige una impresora para ver la vista previa"
    PREVIEW_FAILED: Final = "No se pudo mostrar la vista previa de esta página. Aun así puedes imprimir."
    SUBSET_LABEL: Final = "Subconjunto"
    SUBSET_ALL: Final = "Todas"
    SUBSET_ODD: Final = "Solo impares"
    SUBSET_EVEN: Final = "Solo pares"
    SUBSET_TOOLTIP: Final = "Imprime solo las páginas impares o solo las pares de tu selección"
    SUBSET_EMPTY_ODD: Final = "No hay páginas impares en esa selección"
    SUBSET_EMPTY_EVEN: Final = "No hay páginas pares en esa selección"
    SUBSET_EMPTY: Final = "No hay páginas que coincidan con el filtro"
    PER_SHEET_LABEL: Final = "Páginas por hoja"
    PER_SHEET_ONE: Final = "1 página por hoja"
    PER_SHEET_TWO: Final = "2 páginas por hoja"
    PER_SHEET_FOUR: Final = "4 páginas por hoja"
    PER_SHEET_SIX: Final = "6 páginas por hoja"
    PER_SHEET_TOOLTIP: Final = "Junta varias páginas en una misma hoja para ahorrar papel"
    SCALE_LABEL: Final = "Escala"
    SCALE_FIT: Final = "Ajustar a la página"
    SCALE_ACTUAL: Final = "Tamaño real (100 %)"
    SCALE_TOOLTIP: Final = "Ajustar llena la hoja. Tamaño real imprime el tamaño exacto del PDF"
    SCALE_NUP_TOOLTIP: Final = "Con varias páginas por hoja se ajusta automáticamente"
    DUPLEX_LABEL: Final = "Doble cara"
    DUPLEX_NONE: Final = "Una cara"
    DUPLEX_LONG: Final = "Doble cara (borde largo)"
    DUPLEX_SHORT: Final = "Doble cara (borde corto)"
    DUPLEX_TOOLTIP: Final = "Imprime por las dos caras del papel si la impresora lo permite"
    DUPLEX_UNSUPPORTED: Final = (
        "Esta impresora no admite doble cara automática; "
        "usa «Solo impares» y «Solo pares»"
    )
    PREVIEW_POSITION_SHEET: Final = "Hoja {position} de {count} ({pages})"
    SHEET_PAGE_ONE: Final = "página {first}"
    SHEET_PAGES_RANGE: Final = "páginas {first}–{last}"
    SHEET_PAGES_LIST: Final = "páginas {list}"
    COUNT_NUP: Final = "{verb} {pages} en {sheets}"
    COUNT_NUP_VERB_ONE: Final = "Se imprimirá"
    COUNT_NUP_VERB_MANY: Final = "Se imprimirán"
    COUNT_PAGES_ONE: Final = "1 página"
    COUNT_PAGES_MANY: Final = "{count} páginas"
    COUNT_SHEETS_ONE: Final = "1 hoja"
    COUNT_SHEETS_MANY: Final = "{count} hojas"
    TOOLS: Final = (MORE_OPTIONS, PREVIOUS, NEXT)


class Search:
    """Barra «Buscar en el documento» (Ctrl+F)."""

    PLACEHOLDER: Final = "Buscar en el documento..."
    COUNT: Final = "{current} de {total}"
    COUNT_TRUNCATED: Final = "{current} de {total}+"
    NO_RESULTS: Final = "Sin resultados"
    SEARCHING: Final = "Buscando…"
    FAILED: Final = "No se pudo buscar"
    PREVIOUS: Final = ToolText("Anterior", "Va a la coincidencia anterior", "Shift+Enter / Shift+F3")
    NEXT: Final = ToolText("Siguiente", "Va a la siguiente coincidencia", "Enter / F3")
    CLOSE: Final = ToolText("Cerrar", "Cierra la búsqueda", "Esc")
    SYMBOL_CLOSE: Final = "×"
    FIELD_TOOLTIP: Final = "Escribe lo que buscas. Enter: siguiente. Shift+Enter: anterior"
    TOOLS: Final = (PREVIOUS, NEXT, CLOSE)

class Shortcuts:
    """Diálogo «Atajos de teclado», con los atajos agrupados por tema.

    Deben coincidir con los atajos registrados en MainWindow y con los gestos del visor y de las
    miniaturas (lo comprueba tests/unit/ui/test_about_dialog.py).
    """

    TITLE: Final = "Atajos de teclado"
    BUTTON: Final = ToolText("⌨", "Ver los atajos de teclado y gestos del ratón")
    GROUP_VIEWER: Final = "Visor y zoom"
    GROUP_SEARCH: Final = "Búsqueda"
    GROUP_THUMBNAILS: Final = "Miniaturas y selección"
    GROUP_MERGE: Final = "Unir e Imágenes a PDF"
    GROUPS: Final = (
        (
            GROUP_VIEWER,
            (
                ("Ctrl+O", "Abrir o cambiar de PDF"),
                ("Ctrl+P", "Imprimir documento"),
                ("Ctrl++  (o Ctrl+=)", "Acercar"),
                ("Ctrl+-", "Alejar"),
                ("Ctrl + rueda del ratón", "Acercar o alejar en el visor"),
                ("Clic central + mover", "Desplazamiento rápido en el visor"),
                ("Ctrl+Shift+N", "Lectura nocturna: oscurece las páginas solo en pantalla"),
            ),
        ),
        (
            GROUP_SEARCH,
            (
                ("Ctrl+F", "Buscar texto en el documento"),
                ("F3  /  Shift+F3", "Coincidencia siguiente / anterior"),
                ("Esc", "Cerrar la búsqueda"),
            ),
        ),
        (
            GROUP_THUMBNAILS,
            (
                ("Ctrl + clic", "Seleccionar o quitar páginas sueltas"),
                ("Shift + clic", "Seleccionar un rango de páginas"),
                ("Arrastrar", "Seleccionar varias páginas con el ratón"),
            ),
        ),
        (
            GROUP_MERGE,
            (
                ("Ctrl + clic", "Seleccionar o quitar archivos sueltos de la lista"),
                ("Shift + clic", "Seleccionar un rango de archivos"),
                ("Arrastrar desde el fondo", "Seleccionar varios archivos con un recuadro"),
                ("Arrastrar una tarjeta", "Cambiar el orden de los archivos"),
                ("Supr  /  Backspace", "Quitar de la lista los archivos seleccionados"),
            ),
        ),
    )


class MainWindow:
    TITLE: Final = "FolioPDF"
    DOCUMENT_TITLE: Final = "{name} - FolioPDF"


class Welcome:
    TITLE: Final = "Bienvenido a FolioPDF"
    DROP_AREA: Final = "Arrastra aquí tus archivos PDF para abrirlos"
    OPEN_PDF: Final = ToolText("Abrir PDF", "Elige un PDF de tu equipo")
    TO_WORD: Final = ToolText("PDF a Word", "Elige un PDF y conviértelo a Word")
    MERGE: Final = ToolText("Unir PDFs", "Junta varios PDF en uno solo")
    SPLIT: Final = ToolText("Dividir en PDFs", "Elige un PDF y divídelo en varios PDFs")
    UNSUPPORTED_FILES: Final = (
        "Ese archivo no se puede abrir. Los formatos aceptados son PDF, PNG y JPG."
    )


class Recent:
    """Historial de archivos recientes (bienvenida y menú «Recientes»)."""

    TITLE: Final = "Archivos recientes"
    CLEAR: Final = ToolText("Limpiar historial", "Vacía esta lista. No borra ningún PDF")
    EMPTY: Final = "Sin archivos recientes"
    MENU_ITEM: Final = "{name}  —  {folder}"


class MissingRecent:
    """Diálogo cuando un archivo reciente ya no está donde estaba."""

    TITLE: Final = "No se encontró el archivo"
    TEXT: Final = "No se encontró «{name}». Puede que lo hayan movido, renombrado o borrado."
    SEARCH: Final = ToolText(
        "Buscar en mis carpetas", "Busca el archivo en Escritorio, Documentos y Descargas"
    )
    LOCATE: Final = ToolText("Ubicar manualmente…", "Elige tú mismo dónde está el archivo")
    REMOVE: Final = ToolText("Quitar del historial", "Quita este archivo de la lista de recientes")
    OPEN_SELECTED: Final = ToolText("Abrir seleccionado", "Abre el archivo elegido de la lista")
    CANCEL: Final = "Cancelar"
    SEARCHING: Final = "Buscando…"
    FOUND_ONE: Final = "Encontré 1 archivo con ese nombre. Elígelo y confirma para abrirlo:"
    FOUND_MANY: Final = "Encontré {count} archivos con ese nombre. Elige cuál abrir:"
    NOT_FOUND: Final = (
        "No encontré ese archivo en tus carpetas. "
        "Puedes ubicarlo manualmente o quitarlo del historial."
    )
    TOOLS: Final = (SEARCH, LOCATE, REMOVE, OPEN_SELECTED)
    LOCATE_DIALOG_TITLE: Final = "Ubicar «{name}»"


class Viewer:
    PAGE_OF: Final = "Página {current} de {total}"
    ZOOM_PERCENT: Final = "{percent} %"
    ZOOM_LABEL: Final = "Zoom"
    THUMBNAILS: Final = "Miniaturas"
    THUMBNAILS_TOOLTIP: Final = "Clic: ir a la página. Ctrl, Shift o arrastrar: elegir varias"
    PAGE_PLACEHOLDER: Final = "Cargando página…"
    PAGE_ERROR: Final = "No se pudo mostrar la página {page}.\nSi es muy grande, reduce el zoom."
    PAGES_PANEL_TITLE: Final = "Páginas"
    TOC_PANEL_TITLE: Final = "Índice"
    PANEL_SWITCH_PAGES: Final = "Ver las miniaturas de las páginas"
    PANEL_SWITCH_TOC: Final = "Ver el índice del documento"
    TOC_EMPTY: Final = "Este documento no tiene índice"
    TOC_ITEM_TOOLTIP: Final = "{title} (página {page})"
    TOC_TOOLTIP: Final = "Haz clic en un título para ir a su página"
    PANEL_HIDE_PAGES: Final = "Ocultar panel de páginas"
    PANEL_SHOW_ALL_PAGES: Final = "Ver todas las páginas (oculta el documento)"
    PANEL_SHOW_PAGES: Final = "Mostrar panel de páginas"
    PANEL_SHOW_DOCUMENT: Final = "Mostrar documento"
    PAGE_INPUT_TOOLTIP: Final = "Escribe un número de página y pulsa Enter"
    PAGE_TOTAL: Final = "/ {total}"
    OPEN_DIALOG_TITLE: Final = "Abrir PDF"
    OPEN_DIALOG_FILTER: Final = "Archivos PDF (*.pdf)"
    PAGE_RANGE_LABEL: Final = "Páginas"
    PAGE_RANGE_HINT: Final = "El documento tiene {total} páginas"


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
    PROGRESS_PAGE_OF: Final = "{stage} · Página {done} de {total}"
    PROGRESS_ELAPSED: Final = "Tiempo transcurrido: {elapsed}"
    PROGRESS_ELAPSED_REMAINING: Final = (
        "Tiempo transcurrido: {elapsed} · Restante de esta etapa: ≈ {remaining}"
    )
    PROGRESS_ELAPSED_CALCULATING: Final = (
        "Tiempo transcurrido: {elapsed} · Calculando el tiempo restante…"
    )
    PROGRESS_CANCELLING_NOTE: Final = (
        "Cancelando… puede tardar unos segundos. Tiempo transcurrido: {elapsed}"
    )
    PROGRESS_REMAINING_SECONDS: Final = "{seconds} s"
    PROGRESS_REMAINING_MINUTES: Final = "{minutes} min"
    PROGRESS_REMAINING_HOURS: Final = "{hours} h {minutes} min"


class RangeDialog:
    TITLE: Final = "Elegir páginas"
    PROMPT: Final = "Escribe las páginas, por ejemplo: 1-3, 5"
    OPTIONAL_HINT: Final = "Si lo dejas vacío se usan todas las páginas."
    TOTAL_HINT: Final = "El documento tiene {total} páginas."


class ConflictDialog:
    TITLE: Final = "El archivo ya existe"
    TEXT: Final = "Ya existe un archivo llamado «{name}» en esa carpeta. ¿Qué quieres hacer?"
    ALTERNATIVE: Final = "Nombre alternativo: «{name}»"
    REPLACE: Final = "Reemplazar"
    USE_ALTERNATIVE: Final = "Usar nombre alternativo"
    CANCEL: Final = "Cancelar"
    LOCKED_TITLE: Final = "No se pudo guardar"
    LOCKED_TEXT: Final = (
        "No se pudo guardar el archivo. Ciérralo en el otro programa o elige otro nombre."
    )
    RETRY: Final = "Reintentar"
    CHOOSE_OTHER_NAME: Final = "Elegir otro nombre"


class OcrUnavailableDialog:
    TITLE: Final = "Reconocimiento de texto no disponible"
    CONTINUE_WITHOUT_OCR: Final = "Continuar sin OCR"
    CANCEL: Final = "Cancelar"


class WordDialog:
    TITLE: Final = "Opciones de conversión a Word"
    ANALYZING: Final = "Buscando páginas escaneadas…"
    RANGE_LABEL: Final = "Páginas (vacío = todas):"
    SCANNED_INTRO_ONE: Final = "Este PDF tiene 1 página escaneada (es una imagen)."
    SCANNED_INTRO: Final = "Este PDF tiene {count} páginas escaneadas (son imágenes)."
    OPTION_OCR: Final = ToolText(
        "Convertir a texto editable (OCR)",
        "Reconoce el texto de las páginas escaneadas para poder editarlo en Word.",
    )
    OPTION_KEEP: Final = ToolText(
        "Mantener todas las páginas escaneadas como imagen",
        "Las páginas escaneadas llegan a Word como imagen, sin reconocer texto. Es lo más rápido.",
    )
    PICKER_HINT: Final = (
        "Quita la marca de las páginas que quieras dejar como imagen, "
        "por ejemplo cédulas, fotos o capturas."
    )
    PICKER_COUNT: Final = "{selected} de {total} se convertirán a texto"
    PICKER_EMPTY: Final = "No hay páginas escaneadas en ese rango."
    MARK_ALL: Final = ToolText("Marcar todas", "Convierte a texto todas las páginas escaneadas")
    UNMARK_ALL: Final = ToolText("Desmarcar todas", "Deja todas las páginas escaneadas como imagen")
    PICKER_CAPTION: Final = "Página {page}"
    PICKER_ITEM_TOOLTIP: Final = "Marcada: se convierte a texto. Sin marca: queda como imagen."
    ADVANCED: Final = "Opciones avanzadas"
    FORCE_OCR: Final = ToolText(
        "Forzar OCR en todas las páginas",
        "Para PDF con texto defectuoso: reconoce el texto de todas las páginas. Es más lento.",
    )
    FORCE_OCR_NOTE: Final = "Se reconocerá el texto de todas las páginas del rango."
    CONTINUE: Final = "Continuar"
    CONVERT: Final = "Convertir"


class MarkdownDialog:
    """Diálogo «PDF a Markdown». Las páginas escaneadas sin OCR no aportan texto al ``.md``."""

    TITLE: Final = "PDF a Markdown"
    ANALYZING: Final = "Buscando páginas escaneadas…"
    RANGE_LABEL: Final = "Páginas (vacío = todas):"
    PAGE_BREAKS: Final = ToolText(
        "Separar páginas con una línea (---)",
        "Pone una línea horizontal entre el texto de una página y el de la siguiente.",
    )
    SCANNED_INTRO_ONE: Final = (
        "Este PDF tiene 1 página escaneada (es una imagen). "
        "Sin reconocer su texto, no aportará nada al archivo .md."
    )
    SCANNED_INTRO: Final = (
        "Este PDF tiene {count} páginas escaneadas (son imágenes). "
        "Sin reconocer su texto, no aportarán nada al archivo .md."
    )
    OPTION_OCR: Final = ToolText(
        "Reconocer su texto con OCR",
        "Lee el texto de las páginas escaneadas para incluirlo en el archivo Markdown.",
    )
    OPTION_SKIP: Final = ToolText(
        "Omitir las páginas escaneadas (sin texto)",
        "Las páginas escaneadas no aportan texto al archivo Markdown. Es lo más rápido.",
    )
    PICKER_HINT: Final = (
        "Quita la marca de las páginas que quieras omitir, por ejemplo fotos o capturas."
    )
    PICKER_COUNT: Final = "{selected} de {total} se reconocerán con OCR"
    PICKER_EMPTY: Final = "No hay páginas escaneadas en ese rango."
    MARK_ALL: Final = ToolText("Marcar todas", "Reconoce con OCR todas las páginas escaneadas")
    UNMARK_ALL: Final = ToolText("Desmarcar todas", "Omite todas las páginas escaneadas")
    PICKER_CAPTION: Final = "Página {page}"
    PICKER_ITEM_TOOLTIP: Final = "Marcada: se reconoce con OCR. Sin marca: se omite."
    ADVANCED: Final = "Opciones avanzadas"
    FORCE_OCR: Final = ToolText(
        "Forzar OCR en todas las páginas",
        "Para PDF con texto defectuoso: reconoce el texto de todas las páginas. Es más lento.",
    )
    FORCE_OCR_NOTE: Final = "Se reconocerá el texto de todas las páginas del rango."
    CONVERT: Final = "Convertir"


class EpubDialog:
    """Diálogo «PDF a EPUB». Mismos textos que ``MarkdownDialog`` para el rango y el OCR (el
    selector de páginas escaneadas los lee por nombre), más capítulos, título y autor."""

    TITLE: Final = "PDF a EPUB"
    ANALYZING: Final = "Buscando páginas escaneadas…"
    RANGE_LABEL: Final = "Páginas (vacío = todas):"
    SCANNED_INTRO_ONE: Final = (
        "Este PDF tiene 1 página escaneada (es una imagen). "
        "Sin reconocer su texto, no aportará nada al libro."
    )
    SCANNED_INTRO: Final = (
        "Este PDF tiene {count} páginas escaneadas (son imágenes). "
        "Sin reconocer su texto, no aportarán nada al libro."
    )
    OPTION_OCR: Final = ToolText(
        "Reconocer su texto con OCR",
        "Lee el texto de las páginas escaneadas para incluirlo en el libro.",
    )
    OPTION_SKIP: Final = ToolText(
        "Omitir las páginas escaneadas (sin texto)",
        "Las páginas escaneadas no aportan texto al libro. Es lo más rápido.",
    )
    PICKER_HINT: Final = MarkdownDialog.PICKER_HINT
    PICKER_COUNT: Final = MarkdownDialog.PICKER_COUNT
    PICKER_EMPTY: Final = MarkdownDialog.PICKER_EMPTY
    MARK_ALL: Final = MarkdownDialog.MARK_ALL
    UNMARK_ALL: Final = MarkdownDialog.UNMARK_ALL
    PICKER_CAPTION: Final = MarkdownDialog.PICKER_CAPTION
    PICKER_ITEM_TOOLTIP: Final = MarkdownDialog.PICKER_ITEM_TOOLTIP
    ADVANCED: Final = MarkdownDialog.ADVANCED
    FORCE_OCR: Final = MarkdownDialog.FORCE_OCR
    FORCE_OCR_NOTE: Final = MarkdownDialog.FORCE_OCR_NOTE
    CHAPTERS: Final = ToolText(
        "Dividir en capítulos por encabezados",
        "Crea un capítulo nuevo en cada título principal del documento.",
    )
    TITLE_LABEL: Final = "Título (opcional):"
    TITLE_PLACEHOLDER: Final = "Vacío: el del PDF o el nombre del archivo"
    AUTHOR_LABEL: Final = "Autor (opcional):"
    AUTHOR_PLACEHOLDER: Final = "Vacío: el del PDF"
    NOTE: Final = (
        "Las páginas escaneadas, las tablas y los diseños complejos se adaptan a un texto "
        "de lectura sencillo. Revisa el libro al terminar."
    )
    CONVERT: Final = "Convertir a EPUB"


class PagePicker:
    """Selector visual de páginas (cuadrícula de miniaturas) junto al campo «Páginas»."""
    HINT: Final = "Haz clic en las páginas que quieras. Con Shift + clic marcas un rango."
    ALL: Final = ToolText("Todas", "Marca todas las páginas")
    CLEAR: Final = ToolText("Limpiar", "Quita la selección (sin selección se usan todas)")
    COUNT_NONE: Final = "Sin selección: se usarán todas las páginas"
    COUNT: Final = "{count} de {total} páginas elegidas"
    ITEM_TOOLTIP: Final = "Clic: elegir o quitar. Shift + clic: marcar un rango"
    CAPTION: Final = "{page}"
class SearchableDialog:
    TITLE: Final = "Detectar texto (escaneados)"
    EXPLANATION: Final = (
        "Convierte páginas escaneadas (imágenes) en un PDF donde puedes copiar y buscar "
        "texto, sin cambiar su aspecto."
    )
    RANGE_LABEL: Final = "Páginas (vacío = todas):"
    RANGE_NOTE: Final = (
        "Si eliges páginas concretas, el resto del documento se conserva intacto en el PDF final."
    )
    CREATE: Final = "Crear PDF"
    ANALYZING: Final = "Buscando páginas escaneadas…"
    SCANNED_SUMMARY_ONE: Final = "Se detectó 1 página escaneada: {pages}"
    SCANNED_SUMMARY: Final = "Se detectaron {count} páginas escaneadas: {pages}"
    SELECT_SCANNED: Final = ToolText(
        "Elegir escaneadas", "Marca en el selector las páginas escaneadas detectadas"
    )


class CompressDialog:
    """Diálogo «Comprimir PDF» y resumen del resultado."""

    TITLE: Final = "Comprimir PDF"
    FILE_INFO: Final = "{name} · {pages} · {size}"
    PAGES_ONE: Final = "1 página"
    PAGES_MANY: Final = "{count} páginas"
    LEVEL_LOW: Final = ToolText(
        "Ligera — máxima calidad",
        "Ahorro moderado. Ideal para imprimir o para texto y gráficos finos.",
    )
    LEVEL_MEDIUM: Final = ToolText(
        "Equilibrada — recomendada",
        "Buen ahorro con buena calidad. Ideal para correo, WhatsApp o portales.",
    )
    LEVEL_HIGH: Final = ToolText(
        "Máxima — menor peso",
        "El menor peso; las fotos pierden algo de calidad. Ideal si hay un límite.",
    )
    LEVEL_CUSTOM: Final = ToolText(
        "Personalizada — forzar compresión",
        "Tú eliges la intensidad. Puede bajar mucho la calidad de fotos y escaneos.",
    )
    # Descripción corta bajo cada opción (el tooltip conserva la explicación completa).
    DESC_LOW: Final = "Poco ahorro, máxima calidad"
    DESC_MEDIUM: Final = "Buen ahorro y buena calidad"
    DESC_HIGH: Final = "Menor peso, algo menos de calidad"
    DESC_CUSTOM: Final = "Tú eliges la intensidad"
    CUSTOM_SOFT: Final = "Suave"
    CUSTOM_EXTREME: Final = "Extrema"
    CUSTOM_STRENGTH: Final = "Intensidad: {value} %"
    CUSTOM_SLIDER_TOOLTIP: Final = "A la derecha: archivo más liviano y menos calidad en imágenes"
    ESTIMATE_CALCULATING: Final = "Calculando peso estimado…"
    ESTIMATE_PROGRESS: Final = "Calculando peso estimado… {percent} %"
    TARGET_PROGRESS: Final = "Buscando intensidad para ≤ {target}… prueba {step} de {total} · {percent} %"
    ESTIMATE_RELEASE: Final = "Suelta para calcular el peso…"
    ESTIMATE_MANUAL_HINT: Final = "Este PDF es grande: el peso estimado se calcula solo si lo pides."
    ESTIMATE_REDUCED: Final = "Peso estimado: {size} (-{percent} % · ahorro de {saved})"
    ESTIMATE_TINY: Final = "Peso estimado: {size} (menos de 1 % · ahorro de {saved})"
    ESTIMATE_SAME: Final = "Peso estimado: {size} (no se reduciría más)"
    ESTIMATE_FAILED: Final = (
        "No se pudo calcular el peso estimado. Puedes comprimir igualmente."
    )
    ESTIMATE_CAPTION: Final = "Peso estimado"
    DETAIL_REDUCED: Final = "-{percent} % · ahorro de {saved}"
    DETAIL_TINY: Final = "menos de 1 % · ahorro de {saved}"
    DETAIL_SAME: Final = "no se reduciría más"
    DETAIL_ADJUSTED: Final = "ajustado a ≤ {target}"
    TARGET_LABEL: Final = "Peso objetivo:"
    TARGET_PLACEHOLDER: Final = "Ej: 1 MB o 875 KB"
    TARGET_FIELD_TOOLTIP: Final = "Escribe el peso que quieres lograr, por ejemplo 1 MB o 875 KB"
    TARGET_BUTTON: Final = ToolText(
        "Ajustar", "Busca la intensidad más suave que logre ese peso"
    )
    TARGET_INVALID: Final = "Escribe un tamaño con su unidad, por ejemplo «1 MB» o «875 KB»."
    TARGET_SEARCHING: Final = "Buscando intensidad para ≤ {target}…"
    DETAIL_UNREACHABLE: Final = "mínimo al 100 % · no llega a ≤ {target}"
    TARGET_ALREADY: Final = "Este PDF ya pesa {size}: cumple ≤ {target} sin comprimirlo."
    ESTIMATE_BUTTON: Final = ToolText(
        "Calcular peso", "Calcula el peso que tendría el PDF con la opción elegida"
    )
    CUSTOM_WARNING: Final = "La compresión forzada puede volver borrosas fotos y escaneos."
    NOTE: Final = "Conserva texto e índice · tu PDF original no cambia."
    COMPRESS: Final = "Comprimir"
    TOOLS: Final = (LEVEL_LOW, LEVEL_MEDIUM, LEVEL_HIGH, LEVEL_CUSTOM, ESTIMATE_BUTTON, TARGET_BUTTON)
    # Resumen al terminar (panel de confirmación)
    SUMMARY_REDUCED: Final = "{original} → {final} (-{percent} %)"
    SUMMARY_TINY: Final = "{original} → {final} (menos de 1 %)"
    SUMMARY_SAVED: Final = "Ahorro: {saved}"
    SUMMARY_ALREADY_OPTIMIZED: Final = (
        "Este PDF ya estaba optimizado y no se pudo reducir más. "
        "Se guardó una copia con el mismo peso ({size})."
    )
    SIZE_BYTES: Final = "{value} bytes"
    SIZE_KB: Final = "{value} KB"
    SIZE_MB: Final = "{value} MB"
    SIZE_GB: Final = "{value} GB"


class ProtectDialog:
    """Diálogo «Proteger PDF» (contraseña AES-256 y permisos)."""

    TITLE: Final = "Proteger PDF"
    INTRO: Final = "Elige una contraseña. Sin ella nadie podrá abrir este PDF."
    FILE_INFO: Final = "{name} · {pages}"
    PAGES_ONE: Final = "1 página"
    PAGES_MANY: Final = "{count} páginas"
    PASSWORD_LABEL: Final = "Contraseña"
    CONFIRM_LABEL: Final = "Confirmar contraseña"
    SHOW: Final = ToolText("Mostrar contraseñas", "Muestra u oculta lo que escribes")
    LENGTH_HINT: Final = "Hasta {maximum} caracteres."
    STRENGTH: Final = "Seguridad: {level}"
    STRENGTH_WEAK: Final = "débil"
    STRENGTH_FAIR: Final = "media"
    STRENGTH_STRONG: Final = "fuerte"
    STRENGTH_WEAK_HINT: Final = (
        "Es corta o simple. Puedes usarla, pero conviene una de 8 o más caracteres."
    )
    PERMISSIONS_LABEL: Final = "Con la contraseña, qué se podrá hacer:"
    ALLOW_PRINT: Final = ToolText("Permitir imprimir", "Si lo quitas, el PDF no se podrá imprimir")
    ALLOW_COPY: Final = ToolText(
        "Permitir copiar texto", "Si lo quitas, no se podrá copiar texto del PDF"
    )
    OFFLINE_WARNING: Final = (
        "FolioPDF trabaja 100 % sin conexión. "
        "Si olvidas esta contraseña, no se podrá recuperar el archivo."
    )
    NOTE: Final = "Se usa cifrado AES-256. Tu PDF original no cambia: se crea una copia protegida."
    PROTECT: Final = "Proteger"
    TOOLS: Final = (SHOW, ALLOW_PRINT, ALLOW_COPY)
    SUMMARY: Final = "Copia protegida con contraseña (AES-256). Tu PDF original no cambió."
    SUMMARY_RESTRICTED: Final = "No se permite: {restrictions}."
    RESTRICTION_PRINT: Final = "imprimir"
    RESTRICTION_COPY: Final = "copiar texto"
    RESTRICTION_JOIN: Final = " ni "


class PageNumbersDialog:
    """Diálogo «Numerar páginas»."""

    TITLE: Final = "Numerar páginas"
    FILE_INFO: Final = "{name} · {pages}"
    PAGES_ONE: Final = "1 página"
    PAGES_MANY: Final = "{count} páginas"
    POSITION_LABEL: Final = "Posición"
    POSITIONS: Final = (
        ("TOP_LEFT", "Arriba a la izquierda"),
        ("TOP_CENTER", "Arriba al centro"),
        ("TOP_RIGHT", "Arriba a la derecha"),
        ("BOTTOM_LEFT", "Abajo a la izquierda"),
        ("BOTTOM_CENTER", "Abajo al centro"),
        ("BOTTOM_RIGHT", "Abajo a la derecha"),
    )
    FORMAT_LABEL: Final = "Formato"
    SIZE_LABEL: Final = "Tamaño de letra"
    SIZE_SUFFIX: Final = " pt"
    START_LABEL: Final = "Número inicial"
    SCOPE_LABEL: Final = "Páginas"
    SCOPE_ALL: Final = ToolText("Todas", "Numera todas las páginas")
    SCOPE_SKIP_FIRST: Final = ToolText(
        "Omitir la portada", "La página 1 queda sin número y la numeración empieza en la 2"
    )
    SCOPE_CUSTOM: Final = ToolText("Solo estas:", "Numera solo las páginas que escribas")
    RANGE_PLACEHOLDER: Final = "Ej: 2-10"
    PREVIEW_CAPTION: Final = "Vista previa"
    NUMBER: Final = "Numerar"
    TOOLS: Final = (SCOPE_ALL, SCOPE_SKIP_FIRST, SCOPE_CUSTOM)
    SUMMARY: Final = "Se numeró {pages}. Tu PDF original no cambió."


class WatermarkDialog:
    """Diálogo «Marca de agua»."""

    TITLE: Final = "Marca de agua"
    FILE_INFO: Final = "{name} · {pages}"
    PAGES_ONE: Final = "1 página"
    PAGES_MANY: Final = "{count} páginas"
    TEXT_LABEL: Final = "Texto"
    TEXT_PLACEHOLDER: Final = "Ej: CONFIDENCIAL o BORRADOR"
    LAYOUT_LABEL: Final = "Disposición"
    LAYOUTS: Final = (
        ("DIAGONAL", "Diagonal"),
        ("HORIZONTAL", "Horizontal"),
        ("TILED", "Mosaico"),
    )
    OPACITY_LABEL: Final = "Opacidad"
    OPACITY_VALUE: Final = "{value} %"
    OPACITY_TOOLTIP: Final = "Cuanto menor es el porcentaje, más transparente se ve"
    SIZE_LABEL: Final = "Tamaño"
    SIZES: Final = (("SMALL", "Pequeño"), ("MEDIUM", "Mediano"), ("LARGE", "Grande"))
    COLOR_LABEL: Final = "Color"
    COLORS: Final = (("GRAY", "Gris"), ("SOFT_RED", "Rojo suave"), ("BLUE", "Azul"))
    SCOPE_LABEL: Final = "Páginas"
    SCOPE_ALL: Final = ToolText("Todas", "Pone la marca en todas las páginas")
    SCOPE_CUSTOM: Final = ToolText("Solo estas:", "Pone la marca solo en las páginas que escribas")
    RANGE_PLACEHOLDER: Final = "Ej: 1-3, 5"
    PREVIEW_CAPTION: Final = "Vista previa"
    ADD: Final = "Agregar marca"
    TOOLS: Final = (SCOPE_ALL, SCOPE_CUSTOM)
    SUMMARY: Final = "Se agregó la marca de agua en {pages}. Tu PDF original no cambió."


class PasswordPrompt:
    """Diálogos que piden la contraseña de un PDF ya protegido (abrir y quitar)."""

    FIELD_LABEL: Final = "Contraseña"
    SHOW: Final = ToolText("Mostrar contraseña", "Muestra u oculta lo que escribes")
    EMPTY: Final = "Escribe la contraseña del PDF."
    OPEN_TITLE: Final = "PDF protegido"
    OPEN_TEXT: Final = "«{name}» está protegido con contraseña. Escríbela para abrirlo."
    OPEN_BUTTON: Final = "Abrir"
    UNLOCK_TITLE: Final = "Quitar contraseña"
    UNLOCK_TEXT: Final = (
        "Escribe la contraseña de «{name}». Se guardará una copia sin contraseña "
        "y el original no cambiará."
    )
    UNLOCK_BUTTON: Final = "Quitar contraseña"
    UNLOCK_SUMMARY: Final = "Se guardó una copia sin contraseña. Tu PDF original no cambió."
    TOOLS: Final = (SHOW,)


class ImageExportDialog:
    TITLE: Final = "PDF a imágenes"
    FORMAT_LABEL: Final = "Formato:"
    FORMAT_PNG: Final = "PNG"
    FORMAT_JPG: Final = "JPG"
    QUALITY_LABEL: Final = "Calidad:"
    QUALITY_SCREEN: Final = "Pantalla (96 DPI)"
    QUALITY_STANDARD: Final = "Estándar (150 DPI)"
    QUALITY_HIGH: Final = "Alta (300 DPI)"
    JPG_QUALITY_LABEL: Final = "Calidad JPG (1 a 100):"
    JPG_QUALITY_SUFFIX: Final = " %"
    JPG_QUALITY_TOOLTIP: Final = "Más alto: mejor imagen y archivo más pesado"
    RANGE_LABEL: Final = "Páginas (vacío = todas):"
    EXPORT: Final = "Exportar"


class RangePreview:
    TITLE_SPLIT: Final = "Revisa cómo se cortará el documento"
    TITLE_EXTRACT: Final = "Revisa las páginas que se extraerán"
    HEADER_SPLIT_ONE: Final = "Se creará 1 archivo PDF en una carpeta"
    HEADER_SPLIT: Final = "Se crearán {count} archivos PDF separados en una carpeta"
    HEADER_EXTRACT: Final = "Se guardarán las páginas elegidas en un nuevo PDF"
    TITLE_DELETE: Final = "Revisa las páginas que se eliminarán"
    HEADER_DELETE: Final = "Se eliminarán {removed}. El nuevo PDF conservará {kept}."
    GROUP_DELETE: Final = "Se eliminarán · {pages}"
    COUNT_ONE_PAGE: Final = "1 página"
    COUNT_PAGES: Final = "{count} páginas"
    DELETE_NOTE: Final = "Tu archivo original no se modifica: se guarda una copia sin estas páginas."
    GROUP_SPLIT: Final = "PDF {number} · {pages}"
    GROUP_EXTRACT_ONE: Final = "1 solo archivo PDF · 1 página"
    GROUP_EXTRACT: Final = "1 solo archivo PDF · {count} páginas"
    PAGE_ONE: Final = "Página {pages}"
    PAGE_MANY: Final = "Páginas {pages}"
    MORE_PAGES: Final = "+{count} más"
    THUMB_CAPTION: Final = "{page}"
    HINT_EXTRACT_REORDER: Final = "Arrastra las páginas para cambiar su orden en el PDF final"
    HINT_SPLIT_REORDER: Final = (
        "Arrastra páginas para reordenarlas o moverlas de bloque, "
        "o cambia el orden de los PDFs"
    )
    THUMB_TOOLTIP: Final = "Arrastra para cambiar el orden"
    BLOCK_MOVE_UP: Final = "Subir este PDF en el orden"
    BLOCK_MOVE_DOWN: Final = "Bajar este PDF en el orden"
    BLOCK_DRAG_TOOLTIP: Final = "Arrastra el título para cambiar el orden de los PDFs"
    NEW_PDF_ZONE: Final = "+ Suelta páginas aquí para crear un nuevo PDF"
    MOVE_UP_GLYPH: Final = "↑"
    MOVE_DOWN_GLYPH: Final = "↓"
    CHOOSE_FOLDER: Final = "Elegir carpeta…"
    SAVE_PDF: Final = "Guardar PDF…"
    CANCEL: Final = "Cancelar"


class ImagesToPdfDialog:
    TITLE: Final = "Imágenes a PDF"
    ADD: Final = "Agregar imágenes"
    REMOVE: Final = "Quitar"
    REMOVE_TOOLTIP: Final = "Quita de la lista las imágenes seleccionadas (Supr)"
    REMOVE_ALL: Final = "Quitar todo"
    REMOVE_ALL_TOOLTIP: Final = "Vacía la lista de imágenes"
    CREATE: Final = "Crear PDF"
    PICK_TITLE: Final = "Elegir imágenes"
    PICK_FILTER: Final = "Imágenes (*.png *.jpg *.jpeg)"


class CloseWarning:
    """Aviso al cerrar la ventana con trabajo sin terminar."""

    TITLE: Final = "Trabajo sin finalizar"
    BODY_SINGLE: Final = "{reason}\n\nSi cierras ahora, se perderá ese trabajo."
    BODY_MULTIPLE: Final = (
        "Antes de cerrar, ten en cuenta:\n{reasons}\n\nSi cierras ahora, se perderá ese trabajo."
    )
    BULLET: Final = "• {reason}"
    REASON_OPERATION: Final = "Hay una operación en curso: se cancelará al cerrar."
    REASON_MERGE: Final = "Tienes archivos preparados en la pestaña «Unir» sin unir todavía."
    REASON_ROTATION: Final = "Tienes giros de página en vista previa sin guardar."
    KEEP_WORKING: Final = "Seguir trabajando"
    EXIT_ANYWAY: Final = "Salir sin guardar"


class InsertPagesDialog:
    """«Insertar páginas»: PDFs, imágenes y capturas que se meten dentro del PDF abierto."""

    TITLE: Final = "Insertar páginas"
    POSITION_LABEL: Final = "¿Dónde quieres insertarlo? (elige un elemento para cambiar su posición)"
    BEGINNING: Final = "Al principio"
    BEFORE: Final = "Antes de la página"
    AFTER: Final = "Después de la página"
    END: Final = "Al final"
    PAGE_SPIN_SUFFIX: Final = " de {total}"
    PAGE_SPIN_TOOLTIP: Final = "Número de página del PDF abierto que sirve de referencia"
    CONTENT_LABEL: Final = "Qué quieres insertar (en este orden)"
    ADD_PDF: Final = ToolText("Añadir PDF…", "Elige uno o más PDF para insertar sus páginas")
    ADD_IMAGES: Final = ToolText("Añadir imágenes…", "Elige imágenes: cada una será una página")
    PASTE: Final = ToolText(
        "Pegar (Ctrl+V)", "Pega una captura de pantalla o archivos copiados", "Ctrl+V"
    )
    UP: Final = ToolText("Subir", "Sube el elemento elegido")
    DOWN: Final = ToolText("Bajar", "Baja el elemento elegido")
    REMOVE: Final = ToolText("Quitar", "Quita de la lista el elemento elegido")
    CLEAR: Final = ToolText("Vaciar", "Quita todos los elementos de la lista")
    CHOOSE_PAGES: Final = ToolText(
        "Elegir páginas…", "Elige qué páginas de este PDF se insertan (doble clic)"
    )
    APPLY_ALL: Final = ToolText(
        "Aplicar a todos", "Usa esta posición para todos los elementos de la lista"
    )
    EMPTY_HINT: Final = (
        "Aún no hay nada. Arrastra aquí PDF o imágenes, usa los botones de arriba "
        "o pega una captura con Ctrl+V."
    )
    KIND_PDF: Final = "PDF"
    KIND_IMAGE: Final = "Imagen"
    ROW: Final = "{name} · {kind} · {pages}"
    PAGES_ALL: Final = "Todas ({count} págs.)"
    PAGES_ALL_ONE: Final = "Todas (1 pág.)"
    PAGES_SUBSET: Final = "Páginas: {range} ({count} págs.)"
    PAGES_SUBSET_ONE: Final = "Páginas: {range} (1 pág.)"
    POS_BEGINNING: Final = "Al principio"
    POS_END: Final = "Al final"
    POS_BEFORE: Final = "Antes de pág. {page}"
    POS_AFTER: Final = "Después de pág. {page}"
    CARD_TIP: Final = "{name} · {kind} · {pages} · {position}"
    PAGES_IMAGE: Final = "1 pág."
    CAPTURE_LABEL: Final = "Captura del portapapeles #{number}"
    SUMMARY_NONE: Final = "Todavía no hay páginas para insertar."
    SUMMARY: Final = "Se insertarán {new} páginas nuevas. El PDF quedará con {total} páginas."
    SUMMARY_ONE: Final = "Se insertará 1 página nueva. El PDF quedará con {total} páginas."
    INSERT: Final = "Insertar páginas"
    PICK_PDF_TITLE: Final = "Elegir PDF para insertar"
    PICK_PDF_FILTER: Final = "Archivos PDF (*.pdf)"
    PICK_IMAGES_TITLE: Final = "Elegir imágenes para insertar"
    PICK_IMAGES_FILTER: Final = "Imágenes (*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.gif *.webp)"
    CLIPBOARD_EMPTY: Final = (
        "No hay nada que pegar. Copia una captura de pantalla o archivos PDF o de imagen."
    )
    UNSUPPORTED_FILE: Final = (
        "No se añadió «{name}»: solo se admiten PDF e imágenes PNG, JPG, BMP, TIFF, GIF o WEBP."
    )
    NETWORK_FILE: Final = (
        "No se añadió «{name}»: está en una carpeta de red. Cópialo primero a tu equipo."
    )
    CLIPBOARD_BAD_IMAGE: Final = "La captura del portapapeles está vacía o no se pudo leer."
    CLIPBOARD_WRITE_FAILED: Final = (
        "No se pudo guardar la captura para insertarla. Revisa el espacio del disco e inténtalo de nuevo."
    )
    SELECT_PAGES_TITLE: Final = "Elegir páginas de «{name}»"
    ALL_PAGES: Final = "Todas las páginas ({count})"
    SOME_PAGES: Final = "Solo estas páginas"
    RANGE_PLACEHOLDER: Final = "Por ejemplo: 1-3, 5"
    PAGES_EMPTY: Final = "Elige al menos una página o marca «Todas las páginas»."


class FileDialogs:
    PDF_FILTER: Final = "Archivos PDF (*.pdf)"
    WORD_FILTER: Final = "Documentos de Word (*.docx)"
    SAVE_PDF_TITLE: Final = "Guardar PDF como"
    SAVE_WORD_TITLE: Final = "Guardar documento de Word como"
    MARKDOWN_FILTER: Final = "Markdown (*.md)"
    MARKDOWN_SOURCE_FILTER: Final = "Archivos Markdown (*.md *.markdown)"
    PICK_MARKDOWN_TITLE: Final = "Elegir el archivo Markdown"
    EPUB_FILTER: Final = "Libro EPUB (*.epub)"
    EPUB_SOURCE_FILTER: Final = "Libros EPUB (*.epub)"
    SAVE_EPUB_TITLE: Final = "Guardar como libro EPUB"
    PICK_EPUB_TITLE: Final = "Elegir el libro EPUB"
    SAVE_MARKDOWN_TITLE: Final = "Guardar como Markdown"
    PICK_PDFS_TITLE: Final = "Agregar PDFs"
    CHOOSE_FOLDER_TITLE: Final = "Elegir la carpeta donde guardar"
    NO_SCANNED_TITLE: Final = "Sin páginas escaneadas"
    SUFFIX_MERGED: Final = "unido"
    SUFFIX_EXTRACTED: Final = "extraído"
    SUFFIX_INSERTED: Final = "insertado"
    SUFFIX_DELETED: Final = "editado"
    SUFFIX_ROTATED: Final = "girado"
    SUFFIX_SEARCHABLE: Final = "copiable"
    SUFFIX_COMPRESSED: Final = "_comprimido"  # <nombre>_comprimido.pdf
    SUFFIX_PROTECTED: Final = "_protegido"  # <nombre>_protegido.pdf
    SUFFIX_UNLOCKED: Final = "_sin_contrasena"  # <nombre>_sin_contrasena.pdf
    SUFFIX_NUMBERED: Final = "_numerado"  # <nombre>_numerado.pdf
    SUFFIX_WATERMARKED: Final = "_marca_agua"  # <nombre>_marca_agua.pdf
    PICK_PROTECTED_TITLE: Final = "Elegir el PDF con contraseña"
    IMAGES_PDF_NAME: Final = "imágenes"


class UnprotectedCopy:
    """Aviso previo a las herramientas que crean una copia sin contraseña de un PDF protegido."""

    TITLE: Final = "Copia sin contraseña"
    MESSAGE: Final = (
        "El PDF «{name}» está protegido con contraseña. "
        "El archivo nuevo que se creará no conservará esa protección.\n\n¿Deseas continuar?"
    )
    REMEMBER: Final = "No volver a avisar para este documento en esta sesión"
    CONTINUE: Final = "Continuar"


class MergeEncrypted:
    """Aviso inmediato al agregar a «Unir» PDFs protegidos con contraseña."""

    MANY: Final = (
        "Estos archivos están protegidos con contraseña y no se agregaron:\n{names}\n\n"
        "Usa primero «Quitar contraseña» si deseas unirlos."
    )


class Lists:
    IMAGES_HINT: Final = "Arrastra aquí tus imágenes PNG o JPG. Puedes cambiar su orden arrastrándolas."
    LIMIT_REACHED: Final = "Se alcanzó el máximo de {max} archivos. Se omitieron los demás."


class Confirmation:
    SUCCESS: Final = "Listo. La operación terminó correctamente."
    PATH_LABEL: Final = "Se guardó en:"
    OPEN_FILE: Final = ToolText("Abrir archivo", "Abre el resultado con su aplicación")
    OPEN_FOLDER: Final = ToolText("Abrir carpeta", "Abre la carpeta donde se guardó")
    CLOSE_SYMBOL: Final = "×"
    CLOSE_TOOLTIP: Final = "Cerrar aviso"
    FOLDER_LABEL: Final = "Carpeta:"
    FILES_COUNT: Final = "Se crearon {count} archivos."
    MISSING: Final = (
        "No se encontró el archivo o la carpeta. Puede que se haya movido o eliminado."
    )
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
    SEND_BY_GITHUB: Final = ToolText(
        "Abrir página de sugerencias", "Abre GitHub en tu navegador para publicar tu sugerencia"
    )
    COPY: Final = ToolText("Copiar mensaje", "Copia el mensaje para que lo pegues donde quieras")
    COPIED: Final = "Mensaje copiado"
    NOT_CONFIGURED: Final = (
        "El envío por correo no está disponible en este equipo. Usa «Copiar mensaje»."
    )
    PRIVACY_NOTE: Final = "Solo se envía lo que escribes y la versión de la aplicación."
    GITHUB_HINT: Final = (
        "Se abrirá GitHub en tu navegador. Antes pulsa «Copiar mensaje» y pega el texto allí. "
        "Necesitas una cuenta de GitHub."
    )
    PRIVACY_NOTE_GITHUB: Final = (
        "La aplicación no envía nada: solo abre la página y tú decides qué publicar."
    )
    COPIED_VISIBLE_MS: Final = 3000


class About:
    TITLE: Final = "Acerca de FolioPDF"
    VERSION: Final = "Versión {version}"
    TAGLINE: Final = "Visor y herramientas de PDF que trabajan 100 % en tu equipo, sin internet."
    AUTHOR_LABEL: Final = "Autoría"
    LICENSE_LABEL: Final = "Licencia"
    LICENSE_TEXT: Final = "GNU AGPL-3.0"
    REPOSITORY_LABEL: Final = "Código y sugerencias"
    THIRD_PARTY_TITLE: Final = "Licencias de terceros"
    THIRD_PARTY_TEXT: Final = (
        "PySide6 / Qt: LGPL-3.0 · PyMuPDF: AGPL-3.0 · pdf2docx y python-docx: MIT · "
        "Pillow: MIT-CMU · pydantic: MIT · Tesseract OCR: Apache-2.0. "
        "El detalle completo está en THIRD_PARTY_NOTICES.txt, dentro de la carpeta de la aplicación."
    )
    SHORTCUTS_BUTTON: Final = "Atajos de teclado"
    UPDATES_BUTTON: Final = ToolText(
        "Buscar actualizaciones", "Abre la página de versiones en tu navegador"
    )
    TOOLS: Final = (UPDATES_BUTTON,)
    OPEN_FAILED: Final = "No se pudo abrir el navegador. Copia esta dirección: {url}"