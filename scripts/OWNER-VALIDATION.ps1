# FinAgentOS 1.0.0-rc.1 — owner validation sequence
#
# Runs the complete, non-live release validation. Every native command's exit
# code is checked; the script stops on the first failure. It makes no provider
# request and installs nothing from the network unless you uncomment the
# packaging step.
#
# ---------------------------------------------------------------------------
# Execution policy
# ---------------------------------------------------------------------------
# Windows PowerShell blocks local .ps1 files under the default policy. Options,
# in order of least surprise:
#
#   powershell -ExecutionPolicy Bypass -File scripts\OWNER-VALIDATION.ps1
#     Runs this one script without changing any machine setting.
#
#   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
#     Bypasses the policy for the current shell only.
#
# Do not change the machine-wide policy just to run a validation script.
#
# If script execution is not permitted at all, run the equivalent commands
# directly (each step in this file names its command):
#
#   .\.venv\Scripts\python.exe -m pytest --collect-only -q
#   .\.venv\Scripts\python.exe -m pytest -q
#   .\.venv\Scripts\python.exe -m ruff check src tests scripts
#   .\.venv\Scripts\python.exe -m ruff format --check src tests scripts
#   .\.venv\Scripts\python.exe -m mypy
#   cd web; npm.cmd test; npm.cmd run typecheck; npm.cmd run build; cd ..
#   .\.venv\Scripts\python.exe scripts\build_demo.py
#   .\.venv\Scripts\python.exe -m finagentos eval dataset --dataset evaluation\dataset\v2\northwind-2026-11.json
#   .\.venv\Scripts\python.exe -m finagentos eval run --mode offline-fixture --create-demo
#   .\.venv\Scripts\python.exe -m finagentos eval run --mode offline-fixture --fixture adversary
#   .\.venv\Scripts\python.exe -m pytest tests\integration\evaluation\test_nordvik_generalization.py -q
#
# No credential is read and no live provider is contacted by this script.
# ---------------------------------------------------------------------------

$ErrorActionPreference = "Stop"

$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$python = Join-Path $repo ".venv\Scripts\python.exe"
Set-Location $repo

if (-not (Test-Path -LiteralPath $python)) {
    throw "Project interpreter not found at $python. Create the .venv with Python 3.11 first."
}

# `npm` on Windows is a .cmd shim; invoke it explicitly.
$npmCommand = "npm"
if ($env:OS -eq "Windows_NT") {
    $npmCommand = (Get-Command npm.cmd -ErrorAction Stop).Source
}

function Invoke-Checked {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(Mandatory = $true)][string[]]$Arguments,
        [Parameter(Mandatory = $true)][string]$Label
    )
    Write-Host "-> $Label"
    & $FilePath @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Label failed with exit code $LASTEXITCODE."
    }
}

$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$validationRoot = Join-Path $repo "artifacts\validation-$stamp"
$workspace = Join-Path $validationRoot "workspace"
$northwindOut = Join-Path $validationRoot "northwind"
$adversaryOut = Join-Path $validationRoot "adversary"
New-Item -ItemType Directory -Force -Path $validationRoot | Out-Null

Write-Host "`n== 1. Repository state =="
Invoke-Checked -FilePath "git" -Arguments @("rev-parse", "HEAD") -Label "git rev-parse"
Invoke-Checked -FilePath "git" -Arguments @("status", "--porcelain") -Label "git status"
Invoke-Checked -FilePath "git" -Arguments @("diff", "--check") -Label "git diff --check"

Write-Host "`n== 2. Python test collection =="
Invoke-Checked -FilePath $python -Arguments @("-m", "pytest", "--collect-only", "-q") `
    -Label "test collection"

Write-Host "`n== 3. Full Python regression suite =="
Invoke-Checked -FilePath $python -Arguments @("-m", "pytest", "-q") `
    -Label "full regression suite"

Write-Host "`n== 4. Ruff lint =="
Invoke-Checked -FilePath $python -Arguments @("-m", "ruff", "check", "src", "tests", "scripts") `
    -Label "ruff check"

Write-Host "`n== 5. Ruff formatting =="
Invoke-Checked -FilePath $python -Arguments @("-m", "ruff", "format", "--check", "src", "tests", "scripts") `
    -Label "ruff format --check"

Write-Host "`n== 6. Mypy =="
Invoke-Checked -FilePath $python -Arguments @("-m", "mypy") -Label "mypy"

Write-Host "`n== 7. Frontend tests, typecheck and production build =="
Push-Location (Join-Path $repo "web")
try {
    Invoke-Checked -FilePath $npmCommand -Arguments @("test") -Label "frontend tests"
    Invoke-Checked -FilePath $npmCommand -Arguments @("run", "typecheck") -Label "TypeScript typecheck"
    Invoke-Checked -FilePath $npmCommand -Arguments @("run", "build") -Label "production UI build"
}
finally {
    Pop-Location
}

