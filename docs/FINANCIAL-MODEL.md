# FINANCIAL-MODEL.md — FinAgentOS financial domain rules

Status: B1 scope (financial domain layer) · Date: 6 December 2026
Upstream: FAOS-003 (`docs/PRD.md` §7) · FAOS-004 (`docs/ARCHITECTURE.md`)

This document is the source of truth for the rules the domain layer enforces.
It covers what milestone **B1** implements — money, currency, periods,
accounts, sign conventions, favourability, rounding, canonical
serialization and digests. Sections marked *pending* belong to later
milestones (B3 kernel, B4 ingest, B5 decomposition, B9 digests) and are
listed here only so the domain rules below have their context.

---

## 1. Money representation (PRD §7.1)

- Money is exact: `decimal.Decimal` (or integer minor units). **Binary
  floating point is prohibited in every money path.** `Money` rejects a
  `float` amount, and `NaN`/infinity are rejected on construction.
- Intermediate arithmetic runs under an explicit context
  (`finagentos.domain.context.MONEY_CONTEXT`): working precision **28
  significant digits**, rounding `ROUND_HALF_UP`, with `Inexact` **trapped**.
  An operation that would discard digits raises `PrecisionError` instead of
  rounding silently.
- Rounding happens **only at presentation and export boundaries**
  (PRD §7.4). Every comparison, decomposition and verification runs on
  unrounded `Decimal` values.
- A `Decimal` crosses a JSON boundary as a **canonical decimal string**,
  never as a JSON float.

### Currency and minor units

A currency is an ISO 4217 code plus its **minor-unit exponent** (the number
of decimal places its minor unit carries): EUR/USD/GBP = 2, JPY/CLP/ISK = 0,
KWD/BHD/OMR/TND/JOD/IQD/LYD = 3.

- `Money.to_minor_units()` converts exactly and raises `PrecisionError` when
  the amount is finer than the minor unit — it never rounds silently.
- `Money.from_minor_units()` is the exact inverse for any integer.
- The MVP supports exactly **one currency per workspace**. Mixing currencies
  in an operation raises `CurrencyMismatchError`; there is no implicit
  conversion and no FX revaluation in this layer.

### Precision validation

An amount may not carry more precision than its currency's minor unit unless
the caller explicitly asks for rounding at a boundary. `precision.py` answers
whether a value is exactly representable in minor units, and
`quantize_to_currency` performs the explicit half-up rounding.

---

## 2. Period and calendar model (PRD §7.2)

- The model is **monthly on standard calendar months**. A period key is
  `YYYY-MM` and is a stable identifier that sorts chronologically.
- 4-4-5 retail labelling is **out of scope** and is refused
  (`UnsupportedCalendarError`) rather than approximated (U-7).
- Period arithmetic is calendar-correct month arithmetic, never a 30-day
  timedelta.
- A **fiscal calendar** is defined by its start month (1–12) and always spans
  twelve months. The fiscal-year **label** names the calendar year in which
  the fiscal year *ends*: a fiscal year running July 2026 – June 2027 is
  `FY2027`. A January-start calendar therefore labels each period with its
  own year.

---

## 3. Chart of accounts and sign conventions (PRD §7.3)

The table below is reproduced verbatim from PRD §7.3 and is the **single
source of truth** for favourability. No other sign logic exists in the
codebase.

| Metric type | Variance > 0 means | Label when variance > 0 | Label when variance < 0 |
|---|---|---|---|
| Revenue / gross profit / **operating result** (profit-type metrics) | better than budget | Favourable | Unfavourable |
| Cost / COGS / opex (cost-type metrics) | worse than budget | Unfavourable | Favourable |

- Variance is always `actual - budget` on the natural sign of the metric.
- Favourability derives from the **metric type** (`account.sign_rule`), never
  from the raw sign. `SignRule.PROFIT_TYPE` and `SignRule.COST_TYPE` are the
  only two values, and `finagentos.domain.variance` is the only place where a
  variance becomes a label.
