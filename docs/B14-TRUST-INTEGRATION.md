# B14/B15 follow-up — Trust Integration, Excel Round-Trip and Audit Review

Status: **checkpointed, not released.** The financial trust boundary is
coherent for the implemented families; FR-23/FR-24 are blocked/deferred and
FR-22/FR-25 remain deferred for owner scope decisions. No live provider was
called, no dependency was added and nothing was committed.

Baseline inspected: `43d252d` (`feat: add advanced FP&A analytics and
deterministic financial controls`), working tree clean at session start. The
previous session's 890-test / ruff / mypy baseline was not re-run as a whole;
targeted suites were executed (see §9).

---

## 1. Financial semantics confirmed (Checkpoint A)

- Aggregation is exact and window-bounded; a partial window publishes no
  subtotal. Monthly and window identities are distinct by construction.
- `kernel/scenario.py` previously compared **two datasets in one snapshot**.
  That is a valid actual-vs-budget/scenario view but it is not FR-20, which
  asks for two *model versions*. `compare_model_versions` now compares two
  snapshots and records both snapshot ids, state digests and model versions.
  The dataset comparison is unchanged and is not labelled a model-version
  comparison.
- Forecasts stay hypothetical: explicit base dataset/period, exact factors,
  separate identity and version; actuals are refused as a base.
- Mix keeps exact `rate + volume + mix + unexplained`; a non-exact weighted
  reference rate stays `unavailable / non_exact_weighted_rate` rather than
  forcing a rounded rate into an exact identity.

## 2. Advanced financial identity and persistence (Checkpoint B)

### 2.1 Window identity

`domain/windows.py` defines the only wire form of a window:

```
YYYY-MM              one month
YYYY-MM..YYYY-MM      contiguous, ascending, 1..120 months
```

`WindowType` (`ytd`, `qtd`, `rolling_3`, `rolling_6`, `rolling_12`) records how
the bounds were derived. The advanced metric identity includes the type, the
metric/margin, the window token and the comparison labels:

```
aggregate:pnl:<type>:<metric>:<start>..<end>:<actual>_vs_<comparison>[:suffix]
aggregate:margin:<type>:<kind>:<start>..<end>:<actual>_vs_<comparison>[:suffix]
```

A monthly P&L identity (`pnl:<kind>:<account>:<period>`) can never collide with
a window identity. A YTD claim cannot verify as a monthly or rolling claim.

### 2.2 Persistence

Schema v4 adds `advanced_window_result`, a **derived** artefact bound to one
verified `model_snapshot`. It stores the canonical economic content, the
snapshot/model version, the source digest and a result digest. It never
replaces a model cell and is append-only. A stored result is not authoritative
on its own; `app.advanced_results.verify_stored_window` recomputes it from the
snapshot inputs and compares identity, status, every value, the source digest
and the digest over the stored fields.

Existing v1–v3 snapshots keep their digests; the migration adds tables only.
Unsupported downgrades are still refused by the version gate.

## 3. Authenticated FactPack integration

`verify/advanced.py` builds advanced cells from the kernel snapshot with the
same `aggregate_metric` / `aggregate_margin` calls the API uses. Callers name a
snapshot and period, never a value. Supported families:

| Family | Cells | Verification |
|---|---|---|
| Monetary window | actual, comparison, variance, variance % | `verified` when identity, value and evidence match |
| Margin window | actual ratio, comparison ratio, difference | `verified` when identity, value and evidence match |
| Partial window | unavailable side with a reason | `unverifiable` (no value invented) |
| Unsupported comparison basis | refused with `FactPackError` | not exposed |

Mix, dataset-scenario and forecast results are **not** in the FactPack
vocabulary yet. They cannot receive verified status and are not exposed as
verifiable metrics.

`fact_pack_from_snapshot_with_advanced` augments the persisted monthly cells
with advanced cells for an explicit anchor period. Provenance remains
`snapshot_verified`, the recorded storage digest is unchanged, and every cell
stays bound to its source rows.

## 4. Independent verification and recomputation

- `recompute_metric_window` / `recompute_margin_window` rebuild a result from
  snapshot inputs and produce a canonical digest.
