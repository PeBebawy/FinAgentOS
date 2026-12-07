# FinAgentOS

**Status: v0.1 release candidate — deterministic financial core, locally
verified.** FinAgentOS imports synthetic or user-supplied financial data,
computes exact P&L, variance, margin, contribution and driver results in a
deterministic kernel, verifies structured claims against those results, and
exports management reports. It does not include the planned live AI agent,
the HTTP API or the React interface yet.

The differentiator is the trust boundary: financial values are produced by
the kernel, never by a language model, and a claim is only `verified` when a
deterministic verifier matches its typed fields and value against an
authenticated snapshot.

See `docs/ARCHITECTURE.md` for the technical design, `docs/PRD.md` for the
product requirements and `docs/RELEASE-READINESS.md` for the v0.1 acceptance
matrix and known limitations.

## What v0.1 does

- Creates a local SQLite workspace with a versioned chart of accounts and a
  calendar-month horizon.
- Imports actual and budget data from CSV and XLSX with explicit, versioned
  column mappings, deterministic row ids, source SHA-256 evidence and a
  data-quality report.
- Computes an exact, articulating P&L: revenue − COGS = gross profit;
  gross profit − opex = operating result.
- Computes budget-vs-actual variance, favourability, margins and
  percentage-point differences; a zero budget yields `n/a`, never `0 %`.
- Ranks material contribution drivers with a signed "other" row and an
  explicit rounding residual; decomposes supported lines into rate and
  volume with an explicit unexplained variance.
- Persists a digest-verified snapshot with cell values, comparison identity,
  dimensions, source-row lineage and the selected datasets.
- Verifies typed financial claims (value, metric, account, period, currency,
  unit, comparison basis, direction and evidence) against a trusted fact
  pack built from the persisted snapshot or the kernel.
- Keeps an append-only claim ledger; a reviewer may annotate or reject a
  claim but can never manufacture `verified`.
- Generates one management report (HTML, Markdown and CSV) that renders
  verified facts from the typed claim and kernel cell, preserves submitted
  prose only as labelled unverified text, and escapes imported content.
- Recomputes a persisted snapshot independently from its recorded inputs and
  reports whether it matches, the inputs changed, the results were modified,
  an artefact was invalid, or the model version is incompatible.
- Ships a deterministic, entirely fictional demo company and ten
  verification scenarios with expected outcomes.

## What v0.1 does not do

- No live AI integration, agent loop, MCP server or provider adapter.
- No HTTP API and no React/browser UI.
- No forecast, cash flow, scenario comparison, mix analysis or Excel
  round-trip.
- No multi-currency workspace and no FX revaluation.
- No cloud dependency, telemetry or hosted service of any kind.

## Requirements

- Python **3.11** (the declared range is `>=3.11,<3.13`).
- No service, database server, API key or network connection is required.

## Install

Linux/macOS:

```bash
python3.11 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"
```

Windows PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

Use the project interpreter explicitly. If `python` on your PATH is a newer
version, `py -3.11` or the venv interpreter avoids it.

To build and install a wheel (the build backend requires `setuptools>=77` and
`wheel`; building in isolation may download them if they are not already
available):

```bash
python -m build
python -m pip install dist/finagentos-0.1.0-py3-none-any.whl
```

The installed `finagentos` console script then runs outside the source
repository; the synthetic demo writes everything into the workspace directory
it is given.

## Five-minute synthetic demo

One command creates a fresh workspace, imports the fictional company, computes
November 2026, verifies the demonstration claims, records one human
annotation, exports all report formats and recomputes the result:

```bash
.venv/bin/python -m finagentos.cli demo --workspace ./finagentos-demo
```

On Windows use `.venv\Scripts\python.exe`. With the package installed, the
console script is equivalent:

```bash
finagentos demo --workspace ./finagentos-demo
```

The command prints the snapshot id, digest, claim counts, recompute status and
the generated report paths. Generated sources, reports and the database stay
inside that workspace directory. The demo is deterministic: a second run in a
fresh directory produces identical snapshot and report numbers.

## Command overview

```
finagentos workspace create --path DIR --chart FILE
finagentos workspace show|validate|list
finagentos actuals --file CSV|XLSX --mapping FILE [--batch-id ID]
finagentos budget  --file CSV|XLSX --mapping FILE [--batch-id ID]
finagentos validate --batch ID
finagentos compute --period YYYY-MM --actual-batch ID --budget-batch ID
finagentos pnl|variance|data-quality --period YYYY-MM --actual-batch ID --budget-batch ID
finagentos drivers ranking|decomposition|rows ...
finagentos verify claims --snapshot ID --input claims.json [--strict] [--record]
finagentos verify recompute --snapshot ID
finagentos review annotate|reject --claim ID --reason TEXT
finagentos export --period YYYY-MM --snapshot ID --actual-batch ID --budget-batch ID \
                   --export-format html|markdown|csv --out DIR
finagentos version
```

Every command accepts `--format json` and emits
`{"schema_version": "1.0.0", "command": ..., "data": ...}`. The `export`
command uses `--export-format` for the artifact format and `--format json`
for the envelope, because one flag cannot carry both meanings.

