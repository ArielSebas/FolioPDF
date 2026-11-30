# Changelog

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/). Versionado semántico.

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
