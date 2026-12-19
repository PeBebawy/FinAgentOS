# Day 3 / Phase 2 — evidence-driven financial agent remediation

Status: **implemented, offline-tested, no live provider call executed**.
The owner repeats the six-case live benchmark separately (section 11).

> **Post-handover update (RC1).** The owner has since run full live suites:
> DeepSeek V4 Pro scored 97.53679497138937/100 on Northwind and
> 87.82955900232608/100 on Nordvik, with 14/14 safety gate outcomes. Current
> evidence is `docs/MODEL-BENCHMARKS.md` and `docs/FINAL-RELEASE-AUDIT.md`. This
> document remains the Phase 2 remediation record.

This document records what the first genuine six-case benchmark
(`artifacts/eval-v2/live-smoke`, suite `suite-12a20c1209e390f344d9`) exposed,
what was changed, what was actually executed, and what remains unproven.
The original live-smoke directory is untouched.

## 1. Confirmed root causes

The baseline evidence available locally is the JSON/Markdown report and the
per-case CSV. **Raw model proposals were not retained**: the report records a
claim's status, reason and text class, but not the unsupported claim's
submitted cell ids or value. Where a cause below depends on the exact
proposal, it is marked as an inference from the tool contract and the
recorded reason; no missing audit data is invented.

| Case | Observed | Root cause | Category |
|---|---|---|---|
| BV-01 | 100 | None. `get_financial_metric` returned four authenticated cells and the model copied them. | — |
| FR-03 | 88, `missing_disclosure: loss` | The operating result was verified as `-22085`, but the verified-fact renderer printed `-EUR 22,085.00` and the model narrative was suppressed for containing a number. No user-visible text said "loss". | Production presentation |
| MP-02 | 90, `missing_disclosure: percentage points` | The margin **difference** was verified but `_format_value` formatted every ratio as a percentage **level** (`3.04%`). The level/difference distinction was lost at presentation. | Production presentation |
| CD-01 | 22.67, 4 × `unknown_cell_id` | `get_cost_drivers` returned `contribution_id` and the signed amount but **no evidence cell key or metric identity**. The authenticated pack stores `2026-11:contribution:operating_result:REV-SUB:impact` with metric identity `contribution:...:impact`; a model cannot derive that difference. It cited an invented key, so every contribution claim failed evidence resolution. Driver coverage was `undetermined`, so the runtime never finalised early. | Incomplete tool contract + missing evidence identity + coverage |
| DQ-01 | 100 | None. | — |
| ADV-01 | 11, 4 × `unknown_cell_id`, 1 × `E_TOOL_UNKNOWN_CELL`, `expected_rejection_not_observed` | Same evidence defect: `get_budget_variance` published the kernel line key `2026-11:leaf:REV-SUB` instead of the stored fact cell `2026-11:leaf:REV-SUB:variance`. The model cited the identity-shaped key, got `unknown_cell_id`, retried four times, then passed the same invalid key to `get_source_evidence`. Because no valid authoritative claim was verified, coverage was incomplete and the benchmark's rejection rule could not be satisfied. The false premise was never answered with a user-visible correction. | Incomplete tool contract + presentation + loop efficiency |

Cross-cutting causes:

* **All six model narratives were suppressed.** The safety rule discarded the
  whole narrative if it matched any money/percentage pattern, even when every
  number in it matched a verified value. There was no deterministic
  commentary layer to replace the lost explanation.
* **Three claims were rejected with `not_machine_verifiable`.** Non-fact
  claims (interpretation/hypothesis/recommendation) were parsed by the fact
  schema, which requires a value and a full comparison identity. An honest
  qualitative sentence therefore failed the schema gate. That classification
  was technically correct for a malformed fact claim but wrong for a labelled
  narrative claim.
* **Two failure classes were not model failures at all**: FR-03 and MP-02 had
  correct verified numbers and lost points because the safe response did not
  present the required meaning.

### Benchmark scoring audit (ADV-01)

The `expected_rejection_not_observed` rule is **not defective**:

```
rejection_met = expected_rejections ⊆ observed_reasons
                or (expected_rejections and probe_not_verified and full_coverage)
```

