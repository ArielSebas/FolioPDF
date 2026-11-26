<#
.SYNOPSIS
    Monta Tesseract portable (spa + eng) en third_party\tesseract a partir de archivos locales.

.DESCRIPTION
    No descarga nada: trabaja solo con archivos que ya tienes en el equipo.

    Origen del binario (uno de los dos):
      -InstallerPath  Instalador de UB Mannheim (tesseract-ocr-w64-setup-*.exe). Se extrae con
                      7-Zip, sin instalarlo en el sistema.
      -SourceDir      Carpeta que ya contiene tesseract.exe y sus DLL (extraída o instalada).

    Datos de idioma (tessdata_fast 4.1.0): -SpaPath y -EngPath.
    Licencias: se copian las que traiga el origen (LICENSE*, COPYING*, NOTICE*) y las de
    -LicensesDir, si se indica. Al final ejecuta packaging\bundle_files.py check
    --require-tesseract y muestra los SHA-256 para rellenar third_party\tesseract.sha256.json.

.PARAMETER InstallerPath
    Ruta al instalador .exe de UB Mannheim.

.PARAMETER SourceDir
    Ruta a una carpeta con tesseract.exe y sus DLL.

.PARAMETER SpaPath
    Ruta a spa.traineddata (tessdata_fast).

.PARAMETER EngPath
    Ruta a eng.traineddata (tessdata_fast).

.PARAMETER LicensesDir
    Carpeta opcional con textos de licencias adicionales (por ejemplo el LICENSE de
    tessdata_fast). Se copian a third_party\tesseract\licenses.

.PARAMETER SevenZip
    Ruta a 7z.exe. Si no se indica, se busca en el PATH y en Archivos de programa.

.PARAMETER Destination
    Carpeta destino. Por defecto third_party\tesseract del repositorio.

.PARAMETER Force
    Reemplaza la carpeta destino si ya existe.

.EXAMPLE
    .\scripts\prepare_tesseract.ps1 -InstallerPath "$env:USERPROFILE\Downloads\tesseract-ocr-w64-setup-5.5.0.20241111.exe" `
        -SpaPath "$env:USERPROFILE\Downloads\spa.traineddata" -EngPath "$env:USERPROFILE\Downloads\eng.traineddata" `
        -LicensesDir "$env:USERPROFILE\Downloads\licencias-tesseract"

.EXAMPLE
    .\scripts\prepare_tesseract.ps1 -SourceDir 'C:\Program Files\Tesseract-OCR' `
        -SpaPath .\spa.traineddata -EngPath .\eng.traineddata -Force
#>
[CmdletBinding(DefaultParameterSetName = 'Folder')]
param(
    [Parameter(Mandatory = $true, ParameterSetName = 'Installer')]
    [string]$InstallerPath,

    [Parameter(Mandatory = $true, ParameterSetName = 'Folder')]
    [string]$SourceDir,

    [Parameter(Mandatory = $true)]
    [string]$SpaPath,

    [Parameter(Mandatory = $true)]
    [string]$EngPath,

    [string]$LicensesDir,

    [string]$SevenZip,

    [string]$Destination,

    [switch]$Force
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$Root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Python = Join-Path $Root '.venv\Scripts\python.exe'
if (-not $Destination) { $Destination = Join-Path $Root 'third_party\tesseract' }
$Destination = [System.IO.Path]::GetFullPath($Destination)

function Assert-File([string]$Path, [string]$What) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw "No existe $What`: $Path" }
    if ((Get-Item -LiteralPath $Path).Length -eq 0) { throw "Está vacío $What`: $Path" }
}

function Find-SevenZip {
    if ($SevenZip) {
        Assert-File $SevenZip '7z.exe'
        return $SevenZip
    }
    $command = Get-Command '7z.exe' -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    foreach ($base in @($env:ProgramFiles, ${env:ProgramFiles(x86)})) {
        if (-not $base) { continue }
        $candidate = Join-Path $base '7-Zip\7z.exe'
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate }
    }
    throw 'No se encontró 7-Zip (7z.exe). Instálalo, indica -SevenZip o usa -SourceDir con una carpeta ya extraída.'
}

Assert-File $SpaPath 'spa.traineddata'
Assert-File $EngPath 'eng.traineddata'
if ((Split-Path -Leaf $SpaPath) -ne 'spa.traineddata') { throw "-SpaPath debe apuntar a spa.traineddata: $SpaPath" }
if ((Split-Path -Leaf $EngPath) -ne 'eng.traineddata') { throw "-EngPath debe apuntar a eng.traineddata: $EngPath" }

# --- 1. Carpeta de origen con tesseract.exe -------------------------------------------------
$Extracted = $null
if ($PSCmdlet.ParameterSetName -eq 'Installer') {
    Assert-File $InstallerPath 'el instalador de Tesseract'
    $sevenZipExe = Find-SevenZip
    $Extracted = Join-Path $Root ('build\tesseract-extraido-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $Extracted | Out-Null
    Write-Host "Extrayendo $InstallerPath con 7-Zip (sin instalar)..."
    & $sevenZipExe x '-y' "-o$Extracted" $InstallerPath | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "7-Zip terminó con código $LASTEXITCODE al extraer el instalador." }
    $SourceRoot = $Extracted
} else {
    if (-not (Test-Path -LiteralPath $SourceDir -PathType Container)) { throw "No existe la carpeta: $SourceDir" }
    $SourceRoot = (Resolve-Path -LiteralPath $SourceDir).Path
}

