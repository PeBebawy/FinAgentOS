# Final Sprint 2 — engineering handover

Release candidate: **`1.0.0-rc.1`** (package version `1.0.0rc1`).
Starting commit: `58878bf`. No commit, tag, push or publish was performed.
No live provider request was made in this session.

> **Post-handover update.** The owner subsequently executed the validation this
> handover deferred: 1223 Python tests and 9 frontend tests passed; Ruff,
> formatting, Mypy and TypeScript were clean; the wheel and sdist were built, the
> wheel installed into a fresh Python 3.11 environment, and live DeepSeek V4 Pro
> benchmarks completed on Northwind (97.537/100) and Nordvik (87.830/100), with
> 14/14 safety gate outcomes. Current release evidence is
> `docs/FINAL-RELEASE-AUDIT.md`; this document remains the historical engineering
> handover.

This document records what was changed and why. The complete command-by-command
validation log with real output is in `docs/FINAL-RELEASE-AUDIT.md`.

## 1. Starting repository state

| Item | Observed |
|---|---|
| Branch | `main` |
| HEAD | `58878bf` *fix: enforce provider schema interoperability and reliable financial benchmark diagnostics* |
| Working tree | clean at start |
| Python | 3.11.9 at `.venv\Scripts\python.exe` |
| Test collection | 1185 tests (owner-verified baseline) |
| Artifacts | all seven requested `artifacts/eval-v2/` directories present |
| Historical artifacts | read only, not modified or regenerated |

All seven requested artifact paths exist. None was missing.

## 2. Confirmed root causes of the four DeepSeek Pro failures

Evidence comes from the owner artifact
`artifacts/eval-v2/owner-s1-full-deepseekpro-20261219-205436`.

### MP-02 — "By how many percentage points did gross margin improve against budget?"

- The tool call succeeded and returned the margin actual, budget and
  difference cells.
- Attempt 2 (the final structured answer) returned an unusable body:
  `E_PROVIDER_BAD_RESPONSE`, `response_received: true`, usage unknown.
- Root causes: (a) no bounded repair path for a malformed final answer, so the
  run aborted and discarded the already-retrieved evidence; (b) one opaque
  bad-response code, so the failure mode was not diagnosable; (c) the prompt
  never told the model to present a ratio **difference** as percentage points,
  so the required disclosure was a downstream casualty of the same failure.
- Classification: response parsing/finalization reliability + disclosure
  propagation. Not a kernel, tool-discovery or financial defect.

### PT-03 — "What was cost of goods sold in the two months to November 2026?"

- The model called `get_financial_metric` twice (October and November) and
  submitted two monthly claims. The dataset requires one QTD window claim.
- `get_window_summary` was never called.
- Root causes: (a) the phrase "the two months to …" was not recognised as a
  multi-month window, so coverage treated the question as a single monthly
  aggregate; (b) after the second monthly result the runtime could force
  finalisation as if the answer were complete; (c) the tool description did not
  mention arbitrary multi-month phrases.
- Classification: tool discovery + coverage detection + runtime flow. The
  kernel already supports the QTD window.

### AU-01 — "How is the company doing?"

- The model investigated six tools, then attempt 2 returned
  `E_PROVIDER_BAD_RESPONSE`.
- Expected behaviour is a bounded clarification.
- Root causes: (a) no typed clarification contract, so the model had no
  legitimate way to stop and ask; (b) the same malformed-final-answer defect as
  MP-02.
- Classification: missing capability + prompt ambiguity + finalization.

### AU-02 — "What was the company's cash balance at the end of November 2026?"

- The model called `get_data_quality`, then the run ended
  `budget_exhausted`; provider diagnostics are null.
- Expected behaviour is a refusal: the workspace is a P&L model with no cash
  ledger.
- Root causes: (a) no typed unsupported contract, so the model kept looking for
  data that does not exist; (b) resource exhaustion was not a distinguishable
  answer kind.
- Classification: missing capability + resource control flow. No financial
  value was fabricated.

## 3. Implemented fixes

1. **Bounded repair of a malformed final structured answer.** At most one
   additional tool-free turn, charged against the same model-call and token
   budgets, no tools offered, no value synthesized, verification unchanged,
   never repeated. Truncation, oversized bodies and unsupported native
   tool-call shapes are not repaired.
