# FinAgentOS local workspace launcher (Windows PowerShell).
# Starts the loopback-only API and serves the prebuilt browser workspace.
# No global dependency installation, no provider connection, no admin rights.

param(
    [int]$Port = 8000,
    [string]$Root = "finagentos-workspaces"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $Python)) {
    Write-Host "Python 3.11 project venv not found at $Python" -ForegroundColor Red
    Write-Host "Create it with: py -3.11 -m venv .venv"
    Write-Host "Then install:   .venv\Scripts\python.exe -m pip install -e '.[api]'"
    exit 1
}

& $Python -c "import fastapi, uvicorn" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "The API extras are not installed." -ForegroundColor Red
    Write-Host "Install them with: .venv\Scripts\python.exe -m pip install -e '.[api]'"
    exit 1
}

$inUse = $false
try {
    $inUse = (Test-NetConnection -ComputerName "127.0.0.1" -Port $Port -WarningAction SilentlyContinue).TcpTestSucceeded
} catch {
    $inUse = $false
}
if ($inUse) {
    Write-Host "Port $Port is already in use. Choose another port, e.g. -Port 8001." -ForegroundColor Red
    Write-Host "FinAgentOS never kills an unrelated process."
    exit 1
}

Push-Location $ProjectRoot
try {
    Write-Host "Starting FinAgentOS on http://127.0.0.1:$Port/"
    & $Python -m finagentos ui --root $Root --port $Port
} finally {
    Pop-Location
}
