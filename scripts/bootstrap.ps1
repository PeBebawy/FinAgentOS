<#
.SYNOPSIS
    Create the project-local Python 3.11 virtual environment and install FinAgentOS.

.DESCRIPTION
    Uses the explicit 3.11 interpreter documented in docs/ARCHITECTURE.md §14.
    The `python`/`python3` commands on PATH resolve to 3.14 on this machine and
    are not used. Neither the Hermes installation nor the system Python is
    modified.

    Idempotent: re-running updates the existing environment in place.
#>

$ErrorActionPreference = 'Stop'

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Interpreter = 'C:\Users\pebeb\AppData\Local\Programs\Python\Python311\python.exe'
$VenvPython = Join-Path $ProjectRoot '.venv\Scripts\python.exe'

if (-not (Test-Path -LiteralPath $Interpreter)) {
    throw "Python 3.11 interpreter not found at $Interpreter. Install Python 3.11 or update this script."
}

$version = & $Interpreter -c "import sys; print('%d.%d.%d' % sys.version_info[:3])"
if (-not $version.StartsWith('3.11')) {
    throw "Expected Python 3.11.x, found $version at $Interpreter."
}
Write-Host "Using interpreter $Interpreter (Python $version)"

if (-not (Test-Path -LiteralPath $VenvPython)) {
    Write-Host 'Creating virtual environment at .venv'
    & $Interpreter -m venv (Join-Path $ProjectRoot '.venv')
}
else {
    Write-Host 'Virtual environment already exists at .venv; reusing it.'
}

$venvVersion = & $VenvPython -c "import sys; print('%d.%d.%d' % sys.version_info[:3])"
if (-not $venvVersion.StartsWith('3.11')) {
    throw "The virtual environment must run Python 3.11.x, found $venvVersion."
}

Write-Host 'Upgrading pip'
& $VenvPython -m pip install --upgrade pip

Write-Host 'Installing FinAgentOS in editable mode with dev extras'
# The relative path '.' is used deliberately: it avoids path-format issues
# between PowerShell and the pip resolver.
Push-Location $ProjectRoot
try {
    & $VenvPython -m pip install -e '.[dev]'
}
finally {
    Pop-Location
}

Write-Host 'Verifying the import'
& $VenvPython -c "import finagentos; print('finagentos', finagentos.__version__)"

Write-Host 'Done. Run the checks with:'
Write-Host '  .\.venv\Scripts\python.exe -m pytest'
Write-Host '  .\.venv\Scripts\python.exe -m ruff check .'
Write-Host '  .\.venv\Scripts\python.exe -m mypy'
