# Arquitectura de FolioPDF

Guía técnica breve para entender el mapa de capas, el flujo de una operación y las invariantes de seguridad y fluidez del proyecto (estado consolidado de **v0.4.0**).

## 1. Capas y regla de dependencias

Las dependencias apuntan estrictamente hacia adentro y se verifican de forma automática con `tools/check_layers.py`:

```text
folio_app/      ──▶  ui/ + infrastructure/ + application/ + domain/   (raíz de composición)
ui/             ──▶  application/ + domain/                            (interfaz PySide6)
infrastructure/ ──▶  application/ + domain/                            (adaptadores concretos)
application/    ──▶  domain/                                           (casos de uso y puertos)
domain/         ──▶  (solo biblioteca estándar y Pydantic)             (lógica pura)
```

| Capa | Ubicación | Responsabilidad |
| --- | --- | --- |
| **Dominio** | `src/domain/` | Reglas puras, modelos Pydantic, validación de rangos (`page_range.py`), planes (`operations.py`, `page_blocks.py`, `rotation.py`, `printing.py`), política de escaneados (`scan_policy.py`, `ocr_selection.py`), formato Markdown (`markdown.py`), Markdown a PDF (`markdown_to_pdf.py`), EPUB a PDF (`epub_to_pdf.py`), PDF a EPUB (`pdf_to_epub.py`), temas WCAG (`theme.py`), seguridad (`security.py`) y errores tipados (`errors.py`). |
| **Aplicación** | `src/application/` | Casos de uso (`use_cases/`), pipeline compartido de OCR (`use_cases/ocr_pipeline.py`), puertos `Protocol` (`ports/`), cancelación (`cancellation.py`), progreso (`progress.py`), registro de operaciones (`operation_registry.py`) y catálogo de mensajes en español (`messages_es.py`). |
| **Infraestructura** | `src/infrastructure/` | Implementaciones reales: `PyMuPdfAdapter` (`pdf/pymupdf_adapter.py`, `pdf/pymupdf_compression.py`, `pdf/pymupdf_stamps.py`, `pdf/session_passwords.py`, `pdf/gil_yield.py`), `TesseractOcrAdapter`, `Pdf2DocxAdapter`, `PyMuPdfMarkdownAdapter`, `PyMuPdfMarkdownToPdfAdapter` (`markdown/pymupdf_md_to_pdf_adapter.py`, con `markdown-it-py` y `pymupdf.Story`), `PyMuPdfEpubToPdfAdapter` (`epub/pymupdf_epub_to_pdf_adapter.py`), `PyMuPdfEpubAdapter` (`epub/pymupdf_epub_adapter.py`, reutiliza `MarkdownConverterPort`), `PillowAdapter`, escrituras atómicas (`files/atomic_file_store.py`), caché LRU (`cache/lru_page_cache.py`), configuración y tema de Windows (`system/windows_theme.py`). |
| **Interfaz** | `src/ui/` | Ventana principal (`main_window.py`), cinta de opciones (`ribbon/`), visor con render diferido y lectura nocturna (`viewer/`), impresión (`printing/`, con el catálogo de impresoras de Windows en `win_printers.py`), bienvenida (`welcome/`), diálogos (`dialogs/`), widgets (`widgets/`), temas QSS (`styles/`), textos en español (`strings_es.py`), controlador (`operation_controller.py`) y workers (`workers/`). |
| **Arranque** | `src/folio_app/` | Composición de dependencias (`bootstrap.py`), versión (`__init__.py`) y entrada CLI/GUI (`__main__.py`). |

## 2. Flujo de una operación de punta a punta

Todas las herramientas siguen el mismo patrón desacoplado:

1. **Disparador en Ribbon (`src/ui/ribbon/`):** un botón emite una señal conectada en `MainWindow` (`src/ui/main_window.py`).
2. **Controlador (`src/ui/operation_controller.py`):** valida que no haya otra operación activa, verifica el aviso previo si el documento abierto está protegido (`_ready_for_unprotected_copy`), pide opciones mediante el protocolo `Dialogs` (`src/ui/qt_dialogs.py`) y solicita el destino.
3. **Ejecución en segundo plano (`src/ui/workers/qt_operation_runner.py`):** lanza el caso de uso en `QThreadPool` con `ProgressCallback` y `CancellationToken`, enviando señales seguras al hilo de UI (`operation_signals.py`, `ui_dispatcher.py`).
4. **Caso de uso (`src/application/use_cases/`):** valida la entrada (`validate_input.py`), comprueba el destino (`common.py`), ejecuta la lógica del dominio y delega el trabajo real a los puertos (`PdfEnginePort`, `OcrEnginePort`, `MarkdownConverterPort`, `MarkdownToPdfConverter`, `EpubToPdfConverterPort`, `EpubConverterPort`, `DocxConverterPort`, `ImageConverterPort`, `FileStorePort`).
5. **Confirmación (`src/ui/widgets/confirmation_panel.py`):** al terminar muestra la ruta final, avisos de resultado (`PROTECTION_NOT_KEPT` si aplica) y botones para abrir el archivo o la carpeta.

