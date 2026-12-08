# B11/B12 — Local API and browser workspace

Status: B11 (FastAPI backend) and B12 (React workspace) implemented and
exercised locally. No live model provider was contacted, no credential was
read or written, and no external infrastructure was used.

This document is the operational and acceptance reference for the v0.2 web
layer. The financial kernel remains the only producer of financial values and
the independent verifier remains the only source of a `verified` status.

---

## 1. Components

```
src/finagentos/api/
  config.py        typed ApiConfig, loopback defaults, token, limits, mapping root
  errors.py        ApiError hierarchy and the stable error envelope
  security.py      workspace registry, upload names, CSRF/origin check, guards
  schemas.py       Pydantic request models
  services.py      kernel-output serialisers (canonical decimal strings)
  routes_core.py   session, health, providers, workspaces, demo, imports, compute
  routes_financial.py snapshots, P&L, variance, margins, drivers, decomposition,
                      data quality, overview, evidence, recompute
  routes_agent.py  scripted agent runs, audits, claim ledger, review, verification
  routes_reports.py report generation and download
  app.py           application factory, middleware, exception handlers, SPA mount
src/finagentos/ui/dist/   built SPA assets (served by the local API)
web/                      React + TypeScript + Vite + Tailwind source
```

`create_app(config)` is the single factory. Routes call existing services
(`app.compute`, `app.recompute`, `report.*`, `verify.*`, `agent.*`); no route
recomputes a financial value. The only new kernel functions are
`revenue_total` and `revenue_variance`, which expose exact revenue totals and
their exact difference so the API never performs arithmetic.

---

## 2. HTTP contract

Base path `/api/v1`. Every JSON response is an object; errors are:

```json
{"schema_version": "1.0.0",
 "error": {"code": "E_...", "message": "...", "detail": {}}}
```

Money and ratios are canonical decimal **strings** (`"4100"`, `"-22085"`,
`"0.7803534303534303534303534304"`); no binary float or exponent form is
produced.

| Method | Path | Purpose |
|---|---|---|
| GET | `/session` | Same-origin token for state-changing requests |
| GET | `/health` | Liveness, version, workspace count, provider posture |
| GET | `/providers` | Provider status without credentials |
| GET | `/openapi.json` | OpenAPI document (interactive docs are disabled to avoid CDN assets) |
| GET | `/workspaces` | List authorised workspaces |
| POST | `/workspaces` | Create a workspace from a chart document |
| POST | `/workspaces/demo` | Initialise the deterministic Northwind demo |
| GET | `/workspaces/{id}` | Metadata, accounts, periods, datasets, snapshots |
| GET | `/mappings` | Committed import mappings |
| POST | `/workspaces/{id}/imports` | Multipart CSV/XLSX import (`kind`, `mapping_id` or `mapping_json`, optional `batch_id`) |
| GET | `/workspaces/{id}/imports/{batch}/quality` | Stored data-quality findings |
| POST | `/workspaces/{id}/compute` | Compute and persist a snapshot |
| GET | `/workspaces/{id}/snapshots` | Snapshot list |
| GET | `/workspaces/{id}/snapshots/{sid}` | Snapshot identity and periods |
| GET | `.../pnl?period=` | P&L lines, articulation residual |
| GET | `.../variance?period=` | Variance, percentage, favourability, zero-budget |
| GET | `.../margins?period=` | Gross and operating margins, percentage-point difference |
| GET | `.../drivers?period=&account=` | Ranked contributions, signed Other, residual |
| GET | `.../drivers/evidence?...` | Bounded contribution drill-through |
| GET | `.../decomposition?period=&account=` | Rate/volume/reconciled components |
| GET | `.../data-quality?period=` | Measured counts and unavailable-vs-zero |
| GET | `.../overview?period=` | Executive KPI set |
| GET | `.../evidence?cell_key=&page=&page_size=` | Bounded source rows and lineage |
| POST | `.../recompute` | Independent recomputation classification |
| GET | `.../report?period=&format=` | `html`, `markdown`, `variance_csv`, `claim_ledger_csv`, `data_quality_csv` |
| GET | `/workspaces/{id}/agent/questions` | Seven scripted demonstration questions |
| POST | `/workspaces/{id}/agent/runs` | Bounded scripted run in an authorised snapshot |
| GET | `/workspaces/{id}/agent/runs` | Redacted audit history |
| GET | `/workspaces/{id}/agent/runs/{run}` | One audit record |
| POST | `/workspaces/{id}/claims/verify` | Verify typed claim payloads |
| GET | `/workspaces/{id}/claims` | Claim ledger with filters |
| GET | `/workspaces/{id}/claims/{claim}` | One entry with reviewer history |
| POST | `/workspaces/{id}/claims/{claim}/reviews` | Append annotation or rejection |
| GET | `/workspaces/{id}/reports/availability` | Supported formats and snapshots |

