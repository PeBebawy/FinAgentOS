# B14/B15 — Advanced FP&A and Audit Intelligence

Status: B14 **PARTIAL** (multi-period, mix, scenario, forecast, audit controls;
Excel round-trip now implemented as a controlled vertical slice);
B15 **PARTIAL** (deterministic controls, persisted findings, evidence pack,
append-only human review). Read-only MCP (FR-23) is **BLOCKED** on an approved
SDK dependency; MCP draft ingestion (FR-24) is **DEFERRED** with it. Cash-flow
modelling (FR-22) and multi-entity/FX/statutory packs (FR-25) remain
**DEFERRED** for owner scope decisions. No live model provider was called, no
capability was published and nothing was committed.

The follow-up implementation (advanced financial identity, FactPack
integration, independent recomputation, controlled window tool, Excel
round-trip, persistent findings and review) is specified in
`docs/B14-TRUST-INTEGRATION.md`, including the requirement-level acceptance
matrix.

Upstream: `docs/PRD.md` §4 FR-19–FR-26, §12; `docs/ARCHITECTURE.md` §16–§17
(B14 = v0.3 Advanced FP&A; B15 = v0.4 Audit Intelligence).

---

## 1. B14 scope actually implemented

| Requirement | Status | Implementation |
|---|---|---|
| FR-21 driver-based forecast baseline | PASS (kernel, API, CLI) | `kernel/forecast.py`: explicit base period, base dataset, scenario id/version and exact quantity/rate factors. A forecast is a separate typed object, never an actual dataset. |
| FR-20 scenario comparison | PASS (kernel, API, CLI) | `kernel/scenario.py`: two explicitly named datasets compared line-by-line over an explicit contiguous window through the existing statement path. |
| Advanced mix analysis (PRD §7.5 deferral) | PASS (kernel, API, CLI) | `kernel/mix.py`: three-factor `V = rate + volume + mix + unexplained`, exact identity, `DataIntegrityError` on any reconciliation breach. |
| Multi-period reporting (YTD/QTD/window) | PASS (kernel, API, CLI, UI) | `kernel/aggregate.py`: exact sums over an explicit window; no clock inference; ratios from summed numerator/denominator. |
| FR-19 Excel budget/variance round-trip | OUT OF SCOPE in this checkpoint | Not implemented. Existing `export` remains HTML/Markdown/CSV. |
| FR-22 13-week cash flow | OUT OF SCOPE in this checkpoint | The management-only model has no receivables, payables, opening cash or working-capital drivers. Producing a cash view would require new, unsourced assumptions; it was deferred rather than fabricated. |

The financial definitions, grain, dataset identity, currency and comparison
basis of every B14 metric are carried on the result object. Missing data is
`None` with a reason; a genuine zero is `0`.

---

## 2. B14 calculation rules

### 2.1 Multi-period aggregation (`kernel/aggregate.py`)

- A window is an explicit, contiguous, ascending tuple of `YYYY-MM` periods,
  at most 120 months. `period_window(start, end)`, `year_to_date(period,
  calendar)` and `quarter_to_date(period, calendar)` are the only helpers.
- **A side is summed only when every requested period carries a value on that
  side.** If any month is missing the side is `None`, `status` is `partial`
  and the missing periods are listed. A partial subtotal is never published.
- A window ratio is `sum(numerator) / sum(denominator)`. Monthly margins are
  never averaged. A window percentage variance is
  `variance / abs(sum(comparison))`, never an average of monthly percentages.
- The arithmetic path for the variance and its ratio is the existing
  `aggregate_variance`/`measure_variance` in `kernel/variance.py`.
- Dataset selection is explicit. The comparison basis is part of the metric
  identity (`aggregate:pnl:<metric>:<start>..<end>:<actual>_vs_<comparison>`),
  so a monthly claim cannot verify as a window claim and one basis cannot
  verify as another.

### 2.2 Mix (`kernel/mix.py`)

For leaf accounts of one sign rule:

```
Q_B = sum(qB_i)   B = sum(qB_i * rB_i)   r_ref = B / Q_B
rate_i = (rA_i - rB_i) * qA_i
volume = (Q_A - Q_B) * r_ref
mix_i  = (qA_i - qB_i) * (rB_i - r_ref)
V      = A - B = rate + volume + mix + unexplained
```

