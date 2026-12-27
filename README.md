<!-- Copyright (C) 2026 Ariel Sebastian Cuenca Paillacho. FolioPDF se distribuye bajo GNU AGPL-3.0 (ver LICENSE). -->

# FolioPDF

Aplicación de escritorio para Windows que reúne en una cinta de opciones sencilla las tareas diarias para gestionar, organizar, procesar y convertir PDFs: ver (con tema claro u oscuro y lectura nocturna), buscar, imprimir, unir (con las páginas que elijas de cada archivo), cortar e insertar páginas, convertir a Word, a Markdown o a EPUB (y de Markdown o EPUB a PDF), hacer buscable un PDF escaneado, pasar de PDF a imágenes (y al revés), comprimir, proteger con contraseña, numerar páginas y añadir marcas de agua. Versión actual: **0.4.0** (ver `CHANGELOG.md`). **Todo ocurre en tu equipo: ningún archivo sale a internet y no hay marcas de agua.**

## Qué problema resuelve

Muchas personas en Windows se acostumbraron a una interfaz tipo Nitro PDF u Office, pero no quieren pagar licencias, subir documentos privados a un sitio web ni usar instaladores modificados. FolioPDF ofrece una alternativa gratuita, con una interfaz en español cotidiano (botones grandes, tooltips breves, mensajes de error que dicen qué hacer) y soporte para PDFs escaneados mediante OCR sin conexión.

## Privacidad y enfoque 100 % offline

- Ningún PDF, imagen ni texto extraído se envía por red. No hay telemetría ni cuentas. La aplicación no hace ninguna conexión de red por sí misma.
- «Acerca de» incluye «Buscar actualizaciones»: solo abre en tu navegador la página de versiones del repositorio (`https://github.com/ArielSebas/FolioPDF/releases`). FolioPDF no contiene ningún cliente HTTP ni comprueba versiones por su cuenta.
- «Sugerencias» solo actúa cuando la persona lo pide. Por defecto abre la página de Issues de este repositorio sin precargar nada (tú decides qué pegar con «Copiar mensaje»). Solo si configuras un correo en `config.json` se usa un `mailto:` con el texto que escribiste y la versión de la app. Nunca se leen ni se adjuntan archivos.
- No hay contraseñas, claves ni URL de servicios incrustadas en el código.

## Funcionalidades principales

| Pestaña | Qué permite |
| --- | --- |
| **Inicio / Ver** | Visor fluido con zoom (deslizador y «Ajustar al ancho»), miniaturas, índice (marcadores) del documento, navegación por páginas y arrastrar y soltar. «Recientes» (menú con los últimos PDFs), «Buscar» con todas las coincidencias resaltadas y «Lectura nocturna» (`Ctrl+Shift+N`), que oscurece las páginas solo en pantalla. «Imprimir» (`Ctrl+P`) con vista previa por hojas: varias páginas por hoja (1, 2, 4 o 6), «Tamaño real (100 %)», doble cara si la impresora la admite y «Solo impares» o «Solo pares». El botón «Apariencia», junto a «?», elige tema claro, oscuro o «Seguir a Windows» y el color de acento. |
| **Unir** | Unir varios PDFs con reordenamiento visual. Cada archivo de la lista tiene un botón «Páginas» para unir solo las que elijas (con el selector visual o escribiendo un rango). Los PDFs con contraseña o con restricciones de permisos no se aceptan: hay que quitarles la contraseña antes. |
| **Cortar y Organizar** | Dividir por rangos, extraer, eliminar y rotar páginas, con vista previa antes de guardar. **Insertar páginas** en el PDF abierto (al principio, antes o después de una página, o al final) desde otro PDF (páginas puntuales), imágenes JPG o PNG, o el portapapeles (`Ctrl+V` con capturas o archivos copiados). Siempre se guarda una copia nueva y los PDFs externos con contraseña no se aceptan. |
| **Convertir** | PDF a Word (.docx) y dos menús: **Markdown** (*PDF a Markdown* `.md` y *Markdown a PDF*) y **EPUB** (*PDF a EPUB* y *EPUB a PDF*, para leer en un lector electrónico). PDF a Word, a Markdown y a EPUB detectan las páginas escaneadas y usan OCR offline en español e inglés; *PDF a EPUB* divide el libro en capítulos por encabezados y avisa de que tablas y diseños complejos se adaptan a un texto de lectura sencillo. *Markdown a PDF* (A4 o Carta, tres márgenes) y *EPUB a PDF* (A4 o Carta, tres tamaños de letra, conserva el índice) no necesitan un PDF abierto, funcionan sin conexión y rechazan los libros con protección anticopia (DRM). «Detectar texto (escaneados)» crea un PDF buscable (OCR) y, antes de pedir opciones, muestra qué páginas son escaneadas. PDF a imágenes (PNG/JPG); imágenes a PDF. |
| **Herramientas** | **Comprimir** sin conexión (tres niveles y «Personalizada» con deslizador), con peso estimado real y «Peso objetivo»; **Proteger** con contraseña (cifrado AES-256) y **Quitar contraseña**; **Numerar páginas** (posición, formato, tamaño, alcance y vista previa en vivo); **Marca de agua** de texto vectorial con vista previa. |