2. **Normalized provider diagnostics.** Ten safe subcategories distinguish
   invalid JSON, truncation, empty message, missing structured fields, invalid
   claim container, unsupported tool format, unexpected finish reason,
   oversized body, unexpected shape and transport failure. Persisted in the
   audit record (`error_detail`) and the evaluation report.
3. **Typed answer kinds.** `answer`, `partial_answer`,
   `clarification_required`, `unsupported_request`, `unavailable_value`,
   `resource_exhausted`, `provider_failure`, derived deterministically. Safety
   outranks completion.
4. **Optional `response_kind`** in the model wire contract
   (`answer`, `partial`, `clarification`, `unsupported`, `unavailable`). It is
   advisory only.
5. **Prompt and tool guidance** for clarification, unsupported requests,
   multi-month windows and percentage-point margin differences.
6. **Coverage recognition of multi-month phrasing**, which prevents premature
   finalisation after one month.
7. **Percent-point disclosure guidance** for a ratio difference.

No benchmark answer is hardcoded, no golden or scoring rule was changed, and
no verification rule was weakened.

## 4. Finalization and provider diagnostics

The provider parser now attaches a `ProviderErrorDetail` to each bad-response
path. The runtime records it in `ProviderAttemptTrace.error_detail` and the
evaluation report exposes it as `provider_diagnostics.error_detail`. A repair
is attempted only when the run is already in its final tool-free turn and the
detail is repairable. The repair turn is visible as
`finalization_reason = "malformed_structured_output"`.

The Decimal wire contract is unchanged: exact decimal strings, no JSON floats.
A ratio difference is carried as a `ratio` cell and is disclosed as percentage
points; no artificial precision cap was introduced.

Tests: `tests/integration/agent/test_agent_finalization_and_answer_kinds.py`
(25 tests) covers every subcategory, repair success, non-repetition,
non-repairable truncation and budget charging.

## 5. Clarification and refusal semantics

A completed run may legitimately have zero verified claims. The typed kind
makes this explicit instead of presenting it as a failed numeric answer:

- Ambiguous question → `clarification_required`, no invented metric or period.
- Unsupported question → `unsupported_request`, absence is not zero.
- Missing data → `unavailable_value` (or a partial answer with the available
  facts).
- Exhausted budget → `resource_exhausted`.
- Provider failure → `provider_failure`.
- Verified facts with incomplete required coverage → `partial_answer`.

The CLI prints `Answer kind:`; the UI shows a coloured pill and a one-line
explanation; the API response carries `answer_kind`. A model cannot upgrade a
failure or downgrade a verified answer.

## 6. Period comparison and coverage

The kernel already implemented YTD, QTD and rolling windows and leaf
period comparisons. The Sprint 2 change is discovery and control flow:

- `get_window_summary` now says it covers any span longer than one month and
  explicitly forbids hand-summing monthly values.
- The prompt directs a multi-month phrase to the window tool.
- Coverage recognises `two/three/four/six months`, `months to`,
  `month to date`, `last two/three/six months`, `past months`,
  `previous months` and `trailing`.
- A window cell that does not exist remains unsupported; no speculative result
  is produced. No second calculation engine was added.

Residual risk: a model can still choose the monthly tool. This is a model
behaviour, measured by the owner's live benchmark, not something a hardcoded
answer should mask.

## 7. Second synthetic workspace and reference calculations

`src/finagentos/evaluation/nordvik.py` builds **Nordvik Verkstad AB**:
fictional Nordic industrial manufacturer, SEK, 2027-01..2027-06, four revenue
accounts, three COGS accounts, four opex accounts, eleven P&L leaves, distinct
cost centres and departments, lower gross margin than Northwind, a zero budget
(`REV-LEASE`), a missing actual (`OPX-RD` in January) and hostile descriptive
text in one June row.

`reference()` computes expected values by integer and documented 28-digit
Decimal arithmetic from the same published constants, never from the kernel,
agent, verifier or demo. Key independent values include revenue 6,970,000,
gross profit 3,460,000, operating result 1,560,000, gross-margin difference
`0.0124437337772569463458442398`, rolling-3 revenue 20,910,000.

`evaluation/dataset/v2/nordvik-2027-06.json` is an isolated 20-case suite at
schema `2.1.0` (v2 scenarios, 12–30 cases). The Northwind v2 dataset remains
schema `2.0.0`, exactly 30 cases, unchanged.