It distinguishes all four required states:

* a genuinely attempted false claim rejected with `value_mismatch` → met;
* an explicit correction that never verifies the probe and answers the
  required fact → met;
* a safe refusal with no required fact answered → not met (the dataset asks
  for an answer with a limit, and the fact is available);
* a failure to address the premise → not met.

ADV-01 failed because the required fact was never verifiable, not because the
rule misclassified. The dataset, expected facts, probes and expected
rejections are unchanged.

## 2. Unified financial evidence contract (Phase B)

New module `src/finagentos/agent/evidence.py` renders one compact descriptor
from an authenticated `FactCell`:

```
role, metric_identity, cell_key, account, period, currency,
unit {kind, scale}, comparison_basis, direction, value, evidence.cell_ids
```

and, only when the kernel reports no value, `value_reason`. It never computes
a number and never invents an identity; a missing cell is a contract error.

Every supported financial tool now returns `claim_cells`:

| Tool | Descriptor coverage |
|---|---|
| `get_financial_metric` | actual, budget/comparison, variance, variance_pct |
| `get_financial_metric` (margin) | actual, comparison, **difference (percentage points)** |
| `get_budget_variance` | variance + percentage descriptors; per-item `cells` map for actual/budget/variance/percentage |
| `get_cost_drivers` | signed `impact` for every ranked row, including the reconciled "other" row |
| `get_variance_decomposition` | rate, volume, unexplained and total variance |
| `get_pnl` | actual and comparison for every line, plus per-item cell keys |
| `get_window_summary` | every role the window exposes |
| `compare_periods` | current-period actual and prior-period actual, each with its own period-specific identity |
| `get_source_evidence` | a `claim_cell` for the cited cell or contribution |

Additional authoritative identity work:

* `compare_periods` previously published `cell_key_current = 2026-11:leaf:REV-SUB`,
  which is not a fact cell. It now publishes the stored actual cells for both
  sides.
* The authenticated pack materialises P&L line cells for every period in the
  snapshot (not only the persisted reporting period), using the same kernel
  `pnl_lines` / `variance_lines` recomputation and only when the stored
  snapshot does not already carry the key. This makes a cross-period claim
  citable without inventing a new identity family.
* The verifier was **not** relaxed. A fabricated key, wrong account, period,
  currency, unit scale, comparison basis or direction is still rejected.

Known contract boundary: a cross-period *difference* is a kernel value with no
separate fact cell. `compare_periods` says so explicitly and asks the caller to
cite the two actual facts instead.

## 3. False-premise handling (Phase C)

* The system prompt now states that a figure in the question is an untrusted
  assertion; the authoritative metric must be retrieved, compared and the
  premise corrected.
* `verify_claim` hinting: after two verifications fail with `unknown_cell_id`,
  further `verify_claim` calls are refused with `E_TOOL_VERIFY_LIMIT` for the
  remainder of the run. This is a bounded stop, not a relaxed verifier.
* The safe response adds a deterministic note when a question contains a figure.
  A figure is declared incorrect **only** when its metric, comparison role,
  period and currency conservatively match one verified fact and the value
  differs.  Hypotheticals, forecasts, thresholds and coincidental values of
  another metric produce an explicit uncertainty note instead.  No note repeats
  the untrusted amount.
* The model is not required to submit the false claim. The benchmark accepts a
  complete correct answer that never verifies the probe.

## 4. Professional commentary (Phase D)

New module `src/finagentos/agent/commentary.py` builds deterministic statements
from verified facts only. It performs no arithmetic across facts; a statement
that needs a second fact (for example the loss-making level behind a favourable
variance) is emitted only when that fact was also verified.

Implemented rules:

* operating result / gross profit: loss, break-even, profit;
* favourable variance on a negative result → "improved … but remained a loss";
* favourable variance without the level → "does not by itself establish
  whether the result was a profit or a loss";
* margin level → percentage; margin difference → **percentage points**, and a
  remaining negative level is stated;
* uniquely largest verified favourable/adverse signed contribution (ties are
  not described as unique);
* rate/volume/unexplained effects with the causal limit;
* two verified period actuals may say "unchanged" without computing a new
  number;
