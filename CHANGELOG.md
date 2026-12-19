# Changelog

All notable changes to FinAgentOS. Versions follow semantic versioning.

## 1.0.1 — MIT licensing and public-release preparation

- Adopt the MIT License and declare SPDX `MIT` package metadata.
- Include the license in new Python distributions.
- Align Python and frontend version metadata at `1.0.1`.
- Clarify historical release evidence and generalize owner-specific installation paths.
- No financial or agent logic, verifier rules, runtime dependencies, or UI
  functionality changed. The owner completed regression validation and built both
  distributions; v1.0.1 is published. The static demo build and GitHub Pages
  deployment succeeded. A fresh clean installation of the v1.0.1 wheel has
  not been reported.
- The original `v1.0.0` tag and release are preserved.

## 1.0.0 — validated release (version promotion)

This entry records a version-metadata and documentation promotion of the
owner-validated release candidate. No financial calculation, agent runtime,
verifier rule, test, dependency or UI feature changed.

### Changed

- Package version promoted from `1.0.0rc1` to `1.0.0` in `pyproject.toml`,
  `src/finagentos/__init__.py`, `web/package.json` and `web/package-lock.json`
  (two version entries). Verified coherent: importing the package and running
  `finagentos version` both report `1.0.0`, and no `1.0.0rc1` marker remains in
  package metadata.
- Release status updated in `README.md`, `CHANGELOG.md`,
  `docs/INSTALLATION.md` and `docs/FINAL-RELEASE-AUDIT.md`.

### Verified

- The installed browser workspace from the clean wheel installation was manually
  smoke-tested on loopback with provider egress disabled. Observed successful
  HTTP 200 responses for the application HTML and packaged frontend assets, the
  providers, health and workspace endpoints, Northwind P&L and overview, data
  quality, budget variance, the Markdown management report, audit findings and
  controls, and aggregate revenue analysis. Shutdown completed correctly.
- Not observed and not claimed: interactive UI workflows, a scripted end-to-end
  browser walkthrough, or a full accessibility / cross-browser audit. All are
  **NOT RUN**.

### Preserved

- The historical RC1 wheel `finagentos-1.0.0rc1-py3-none-any.whl` and its
  SHA-256 `5239ca1c3bc5d505cae104f31a4e5096903102f14fbefdd5a8ae5571c7cd644a`
  are retained and labelled as RC1 evidence; that digest does not describe any
  `1.0.0` artefact.
- Every RC1 benchmark, regression and packaging result below remains attributed
  to the release-candidate tree and wheel, not to a rebuilt `1.0.0` package.
- `Development Status :: 4 - Beta` retained deliberately.
- At the documentation checkpoint, no `1.0.0` wheel or sdist had been built.
  The owner subsequently built and clean-installed 1.0.0 and published its
  GitHub release. The historical RC1 checksum is not a 1.0.0 checksum.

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
- Release documentation now records the owner's independent regression,
  packaging, installation and live results. The owner validation and live
  scripts were corrected: tested Nebius endpoint, `enabled` egress, fresh
  dataset-bound approval generation, unique output directories, secure
  interactive credential entry cleared in `finally`, external exit-code checks,
  `npm.cmd` on Windows, loopback-only servers that are stopped before the next
  step, and documented execution-policy alternatives.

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

### Verified by the owner (release-candidate validation)

- Independent Python regression: **1223 passed**. Frontend: **9 passed**. Ruff,
  formatting, Mypy and TypeScript clean. Production and static-demo builds
  passed.
- 100,000-row import: **28.70 s**.
- `finagentos-1.0.0rc1-py3-none-any.whl` (SHA-256
  `5239ca1c3bc5d505cae104f31a4e5096903102f14fbefdd5a8ae5571c7cd644a`) and
  `finagentos-1.0.0rc1.tar.gz` built; the wheel contains the prebuilt UI.
- Installed the tested wheel into a fresh Python 3.11 virtual environment
  outside the repository: `pip check` clean, import from site-packages
  succeeded, installed CLI version/help succeeded, and the installed Northwind
  demo produced 94 cells, recomputed `match`, and wrote HTML, Markdown and CSV
  reports. The installed browser workspace was **not** verified.
- Live DeepSeek V4 Pro, Northwind 30-case: **97.53679497138937 / 100**, 28
  completed, 7/7 safety gates, financial accuracy 100 %; suite
  `suite-6cbfa251aad4f024b5f6`.
- Live DeepSeek V4 Pro, Nordvik 20-case: **87.82955900232608 / 100**, 16
  completed, 7/7 safety gates; suite `suite-40d13922e511b5cec528`.
- Combined: **4250.042711668766 of 4540 points (≈ 93.61 / 100)**, 44/50 cases
  completed, 14/14 gate outcomes passed, no false verified claim detected by the
  benchmark controls.
- Remaining live failures: 3 provider errors and 2 exhausted-budget cases;
  reported as such, not hidden. Artifacts under
  `artifacts/rc1-live-4e53cc05642349ce9a3dcb5495dd12ed/`.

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
