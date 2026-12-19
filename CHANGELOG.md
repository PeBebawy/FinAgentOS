# Changelog

All notable changes to FinAgentOS. Versions follow semantic versioning; the
current line is a release candidate, not a published release.

## 1.0.0-rc.1 — Sprint 2 release candidate

### Added

- Typed answer kinds (`answer`, `partial_answer`, `clarification_required`,
  `unsupported_request`, `unavailable_value`, `resource_exhausted`,
  `provider_failure`) derived deterministically from the stop reason, sealed
  verdicts and coverage. A model can request a clarification or an unsupported
  response but can never upgrade a failure or downgrade a verified answer.
- Optional `response_kind` field in the model-facing structured answer
  (`answer`, `partial`, `clarification`, `unsupported`, `unavailable`).
- Normalized provider diagnostic subcategories: `invalid_json`,
  `truncated_output`, `empty_response`, `missing_structured_fields`,
  `invalid_claim_container`, `unsupported_tool_format`,
  `unexpected_finish_reason`, `response_too_large`, `unexpected_shape`,
  `transport_failure`. Persisted in the audit record and evaluation report.
- One bounded, tool-free repair turn for a malformed final structured answer.
  It is charged against the same model-call and token budgets, offers no
  tools, never converts an invalid claim into a verified one and is never
  repeated.
- Second deterministic synthetic workspace, **Nordvik Verkstad AB** (SEK,
  six months, eleven P&L accounts, zero budget, a missing actual value and a
  hostile source description), plus an isolated 20-case generalization
  acceptance suite with independently derived reference values.
- Dataset schema `2.1.0` for isolated acceptance suites (12–30 cases); the
  Northwind v2 benchmark remains exactly 30 cases at schema `2.0.0`.
- `scripts/build_demo.py`: a single clean-build sequence for the static demo.
- `docs/VERIFICATION.md`, `docs/SECURITY.md`, `docs/INSTALLATION.md`,
  `docs/MODEL-BENCHMARKS.md`, `docs/FINAL-SPRINT-2.md`, `CHANGELOG.md`.
- Regression tests for finalization repair, provider subcategories, typed
  answer kinds, multi-month coverage, the second workspace, the demo build
  order and packaging metadata.

### Changed

- `get_window_summary` documentation and the system prompt now direct any
  multi-month question (for example "the two months to November") to the
  window tool instead of hand-summed monthly values.
- A multi-month phrase is recognised as a window task in coverage, so the
  runtime no longer finalises after the first month's evidence as if the
  answer were complete.
- System prompt version `1.5.0`; coverage version `1.3.0`.
- `pyproject.toml` version `1.0.0rc1`, beta classifiers, SPDX-compatible
  license table, packaging documentation.
- Vite demo build no longer empties the output directory, so a bundle rebuild
  cannot delete the generated fixture.
- README rewritten for the release candidate.

### Fixed

- `MP-02`/`AU-01` class failures: a malformed structured final answer aborted
  the run with `E_PROVIDER_BAD_RESPONSE` and lost all other failures in one
  opaque code. It is now categorized, optionally repaired once and reported as
  a typed provider failure if repair does not succeed.
- `AU-02`-class failures: resource exhaustion could be reported as a generic
  run failure without a distinguishable kind. It is now `resource_exhausted`.
- `PT-03`-class failures: a two-month question was treated as a single monthly
  aggregate, and the model was nudged to finalise after one month.
- The static demo build-order defect where `vite build` deleted
  `demo_site/dist/data`.

### Preserved

- All historical evaluation artifacts under `artifacts/eval-v2/` are unchanged.
- The Northwind v2 dataset, its goldens and its scoring rules are unchanged.
- The independent verifier, trust boundary and write-path prohibition are
  unchanged. No verification rule was weakened.

## 0.2.0

- Local FastAPI service and React browser workspace.
- Offline agent demonstration, evaluation v1 dataset and CLI envelopes.
- Static public demo (B13) and portfolio documentation.

## 0.1.0

- Deterministic kernel, exact-decimal money, snapshots and recomputation.
- CSV/XLSX ingest with versioned mappings and data-quality reporting.
- Typed claims, fact packs, independent verifier, claim ledger and review.
- Management reports (HTML, Markdown, CSV) and the first synthetic demo.
