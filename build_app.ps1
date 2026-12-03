<#!
.SYNOPSIS
Builds the one-click Windows desktop edition of AURA.

.DESCRIPTION
Creates dist\AURA\AURA.exe. Keep .env beside AURA.exe to preserve the
configured local/cloud provider and voice preferences.
#>
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = Join-Path $projectRoot "AURA.venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $python)) {
    throw "AURA virtual environment was not found at $python"
}

& $python -m pip install -r (Join-Path $projectRoot "requirements-build.txt")
if ($LASTEXITCODE -ne 0) { throw "Could not install the AURA build tools." }

& $python -m PyInstaller `
    --noconfirm `
    --clean `
    --windowed `
    --name AURA `
    --icon (Join-Path $projectRoot "assets\AURA.ico") `
    --add-data "$projectRoot\assets;assets" `
    --runtime-hook (Join-Path $projectRoot "packaging\qt_runtime_hook.py") `
    --collect-all faster_whisper `
    --collect-all ctranslate2 `
    --collect-all tokenizers `
    --collect-all av `
    --paths $projectRoot `
    (Join-Path $projectRoot "aura\ui_app.py")
if ($LASTEXITCODE -ne 0) { throw "AURA packaging failed." }

$envSource = Join-Path $projectRoot ".env"
$appFolder = Join-Path $projectRoot "dist\AURA"
if (Test-Path -LiteralPath $envSource) {
    Copy-Item -LiteralPath $envSource -Destination (Join-Path $appFolder ".env") -Force
}

# faster-whisper can place an older MSVC runtime at the bundle root. Windows
# may load it before the PySide6-compatible version and then QtCore fails to
# import. Keep the newer PySide6 runtime at the root for both libraries.
$pysideRuntime = Join-Path $projectRoot "AURA.venv\Lib\site-packages\PySide6"
$bundleRuntime = Join-Path $appFolder "_internal"
foreach ($runtime in @("MSVCP140.dll", "VCRUNTIME140.dll", "VCRUNTIME140_1.dll")) {
    Copy-Item -LiteralPath (Join-Path $pysideRuntime $runtime) -Destination (Join-Path $bundleRuntime $runtime) -Force
}

# On some Windows installations, the loader selects an older system Qt DLL
# before the copy nested under _internal\PySide6. Put the exact Qt runtime
# next to AURA.exe, which is the loader's highest-priority app-local path.
foreach ($qtRuntime in @("Qt6Core.dll", "Qt6Gui.dll", "Qt6Widgets.dll", "Qt6Network.dll", "Qt6OpenGL.dll")) {
    Copy-Item -LiteralPath (Join-Path $pysideRuntime $qtRuntime) -Destination (Join-Path $appFolder $qtRuntime) -Force
}
foreach ($runtime in @("icuuc.dll", "icudt78.dll", "icuin78.dll")) {
    $source = Join-Path $bundleRuntime $runtime
    if (Test-Path -LiteralPath $source) {
        Copy-Item -LiteralPath $source -Destination (Join-Path $appFolder $runtime) -Force
    }
}

Write-Host "AURA is ready: $appFolder\AURA.exe"
