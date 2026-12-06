---
name: finagentos-financial-engineering
description: Implement exact, traceable financial models.
version: 1.0.0
---

# Financial engineering

## When to use
Use for domain, storage, P&L, imports, variance, drivers, forecasting, cash flow and scenarios within the assigned milestone.

## Procedure
1. Read AGENTS.md and the relevant sections of docs/PRD.md, docs/ARCHITECTURE.md and docs/FINANCIAL-MODEL.md if present. Inspect current types, interfaces and tests. The approved requirements govern; report contradictions rather than silently choosing a new financial policy.
2. Define input grain, entity, currency, period, dataset role, unit, sign, comparison basis and source lineage before implementing a calculation. Select actual/budget/scenario batches explicitly; reject ambiguous active versions and derived-account double counting. Distinguish missing data from zero.
3. Reuse domain Money, Decimal contexts, canonical serialization and kernel interfaces. Reject binary floats at authoritative boundaries, non-finite values, mixed currencies, invalid precision and SQLite integer overflow. Preserve exact intermediate values; round only at documented boundaries. Test negative ties and canonical zero. Do not silently coerce invalid input.
4. Under the existing positive-cost convention, gross profit = revenue - COGS; operating result = gross profit - operating expenses (respect the approved treatment of other accounts). Absolute variance = actual - budget. Positive profit variance is favourable; positive cost variance is unfavourable; zero is neutral. Follow the PRD for percentage denominators and zero/negative budgets; never invent a value for an undefined ratio. Margin uses the relevant profit / revenue when defined. Keep ratio and percentage-point units distinct.
5. For approved two-factor decomposition, with actual/budget quantity qA/qB and rate rA/rB, rate = (rA-rB)*qA and volume = (qA-qB)*rB. Reconcile against the exact total and report unexplained differences separately. For n independently rounded components with exact sum T, residual = R(T)-sum(R(C_i)); derive bounds for the implemented tie rule and test signed ties rather than assuming an unproven formula. Do not implement mix before its milestone.
6. Record source rows, batch/mapping versions, calculation identity and canonical snapshot digest for derived cells. Keep computation deterministic and centralized in the kernel; UI, CLI, report and AI consume the same authoritative values.
7. Use synthetic fixtures with hand-calculated expectations. Run targeted tests, then applicable full checks. Use finagentos-financial-testing when designing nontrivial regression cases.

## Pitfalls
- Storage checksums prove consistency, not truth of source data. Select the intended source versions; never sum all historical imports blindly.
- Preserve atomicity and recovery when writing SQLite and filesystem artefacts; never claim cross-resource crash atomicity from a SQL transaction alone.
- Fiscal-year labels currently use the ending year; confirm against the project's documented convention before changing it.
- Do not silently expand scope into GAAP reporting, tax, investment advice or enterprise features.

## Verification
Report formulas, assumptions, tests and actual outputs, lineage coverage, known gaps and changed files. Stop on repeated failures per AGENTS.md. Do not commit or publish.