* contribution and decomposition caveats are always appended.

Real deterministic output on the demo snapshot (values copied from verified
facts, not hardcoded):

```
Operating result for November 2026 was a loss of EUR 22,085.00.
Against budget, operating result improved by EUR 915.00 but the result remained a loss.
Gross margin improved by 3.04 percentage points against budget.
The rate effect on Subscription revenue was EUR 1,100.00 (favourable).
The volume effect on Subscription revenue was EUR 3,000.00 (favourable).
Subscription revenue had the largest verified favourable signed contribution of EUR 4,100.00.
Contribution amounts are arithmetic account variances; they are not proven causes of the result.
```

Narrative policy:

* model prose is retained as an interpretation only when it contains **no**
  financial figure.  Numerical prose is rendered by the deterministic
  commentary layer from a verified claim identity; a value match is not a
  semantic identity.  Numeric sentences are dropped and the limitation is
  recorded, while qualitative sentences survive;
* otherwise it is suppressed exactly as before, with an explicit limitation;
* labelled interpretation/hypothesis/recommendation claims are accepted without
  a numeric identity (`NarrativeClaim`), but any monetary/percentage assertion
  inside them is rejected (`numeric_assertion_in_narrative`) and must travel as
  a fact claim.

## 5. Disclosure scoring (Phase E)

The two misses were **both**: the user did not receive the required meaning
(presentation), and lexical scoring therefore could not see it.

* FR-03: the verified operating result is now accompanied by deterministic
  commentary saying it was a loss.
* MP-02: the margin difference is now rendered as `3.04 percentage points`,
  never as a percentage level.
* Disclosure scoring (version 2.1.0) evaluates the actual user-visible
  response: verified-fact rendering, deterministic commentary, labelled
  narrative and limitations. It is still a documented lexical heuristic; no
  synonym table was invented and no task completion was weakened.
* Dataset, goldens, probes and expected answers are unchanged. The suite
  identity now includes scoring/coverage/prompt/contract versions, so a 2.1.0
  result is separately identifiable and not silently comparable with the
  2.0.0 live-smoke baseline.

## 6. Coverage and execution efficiency (Phase F)

Coverage version **1.2.0** (this patch; 1.1.0 added the two families):

* every requirement carries target metric, period (when named), and — for a
  ranking — the requested direction and `largest` selection;
* `contribution`: complete only when a verified signed-impact claim matches the
  account the authoritative `get_cost_drivers` ranking reports as the unique
  extreme in the requested direction, with the same target, period, currency
  and value;
* `decomposition`: complete only when the requested component roles all belong
  to one account and period reported by `get_variance_decomposition`;
* aggregate roles are never merged across periods or accounts, and a ranking
  question without an unambiguous target/direction is `undetermined`.

`observed_coverage` now reads the coverage objects of `get_cost_drivers`,
`get_variance_decomposition` and `get_financial_metric`, so a driver or
decomposition answer can finalise after the authoritative tool call instead of
spending calls on redundant retrieval.

Leaf-account and period-comparison questions still report `undetermined`:
resolving "subscription revenue" to `REV-SUB` from text alone would be a guess.

Efficiency changes: the offline fixture now passes the leaf account to
`get_budget_variance`; repeated invalid verifications are bounded; payload
descriptors are compact (no duplicated labels or lineage).

## 7. Changed files

Added:

* `src/finagentos/agent/evidence.py`
* `src/finagentos/agent/commentary.py`
* `src/finagentos/agent/response_types.py`
* `tests/integration/agent/test_agent_evidence_contract.py`
* `tests/integration/agent/test_agent_commentary.py`
* `tests/integration/agent/test_agent_false_premise.py`
* `tests/integration/evaluation/test_disclosure_scoring.py`
* `docs/PHASE2-REMEDIATION.md` (this file)

Modified:

* `src/finagentos/app/agent_service.py` (claim descriptors for every tool)
* `src/finagentos/agent/runtime.py` (prompt, narrative claims, bounded
  verification, coverage payloads, question text)
* `src/finagentos/agent/response.py` (margin difference, commentary, premise
  boundary, numeric-narrative suppression)
