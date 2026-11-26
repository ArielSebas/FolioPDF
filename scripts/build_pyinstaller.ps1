<#
.SYNOPSIS
    Compila FolioPDF con PyInstaller en modo carpeta (--onedir).

.DESCRIPTION
    Usa la receta packaging\pyinstaller\folio.spec y deja el resultado en
    dist\pyinstaller\FolioPDF. Comprueba antes el Tesseract portable de third_party\tesseract
    (tessdata_fast spa y eng). Al terminar ejecuta FolioPDF-cli.exe --version y --check.

.PARAMETER RequireTesseract
    Falla si Tesseract portable no está completo (para compilaciones de publicación).

.PARAMETER Clean
    Borra la caché de PyInstaller antes de compilar.

.EXAMPLE
    .\scripts\build_pyinstaller.ps1 -RequireTesseract -Clean
#>
[CmdletBinding()]
param(
    [switch]$RequireTesseract,
    [switch]$Clean
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$Root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Python = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path $Python)) {
    throw "No se encontró $Python. Crea el entorno virtual e instala las dependencias primero."
}

& $Python -m PyInstaller --version *> $null
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller no está instalado. Ejecuta: .venv\Scripts\python.exe -m pip install -e .[build]"
}

$checkArgs = @((Join-Path $Root 'packaging\bundle_files.py'), 'check')
if ($RequireTesseract) { $checkArgs += '--require-tesseract' }
& $Python @checkArgs
if ($LASTEXITCODE -ne 0) { throw 'Faltan archivos de Tesseract portable.' }

$DistPath = Join-Path $Root 'dist\pyinstaller'
$WorkPath = Join-Path $Root 'build\pyinstaller'
$buildArgs = @(
    '-m', 'PyInstaller',
    (Join-Path $Root 'packaging\pyinstaller\folio.spec'),
    '--noconfirm',
    '--distpath', $DistPath,
    '--workpath', $WorkPath
)
if ($Clean) { $buildArgs += '--clean' }

& $Python @buildArgs
if ($LASTEXITCODE -ne 0) { throw "PyInstaller terminó con código $LASTEXITCODE." }

$AppDir = Join-Path $DistPath 'FolioPDF'
# La copia de Tesseract que quedó dentro del paquete debe ser idéntica a la del manifiesto.
$verifyArgs = @((Join-Path $Root 'packaging\bundle_files.py'), 'verify-dist', $AppDir)
if ($RequireTesseract) { $verifyArgs += '--require-tesseract' }
& $Python @verifyArgs
if ($LASTEXITCODE -ne 0) { throw 'La copia de Tesseract del paquete no coincide con third_party\tesseract.sha256.json.' }
$Cli = Join-Path $AppDir 'FolioPDF-cli.exe'
& $Cli --version
if ($LASTEXITCODE -ne 0) { throw 'El ejecutable compilado no arranca (--version).' }
& $Cli --check
Write-Host "Compilación lista en $AppDir"
Write-Host "Para el instalador: .\scripts\build_installer.ps1 -SourceDir `"$AppDir`""