- The verifier accepts window claims without weakening: wrong amount, account,
  currency, unit, window, basis, direction, fabricated row evidence, monthly
  value presented as YTD, QTD presented as rolling, and partial windows are
  all `unsupported`/`unverifiable` as appropriate.
- Golden tests assert hand-derived values (e.g. YTD revenue `11,770.00 EUR`,
  variance `770.00 EUR`) against the kernel output.

Demonstrated: a correct YTD claim verifies; the same claim with a wrong amount,
a wrong window token, or a wrong comparison basis cannot verify.

## 5. Controlled advanced agent tool

The registry is now version `1.1.0` with a ninth tool, `get_window_summary`:

- typed request: one of `revenue`, `gross_profit`, `operating_result`,
  `gross_margin`, `operating_margin`; one of `ytd`, `qtd`, `rolling_3`,
  `rolling_6`, `rolling_12`;
- the window is anchored at the session's bound period (no arbitrary dates or
  unbounded windows);
- the tool refuses to return a value unless the exact fact cells exist in the
  authenticated pack;
- the response carries the exact metric identity and cell keys a claim must
  cite.

The agent still cannot write, resolve findings, switch workspace or exceed the
existing governor/budget ceilings.

Offline evaluation scenarios for windows were **not** added to the scored
evaluation dataset in this checkpoint (the dataset is monthly-fact based).
This is recorded as a limitation, not as a passed feature.

## 6. FR-19 Excel budget/variance round-trip (checkpoint C)

`report/budget_workbook.py`, openpyxl only:

**Export** writes `Metadata` plus `Budget & Variance`:

- account code/name/type, month, currency, actual, editable budget, variance,
  variance %, favourability, missing-value reason;
- exact canonical-decimal text columns beside every monetary value (Excel
  stores numbers as doubles; the text column is the machine-readable exact
  form);
- kernel window totals for revenue/gross profit/operating result — never a
  spreadsheet formula sum;
- frozen header, column widths, monetary/percentage formats, editable-cell
  fill, missing indicators (`n/a`), totals block.

**Import** validates the workbook schema/version, workspace, snapshot,
currency, reporting window, account identity, leaf-only editability,
duplicates, formulas/macros, archive size/expansion limits and minor-unit
precision. Text that could be interpreted as a formula is escaped on export
and refused on import. Calculated derived rows are ignored, never imported.

**Apply** converts the validated proposal to the documented monthly budget CSV
and imports it through the existing pipeline as a **new** budget batch. No
actual or calculated result is overwritten.

**Executed round-trip** (`tests/integration/api/test_budget_workbook.py`):

1. export a real demo snapshot for `2026-11`;
2. re-import unchanged → identical canonical actual/comparison/variance;
3. edit `REV-SUB` budget by `+100.00`, re-import;
4. operating-result comparison moves by exactly `+100.00`, variance by
   exactly `-100.00`;
5. the original snapshot digest still authenticates;
6. the new result is independently recomputed from its inputs.

Interfaces: CLI (`budget-export`, `budget-import`) and a tested round-trip.
API download/upload and the browser page were **not** added, so FR-19 is
**PARTIAL** at the product-interface level.

## 7. Audit evidence integrity and review (checkpoint D)

- Findings are persisted in `audit_run` / `audit_finding` (append-only,
  database triggers refuse update/delete). Re-recording an identical run is
  idempotent; different content under an existing id is refused.
- The evidence pack (v1.1.0) includes control definitions, exact results,
  bound evidence rows, review state and append-only review history. It states
  plainly that digests give content integrity, not authenticity, signature or
  external attestation, and that it is not a statutory audit file.
- Review states: `unreviewed`, `acknowledged`, `under_investigation`,
  `resolved`, `exception_remaining`; transitions are validated and terminal
  states cannot be silently reopened. A resolved review never converts a
  failed control into a passed one; the original classification is unchanged.
- Authorisation reuses the local API token / CLI access. The reviewer label is
  recorded as local and unauthenticated. Cross-workspace review is refused.