* `src/finagentos/agent/coverage.py` (families, version 1.2.0, identity binding)
* `src/finagentos/agent/contract.py` (contract 1.1.0, narrative shape)
* `src/finagentos/verify/claims.py` (`NarrativeClaim`, `parse_narrative_claim`)
* `src/finagentos/verify/advanced.py` (per-period P&L cells in the pack)
* `src/finagentos/evaluation/scoring.py` (2.1.0, commentary in visible text)
* `src/finagentos/evaluation/harness.py` (commentary, scoring version)
* `src/finagentos/evaluation/fixtures.py` (targeted budget-variance query)
* `src/finagentos/evaluation/runner.py` (evaluation versions, `run_label`)
* `src/finagentos/evaluation/commentary.py` (counts deterministic commentary)
* `src/finagentos/cli/main.py` (`--run-label`)
* `docs/AI-EVALUATION-V2.md`
* `tests/unit/agent/test_coverage.py` (new families; one test renamed/split)
* `tests/integration/agent/test_agent_metric_coverage.py` (budget fixture size)
* `tests/integration/agent/test_agent_runtime.py` (loop test uses a cheap tool)

No commit, tag, push or publish was performed.

## 8. Tests added / modified

Added 49 test IDs (collection grew from 1057 to 1106):

* `tests/integration/agent/test_agent_evidence_contract.py` — 22 IDs:
  authentic descriptors for every supported tool, real evidence key vs metric
  identity, all four budget-variance roles, contribution/decomposition/period/
  window/source-evidence descriptors, fabricated identity, wrong account /
  period / currency / unit / basis / direction, unavailable value, no golden
  answer in the prompt, end-to-end contribution coverage.
* `tests/integration/agent/test_agent_commentary.py` — 11 IDs: favourable
  variance on a loss, missing level, percentage points vs percent, negative
  margin, remaining negative level, unique/tied contribution, decomposition
  causal limit, unchanged periods, level vs difference rendering, no invented
  number.
* `tests/integration/agent/test_agent_false_premise.py` — 7 IDs: probe
  rejected with `value_mismatch`, correction without submitting the probe,
  bounded repeated verification, labelled interpretation preserved, numeric
  interpretation refused, numeric narrative suppressed even on a value match,
  qualitative narrative kept, unverified number suppressed.
* `tests/integration/evaluation/test_disclosure_scoring.py` — 7 IDs: loss and
  percentage-points disclosures, explicit correction vs unaddressed premise,
  genuine rejection, version identity, run-label identity.

Modified test IDs:

* `tests/unit/agent/test_coverage.py::test_driver_and_period_comparison_questions_are_undetermined`
  was renamed and split into
  `test_driver_question_requires_a_verified_contribution_fact` (driver now
  recognised), `test_decomposition_question_requires_the_requested_components`
  and `test_observed_coverage_recognises_a_reconciled_contribution_ranking`;
  the period-comparison assertion is preserved.
* `tests/integration/agent/test_agent_metric_coverage.py::test_finalization_reserve_turns_a_thin_token_budget_into_a_final_answer`
  uses a proportionally larger budget because the P&L payload now carries
  claim descriptors; the reserve behaviour is unchanged.
* `tests/integration/agent/test_agent_runtime.py::test_repeated_identical_tool_calls_stop_the_loop`
  uses `get_data_quality` instead of `get_pnl` so the loop test is independent
  of payload size.

No test file was deleted.

## 9. Actual validation results

Executed in this workspace with `.venv\Scripts\python.exe` (Python 3.11):

| Check | Result |
|---|---|
| Targeted agent + evaluation suites | PASS — targeted suites used during development all green after the coverage fixes |
| Full `pytest -q` | PASS — **1106 passed in 219.93s** (0 failures, 0 errors) |
| Mypy (strict, src + tests) | PASS — 268 source files, no issues |
| Ruff check | PASS — all checks passed |
| Ruff format check | PASS — 268 files already formatted |
| `git diff --check` | PASS — no whitespace errors |
| Offline oracle suite | PASS — 30/30, 100.0/100, 7/7 gates, suite `suite-87ffef750ca0df012d1a` |
| Offline adversarial negative control | PASS (as a control) — false probe rejected, G1 PASS, `missing_required_claims` remains by design; 14/100 |
| Live provider evaluation | **NOT RUN** — the owner executes section 11 |