Al terminar cada operación, un aviso ofrece «Abrir archivo» y «Abrir carpeta». Nunca se sobrescribe el original: se escribe en archivos temporales y se mueve al destino al final.

## Atajos de teclado

Lista verificada contra el código (`QShortcut` registrados en `src/ui/main_window.py` y la rueda del visor en `src/ui/viewer/viewer_widget.py`). Un test (`tests/unit/ui/test_about_dialog.py`) comprueba que coincide con la que muestra el diálogo «Acerca de» (botón **?** de la esquina superior derecha).

| Atajo | Acción |
| --- | --- |
| `Ctrl+O` | Abrir o cambiar de PDF |
| `Ctrl+P` | Imprimir |
| `Ctrl+F` | Buscar en el documento |
| `F3` / `Shift+F3` | Coincidencia siguiente / anterior |
| `Esc` | Cerrar la búsqueda |
| `Ctrl++` (o `Ctrl+=`) | Acercar |
| `Ctrl+-` | Alejar |
| `Ctrl` + rueda del ratón | Acercar o alejar en el visor |
| `Ctrl+Shift+N` | Lectura nocturna (oscurece las páginas solo en pantalla) |

Los atajos se desactivan mientras hay una operación en curso. El diálogo «Atajos de teclado» (desde «Acerca de» o el icono del teclado) lista además los gestos del ratón.

## Capturas de pantalla

**Visor principal y lectura nocturna**  
Tema oscuro con *Lectura nocturna* activa, panel de miniaturas lateral y cinta *Inicio / Ver* para navegar, buscar y ajustar el zoom.

![Visor principal de FolioPDF en tema oscuro con lectura nocturna activa y miniaturas](docs/screenshots/visor_principal.png)

**Impresión avanzada con vista previa**  
Diálogo *Imprimir* con vista previa por hojas (4 páginas por hoja), selección de rango, subconjunto, copias, orientación y escala.

![Diálogo Imprimir de FolioPDF con vista previa de 4 páginas por hoja](docs/screenshots/imprimir.png)

**Insertar páginas con selector visual**  
Inserción de páginas específicas de otro PDF (o imágenes y portapapeles `Ctrl+V`) eligiendo la posición exacta respecto al documento abierto.

![Diálogo Insertar páginas y selector visual de páginas de otro PDF](docs/screenshots/insertar_paginas.png)

**Conversiones sin conexión (Word, Markdown, EPUB y OCR)**  
Pestaña *Convertir* mostrando el diálogo *PDF a EPUB* con selección visual de páginas, división en capítulos por encabezados y metadatos opcionales.

![Pestaña Convertir y diálogo PDF a EPUB con selector de páginas](docs/screenshots/convertir_pdf_a_epub.png)

