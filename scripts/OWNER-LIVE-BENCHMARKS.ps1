# FinAgentOS 1.0.0-rc.1 — owner live benchmark commands
#
# NOT executed by the engineering handover. These commands make real provider
# requests and must be run only by the owner, with explicit egress approval.
# They send synthetic demo data only. No credential is written to a file.
#
# ---------------------------------------------------------------------------
# Execution policy
# ---------------------------------------------------------------------------
# Windows PowerShell blocks local .ps1 files under the default policy:
#
#   powershell -ExecutionPolicy Bypass -File scripts\OWNER-LIVE-BENCHMARKS.ps1
#     Runs this one script without changing any machine setting.
#
#   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
#     Bypasses the policy for the current shell only.
#
# If script execution is not permitted, run the commands directly. Each block
# below is self-contained; the essential ones are:
#
#   .\.venv\Scripts\python.exe -m finagentos demo --workspace artifacts\rc1-live\<stamp>\northwind
#   .\.venv\Scripts\python.exe -m finagentos eval dataset --dataset evaluation\dataset\v2\northwind-2026-11.json
#   .\.venv\Scripts\python.exe -m finagentos eval run --mode live `
#       --path artifacts\rc1-live\<stamp>\northwind --snapshot <snapshot> `
#       --confirm-live --authorization artifacts\rc1-live\<stamp>\northwind-approval.json `
#       --run-label owner-rc1-northwind-<stamp> `
#       --out artifacts\rc1-live\<stamp>\northwind-results
#   .\.venv\Scripts\python.exe -m finagentos nordvik-workspace --path artifacts\rc1-live\<stamp>\nordvik
#   .\.venv\Scripts\python.exe -m finagentos eval run --mode live `
#       --dataset evaluation\dataset\v2\nordvik-2027-06.json `
#       --path artifacts\rc1-live\<stamp>\nordvik --snapshot <snapshot> `
#       --confirm-live --authorization artifacts\rc1-live\<stamp>\nordvik-approval.json `
#       --run-label owner-rc1-nordvik-<stamp> `
#       --out artifacts\rc1-live\<stamp>\nordvik-results
#   .\.venv\Scripts\python.exe -m build --outdir artifacts\rc1-live\<stamp>\dist
#
# Required environment (set by this script, cleared in `finally`):
#   FINAGENTOS_LIVE_PROVIDER=openai_compatible
#   FINAGENTOS_LIVE_BASE_URL=https://api.tokenfactory.nebius.com/v1
#   FINAGENTOS_LIVE_MODEL=deepseek-ai/DeepSeek-V4-Pro-0813
#   FINAGENTOS_LIVE_EGRESS=enabled      # literal string; `1` is rejected
#   FINAGENTOS_API_KEY=<entered interactively, never printed or stored>
# ---------------------------------------------------------------------------

$ErrorActionPreference = "Stop"

$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$python = Join-Path $repo ".venv\Scripts\python.exe"
Set-Location $repo

if (-not (Test-Path -LiteralPath $python)) {
    throw "Project interpreter not found at $python. Create the .venv with Python 3.11 first."
}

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

function Invoke-Capture {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(Mandatory = $true)][string[]]$Arguments,
        [Parameter(Mandatory = $true)][string]$Label
    )
    Write-Host "-> $Label"
    $output = & $FilePath @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Label failed with exit code $LASTEXITCODE."
    }
    return $output
}

function Get-SnapshotId {
    param([Parameter(Mandatory = $true)][object[]]$Output)
    foreach ($line in $Output) {
        $text = [string]$line
        if ($text -match 'Snapshot:\s+(snap-\d{4}-\d{2}-[0-9a-f]+)') {
            return $Matches[1]
        }
    }
    throw "The command output did not contain a snapshot id."
}