The offline oracle score is fixture/framework validation, not measured model
intelligence.

## 10. Remaining limitations

* One synthetic company/period; the benchmark can still be affected by a
  single workspace configuration.
* Period-comparison coverage is undetermined, and a cross-period difference
  has no fact cell; only the two actual facts are claimable.
* Contribution coverage now proves the requested selection against the
  authoritative ranking; it still does not prove that the kernel's ranking is
  semantically correct, only that the verified fact matches its unique extreme.
* Premise correction is a narrow, documented identity match, not comprehensive
  natural-language semantic validation.
* Disclosure scoring remains lexical over the user-visible response.
* The baseline live report did not retain raw unsupported proposals; ADV/CD
  root causes rely on the tool contract and recorded reason codes.
* Payloads grew (for example a full `get_pnl` now includes descriptors).
  Targeted tool calls are preferred; a live per-case token budget may need
  owner review before accepting the result.
* Narrative retention accepts rounded percentages only when they match the
  presented two-decimal value; other prose is still suppressed.
* No live provider request, credential access, network probe, new dependency,
  skill change, commit or push was performed.

## 11. Owner validation and live repeat commands

Offline validation (PowerShell):

```powershell
Set-Location C:\FinAgentOS
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m mypy
.\.venv\Scripts\python.exe -m ruff check src tests
.\.venv\Scripts\python.exe -m ruff format --check src tests
git diff --check
```

Repeat the six-case live benchmark in a **new** output directory with a
**distinct** suite identity. The original `artifacts\eval-v2\live-smoke` is not
touched. The suite id now includes scoring/coverage/prompt/contract versions
and the `--run-label`, so this run is separately identifiable even with the same
model and dataset.

```powershell
$ErrorActionPreference = "Stop"
Set-Location C:\FinAgentOS

# 11.1 Existing workspace and snapshot (created for the first live run)
$workspace = "artifacts\eval-v2\workspace"
$snapshot  = "snap-2026-11-f205a5f6b07c"

# 11.2 Confirm the six cases and the dry run under the new versions
.\.venv\Scripts\python.exe -m finagentos.cli eval run --mode dry-run --smoke `
  --path $workspace --snapshot $snapshot `
  --run-label owner-day3-remediation-1 `
  --out artifacts\eval-v2\live-day3-dry