**Compresión offline con peso estimado**  
Diálogo *Comprimir PDF* con cuatro niveles (Ligera, Equilibrada, Máxima y Personalizada) y estimación de ahorro antes de guardar la copia nueva.

![Diálogo Comprimir PDF con cuatro niveles y peso estimado](docs/screenshots/comprimir_pdf.png)

## Arquitectura por capas

Para el mapa interno de módulos, flujo de una operación y guía para añadir nuevas herramientas, consulta [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md).

Las dependencias apuntan hacia adentro y `tools/check_layers.py` las verifica analizando los imports.

```
src/
  domain/          Lógica pura: rangos de páginas, planes, política de detección de escaneados,
                   reglas de impresión y de Markdown, de Markdown a PDF (markdown_to_pdf.py)
                   y de EPUB (epub_to_pdf.py, pdf_to_epub.py), tema y contraste WCAG, modelo de
                   sugerencias y errores. Sin PySide6, PyMuPDF ni sistema de archivos.
  application/     Casos de uso, puertos (PdfEnginePort, OcrEnginePort, DocxConverterPort,
                   MarkdownConverterPort, MarkdownToPdfConverter, EpubToPdfConverterPort,
                   EpubConverterPort, ImageConverterPort, FeedbackPort, SystemThemePort,
                   AppearanceStorePort) y catálogo de mensajes en español.
  infrastructure/  Adaptadores: PyMuPDF (también para Markdown), PyMuPdfMarkdownToPdfAdapter
                   (Markdown a PDF con markdown-it-py), PyMuPdfEpubToPdfAdapter y
                   PyMuPdfEpubAdapter (EPUB a PDF y PDF a EPUB), Tesseract (subproceso sin
                   shell), pdf2docx, Pillow, tema de Windows, sugerencias por GitHub Issues o
                   mailto, archivos temporales y caché LRU.
  ui/              Interfaz PySide6 con cinta de opciones, visor con lazy rendering y
                   workers con cancelación (QThreadPool).
  folio_app/       Composición y punto de entrada (python -m folio_app).
tests/
  unit/  property/  integration/
```

Pila: Python 3.12+, PySide6, PyMuPDF, pdf2docx, python-docx, Pillow, Pydantic v2, markdown-it-py (Markdown a PDF), NumPy (filtro de lectura nocturna) y Tesseract OCR portable (`tessdata_fast`, `spa+eng`).

## Pruebas y calidad

- `pytest` con pruebas unitarias, de integración y de propiedades (Hypothesis) para la lógica de dominio. La última ejecución completa (v0.4.0): 4712 pasaron, 1 quedó omitida y 0 advertencias.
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
- «Unir» rechaza todo PDF cifrado, con contraseña de apertura o solo con restricciones de permisos, aunque su contraseña esté recordada en la sesión. Lo rechaza al arrastrarlo o agregarlo y lo vuelve a comprobar al unir, para no quitarle la protección por accidente.
- Con un PDF protegido abierto, las 13 herramientas que crean un archivo derivado (Dividir, Extraer, Eliminar, Insertar páginas, Guardar giro, PDF a Word, PDF a Markdown, PDF a EPUB, Detectar texto, PDF a imágenes, Comprimir, Numerar páginas y Marca de agua) avisan antes de empezar que la copia no conservará la contraseña. Al terminar, el panel de resultado lo recuerda. «No volver a avisar» vale solo para ese documento y esa sesión.
- «Markdown a PDF» y «EPUB a PDF» trabajan 100 % sin conexión: no cargan imágenes ni recursos remotos (`http`, `https`, `file:` ni rutas de red), no leen archivos fuera de la carpeta del `.md` (se bloquea `..`) y muestran como texto cualquier HTML escrito en el Markdown. Los EPUB con DRM, dañados o con rutas inseguras en su interior se rechazan antes de abrirlos.
- Las contraseñas de los PDFs abiertos solo se guardan en memoria durante la sesión, nunca en disco ni en los registros.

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