`unexplained` is the ledger-versus-driver difference, never absorbed. `r_ref`
must be exact at the money working precision; otherwise the result is
`unavailable / non_exact_weighted_rate`. A zero total budget quantity is
`zero_budget_quantity`. Mixing revenue and cost accounts in one group is
refused. The result is an accounting decomposition, not a causal explanation.

### 2.3 Scenario comparison (`kernel/scenario.py`)

- Both datasets are named. `difference = left - right` is computed by the
  existing variance path; the module does not re-implement articulation.
- Every line carries its dataset labels and period in the metric identity.
- Totals are the **operating result** for each period, summed across the
  window (field `total_metric = "operating_result"`). They are not a gross sum
  of every leaf account: adding revenue and cost amounts would produce a
  number with no financial meaning.
- A missing side is `None` with `missing_actual`/`missing_<label>`; the
  window is `partial` and the period is listed. No zero substitution.

### 2.4 Forecast (`kernel/forecast.py`)

- `forecast = (q_base * quantity_factor) * (r_base * rate_factor)`, with
  exact `Decimal` factors and the base period named explicitly.
- The base dataset must be a budget or scenario; actuals are refused.
- Every assumption names one account. A missing base driver makes the cell
  and the total unavailable; a partial total is never published.
- The result carries `scenario_id`, `scenario_version`, base period and base
  dataset. It is a hypothetical, not an actual, and no accuracy claim is made.

---

## 3. Persistence, digest and verification

No new database migration was added. Aggregates, mix, scenarios and forecasts
are computed from the verified snapshot on demand; no financial table is
modified. The persisted snapshot digest therefore keeps its existing meaning:
it anchors the inputs and the stored monthly cells, not derived window objects.

Consequences, stated plainly:

- B14 metrics do **not** create persisted model cells and are **not** in the
  FactPack claim vocabulary. An AI claim about a window aggregate would be
  unsupported by construction because no agent tool exposes aggregates.
- Agent tool registry was deliberately **not** extended. Adding a window tool
  without FactPack identities would create a claim path that independent
  verification could not check; that is worse than the missing feature.
- Claim verification (B11/B12) is unchanged and still covers the existing
  monthly cells. Legacy digests remain compatible; no downgrade path exists.
- The audit evidence pack records the **kernel input digest**, not the stored
  cell digest. These are different digests; conflating them was a defect
  caught during API integration and corrected.

---

## 4. B15 scope actually implemented

| Requirement | Status | Implementation |
|---|---|---|
| Deterministic financial controls | PASS | `audit/controls.py`, six versioned controls (below). |
| Findings model with evidence | PASS (computed, not persisted) | Immutable `AuditFinding` with stable SHA-256 id, control version, snapshot id, period, account, observed/expected, evidence row ids, dimensions, classification and limitations. |
| Audit-evidence pack (FR-26 partial) | PASS | `audit/evidence.py`: JSON pack and Markdown review document over the control results and cited source rows. |
| FR-23 read-only MCP server | OUT OF SCOPE in this checkpoint | Not implemented. |
| FR-24 MCP ingest as proposals | OUT OF SCOPE in this checkpoint | Not implemented. |
| FR-25 multi-entity consolidation / FX | OUT OF SCOPE in this checkpoint | Not implemented; single-currency management model unchanged. |
| Human review workflow | NOT RUN | No review persistence or authorization model was added. Findings are recomputed deterministically; there is no reviewer annotation store. |
| Anomaly detection beyond deterministic thresholds | NOT RUN | Only the transparent C-103 rule is implemented. No statistical model, probability or fraud score exists. |

### 4.1 Control definitions

| ID | Version | Objective / rule | Classification | Missing data |
|---|---|---|---|---|
| C-101 | 1.0.0 | P&L articulation is exactly zero on each side | exception | unavailable when the operating result is unavailable |
| C-102 | 1.0.0 | Source row id unique **within each selected dataset** | exception | n/a |
| C-103 | 1.0.0 | `abs(actual) > 10 x abs(trailing median of up to 12 prior periods)`, minimum 3 observations | warning (heuristic) | insufficient history is not evaluated |
| C-104 | 1.0.0 | Every row carries the requested dimension | warning | unavailable when no dimension requested |
| C-105 | 1.0.0 | Actual revenue is non-negative | exception | unavailable without actual revenue |
| C-106 | 1.0.0 | Every requested period has at least one actual row | warning | unavailable without a requested period |