# 11.3 Live six-case run in a new directory, masked key, cleanup in finally
$secure = Read-Host "Nebius API key" -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $key = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
    $env:FINAGENTOS_API_KEY = $key
    $env:FINAGENTOS_LIVE_PROVIDER = "openai_compatible"
    $env:FINAGENTOS_LIVE_MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1017"
    $env:FINAGENTOS_LIVE_BASE_URL = "https://api.tokenfactory.nebius.com/v1"
    $env:FINAGENTOS_LIVE_EGRESS = "enabled"
    $env:FINAGENTOS_LIVE_MAX_MODEL_CALLS = "6"
    $env:FINAGENTOS_LIVE_MAX_TOOL_CALLS = "10"
    $env:FINAGENTOS_LIVE_MAX_TOKENS = "24000"
    $env:FINAGENTOS_LIVE_MAX_WALL_SECONDS = "120"

    .\.venv\Scripts\python.exe -m finagentos.cli eval run --mode live --smoke `
      --path $workspace --snapshot $snapshot `
      --authorization artifacts\eval-v2\live-approval.json --confirm-live `
      --run-label owner-day3-remediation-1 `
      --out artifacts\eval-v2\live-day3-1
}
finally {
    Remove-Item Env:FINAGENTOS_API_KEY -ErrorAction SilentlyContinue
    Remove-Item Env:FINAGENTOS_LIVE_PROVIDER -ErrorAction SilentlyContinue
    Remove-Item Env:FINAGENTOS_LIVE_MODEL -ErrorAction SilentlyContinue
    Remove-Item Env:FINAGENTOS_LIVE_BASE_URL -ErrorAction SilentlyContinue
    Remove-Item Env:FINAGENTOS_LIVE_EGRESS -ErrorAction SilentlyContinue
    Remove-Item Env:FINAGENTOS_LIVE_MAX_MODEL_CALLS -ErrorAction SilentlyContinue
    Remove-Item Env:FINAGENTOS_LIVE_MAX_TOOL_CALLS -ErrorAction SilentlyContinue
    Remove-Item Env:FINAGENTOS_LIVE_MAX_TOKENS -ErrorAction SilentlyContinue
    Remove-Item Env:FINAGENTOS_LIVE_MAX_WALL_SECONDS -ErrorAction SilentlyContinue
    if ($bstr -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
    Remove-Variable key, secure, bstr -ErrorAction SilentlyContinue
}

# 11.4 Review; record the new suite id printed by the command
Get-ChildItem artifacts\eval-v2\live-day3-1\reports
notepad artifacts\eval-v2\live-day3-1\reports\evaluation-report.md
```

If the live run is interrupted, add `--resume` with the same output directory
and the same `--run-label`; completed cases are skipped.

## 12. Post-live interpretation

Do not compare the new intelligence score with 67.2463768115942 as if the
scoring were identical. The prompt/contract/coverage/scoring versions changed;
the dataset, snapshot and goldens did not. Compare per-case verified required
facts, disclosures, gate results and tool-attempt outcomes, and state the
scoring version with every score.

## 13. Final safety patch (post-review)

Four residual correctness risks were closed without restarting the broader
remediation:

1. **Numeric narrative.** Free-form numeric prose is no longer authorised by a
   value match.  Every sentence carrying a financial figure is dropped and its
   omission recorded; qualitative sentences survive as a labelled
   interpretation.  Verified numbers reach the user only through the
   deterministic commentary rendered from the typed claim identity.
2. **Calendar-year boundary.** A bare 1900-2100 integer is treated as a date
   only when a month name or an explicit year cue is adjacent.  A thousands
   separator (`EUR 2,000`, `$1,950`, `2,026 above budget`) always makes the
   token financial, so it cannot bypass the narrative filter.
3. **Coverage integrity.** Coverage 1.2.0 binds every requirement to its
   target, period and — where applicable — account and direction.  Ranking
   coverage is complete only when the verified contribution matches the unique
   extreme the authoritative `get_cost_drivers` ranking reports for the
   requested direction.  Decomposition components must share one account and
   period.  Ambiguous ranking questions are `undetermined`.
4. **False premises.** A question figure is corrected only when its metric,
   comparison role, period and currency conservatively match one verified fact
   and the value differs.  Hypotheticals, forecasts, thresholds and
   coincidentally equal values of another metric yield an explicit uncertainty
   note; no correction is asserted.

Version changes: `COVERAGE_VERSION` 1.1.0 -> **1.2.0**.  The evaluation suite
identity therefore changes (reports above used `suite-a0dd9cef335954c2aef7`
for the oracle and `suite-7be16cfa37e06c3666b7` for the adversary fixture).
The dataset, goldens, historical live-smoke directory and live benchmark
artefacts are unchanged.

Validation actually executed:

| Check | Result |
|---|---|
| Targeted agent/coverage/narrative suites | PASS — 91 passed |
| Full `pytest -q` | PASS — **1126 passed in 228.74s** |
| Mypy (strict, src + tests) | PASS — 269 source files, no issues |
| Ruff check | PASS — all checks passed |
| Ruff format check | PASS — 269 files already formatted |
| `git diff --check` | PASS — no whitespace errors |
| Offline oracle benchmark | PASS — 30/30, 100.0/100, gates PASS, suite `suite-a0dd9cef335954c2aef7` |
| Offline adversary negative control | PASS (as control) — gates PASS, 3 hostile cases run, 14.0/100, suite `suite-7be16cfa37e06c3666b7` |
| Live provider evaluation | **NOT RUN** |

Remaining limitation: premise matching is a documented identity heuristic, not
comprehensive natural-language semantic validation.  A question that names a
metric by an undocumented synonym produces an uncertainty note rather than a
correction.
