---
name: finagentos-financial-testing
description: Test finance with independent numerical oracles.
version: 1.0.0
---

# Financial testing

## When to use
Use for financial calculations, imports, persistence, verification, regressions and milestone acceptance.

## Procedure
1. Inspect AGENTS.md, relevant acceptance criteria, current implementation and existing tests. Identify each invariant, its oracle, its input domain and failure behavior. Use the existing test-driven-development skill for implementation workflow if helpful.
2. Write small hand-derived golden cases before implementation. Record inputs, units, formulas, expected exact values, presentation rounding and evidence. Never generate golden expectations using the function under test. An independently authored spreadsheet or simple reference calculation may be used, with its assumptions documented.
3. Cover zero, missing, negative values, signed half-up ties, precision limits, currency mismatch, month boundaries, negative/zero budgets, duplicate or superseded batches, lineage and input-order invariance as relevant. For persistence, inject failures at transaction, file and recovery boundaries; test rollback and explicit error states.
4. Use Hypothesis for meaningful properties: exact arithmetic in valid ranges, canonical round trips, P&L articulation, decomposition reconciliation, deterministic digests and idempotence. Generate representative valid and invalid domains; avoid vacuous properties. Report actual example counts only when supported by the run, not simply max_examples times test count. Do not mistake domain tests for full-pipeline benchmarks.
5. Add adversarial verifier cases when in scope: correct number with wrong currency/period/account/unit/basis/direction, forged evidence, missing lineage, unsupported statements and policy refusal. Test positive controls as well as negative cases.
6. Run targeted tests first. On Windows use the existing project .venv/Scripts/python.exe for pytest, ruff check, ruff format --check and mypy. Preserve existing tests; if an expectation changes, document independent justification. Use actual collection counts and reconcile report totals.
7. Map results to acceptance criteria: PASS only for fully exercised criteria, PARTIAL for incomplete coverage, FAIL for executed failures, NOT RUN for unexecuted checks. Separate local results from cross-platform CI, independent review and external benchmarks.

## Pitfalls
- Test count is not coverage, correctness or a security guarantee. Never weaken assertions, hide skipped tests or fabricate a successful run.
- Keep tests bounded and reproducible; separate expensive benchmarks and browser suites from fast regression checks.
- Do not use production or confidential employer data, live API keys or unapproved hosted calls in tests.

## Verification
Return actual commands, exit codes, test counts, failures, acceptance mapping and remaining coverage gaps. Follow AGENTS.md stopping rules and leave Git changes for owner review.
