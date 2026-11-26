<!-- Copyright (C) 2026 Ariel Sebastian Cuenca Paillacho. FolioPDF se distribuye bajo GNU AGPL-3.0 (ver LICENSE). -->

# FolioPDF

Aplicación de escritorio para Windows que reúne en una cinta de opciones sencilla las tareas diarias con PDF: ver, unir, cortar, convertir a Word, hacer buscable un PDF escaneado y pasar de PDF a imágenes (y al revés). **Todo ocurre en tu equipo: ningún archivo sale a internet y no hay marcas de agua.**

## Qué problema resuelve

Muchas personas en Windows se acostumbraron a una interfaz tipo Nitro PDF u Office, pero no quieren pagar licencias, subir documentos privados a un sitio web ni usar instaladores modificados. FolioPDF ofrece una alternativa gratuita, con una interfaz en español cotidiano (botones grandes, tooltips breves, mensajes de error que dicen qué hacer) y soporte para PDFs escaneados mediante OCR sin conexión.

## Privacidad y enfoque 100 % offline

- Ningún PDF, imagen ni texto extraído se envía por red. No hay telemetría ni cuentas.
- «Sugerencias» solo actúa cuando la persona lo pide. Por defecto abre la página de Issues de este repositorio sin precargar nada (tú decides qué pegar con «Copiar mensaje»). Solo si configuras un correo en `config.json` se usa un `mailto:` con el texto que escribiste y la versión de la app. Nunca se leen ni se adjuntan archivos.
- No hay contraseñas, claves ni URL de servicios incrustadas en el código.

## Funcionalidades principales

| Pestaña | Qué permite |
| --- | --- |
| **Inicio / Ver** | Visor fluido con zoom (deslizador y «Ajustar al ancho»), miniaturas, navegación por páginas y arrastrar y soltar. |
| **Unir** | Unir varios PDFs con reordenamiento visual. |
| **Cortar y Organizar** | Dividir por rangos, extraer, eliminar y rotar páginas, con vista previa. |
| **Convertir** | PDF a Word (.docx) con detección de páginas escaneadas y OCR offline en español e inglés; PDF buscable (OCR); PDF a imágenes (PNG/JPG); imágenes a PDF. |

Al terminar cada operación, un aviso ofrece «Abrir archivo» y «Abrir carpeta». Nunca se sobrescribe el original: se escribe en archivos temporales y se mueve al destino al final.

## Atajos de teclado

Lista verificada contra el código (`QShortcut` registrados en `src/ui/main_window.py` y la rueda del visor en `src/ui/viewer/viewer_widget.py`). Un test (`tests/unit/ui/test_about_dialog.py`) comprueba que coincide con la que muestra el diálogo «Acerca de» (botón **?** de la esquina superior derecha).

| Atajo | Acción |
| --- | --- |
| `Ctrl+O` | Abrir o cambiar de PDF |
| `Ctrl++` (o `Ctrl+=`) | Acercar |
| `Ctrl+-` | Alejar |
| `Ctrl` + rueda del ratón | Acercar o alejar en el visor |

Los atajos se desactivan mientras hay una operación en curso.

## Capturas de pantalla

<!--
Cuando tengas las capturas finales, guárdalas en docs/screenshots/ y descomenta estas líneas:

![Visor y miniaturas](docs/screenshots/visor.png)
![Unir PDFs](docs/screenshots/unir.png)
![PDF a Word con OCR](docs/screenshots/pdf_a_word.png)
![Acerca de](docs/screenshots/acerca_de.png)
-->

_Próximamente._

## Arquitectura por capas

Las dependencias apuntan hacia adentro y `tools/check_layers.py` las verifica analizando los imports.

```
src/
  domain/          Lógica pura: rangos de páginas, planes, política de detección de escaneados,
                   modelo de sugerencias y errores. Sin PySide6, PyMuPDF ni sistema de archivos.
  application/     Casos de uso, puertos (PdfEnginePort, OcrEnginePort, DocxConverterPort,
                   ImageConverterPort, FeedbackPort) y catálogo de mensajes en español.
  infrastructure/  Adaptadores: PyMuPDF, Tesseract (subproceso sin shell), pdf2docx, Pillow,
                   sugerencias por GitHub Issues o mailto, archivos temporales y caché LRU.
  ui/              Interfaz PySide6 con cinta de opciones, visor con lazy rendering y
                   workers con cancelación (QThreadPool).
  folio_app/       Composición y punto de entrada (python -m folio_app).
tests/
  unit/  property/  integration/
```

Pila: Python 3.12+, PySide6, PyMuPDF, pdf2docx, python-docx, Pillow, Pydantic v2 y Tesseract OCR portable (`tessdata_fast`, `spa+eng`).

## Pruebas y calidad

- `pytest` con pruebas unitarias, de integración y de propiedades (Hypothesis) para la lógica de dominio. La última ejecución completa: 1669 pasaron y 1 quedó omitida.
- `mypy --strict` sobre todo `src/`.
- `tools/check_layers.py` impide dependencias entre capas en dirección prohibida.
- Pruebas de interfaz con `pytest-qt`, incluido el ancho mínimo de la ventana (960 px) con todos los botones de la cinta visibles.

## Seguridad

- Validación estricta de rutas y del encabezado del archivo (`%PDF-`) antes de abrir nada.
- Límites defensivos contra archivos corruptos o excesivamente grandes (páginas, tamaño de render e imágenes).
- Escrituras atómicas con archivos temporales; los originales no se modifican.
- Tesseract se ejecuta como subproceso aislado, sin `shell=True`, y su binario se verifica con SHA-256 al empaquetar.
- Una sola instancia a la vez mediante un candado de instancia.
- Los enlaces que la app abre son constantes validadas (`https` y host `github.com`).

## Compilar y ejecutar

Requisitos: Windows 10 o superior y Python 3.12+.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev,build]"

# Ejecutar
.venv\Scripts\python.exe -m folio_app
.venv\Scripts\python.exe -m folio_app --version
.venv\Scripts\python.exe -m folio_app --check

# Pruebas y verificaciones
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe -m mypy --strict src
.venv\Scripts\python.exe tools/check_layers.py
```

Para generar el ejecutable y el instalador (`scripts/`):

```powershell
# 1. Monta Tesseract portable con archivos locales (ver third_party/README.md)
.\scripts\prepare_tesseract.ps1 -SourceDir <carpeta con tesseract.exe> -SpaPath <spa.traineddata> -EngPath <eng.traineddata>

# 2. Carpeta con FolioPDF.exe y FolioPDF-cli.exe (PyInstaller --onedir)
.\scripts\build_pyinstaller.ps1 -RequireTesseract -Clean

# 3. Instalador (requiere Inno Setup 6)
.\scripts\build_installer.ps1 -RequireTesseract
```

Sin Tesseract la aplicación compila y funciona, pero sin OCR. Los binarios de Tesseract no se suben al repositorio.

## Licencia

FolioPDF se distribuye bajo la **GNU Affero General Public License v3.0** (`LICENSE`), compatible con PyMuPDF (AGPL-3.0). Las licencias de los componentes de terceros están en `packaging/THIRD_PARTY_NOTICES.txt`, que también se instala junto a la aplicación.

## Créditos

Copyright (C) 2026 Ariel Sebastian Cuenca Paillacho ([@ArielSebas](https://github.com/ArielSebas)).

Ideas y problemas: [Issues](https://github.com/ArielSebas/FolioPDF/issues/new/choose). No adjuntes PDFs con datos personales.
