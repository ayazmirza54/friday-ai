<#
.SYNOPSIS
  Build the Windows installer: bundles the Python backend with PyInstaller,
  then packages it with the Tauri shell.
.NOTES
  Output: frontend\src-tauri\target\release\bundle\{nsis,msi}\
#>
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root "backend\.venv\Scripts\python.exe"
$binaries = Join-Path $root "frontend\src-tauri\binaries"

if (-not (Test-Path $python)) { throw "Run scripts\dev.ps1 once first to create the environment." }
& $python -m pip install -e "$root\backend[build]"

Write-Host "Bundling the backend..." -ForegroundColor Cyan
Push-Location (Join-Path $root "backend")
try {
    & $python -m PyInstaller --noconfirm --onedir --noconsole --name jarvis-backend `
        --collect-submodules keyring.backends --collect-submodules uvicorn `
        --distpath $binaries --workpath (Join-Path $root "backend\build") `
        --specpath (Join-Path $root "backend\build") run_backend.py
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }
} finally { Pop-Location }

Write-Host "Building the desktop app..." -ForegroundColor Cyan
Push-Location (Join-Path $root "frontend")
try {
    if (-not (Test-Path "node_modules")) { npm install }
    npm run tauri build -- --config src-tauri/tauri.bundle.conf.json
    if ($LASTEXITCODE -ne 0) { throw "Tauri build failed." }
} finally { Pop-Location }
Write-Host "Done. Installers are in frontend\src-tauri\target\release\bundle" -ForegroundColor Green
