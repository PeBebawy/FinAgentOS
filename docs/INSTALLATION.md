# Installation and startup

Status of this document: **Sprint 2 release candidate, `1.0.0-rc.1`.** Where a
step could not be executed in the offline engineering session it is marked
**NOT RUN** with the exact owner command.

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

The build backend is `setuptools.build_meta` with `setuptools>=77` and `wheel`.
The engineering environment did **not** contain `build` or `wheel`, and network
installation is prohibited, so only the source distribution was built here:

```powershell
# Executed in this session:
.\.venv\Scripts\python.exe -c "from setuptools.build_meta import build_sdist; print(build_sdist('dist-pkg'))"
# -> dist-pkg/finagentos-1.0.0rc1.tar.gz
```

**Wheel build: NOT RUN.** Owner command (requires network or a populated
wheel cache):

```powershell
.\.venv\Scripts\python.exe -m pip install build wheel
.\.venv\Scripts\python.exe -m build
```

This produces `dist/finagentos-1.0.0rc1-py3-none-any.whl` and the sdist.

## Clean-environment installation

**NOT RUN** (no wheel was built, and a fresh venv cannot install dependencies
offline).

Owner command:

```powershell
py -3.11 -m venv .venv-rc
.\.venv-rc\Scripts\python.exe -m pip install --upgrade pip
.\.venv-rc\Scripts\python.exe -m pip install "dist\finagentos-1.0.0rc1-py3-none-any.whl[api]"
.\.venv-rc\Scripts\finagentos.exe version
.\.venv-rc\Scripts\finagentos.exe demo --workspace C:\temp\rc-demo
```

For a strictly offline clean install, `pip install --no-index --find-links
<cached-wheel-dir> "dist\finagentos-1.0.0rc1-py3-none-any.whl[api]"`.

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
