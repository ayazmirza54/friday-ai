<#
.SYNOPSIS
  Set up (first run) and start Jarvis in development mode on Windows.
.EXAMPLE
  .\scripts\dev.ps1          # desktop app (Tauri); starts the backend itself
  .\scripts\dev.ps1 -Web     # backend + browser UI at http://127.0.0.1:1420 (no Rust needed)
  .\scripts\dev.ps1 -Voice   # also install local Whisper + Piper
#>
param([switch]$Web, [switch]$Voice)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root "backend\.venv\Scripts\python.exe"

if (-not (Test-Path $python)) {
    Write-Host "Creating the Python environment..." -ForegroundColor Cyan
    py -3 -m venv (Join-Path $root "backend\.venv")
    & $python -m pip install --upgrade pip
    & $python -m pip install -e "$root\backend[dev]"
}
if ($Voice) { & $python -m pip install -e "$root\backend[voice]" }

Push-Location (Join-Path $root "frontend")
try {
    if (-not (Test-Path "node_modules")) { npm install }
    if ($Web) {
        $backend = Start-Process $python -ArgumentList "-m", "jarvis" `
            -WorkingDirectory (Join-Path $root "backend") -PassThru -NoNewWindow
        try { npm run dev } finally { Stop-Process -Id $backend.Id -ErrorAction SilentlyContinue }
    } else {
        npm run tauri dev
    }
} finally {
    Pop-Location
}
