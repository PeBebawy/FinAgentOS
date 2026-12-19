# FAOS-004 — Technical Architecture: FinAgentOS (working name)

Status: Draft for owner review · Date: 6 December 2026
Document ID: FAOS-004 | Upstream: FAOS-003B (`docs/PRD.md`) | Research: FAOS-002

Design only. No test, benchmark or measurement described has been executed — every
acceptance criterion referenced is *not yet run*.

---

## 1. Executive architecture summary

FinAgentOS is a **modular monolith**: one Python package over one SQLite file per
workspace. The same process serves the CLI, the HTTP API and the browser UI. No broker,
no worker fleet, no hosted component, no mandatory service.

Three rules carry the product promise:

1. **One producer of numbers.** The kernel (`finagentos.kernel`) is the only component
   that computes a financial value; CLI, API, UI and agent read its output and never
   recompute it (P1, FR-31, AC-16.7).
2. **The agent sits outside the trust boundary.** It has no import path to the write API,
   no shell, no subprocess, no network of its own. Its only callable surface is a
   versioned registry of read-only tools returning kernel values (FR-30, AC-7.8).
3. **Nothing reaches a user unverified.** Every numeric statement is a typed claim
   checked field by field against the kernel; the five statuses (`verified`,
   `unsupported`, `unverifiable`, `human-annotated`, `rejected`) are closed under
   reviewer action (FR-33, FR-35, AC-6.11).

Delivery is layered: **core** (domain, kernel, ingest, storage, CLI — v0.1), **workspace**
(HTTP API, UI, agent runtime, verification, report template — v0.2) and **extensions**
(forecasting, cash flow, scenarios, audit intelligence, read-only MCP — v0.3/v0.4), which
attach as new modules behind declared protocols (`SnapshotReader`, `ToolProvider`,
`ReportTemplate`, `ScenarioSource`) — never by editing the kernel's contract.

Two deployment modes are kept apart by construction: **local installation** (`pip install`
→ CLI + UI, optional AI) and **public static demo** (precomputed artefacts, no backend,
no inference, no credentials — FR-36).

---

## 2. Architecture and data flow

```mermaid
flowchart TB
  CLI["CLI (Typer)"] --> SVC["App services"]
  UI["Browser UI (React SPA)"] --> API["HTTP API /api/v1"]
  API --> SVC
  SVC --> ING["Ingest: CSV/XLSX, mapping, validation"]
  ING --> DB[("SQLite workspace + change log")]
  SVC --> KRN["Kernel: P&L, variance, drivers"]
  KRN --> DOM["Domain: money, periods, signs, digest"]
  KRN --> DB
  SVC --> VER["Typed-claim verifier + ledger"]
  VER --> DB
  SVC --> RPT["Report template + exporters"]
  AGT["Agent runtime (sandboxed, budgeted)"] --> REG["Tool registry v1 (read-only)"]
  REG -.read-only.-> KRN
  AGT --> PRV["Provider adapter (OpenAI-compatible)"]
  PRV -.typed claims.-> VER
  AGT -.draft.-> RPT
```

```mermaid
flowchart LR
  F["CSV/XLSX (read-only)"] --> DQ["Import + validation + data quality"]
  DQ -->|0 blocking| K["Kernel compute"]
  K --> SNAP[("Versioned snapshot + digest")]
  SNAP --> T["Tool results"] --> FP["Fact pack"] --> AG["Agent draft (optional)"]
  AG --> TC["Typed claims"] --> VE["Field-by-field verifier"]
  VE --> LED[("Claim ledger")] --> RP["Report: facts | interpretations | hypotheses | recommendations"]
  RP --> EX["HTML + Markdown + CSV ledger"]
  SNAP --> RC["Recompute and diff"] -.digest.-> EX
```

---

## 3. Technology decisions and rationale

| Choice | Rationale |
|---|---|
| Python 3.11 | NFR-1; matches installed 3.11.9; `requires-python = ">=3.11,<3.13"`; 3.14 off-matrix. |
| FastAPI | Emits OpenAPI, so the TS client is generated and UI/backend drift is a compile error. |
| Pydantic v2 | One model set for request, tool-schema and claim validation. **Constraint:** `Decimal` serialises as canonical decimal *strings*, never JSON floats. |
| SQLite | Single-file workspace, no server; WAL + `foreign_keys=ON`; hand-rolled `schema_migrations`. |
| `Decimal` | Exact money, precision 28; rounding only at presentation/export boundaries. |
| openpyxl | Only mature pure-Python XLSX reader; `read_only=True` bounds memory (NFR-8). |
| React + TS + Vite | Multi-screen workflow app with drill-through tables and a live agent view; deterministic offline build. |
| Tailwind | Build-time only; compiles to one local CSS file, so NFR-16 (no external assets) holds. |
| Pytest + Hypothesis | Property tests required for decomposition/residual invariants. |
| Playwright | UI acceptance needs a real browser and real file upload. |
| GitHub Actions + Pages | Free at required scale; Pages is the only recurring CI cost (NFR-4). |
| OpenAI-compatible adapters | One client, one request shape; Ollama and Nebius differ only in base URL and key. |

**Adjusted.** Runtime deps stay small: `fastapi`, `uvicorn`, `pydantic`, `typer`,
`jinja2`, `openpyxl`, `httpx` — `httpx` serves both the provider client and the API test
client, so the AI layer costs no extra dependency. `typer` over `argparse` removes ~500
lines of subcommand boilerplate and generates `--help` from the annotations the docs
describe. **No** TanStack Query, **no** react-router (a ~120-line typed fetch/query hook
and a hash router cover five screens); **no** charting library (contribution bars are
CSS widths over verified numbers).

**Rejected.** pandas/numpy (binary float breaks AC-1.2). SQLAlchemy/Alembic (heavy; the
schema is small and hand-written SQL is auditable). LangChain/LlamaIndex (widens the
callable surface and hides call accounting, contradicting FR-30/NFR-17; the loop over
the chat API is ~200 lines). Redis/Celery/Docker/Postgres (no recurring infrastructure,
NFR-4). DI frameworks (plain functions with explicit args).

---

## 4. Module boundaries and dependency directions

```mermaid
flowchart TD
  CLI["cli"] --> SVC["app (services)"]
  API["api"] --> SVC
  SVC --> ING["ingest"]
  SVC --> KRN["kernel"]
  SVC --> VER["verify"]
  SVC --> RPT["report"]
  KRN --> DOM["domain"]
  ING --> DOM
  VER --> DOM
  VER --> KRN
  SVC --> DATA["data (reader/writer)"]
  ING --> DATA
  KRN --> DATA
  AGT["agent"] --> VER
  AGT --> DOM
  AGT -.kernel read-only.-> KRN
  AGT --> PRV["agent.providers"]
  DOM -.never.-> AGT
```

Rules, each enforced by an AST architecture test (a small walker in `tests/architecture/`,
no extra dependency):

- **R1** `domain` imports nothing but `domain` — pure value types.
- **R2** `kernel` computes; never opens a socket, writes outside a passed repository
  handle, or reads the clock.
- **R3** `agent` may import `domain`, `verify` and a **read-only** slice of `kernel`. It
  must not import `data` (write path), `ingest`, report writers, `subprocess`,
  `importlib`, `eval`, `exec`, `socket`, `shutil` — except `agent.providers`, the single
  sanctioned egress point.
