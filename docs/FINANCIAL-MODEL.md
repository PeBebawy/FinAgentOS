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

*Pending (B5):* the decomposition residual bound (`floor(n/2)` minor units)
and the data-integrity hard stop.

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

---

*End of the B1 financial-domain rules. No acceptance criterion, benchmark or
test referenced above has been executed outside the test suite reported in
the milestone completion report.*
