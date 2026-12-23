## Resumen

Describe brevemente qué cambia este PR y por qué es necesario.

## Issue relacionado

- Relacionado con / Cierra: `#` (si aplica)

## Comprobaciones

- [ ] `.venv\Scripts\python.exe -m pytest -p no:faulthandler` pasa sin errores.
- [ ] `.venv\Scripts\python.exe -m mypy --strict src` pasa sin errores.
- [ ] `.venv\Scripts\python.exe tools/check_layers.py` reporta capas correctas.
- [ ] El cambio mantiene FolioPDF 100 % offline (sin conexiones de red ni telemetría) y conserva los archivos originales intactos.
- [ ] Se actualizó la documentación (`README.md`, `CHANGELOG.md` o `docs/ARQUITECTURA.md`) si correspondía.