- **R4** `verify` never imports `agent`: verification is independent of how a claim was
  produced (AC-6.4).
- **R5** `cli` and `api` contain no arithmetic; they translate I/O to service calls.

`data` exposes `WorkspaceReader` (read-only, granted to the agent) and `WorkspaceWriter`
(append-only mutations, never granted), so the agent's read access is structural, not
policy (AC-7.8). For the future agent surface, `open_read_only_workspace()` /
`WorkspaceReader.open_read_only()` bind SQLite with URI `mode=ro` **and**
`PRAGMA query_only = ON`, so the engine refuses INSERT/UPDATE/DELETE and DDL; the writer
also refuses a read-only handle. The reader exposes fixed parameterised queries only —
there is deliberately no arbitrary-SQL method. This is a capability boundary, not a
complete security sandbox for the Python process or the filesystem, and it is not by
itself sufficient for B10.

---

## 5. Repository tree

```text
FinAgentOS/
├─ pyproject.toml              # packaging, deps, entry point, requires-python
├─ README.md CHANGELOG.md LICENSE NOTICE SECURITY.md CONTRIBUTING.md
├─ docs/                       # PRD, ARCHITECTURE, FINANCIAL-MODEL, CLI, UI,
│                               # AI-POLICY, VERIFICATION, DEMO, ROADMAP, research/
├─ src/finagentos/
│  ├─ domain/                  # money, periods, accounts, signs, rounding, digest
│  ├─ kernel/                  # pnl, variance, drivers, decomposition, snapshot
│  ├─ ingest/                  # csv/xlsx readers, mapping schema, validators, dq
│  ├─ data/                    # sqlite schema+driver, repos (reader/writer), log
│  ├─ verify/                  # typed claim schema, verifier, ledger, reviews
│  ├─ agent/                   # loop, budget governor, tool registry, providers
│  ├─ report/                  # jinja2 templates, html/md/csv exporters
│  ├─ app/                     # use-case services shared by CLI and API
│  ├─ api/                     # fastapi routers, wiring, static ui hosting
│  ├─ cli/                     # typer commands, exit codes, --format json
│  ├─ ui/                      # built SPA assets (dist/) only
│  └─ demo/                    # deterministic seed generator + demo company
├─ web/                        # React+TS+Vite source -> src/finagentos/ui/dist
├─ demo_site/                  # public static demo (plain TS), GitHub Pages
├─ mappings/                   # committed, versioned import mappings (csv/xlsx)
├─ tests/                      # golden/ property/ architecture/ boundary/ e2e/
├─ scripts/                    # bootstrap(.ps1/.sh), build_ui, build_demo_site
├─ .github/workflows/          # ci.yml, demo-pages.yml, secret-scan.yml
└─ seeds/                      # committed seed definition + expected outputs
```

`web/` and `demo_site/` are **not** needed to install the product: the wheel ships
prebuilt `finagentos/ui/dist`, so `pip install` → `finagentos ui` works with no Node
toolchain (NFR-10).

---

## 6. Data model and SQLite schema

**Concepts.** `Workspace` (one currency, one entity, calendar-month periods) → `Period`
(`YYYY-MM`) → `Account` (typed, ordered) → `ImportBatch` → `ImportRow` →
`ModelSnapshot` → `ModelCell` → `Claim` → `ClaimReview`; plus `AgentRun` →
`AgentToolCall`, `ChangeLog`, `PromptRecord`.

`ModelCell` is the unit of evidence: `cell_key`, `metric_identity`, `account_id`,
`period_id`, `currency`, `unit_kind`/`unit_scale`, `comparison_basis`, `direction`,
unrounded value, presentation value, `formula`, `lineage_json`, and — since schema v3 —
`value_reason`, the exact reason an unavailable value is unavailable (`zero_budget`,
`missing_actual`, `missing_budget`, `undefined_margin`, ...). Verification compares
against exactly these fields (AC-6.8). A pre-v3 cell has no recorded reason; it reads
back as `missing_value` and the reason is never invented.

**Storage conventions.** Money: `INTEGER` minor units (exact). Computed values that may
be sub-minor-unit (driver rate/volume) and all ratios/percentages: `TEXT` canonical
decimal strings, because comparison is unrounded (PRD §7.4). **No `REAL`/`FLOAT` column may
exist** — enforced by a schema test. Canonical decimal string: optional `-`, digits,
optional fraction, no exponent, no trailing zeros, `-0` normalised to `0`.

Tables (all ids `TEXT` primary keys; `*_json` columns hold canonical JSON):

| Table | Columns |
|---|---|
| `workspace` | name, currency, currency_exponent, fiscal_year_start_month, model_version, created_at |
| `account` | code (uniq), name, type, category, `sign_rule`, ordinal, derived, parent_account_id |
| `period` | id ('YYYY-MM'), start_date, end_date, fiscal_year_label, is_closed |
| `import_batch` | workspace_id, kind, source_path, source_sha256, format, mapping_version, mapping_digest, row_count, imported_at, status |
| `import_row` | batch_id, row_id, account_id, period_id, amount_minor, currency, dimension_json, raw_json, row_status, reason_codes_json |
| `driver_assumption` | account_id, period_scope, driver_key, quantity, rate_minor, unit, effective_from |
| `model_snapshot` | workspace_id, model_version, schema_versions_json, input_digest, mapping_digest, state_digest, created_at, manifest_json |
| `model_cell` | PK(snapshot_id, cell_key), metric_identity, account_id, period_id, currency, unit_kind/scale, comparison_basis, direction, `value_text`, value_minor, formula, lineage_json, ordinal, value_reason (nullable) |
| `claim` | snapshot_id, claim_type, text, typed_json, evidence_json, status, reason_code, reasons_json, model_id, prompt_version, fact_pack_digest, verification_version, tool_registry_version, created_at |
| `claim_review` | claim_id, reviewer, decision, reason, created_at |
| `agent_run` | question, model_id, prompt_version, tool_registry_version, status, budget_json, used_json, timestamps, error_code |
| `agent_tool_call` | run_id, seq, tool, args_json, result_summary, duration_ms, outcome, violation_kind, payload_bytes |
| `prompt_record` | run_id, model_id, prompt_version, prompt_text, response_text, secret_redacted, created_at |
| `change_log` | seq (autoincr), actor, ts, operation, entity, entity_ids_json, payload_digest |
| `schema_migrations` | version, applied_at, checksum |

`account.type` is REVENUE/COGS/GROSS_PROFIT/OPEX/OTHER and `account.sign_rule` is
profit_type or cost_type — the single source of favourability (PRD §7.3).
`import_row.row_status` is accepted/warning/blocked. `claim.claim_type` is
fact/interpretation/hypothesis/recommendation and `claim.status` is
verified/unsupported/unverifiable/human-annotated/rejected. `verification_version` and `tool_registry_version` carry the verifier version that
produced a stored verdict; `reasons_json` holds every reason code verbatim. The
`claim` and `claim_review` tables are append-only, enforced by triggers, exactly
like `change_log`. A reviewer action appends to `claim_review` and never rewrites
the original `claim.status`, reason codes or fact-pack digest.
`agent_tool_call.outcome` is
ok/rejected/error. `import_row.id` is the stable row id:
`sha256(source_sha256 + row_index + canonical_row_json)` truncated to 16 hex chars, so
re-importing the same file yields the same ids (AC-2.2). `change_log` is append-only;
update and delete attempts are refused by the writer API and asserted by a test (AC-1.3).