### Agent execution model

Runs are **bounded synchronous** calls. There is no streaming, no job queue and
no cancellation: `POST .../cancel` returns `E_CANCEL_UNSUPPORTED` rather than
pretending otherwise. A run returns its response, tool trace, verification
result, budget and audit record. `provider=scripted` is the only executable
provider. `ollama`, `openai_compatible` and `nebius` return
`E_LIVE_PROVIDER_DISABLED` with no network request. The scripted provider
matches the seven documented questions exactly; any other question returns
`E_SCRIPTED_QUESTION_UNSUPPORTED` with the list of suggestions. It never
pretends to understand arbitrary questions.

---

## 3. Security model

Localhost is treated as a meaningful boundary.

- **Binding**: `ApiConfig` refuses any host other than `127.0.0.1`,
  `localhost` or `::1`. The startup script checks the port and refuses to kill
  an unrelated process.
- **Host allowlist**: every request's `Host` header must name an allowed
  loopback host, else `403 E_HOST_NOT_ALLOWED`.
- **Origin and CSRF**: an unexpected `Origin` is refused. State-changing
  methods additionally require `X-FinAgentOS-Token`, obtained from the
  same-origin `/api/v1/session` endpoint. No CORS headers are emitted, so an
  unrelated page cannot read the token; a custom header also forces a
  cross-origin preflight that this server never approves. This is the
  documented fail-closed local-session decision in place of a wildcard CORS
  or cookie-only model.
- **Workspace isolation**: the browser supplies an opaque id matching
  `[a-z0-9][a-z0-9_-]{0,63}`; the registry resolves it under one configured
  root with `resolve_within`, rejects symlinks, requires `workspace.db`, and
  never accepts a path. Snapshot and cell identifiers are scoped to the
  selected workspace.
- **Request limits**: declared JSON bodies are capped (1 MB default); uploads
  are measured while streaming and capped (64 MB default), then checked again
  by the existing ingest policy. `Content-Length` is treated as a hint, not
  proof.
- **Uploads**: only `.csv`/`.xlsx`, sanitised basename, Windows reserved names
  refused, stored under `<workspace>/uploads/` with a content digest prefix.
  Spreadsheet formulas and macros are never executed (existing ingest policy).
- **Provider egress**: disabled by default; the API cannot set an endpoint, and
  no credential crosses the wire. Provider status exposes only
  configured/not-configured and "live compatibility not tested".
- **Response headers**: `nosniff`, `DENY` framing, `no-referrer`,
  same-origin COOP/CORP, `no-store`, and a restrictive CSP. Report downloads
  are attachments with `script-src 'none'`.
- **Errors**: stable envelopes; internal exceptions return no detail; local
  filesystem paths are replaced with `<workspace-root>` in client messages.
- **Audit**: stored run records contain no prompt body, response body,
  credential or source file; the read endpoint additionally redacts
  credential-shaped keys.

Known limits: this is not an operating-system sandbox, not an anti-virus, and
not a substitute for reviewing imported files. JSON body limits rely on the
declared length at the middleware boundary (Streaming/chunked abuse is bounded
by the handler-level model limits). Prompt injection is mitigated by the
read-only registry and typed verification, not claimed to be solved.

---

## 4. Frontend

React 18 + TypeScript + Vite 5 + Tailwind 3, built into
`src/finagentos/ui/dist` and served by the same loopback application. No CDN,
web font, remote image, analytics or telemetry. Hash routing; shared typed API
client; workspace/snapshot/period context; light and dark themes.

Pages: Overview, Financial statements, Budget variance, Cost drivers, Source
evidence, Data & imports, Reports, AI assistant, Verification centre, Audit,
Settings, plus workspace onboarding and chart-based creation.

Presentation rules enforced in the UI:

- All authoritative numbers come from API decimal strings; the browser never
  computes a KPI, variance, margin, ranking or residual.
