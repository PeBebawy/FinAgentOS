# FinAgentOS

**Status: under development.** This repository is at milestone **B0 (project
foundation)**. Nothing here is a released product: there is no financial
calculation, no data import, no reporting and no AI capability yet.

## What FinAgentOS is going to be

A modular monolith for FP&A work: one Python package over one SQLite file per
workspace, with a CLI, an HTTP API and a browser UI served from the same
process. The design is a deterministic financial kernel with a sandboxed,
read-only AI agent sitting outside the trust boundary, and typed claims that
must be verified before anything reaches a user.

See `docs/ARCHITECTURE.md` for the full technical design and `docs/PRD.md` for
the product requirements.

## Current state (B0)

Implemented in this milestone:

- Repository skeleton with a `src/` layout and the `finagentos` package.
- `pyproject.toml` pinning `requires-python = ">=3.11,<3.13"`.
- A project-local virtual environment on **Python 3.11**
  (`C:\FinAgentOS\.venv`), created from the explicit 3.11 interpreter.
- Editable install of the package with its `dev` extra.
- Test, lint and type-check configuration: pytest, ruff, mypy.
- A package-import smoke test and an architecture test enforcing the module
  dependency rules R1–R5 from `docs/ARCHITECTURE.md` §4.
- A GitHub Actions CI workflow (lint, type check, tests) that is prepared but
  **has not been executed** — no remote repository exists and nothing has been
  pushed.

Not yet implemented: the `domain` package and every later milestone (B1 and
onwards).

## Requirements

- Python 3.11 (3.12 is supported by the declared range).
- Git.
- No other runtime dependency is required for B0.

## Setup

From PowerShell:

```powershell
py -3.11 -m venv C:\FinAgentOS\.venv
C:\FinAgentOS\.venv\Scripts\python.exe -m pip install --upgrade pip
C:\FinAgentOS\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

The `python`/`python3` commands on `PATH` resolve to Python 3.14 on this
machine and are **not** the project interpreter. Always use the venv
interpreter or `py -3.11`.

## Development commands

Run from the project root with the venv interpreter:

```bash
# tests
.venv/Scripts/python.exe -m pytest

# lint
.venv/Scripts/python.exe -m ruff check .
.venv/Scripts/python.exe -m ruff format --check .

# type check
.venv/Scripts/python.exe -m mypy
```

## Repository layout

```text
FinAgentOS/
├─ pyproject.toml        # packaging, deps, tool configuration
├─ AGENTS.md             # binding development rules
├─ README.md
├─ .gitignore
├─ docs/                 # PRD, ARCHITECTURE, research/
├─ src/finagentos/       # the package (src layout, PEP 561 typed)
├─ tests/
│  ├─ unit/              # unit tests
│  └─ architecture/      # dependency-direction rules R1–R5
└─ .github/workflows/    # CI
```

## Contribution rules

`AGENTS.md` holds the binding rules: deterministic calculations, `Decimal`
rather than binary floating point for money, AI output never treated as
authoritative, no credentials, no confidential data, no external
infrastructure, and no automatic commit, push or publish.

## Licence

Proprietary — internal project. All rights reserved.
