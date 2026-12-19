# Installation and startup

Status of this document: **version `1.0.0`, promoted from the owner-validated
release candidate `1.0.0-rc.1` by a version-and-documentation change only.** The
wheel build and the clean installation below were executed by the owner against
the RC1 tree and wheel; their results are recorded here and labelled RC1. A step
whose result was not supplied is marked **NOT VERIFIED**; it is not reported as
passed.

Version coherence, checked in this tree: `pyproject.toml`,
`finagentos.__version__`, `web/package.json` and `web/package-lock.json` all
report `1.0.0`, no `1.0.0rc1` marker remains in package metadata, and
`finagentos version` prints `FinAgentOS 1.0.0`.

## Interpreter and platform

- Python **3.11** is the project interpreter (`>=3.11,<3.13`).
- On the owner's Windows machine it lives at
  `C:\Users\pebeb\AppData\Local\Programs\Python\Python311\python.exe` and the
  project venv at `C:\FinAgentOS\.venv`.
- The `python` on PATH may resolve to a newer version. Always use the venv
  interpreter (`.\.venv\Scripts\python.exe`).
- Node 18+ is required only to build the browser UI or the static demo.

## Editable developer installation (Windows PowerShell)

```powershell
cd C:\FinAgentOS
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[api,dev]"
.\.venv\Scripts\python.exe -m finagentos version
```

`.[dev]` adds pytest, hypothesis, ruff and mypy. `.[api]` adds FastAPI,
uvicorn, pydantic, python-multipart and httpx. The offline financial core
installs without either extra: `pip install -e .`.

## Editable developer installation (Linux/macOS)

```bash
cd FinAgentOS
python3.11 -m venv .venv
./.venv/bin/python -m pip install --upgrade pip
./.venv/bin/python -m pip install -e ".[api,dev]"
./.venv/bin/python -m finagentos version
```

Linux/macOS is supported by the code and the console script but was not
exercised end to end in this session. The documented and tested platform is
Windows with Python 3.11.

## Launch the local workspace

```powershell
.\.venv\Scripts\python.exe -m finagentos ui --root finagentos-workspaces --port 8000
```

The server binds `127.0.0.1` only. Open <http://127.0.0.1:8000> and choose
**Initialize Northwind demo**. The prebuilt UI is served from
`src/finagentos/ui/dist`; no Node process is needed at runtime.

Alternative helper scripts: `scripts\start_local.ps1` and
`scripts\start_local.sh`, `scripts\bootstrap.ps1` and `scripts\bootstrap.sh`.
The PowerShell script is the exercised path.

## Run without installing

From the repository root the package is importable with `python -m finagentos`
because `src` is on the path when the project is installed in editable mode.
Without any installation, prefix with `PYTHONPATH=src` on POSIX shells.

## CLI outside the repository

Once installed (editable or from a wheel), the console script works from any
directory:

```powershell
finagentos version
finagentos demo
finagentos agent-demo --path C:\temp\agent-demo
```

Demo workspaces are created relative to the current directory or the explicit
`--path`/`--workspace`.

## Building distributions

Verified by the owner from the release-candidate tree (`1.0.0rc1`), after
`npm run build` in `web/` so the prebuilt UI is present:

```powershell
.\.venv\Scripts\python.exe -m pip install build wheel
.\.venv\Scripts\python.exe -m build
```

Produced:

- `dist\finagentos-1.0.0rc1-py3-none-any.whl` — SHA-256
  `5239ca1c3bc5d505cae104f31a4e5096903102f14fbefdd5a8ae5571c7cd644a`
- `dist\finagentos-1.0.0rc1.tar.gz`

The wheel contains the prebuilt browser UI under `finagentos/ui/dist/**`. The
digest above belongs to that tested RC1 wheel; any source or UI change produces a
different digest, so re-record it for a rebuilt artefact.

**This is RC1 evidence, preserved unchanged.** A `1.0.0` build has **not** been
run: no `finagentos-1.0.0-*.whl` was produced and no `1.0.0` digest is recorded.
Rebuilding after the version-only promotion changes both the artefact names and
their digests; record the new values when the owner performs the build, and do not
present the RC1 digest as a `1.0.0` checksum.

The offline engineering session that preceded this validation could not build a
wheel because `build`/`wheel` were absent from its environment; it built only
the source distribution. That limitation is closed by the owner build above.

## Clean-environment installation

Verified by the owner: the tested RC1 wheel was installed into a fresh Python
3.11 virtual environment outside the repository.

