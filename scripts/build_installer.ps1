<#
.SYNOPSIS
    Genera el instalador de FolioPDF con Inno Setup a partir de una carpeta ya compilada.

.PARAMETER SourceDir
    Carpeta de salida de PyInstaller (dist\pyinstaller\FolioPDF, por defecto) o de Nuitka
    (dist\nuitka\FolioPDF). Debe contener FolioPDF.exe.

.PARAMETER Iscc
    Ruta de ISCC.exe. Por defecto se busca en el PATH y en la instalación estándar.

.EXAMPLE
    .\scripts\build_installer.ps1 -SourceDir .\dist\nuitka\FolioPDF
#>
[CmdletBinding()]
param(
    [string]$SourceDir,
    [string]$Iscc
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$Root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Python = Join-Path $Root '.venv\Scripts\python.exe'
if (-not $SourceDir) { $SourceDir = Join-Path $Root 'dist\pyinstaller\FolioPDF' }
$SourceDir = (Resolve-Path $SourceDir).Path
if (-not (Test-Path (Join-Path $SourceDir 'FolioPDF.exe'))) {
    throw "No se encontró FolioPDF.exe en $SourceDir. Compila primero con PyInstaller o Nuitka."
}

if (-not $Iscc) {
    $found = Get-Command 'ISCC.exe' -ErrorAction SilentlyContinue
    if ($found) {
        $Iscc = $found.Source
    } else {
        $Iscc = Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'
    }
}
if (-not (Test-Path $Iscc)) { throw "No se encontró ISCC.exe (Inno Setup 6). Indica la ruta con -Iscc." }

$Version = & $Python -c "import sys; sys.path.insert(0, r'$Root\src'); import folio_app; print(folio_app.__version__)"
if ($LASTEXITCODE -ne 0) { throw 'No se pudo leer la versión de folio_app.' }

& $Iscc "/DAppVersion=$Version" "/DSourceDir=$SourceDir" (Join-Path $Root 'packaging\installer\folio.iss')
if ($LASTEXITCODE -ne 0) { throw "Inno Setup terminó con código $LASTEXITCODE." }
Write-Host "Instalador listo en $(Join-Path $Root 'dist\installer')"