- A variance of exactly zero is **Neutral** and is excluded from
  favourable/unfavourable rankings.
- **Operating result is a profit-type metric**: a positive operating-result
  variance is Favourable (AC-3.6, contradiction X-1).
- Amounts are stored **signed by their economic direction**: revenue is
  positive and costs are positive in the account's own type, so the P&L
  derives revenue - COGS - Opex explicitly instead of summing a mixed-sign
  column.
- Account types: `REVENUE`, `COGS`, `GROSS_PROFIT` (derived), `OPEX` (with a
  category) and `OTHER` (with a required reason and an explicit sign rule).
  `TAX` and `DA` are excluded from the MVP P&L.

---

## 4. Rounding rules (PRD §7.4)

- **All rounding is half-up**, and half-up means *ties away from zero*
  (`decimal.ROUND_HALF_UP`, ISO 99534 `HalfUp`): `2.5 -> 3`, `-2.5 -> -3`.
  It is **not** banker's rounding: `2.5 -> 3`, not `2`.
- A value that rounds to zero is returned as **positive zero**; `-0.00` is
  never carried into an artefact.
- `rounding_remainder(value, exponent)` reports the discarded amount
  explicitly, so a rounding decision is always visible.

*B5 decomposition (implemented in `src/finagentos/kernel/decomposition.py`):*
the unrounded identity is `V = rate + volume + unexplained`, where
`unexplained` is the ledger-versus-driver difference and is never absorbed
into a component. Presentation adds a separate residual,
`R(V) - [R(rate) + R(volume) + R(unexplained)]`. Each of `n` independently
rounded components contributes at most half a minor unit of error, but the
residual is an integer count of minor units: `R(T) - sum(R(C_i))` equals
`e_T - sum(e_i)` and the tight integer bound is `floor(n/2)` minor units
(`1` for two or three components, `2` for four or five). This sits inside the
PRD §7.4 upper bounds (`<= 1` for two, `<= 1.5` for three); enforcing the
tighter proven bound turns a residual that only an arithmetic defect could
produce into a data-integrity error and is never published (AC-4.5).
Exhaustive fractional-grid and property tests cover positive, negative,
mixed-sign and exact half-up ties (R-2).

---

## 5. Canonical serialization and digests (PRD §7.7, NFR-3, NFR-13)

A **canonical decimal string** is: optional `-`, digits, optional fraction,
**no exponent**, **no trailing zeros**, with `-0` normalised to `0`
(`12.3400 -> "12.34"`, `1E+3 -> "1000"`, `-0.00 -> "0"`).

**Canonical JSON** is a pure function of the value:

- object keys are sorted by code point, so dictionary insertion order never
  changes the output;
- separators are fixed and the encoding is UTF-8 with LF line endings, so no
  platform or locale can leak into the bytes;
- `Decimal` serialises as its canonical decimal string; `float`, `set`,
  `NaN` and infinity are rejected — a binary float in a deterministic
  artefact is a defect, not a formatting choice.

A **digest** is the lowercase hexadecimal SHA-256 of the canonical UTF-8
bytes. Equivalent inputs — the same number written differently, the same
mapping written in another key order — produce the same digest.

*Pending (B9):* the model snapshot's `state_digest` over the kernel cells.

---

## 6. Test coverage of these rules (milestone B1)