- API: persist a run, list findings with history, append a review, evidence
  pack with history. CLI: `audit persist`, `audit review`.
- Frontend: the Advanced page now exposes a review queue, finding detail,
  evidence rows, history and authorised review actions; demo mode still states
  that the local application is required.

## 8. FR-23/FR-24 — blocked and deferred

No MCP implementation was added. The `mcp` Python SDK is not installed in the
project environment, adding a dependency requires owner approval, and the
brief forbids implementing an unverified protocol from memory. FR-23 is
therefore **BLOCKED** and FR-24 (proposal ingestion) is **DEFERRED** with it.
No proprietary lookalike protocol was invented. Cash flow (FR-22) and
multi-entity/FX/statutory packs (FR-25) were not implemented, per the brief.

## 9. Executed validation (this session)

No full 890-test re-run was performed. Three targeted runs were executed, and
their counts are not summed:

- advanced/agent/audit targeted suite: **107 passed in 11.93 s**;
- integration API/data/schema/ledger suite: **151 passed in 54.87 s**;
- agent/evaluation/end-to-end/verify suite: **118 passed in 22.06 s**;
- `ruff check .`: **All checks passed**; `ruff format --check .`: **247 files
  already formatted**;
- `mypy src tests`: **Success: no issues found in 240 source files**;
- `npm test`: **9 passed**; `npx tsc -p tsconfig.json --noEmit`: **PASS**;
  `npm run build`: **PASS**; `npm run build:demo`: **PASS**;
- static fixture regenerated with `python -m finagentos public-demo --out
  demo_site/dist`; static bundle isolation tests **4 passed**.

Not run: live provider, MCP, Excel API/browser, browser screenshot of the new
review panel. No screenshot is claimed for this checkpoint.

## 10. Requirement-level acceptance matrix

| Item | Status | Evidence / limitation |
|---|---|---|
| FR-19 Excel round-trip | **PARTIAL** | CLI + tested round-trip; API/UI interfaces not added |
| FR-20 model-version comparison | **PARTIAL** | `compare_model_versions` + tests; not exposed via API/CLI/UI |
| FR-21 driver forecast | **PASS** | existing kernel/API/CLI/tests unchanged |
| FR-22 13-week cash flow | **DEFERRED** | owner scope decision; no cash inputs |
| FR-23 read-only MCP | **BLOCKED** | `mcp` SDK absent; dependency approval required |
| FR-24 MCP draft ingestion | **DEFERRED** | depends on FR-23; no write-capable MCP |
| FR-25 multi-entity/FX/statutory | **DEFERRED** | owner scope decision |
| FR-26 audit automation / evidence | **PARTIAL** | controls, persistence, evidence pack, review; unsigned/local-only |
| Advanced FactPack integration | **PASS** | amounts, variances, margins; mix/scenario/forecast excluded |
| Independent recomputation | **PASS** | window recompute + digest comparison + tamper tests |
| Controlled advanced agent tool | **PASS** | `get_window_summary`, registry 1.1.0, offline tests |
| Audit finding persistence | **PASS** | append-only tables + triggers + tests |
| Human review authorisation/history | **PASS** | token-guarded append-only transitions + cross-workspace refusal |
| Excel security | **PASS** | formula, macro, schema, duplicate, precision tests |
| Static demo compatibility | **PASS** | demo build + static isolation tests; features state local-only |

## 11. Remaining limitations and release blockers

1. Mix, dataset-scenario and forecast results are not verifiable FactPack
   families. Do not present them as verified numbers.
2. FR-20 model-version comparison has no API, CLI or UI surface.
3. FR-19 has no API/UI surface; only the CLI and the tested library workflow.
4. MCP is blocked; no proposal workflow exists.
5. Audit findings and window results are unsigned local SQLite artefacts; no
   external attestation, timestamp authority or statutory status.
6. The reviewer label is unauthenticated by design; the local token authorises
   the action.
7. Live-provider compatibility remains unverified.
8. Cross-platform CI, packaging/clean install, accessibility review, project
   naming, licensing, public repository preparation and GitHub Pages
   deployment remain B16 release-readiness work.