## 3. Cómo añadir una herramienta nueva

1. **Dominio:** añade modelos o validaciones y, si aplica, un error tipado en `src/domain/errors.py`.
2. **Aplicación:** crea el caso de uso en `src/application/use_cases/`, define o extiende puertos en `src/application/ports/` y agrega los textos de error en `src/application/messages_es.py`.
3. **Infraestructura:** implementa el adaptador correspondiente en `src/infrastructure/` y conéctalo en `src/folio_app/bootstrap.py`.
4. **Interfaz:**
   - Añade textos en `src/ui/strings_es.py`.
   - Crea el diálogo en `src/ui/dialogs/` y expónlo en `src/ui/qt_dialogs.py`.
   - Clasifica el nuevo `OperationKind` en `src/ui/operation_controller.py` (un test de exhaustividad obliga a decidir si genera una copia sin contraseña de un PDF protegido).
   - Conecta el botón en `src/ui/ribbon/` y `src/ui/main_window.py`.
5. **Atajos y documentación:** si agregas un `QShortcut`, actualiza también `src/ui/dialogs/shortcuts_dialog.py` y la tabla de `README.md` (validado automáticamente por `tests/unit/ui/test_about_dialog.py`).

## 4. Invariantes de seguridad, privacidad y fluidez

- **100 % offline:** ningún adaptador realiza llamadas HTTP; los enlaces externos (`src/domain/project_links.py`) son constantes validadas abiertas solo por acción explícita del usuario.
- **Originales intactos:** toda salida se escribe mediante `src/infrastructure/files/atomic_file_store.py` en archivos temporales y se mueve al destino al confirmar.
- **Contraseñas solo en memoria:** `SessionPasswords` (`src/infrastructure/pdf/session_passwords.py`) guarda claves en RAM por documento abierto y las olvida al cerrar o cambiar de archivo; nunca se registran claves ni rutas completas en logs.
- **Bloqueo de cifrados en «Unir»:** los PDFs con contraseña de apertura o solo restricciones de permisos se rechazan al arrastrar o agregar (`MergeListWidget`), en `MergePdfs` y en `PyMuPdfAdapter.merge`.
- **Copias sin contraseña:** las 13 herramientas que generan archivos derivados desde un PDF protegido muestran el popup preventivo `UnprotectedCopyDialog` (con recordatorio por documento en la sesión) y la franja final `PROTECTION_NOT_KEPT`.
- **Fluidez en UI:** el visor y `PagePickerWidget` usan renderizado bajo demanda en hilos de baja prioridad (`render_scheduler.py`, `thumbnail_scheduler.py`, `thread_priority.py`); las operaciones intensivas de PyMuPDF (`page_metrics`, compresión y Markdown) ceden el GIL periódicamente (`gil_yield.py`).
- **Impresión sin bloqueos en Windows:** `SystemPrinterCatalog` (`src/ui/printing/print_dialog.py`) lista las impresoras y lee su hoja, su estado y su doble cara con `winspool.drv` vía `ctypes` (`src/ui/printing/win_printers.py`), que libera el GIL, en `QThreadPool`. `QPrinter` se crea de forma diferida (`PrintDialog._ensure_printer`) y solo en el hilo principal. La doble cara se guarda en caché por impresora y el aviso de estado (sin conexión, en pausa o con alerta) se refresca cada 2,5 s y al activar la ventana con `EnumPrintersW`, sin despertar controladores ni bloquear «Imprimir». Los registros no incluyen nombres de impresora.

## 5. Verificaciones obligatorias antes de publicar cambios

```powershell
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe -m mypy --strict src
.venv\Scripts\python.exe tools/check_layers.py
.venv\Scripts\python.exe packaging\bundle_files.py check --require-tesseract
```