try {
    $exe = Get-ChildItem -LiteralPath $SourceRoot -Recurse -File -Filter 'tesseract.exe' |
        Sort-Object { $_.FullName.Length } | Select-Object -First 1
    if (-not $exe) { throw "No se encontró tesseract.exe dentro de $SourceRoot" }
    $BinDir = $exe.DirectoryName
    $dlls = @(Get-ChildItem -LiteralPath $BinDir -File -Filter '*.dll')
    if ($dlls.Count -eq 0) { throw "No hay DLL junto a $($exe.FullName)" }
    $sourceConfigs = Join-Path $BinDir 'tessdata\configs'
    if (-not (Test-Path -LiteralPath (Join-Path $sourceConfigs 'tsv') -PathType Leaf)) {
        throw "Falta tessdata\configs\tsv en $BinDir (necesario para la salida tsv)."
    }

    # --- 2. Destino limpio ------------------------------------------------------------------
    if (Test-Path -LiteralPath $Destination) {
        if (-not $Force) { throw "Ya existe $Destination. Usa -Force para reemplazarlo." }
        Remove-Item -LiteralPath $Destination -Recurse -Force
    }
    $tessdata = Join-Path $Destination 'tessdata'
    $licenses = Join-Path $Destination 'licenses'
    New-Item -ItemType Directory -Path $tessdata, $licenses | Out-Null

    # --- 3. Binario, DLL, configuraciones e idiomas -------------------------------------------
    Copy-Item -LiteralPath $exe.FullName -Destination $Destination
    foreach ($dll in $dlls) { Copy-Item -LiteralPath $dll.FullName -Destination $Destination }
    Copy-Item -LiteralPath $sourceConfigs -Destination $tessdata -Recurse
    $sourceTessconfigs = Join-Path $BinDir 'tessdata\tessconfigs'
    if (Test-Path -LiteralPath $sourceTessconfigs -PathType Container) {
        Copy-Item -LiteralPath $sourceTessconfigs -Destination $tessdata -Recurse
    }
    Copy-Item -LiteralPath $SpaPath -Destination (Join-Path $tessdata 'spa.traineddata')
    Copy-Item -LiteralPath $EngPath -Destination (Join-Path $tessdata 'eng.traineddata')

    # --- 4. Licencias -------------------------------------------------------------------------
    $patterns = @('LICENSE*', 'COPYING*', 'NOTICE*', '*.license', '*license*.txt')
    $found = @()
    foreach ($pattern in $patterns) {
        $found += @(Get-ChildItem -LiteralPath $SourceRoot -Recurse -File -Filter $pattern -ErrorAction SilentlyContinue)
    }
    foreach ($file in ($found | Sort-Object FullName -Unique)) {
        $relative = $file.FullName.Substring($SourceRoot.Length).TrimStart('\') -replace '[\\/]', '__'
        Copy-Item -LiteralPath $file.FullName -Destination (Join-Path $licenses $relative)
    }
    if ($LicensesDir) {
        if (-not (Test-Path -LiteralPath $LicensesDir -PathType Container)) { throw "No existe la carpeta: $LicensesDir" }
        Get-ChildItem -LiteralPath $LicensesDir -File | ForEach-Object {
            Copy-Item -LiteralPath $_.FullName -Destination $licenses
        }
    }
    $licenseCount = @(Get-ChildItem -LiteralPath $licenses -File).Count
    Write-Host "Copiados: tesseract.exe, $($dlls.Count) DLL, configs, spa/eng y $licenseCount archivos de licencia."
    if ($licenseCount -eq 0) {
        Write-Warning 'No se encontraron textos de licencia: añádelos con -LicensesDir (ver third_party\README.md).'
    }
} finally {
    if ($Extracted -and (Test-Path -LiteralPath $Extracted)) {
        Remove-Item -LiteralPath $Extracted -Recurse -Force
    }
}

# --- 5. Comprobación y hashes ---------------------------------------------------------------------
$expected = [System.IO.Path]::GetFullPath((Join-Path $Root 'third_party\tesseract'))
if ($Destination -ne $expected) {
    $CheckRoot = Split-Path -Parent (Split-Path -Parent $Destination)
} else {
    $CheckRoot = $Root
}
Write-Host ''
Write-Host 'SHA-256 de los archivos montados (para third_party\tesseract.sha256.json):'
foreach ($name in @('tesseract.exe', 'tessdata\spa.traineddata', 'tessdata\eng.traineddata')) {
    $hash = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $Destination $name)).Hash
    Write-Host "  $hash  $name"
}
if (Test-Path -LiteralPath $Python -PathType Leaf) {
    & $Python (Join-Path $Root 'packaging\bundle_files.py') --root $CheckRoot check --require-tesseract
    if ($LASTEXITCODE -ne 0) { throw 'Tesseract portable incompleto o distinto al manifiesto de SHA-256: revisa los mensajes anteriores. Si cambiaste de versión a propósito, ejecuta packaging\bundle_files.py hashes --write y repite la comprobación.' }
} else {
    Write-Warning "No se encontró ${Python}: ejecuta después packaging\bundle_files.py check --require-tesseract."
}
Write-Host "Tesseract portable listo en $Destination"
