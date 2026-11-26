# Tesseract OCR portable para compilar FolioPDF

FolioPDF hace OCR con Tesseract **sin conexión**: el binario y los datos de idioma viajan
dentro del paquete de la aplicación, así que en el equipo de la persona usuaria no hay que
instalar nada. Esta carpeta es donde se montan **en el equipo de compilación**.

- `third_party/tesseract/` **no se sube a Git** (está en `.gitignore`): son binarios pesados.
- Sí se versionan este `README.md` y `tesseract.sha256.json` (hashes esperados).
- Sin Tesseract la aplicación se compila y funciona igual, pero sin OCR. Una compilación de
  publicación debe usar `-RequireTesseract`.

## Origen oficial de cada archivo

| Qué | De dónde |
| --- | --- |
| `tesseract.exe` y sus DLL | Instalador de Windows de UB Mannheim (Tesseract 5): <https://github.com/UB-Mannheim/tesseract/wiki> |
| `spa.traineddata`, `eng.traineddata` | `tesseract-ocr/tessdata_fast`, release **4.1.0**: <https://github.com/tesseract-ocr/tessdata_fast/releases/tag/4.1.0> |
| Licencias | Las que traiga el instalador más las de <https://github.com/tesseract-ocr/tesseract> y <https://github.com/tesseract-ocr/tessdata_fast> (archivo `LICENSE` de cada repositorio) |

Usa `tessdata_fast` (no `tessdata` ni `tessdata_best`): es la variante ligera prevista por
el diseño. Sustituye también el `eng.traineddata` que traiga el instalador, para que los dos
idiomas sean de la misma familia y versión.

## Estructura exacta

```
third_party/
  README.md                       ← versionado
  tesseract.sha256.json           ← versionado (hashes esperados)
  tesseract/                      ← NO versionado
    tesseract.exe
    *.dll                         (todas las DLL que hay junto a tesseract.exe)
    tessdata/
      spa.traineddata             (tessdata_fast 4.1.0)
      eng.traineddata             (tessdata_fast 4.1.0)
      configs/tsv                 (necesario: FolioPDF pide la salida "tsv")
      configs/…, tessconfigs/…    (el resto de configuraciones del instalador)
    licenses/                     (textos de licencia de Tesseract, tessdata y las DLL)
```

Otros idiomas (`osd`, `fra`…) se ignoran al empaquetar aunque estén en `tessdata/`.

## Preparación (sin descargar nada desde el script)

1. Descarga a mano, desde los enlaces de arriba:
   - el instalador `tesseract-ocr-w64-setup-<versión>.exe` de UB Mannheim;
   - `spa.traineddata` y `eng.traineddata` del release 4.1.0 de `tessdata_fast`;
   - los `LICENSE` de los repositorios `tesseract` y `tessdata_fast` en una carpeta, por
     ejemplo `Downloads\licencias-tesseract\` (renómbralos, por ejemplo,
     `tesseract-LICENSE.txt` y `tessdata_fast-LICENSE.txt`).
2. Monta la carpeta con el script, que **no instala** Tesseract en el sistema:

   Desde el instalador (requiere 7-Zip para extraerlo):

   ```powershell
   .\scripts\prepare_tesseract.ps1 `
       -InstallerPath "$env:USERPROFILE\Downloads\tesseract-ocr-w64-setup-<versión>.exe" `
       -SpaPath "$env:USERPROFILE\Downloads\spa.traineddata" `
       -EngPath "$env:USERPROFILE\Downloads\eng.traineddata" `
       -LicensesDir "$env:USERPROFILE\Downloads\licencias-tesseract"
   ```

   O desde una carpeta ya extraída o instalada (por ejemplo `C:\Program Files\Tesseract-OCR`):

   ```powershell
   .\scripts\prepare_tesseract.ps1 -SourceDir 'C:\Program Files\Tesseract-OCR' `
       -SpaPath .\spa.traineddata -EngPath .\eng.traineddata `
       -LicensesDir .\licencias-tesseract
   ```

   Añade `-Force` para reemplazar una carpeta `third_party\tesseract` existente.

El script copia `tesseract.exe`, sus DLL, `tessdata\configs` (y `tessconfigs`), los dos
idiomas y las licencias; muestra los SHA-256 y termina con
`bundle_files.py check --require-tesseract`.

## Verificación

```powershell
# Estructura y licencias (lo que exige una compilación de publicación)
.venv\Scripts\python.exe packaging\bundle_files.py check --require-tesseract

# Pruebas reales de OCR (se omiten si no hay Tesseract)
.venv\Scripts\python.exe -m pytest -m requires_tesseract

# El paquete compilado informa si el OCR quedó disponible
.\scripts\build_pyinstaller.ps1 -RequireTesseract -Clean
```

`check` comprueba: `tesseract.exe` no vacío, al menos una DLL no vacía, `spa` y `eng` no
vacíos, `tessdata/configs/tsv` y, con `--require-tesseract`, la carpeta `licenses/` con al
menos un archivo no vacío.

## Hashes SHA-256 (`tesseract.sha256.json`)
El manifiesto guarda el SHA-256 de `tesseract.exe`, de **cada DLL** que hay junto a él y de
`spa.traineddata` y `eng.traineddata`. Se calcularon sobre los archivos del equipo de
compilación y **no sustituyen** a comprobar el origen: antes de cambiar de versión, descarga
los archivos de los enlaces oficiales de arriba y calcula tú los hashes.
```powershell
# Ver los hashes actuales de la carpeta montada
.venv\Scripts\python.exe packaging\bundle_files.py hashes
# Comprobar uno a mano (mismo formato que el manifiesto)
Get-FileHash -Algorithm SHA256 third_party\tesseract\tesseract.exe
# Guardarlos en el manifiesto (solo tras comprobar que los archivos son los oficiales)
.venv\Scripts\python.exe packaging\bundle_files.py hashes --write
```
Qué hace cada comprobación:
- `check` (desarrollo): avisa si falta algún hash y falla si un hash rellenado no coincide.
- `check --require-tesseract` (publicación): además **falla** si algún archivo no tiene hash.
- `verify-dist <carpeta del paquete> [--require-tesseract]`: comprueba que la copia de
  Tesseract que quedó dentro del paquete (`_internal\third_party\tesseract` en PyInstaller) tiene
  los mismos hashes y que no hay ningún `.exe` o `.dll` que no figure en el manifiesto. Los
  scripts `build_pyinstaller.ps1`, `build_nuitka.ps1` y `build_installer.ps1` la ejecutan solos.
La aplicación no recalcula los hashes al arrancar: sirven para el build y para detectar copias
dañadas, no protegen frente a quien pueda escribir en la carpeta de instalación.
## Licencias

- Tesseract OCR y `tessdata_fast`: Apache License 2.0 (ver el `LICENSE` de cada repositorio).
- Las DLL que acompañan a `tesseract.exe` tienen licencias propias: guarda sus textos en
  `licenses/` (el script copia los `LICENSE*`, `COPYING*` y `NOTICE*` que encuentre en el
  instalador).
- La aplicación incluye además `THIRD_PARTY_NOTICES.txt` (en `packaging/`), que el
  instalador muestra al terminar y deja en la carpeta de instalación.