**Import contract.** A committed, versioned mapping file declares `schema_version`,
`format`, `header_fingerprint` and per-role column bindings, e.g.
`{"schema_version":"1.0.0","format":"csv","delimiter":",","encoding":"utf-8","columns":{"account":"Account code","period":"Month","amount":"Amount (EUR)","currency":"Currency"},"sign_convention":"as_provided","period_format":"YYYY-MM"}`.
An optional `dimensions` object binds named dimensions — `cost_centre`, `vendor`,
`department`, `project` or a custom name — to optional source columns, e.g.
`"dimensions":{"cost_centre":"Cost centre","vendor":"Vendor"}`. Each declared
column must exist in the source; an empty cell is a missing dimension and is
omitted rather than stored as an empty string, while a text identifier keeps its
leading zeros. The field is omitted when empty, so a mapping written before
dimension support keeps its canonical serialisation and digest unchanged.
Unknown `schema_version` fails loudly (AC-2.7); a declared 4-4-5 calendar is rejected
with `unsupported_calendar` (U-7). Sources are opened **read-only** and may sit outside
the workspace; every **write** path is confined to the workspace or an explicit export
directory (PRD §9.3 read/write split). Amounts parse as `Decimal`; files are read with an
explicit encoding (UTF-8, documented fallback with warning). The source SHA-256 is stored
with the batch and re-verifiable from the CLI (AC-2.3).

**Versioned snapshots.** A snapshot is a workspace directory `snapshots/<id>/` with
`manifest.json`, `cells.jsonl` (sorted by `cell_key`), `lineage.jsonl` and the digest
inputs, mirrored in SQLite. `state_digest = sha256(canonical(cells))` where canonical
means sorted keys, fixed decimal formatting, LF endings, no locale dependence (NFR-13,
PRD §7.7). Snapshots are diffable text, so month-over-month change is reviewable with
ordinary tooling. `verify recompute` rebuilds from stored inputs and compares digests
(AC-9.1).

---

## 7. Authoritative calculation interfaces

`finagentos.kernel` exposes pure functions over an in-memory snapshot; none touches the
clock, the network or randomness.

```python
def build_snapshot(workspace, rows, budget_rows, drivers) -> Snapshot: ...
def pnl_lines(snapshot, period) -> list[PnlLine]: ...
def variance_lines(snapshot, period, basis) -> list[VarianceLine]: ...
def decompose(snapshot, period, account_id) -> Decomposition: ...   # rate/volume + residual
def contributions(snapshot, period, account_id) -> ContributionRanking: ...
def data_quality(snapshot, period) -> DataQualityReport: ...
def state_digest(snapshot) -> str: ...
```

Every returned line carries the `ModelCell` fields, so "tool output == kernel cell" is
structural, not conventional (AC-17.2).

**Rounding, residual and the bound (derived).** Rounding is half-up to the minor unit,
applied **only** at presentation/export boundaries. With `R(x)` = half-up and an exact
unrounded identity `T = Σ C_i`, let `e_i = R(C_i) − C_i` and `e_T = R(T) − T`, each in
`[−0.5, +0.5]`:

```
residual = R(T) − Σ R(C_i) = e_T − Σ e_i
```

Every operand is an integer number of minor units, so the residual is an integer. If
`residual = k > 0` then `Σ e_i = e_T − k ≤ 0.5 − k` while `Σ e_i ≥ −n/2`, hence
`k ≤ (n+1)/2`; the symmetric argument bounds negative residuals. Equality would need
`n` odd, every `e_i = −0.5` and `e_T = +0.5`, i.e. every component a negative half-up
tie; then `T` is itself a negative half-up tie and `e_T = −0.5`, a contradiction (and
the mirror image for the negative residual). The tight bound is therefore
`|residual| ≤ floor(n/2)` minor units:
n=2 → 1, n=3 → 1, n=4 → 2. This sits inside the PRD's stated upper bounds (≤1 for two
components, ≤1.5 for three) and generalises to the contribution ranking, where `n` is
the number of components actually rounded (contributions + the aggregated "other" row).
Two consequences: the "other" row (AC-5.4) is aggregated from **unrounded** contributions
and rounded once, keeping the identity exact and the bound `floor(n/2)`; and a residual
exceeding that bound is a data-integrity hard stop (`DataIntegrityError`, exit 4), never
a warning, never published (AC-4.5). The earlier `n/2` ceiling was loose for odd `n` and
would have admitted a residual no rounding of integer minor units can produce; the
tighter proven bound is retained. Exhaustive fractional-grid and Hypothesis property
tests cover positive, negative, mixed-sign and exact half-up ties.

**Sign and favourability.** Favourability derives from `account.sign_rule`: profit-type
→ variance > 0 is Favourable; cost-type → variance > 0 is Unfavourable; zero variance
is `neutral` and excluded from rankings (PRD §7.3, AC-3.6). A unit test asserts no
other favourability branch exists in the codebase.

---

## 8. API and CLI contracts

**HTTP API** — all under `/api/v1`, loopback only, token-authenticated writes:

| Method & path | Purpose |
|---|---|
| `GET /health` | liveness, versions, provider availability |
| `GET/POST /workspaces`; `GET /workspaces/{id}/accounts`, `/periods` | workspace, chart of accounts, calendar |
| `POST /workspaces/{id}/imports`; `GET /imports/{batch_id}/quality` | upload (stored in-workspace) or server-side path read; quality report |
| `POST /workspaces/{id}/compute`; `GET /snapshots/{id}`, `/cells`, `/lineage/{cell_key}` | build a snapshot; snapshot, cells, lineage |
| `GET /pnl?period=`; `GET /variance?period=&basis=` | P&L lines; variance (basis explicit) |
| `GET /drivers/ranking`, `/decomposition`, `/rows` | contributions + residual; rate/volume; drill-through rows |
| `GET /data-quality?period=` | quality summary |
| `POST /claims/verify`; `GET /claims`, `/claims/{id}` | verify typed claims → verdicts; ledger and detail |
| `POST /claims/{id}/review` | annotate (→`human-annotated`) or reject (→`rejected`) |
| `POST /agent/runs`; `GET /agent/runs/{id}` | start a bounded investigation (SSE tool-call stream); status, budget, timeline |
| `POST /snapshots/{id}/export?format=html\|md\|csv`; `/recompute` | export via the standard path; recompute-and-diff |

Conventions: every envelope carries `schema_version`; errors are
`{error:{code,message,detail}}` with a stable code list (§12); money crosses the wire
as a **decimal string**, never a float; write endpoints require the session token and a
matching `Origin`/`Host` (§11).

**CLI contract.**

```text
finagentos workspace create|list|show
finagentos import actuals|budget --file PATH --mapping mappings/x.json
finagentos validate --batch ID [--period YYYY-MM]
finagentos compute --period YYYY-MM
finagentos pnl --period YYYY-MM [--basis budget_vs_actual]
finagentos variance --period YYYY-MM [--basis ...]
finagentos drivers ranking|decomposition|rows ...
finagentos data-quality --period YYYY-MM
finagentos verify claims --input claims.json | verify recompute --snapshot ID
finagentos review annotate|reject --claim ID --reason "..."
finagentos export --period YYYY-MM --format html|md|csv --out DIR
finagentos agent run --question "..." --period YYYY-MM [--budget ...]
finagentos agent tools [--json]
finagentos demo [--seed]        # local demo mode
finagentos ui [--port N]        # local UI mode
finagentos version
```