- `Number(...)` is used only for formatting and chart widths; it never feeds an
  authoritative output or a verification decision.
- Missing values render as explicit `unavailable`/reason text, never `0`.
- Verified facts, human annotations, unsupported/unverifiable claims,
  interpretations and hypotheses are separated by headings and labels as well
  as colour.
- Imported text is rendered as React text nodes (escaped); the HTML report is
  downloaded as an attachment, never injected into the page.

---

## 5. Local startup

### Windows PowerShell (recommended)

```powershell
# one-time, inside C:\FinAgentOS
py -3.11 -m venv .venv
C:\FinAgentOS\.venv\Scripts\python.exe -m pip install -e ".[dev,api]"

# start (loopback only, serves the prebuilt SPA)
C:\FinAgentOS\scripts\start_local.ps1
# or a different port
C:\FinAgentOS\scripts\start_local.ps1 -Port 8001
```

Open <http://127.0.0.1:8000/>. If no workspace exists, choose **Initialize
Northwind demo**. Stop with `Ctrl+C`.

Equivalent direct command:

```powershell
C:\FinAgentOS\.venv\Scripts\python.exe -m finagentos ui --root finagentos-workspaces --port 8000
```

### macOS / Linux / WSL

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install -e ".[dev,api]"
./scripts/start_local.sh          # PORT=8001 ./scripts/start_local.sh
```

### Frontend development (optional)

The API serves the built bundle. Only rebuild or run Vite when changing the UI:

```powershell
cd C:\FinAgentOS\web
npm install
npm run typecheck
npm test
npm run build          # writes src/finagentos/ui/dist
npm run dev            # http://127.0.0.1:5173, proxies /api to :8000
```

---

## 6. Demo walkthrough

1. Start the application and open <http://127.0.0.1:8000/>.
2. **Initialize Northwind demo** (creates `northwind-demo`; no AI account).
3. Overview: revenue, gross profit, operating result, margins, variances,
   largest contributions, data quality and verification counts.
4. Statements: P&L with actual/budget/variance/favourability; open a cell's
   evidence.
5. Budget variance: filter and inspect the zero-budget `n/a` case.
6. Cost drivers: ranking, signed Other, rounding residual, rate/volume
   decomposition or an explicit "driver assumptions unavailable".
7. Data & imports: upload a committed-mapping CSV, review upload vs validation
   vs import, then compute a snapshot.
8. Reports: download HTML/Markdown/CSV and run independent recomputation.
9. AI assistant: run the scripted revenue question; inspect the verified fact,
   tool trace, kernel observations, budget and audit. Try an unmatched
   question to see the transparent refusal.
10. Verification: filter claims, open an unsupported claim, annotate it and
    observe that the original status is preserved and the effective status is
    `human_annotated` (never `verified`).
11. Audit: inspect the stored run record (no prompt/response body, no secret).

---

## 7. Testing

Backend (this session):

```powershell
.venv\Scripts\python.exe -m pytest tests/unit tests/golden tests/report `
  tests/integration/api tests/integration/agent tests/architecture -q
.venv\Scripts\python.exe -m ruff check src tests
.venv\Scripts\python.exe -m ruff format --check src tests
.venv\Scripts\python.exe -m mypy src tests
```

Frontend:

```powershell
cd web
npm run typecheck
npm test
npm run build
```

The API suite uses real temporary SQLite workspaces and the real financial
services; it does not mock kernel results.

---

## 7A. Financial presentation correctness (v0.2 review)

**Root cause of the revenue KPI discrepancy.** `services.overview_payload`
computed the aggregate revenue amount and variance from `revenue_total` /
`revenue_variance` but took `variance_pct` from the first *leaf revenue
account* (`REV-SUB`). The dashboard therefore showed total revenue
(EUR 48,100, variance +4,100) beside the subscription line's ratio
(4,100 / 30,000 = 13.67 %) instead of the aggregate ratio
(4,100 / 44,000 = 9.32 %). Gross profit and operating result carried an
absolute variance with no percentage at all.

**Fix.** `kernel.variance.aggregate_variance` now measures one aggregate
metric through the same `measure_variance` path the variance table uses, so
every card satisfies `variance == actual − budget` and
`variance_pct == variance / |budget|` at the working precision. The API
returns `variance_pct`, `variance_pct_presented`, `zero_budget`,
`missing_reason`, `metric_identity` and `comparison_basis` per KPI.

