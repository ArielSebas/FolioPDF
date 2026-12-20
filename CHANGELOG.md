# Changelog

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/). Versionado semántico.

## [0.4.0]

FolioPDF sigue siendo 100 % offline: la aplicación no hace ninguna conexión de red.

### Añadido
- **Insertar páginas** en «Cortar y Organizar»: diálogo visual con miniaturas, portapapeles (`Ctrl+V`), arrastrar y soltar, y posición elegida por separado para cada elemento.
- **Unir** con selección de páginas por archivo: elige rangos o páginas concretas de cada PDF antes de unir.
- **Conversiones sin conexión** en la pestaña Convertir: **Markdown a PDF** (`.md`), **EPUB a PDF** y **PDF a EPUB**.
- **Aviso de estado de la impresora** en «Imprimir» (`Ctrl+P`):
  - Avisa si Windows reporta la impresora sin conexión, en pausa o con una alerta (sin papel, atasco o error).
  - Se actualiza solo mientras el diálogo está abierto y al volver a la ventana desde la cola de Windows.
  - Es solo informativo: nunca desactiva «Imprimir» ni «Más opciones de impresora…».
- **Aviso al cerrar con trabajo pendiente**: evita perder una operación o una configuración en curso al cerrar la ventana.

### Cambiado
- Empaquetado más liviano en `folio.spec`: se excluyen `mypy`, `mupdf-devel` y `pymupdf.layout`, y se filtran los modelos `.onnx` que no se usan.
- Se retiró el banner amarillo interno de protección en Comprimir, Numerar páginas y Marca de agua. Mejoras menores en el botón «Descartar» y `.gitattributes` para los finales de línea.
- Documentación técnica actualizada en `docs/ARQUITECTURA.md`.
- Versión 0.3.0 → 0.4.0 en `pyproject.toml`, `folio_app.__version__`, `packaging/installer/folio.iss` y los recursos de versión de PyInstaller.

### Corregido
- Imprimir en Windows ya no congela la ventana («No responde») con impresoras de red o WSD lentas:
  - El `QPrinter` se crea solo cuando hace falta, en el hilo de la interfaz.
  - Las impresoras, la hoja y la doble cara se consultan con `winspool.drv` fuera del hilo principal, y la doble cara se recuerda por impresora.
- Comprimir da siempre el mismo resultado: se conserva el `/ID` del PDF al guardar (`no_new_id=True`), así un PDF ya optimizado no aparece como «reducido» por unos pocos bytes.
- Markdown a PDF: más viñetas de Word reconocidas y mejor ajuste en bloques de código y tablas.
## [0.3.0]

Fases 1–4. FolioPDF sigue siendo 100 % offline: la aplicación no hace ninguna conexión de red.

### Añadido
- **Apariencia** (botón junto a «?»): tema claro, oscuro o «Seguir a Windows», que sigue en vivo los cambios del sistema en Windows 11. Colores de acento, incluido el de Windows, con aviso de contraste WCAG 2.1 y ajuste automático que conserva el matiz.
- **Lectura nocturna** (`Ctrl+Shift+N`): oscurece las páginas solo en pantalla, sin modificar el PDF, con las miniaturas sincronizadas.
- **Impresión avanzada** (`Ctrl+P`):
  - Varias páginas por hoja (1, 2, 4 o 6), con vista previa por hojas.
  - Escala «Tamaño real (100 %)», recortada al área imprimible de la hoja.
  - Doble cara nativa (borde largo o corto) cuando la impresora la admite; si no, una pista sugiere «Solo impares» y «Solo pares».
  - Subconjunto de páginas: «Todas», «Solo impares» o «Solo pares».
- **PDF a Markdown** (`.md`) en la pestaña Convertir:
  - Archivo UTF-8 con encabezados, negrita y cursiva, listas, tablas GFM y separadores `---` opcionales entre páginas.
  - Rango con el selector visual de páginas.
  - OCR selectivo de las páginas escaneadas con el mismo motor que «PDF a Word».
- «Detectar texto (escaneados)»: muestra cuáles páginas son escaneadas y ofrece el botón «Elegir escaneadas».

### Cambiado
- «Detectar texto (escaneados)» analiza las páginas antes de pedir opciones y destino. Si no hay páginas escaneadas, o el rango elegido no incluye ninguna, avisa antes de pedir dónde guardar.
- Fluidez:
  - Compresión y estimación del peso con barra de progreso.
  - Visor con cola priorizada de miniaturas.
  - Análisis de páginas que cede tiempo a la interfaz.
  - Selector visual de páginas con un solo documento abierto por diálogo y las miniaturas visibles primero.