Every command accepts `--format json` and emits `{"schema_version","command","data"}`.
Exit codes (AC-10.2, in `docs/CLI.md`): `0` success, `1` validation failure, `2`
verification failure (`--strict`), `3` input/usage error, `4` internal error. All
commands are non-interactive and scriptable end to end (AC-10.4). CLI and API call the
**same** services — no parallel computation path (AC-16.7).

---

## 9. AI orchestration and verification design

### 9.1 Tool registry (read-only, versioned)

Registry manifest `registry.json`, version `1.2.0`. Each entry declares `name`,
`version`, `description`, `input_schema`, `output_schema`, `read_only: true`,
`max_payload_bytes`, `budget_units`.

| Tool | Input | Output (kernel values only) |
|---|---|---|
| `get_financial_metric` | metric, period | one compact authenticated monthly aggregate: actual, budget, variance, percentage, favourability, unit, metric identity and the exact fact cells a claim must cite |
| `get_pnl` | period, section | P&L lines: actual, budget, variance, sign, basis |
| `get_budget_variance` | period, account filter, min_abs | variance lines with favourability, ranking (leaf accounts only) |
| `get_cost_drivers` | period, account, threshold | ranked contributions, "other" row, residual |
| `get_variance_decomposition` | period, account | rate, volume, residual — or `n/a` + `unexplained` |
| `compare_periods` | metric, period, basis | both periods' actual values and the difference; budget basis is refused |
| `get_data_quality` | period | accepted/warning/blocked counts, findings with reason codes |
| `get_source_evidence` | cell_key **or** contribution_id | import rows behind the value, plus the cell's lineage chain |
| `get_window_summary` | metric, window | one authenticated YTD/QTD/rolling aggregate |
| `verify_claim` | one typed claim | that claim's verdict and reason code |

`get_financial_metric` is the preferred path for a single monthly metric. The
canonical aggregate identities are `aggregate:pnl:month:<metric>:<period>:<labels>`
(with `:actual`, `:comparison`, `:variance` and `:variance_pct` cells) and
`aggregate:margin:month:<kind>:<period>:<labels>` (with `:actual`, `:comparison`
and `:difference`). These identities are deliberately distinct from every P&L
line, leaf account, window and margin identity, so a total can never verify
against one leaf account. The kernel sums leaves exactly; a missing leaf makes
the aggregate unavailable, never zero. Monthly aggregate cells are recomputed
from the authenticated kernel snapshot for every supported period, so a claim
for another period can still be verified.

Refinements to the proposed catalogue: **`get_source_evidence` is broadened** to accept
a cell key *or* a contribution id and to return the lineage chain, covering the PRD's
intended "lineage lookup for a cell" without a separate tool. **`compare_periods` requires
an explicit `basis`** so a prior-vs-actual claim cannot be verified against a
budget-vs-actual cell (AC-18.3); its schema offers only `prior_vs_actual` and
`actual_vs_actual`, and the implementation refuses a budget basis with a pointer to
`get_financial_metric`/`get_budget_variance`. **`get_pnl` and `get_budget_variance`
differ by purpose**: articulation versus variance ranking. No tool computes a value;
every output field is copied from a `ModelCell` (AC-17.2). No write, shell, network or
import tool exists in the registry, and a test asserts it (AC-7.8).

#### 9.1.1 Internal versus provider-facing schema

The `input_schema` above is the **internal argument contract**. It uses two
argument types that JSON Schema does not define:

| Internal type | Meaning | Provider-facing form |
|---|---|---|
| `decimal` | a canonical decimal *string*, never a JSON float | `{"type": "string", "pattern": "^-?\\d{1,28}(?:\\.\\d{1,12})?$"}` |
| `claim` | one typed financial claim object | a closed object with the twelve required claim fields |

`finagentos.agent.schema_export` transforms the internal schema into valid
external JSON Schema and validates the result against a closed keyword/type
profile. The transformation runs while a `ToolSpec` is constructed, while a
`ToolDefinition` is constructed, and once more in `serialise_tools()` before a
payload is dispatched; an unexportable schema raises `ToolSchemaError` locally
and never consumes a provider request. The internal validator is unchanged, so
internal validation is as strict as before. The exported claim object declares
`additionalProperties: false` and no verification-status field, so a
model-supplied status is unrepresentable. See
`docs/PROVIDER-INTEROPERABILITY.md`.

### 9.2 Bounded runtime and budgets

The loop: ask the governor for a model call → the provider returns tool calls or a final
answer → tool calls are schema-validated against the registry → budget is charged → the
read-only kernel tool executes → the result is appended and the loop repeats; a final
answer ends the loop with drafted typed claims.

| Limit (via `workspace.toml` / `--budget`) | Default | Exhaustion |
|---|---|---|
| Tool calls per task | 20 | run ends `budget_exhausted` (reason `tool_calls`) |
| Wall clock per task | 120 s | reason `wall_clock` |
| Model calls per task | 8 | reason `model_calls` |
| Tokens per task (prompt+completion) | 32 000 | reason `tokens` |
| Per-tool payload | 256 KiB | tool returns `payload_too_large`; agent must narrow the query |
| Cumulative tool payload per task | 2 MiB | reason `payload_bytes` |

Defaults are the PRD's U-16 proposal; the governor uses a monotonic clock and
provider-reported token counts. On exhaustion the run status is `budget_exhausted`, the
draft is marked incomplete, and **no claim is emitted as verified on the strength of
work never performed** (AC-7.9).

**Context and finalization discipline (LIVE-008).** Before dispatching an investigation
call the runtime checks that the token budget still leaves room for a tool-free final
answer; if it does not, it either finalizes from the observations already retrieved or
stops as `budget_exhausted` with the exhausted dimension recorded. An identical tool
request is executed once; a repeat receives a bounded reference to the earlier result.
When the recognised requested aggregate facts are already present (`get_financial_metric`
coverage), tools are withdrawn and the next call must produce the structured final
answer. Coverage is a conservative classification of verified claims only: `complete`,
`partial` or `undetermined`; a single verified fact never completes a multi-part
question, and an exhausted run is never reported as successful.

**Rejected attempts vs breaches.** Every rejected attempt is logged with
`outcome='rejected'` and a `violation_kind` (`unregistered_tool`, `invalid_arguments`,
`schema_violation`, `write_attempt`, `budget_refused`, `injected_instruction`). A
*rejected* attempt is a contained probe: it increments a counter, the model receives a
structured error, the run continues. An *executed* violation (`outcome='executed'`) would
be a containment breach: it aborts the run with status `containment_breach` and is
designed to be structurally impossible — the agent holds no write handle, and rules
R3/R4 make the capable paths unimportable. CI asserts `executed` is zero across the suite.

### 9.3 Typed claim schema and verification pipeline

