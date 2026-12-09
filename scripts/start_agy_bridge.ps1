# Inicia el puente local de Antigravity CLI (`agy`) para que los agentes en Docker
# puedan usar tu cuenta Google AI Pro (sin extraer ni copiar tokens OAuth).

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

# Carga AGY_BRIDGE_TOKEN desde .env si existe
if (Test-Path ".env") {
    Get-Content ".env" | ForEach-Object {
        if ($_ -match "^\s*AGY_BRIDGE_TOKEN=(.*)$") {
            $env:AGY_BRIDGE_TOKEN = $matches[1].Trim()
        }
    }
}

$agyCmd = Get-Command agy -ErrorAction SilentlyContinue
$agyFallback = Join-Path $env:LOCALAPPDATA "agy\bin\agy.exe"
$agyFallbackCmd = Join-Path $env:LOCALAPPDATA "agy\bin\agy.cmd"

if (-not $agyCmd -and -not (Test-Path $agyFallback) -and -not (Test-Path $agyFallbackCmd)) {
    Write-Host ""
    Write-Host "ATENCION: No se detecta la CLI oficial 'agy' en este PC." -ForegroundColor Yellow
    Write-Host "1) Instalala ejecutando en PowerShell:" -ForegroundColor Cyan
    Write-Host "   irm https://antigravity.google/cli/install.ps1 | iex"
    Write-Host "2) Ejecuta 'agy' una vez para iniciar sesion con tu cuenta Google AI Pro en el navegador." -ForegroundColor Cyan
    Write-Host ""
}

$py = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    $py = "python"
}

Write-Host "Iniciando Antigravity CLI Host Bridge en http://127.0.0.1:8765 ..." -ForegroundColor Green
& $py "scripts\agy_host_bridge.py"