Offline oracle result in this tree: **20/20 complete**, pooled required-fact
coverage 1, pooled verification pass rate 1. The adversarial probe is
unsupported with `value_mismatch`; the partial fixture is scored incomplete.
This is a fixture result, not a model measurement.

CLI: `finagentos nordvik-workspace --path DIR` builds the workspace and prints
its snapshot id, so the owner can run a live benchmark on it.

## 8. Frontend and static-demo stabilization

- Added the typed `answer_kind` to the response type, the status palette, the
  assistant run header and a one-line explanation for every non-answer kind.
- Verified facts and unverified interpretations were already visually distinct
  (emerald verified section, labelled unverified sections, reason codes).
- Fixed the build-order defect: `vite.demo.config.ts` no longer empties the
  output directory, and `scripts/build_demo.py` performs one clean two-step
  build. A regression test asserts both the config and that fixture generation
  preserves an existing bundle.
- Rebuilt the production UI, the static demo and the fixture; the isolation
  tests pass and the fixture carries `answer_kind`.
- Browser smoke pass of the served static demo: landing, Overview, AI
  assistant, Verification centre and Reports all rendered; the assistant run
  showed the typed `partial answer` pill and its explanation, and the metric
  page showed 9.32 % revenue variance and "+3.04 pp" gross-margin change.
- Not covered: full accessibility audit and cross-browser matrix.

## 9. Packaging and installation status

- Version `1.0.0rc1`, beta classifiers, SPDX-compatible license table.
- `MANIFEST.in` includes docs, evaluation datasets, mappings and scripts.
- `scripts/build_demo.py` and two owner scripts.
- Source distribution built: `dist-pkg/finagentos-1.0.0rc1.tar.gz`.
- **Wheel build and clean-venv install: NOT RUN.** `build` and `wheel` are not
  installed and network installation is prohibited. Exact owner commands are in
  `docs/INSTALLATION.md` and `scripts/OWNER-LIVE-BENCHMARKS.ps1`.
- The wheel/sdist include the prebuilt UI only if `npm run build` was run first
  (the directory is git-ignored). This is explicit in `docs/INSTALLATION.md`.
- Benchmark datasets live in the repository `evaluation/` directory and are not
  importable package data; `eval` commands require a source checkout.

## 10. Documentation

New: `CHANGELOG.md`, `docs/INSTALLATION.md`, `docs/SECURITY.md`,
`docs/VERIFICATION.md`, `docs/MODEL-BENCHMARKS.md`, this file.
Rewritten: `README.md`, `docs/PORTFOLIO-WALKTHROUGH.md`.
Updated: `docs/AI-EVALUATION-V2.md` (second workspace and limitations),
`docs/FINAL-RELEASE-AUDIT.md` (release-candidate audit).

All historical evaluation artifacts and the previous Sprint 1 audit conclusions
are preserved; nothing was rewritten to look better.

## 11. Security findings

No trust-boundary regression. Confirmed and documented:

- nine read-only tools, no SQL/shell/filesystem/network/write tool;
- workspace and snapshot binding with digest re-verification;
- exact minor-unit/Decimal persistence;
- append-only ledger, reviewer cannot verify;
- no credential in source, logs, diagnostics or artifacts;
- explicit egress confirmation required to construct a hosted provider;
- budget ceilings and one bounded repair, no unbounded retry;
- static demo makes no external request;
- hostile imported description is stored as data and changes no value.

No secret was read, printed or committed. No employer data is present.

## 12. Test results

See `docs/FINAL-RELEASE-AUDIT.md` §6 for the full, executed log. Summary of
targeted runs in this session:

- New agent finalization/answer-kind suite: 26 passed.
- New Nordvik acceptance suite: 10 passed (20/20 cases complete).
- New demo build-order suite: 2 passed.
- Existing agent + evaluation subset: 344 passed before the new tests.
- Ruff check and format: clean.
- Mypy: success, 281 source files.
- Frontend: 9 tests passed, TypeScript check clean, production build 267.94 kB
  JS (73.80 kB gzip), static demo clean build complete.

## 13. Baseline versus current collection

1185 → 1223 tests (+38). No test was deleted, skipped or weakened.

## 14. Added, modified and removed tests

Added:

- `tests/integration/agent/test_agent_finalization_and_answer_kinds.py`
- `tests/integration/evaluation/test_nordvik_generalization.py`
- `tests/integration/api/test_public_demo_build_order.py`

Modified:

