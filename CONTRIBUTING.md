# Cómo contribuir a FolioPDF

Gracias por tu interés en mejorar FolioPDF. Cualquier reporte de error, sugerencia de mejora o Pull Request enfocado es bienvenido.

## Requisitos locales

- Windows 10 u 11
- Python 3.12 o superior
- Git

## Preparar el entorno de desarrollo

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

Para ejecutar la aplicación desde el código fuente:

```powershell
.venv\Scripts\python.exe -m folio_app
```

## Arquitectura y principios

Antes de proponer cambios en el código, revisa [`docs/ARQUITECTURA.md`](docs/ARQUITECTURA.md):

- **Capas estrictas:** `folio_app` → (`ui`, `infrastructure`, `application`, `domain`); `ui` e `infrastructure` → `application` → `domain`. `domain` no importa de ninguna otra capa.
- **100 % offline:** no añadas clientes HTTP, telemetría ni descargas en segundo plano.
- **Idioma:** la interfaz y los mensajes al usuario deben estar en español claro y cotidiano.
- **Alcance:** prefiere cambios pequeños, claros y mantenibles, sin refactorizaciones innecesarias.

## Verificaciones obligatorias

Antes de abrir un Pull Request, asegúrate de que pasen estas comprobaciones:

```powershell
.venv\Scripts\python.exe -m pytest -p no:faulthandler
.venv\Scripts\python.exe -m mypy --strict src
.venv\Scripts\python.exe tools/check_layers.py
```

Si modificas archivos de empaquetado (`packaging/` o `scripts/`), verifica también:

```powershell
.venv\Scripts\python.exe packaging\bundle_files.py check --require-tesseract
```

## Licencia

Al enviar una contribución, aceptas que se distribuya bajo la misma licencia del proyecto: **GNU AGPL-3.0** (ver [`LICENSE`](LICENSE)).