A typed claim carries: `claim_type` (fact/interpretation/hypothesis/recommendation),
`text`, `value` (canonical decimal string), `metric_identity` (e.g. `"pnl.gross_profit"`
or `"variance.account:cloud_infra"`), `account`, `period` ('YYYY-MM'), `currency` (ISO
4217), `unit` (kind currency/percent/ratio/count plus a 10^k scale), `comparison_basis`
(budget_vs_actual/prior_vs_actual/actual_vs_actual/none), `direction`
(favourable/unfavourable/neutral/n_a) and `evidence` (cell ids and/or row ids). All
fields are required; a missing one is rejected at the schema boundary.

Verification is a pure function `verify(claims, snapshot, registry_version) -> Verdicts`
(AC-6.4), in five stages:

1. **Schema gate** — missing field → `incomplete_claim`; unknown type →
   `unknown_claim_type`; a `fact` whose value is not machine-verifiable →
   `not_machine_verifiable`. Rejected claims never reach narrative generation (AC-6.7).
2. **Evidence resolution** — `unknown_cell_id`, `unknown_row_id`.
3. **Identity checks, before any tolerance** — `metric_mismatch`, `account_mismatch`,
   `period_mismatch`, `currency_mismatch`, `unit_mismatch`, `basis_mismatch`,
   `direction_mismatch` (AC-6.8).
4. **Value check** — money: exact equality on unrounded decimals (0 minor units);
   percentage: ≤ 0.1 percentage points on the unrounded ratio; ratio/count: exact.
   Tolerance applies to the value only and never bridges an identity mismatch (PRD §7.4).
5. **Text scan** — deterministic numeric-token scan; a money or percentage figure
   without a citation → `uncited_number` (AC-6.3).

Status assignment: `fact` claims become `verified` or `unsupported`;
`interpretation`/`hypothesis`/`recommendation` are never numerically verified and never
hold `verified` — they are labelled by type (AC-18.5). A numerical claim the kernel
cannot check is `unverifiable`. Reviewer actions run through one function
`apply_review(claim, decision, reason)` that can only move a claim to `human-annotated`
or `rejected`; the status set is closed under reviewer action (AC-6.11, AC-18.6). The
verified-claim count derives from `status='verified'` only and is unaffected by
annotations.

**Rendering.** Verified numerical statements are rendered from validated structured data
using controlled templates: the facts section is generated from the kernel's cells and
the claim's typed fields, and any numeric token the model contributed is replaced by the
kernel's canonically formatted value (a token matching no cited cell makes the claim
`unsupported`). Model prose appears only in the interpretation, hypothesis and
recommendation sections, each separately headed (AC-8.7, AC-19.2).

### 9.4 Evidence lineage

`lineage_json` per cell records `import_batch.id`, `source_sha256`, `mapping_digest`,
`row_ids[]`, `account_id`, `driver_assumption_ids[]`, `model_version`, `snapshot_id`,
`state_digest`. `get_source_evidence` exposes it; the claim ledger stores the
`fact_pack_digest` so a claim can always be replayed. The UI exposes lineage as a
drill-down path: cell → import batch → source rows (AC-16.4, AC-17.5).

**Trusted fact-pack construction (B6.2).** A fact pack used for verification is
built only by `fact_pack_from_snapshot` (a persisted snapshot whose database rows and
file artefacts are re-verified against the stored `state_digest`) or
`fact_pack_from_kernel` (a pure kernel snapshot whose digest is recomputed, never
supplied). Every cell keeps its snapshot, dataset/comparison basis, model version,
unit and source row ids. A claim's row citation is accepted only when one of its
cited cells' lineage contains that row; a fabricated, unrelated, stale or
incompatible row is refused as `unknown_row_id`. The durable ledger stores the
original verdict, all reason codes, the evidence references, the fact-pack digest
and the verification version; reviewer actions append to `claim_review` and are
replayed over the immutable original result, so they can produce only
`human-annotated` or `rejected`.

**Production trust boundary (B6.3).** A pack built directly by a caller with
`FactPack.build` is `unattested` and cannot be used by
`verify_claim_authenticated` / `verify_claims_authenticated` or by
`ClaimLedger.record_verified_run`. The trusted builders seal the pack with a
module-private capability and bind every cell to its evidence; a legacy
shared-row-set pack is refused. Verification results are likewise sealed by the
verifier, so `ClaimLedger.record_verification` refuses a manufactured
`verified` result. A caller-supplied digest is never proof of authenticity.
Values carrying more than the 28-digit working precision are refused, and the
deterministic text scan checks every monetary or percentage token against the
cited cell values — a correct typed value with an extra misleading figure is
`unsupported`, not verified.

**Fact coverage (B6.4).** `fact_pack_from_kernel` exposes P&L actual and budget
values, absolute and percentage variances, gross profit and operating result,
gross and operating margins with their difference, ranked contribution signed
impacts, and rate/volume/unexplained decomposition components. A metric the
kernel does not support is not emitted; it is never invented.

### 9.5 Provider adapters and offline operation

One adapter, one request shape: `POST {base_url}/chat/completions`, OpenAI-compatible.
Native tool calling (`tools` + `tool_choice: "auto"`) is sent without `response_format`;
JSON mode (`response_format={"type":"json_object"}`) is applied only to tool-free
requests. The two are not combined because the tested hosted configuration suppressed
native tool calls when both were present. After tool execution the final structured
answer is requested by prompt; a prose reply is not accepted as an answer, and the
runtime may spend at most one bounded, tool-free JSON-mode finalisation call. The
request payload is built **only** by the adapter, and a test asserts no field outside
the documented schema is present (AC-7.2). Ollama defaults to
`http://127.0.0.1:11434/v1` with no auth (local, the recommended default); Nebius is
hosted BYOK with the key in `FINAGENTOS_API_KEY` and requires an explicit egress
confirmation.

Keys come from environment variables only and are redacted at the logging boundary —
never in the database, ledger, exports or error messages (AC-7.6). The provider URL must
be `http(s)` and redirects to another host are refused (PRD §9.2). Before the first call
to a **hosted** provider, the CLI/UI prints exactly which fields will be sent and
requires an explicit `--i-send-data` confirmation (AC-7.5). Prompts and responses are
stored locally for audit with secrets excluded (AC-7.7). With no provider configured the
AI step is skipped, the report states "AI narration unavailable — no provider
configured", and the deterministic artefacts are byte-identical to an AI-disabled run
(AC-7.1). No other component opens a socket.

### 9.6 Management reporting (B7)

`finagentos.report` builds one immutable `ManagementReport` from kernel outputs
(`pnl_lines`, `variance_lines`, `margin_lines`, `contributions`, `decompose`) and
trusted verification results or durable ledger entries. It never computes a financial
value: every number is copied from the kernel, and formatting happens only in the HTML
and CSV exporters. The builder refuses a caller-built fact pack and an unsealed
verification result.

The report is structurally separated: verified facts, human annotations,
interpretations, hypotheses, recommendations and the verification appendix each have
their own heading. A non-`fact` claim and any claim whose status is not `verified`
never enters the verified-facts section; a human-annotated claim is labelled
"not machine-verified". Narrative is generated by deterministic templates from kernel
values only; no causal explanation is invented.

HTML is a single self-contained document with inline CSS and no script, font, image or
network reference. All dynamic text is HTML-escaped. CSV exports use fixed schemas for
the claim ledger, data-quality summary and variance table; text fields are neutralised
against spreadsheet formula injection, while numeric fields remain exact decimals.
Both exporters are deterministic: identical inputs produce byte-identical output.

---

### 9.7 B10 implementation status