| Rule | Where it is proved |
|---|---|
| Exact decimal money, no float drift (AC-1.2) | `tests/unit/test_money.py`, `tests/property/test_money_properties.py` |
| Currency mismatch rejected | `tests/unit/test_money.py` |
| NaN / infinity / invalid input rejected | `tests/unit/test_money.py` |
| Minor-unit conversion and round trip | `tests/unit/test_money.py`, `tests/property/test_money_properties.py` |
| Positive and negative amounts | `tests/unit/test_money.py`, `tests/property/test_money_properties.py` |
| Half-up boundaries, including negatives | `tests/unit/test_rounding.py`, `tests/property/test_money_properties.py` |
| Zero and negative-zero normalisation | `tests/unit/test_money.py`, `tests/unit/test_rounding.py`, `tests/unit/test_canonical_serialization.py` |
| Currency precision | `tests/unit/test_precision.py` |
| Month and year transitions | `tests/unit/test_periods.py` |
| Fiscal-year labelling | `tests/unit/test_periods.py` |
| Account classification | `tests/unit/test_accounts_and_variance.py` |
| Variance favourability in both directions | `tests/unit/test_accounts_and_variance.py` |
| Deterministic serialization | `tests/unit/test_canonical_serialization.py`, `tests/property/test_serialization_properties.py` |
| Stable digests across equivalent inputs | `tests/property/test_serialization_properties.py` |
| Domain dependency boundaries | `tests/architecture/test_domain_boundaries.py` |

## 7. Kernel rules (milestone B3)

The kernel (`src/finagentos/kernel/`) is the only producer of financial
numbers (AGENTS.md rule 8). It is a pure function layer over explicit,
in-memory input datasets: no clock, no network, no randomness. These rules
extend §1–§5 above; where they overlap, the rules above win.

### Datasets and explicit selection

- A **dataset** is one kind (`actual`, `budget`, `scenario`) under one label
  the caller chose. Labels are unique per snapshot. The kernel never
  silently combines actual, budget or scenario datasets (PRD §7.3): the
  actual dataset and the comparison basis are resolved by label, or by kind
  only when exactly one dataset of that kind exists — otherwise the caller
  must pass the explicit label (`AmbiguousDatasetError`).
- Import rows reference account ids; the storage adapter
  (`snapshot_from_reader`) translates them to account codes and normalises
  the storage kinds `actual`/`actuals`/`budget`/`scenario`. Rows whose
  status is not `accepted` are not computed.
- Every kernel row carries its lineage: the import batch id, the source row
  id and the source-file SHA-256. Every computed P&L and variance line
  carries the merged lineage of its inputs plus the model version.

### Integrity rules

- A duplicate `(account, period)` group **spanning several import batches
  inside one dataset** is refused (`AmbiguousDatasetError`): a superseded
  re-import must never be silently added to the batch it replaced. Within
  one batch, several rows for the same account and period are legitimate
  detail rows and are summed exactly, with every source row id preserved.
- Rows booked against a **derived** account are refused
  (`DataIntegrityError`): the kernel computes derived subtotals itself, and
  an entered derived value would double-count them.
- Mixed currencies are refused (`CurrencyConsistencyError`); the MVP
  supports exactly one currency per workspace.

### Articulation and missing data

- The P&L derives `Revenue - COGS = Gross Profit` and
  `Gross Profit - Opex = Operating Result` explicitly. The articulation
  residual (AC-3.1) is asserted exactly `0` on both sides — never a
  rounding artefact.
- A **derived subtotal is computed per side, only when all its inputs on
  that side are available**. A missing input makes that side unavailable
  (`None`, reason `missing_input`); missing data is never treated as a
  genuine zero, and a zero row is a genuine zero.
- A chart account with no rows on a side is missing data on that side
  (reason `no_rows`), not a zero.
- `OTHER` accounts are reported as informational lines and are excluded
  from the articulation and from the operating result (owner assumption).
- The operating-result line carries no account in the chart (the chart has
  no `OPERATING_RESULT` type); it is synthesised by the kernel with the
  profit-type sign rule (AC-3.6). A declared `GROSS_PROFIT` account is used
  for the gross-profit line when present, otherwise synthesised.

### Variance

- Variance is always `actual - budget` on the natural sign of the metric,
  with the comparison basis recorded explicitly on every line
  (`actual_vs_<label>`).
- A zero budget produces the absolute variance but **no** percentage
  (reason `zero_budget`): no division error, never a silently-reported 0 %
  (AC-3.3).
