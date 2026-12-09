# FinAgentOS CLI (v0.1)

The CLI is a thin, non-interactive front end over the application services.
It contains no financial arithmetic: every number is copied from kernel or
report output. It uses only the Python standard library (`argparse`).

## Global options

| Option | Meaning |
|---|---|
| `--workspace PATH` | Workspace directory. Falls back to `FINAGENTOS_WORKSPACE`. |
| `--format text\|json` | Human-readable text (default) or the JSON envelope. |
| `--actor NAME` | Change-log actor (default `cli`). |
| `--now ISO-8601` | Caller-supplied timestamp; the CLI never reads the clock for a financial artefact. |

The JSON envelope is:

```json
{"schema_version": "1.0.0", "command": "variance", "data": { ... }}
```

Errors use `{"error": {"code", "message", "detail"}}` with the same envelope
schema version. Money crosses the wire as a decimal string, never a float.

## Exit codes (AC-10.2)

| Code | Meaning |
|---|---|
| `0` | Success. |
| `1` | Validation, integrity or import failure; a non-matching recomputation. |
| `2` | Verification failure: `--strict` and at least one claim is unsupported or unverifiable. |
| `3` | Input or usage error (missing workspace, bad path, wrong mapping kind). |
| `4` | Unexpected internal error. |

## Commands

### Workspace

```
finagentos workspace create --path DIR --chart FILE
finagentos workspace list [--root DIR]
finagentos workspace show
finagentos workspace validate [--model-version VERSION]
```

`workspace create` requires a versioned chart JSON (`schema_version` `1.0.0`)
declaring the name, currency, fiscal-year start month, model version, periods
and typed accounts. It refuses a non-empty directory.

`workspace validate` checks the schema version, an optional expected model
version and every stored snapshot artefact; it exits `1` on a finding.

### Imports

```
finagentos actuals --file CSV|XLSX --mapping FILE [--batch-id ID]
finagentos budget  --file CSV|XLSX --mapping FILE [--batch-id ID]
finagentos validate --batch ID
```

The mapping's `kind` must match the command (`actual` or `budget`). Blocked
imports commit nothing and exit `1`. The default batch id is
`<kind>-<source sha256 prefix>`; re-importing the same source and mapping is
refused rather than duplicated.

### Compute and inspect

```
finagentos compute --period YYYY-MM --actual-batch ID --budget-batch ID
                   [--snapshot-id ID] [--actual-label LABEL]
                   [--comparison-basis LABEL] [--contribution-account CODE]
finagentos pnl           --period YYYY-MM --actual-batch ID --budget-batch ID
finagentos variance      --period YYYY-MM --actual-batch ID --budget-batch ID
finagentos data-quality  --period YYYY-MM --actual-batch ID --budget-batch ID
finagentos drivers ranking --period ... --account operating_result [--materiality AMOUNT]
finagentos drivers decomposition --period ... --account CODE
finagentos drivers rows --period ... --account CODE --contribution ID
```

`compute` persists a snapshot and prints its id, storage digest, kernel
digest, input digest and cell count. Re-running an identical selection
reuses the same snapshot; reusing an explicit id with different content is a
validation failure.

### Verification and review

```
finagentos verify claims --snapshot ID --input claims.json [--strict] [--record]
finagentos verify recompute --snapshot ID
finagentos review annotate --claim ID --reason TEXT [--reviewer NAME]
finagentos review reject   --claim ID --reason TEXT [--reviewer NAME]
```

`claims.json` is one claim object or a list. Verification always uses a fact
pack built from the persisted snapshot; a caller-built pack is not accepted.
`--strict` exits `2` if any claim is unsupported or unverifiable. `--record`
appends the verdicts to the durable ledger when every payload is schema-valid.

### Controlled live provider (owner-authorised only)

```
finagentos agent-live --path DIR --snapshot ID [--period YYYY-MM]
                      --question TEXT --confirm-live
finagentos agent-live ... --dry-run
```

`--dry-run` validates the selected provider, model, endpoint host, egress
posture, resource limits and the bound financial context (snapshot id, period,
currency, digest) **without contacting any endpoint**: it constructs no
adapter, opens no socket and never prints a credential value. It reports only
whether the credential variable is present.

Live execution is disabled unless `FINAGENTOS_LIVE_PROVIDER`,
`FINAGENTOS_LIVE_MODEL` and (for a hosted endpoint)
`FINAGENTOS_LIVE_EGRESS=enabled` plus `FINAGENTOS_API_KEY` are set. Without
`--confirm-live` it exits `3` (`E_LIVE_CONFIRMATION`); a malformed or
unapproved configuration exits `3` (`E_LIVE_CONFIGURATION`). Limits are the
documented 8 model calls, 20 tool calls, 32,000 tokens and 120 seconds, and may
only be tightened through `FINAGENTOS_LIVE_MAX_*`. See
`docs/LIVE-PROVIDER-TEST-PROTOCOL.md`. The browser API never enables live
execution.

`review` appends to `claim_review`; it can produce only `human_annotated` or
`rejected`, never `verified`.

`verify recompute` classifications:

| Status | Meaning |
|---|---|
| `match` | Recomputed canonical state equals the persisted digest. |
| `incompatible_model_version` | Snapshot model version differs from the workspace; no comparison is attempted. |
| `missing_source_evidence` | The snapshot or a selected batch/row no longer exists. |
| `changed_input_data` | Rows, chart, drivers, selection or model version changed. |
| `modified_persisted_results` | Inputs unchanged; the database cells differ. |
| `invalid_snapshot_artifact` | A snapshot file is missing, malformed or has the wrong digest. |
| `unsupported_recomputation` | The manifest does not record the selected inputs. |