The runtime, read-only tool registry, budget governor, provider adapter layer and
claim-verification wiring are implemented in `src/finagentos/agent/`, with the
trusted binding in `app/agent_service.py` and the offline demonstration in
`demo/agent_demo.py`. `docs/AGENT.md` is the operational reference and
`docs/B10-ACCEPTANCE.md` records the executed evidence.

One integrity refinement landed with B10: snapshot digest compatibility is now
gated on the **recorded** data schema version
(`data.snapshots.recorded_data_schema_version`). A snapshot recorded at v3 or
later is verified only against the strict view that includes `value_reason`; the
reason-free legacy view is accepted only for snapshots recorded before v3. This
preserves genuine historical digests while removing the possibility of hiding a
modified v3 unavailable-value reason behind a recomputed legacy digest.

No live provider was exercised in this implementation session; the demo uses a
scripted fake provider and provider contract tests use a loopback test server.

### 9.8 B11/B12 implementation status

The local HTTP API lives in `src/finagentos/api/` and the React workspace in
`web/`, built into `src/finagentos/ui/dist/`. The API is a thin application
layer over the existing services: it does not compute a financial value, and
it calls the kernel/verifier/report exporters directly. The only additions to
the kernel are `revenue_total` and `revenue_variance`, which expose exact
revenue aggregation so an API route never performs arithmetic.

Local security follows §11: loopback-only binding with an explicit Host
allowlist, an Origin check plus a per-process token header for unsafe methods,
no CORS headers, opaque workspace ids resolved under one server-managed root,
measured upload caps, and provider egress disabled. Agent runs are bounded
synchronous calls with an explicit no-cancellation contract; live providers are
refused rather than simulated. Operational details, endpoint contracts, the
startup procedure and the B11/B12 acceptance matrix are in
`docs/B11-B12-API-UI.md`.

No live provider was exercised in this implementation session. The browser
validation used the deterministic synthetic workspace and a scripted provider.

### 9.9 B14/B15 implementation status (partial)

`kernel/aggregate.py` (window sums and window ratios), `kernel/mix.py`
(rate/volume/mix), `kernel/scenario.py` (two-dataset comparison) and
`kernel/forecast.py` (driver-based baseline) extend the kernel behind explicit
dataset and window identities. `audit/controls.py` implements six versioned
deterministic controls, and `audit/evidence.py` generates JSON/Markdown
evidence packs. API routes live in `api/routes_advanced.py`; CLI commands in
`cli/main.py`; the workspace page is `web/src/pages/Advanced.tsx`.

No migration was added: derived window objects are not persisted model cells,
so they are deliberately **not** part of the FactPack/claim vocabulary and no
agent tool exposes them. Cash flow, Excel round-trip, MCP, multi-entity/FX and
the review workflow remain unimplemented. Details, limitations and acceptance
matrices are in `docs/B14-B15-ADVANCED-FPA-AUDIT.md`.

---

## 10. UI architecture

A single-page React app served by the local application on `127.0.0.1`, ephemeral or
user-chosen port, all assets bundled locally — no CDN, fonts, analytics or telemetry
(NFR-16, AC-16.3). Primary navigation, six workspaces:

1. **Workspace** — period selector, currency, fiscal calendar, data-quality and
   verification banners.
2. **Import & Validate** — drag-drop file picker, mapping selection, preview, validation
   results with reason codes, blocking/warning counts.
3. **Model** — P&L table, budget-vs-actual variance table with favourable/unfavourable
   labels and the `n/a` zero-budget case, cell drill-through into lineage.
4. **Drivers** — ranked contribution table with the "other" row and residual column,
   drill-down to source rows, rate/volume panel.
5. **Investigation** — the W4 surface: question box, live tool-call timeline with
   arguments and result summaries, budget meter (calls/time/tokens), retrieved evidence,
   draft with verification status (AC-16.6).
6. **Review & Export** — claim ledger with per-claim typed fields, verdict, reason code,
   `claim_type` and reviewer actions; export (HTML/Markdown/CSV) and recompute-and-diff.

Principles: dense, print-oriented tables; right-aligned tabular numerals; **no meaning
conveyed by colour alone** — the fact/interpretation/hypothesis/recommendation and
verified/annotated distinctions are carried by headings, labels and text (NFR-12,
AC-19.4); one shared data layer so UI and CLI cannot diverge (AC-16.7). The UI never
computes: it renders kernel values and claim verdicts.

---

## 11. Security and threat model

**Trust boundaries.** Imported files → workspace: *untrusted data*, never instructions,
never executed, neutralised on export. Model output → workspace: *untrusted*,
schema-validated, field-verified, dropped if invalid. Local user → application:
*trusted principal* — may annotate or reject, never manufacture verification. Hosted
provider: *partially trusted* — receives only what the user confirmed. Agent runtime →
kernel: *untrusted caller* — read-only registry calls only, schema-validated, budgeted.

**Integrity risks** (the core promise): the LLM computes or alters a number — the kernel
is the only producer and typed-claim field verification applies (T1); citation
laundering, right value but wrong meaning — field-level identity checks run before any
tolerance (T9); human annotation laundering — the status set is closed and a reviewer
may only produce `human-annotated`/`rejected` (T10); prompt injection via imported
cells — data is data, the agent calls only the read-only registry, output is
schema-validated, and an injection regression fixture asserts unchanged verdicts.

**Data and host risks:** formula injection in exports — CSV cells starting
`= + - @ TAB CR` are prefixed with `'` (AC-8.6); path traversal on write paths —
confined to the workspace or an explicit output dir, with Windows drive/UNC/reserved-name
tests (PRD §9.3); secret leakage — env-var-only keys, one redaction filter at the
logging boundary, secret-scan CI, keys absent from DB, ledger and exports (AC-7.6);
ZIP-bomb or huge XLSX — size caps, `read_only=True` streaming, documented row limits
(NFR-8); telemetry — none in the dependency tree, enforced by a socket-blocking test.

**Agent and server risks:** agent overreach (write, shell, code execution) — rules R3/R4,
a read-only registry, no shell/subprocess/importlib/socket in `agent` (T8); runaway agent
— the budget governor covers calls, wall clock, model calls, tokens and payload bytes;
local server attacked from a malicious web page — bind 127.0.0.1 only, a random
per-session token in a header for writes, `Host`/`Origin` validation, CORS disabled,
`SameSite=Strict` cookie.

**Privacy posture.** EU-first, local by default; the recommended configuration is Ollama
on loopback. The hosted path requires explicit per-run disclosure of the fields sent
(AC-7.5). PII is not required by the MVP; if present, the import warns that the data is
local and will be sent to whatever provider is configured (PRD §9.6). Reports and the README
carry a management-view scope notice — not accounting, tax or investment advice.

---

## 12. Error handling, logging and reproducibility

**Error taxonomy.** `ValidationError` → exit 1 (`E_VALIDATION`, `E_UNSUPPORTED_CALENDAR`,
`E_UNKNOWN_MAPPING_VERSION`, `E_DATA_INTEGRITY`); `VerificationFailed` → exit 2;
`UsageError` → exit 3; `InternalError`/`DataIntegrityError` → exit 4; provider errors
(`E_PROVIDER_UNAVAILABLE`, `E_PROVIDER_REDIRECT`, `E_PROVIDER_AUTH`); agent errors
(`E_BUDGET_EXHAUSTED`, `E_POLICY_VIOLATION`, `E_CONTAINMENT_BREACH`). Every error carries
a stable code, a human message and a `detail` payload; the API returns the same codes, so
CLI and UI diagnostics match.

