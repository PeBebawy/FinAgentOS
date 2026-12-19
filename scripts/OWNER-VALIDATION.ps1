# FinAgentOS 1.0.0-rc.1 — owner validation sequence
#
# Runs the complete, non-live release validation. Every step prints its own
# result; the script stops on the first failure. It makes no provider request
# and never installs anything from the network unless you uncomment the
# packaging step.
#
# Usage (from the repository root):
#   powershell -ExecutionPolicy Bypass -File scripts\OWNER-VALIDATION.ps1

$ErrorActionPreference = "Stop"
$python = Join-Path $PSScriptRoot "..\.venv\Scripts\python.exe"
$repo = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $repo

Write-Host "`n== 1. Repository state =="
git rev-parse HEAD
git status --porcelain
git diff --stat

Write-Host "`n== 2. Python test collection =="
& $python -m pytest --collect-only -q

Write-Host "`n== 3. Full Python regression suite =="
& $python -m pytest -q

Write-Host "`n== 4. Ruff lint =="
& $python -m ruff check src tests scripts

Write-Host "`n== 5. Ruff formatting =="
& $python -m ruff format --check src tests scripts

Write-Host "`n== 6. Mypy =="
& $python -m mypy

Write-Host "`n== 7. Frontend tests, typecheck and production build =="
Push-Location web
npm test
npm run typecheck
npm run build
Pop-Location

Write-Host "`n== 8. Static demo clean build (bundle + fixture) =="
Remove-Item -Recurse -Force demo_site\dist -ErrorAction SilentlyContinue
& $python scripts\build_demo.py
Test-Path demo_site\dist\index.html
Test-Path demo_site\dist\data\demo-fixture.json

Write-Host "`n== 9. Northwind offline oracle benchmark and negative control =="
& $python -m finagentos eval dataset --dataset evaluation\dataset\v2\northwind-2026-11.json
& $python -m finagentos eval run --mode offline-fixture --create-demo `
  --path artifacts\validation\workspace --out artifacts\validation\northwind
# The adversarial fixture is the documented negative control.
& $python -m finagentos eval run --mode offline-fixture --fixture adversary `
  --path artifacts\validation\workspace --snapshot snap-2026-11-f205a5f6b07c `
  --out artifacts\validation\adversary

Write-Host "`n== 10. Second synthetic workspace acceptance suite =="
& $python -m pytest tests\integration\evaluation\test_nordvik_generalization.py -q

Write-Host "`n== 11. Packaging =="
# Requires `build` and `wheel`; install them explicitly if they are absent.
# & $python -m pip install build wheel
# Remove-Item -Recurse -Force build, dist -ErrorAction SilentlyContinue
# & $python -m build
# Get-ChildItem dist

Write-Host "`n== 12. Clean installation (optional, needs a wheel) =="
# py -3.11 -m venv .venv-rc
# .\.venv-rc\Scripts\python.exe -m pip install --upgrade pip
# .\.venv-rc\Scripts\python.exe -m pip install "dist\finagentos-1.0.0rc1-py3-none-any.whl[api]"
# .\.venv-rc\Scripts\finagentos.exe version
# .\.venv-rc\Scripts\finagentos.exe demo --workspace C:\temp\rc-demo

Write-Host "`nValidation sequence complete. Review every section above."
