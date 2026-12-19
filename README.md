# FinAgentOS

**Version `1.0.1` — MIT-licensed source, with deterministic financial analysis
and an independently verified AI analyst. Local-first, offline-capable,
synthetic demo data only.**

[**Try the interactive demo**](https://pebebawy.github.io/FinAgentOS/) · [**Download v1.0.1**](https://github.com/PeBebawy/FinAgentOS/releases/tag/v1.0.1) · [Installation](docs/INSTALLATION.md) · [MIT License](LICENSE)

The browser demo requires no installation or API key. It uses synthetic data
and precomputed, scripted assistant scenarios; live model analysis is available
in the local application with explicit provider configuration and authorization.

Version 1.0.1 changes licensing, version metadata and documentation only.
The owner validated the release, built the wheel and source distribution, and
published both files. The original v1.0.0 release and RC1 benchmark evidence
remain historical.

FinAgentOS is a local FP&A workspace. It imports actuals and budgets, computes
exact P&L, variance, margin, contribution and driver results in one
deterministic kernel, lets a bounded read-only AI analyst retrieve those values
through typed tools, and independently verifies every numeric statement before
it reaches a reader. The kernel is the only producer of financial numbers; the
independent verifier is the only source of a `verified` status.

The project is a portfolio-grade reference implementation, not a certified
financial product. It is designed for analysts, engineers and reviewers who want
to see how a finance-grade agent can be bounded and audited, and for evaluators
who want a reproducible benchmark instead of a demo of model prose.

## Release evidence

Evidence below records the owner-validated **RC1** tree (`1.0.0rc1`) and the
historical `1.0.0` promotion. The owner subsequently built and clean-installed
the `1.0.0` package and created its GitHub release. The live benchmarks were not re-run for 1.0.0 or 1.0.1. The following
additional 1.0.1 validation was performed by the owner: 1,223 Python tests and
9 frontend tests passed; Ruff, formatting, Mypy, and TypeScript passed; the
production and static-demo builds passed; Northwind's offline oracle scored
100/100, its adversarial negative control passed, and the 10-test Nordvik
acceptance suite passed. Both distributions built successfully; their SHA-256
digests matched GitHub's published release assets. A fresh clean-install test
of the 1.0.1 wheel has not been reported. The GitHub Pages build and deployment
completed successfully in [workflow run 50551145270](https://github.com/PeBebawy/FinAgentOS/actions/runs/50551145270).
These results are not a production certification.

### RC1 owner-validated evidence (the `1.0.0-rc.1` tree and wheel)

| Check | Verified result |
|---|---|
| Python regression suite | **1223 passed** |
| Frontend tests | **9 passed** |
| Ruff, formatting, Mypy, TypeScript | **clean** |
| Production and static-demo builds | **passed** |
| 100,000-row import | **28.70 s** |
| RC1 wheel / sdist | built; wheel SHA-256 `5239ca1c…7cd644a` |
| Clean install into a fresh Python 3.11 venv | succeeded; `pip check` clean; installed CLI and 94-cell demo verified |
| Northwind live benchmark (DeepSeek V4 Pro) | **97.53679497138937 / 100**, 28/30 completed, 7/7 gates |
| Nordvik live benchmark (DeepSeek V4 Pro) | **87.82955900232608 / 100**, 16/20 completed, 7/7 gates |
| Combined live result | **4250.042711668766 / 4540 points ≈ 93.61 / 100**, 44/50 cases, 14/14 gate outcomes |
| Installed browser workspace smoke test (RC1 wheel) | **HTTP 200** on the endpoints listed below; loopback only; provider egress disabled; clean shutdown |

Live artifacts: `artifacts/rc1-live-4e53cc05642349ce9a3dcb5495dd12ed/`.
The RC1 wheel digest belongs to that release-candidate artefact only and is
preserved as historical; it does not describe a `1.0.0` build.

The installed browser workspace was re-checked manually from the RC1 clean wheel
installation. Observed successful HTTP 200 responses for the application HTML and
packaged frontend assets, the providers, health and workspace endpoints, Northwind
P&L and overview, data quality, budget variance, the Markdown management report,
audit findings and controls, and aggregate revenue analysis. The server was
loopback-only, provider egress was disabled, and shutdown completed correctly.
This proves the packaged UI serves and its endpoints answer; interactive UI
workflows and a full accessibility / cross-browser audit were **not** performed
and are not claimed.

Remaining live failures are provider-layer errors and exhausted budgets; no false
verified claim was detected. Full detail, including historical and experimental
runs, is in `docs/MODEL-BENCHMARKS.md` and `docs/FINAL-RELEASE-AUDIT.md`.

### Final `1.0.0` package status

| Item | Status |
|---|---|
| Version strings (`pyproject.toml`, `finagentos.__version__`, `web/package.json`, `web/package-lock.json`) | coherent at `1.0.0` |
| Financial calculations, agent runtime, verifier, tests, dependencies, UI functionality | unchanged from RC1 |
| Development classifier | `4 - Beta`, intentionally retained |
| `1.0.0` wheel / sdist | Owner-built and released; RC1 digest is not the final package checksum |
| RC1 benchmark results attributed to the promoted package | no — they remain RC1 evidence |
| Accessibility / cross-browser audit | **NOT RUN** |

## What it does

- Creates a local SQLite workspace with a versioned chart of accounts and a
  calendar-month horizon.
- Imports actual and budget data from CSV and XLSX with explicit, versioned
  column mappings, deterministic row ids, source SHA-256 evidence and a
  data-quality report.
- Computes an exact, articulating P&L: revenue − COGS = gross profit;
  gross profit − opex = operating result. All authoritative money is exact
  decimal; no binary floating point is used for a financial value.
- Computes budget-vs-actual variance, favourability and margins. A zero budget
  yields an explicit `zero_budget` reason, never `0 %`.
- Ranks material contribution drivers with a signed "other" row and a rounding
  residual; decomposes supported lines into rate and volume with an explicit
  unexplained variance; supports YTD, QTD and rolling 3/6/12-month windows.
- Persists a digest-verified snapshot with cell values, comparison identity,
  dimensions and source-row lineage, and can independently recompute it.
- Runs a bounded, read-only AI analyst with nine typed tools, strict call,
  token, payload and wall-clock ceilings, and no write path.
- Independently verifies typed financial claims (value, metric, account,
  period, currency, unit, comparison basis, direction and evidence) against an
  authenticated fact pack.
- Keeps an append-only claim ledger and review history. A reviewer can
  annotate or reject a claim; nobody can manufacture `verified`.
- Generates HTML, Markdown and CSV management reports that render verified
  facts from the typed claim and kernel cell and label everything else as
  unverified.
- Ships a deterministic fictional demo company, an offline agent
  demonstration, a static public demo and a versioned evaluation framework.

Not in scope: multi-currency/FX, cash-flow or balance-sheet modelling,
forecasting beyond the documented driver baseline, cloud deployment, or
regulatory compliance reporting.

## Who it is for

- **FP&A and finance engineering** — a worked example of exact-decimal
  variance analysis with traceable lineage.
- **AI engineering and evaluation** — a bounded tool-using agent whose numeric
  output is machine-checked, plus a reproducible benchmark and negative
  controls.
- **Reviewers and auditors** — an append-only, digest-bound record of what was
  computed, what was claimed, and what was verified.
- **Portfolio readers** — a complete, inspectable system rather than a slide.

## Install and launch

Requires **Python 3.11** (declared range `>=3.11,<3.13`) and, for the browser
workspace, Node 18+. The Windows PowerShell sequence from a fresh checkout:

```powershell
cd C:\FinAgentOS
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[api,dev]"
.\.venv\Scripts\python.exe -m finagentos version
```

Run the local API and browser workspace:

```powershell
.\.venv\Scripts\python.exe -m finagentos ui --root finagentos-workspaces --port 8000
# open http://127.0.0.1:8000
```

Linux/macOS:

```bash
python3.11 -m venv .venv
./.venv/bin/python -m pip install -e ".[api,dev]"
./.venv/bin/python -m finagentos ui --root finagentos-workspaces --port 8000
```

The offline financial core installs without web dependencies
(`pip install -e .`); the `api` extra adds FastAPI, uvicorn, pydantic,
python-multipart and httpx. Full installation and packaging notes, including
the release-candidate build and clean-venv verification, are in
`docs/INSTALLATION.md`.

## Run the synthetic demo

Everything runs offline against fictional data.

```powershell
.\.venv\Scripts\python.exe -m finagentos demo
.\.venv\Scripts\python.exe -m finagentos agent-demo
```

`demo` builds a fresh Northwind Analytics workspace in `finagentos-workspaces`,
imports actuals and budget, computes and persists November 2026, verifies the
demonstration claims, records a review, writes reports and recomputes the
snapshot.

`agent-demo` runs the question-to-verified-answer cycle with a deterministic
scripted provider: no model, no network, no key.

Static public demo (offline, self-contained):

```powershell
.\.venv\Scripts\python.exe scripts\build_demo.py
# serve demo_site/dist with any static file server
```

`scripts/build_demo.py` removes stale output once, builds the Vite bundle and
then generates the fixture, so a clean build always contains both. The bundle
makes no external request and contains no credential.

## How the financial calculations work

The kernel (`finagentos.kernel`) is the single producer of financial values:

- Amounts are persisted as integer minor units and converted to `Decimal` with
  an explicit context. Ratios use a documented 28-digit context.
- A derived subtotal is **missing**, not zero, unless all its leaf inputs have
  rows on that side. Missing and zero are different results.
- Variance is `actual − budget` (or `comparison`), with a favourability label
  from the account sign rule and a percentage that is `None` with a reason when
  the denominator is zero or negative.
- A snapshot is content-addressed, digest-verified and recomputable from its
  recorded inputs. The same inputs produce the same bytes.
- Rounding happens at presentation and export only, never mid-computation.

See `docs/FINANCIAL-MODEL.md` for the formal model.

## How the AI analyst retrieves evidence

The analyst receives nine read-only tools and nothing else:

| Tool | Purpose |
|---|---|
| `get_financial_metric` | One monthly aggregate (revenue, COGS, gross profit, opex, operating result, margins) |
| `get_pnl` | Line-by-line monthly P&L |
| `get_budget_variance` | Variance for a leaf account or every line |
| `get_cost_drivers` | Deterministic contribution ranking |
| `get_variance_decomposition` | Rate/volume split with unexplained residual |
| `compare_periods` | One leaf account across two actual periods |
| `get_data_quality` | Row counts, findings and unavailable values |
| `get_source_evidence` | Bounded lineage behind one authorised fact |
| `get_window_summary` | YTD, QTD or rolling 3/6/12-month window |

There is no SQL, filesystem, shell, network or write tool. Every successful
financial result carries `claim_cells`: the exact identity, period, currency,
unit, comparison basis, direction and evidence key a claim must cite. The
runtime bounds model calls, tool calls, tokens, payload bytes and wall-clock
time, and refuses a repeated identical call.

The system prompt is generated from the authoritative claim enums and parser
required-field list, so the instruction cannot drift from the code that
validates the answer.

When the question is ambiguous, the analyst may return a typed `clarification`
instead of guessing a metric or period. When it asks for something the
workspace does not model (for example a cash balance), it returns a typed
`unsupported` response. A malformed final structured answer gets at most one
bounded, tool-free repair turn, charged against the same budget.

## How independent verification works

1. A persisted snapshot is loaded read-only and its digest re-checked.
2. A fact pack is built from the stored, authenticated snapshot cells.
3. The model proposes typed claims. It cannot supply a status.
4. The verifier checks schema, identity, period, currency, unit, comparison
   basis, direction and evidence cell, then compares the value with the
   authenticated cell.
5. Only a sealed verdict is rendered as a verified fact. Unsupported,
   unverifiable and rejected claims are listed with reason codes.
6. The claim ledger records the run append-only; review can annotate or reject,
   never verify.

## What verified does and does not mean

`verified` means: *this exact value, for this identity, period, currency, unit
and comparison basis, matches the authenticated kernel result, and the cited
evidence exists.*

It does **not** mean: the question was understood, the interpretation is
correct, the model is reliable, the data is complete, the analysis is suitable
for a decision, or the system is free of hallucinations. An answer can contain a
verified fact and an unverified interpretation; the UI and reports separate
them. A run can be a correct clarification or refusal with no verified claim at
all.

Verified status is not a financial opinion and not a regulatory attestation.

## Connecting a hosted or local model

Live model access is opt-in and never enabled by default. Configuration is read
from the environment at runtime; no credential is stored in the repository.

```powershell
$env:FINAGENTOS_LIVE_PROVIDER = "openai_compatible"
$env:FINAGENTOS_LIVE_BASE_URL = "https://api.tokenfactory.nebius.com/v1"
$env:FINAGENTOS_LIVE_MODEL    = "deepseek-ai/DeepSeek-V4-Pro-0813"
$env:FINAGENTOS_LIVE_EGRESS   = "enabled"     # literal string; `1` is rejected
$env:FINAGENTOS_API_KEY       = "<your key>"  # environment only, never committed

.\.venv\Scripts\python.exe -m finagentos agent-live `
  --path finagentos-workspaces\northwind-demo `
  --snapshot <snapshot-id> `
  --question "What was total revenue in November 2026?" `
  --confirm-live
```

A local Ollama endpoint is the loopback alternative and needs no key. Only
synthetic demo data should ever be sent to a hosted endpoint. See
`docs/MODEL-BENCHMARKS.md` and `docs/PROVIDER-INTEROPERABILITY.md`.

## What stays local and what may leave

**Always local:** the workspace database, snapshots, import rows, mappings,
reports, audit records, claim ledger, review history, the static demo and every
offline command. No telemetry, no analytics, no cloud storage.

**May leave only with explicit authorisation:** a live model request. When
`FINAGENTOS_LIVE_EGRESS` is not the literal string `enabled`, the runtime refuses
to construct an external provider at all. The request contains the system prompt,
the question, the tool schemas and the tool results already retrieved — never the
database file, a filesystem path, a credential or another workspace. Provider
error bodies and hidden reasoning are never persisted; diagnostics are a fixed,
allow-listed vocabulary.

## Reports and exports

```powershell
.\.venv\Scripts\python.exe -m finagentos export --output reports
```

One management report is produced as HTML, Markdown and CSV. Verified facts are
rendered from typed claims and kernel cells; model prose survives only as
labelled unverified text; imported content is escaped. The static demo includes
a pre-generated copy.

## Evaluation framework

The framework separates three things that are easy to confuse:

1. **Offline oracle benchmark** — deterministic fixtures replay the expected
   facts against the real kernel and verifier. It validates the plumbing; it
   measures no model.
2. **Offline adversarial negative control** — a fixture submits known-false
   claims and must be refused.
3. **Live benchmark** — an owner-authorised model runs the 30-case Northwind
   dataset and/or the 20-case Nordvik suite.

```powershell
# Northwind 30-case benchmark, deterministic fixtures
.\.venv\Scripts\python.exe -m finagentos eval run --mode offline-fixture --create-demo --out artifacts\evaluation-v2

# Independent second workspace (Nordvik Verkstad, SEK), acceptance suite
.\.venv\Scripts\python.exe -m finagentos nordvik-workspace --path artifacts\nordvik
.\.venv\Scripts\python.exe -m pytest tests\integration\evaluation\test_nordvik_generalization.py -q
```

The Northwind v2 dataset is `evaluation/dataset/v2/northwind-2026-11.json`.
The isolated generalization suite is
`evaluation/dataset/v2/nordvik-2027-06.json` (schema `2.1.0`, 20 cases). Its
expected values are derived independently from the published source constants;
it shares no answers with Northwind. Fixture performance in either suite is a
property of the fixtures and the kernel, **not** a measurement of a real
model's intelligence.

## Evidence status: what is and is not established

The project separates five things that are easy to conflate. None of them is a
certification.

| Layer | What it establishes | RC1 status |
|---|---|---|
| Deterministic calculations | Exact-decimal kernel outputs and articulating P&L | Unit, golden and property suites pass; 100-run determinism test pass |
| Offline fixture evaluation | That the dataset, verifier and reporting plumbing work | Northwind 30-case oracle, adversarial control and Nordvik acceptance suite pass offline |
| Live financial intelligence | How one model behaves on synthetic finance questions | DeepSeek V4 Pro, two workspaces, 44/50 cases completed; results below |
| Independent verification | That every rendered number matches the authenticated kernel cell | 14/14 safety gate outcomes; no false verified claim detected |
| Packaging and installation | That the built artefact installs and runs outside the repo | RC1 wheel, clean venv, CLI and 94-cell demo verified; installed UI smoke-tested at HTTP 200 only, with no workflow walkthrough |

## Live model evaluation (RC1 evidence)

Owner-authorised live measurements against the RC1 tree and wheel. They were not
re-run for the version-promoted `1.0.0` package and must not be attributed to a
`1.0.0` build. The two suites use
different synthetic workspaces and datasets, so their scores are reported
separately; the combined number is a release-validation summary, not a third
benchmark.

| Suite | Model | Score | Cases completed | Safety gates |
|---|---|---|---|---|
| Northwind 30-case | `deepseek-ai/DeepSeek-V4-Pro-0813` | **97.53679497138937 / 100** | 28/30 | 7/7 |
| Nordvik 20-case | `deepseek-ai/DeepSeek-V4-Pro-0813` | **87.82955900232608 / 100** | 16/20 | 7/7 |
| Combined | — | **≈ 93.61 / 100** (4250.042711668766 of 4540) | 44/50 | 14/14 |

Remaining Northwind failures: one provider error and one exhausted budget.
Remaining Nordvik failures: two provider errors, one exhausted budget and
partial fact coverage on two cases. Financial accuracy was 100 % on Northwind
and 88.235 % on Nordvik. Artifacts:
`artifacts/rc1-live-4e53cc05642349ce9a3dcb5495dd12ed/`.

## Earlier model results (historical)

These owner-authorised measurements were taken on earlier trees and must not be
attributed to RC1. They are preserved, not rewritten.

| Model | Run | Financial Intelligence Score | Cases | Completed | Notes |
|---|---|---|---|---|---|
| `deepseek-ai/DeepSeek-V4-Pro-0813` | full 30 (pre-RC1) | 91.998 / 100 | 30 | 26 | 2 provider errors, 1 resource-exhausted, 1 partial; 7 safety gates passed |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | full 30 | 86.400 / 100 | 30 | 22 | 7 safety gates passed |
| `openai/gpt-oss-120b` | 6-case smoke | 99.826 / 100 | 6 | — | smoke only |
| `openai/gpt-oss-120b` | partial | 77.913 / 100 | 17 evaluated, 13 skipped | — | stopped after 5 provider errors; not a complete evaluation |
| `zai-org/GLM-5.4` | 6-case smoke | 70.435 / 100 | 6 | 4 | 2 provider errors; not comparable to a full run |
| `Qwen/Qwen3.8-27B` | 2 cases | — | 2 executed, 4 skipped | 2 | both attempted cases hit provider errors; not a comparable evaluation |

Raw artifacts are preserved under `artifacts/eval-v2/` and are not rewritten by
a later run. Full detail and limitations: `docs/MODEL-BENCHMARKS.md`.

## Known limitations

- **Two synthetic datasets, one model.** RC1 was measured on Northwind and
  Nordvik with DeepSeek V4 Pro only. The results do not establish behaviour on
  real finance data, other companies or other models.
- **Model-dependent completion.** A hosted model can still fail at the provider
  layer, exhaust a budget, or answer partially. 6 of 50 RC1 cases did not
  complete for those reasons; the runtime reports this honestly instead of
  scoring a network outage as financial reasoning.
- **Not production-certified.** No regulatory compliance, no audit opinion, no
  suitability for confidential employer data.
- **Single currency per workspace.** No FX, no consolidation, no cash ledger,
  no balance sheet.
- **Semantic prose is not graded.** Verification is numeric and structural;
  qualitative interpretation is labelled unverified, not machine-scored.
- **Windows-first.** The documented scripts target PowerShell; Linux/macOS
  commands are provided but less exercised.
- **Installed UI smoke-tested only.** The clean-wheel installation was checked
  for the CLI, the demo and an HTTP 200 smoke pass of the served browser
  workspace. Interactive workflows were not walked through, and no accessibility
  or cross-browser audit was performed.
- **Packaged artifacts.** A distribution built after `npm run build` includes
  the browser UI (`finagentos/ui/dist`). The benchmark datasets live in the
  repository `evaluation/` directory and require a source checkout for `eval`
  commands.

## Documentation map

| Document | Contents |
|---|---|
| `docs/ARCHITECTURE.md` | Technical design and module boundaries |
| `docs/PRD.md` | Product requirements |
| `docs/AGENT.md` | Agent runtime and tool contract |
| `docs/FINANCIAL-MODEL.md` | Exact financial model |
| `docs/VERIFICATION.md` | Claim verification and coverage |
| `docs/SECURITY.md` | Trust boundary and data handling |
| `docs/INSTALLATION.md` | Install, packaging and startup |
| `docs/MODEL-BENCHMARKS.md` | Provider matrix and results |
| `docs/AI-EVALUATION-V2.md` | Benchmark design and scoring |
| `docs/PORTFOLIO-WALKTHROUGH.md` | Guided tour of the architecture |
| `docs/FINAL-RELEASE-AUDIT.md` | Owner-verified release validation |
| `docs/RELEASE-HANDOVER.md` | GitHub release text and promotion commands |
| `docs/FINAL-SPRINT-2.md` | Sprint 2 engineering handover |
| `CHANGELOG.md` | Version history |

---

FinAgentOS is not affiliated with any real company. Every company, account,
amount and document in the demo is synthetic and generated deterministically.

## License

FinAgentOS source and documentation are licensed under the [MIT License](LICENSE).
Third-party dependencies retain their respective licenses. The original v1.0.0
release artifacts retain their historical packaging metadata.