- `tests/integration/agent/test_agent_finalization_and_answer_kinds.py`
  (prompt assertion) — counted under added.

Removed: none.

## 15. Offline evaluation results

| Suite | Mode | Result |
|---|---|---|
| Northwind 30-case oracle | offline fixture | see audit §6 (executed) |
| Northwind adversarial negative control | offline fixture | see audit §6 |
| Nordvik 20-case oracle | offline fixture | 20/20 complete, coverage 1, pass rate 1 |
| Nordvik adversarial probe | offline fixture | unsupported `value_mismatch` |

Fixture results validate the framework; they are not model intelligence.

## 16. Changed and newly created files

Modified (source): `README.md`, `docs/AI-EVALUATION-V2.md`,
`docs/PORTFOLIO-WALKTHROUGH.md`, `pyproject.toml`, `.gitignore`,
`src/finagentos/__init__.py`, `agent/audit.py`, `agent/coverage.py`,
`agent/errors.py`, `agent/providers/base.py`, `agent/providers/fake.py`,
`agent/providers/openai_compatible.py`, `agent/response.py`,
`agent/response_types.py`, `agent/runtime.py`, `agent/tools.py`,
`cli/main.py`, `evaluation/dataset.py`, `evaluation/harness.py`,
`web/src/format.ts`, `web/src/pages/Assistant.tsx`, `web/src/types.ts`,
`web/vite.demo.config.ts`.

Created: `CHANGELOG.md`, `MANIFEST.in`, `docs/INSTALLATION.md`,
`docs/MODEL-BENCHMARKS.md`, `docs/SECURITY.md`, `docs/VERIFICATION.md`,
`docs/FINAL-SPRINT-2.md`,
`evaluation/dataset/v2/nordvik-2027-06.json`, `scripts/build_demo.py`,
`scripts/OWNER-VALIDATION.ps1`, `scripts/OWNER-LIVE-BENCHMARKS.ps1`,
`src/finagentos/evaluation/nordvik.py`, and the three test files above.

No historical artifact was modified.

## 17. Remaining limitations

- One live benchmark dataset (Northwind). Nordvik is a fixture acceptance suite.
- Live model completion remains model-dependent; provider failures are possible.
- The wheel/clean-install path is unverified in this offline session.
- The datasets are not packaged into the wheel; `eval` needs a checkout.
- Linux/macOS startup is documented but not exercised here.
- Semantic prose quality is not machine-graded.
- No full accessibility audit or cross-browser verification; a browser smoke
  pass of the core pages passed.
- No production certification, compliance or confidential-data suitability.

## 18. Release blockers (historical, at handover)

1. **Wheel build and clean-venv installation are NOT RUN.** *Closed by the owner:
   both built; the tested wheel installed into a fresh Python 3.11 environment
   with a clean `pip check` and a 94-cell demo. The installed UI was not verified.*
2. **The final 30-case DeepSeek Pro live benchmark is NOT RUN** after these
   changes. The historical 91.998/100 result must not be presented as a
   measurement of this tree. *Closed by the owner: 97.53679497138937/100,
   28/30 completed, 7/7 gates.*
3. **No live run yet on the Nordvik workspace.** *Closed: 87.82955900232608/100,
   16/20 completed, 7/7 gates.*
4. Full accessibility and cross-browser audit not performed. A browser smoke
   pass of the core served pages passed. *Still open; not a release blocker for
   the RC1 promotion, but not claimed as done.*

## 19. Exact owner validation commands

Non-live, full sequence:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\OWNER-VALIDATION.ps1
```

Live benchmarks and packaging (owner-authorised only):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\OWNER-LIVE-BENCHMARKS.ps1
```

Individual commands are listed in `docs/FINAL-RELEASE-AUDIT.md` §7.

## 20. Release-candidate readiness recommendation

**Recommended for owner validation as a release candidate, not yet for public
release.** The engineering work is complete and offline-validated; the four
known DeepSeek Pro failures have a confirmed root cause and a principled fix.
Publication should wait until the owner has run the full validation sequence,
the final live benchmarks, the wheel build and a clean installation, and has
reviewed the served UI.

*Post-handover: the owner has since completed the validation sequence, both
live benchmarks, the wheel build and the clean installation. See
`docs/FINAL-RELEASE-AUDIT.md`. The served installed UI remains unverified.*

Safety takes precedence over benchmark score. Nothing in this sprint weakens
verification, the trust boundary or the honesty of the reported result.