- **Percentage convention (owner assumption):** the percentage is
  `variance / abs(budget)`, so its sign always matches the sign of the
  absolute variance. The unrounded ratio is computed at the 28-digit
  working precision; `variance_pct_presented` rounds it half-up to four
  decimals (0.01 percentage points, inside the PRD §7.4 0.1 pp tolerance)
  — the presentation boundary only.
- A line with a missing side has no variance at all; the reason is
  `missing_actual`, `missing_<basis label>` or `missing_both`.

### Margins

- The kernel computes two margins: `gross margin = gross profit / revenue`
  and `operating margin = operating result / revenue`.  A margin is a
  **ratio** (`1 == 100 %`), never a percentage; a difference of two margins
  is a difference of ratios and becomes a *percentage-point* value only at
  the presentation boundary (`difference_presented`, half-up to four ratio
  decimals = 0.01 pp).
- **A margin is computed only when it is defined (owner assumption).**  The
  profit input of the side and the revenue of the side must both be
  available (`missing_input` otherwise — missing data is never a zero), and
  the revenue must be **strictly positive**: a zero revenue gives reason
  `zero_revenue` and a negative revenue gives reason `negative_revenue`.
  No margin is ever invented for an undefined ratio and no division error
  escapes.
- The difference `actual margin - budget margin` is Favourable when
  positive: margins are profit-type metrics (PRD §7.3).  Every margin line
  carries the merged lineage of its profit and revenue inputs, the
  comparison basis and the model version.

### Digests

- `state_digest(snapshot)` is the SHA-256 of the canonical JSON of the
  snapshot (accounts, datasets with their rows, actual label, comparison
  basis, currency, model version) and is invariant under input-order
  permutation (NFR-13).  A row's imported dimension values (e.g. cost
  centre, vendor) are included **only when present**; a dimension-free row
  serialises exactly as it did before dimensions travelled through the
  kernel, so existing digests are unchanged.  A snapshot that carries
  dimensions therefore has a digest that is sensitive to them: this is the
  only digest compatibility change relative to B5.2, and it affects only
  inputs whose `dimension_json` is non-empty.  Dimensions are evidence, not
  calculation inputs; they never change a financial value.

### Contribution ranking (milestone B5.2)

Implemented in `src/finagentos/kernel/contributions.py`.  A contribution is
one **leaf account's** signed impact on the selected line; a derived subtotal
is never a contribution row, so a parent total and its children cannot be
double-counted.

- **Signed impact.** A leaf selection uses its own `actual - budget`
  variance.  Gross profit uses `+revenue` and `-COGS`; the operating result
  uses `+revenue`, `-COGS` and `-OPEX`.  The natural account variance is kept
  in `variance` and the line impact in `signed_contribution`, so the sign is
  never lost.
- **Ranking.** Descending by absolute signed impact, then account id
  ascending, then source row id ascending (AC-5.3).  The row-id leg is the
  smallest evidence row id behind the account, which makes the order stable
  for account-level contributions.
- **Materiality.** The default is PRD U-9:
  `max(1 % of total absolute unfavourable variance, 1 minor unit)`.  The
  basis is the sum of absolute signed impacts of the contributions classified
  `unfavourable` by the selected line's sign rule.  A contribution is below
  the threshold only when its absolute unrounded impact is **strictly**
  smaller; equal to the threshold is material.  The threshold is returned
  with the ranking so a report can print it.  `materiality_rate` and an
  explicit `materiality_threshold` are caller arguments, not hidden policy.
- **Top-N and "other".** `top_n` keeps the largest material contributions;
  every below-threshold contribution and every material contribution beyond
  `top_n` is summed **unrounded** into one signed "other" row.  It is never
  dropped, and a zero "other" row is still emitted for reconciliation.
