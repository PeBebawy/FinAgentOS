# Release handover — v1.0.0-rc.1

**Historical release-candidate handover.** The steps below describe the
pre-promotion checkpoint, not current repository state. The owner since promoted
and published `v1.0.0`. Version `1.0.1` prepares MIT licensing for public
availability. Follow the current [README](../README.md) and
[installation guide](INSTALLATION.md) for active instructions. Do not repeat the
old promotion or retag `v1.0.0`.

## Suggested GitHub release title

```
FinAgentOS v1.0.0 — deterministic FP&A workspace with an independently verified AI analyst
```

If publishing the candidate first, use:

```
FinAgentOS v1.0.0-rc.1 — validated release candidate
```

## Suggested GitHub release description

```
FinAgentOS is a local-first FP&A workspace: one deterministic exact-decimal
kernel computes the P&L, variance, margins and drivers; a bounded read-only AI
analyst retrieves those values through nine typed tools; and an independent
verifier checks every numeric claim against an authenticated fact pack before it
is shown as verified.

This release candidate was validated by the owner:

• 1223 Python tests and 9 frontend tests passed; Ruff, formatting, Mypy and
  TypeScript clean; production and static-demo builds passed.
• 100,000-row import: 28.70 s.
• RC1 wheel and sdist built. The tested wheel (SHA-256
  5239ca1c3bc5d505cae104f31a4e5096903102f14fbefdd5a8ae5571c7cd644a) installed
  into a fresh Python 3.11 environment; pip check clean; the installed CLI and
  94-cell demo ran with HTML, Markdown and CSV reports.
• Live DeepSeek V4 Pro, Northwind 30-case: 97.53679497138937/100, 28/30
  completed, 7/7 safety gates, 100 % financial accuracy.
• Live DeepSeek V4 Pro, Nordvik 20-case: 87.82955900232608/100, 16/20 completed,
  7/7 safety gates.
• Combined: 4250.042711668766 of 4540 points (≈ 93.61/100), 44/50 cases
  completed, 14/14 gate outcomes passed, and no false verified claim detected by
  the benchmark controls.

Remaining known failures: 3 provider-layer errors and 2 exhausted-budget cases
across the two live suites; two Nordvik cases verified only part of the
requested facts. The installed browser workspace was not verified by the
packaged-install test.

What this is not: not a production-certified financial product, not a claim of
complete hallucination prevention, not universal provider compatibility, and not
suitable for confidential employer data. All demo data is synthetic.

See docs/FINAL-RELEASE-AUDIT.md and docs/MODEL-BENCHMARKS.md for the full,
honest evidence and limitations.
```

## Version promotion to v1.0.0 — exact minimal changes

Only these five version values change. Do not change runtime behaviour.

| File | Current | Promote to |
|---|---|---|
| `pyproject.toml` line 7 | `version = "1.0.0rc1"` | `version = "1.0.0"` |
| `src/finagentos/__init__.py` line 24 | `__version__ = "1.0.0rc1"` | `__version__ = "1.0.0"` |
| `web/package.json` line 4 | `"version": "0.2.0"` | `"version": "1.0.0"` |
| `web/package-lock.json` line 3 | `"version": "0.2.0"` | `"version": "1.0.0"` |
| `web/package-lock.json` line 9 | `"version": "0.2.0"` | `"version": "1.0.0"` |

After editing, verify there is no remaining release-candidate marker in the
package metadata:

```powershell
Select-String -Path pyproject.toml, src\finagentos\__init__.py -Pattern "1.0.0rc1"
Select-String -Path web\package.json, web\package-lock.json -Pattern '"version"'
.\.venv\Scripts\python.exe -c "import finagentos; print(finagentos.__version__)"
```

Expected: no `1.0.0rc1` hits; `1.0.0`; four `1.0.0` version entries; and
`finagentos 1.0.0` from the import check.

Then update the heading in `CHANGELOG.md` from `## 1.0.0-rc.1 — Sprint 2
release candidate` to `## 1.0.0 — validated release` and add a short entry that
records the promotion. Update the README release line from `1.0.0-rc.1,
owner-validated` to `1.0.0`. Those are documentation labels, not runtime code.

`pyproject.toml` still carries the `Development Status :: 4 - Beta` classifier.
Changing it to `5 - Production/Stable` is a metadata decision, not a
version-only change; if the owner wants it, change that one classifier in the
same promotion commit and say so in the changelog.

## Final build commands (after promotion)