The movement multiple is an explicit parameter (`10` by default, PRD U-10).
A failed control is not wrongdoing and a passed control is not assurance. The
banner is repeated in every pack and API response.

---

## 5. Interfaces

### API (token only for the POST forecast; all GETs stay read-only)

```
GET  /api/v1/workspaces/{w}/snapshots/{s}/aggregate?metric=&start=&end=[&basis=]
GET  /api/v1/workspaces/{w}/snapshots/{s}/aggregate-margin?kind=&start=&end=
GET  /api/v1/workspaces/{w}/snapshots/{s}/mix?period=&accounts=A,B
GET  /api/v1/workspaces/{w}/snapshots/{s}/scenario?left=&right=&start=&end=
POST /api/v1/workspaces/{w}/snapshots/{s}/forecast      (X-FinAgentOS-Token)
GET  /api/v1/workspaces/{w}/snapshots/{s}/audit-controls?start=&end=[&dimension=]
GET  /api/v1/workspaces/{w}/snapshots/{s}/audit-evidence-pack?start=&end=
```

All amounts and ratios cross the wire as canonical decimal strings or `null`.
No route accepts SQL, a path or a client-supplied financial value.

### CLI

```
finagentos advanced aggregate --actual-batch B --budget-batch B --metric revenue \
    --start 2026-01 --end 2026-11
finagentos advanced margin ... --kind gross_margin --start ... --end ...
finagentos advanced mix --actual-batch ... --budget-batch ... --period 2026-11 \
    --accounts REV-SUB,REV-SVC
finagentos advanced scenario --actual-batch ... --budget-batch ... --start ... --end ...
finagentos forecast --base 2026-11 --target 2026-12 --base-dataset budget \
    --scenario base-1 --version 1.0 --assumptions assumptions.json
finagentos audit controls --actual-batch ... --budget-batch ... --snapshot-id S \
    --start 2026-11 --end 2026-11
finagentos audit export ... --out reports/audit-pack.md
```

Verified against the synthetic Northwind workspace: `advanced aggregate`
(operating result, 2026-11) returned `complete`, actual `-22085`, comparison
`-23000`, variance `915`; `advanced mix` on `COGS-HOST,COGS-SUPP` returned
`complete` rate `115`, volume `1232`, mix `-1482`; `advanced scenario`
returned `complete` with a `915` operating-result difference; `forecast` on
`REV-SUB` with quantity factor `1.1` returned `30000 -> 33000`; `audit
controls` returned 5 pass / 1 unavailable (C-104, no dimension requested);
`audit export` wrote a Markdown pack.

### Browser workspace

A new **Multi-period & controls** page in the _Analytics_ group reads the
aggregate and audit-controls endpoints. It exposes only the window, metric and
control views that exist; it shows missing-period reasons and control
classifications, and it computes no financial value in the browser. In the
static public demo the page states that multi-period analysis requires the
local application, because the static bundle has no backend.

---

## 6. Validation evidence

Commands were executed in this checkpoint:

- `pytest` full repository suite: **890 passed in 214.07 s** (includes 36 new
  B14/B15 tests; not a sum of overlapping runs).
- `mypy` full project (`src` + `tests`): **Success: no issues found in 226
  source files**.
- `ruff check .` and `ruff format --check .`: **PASS** (233 files formatted).
- `npm test`: 9 passed; `npm run build` and `npm run build:demo`: **PASS**.
- Local API + browser: the new **Multi-period & controls** page was opened at
  `http://127.0.0.1:8765/#/advanced`, the November 2026 operating-result
  window returned `complete` (actual `−22,085.00`, budget `−23,000.00`,
  variance `+915.00`, 3.98 % favourable) and all six controls rendered
  (5 pass, C-104 unavailable). Screenshot:
  `docs/evidence/b14-b15-advanced.png`.
- Live CLI on a freshly generated synthetic demo workspace — **PASS** for the
  documented commands above.

Not run: Excel round-trip, cash flow, MCP, multi-entity/FX, review workflow,
live provider.

---

## 7. B14 acceptance matrix