Write-Host "`n== 8. Static demo clean build (bundle + fixture) =="
$demoDist = Join-Path $repo "demo_site\dist"
Remove-Item -Recurse -Force $demoDist -ErrorAction SilentlyContinue
Invoke-Checked -FilePath $python -Arguments @((Join-Path $repo "scripts\build_demo.py")) `
    -Label "static demo build"
if (-not (Test-Path -LiteralPath (Join-Path $demoDist "index.html"))) {
    throw "Static demo build produced no index.html."
}
if (-not (Test-Path -LiteralPath (Join-Path $demoDist "data\demo-fixture.json"))) {
    throw "Static demo build produced no data/demo-fixture.json."
}

Write-Host "`n== 9. Northwind offline oracle benchmark and negative control =="
Invoke-Checked -FilePath $python `
    -Arguments @("-m", "finagentos", "eval", "dataset", "--dataset",
        (Join-Path $repo "evaluation\dataset\v2\northwind-2026-11.json")) `
    -Label "dataset validation"
Invoke-Checked -FilePath $python `
    -Arguments @("-m", "finagentos", "eval", "run", "--mode", "offline-fixture", "--create-demo",
        "--path", $workspace, "--out", $northwindOut) `
    -Label "Northwind offline oracle"
Invoke-Checked -FilePath $python `
    -Arguments @("-m", "finagentos", "eval", "run", "--mode", "offline-fixture", "--fixture", "adversary",
        "--path", $workspace, "--snapshot", "snap-2026-11-f205a5f6b07c", "--out", $adversaryOut) `
    -Label "adversarial negative control"

Write-Host "`n== 10. Second synthetic workspace acceptance suite =="
Invoke-Checked -FilePath $python `
    -Arguments @("-m", "pytest", "tests\integration\evaluation\test_nordvik_generalization.py", "-q") `
    -Label "Nordvik acceptance suite"

Write-Host "`n== 11. Packaging (optional, requires build/wheel) =="
# Uncomment after `python -m pip install build wheel`. The wheel includes the UI
# only if `npm run build` ran first (step 7 does that).
# Invoke-Checked -FilePath $python -Arguments @("-m", "pip", "install", "build", "wheel") -Label "install build tooling"
# Remove-Item -Recurse -Force (Join-Path $repo "build"), (Join-Path $repo "dist") -ErrorAction SilentlyContinue
# Invoke-Checked -FilePath $python -Arguments @("-m", "build") -Label "build distributions"
# Get-ChildItem (Join-Path $repo "dist")

Write-Host "`n== 12. Clean installation (optional, needs a wheel) =="
# $rcVenv = Join-Path $env:TEMP "finagentos-rc-venv"
# Invoke-Checked -FilePath "py" -Arguments @("-3.11", "-m", "venv", $rcVenv) -Label "create clean venv"
# $rcPython = Join-Path $rcVenv "Scripts\python.exe"
# Invoke-Checked -FilePath $rcPython -Arguments @("-m", "pip", "install", "--upgrade", "pip") -Label "upgrade pip"
# Invoke-Checked -FilePath $rcPython -Arguments @("-m", "pip", "install", ((Join-Path $repo "dist\finagentos-1.0.0rc1-py3-none-any.whl") + "[api]")) -Label "install wheel"
# Invoke-Checked -FilePath $rcPython -Arguments @("-m", "pip", "check") -Label "pip check"
# Invoke-Checked -FilePath (Join-Path $rcVenv "Scripts\finagentos.exe") -Arguments @("version") -Label "installed CLI version"
# Invoke-Checked -FilePath (Join-Path $rcVenv "Scripts\finagentos.exe") -Arguments @("demo", "--workspace", (Join-Path $env:TEMP "finagentos-rc-demo")) -Label "installed demo"

Write-Host "`n== 13. Non-blocking static demo smoke (loopback only) =="
# Start one short-lived server, probe it, and guarantee it is stopped before
# the script continues. Never leave a server holding this shell.
$demoServer = Start-Process -FilePath $python `
    -ArgumentList ('-m http.server 4173 --bind 127.0.0.1 --directory "{0}"' -f $demoDist) `
    -PassThru -WindowStyle Hidden
try {
    Start-Sleep -Seconds 2
    $response = Invoke-WebRequest -Uri "http://127.0.0.1:4173/" -UseBasicParsing -TimeoutSec 10
    if ($response.StatusCode -ne 200) {
        throw "Static demo smoke test returned HTTP $($response.StatusCode)."
    }
    Write-Host "Static demo served on 127.0.0.1:4173 (HTTP 200)."
}
finally {
    if ($null -ne $demoServer -and -not $demoServer.HasExited) {
        Stop-Process -Id $demoServer.Id -Force -ErrorAction SilentlyContinue
    }
}

Write-Host "`nValidation sequence complete. Review every section above."
Write-Host "Outputs: $validationRoot"