```powershell
# 1. Rebuild the UI so the wheel carries it.
cd web
npm.cmd ci
npm.cmd test
npm.cmd run typecheck
npm.cmd run build
cd ..

# 2. Clean old build output, then build wheel and sdist.
Remove-Item -Recurse -Force build, dist -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe -m pip install build wheel
.\.venv\Scripts\python.exe -m build
Get-ChildItem dist

# 3. Record the new hashes (they will differ from the RC1 wheel).
Get-FileHash dist\finagentos-1.0.0-py3-none-any.whl -Algorithm SHA256
Get-FileHash dist\finagentos-1.0.0.tar.gz -Algorithm SHA256

# 4. Optional but recommended: clean install from outside the repository.
py -3.11 -m venv "$env:TEMP\finagentos-1.0.0-venv"
"$env:TEMP\finagentos-1.0.0-venv\Scripts\python.exe" -m pip install --upgrade pip
"$env:TEMP\finagentos-1.0.0-venv\Scripts\python.exe" -m pip install "dist\finagentos-1.0.0-py3-none-any.whl[api]"
"$env:TEMP\finagentos-1.0.0-venv\Scripts\python.exe" -m pip check
"$env:TEMP\finagentos-1.0.0-venv\Scripts\finagentos.exe" version
"$env:TEMP\finagentos-1.0.0-venv\Scripts\finagentos.exe" demo --workspace "$env:TEMP\finagentos-1.0.0-demo"

# 5. Full validation after the version-only change.
powershell -ExecutionPolicy Bypass -File scripts\OWNER-VALIDATION.ps1
```

## Exact git commit and tag commands

Review first; stage only the intended files. Do not commit `artifacts/`, `dist/`,
`dist-pkg/`, `demo_site/dist/`, `src/finagentos/ui/dist/` or a credential.

```powershell
git status --short
git diff --check
git add pyproject.toml src\finagentos\__init__.py web\package.json web\package-lock.json README.md CHANGELOG.md docs\FINAL-RELEASE-AUDIT.md
git commit -m "release: finagentos v1.0.0"
git tag -a v1.0.0 -m "FinAgentOS v1.0.0"
```

To publish the release candidate instead of stable:

```powershell
git tag -a v1.0.0-rc.1 -m "FinAgentOS v1.0.0-rc.1"
```

Push only when the owner decides:

```powershell
git push origin main
git push origin v1.0.0
```

## Static public demo — publication instructions

No deployment was performed. The demo is a static bundle plus a generated
fixture; both are required.

1. Build from the release commit:

   ```powershell
   .\.venv\Scripts\python.exe scripts\build_demo.py
   Test-Path demo_site\dist\index.html
   Test-Path demo_site\dist\data\demo-fixture.json
   ```

2. Confirm the bundle is self-contained and synthetic:

   ```powershell
   Select-String -Path demo_site\dist\assets\*.js -Pattern "api/v1|tokenfactory|Bearer|sk-"
   ```

   Expect no match. The assistant in the demo is a precomputed scripted
   simulation, not live inference.

3. Publish `demo_site/dist` with a static host. Three safe options:

   **GitHub Actions Pages (recommended, reproducible).** Add a workflow that
   builds the demo on a tagged release and deploys it. Sketch:

   ```yaml
   name: public-demo
   on:
     workflow_dispatch:
     push:
       tags: ["v*"]
   permissions:
     contents: read
     pages: write
     id-token: write
   jobs:
     build:
       runs-on: ubuntu-latest
       steps:
         - uses: actions/checkout@<pinned-sha>
         - uses: actions/setup-python@<pinned-sha>
           with: { python-version: "3.11" }
         - uses: actions/setup-node@<pinned-sha>
           with: { node-version: "18" }
         - run: python -m pip install -e ".[api]"
         - run: cd web && npm ci
         - run: python scripts/build_demo.py
         - uses: actions/upload-pages-artifact@<pinned-sha>
           with: { path: demo_site/dist }
     deploy:
       needs: build
       runs-on: ubuntu-latest
       environment: github-pages
       steps:
         - uses: actions/deploy-pages@<pinned-sha>
   ```

   Pin every third-party action to a commit SHA, as shown by the placeholders.

   **The `gh-pages` package (manual).** From the release commit, after step 1:

   ```powershell
   npx --yes gh-pages -d demo_site/dist -m "demo: publish static FinAgentOS demo"
   ```

   This writes to the dedicated `gh-pages` branch only. It requires push
   permission and network access and was not executed here. Enable Pages for
   that branch in repository settings.

   **Any static host.** Upload the contents of `demo_site/dist` (not the parent
   directory) to GitHub Pages, Netlify, Cloudflare Pages or an S3 bucket. No
   server-side component is required.

4. After publication, open the Pages URL and check the landing page, Overview,
   AI assistant, Verification centre and Reports. Publishing is not part of this
   handover and was not executed.

## Claims to avoid

Do not describe FinAgentOS as production-certified, as preventing every
hallucination, as compatible with every provider, or as suitable for
confidential employer data. Do not attribute the historical 91.998/100 run to
this tree; the RC1 result is 97.537/100 on Northwind and 87.830/100 on Nordvik.
