# FinAgentOS 1.0.0-rc.1 — owner live benchmark commands
#
# NOT executed by the engineering handover. These commands make real provider
# requests and must be run only by the owner, with explicit egress approval.
# They send synthetic demo data only.

$ErrorActionPreference = "Stop"
$python = Join-Path $PSScriptRoot "..\.venv\Scripts\python.exe"
Set-Location (Resolve-Path (Join-Path $PSScriptRoot ".."))

# ---------------------------------------------------------------------------
# 0. Provider environment (example: DeepSeek V4 Pro on Nebius Token Factory).
#    The key is read from the environment and is never written to a file.
# ---------------------------------------------------------------------------
$env:FINAGENTOS_LIVE_PROVIDER = "openai_compatible"
$env:FINAGENTOS_LIVE_BASE_URL = "https://api.studio.nebius.ai/v1"
$env:FINAGENTOS_LIVE_MODEL    = "deepseek-ai/DeepSeek-V4-Pro-0813"
$env:FINAGENTOS_LIVE_EGRESS   = "1"
# $env:FINAGENTOS_API_KEY     = "<owner key — set interactively, never commit>"

# ---------------------------------------------------------------------------
# 1. Recreate the Northwind workspace and capture its snapshot id.
# ---------------------------------------------------------------------------
& $python -m finagentos demo --workspace artifacts\rc1\workspace
# Copy the printed snapshot id into $snapshot.
$snapshot = "snap-2026-11-f205a5f6b07c"

# ---------------------------------------------------------------------------
# 2. Dry run: validates configuration and context without any network call.
# ---------------------------------------------------------------------------
& $python -m finagentos agent-live `
  --path artifacts\rc1\workspace --snapshot $snapshot `
  --question "What was total revenue in November 2026?" --dry-run

# ---------------------------------------------------------------------------
# 3. Final DeepSeek Pro 30-case benchmark.
#    Supply a fresh owner approval file; do not reuse an earlier run label.
# ---------------------------------------------------------------------------
& $python -m finagentos eval run --mode live `
  --path artifacts\rc1\workspace --snapshot $snapshot `
  --confirm-live --authorization artifacts\rc1\approval-deepseekpro.json `
  --run-label owner-rc1-deepseekpro-full `
  --out artifacts\eval-v2\owner-rc1-deepseekpro-full

# ---------------------------------------------------------------------------
# 4. Optional: compare the alternative hosted model.
# ---------------------------------------------------------------------------
$env:FINAGENTOS_LIVE_MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1017"
& $python -m finagentos eval run --mode live `
  --path artifacts\rc1\workspace --snapshot $snapshot `
  --confirm-live --authorization artifacts\rc1\approval-flash.json `
  --run-label owner-rc1-flash-full `
  --out artifacts\eval-v2\owner-rc1-flash-full

# ---------------------------------------------------------------------------
# 5. DeepSeek Pro on the second synthetic workspace (Nordvik, SEK).
# ---------------------------------------------------------------------------
& $python -m finagentos nordvik-workspace --path artifacts\rc1\nordvik
# Copy the printed snapshot id into $nordvikSnapshot.
$nordvikSnapshot = "snap-2027-06-2ca7d62304ca"

$env:FINAGENTOS_LIVE_MODEL = "deepseek-ai/DeepSeek-V4-Pro-0813"
& $python -m finagentos eval run --mode live `
  --dataset evaluation\dataset\v2\nordvik-2027-06.json `
  --path artifacts\rc1\nordvik --snapshot $nordvikSnapshot `
  --confirm-live --authorization artifacts\rc1\approval-nordvik.json `
  --run-label owner-rc1-nordvik `
  --out artifacts\eval-v2\owner-rc1-nordvik

# ---------------------------------------------------------------------------
# 6. Release-candidate build and clean installation.
# ---------------------------------------------------------------------------
& $python -m pip install build wheel
Remove-Item -Recurse -Force build, dist -ErrorAction SilentlyContinue
& $python -m build
Get-ChildItem dist

py -3.11 -m venv .venv-rc
.\.venv-rc\Scripts\python.exe -m pip install --upgrade pip
.\.venv-rc\Scripts\python.exe -m pip install "dist\finagentos-1.0.0rc1-py3-none-any.whl[api]"
.\.venv-rc\Scripts\finagentos.exe version
.\.venv-rc\Scripts\finagentos.exe demo --workspace C:\temp\rc-demo

# ---------------------------------------------------------------------------
# 7. Public demo and release review.
# ---------------------------------------------------------------------------
& $python scripts\build_demo.py
& $python -m http.server 4173 --directory demo_site\dist
# In another shell: open http://127.0.0.1:4173/
git status --porcelain
git diff --stat
# When satisfied, stage and commit deliberately; create a tag only by owner
# decision. This script does not commit, tag, push or publish.