**Colour semantics.** The card headline colour follows the actual result (a
negative operating result is marked **loss** and rendered in the negative
tone); favourability of the comparison is a separate text+glyph tag sourced
from the kernel sign rule. Colour is never the only status signal.

**Evidence.**

- `tests/unit/test_kernel_aggregate_variance.py` — hand-derived zero-budget,
  missing-side, negative-budget and identity cases.
- `tests/integration/api/test_api_overview_identity.py` — every displayed
  KPI's actual, budget, variance and percentage share one identity; the
  aggregate revenue ratio is proven different from the account ratio;
  margins are ratio units (percentage points at presentation).
- `web/src/format.test.ts` — 9.32 % and 13.67 % render differently.

---

## 8. Acceptance matrix (B11/B12)

Legend: **PASS** executed and evidenced · **PARTIAL** implemented with a stated
limitation · **FAIL** tested and failed · **NOT RUN** not executed · **OUT OF
SCOPE** another milestone.

| # | Requirement | Result | Evidence / limitation |
|---|---|---|---|
| 1.1 | Human-readable verified statements | PASS | `tests/integration/agent/test_response_presentation.py`; assistant shows "Subscription revenue … EUR 4,100.00 (favourable)" |
| 1.1 | Evidence/data-quality narratives | PASS | Kernel observations render source-row and quality summaries |
| 1.1 | No "0 of 0 verified" success claim | PASS | Summary states no machine-checkable claim was proposed |
| 1.2 | Ollama/OpenAI-compatible adapters present, offline contracts | PASS | Adapter modules and existing provider contract tests |
| 1.3 | Controlled application layer, read-only agent | PASS | `app/agent_service.py`, API tests, architecture tests |
| 2 | App factory, config, versioned routes, envelopes, OpenAPI, lifecycle | PASS | `src/finagentos/api/app.py`; OpenAPI served at `/api/v1/openapi.json` |
| 3.1 | Loopback binding, host/origin allowlists | PASS | Config refuses non-loopback; `E_HOST_NOT_ALLOWED`/`E_ORIGIN_NOT_ALLOWED` tests |
| 3.2 | Local authorisation/CSRF, no secrets in URLs/logs | PASS | Token header + Origin check tests; audit redaction test |
| 3.3 | Workspace isolation, no browser paths | PASS | Registry id validation, traversal tests, cross-snapshot test |
| 3.4 | Request/upload limits | PASS | Received-body enforcement (declared, chunked, understated, fragmented, pre-parse, multipart) in `tests/integration/api/test_api_body_limits.py` |
| 3.5 | Provider egress disabled, no keys to browser | PASS | 501 test for live provider; provider status tests; live configuration validated with fake transports |
| 4.1 | Workspace list/create/detail/demo | PASS | API create-workspace test; browser onboarding |
| 4.2 | CSV and XLSX import, mapping, validation, lineage | PASS | Real CSV and XLSX upload tests; inline mapping JSON tested; binary XLSX float warning preserved |
| 4.3 | P&L, variance, margins, ranking, decomposition, exact strings | PASS | API tests; no float serialisation test |
| 4.4 | Evidence bounded with pagination | PASS | Cell and contribution evidence tests; aggregate P&L keys resolve to stored sides |
| 4.5 | Data quality, unavailable vs zero | PASS | Quality counts test; missing reasons in import/compute test |
| 4.6 | Snapshot recompute classification | PASS | `match` result via API and browser |
| 4.7 | Report exports, safe headers | PASS | Five formats downloaded via API; attachment/nosniff tests |
| 5.1 | Bounded agent execution, trace, budget, stop reason | PASS | Scripted agent API and browser run |
| 5.2 | Provider mode transparency | PASS | Simulated label; live providers refused |
| 5.3 | Verification centre API | PASS | Ledger listing/detail and typed verify endpoint |
| 5.4 | Human review append-only, original preserved | PASS | Review test: unsupported → human_annotated; verified original unchanged |
| 5.5 | Audit trail redacted | PASS | Audit listing/detail tests |
| 6 | Backend validation checkpoint | PASS | 40 API tests; 490 focused backend tests |
| 7 | React/TypeScript/Vite/Tailwind foundation, themes | PASS | Typecheck, build, browser desktop/light/mobile |
| 8 | Seven workspace pages + evidence/reports | PASS | Browser walkthrough of all pages |
| 9 | Assistant, verification, audit, settings UX | PASS | Browser assistant run, annotation, audit |
| 10 | Complete synthetic demo | PASS | Demo initialisation and full workflow |
| 11.1 | Browser→API→kernel integration | PARTIAL | Manual browser validation executed; no automated Playwright suite installed |
| 11.3 | Security regression | PASS | Host/origin/token/traversal/oversize/upload/XSS/review-forgery tests |
| 11.4 | Frontend quality | PARTIAL | `tsc` clean, 7 unit tests, production build; no ESLint/axe/Playwright run |
| 11.5 | Backend quality | PASS | Ruff, format check, Mypy (190 files) clean on the focused tree |
| AC-16.1 | Loopback UI only | PASS | Config + host enforcement; served on 127.0.0.1 |
| AC-16.2 | Whole W1 in the UI; report byte-identical to CLI | PASS | Browser workflow executed; API download byte-identical to the deterministic demo/CLI HTML export for the same workspace, period and title |
| AC-16.3 | No external assets, network-blocked operation | PASS | Enforced-egress test (`tests/integration/api/test_offline_operation.py`): socket connect/connect_ex/DNS deny non-loopback, a deliberate external request fails, then demo init, frontend load, KPIs, P&L, scripted agent and report run with zero new egress attempts |
| AC-16.4 | Professional P&L/variance/drivers/ledger/banner | PASS | Browser walkthrough; screenshots in `artifacts/v0.2-review/screenshots/` |
| AC-16.5 | Unverified content visibly distinct | PASS | Verified/unsupported/annotated/hypothesis sections and labels |
| AC-16.6 | Agentic workflow visible | PASS | Tool trace, evidence, budget, verification status |
| AC-16.7 | One implementation, no parallel computation | PASS | CLI run as a separate process against the same workspace; snapshot id/state digest, P&L cells, variance values and percentages, unavailable values, favourability and source lineage all equal (`tests/integration/api/test_cli_api_consistency.py`) |
| AC-17.x | Registry, kernel-valued tools, validation, iteration, evidence, report path, audit | PASS | Existing B10 suites included in the 490-test run |
| AC-18.x | Typed claims, field checks, classification, annotation, report rendering | PASS | Existing verifier/ledger suites; new API verify/review tests |
| AC-19.x | One template, sections, ledger appendix, accessible print | PASS | Existing report suites |