Exit `0` only for `match`; every other classification exits `1`.

### Export

```
finagentos export --period YYYY-MM --snapshot ID \
                  --actual-batch ID --budget-batch ID \
                  --export-format html|markdown|csv --out DIR [--title TEXT]
```

`--export-format` selects the artifact; `--format json` selects the JSON
envelope. This is the one documented place where the global output flag and a
command flag cannot share the name `--format`.

CSV writes three documented tables: `variance.csv`, `claim-ledger.csv` and
`data-quality.csv`. HTML and Markdown render the same immutable report model.

### Demo and version

```
finagentos demo [--workspace DIR]
finagentos agent-demo [--path DIR] [--format json]
finagentos version
finagentos --version
```

`demo` runs the complete deterministic workflow in a fresh directory and is
the recommended first command on a clean checkout. `agent-demo` runs the
offline B10 agent demonstration: seven analyst questions answered by a
scripted fake provider (explicitly labelled simulated), with controlled tool
calls, independent claim verification, budget consumption and audit run ids.
It creates the workspace with the standard demo when `--path` does not yet
hold one. `--version` prints the installed package version; `version` emits
the JSON envelope with the package, schema and verification versions.

See `docs/AGENT.md` for the runtime, registry, provider and privacy
documentation and `docs/B10-ACCEPTANCE.md` for the acceptance matrix.

### AI evaluation (offline by default)

```
finagentos eval dataset [--dataset PATH]
finagentos eval offline [--dataset PATH] [--path DIR] [--out DIR]
```

`eval dataset` validates the versioned question set and prints its digest.
`eval offline` builds a fresh synthetic demo workspace and runs the dataset
against deterministic *fixtures* (an honest baseline and an adversarial
subject) to exercise the scoring and verification path. It never contacts a
model; the stored documents record `mode: offline-fixture` and
`live_model_executed: false`. See `docs/AI-EVALUATION.md`.

### Advanced FP&A and audit controls (B14/B15)

All commands read an explicitly selected actual and budget batch; no command
writes a financial value or modifies a snapshot.

```
finagentos advanced aggregate --actual-batch B --budget-batch B --metric revenue \
    --start 2026-01 --end 2026-11 [--basis LABEL] [--format json]
finagentos advanced margin --actual-batch B --budget-batch B \
    --kind gross_margin|operating_margin --start 2026-01 --end 2026-11
finagentos advanced mix --actual-batch B --budget-batch B --period 2026-11 \
    --accounts REV-SUB,REV-SVC
finagentos advanced scenario --actual-batch B --budget-batch B \
    --start 2026-01 --end 2026-11 [--left-label actual] [--right-label budget]
finagentos forecast --actual-batch B --budget-batch B --base 2026-11 \
    --target 2026-12 --base-dataset budget --scenario base-1 --version 1.0 \
    --assumptions assumptions.json
finagentos audit controls --actual-batch B --budget-batch B --snapshot-id S \
    --start 2026-11 --end 2026-11 [--dimension cost_centre]
finagentos audit export ... --out reports/audit-pack.md
finagentos audit persist --actual-batch B --budget-batch B --snapshot-id S \
    --start 2026-11 --end 2026-11 [--dimension cost_centre]
finagentos audit review --workspace W --finding ID \
    --decision acknowledged|under_investigation|resolved|exception_remaining \
    --reason "documented explanation" --reviewer controller
finagentos budget-export --workspace W --snapshot-id S \
    --start 2026-11 --end 2026-11 --out budget.xlsx
finagentos budget-import --workspace W --snapshot-id S --file budget.xlsx \
    --start 2026-11 --end 2026-11 \
    [--mapping mappings/budget_csv_1.0.0.json] [--batch-id ID] [--csv-out FILE]
```

A window that lacks any requested period is reported `partial` with the missing
periods listed; no subtotal is printed. A forecast assumption file is a JSON
list of `{"account": "...", "quantity_factor": "1.10", "rate_factor": "1.00"}`.
Audit findings are deterministic reproductions, not assurance opinions; see
`docs/B14-B15-ADVANCED-FPA-AUDIT.md`.

`audit persist` writes the immutable finding set (append-only). `audit review`
appends a human action; it never changes the control outcome and is refused
across workspaces or for an invalid transition. `budget-export` writes the
FR-19 workbook; `budget-import` validates it and imports the proposed budget
rows through the normal pipeline as a new budget dataset. Neither command
overwrites an actual or a historical snapshot.

### Static public demo (B13)
```
finagentos public-demo [--out demo_site/dist] [--periods 2026-10,2026-11]
```

Generates the precomputed fixture (`data/demo-fixture.json`) and the
downloadable synthetic reports from the deterministic kernel. No network, no
credentials and no model. Re-running it on the same source produces
byte-identical output. See `docs/B13-PUBLIC-DEMO.md`.

## Determinism

Every financial artefact is deterministic: the same inputs produce the same
snapshot id, digest, report numbers and CSV values. The only caller-supplied
timestamps are change-log and manifest fields; no wall clock enters a
computed financial value. Report narrative is generated from controlled
templates; no AI provider is called. A 100-run integration test rebuilds the
kernel snapshot from its source rows on every iteration and compares the P&L,
variance, margins, contributions, decompositions, trusted fact-pack digest and
stored-cell digest; all 100 states are identical.