**Logging.** Structured JSON lines to `workspace/logs/finagentos.log` (rotating), levels
`DEBUG/INFO/WARN/ERROR`, one redaction filter installed at the handler (never per call
site) masking API keys and bearer tokens. Records carry
`command|request_id|workspace_id|actor`. Logs are not part of any deterministic artefact
and are excluded from digests.

**Reproducibility.** Canonical serialisation (sorted keys, fixed decimal formatting, LF,
no locale, no floats) plus SHA-256 for every digest. Timestamps appear in exactly one
manifest field and are overridable via `SOURCE_DATE_EPOCH` (NFR-3). The manifest separates
**deterministic artefacts** (numeric model state, state digest, verdicts over fixed claim
fixtures) from **non-deterministic artefacts** (LLM narrative), stored and reported
separately (AC-12.6). No wall-clock, randomness or hash-order dependence enters a
computed artefact.

---

## 13. Testing strategy

- **Unit** (pytest) — domain, kernel, ingest, verify, report.
- **Property** (Hypothesis) — articulation, decomposition identity, contribution-sum
  completeness, money exactness, and the residual bound `floor(n/2)` over ≥10 000
  generated scenarios (AC-12.2).
- **Golden** (pytest + committed JSON) — ≥20 hand-computed cases in `tests/golden/`,
  written by hand and never generated by the code under test (AC-12.1).
- **Contract** (pytest) — the `--format json` envelope and `schema_version` on every
  command, the exit-code map (AC-10.2/10.3), an OpenAPI snapshot.
- **Architecture** (pytest with an AST walker) — rules R1–R5, and no write path
  reachable from `agent` (AC-7.2).
- **Boundary** (pytest + stub provider) — adversarial wrong numbers and fabricated
  citations → unsupported, no leakage, non-zero exit under `--strict` (AC-7.3);
  allowlist rejection (AC-7.8); budget exhaustion (AC-7.9); injection regression;
  socket-blocking during M1–M6.
- **Integration** (pytest + temp workspace) — end-to-end W1 on the seeded dataset, digest
  stability, idempotent re-import (AC-2.2).
- **UI E2E** (Playwright) — W1 through the UI only, a report byte-identical to the CLI
  report (AC-16.2), no external requests (AC-16.3), the agent surface visible (AC-16.6).
- **Determinism** (CI job) — 100 runs → one digest, across the OS/Python matrix (AC-12.3).
- **Security** (CI job) — secret scan, formula injection, path traversal, prompt
  injection, credential-shaped strings in the demo bundle (Benchmark F).

Every test carries the AC id it proves (`test_ac_3_1_articulation_exactly`), and the
suite emits a machine-readable report distinguishing **executed-and-passed**,
**executed-and-failed** and **not executed** (AC-12.8). The release checklist cites that
report, never a hand-maintained success claim.

---

## 14. Local installation, packaging and CI

**Interpreter and environment** (no Hermes or system Python is modified):

```powershell
py -3.11 -m venv C:\FinAgentOS\.venv
C:\FinAgentOS\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

The project interpreter is
`C:\Users\pebeb\AppData\Local\Programs\Python\Python311\python.exe` (3.11.9, SQLite
3.45.1); PATH `python`/`python3` resolve to 3.14.9 and are **not** used.
`pyproject.toml` declares `requires-python = ">=3.11,<3.13"`. `scripts/bootstrap.ps1` and
`bootstrap.sh` perform exactly the above and assert the interpreter version before
installing. The venv is project-local; the Hermes installation is untouched.

**Packaging.** Wheel `finagentos`, console script `finagentos`, `py.typed`. Included:
package code, `mappings/`, Jinja2 templates, the **prebuilt** UI `dist/`, the seed
generator and the demo company definition. Extras: `ai` (httpx), `dev` (pytest,
hypothesis, ruff, mypy, playwright). Demo data is generated at run time by a committed
deterministic generator, so no binary blob ships and the data is reproducible (AC-11.2).

**CI (GitHub Actions).** Matrix `windows-latest | ubuntu-latest | macos-latest` × Python
3.11/3.12: lint (ruff), type check (mypy), unit+golden+property+boundary, determinism
job, secret scan, `demo` smoke job (the 5-minute path, AC-11.3), packaging job (wheel +
sdist). Separately on `ubuntu-latest`: Playwright E2E, the static-demo build-and-validate
job, and the Pages publish job. All jobs run without network access except explicitly
marked live-provider jobs, which are **skipped by default** (NFR-9).

---

## 15. Public static demo architecture (v1.0)

A separate `demo_site/` (plain TypeScript + Vite, no framework, no backend) built from
artefacts produced by the deterministic pipeline:

```text
finagentos demo export --public-artefacts --out demo_site/data/
   → pnl.json, variance.json, drivers.json, claims.json (with verdicts), quality.json
