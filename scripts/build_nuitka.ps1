<#
.SYNOPSIS
    Compila FolioPDF con Nuitka en modo --standalone (alternativa a PyInstaller).

.DESCRIPTION
    Prepara los recursos con packaging\bundle_files.py en build\nuitka\recursos (Tesseract con
    tessdata_fast spa y eng, QSS y valores por defecto) y los incluye tal cual junto al
    ejecutable. El resultado queda en dist\nuitka\FolioPDF. Nuitka puede descargar en la
    primera compilación su compilador de C (MinGW) y herramientas propias.

.PARAMETER RequireTesseract
    Falla si Tesseract portable no está completo.

.EXAMPLE
    .\scripts\build_nuitka.ps1 -RequireTesseract
#>
[CmdletBinding()]
param(
    [switch]$RequireTesseract
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$Root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Python = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path $Python)) {
    throw "No se encontró $Python. Crea el entorno virtual e instala las dependencias primero."
}

& $Python -m nuitka --version *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Nuitka no está instalado. Ejecuta: .venv\Scripts\python.exe -m pip install -e .[build]"
}

$checkArgs = @((Join-Path $Root 'packaging\bundle_files.py'), 'check')
if ($RequireTesseract) { $checkArgs += '--require-tesseract' }
& $Python @checkArgs
if ($LASTEXITCODE -ne 0) { throw 'Faltan archivos de Tesseract portable.' }

$Stage = Join-Path $Root 'build\nuitka\recursos'
& $Python (Join-Path $Root 'packaging\bundle_files.py') stage $Stage
if ($LASTEXITCODE -ne 0) { throw 'No se pudieron preparar los recursos.' }

$Version = & $Python -c "import sys; sys.path.insert(0, r'$Root\src'); import folio_app; print(folio_app.__version__)"
if ($LASTEXITCODE -ne 0) { throw 'No se pudo leer la versión de folio_app.' }

$OutDir = Join-Path $Root 'dist\nuitka'
$env:PYTHONPATH = Join-Path $Root 'src'
$nuitkaArgs = @(
    '-m', 'nuitka',
    '--standalone',
    '--assume-yes-for-downloads',
    '--enable-plugin=pyside6',
    '--windows-console-mode=attach',
    '--output-filename=FolioPDF.exe',
    "--output-dir=$OutDir",
    '--company-name=FolioPDF',
    '--product-name=FolioPDF',
    "--product-version=$Version",
    "--file-version=$Version",
    '--include-package=folio_app',
    '--include-package=domain',
    '--include-package=application',
    '--include-package=infrastructure',
    '--include-package=ui',
    '--include-package-data=docx',
    '--nofollow-import-to=tkinter',
    '--nofollow-import-to=unittest',
    '--nofollow-import-to=pymupdf4llm',
    '--nofollow-import-to=pymupdf_layout',
    '--nofollow-import-to=PySide6.QtNetwork',
    '--nofollow-import-to=PySide6.QtWebEngineCore',
    '--nofollow-import-to=PySide6.QtWebEngineWidgets',
    '--nofollow-import-to=PySide6.QtQml',
    '--nofollow-import-to=PySide6.QtQuick'
)
# Copia sin filtrar la carpeta preparada (incluye tesseract.exe y sus DLL, que Nuitka no
# copiaría como datos normales).
$nuitkaArgs += "--include-raw-dir=$Stage=."
$nuitkaArgs += (Join-Path $Root 'packaging\folio_launcher.py')

& $Python @nuitkaArgs
if ($LASTEXITCODE -ne 0) { throw "Nuitka terminó con código $LASTEXITCODE." }

$Built = Join-Path $OutDir 'folio_launcher.dist'
$AppDir = Join-Path $OutDir 'FolioPDF'
if (Test-Path $AppDir) { Remove-Item -LiteralPath $AppDir -Recurse -Force }
Rename-Item -LiteralPath $Built -NewName 'FolioPDF'
# La copia de Tesseract que quedó dentro del paquete debe ser idéntica a la del manifiesto.
$verifyArgs = @((Join-Path $Root 'packaging\bundle_files.py'), 'verify-dist', $AppDir)
if ($RequireTesseract) { $verifyArgs += '--require-tesseract' }
& $Python @verifyArgs
if ($LASTEXITCODE -ne 0) { throw 'La copia de Tesseract del paquete no coincide con third_party\tesseract.sha256.json.' }
$Exe = Join-Path $AppDir 'FolioPDF.exe'
& $Exe --version
if ($LASTEXITCODE -ne 0) { throw 'El ejecutable compilado no arranca (--version).' }
& $Exe --check
Write-Host "Compilación lista en $AppDir"
Write-Host "Para el instalador: .\scripts\build_installer.ps1 -SourceDir `"$AppDir`""