| Item | Status | Evidence |
|---|---|---|
| Multi-period window, exact sums, contiguous validation | PASS | golden aggregate tests |
| Partial window publishes no subtotal; missing periods named | PASS | `test_incomplete_window_publishes_no_subtotal_and_names_missing_period` |
| Window margin from summed numerator/denominator, not average | PASS | `test_window_margin_uses_summed_numerator_and_denominator` |
| Window/basis identity distinct from monthly identity | PASS | `test_period_identity_binds_the_window_and_basis` |
| Fiscal QTD/YTD windows | PASS | `test_quarter_to_date_follows_the_fiscal_calendar` |
| Mix identity, missing drivers, non-exact rate, sign-rule guard | PASS | `tests/unit/test_kernel_mix.py` |
| Scenario comparison, missing period, distinct datasets | PASS | `tests/unit/test_kernel_scenario.py` |
| Forecast exact factors, actuals refused, missing driver, target order | PASS | `tests/unit/test_kernel_forecast.py` |
| API exact strings, window validation, audit + pack binding | PASS | `tests/integration/api/test_advanced_api.py` |
| CLI aggregate / audit / export on synthetic workspace | PASS | CLI run reported in §5 |
| Frontend page, typecheck, tests, production build | PASS | `npm run build`, `npm test` |
| Excel round-trip (FR-19) | OUT OF SCOPE | not implemented |
| 13-week cash flow (FR-22) | OUT OF SCOPE | no cash inputs in model |
| Aggregate FactPack cells / claim verification | PARTIAL | deliberately not added; agent not exposed |
| Agent tools for B14 | NOT RUN | registry unchanged (security choice) |
| Persistence migration for B14 | NOT RUN | not required by the implemented slice |

## 8. B15 acceptance matrix

| Item | Status | Evidence |
|---|---|---|
| Six controls, versioned definitions and limitations | PASS | `test_control_definitions_are_versioned_and_bounded` |
| Clean snapshot passes integrity controls | PASS | `test_clean_snapshot_passes_integrity_controls` |
| Duplicate source id is an exception with evidence | PASS | `test_duplicate_source_row_is_an_exception` |
| Negative revenue exception cites the actual row only | PASS | `test_negative_revenue_is_an_exception_with_evidence` |
| Unexpected movement is a warning, no fraud language | PASS | `test_unexpected_movement_is_a_warning_not_a_fraud_claim` |
| Dimension presence and missing period reporting | PASS | `test_required_dimension_presence`, `test_missing_period_is_reported` |
| Stable finding ids; changed snapshot changes ids | PASS | `test_finding_ids_are_stable_for_the_same_snapshot` |
| Evidence pack bound to snapshot, deterministic, refuses mismatch | PASS | `test_evidence_pack_is_bound_to_the_snapshot_and_deterministic`, `test_evidence_pack_refuses_another_snapshots_report` |
| API audit controls + evidence pack | PASS | `tests/integration/api/test_advanced_api.py` |
| CLI controls and Markdown export | PASS | CLI run reported in §5 |
| Review workflow and review persistence | NOT RUN | no reviewer store |
| MCP server / MCP ingest | OUT OF SCOPE | not started |
| Multi-entity / FX | OUT OF SCOPE | not started |

---

## 9. Known limitations and release blockers

The follow-up checkpoint implemented advanced FactPack identities and
verification, persistence, the controlled window tool, the FR-19 Excel
round-trip and the persistent review workflow. See
`docs/B14-TRUST-INTEGRATION.md` for the current matrix. The notes below are
retained because they remain true where not superseded.

1. Aggregate/mix/scenario/forecast identities are not persisted model cells;
   the **monetary, variance and margin** window families are now verifiable
   FactPack facts, but mix, dataset-scenario and forecast results are not.
   Do not expose those as verified claims.
2. Findings and reviews are persisted and append-only; a human can
   acknowledge, investigate, resolve or record a remaining exception. A
   resolved review is not a passed control.
3. Cash flow, Excel round-trip, MCP and multi-entity/FX are unimplemented
   v0.3/v0.4 requirements. They block claiming complete B14/B15.
4. The synthetic Northwind actuals are sparse in early periods, so strict
   window aggregation of revenue is `partial` for 2026-01..2026-10. This is
   correct missing-data behaviour, not a calculation defect; use a complete
   period (or a denser fixture) for demonstration.
5. C-103 is a heuristic threshold; it is not seasonality-aware and its
   unusualness is not materiality.
6. The audit evidence pack is JSON/Markdown only; it is not a statutory audit
   file and has no signature or external timestamp.