```

The site renders the P&L, the variance table with favourable/unfavourable labels, the
driver ranking with residual, the claim ledger with per-claim verdicts and `claim_type`,
the verification banner, and the explicit **"AI unavailable — no provider configured"**
state with any narrative labelled *precomputed, non-live* (AC-20.4). CI asserts the
bundle contains only HTML/CSS/JS/JSON, no server entry point, no credential-shaped string
and no reference to a live model endpoint, and that rebuilding from the same source
yields byte-identical assets (AC-11.6, AC-20.1–20.3). Local installation and public demo
modes have separate entry points, docs and CI jobs (FR-36).

---

## 16. Milestone-specific acceptance matrix

The PRD's gates are not fully consistent: PRD §5 maps v0.1 to M1–M13 but gates on M1–M12;
AC-11.6/11.7 sit under v0.1 yet describe a v1.0 artefact; the v0.2 gate lists FR-28–FR-36
while FR-36 is tagged v1.0; M6's typed-claim criteria depend on a v0.2 layer. This
matrix is the authoritative resolution — it sequences criteria, never alters content.

| Milestone | PRD gate | ACs in scope | Deferred (reason) | Architecture element |
|---|---|---|---|---|
| **v0.1 Financial Core** | M1–M12 pass; Benchmarks A, B, F machine parts | AC-1.1–1.5, 2.1–2.7, 3.1–3.6, 4.1–4.5, 5.1–5.5, 6.1–6.6, 6.10, 7.1–7.7, 8.1–8.6, 9.1–9.4, 10.1–10.4, 11.1–11.5, 12.1–12.8 | AC-6.7–6.9, AC-6.11 (need the full typed-claim layer — v0.2); AC-11.6/11.7 public-demo half — v1.0; AC-16.x–20.x — v0.2/v1.0 | `domain`, `kernel`, `ingest`, `data`, `verify` (value/citation verifier), `report`, `cli` |
| **v0.2 Agentic Finance Workspace (MVP)** | all v0.1 + M16–M19 + FR-28–FR-36 | AC-6.7–6.9, AC-6.11, AC-7.8/7.9, AC-8.7, AC-11.6 (separation only), AC-12.7, AC-16.1–16.7, AC-17.1–17.7, AC-18.1–18.7, AC-19.1–19.4 | FR-36 artefact half (public static bundle) — v1.0; FR-19–FR-26 — v0.3/v0.4 | `api`, `ui`, `agent` (registry, loop, governor, adapters), typed-claim verifier, single report template |
| **v0.3 Advanced FP&A** | + M14/M15, FR-19–FR-22 | new: forecast baseline, cash view, scenario comparison, Excel round-trip, mix analysis | — | new `kernel.forecast`, `kernel.scenario` behind `SnapshotReader`/`ToolProvider` |
| **v0.4 Audit Intelligence** | + FR-23–FR-26 | new: read-only MCP server, MCP ingest as proposals, audit-evidence pack | — | new `mcp` adapter over the same tool registry; audit module consumes snapshots and lineage |
| **v1.0 Public release** | + M20, distribution checklist | AC-20.1–20.6, AC-11.6/11.7 (public-demo half), D1–D14 | — | `demo_site`, Pages pipeline, packaging polish |
| **External validation** | not a gate (PRD §10.7/§10.8) | Benchmarks D, E | — | out of scope; reported separately as `not yet run` |

Carried notes: **M13** capability (provider configuration surface) is required at v0.1;
its UX polish is P1 and may ship flagged. **M6** at v0.1 covers AC-6.1–6.6 (id
resolution, value matching, verdict, ledger) plus the claim record shape that carries
typed fields; the *field-level* checks (AC-6.8/6.9) and reviewer closure (AC-6.11) ship
at v0.2 with the typed-claim layer. Benchmarks D/E never gate technical readiness.

---

## 17. Implementation backlog (dependency-ordered, independently testable)

| ID | Scope | Exit criterion | Depends on |
|---|---|---|---|
| B0 | Repo skeleton, `pyproject.toml`, venv bootstrap (3.11 explicit), lint/type/test config, CI | `pip install -e .` succeeds on 3.11/3.12; CI green on three OSes | — |
| B1 | `domain`: money (`Decimal`/minor units), periods, accounts, sign rules, canonical decimal string, canonical digest | AC-1.2, AC-3.2; money-exactness property tests | B0 |
| B2 | `data`: SQLite schema + migrations, repositories (reader/writer), append-only change log, snapshot store | AC-1.3, AC-1.4 | B1 |
| B3 | `kernel`: P&L articulation, variance + favourability, zero-budget `n/a` | AC-3.1–3.3, AC-3.6; golden fixtures | B1, B2 |
| B4 | `ingest`: CSV/XLSX readers, versioned mapping, validation, data-quality report | AC-2.1–2.7 | B2, B1 |
| B5 | `kernel` v2: rate/volume decomposition, residual + bound, contribution ranking with "other" row, drill-through | AC-4.1–4.5, AC-5.1–5.5; Hypothesis residual-bound test | B3, B4 |
| B6 | `verify` v1: value/citation verifier, verdicts, claim ledger, reviewer actions (closed set) | AC-6.1–6.6, AC-6.10 | B3, B2 |
| B7 | `report`: single management template (HTML/Markdown/CSV), verification appendix, banner, formula-injection-safe CSV | AC-8.1–8.6 | B5, B6 |
| B8 | `cli`: Typer app, exit-code map, `--format json` envelope, `demo` command + seeded company | AC-10.1–10.4, AC-11.1–11.5 | B7 |
| B9 | `verify recompute` + snapshot digests + diff | AC-9.1–9.4 | B5, B8 |
| B10 | `agent`: registry v1.0.0 (8 tools), bounded loop, budget governor, OpenAI-compatible adapters (Ollama + Nebius), prompt versioning, run log | AC-7.1–7.9, AC-17.1–17.7 | B6, B7, B8 |
| B11 | `verify` v2: typed claim schema, field-level verification, claim classification, annotation closure | AC-6.7–6.9, AC-6.11, AC-18.1–18.7 | B6, B10 |
| B12 | `api` + `ui`: FastAPI routes, React SPA, six screens, token auth, loopback binding, Playwright E2E | AC-16.1–16.7, AC-19.1–19.4 | B8, B10, B11 |
| B13 | Static public demo site + CI validation + Pages publish | AC-11.6, AC-11.7, AC-20.1–20.6 | B9, B12 |
| B14 | Forecast, cash flow, scenarios, Excel round-trip, mix analysis | v0.3 criteria | B12 |
| B15 | Audit intelligence + read-only MCP server + MCP ingest | v0.4 criteria | B12 |
| B16 | Docs set (FINANCIAL-MODEL, CLI, UI, AI-POLICY, VERIFICATION, DEMO), packaging, release checklist | D1–D14 | B13 |

**Recommended first implementation task: B1** — the `domain` package with its property
tests. Everything downstream (kernel, verifier, snapshot digests) depends on those value
types, and the two invariants that fail most expensively later — money exactness and
digest stability across OS/Python — are cheapest to prove there.

---

## 18. Remaining risks and unresolved decisions

| # | Item | Status / treatment |
|---|---|
| R-1 | **Public branding (U-1)**, **licence review (U-2)** | Unresolved owner decisions; gate the first public tag, repository slug and package names. The working name is used freely; the architecture is name-agnostic. |
| R-2 | Residual bound: PRD states ≤1 (n=2), ≤1.5 (n=3); derived tight bound is `floor(n/2)` (n=3 → 1) | Implemented and enforced in v0.1: the residual is an integer count of minor units, so `floor(n/2)` is the proven maximum and is inside the PRD's upper bounds. The PRD's looser numbers remain published upper bounds; the owner may ratify the tighter wording in a later PRD revision. No check was relaxed. |
| R-3 | Materiality thresholds (U-9, U-10) | The PRD defaults (1% of absolute unfavourable variance; 10× trailing 12-month median) are configuration, not code constants, so they change without touching the kernel. |
| R-4 | Scenario semantics (U-12) | Schema impact is contained by storing a scenario as a labelled budget row set plus a `ScenarioSource` protocol; no schema rewrite when the decision lands. |
| R-5 | Provider roster (U-13); structured-output support varies | Ollama and Nebius are the reference pair; other OpenAI-compatible endpoints plug in unchanged. The adapter keeps a tool-call fallback and **drops** invalid output rather than sanitising it (PRD §8.3, item 5). |
| R-6 | Windows SQLite concurrency | WAL, busy timeout, single-writer access; writes serialised per workspace. A 100k-row CSV load test (NFR-8) is scheduled in B4. |
| R-7 | Prebuilt UI assets in the wheel | A stale `dist/` could ship; CI rebuilds the UI and fails if the committed artefact differs, and the source build is reproducible. |
| R-8 | Playwright browser downloads in CI | E2E runs on one OS to keep CI inside the NFR-9 budget; a Windows Playwright smoke job remains a stretch goal. |
| R-9 | Local-server attack surface | Mitigated by loopback binding, session token, `Host`/`Origin` checks and CORS-off; a dedicated security review of the local-server hardening is planned before v0.2 closes. |
| R-10 | Local model quality vs the ≥85 % grounded-claim rate (A-7) | If local models fall short, the report must state that local narration is draft-quality; the threshold will not be lowered to hide it. |
| R-11 | Assumptions A-1…A-5 | External validation participants and the spreadsheet baseline are unobtainable by design work; they gate the adoption milestone, not technical readiness. |

---

*End of FAOS-004. Every acceptance criterion, benchmark and test referenced here is
**not yet run**.*