- **Reconciliation.** The kernel asserts
  `sum(signed contributions) == authoritative variance` before publishing.
  Presentation adds
  `R(total) = sum(R(contributions)) + R(other) + rounding_residual`; the
  residual uses the B5.1 `floor(n/2)` minor-unit bound and a breach is a
  `DataIntegrityError`.  Kernel contributions are exact minor-unit amounts,
  so the residual is normally zero.
- **Drill-through.** Every contribution carries its account, period, actual
  and comparison dataset labels, and the source rows (`row_id`, batch id,
  source SHA-256, amount).  Each evidence row also carries that source row's
  own imported dimension values (e.g. cost centre, vendor) as sorted
  `(name, value)` pairs; a dimension missing at import is absent rather than
  an empty string.  The ingest mapping binds each dimension name to its
  source column, and dimension values are stored as strings so a text
  identifier such as `00042` keeps its leading zeros.  `drill_through(ranking,
  contribution_id)` returns that evidence and never invents a row or a
  dimension value.
- **Explicit states.** Missing data returns status `missing_data` with the
  P&L reason and no rows; an exactly zero variance returns `zero_variance`
  with no ranking (PRD §7.3 excludes neutral lines); missing source rows keep
  the numeric contribution but report `evidence_status = "unavailable"`.
- The ranking carries no causal explanation.  It reports signed amounts and
  evidence only.

---

## 8. Test coverage of the kernel rules (milestone B3)

| Rule | Where it is proved |
|---|---|
| P&L articulation exactly 0 (AC-3.1) | `tests/golden/test_golden_pnl.py`, `tests/unit/test_kernel_pnl.py`, `tests/property/test_kernel_properties.py` |
| Golden fixture matches hand-computed values (AC-3.4) | `tests/golden/test_golden_pnl.py` |
| Sign-convention table, both directions (AC-3.2) | `tests/unit/test_kernel_variance.py`, `tests/property/test_kernel_properties.py` |
| Operating result is profit-type (AC-3.6) | `tests/golden/test_golden_pnl.py`, `tests/unit/test_kernel_variance.py` |
| Zero budget: no ratio, no error (AC-3.3) | `tests/unit/test_kernel_variance.py`, `tests/property/test_kernel_properties.py` |
| Missing data is not zero | `tests/unit/test_kernel_pnl.py` |
| Negative financial values | `tests/unit/test_kernel_pnl.py` |
| Currency consistency | `tests/unit/test_kernel_pnl.py` |
| Period isolation | `tests/unit/test_kernel_pnl.py` |
| Duplicate/superseded batches refused; explicit selection | `tests/unit/test_kernel_pnl.py`, `tests/integration/test_kernel_storage.py` |
| Derived accounts not double-counted | `tests/unit/test_kernel_pnl.py` |
| Input-order independence and deterministic digest | `tests/unit/test_kernel_pnl.py`, `tests/property/test_kernel_properties.py` |
| Kernel over the storage layer with lineage | `tests/integration/test_kernel_storage.py` |
| Margins: defined only for positive revenue; ratios unrounded | `tests/unit/test_kernel_margins.py` |
| Contribution ranking, signed impact and no parent double-count (AC-5.1) | `tests/unit/test_kernel_contributions.py`, `tests/golden/test_golden_contributions.py` |
| Deterministic order and account-id tie-break (AC-5.3) | `tests/golden/test_golden_contributions.py`, `tests/property/test_contribution_properties.py` |
| Materiality boundary and signed "other" (AC-5.4) | `tests/unit/test_kernel_contributions.py`, `tests/property/test_contribution_properties.py` |
| Drill-through account/period/dataset/source rows and dimension values (AC-5.2) | `tests/unit/test_kernel_contributions.py`, `tests/golden/test_golden_contributions.py`, `tests/integration/test_kernel_storage.py` |
| Missing data, zero variance and unavailable evidence | `tests/unit/test_kernel_contributions.py` |

---

*End of the B1+B3 financial rules. No acceptance criterion, benchmark or
test referenced above has been executed outside the test suite reported in
the milestone completion report.*