```powershell
py -3.11 -m venv "$env:TEMP\finagentos-rc-venv"
"$env:TEMP\finagentos-rc-venv\Scripts\python.exe" -m pip install --upgrade pip
"$env:TEMP\finagentos-rc-venv\Scripts\python.exe" -m pip install `
  "C:\path\to\finagentos-1.0.0rc1-py3-none-any.whl[api]"
"$env:TEMP\finagentos-rc-venv\Scripts\python.exe" -m pip check
"$env:TEMP\finagentos-rc-venv\Scripts\finagentos.exe" version
"$env:TEMP\finagentos-rc-venv\Scripts\finagentos.exe" --help
"$env:TEMP\finagentos-rc-venv\Scripts\finagentos.exe" demo `
  --workspace "$env:TEMP\finagentos-rc-demo"
```

Observed by the owner:

- `pip check` reported no broken requirements.
- Import from the installed site-packages succeeded.
- The installed CLI printed its version and help.
- The installed Northwind demo produced 94 cells, recomputed `match`, and wrote
  the HTML, Markdown and CSV reports.

**Installed browser workspace: smoke-tested, not workflow-verified.** From this
clean wheel installation the owner manually checked the served workspace on
loopback with provider egress disabled. Observed successful HTTP 200 responses
for:

- the application HTML and the packaged frontend assets;
- the providers, health and workspace endpoints;
- Northwind P&L and overview;
- data quality;
- budget variance;
- the Markdown management report;
- audit findings and controls;
- aggregate revenue analysis.

Shutdown completed correctly. Interactive UI workflows (navigation, forms,
assistant conversations) were **NOT RUN** and not observed, and no accessibility
or cross-browser audit was performed. Those remain open and must not be claimed
as accepted.

Reproduce the smoke check with:

```powershell
"$env:TEMP\finagentos-rc-venv\Scripts\finagentos.exe" ui `
  --root "$env:TEMP\finagentos-rc-ui" --port 8010
# open http://127.0.0.1:8010 and initialize the Northwind demo
```

For a strictly offline clean install, `pip install --no-index --find-links
<cached-wheel-dir> "dist\finagentos-1.0.0rc1-py3-none-any.whl[api]"`.

For a promoted `1.0.0` build, substitute `finagentos-1.0.0-py3-none-any.whl`; the
commands and checks are otherwise unchanged. Installing and smoke-testing a
`1.0.0` wheel has **not** been run and is not recorded here.

## What the package contains

- The Python library, CLI and console script.
- `finagentos/py.typed`.
- The prebuilt browser UI under `finagentos/ui/dist/**` (declared package
  data). The UI is **included**, not generated at install time. It is a
  git-ignored build artefact: run `npm run build` in `web/` before building a
  wheel or sdist from a clean checkout, otherwise the archive carries no UI.
- The source distribution additionally carries `README.md`, `CHANGELOG.md`,
  `docs/`, `mappings/`, `scripts/` and the `evaluation/dataset/` files (see
  `MANIFEST.in`).

The static public demo is **not** part of the wheel: it is a build artefact
produced by `scripts/build_demo.py` and served from `demo_site/dist`.

## Static demo clean build

The demo has two artefacts, the Vite bundle and the generated fixture. The
single correct sequence is:

```powershell
.\.venv\Scripts\python.exe scripts\build_demo.py
.\.venv\Scripts\python.exe -m http.server 4173 --directory demo_site/dist
```

`scripts/build_demo.py` removes `demo_site/dist` once, runs
`npm run build:demo` in `web/` and then `python -m finagentos public-demo
--out demo_site/dist`. The Vite demo configuration uses `emptyOutDir: false`
so a later bundle rebuild cannot silently delete the generated `data/`
directory. A regression test asserts both properties.

## Frontend development

```powershell
cd web
npm ci
npm run typecheck
npm test
npm run build          # production UI into src/finagentos/ui/dist
npm run build:demo     # static demo bundle into demo_site/dist
```

## Troubleshooting

| Symptom | Cause | Action |
|---|---|---|
| `ModuleNotFoundError: finagentos` | Not installed / wrong interpreter | Use `.\.venv\Scripts\python.exe -m finagentos ...` |
| `finagentos eval` cannot find a dataset | Datasets are repository files | Run from a source checkout |
| Static demo loads with no numbers | Bundle built after fixture generation with an emptying build | Run `scripts/build_demo.py`; the config now keeps `data/` |
| UI shows a provider error | Live provider not configured or egress disabled | Expected; offline demo needs no provider |
| `E_PROVIDER_AUTH` on a hosted call | `FINAGENTOS_API_KEY` absent | Set it in the environment only |