- Vista previa de Dividir, Extraer y Eliminar: la cuadrícula suma columnas al ensanchar el diálogo. En «Eliminar páginas» el alto se ajusta al contenido.
- Versión 0.2.0 → 0.3.0 en `pyproject.toml`, `folio_app.__version__`, `packaging/installer/folio.iss` y los recursos de versión de PyInstaller.

### Corregido
- Listas desplegables: sin la raya gris bajo la flecha, en tema claro y oscuro.
- Se restauraron las acciones «Numerar páginas» y «Marca de agua».
- PDF a Markdown: las viñetas de Word (`●`, `•` y las de las fuentes Symbol y Wingdings) se convierten en `- ` aunque vayan en un fragmento aparte, con otro estilo o sin espacio detrás.

### Seguridad
- «Unir» rechaza todo PDF cifrado, con contraseña de apertura o solo con restricciones de permisos, aunque su contraseña esté recordada en la sesión. Lo rechaza al arrastrarlo o agregarlo, sin dejarlo entrar a la lista, y lo vuelve a comprobar al unir. El aviso indica usar antes «Quitar contraseña».
- Con un PDF protegido abierto, las 11 herramientas que crean un archivo derivado sin contraseña muestran antes el aviso «Copia sin contraseña», con la casilla «No volver a avisar para este documento en esta sesión». Son Dividir, Extraer, Eliminar, Guardar giro, PDF a Word, PDF a Markdown, Detectar texto, PDF a imágenes, Comprimir, Numerar páginas y Marca de agua.
- Al terminar esas herramientas, el panel de resultado recuerda que la copia no conserva la contraseña.

## [0.2.0]

Fases 1–8. FolioPDF sigue siendo 100 % offline: la aplicación no hace ninguna conexión de red.

### Añadido
- **Recientes**: menú y tarjetas con miniatura en la bienvenida; recuperación segura de archivos movidos o borrados.
- **Búsqueda** (`Ctrl+F`, `F3`, `Shift+F3`) con todas las coincidencias resaltadas y **índice** (marcadores) del documento sincronizado con la página.
- **Impresión** (`Ctrl+P`) con vista previa en vivo, rangos, escala de grises y cancelación limpia.
- Diálogo de **atajos de teclado**, arrastrar y soltar en más lugares y selección múltiple en «Unir».
- **Cortar y Organizar**: reordenamiento visual de páginas y bloques, zona «nuevo PDF», selección en bloque y márgenes cómodos.
- **Convertir**: selector visual de páginas escaneadas, «Detectar texto (escaneados)» y arrastre en bloque con autoscroll.
- Pestaña **Herramientas**:
  - **Comprimir** sin conexión (Ligera, Equilibrada, Máxima y Personalizada forzada), con peso estimado real, deslizador de salto directo y «Peso objetivo».
  - **Proteger** con contraseña (AES-256) y **Quitar contraseña**, con avisos visibles cuando la copia resultante queda sin clave.
  - **Numerar páginas** y **Marca de agua** vectorial, ambas con vista previa en vivo.
- «Acerca de»: botón **Buscar actualizaciones**. Solo abre la página de versiones de GitHub en el navegador, con el mismo abridor que «Sugerencias». No hay cliente HTTP.

### Cambiado
- Cinta: «Convertir» y «Herramientas» quedan centradas en vertical, igual que las otras tres pestañas.
- «Numerar páginas»: la miniatura dibuja el número con un tamaño mínimo legible y mayor contraste. El tamaño real del PDF sigue siendo 10 pt por defecto.
- «Comprimir PDF»: textos más breves (sin introducción, descripciones de 4–7 palabras, advertencia y nota de una línea).
- Versión 0.1.0 → 0.2.0 en `pyproject.toml`, `folio_app.__version__`, `packaging/installer/folio.iss` y los recursos de versión de PyInstaller.

### Pruebas
- Eliminados los 18 `DeprecationWarning` de PySide6 (`QDragEnterEvent` y `QDragMoveEvent` ahora reciben `QPointF`).

## [0.1.0]
- Primera versión: visor, unir, cortar/organizar, convertir (Word, OCR, imágenes), sugerencias, instalador para Windows.