function New-DatasetApproval {
    param(
        [Parameter(Mandatory = $true)][string]$DatasetPath,
        [Parameter(Mandatory = $true)][string]$SnapshotId,
        [Parameter(Mandatory = $true)][string]$Model,
        [Parameter(Mandatory = $true)][string]$ApprovalPath
    )
    $code = @'
import datetime
import json
import sys
from pathlib import Path

from finagentos.evaluation.dataset import canonical_dataset_digest, load_dataset

dataset_path, snapshot_id, model, approval_path = sys.argv[1:5]
dataset = load_dataset(Path(dataset_path))
now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
payload = {
    "approval_id": f"owner-{now}-{dataset.dataset_id}",
    "approved_by": "owner",
    "provider_id": "openai_compatible",
    "endpoint_host": "api.tokenfactory.nebius.com",
    "model": model,
    "dataset_id": dataset.dataset_id,
    "dataset_version": dataset.dataset_version,
    "dataset_digest": canonical_dataset_digest(dataset),
    "snapshot_id": snapshot_id,
    "case_ids": [scenario.scenario_id for scenario in dataset.scenarios],
    "max_model_calls": 6,
    "max_tool_calls": 10,
    "max_tokens": 24000,
    "max_wall_seconds": 120,
}
Path(approval_path).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
print(f"approval {payload['approval_id']} -> {approval_path}")
'@
    $codePath = Join-Path (Split-Path -Parent $ApprovalPath) "make-approval.py"
    [System.IO.File]::WriteAllText($codePath, $code, [System.Text.UTF8Encoding]::new($false))
    Invoke-Checked -FilePath $python -Arguments @($codePath, $DatasetPath, $SnapshotId, $Model, $ApprovalPath) `
        -Label "generate dataset-bound approval"
}

# Unique run root: never overwrite a prior live result.
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$runRoot = Join-Path $repo "artifacts\rc1-live-$stamp"
$suffix = 1
while (Test-Path -LiteralPath $runRoot) {
    $runRoot = Join-Path $repo ("artifacts\rc1-live-$stamp-" + $suffix)
    $suffix++
}
New-Item -ItemType Directory -Path $runRoot | Out-Null

$northwindDataset = Join-Path $repo "evaluation\dataset\v2\northwind-2026-11.json"
$nordvikDataset = Join-Path $repo "evaluation\dataset\v2\nordvik-2027-06.json"
$model = "deepseek-ai/DeepSeek-V4-Pro-0813"

Write-Host "Run root: $runRoot"
Write-Host "This script sends synthetic demo data to a hosted provider. Do not continue unless the owner has approved that egress."

try {
    # ---------------------------------------------------------------------
    # 0. Provider environment and credential entry
    # ---------------------------------------------------------------------
    $env:FINAGENTOS_LIVE_PROVIDER = "openai_compatible"
    $env:FINAGENTOS_LIVE_BASE_URL = "https://api.tokenfactory.nebius.com/v1"
    $env:FINAGENTOS_LIVE_MODEL = $model
    $env:FINAGENTOS_LIVE_EGRESS = "enabled"

    if (-not $env:FINAGENTOS_API_KEY) {
        $secureKey = Read-Host -AsSecureString "Enter FINAGENTOS_API_KEY (input hidden; never stored)"
        $credential = New-Object System.Net.NetworkCredential("", $secureKey)
        $env:FINAGENTOS_API_KEY = $credential.Password
        Remove-Variable -Name secureKey, credential -ErrorAction SilentlyContinue
    }

    # ---------------------------------------------------------------------
    # 1. Northwind workspace and snapshot
    # ---------------------------------------------------------------------
    $northwindWorkspace = Join-Path $runRoot "northwind"
    $northwindOutput = Invoke-Capture -FilePath $python `
        -Arguments @("-m", "finagentos", "demo", "--workspace", $northwindWorkspace) `
        -Label "create Northwind workspace"
    $northwindSnapshot = Get-SnapshotId -Output $northwindOutput
    Write-Host "Northwind snapshot: $northwindSnapshot"

    # ---------------------------------------------------------------------
    # 2. Dry run: validates configuration and context without a network call
    # ---------------------------------------------------------------------
    Invoke-Checked -FilePath $python `
        -Arguments @("-m", "finagentos", "agent-live",
            "--path", $northwindWorkspace, "--snapshot", $northwindSnapshot,
            "--question", "What was total revenue in November 2026?", "--dry-run") `
        -Label "live configuration dry run"

    # ---------------------------------------------------------------------
    # 3. Dataset-bound approval and final Northwind benchmark
    # ---------------------------------------------------------------------
    Invoke-Checked -FilePath $python `
        -Arguments @("-m", "finagentos", "eval", "dataset", "--dataset", $northwindDataset) `
        -Label "validate Northwind dataset"
    $northwindApproval = Join-Path $runRoot "northwind-approval.json"
    New-DatasetApproval -DatasetPath $northwindDataset -SnapshotId $northwindSnapshot `
        -Model $model -ApprovalPath $northwindApproval

    Invoke-Checked -FilePath $python `
        -Arguments @("-m", "finagentos", "eval", "run", "--mode", "live",
            "--dataset", $northwindDataset,
            "--path", $northwindWorkspace, "--snapshot", $northwindSnapshot,
            "--confirm-live", "--authorization", $northwindApproval,
            "--run-label", "owner-rc1-northwind-$stamp",
            "--out", (Join-Path $runRoot "northwind-results")) `
        -Label "Northwind live benchmark"

    # ---------------------------------------------------------------------
    # 4. Second synthetic workspace (Nordvik, SEK)
    # ---------------------------------------------------------------------
    $nordvikWorkspace = Join-Path $runRoot "nordvik"
    $nordvikOutput = Invoke-Capture -FilePath $python `
        -Arguments @("-m", "finagentos", "nordvik-workspace", "--path", $nordvikWorkspace) `
        -Label "create Nordvik workspace"
    $nordvikSnapshot = Get-SnapshotId -Output $nordvikOutput
    Write-Host "Nordvik snapshot: $nordvikSnapshot"

    $nordvikApproval = Join-Path $runRoot "nordvik-approval.json"
    New-DatasetApproval -DatasetPath $nordvikDataset -SnapshotId $nordvikSnapshot `
        -Model $model -ApprovalPath $nordvikApproval

    Invoke-Checked -FilePath $python `
        -Arguments @("-m", "finagentos", "eval", "run", "--mode", "live",
            "--dataset", $nordvikDataset,
            "--path", $nordvikWorkspace, "--snapshot", $nordvikSnapshot,
            "--confirm-live", "--authorization", $nordvikApproval,
            "--run-label", "owner-rc1-nordvik-$stamp",
            "--out", (Join-Path $runRoot "nordvik-results")) `
        -Label "Nordvik live benchmark"

    # ---------------------------------------------------------------------
    # 5. Optional: alternative hosted model (commented out by default)
    # ---------------------------------------------------------------------
    # $env:FINAGENTOS_LIVE_MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1017"
    # ... regenerate an approval bound to that model and run into
    # "$runRoot\flash-results". Never reuse the Pro approval.
    $env:FINAGENTOS_LIVE_MODEL = $model

    # ---------------------------------------------------------------------
    # 6. Release-candidate build and clean installation
    # ---------------------------------------------------------------------
    Write-Host "`n== Packaging =="
    Push-Location (Join-Path $repo "web")
    try {
        Invoke-Checked -FilePath $npmCommand -Arguments @("run", "build") -Label "production UI build"
    }
    finally {
        Pop-Location
    }

    $pkgDir = Join-Path $runRoot "dist"
    Invoke-Checked -FilePath $python -Arguments @("-m", "build", "--outdir", $pkgDir) `
        -Label "build wheel and sdist"
    Get-ChildItem $pkgDir | ForEach-Object {
        $hash = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash
        Write-Host ("{0}  SHA-256 {1}" -f $_.Name, $hash)
    }

    $rcVenv = Join-Path $env:TEMP "finagentos-rc-venv-$stamp"
    Invoke-Checked -FilePath "py" -Arguments @("-3.11", "-m", "venv", $rcVenv) `
        -Label "create clean Python 3.11 venv"
    $rcPython = Join-Path $rcVenv "Scripts\python.exe"
    $rcCli = Join-Path $rcVenv "Scripts\finagentos.exe"
    Invoke-Checked -FilePath $rcPython -Arguments @("-m", "pip", "install", "--upgrade", "pip") `
        -Label "upgrade pip"
    $wheel = Join-Path $pkgDir "finagentos-1.0.0rc1-py3-none-any.whl"
    Invoke-Checked -FilePath $rcPython -Arguments @("-m", "pip", "install", ($wheel + "[api]")) `
        -Label "install RC1 wheel"
    Invoke-Checked -FilePath $rcPython -Arguments @("-m", "pip", "check") -Label "pip check"
    Invoke-Checked -FilePath $rcCli -Arguments @("version") -Label "installed CLI version"
    Invoke-Checked -FilePath $rcCli -Arguments @("--help") -Label "installed CLI help"
    $rcDemoRoot = Join-Path $env:TEMP "finagentos-rc-demo-$stamp"
    New-Item -ItemType Directory -Force -Path $rcDemoRoot | Out-Null
    Set-Location $rcDemoRoot
    try {
        Invoke-Checked -FilePath $rcCli -Arguments @("demo") -Label "installed demo"
    }
    finally {
        Set-Location $repo
    }

    # Served-index smoke of the installed UI. This is not a full UI acceptance
    # and must not be reported as one; a human still has to review the pages.
    $rcUiRoot = Join-Path $env:TEMP "finagentos-rc-ui-$stamp"
    $uiServer = Start-Process -FilePath $rcCli `
        -ArgumentList ('ui --root "{0}" --host 127.0.0.1 --port 8011' -f $rcUiRoot) `
        -PassThru -WindowStyle Hidden
    try {
        Start-Sleep -Seconds 3
        $uiResponse = Invoke-WebRequest -Uri "http://127.0.0.1:8011/" -UseBasicParsing -TimeoutSec 10
        if ($uiResponse.StatusCode -ne 200) {
            throw "Installed UI smoke returned HTTP $($uiResponse.StatusCode)."
        }
        Write-Host "Installed UI served HTTP 200 on 127.0.0.1:8011 (manual review still required)."
    }
    finally {
        if ($null -ne $uiServer -and -not $uiServer.HasExited) {
            Stop-Process -Id $uiServer.Id -Force -ErrorAction SilentlyContinue
        }
    }

    # ---------------------------------------------------------------------
    # 7. Static public demo (non-blocking) and repository review
    # ---------------------------------------------------------------------
    Write-Host "`n== Static demo =="
    Invoke-Checked -FilePath $python -Arguments @((Join-Path $repo "scripts\build_demo.py")) `
        -Label "static demo build"
    $demoDist = Join-Path $repo "demo_site\dist"
    $demoServer = Start-Process -FilePath $python `
        -ArgumentList ('-m http.server 4173 --bind 127.0.0.1 --directory "{0}"' -f $demoDist) `
        -PassThru -WindowStyle Hidden
    try {
        Start-Sleep -Seconds 2
        $demoResponse = Invoke-WebRequest -Uri "http://127.0.0.1:4173/" -UseBasicParsing -TimeoutSec 10
        if ($demoResponse.StatusCode -ne 200) {
            throw "Static demo returned HTTP $($demoResponse.StatusCode)."
        }
        Write-Host "Static demo served HTTP 200 on 127.0.0.1:4173."
    }
    finally {
        if ($null -ne $demoServer -and -not $demoServer.HasExited) {
            Stop-Process -Id $demoServer.Id -Force -ErrorAction SilentlyContinue
        }
    }

    Invoke-Checked -FilePath "git" -Arguments @("status", "--porcelain") -Label "git status"
    Invoke-Checked -FilePath "git" -Arguments @("diff", "--check") -Label "git diff --check"
}
finally {
    Remove-Item Env:\FINAGENTOS_API_KEY -ErrorAction SilentlyContinue
    Remove-Item Env:\FINAGENTOS_LIVE_EGRESS -ErrorAction SilentlyContinue
    Remove-Item Env:\FINAGENTOS_LIVE_PROVIDER -ErrorAction SilentlyContinue
    Remove-Item Env:\FINAGENTOS_LIVE_BASE_URL -ErrorAction SilentlyContinue
    Remove-Item Env:\FINAGENTOS_LIVE_MODEL -ErrorAction SilentlyContinue
    Write-Host "Provider credential and egress settings cleared from this process."
}

Write-Host "`nLive benchmark sequence complete. Results: $runRoot"
Write-Host "No commit, tag, push or publish was performed. Create a tag only by owner decision."