---

## 9. Known limitations

- No live model was contacted. Offline contract tests do not prove live-model
  compatibility; a controlled live test remains an owner decision. The
  preparation and protocol are in `docs/LIVE-PROVIDER-TEST-PROTOCOL.md`.
- Agent runs are synchronous and cannot be cancelled; no streaming or durable
  job system is implemented.
- JSON bodies are now rejected on the actually received bytes (declared,
  chunked, understated, fragmented). Multipart is counted while streaming.
  The application still buffers one accepted JSON body (bounded by
  `max_json_bytes`, 1 MB by default) before parsing.
- No Playwright/E2E automation, ESLint or axe accessibility audit was run
  (no browser automation is installed and installing it needs approval). The
  layout, flows and focus ring were exercised in a real browser at 390, 768,
  1280, 1440 and 1920 px; screenshots are in
  `artifacts/v0.2-review/screenshots/`.
- The public static demo (`demo_site/`) is B13 and was not started.
- Local tests do not make the application production-ready or suitable for
  confidential employer data; owner review and a controlled security review
  remain outstanding.

---

## 10. Dependencies

Backend, installed in the project venv and declared in the `api` extra:
`fastapi 0.165.2`, `uvicorn 0.56.0`, `pydantic 2.14.4`,
`python-multipart 0.0.34`, `httpx 0.29.0` (also `starlette 1.10.0` as a
FastAPI dependency). The offline core still installs without them.

Frontend (`web/package-lock.json` committed): `react 18.3.1`,
`react-dom 18.3.1`, `vite 5.4.11`, `@vitejs/plugin-react 4.3.4`,
`typescript 5.6.3`, `tailwindcss 3.4.17`, `postcss 8.4.49`,
`autoprefixer 10.4.20`, `@types/react 18.3.12`, `@types/react-dom 18.3.1`.

All licences are permissive (MIT/BSD/Apache-2.0/ISC); no GPL runtime
dependency was added.