Exit codes: `0` success, `1` validation/integrity failure, `2` verification
failure under `--strict`, `3` input/usage error, `4` internal error.

See `docs/CLI.md` for the full contract.

## Financial principles

- Money is exact: integer minor units at rest and `decimal.Decimal` in
  computation. Binary floating point is never used for financial values.
- The same inputs produce the same values, digest and report numbers on every
  run; no clock or randomness enters a computed artefact.
- Rounding is half-up to the currency minor unit at presentation only.
  Comparisons use unrounded values; percentage tolerance is 0.1 percentage
  points.
- Variance is `actual - budget`; favourability comes from the account's sign
  rule. Operating result is a profit-type metric.
- A missing value is reported as missing, never as zero.
- The kernel is the only producer of financial numbers. CLI, report and
  verification copy its output.

## Verification boundaries

- A fact pack is trusted only when built by `fact_pack_from_snapshot` (the
  snapshot's database rows and files are re-verified against its digest) or
  `fact_pack_from_kernel` (the digest is recomputed, never supplied).
- A caller-built pack, a legacy shared-row-set pack or a fabricated
  verification result is refused by the production verifier and ledger.
- Every numeric claim is checked field by field against the cited cell, then
  for value, then by a deterministic numeric-token scan of its text.
- The scan enforces currency attribution, percentage-point versus percentage
  level, and uncited extra figures. It does not understand direction,
  period or causal prose; such prose is never rendered as a verified fact.
- A hash proves consistency under a trust model, not the external truth of
  source data. Reports and the ledger are not tamper-proof against a user
  who controls the filesystem. This is an application-level boundary, not a
  cryptographic sandbox against arbitrary code execution.

## Reports and independent recomputation

The HTML and Markdown exporters render the same immutable report model; CSV
exports carry exact machine-readable values. HTML is self-contained (no
script, font, image or network reference), and all dynamic text is escaped.
Markdown table cells escape link, image, code-span and table syntax.

`verify recompute` rebuilds the model from the batches, rows, chart, drivers
and model version recorded in the snapshot manifest, then compares the
canonical cell digest. Classifications: `match`, `incompatible_model_version`,
`missing_source_evidence`, `changed_input_data`, `modified_persisted_results`,
`invalid_snapshot_artifact`, `unsupported_recomputation`.

## Tests

```bash
.venv/bin/python -m pytest tests/unit tests/golden tests/report tests/integration tests/cli
.venv/bin/python -m ruff check .
.venv/bin/python -m ruff format --check .
.venv/bin/python -m mypy
```

The 100,000-row ingest performance test and the full cross-platform CI matrix
are executed by the owner before release; see `docs/RELEASE-READINESS.md`.

## Repository layout

```text
FinAgentOS/
├─ pyproject.toml          # packaging, console script, tool configuration
├─ AGENTS.md               # binding development rules
├─ docs/                   # PRD, architecture, financial model, CLI, readiness
├─ mappings/               # committed import mappings
├─ src/finagentos/
│  ├─ domain/              # exact money, periods, accounts, signs, digests
│  ├─ kernel/              # P&L, variance, margins, drivers, decomposition
│  ├─ ingest/              # CSV/XLSX readers, mappings, validation, quality
│  ├─ data/                # SQLite schema, repositories, snapshots, ledger
│  ├─ verify/              # typed claims, fact packs, verifier, ledger, review
│  ├─ report/              # report model, HTML, Markdown, CSV, data quality
│  ├─ app/                 # workspace/chart, compute, recompute services
│  ├─ demo/                # deterministic synthetic company and workflow
│  └─ cli/                 # argparse command tree, envelopes, exit codes
└─ tests/                  # unit, golden, property, integration, report, CLI
```

## Known limitations

- The API and UI milestones are not implemented; the CLI is the only surface.
- Snapshot files and SQLite rows are coordinated inside one database
  transaction and a partially written directory is removed, but a host crash
  exactly between the commit and a filesystem flush is not a proven atomic
  guarantee.
- The stored cell carries the exact unavailability reason (`zero_budget`,
  `missing_actual`, `missing_budget`, `undefined_margin`, ...) from schema v3
  onward. A snapshot recorded before v3 never stored a reason, so its
  unavailable cells read back with the documented neutral `missing_value`
  rather than an invented cause; the stored value stays unavailable and is
  never turned into zero. Recomputing such a legacy snapshot still reports
  `match` by comparing the pre-v3 digest view, and the snapshot id derived
  from the input digest is unchanged.
- `WorkspaceReader.open_read_only` binds to SQLite `mode=ro` with
  `PRAGMA query_only = ON`; the engine refuses INSERT/UPDATE/DELETE and DDL.
  This is a capability boundary for a future agent query surface, not a
  complete security sandbox for the Python process or the filesystem.
- Cross-platform CI, the 100,000-row benchmark and professional accessibility
  review have not been run. Packaging and a clean-venv install were verified
  locally on Windows with Python 3.11 only.

## Contribution rules

`AGENTS.md` holds the binding rules: deterministic calculations, `Decimal`
money, AI output never authoritative, no credentials, no confidential data,
no external infrastructure, and no automatic commit, push or publish.

## Licence

Proprietary — internal project. All rights reserved. Branding and licence
are owner decisions; v0.1 is not published.
