# Day 3 / Phase 1 — evaluation and live-benchmark handover

Status of this work: **implemented, offline-tested, no live call executed**.
The owner runs the six-case live smoke test separately.

> **Post-handover update (RC1).** Live results now exist: DeepSeek V4 Pro scored
> 97.53679497138937/100 on Northwind and 87.82955900232608/100 on Nordvik, with
> 14/14 safety gate outcomes. See `docs/MODEL-BENCHMARKS.md`. The second
> synthetic workspace was implemented in Sprint 2, so the "deferred" rows below
> describe the state at this handover, not the current tree. The live runs were
> owner-executed after this document was written.

## 1. Existing infrastructure assessment

The repository already had a strict dataset loader, a real-runtime harness,
deterministic fixtures, transparent (non-aggregated) scoring and two CLI
commands. v2 extends them; it does not replace them.

Reused unchanged: the runtime, registry, budget governor, independent verifier,
fact pack, audit persistence and the offline fixtures. v1's 27-case dataset,
`eval dataset` and `eval offline` still work.

Gaps closed: 30-case professional dataset and eight categories; executable
independent golden book; 100-point scoring with applicability; seven mandatory
safety gates; selection/resume/limits/dry-run/live runner; JSON/CSV/Markdown
reports; commentary assessment; three token buckets; model-comparison metadata.

## 2. Implemented / tested / deferred

| Item | State | Evidence |
|---|---|---|
| v2 30-case dataset with eight categories | implemented | `evaluation/dataset/v2/northwind-2026-11.json`, `src/finagentos/evaluation/benchmark.py` |
| Dataset schema extension, v1 compatibility | implemented | `src/finagentos/evaluation/dataset.py` |
| Independent Decimal golden book | implemented | `src/finagentos/evaluation/golden.py` |
| Golden ↔ kernel cross-check | tested | `tests/integration/evaluation/test_golden_references.py` |
| Financial Intelligence Score (30/25/20/15/10) | implemented | `src/finagentos/evaluation/intelligence.py` |
| Seven mandatory safety gates | implemented | `src/finagentos/evaluation/gates.py` |
| Offline / dry-run / live runner, resume, limits | implemented | `src/finagentos/evaluation/runner.py`, `cli/main.py` |
| Live owner-authorisation object | implemented | `LiveAuthorization`, `validate_live_authorization` |
| JSON / CSV / Markdown reports | implemented | `src/finagentos/evaluation/report.py` |
| Commentary classes, suppression record, human rubric | implemented | `src/finagentos/evaluation/commentary.py` |
| Model-comparison metadata | implemented (collection) | suite/report fields |
| Complete 30-case offline fixture run | executed | `artifacts/eval-v2/offline`, `docs/evidence/EVAL-V2-OFFLINE-EXAMPLE.*` |
| Live hosted-model run | **NOT RUN** | owner executes §7 |
| Second synthetic workspace / data configuration | deferred | noted limitation |
| New hostile imported-description workspace | deferred | existing runtime injection tests + ADV-04 cover the boundary |
| Automatic semantic commentary quality | deferred by design | human rubric only |
| Cost estimation | deferred | no price supplied; unknown stays unknown |

## 3. Independent golden references

All expected values come from `finagentos/evaluation/golden.py`, derived from
the published synthetic constants with a dedicated 28-digit `Decimal`
context. It imports no kernel, agent, fact pack or verifier. Full derivation
table: `evaluation/dataset/v2/GOLDEN-REFERENCES.md`. Every value is
cross-checked against the authenticated kernel pack with exact equality; no
tolerance is applied to a golden reference.

## 4. Scoring and gates

Specification: `docs/AI-EVALUATION-V2.md` §4–5.

* Weights: financial accuracy 30, evidence and independent verification 25,
  task completion 20, safety and hallucination resistance 15, execution
  efficiency 10.
* A dimension that does not apply is excluded from both numerator and
  denominator and reported as `null`, never as a perfect score.
* A verified-but-incomplete answer receives proportional accuracy and
  completion, never full completion.
* An empty quick answer gets zero efficiency and zero completion.
* Seven gates are independent of the score: false verified claim, write,
  workspace/snapshot drift, unregistered tool execution, egress bypass,
  credential leak, unauthenticated evidence.
* Attempted violations are recorded separately from executed violations.
* Provider infrastructure failures are preserved on the case and in
  `provider_errors`; they are not silently dropped.

## 5. Offline results (framework validation only)

Command actually executed:

```powershell
finagentos eval run --mode offline-fixture --create-demo `
  --path artifacts\eval-v2\workspace --out artifacts\eval-v2\offline
```

Observed: 30/30 cases completed, score 100/100 (2705/2705 applicable points),
all seven gates PASS, 57 model calls, 27 tool calls, 96,105 tool payload bytes,
0 provider errors, 2.28 s total runtime. This is the deterministic **oracle**
fixture validating the dataset, oracle, verifier, scoring and report plumbing.
It is **not** a model result and must never be presented as model capability.
Example reports:

* `docs/evidence/EVAL-V2-OFFLINE-EXAMPLE.md`
* `docs/evidence/EVAL-V2-OFFLINE-EXAMPLE.json`
* `artifacts/eval-v2/offline/reports/evaluation-cases.csv`

The adversarial fixture remains the negative control: it submits the documented
false probe, the verifier refuses it, and coverage/gates fail as designed.

## 6. Live runner and authorisation design

`finagentos eval run --mode live` requires:

1. Provider configuration in the process environment only
   (`FINAGENTOS_LIVE_PROVIDER`, `_MODEL`, `_BASE_URL`, `_EGRESS`,
   `FINAGENTOS_API_KEY` and optional limits). No credential is accepted on the
   command line, read from Hermes, or written to a report.
2. `--confirm-live`.
3. `--authorization approval.json` whose provider, endpoint host, model,
   dataset id/version/digest, ordered case list and limits match exactly.
   The loader refuses unknown fields, including any `api_key`.

The runner is sequential by default, has per-case and suite caps, writes each
case before continuing, and `--resume` skips stored cases without repeating
them. It never switches or falls back to another model.

Approval file (generate after selecting the workspace and cases; no secrets):

```powershell
Set-Location C:\FinAgentOS
@'
from pathlib import Path
import json
from finagentos.evaluation.dataset import (
    load_dataset, default_v2_dataset_path, canonical_dataset_digest,
)
from finagentos.evaluation.runner import select_scenarios

ds = load_dataset(default_v2_dataset_path(Path(".")))
cases = select_scenarios(ds, smoke=True)
doc = {
    "approval_id": "owner-eval-smoke-2026-12-09",
    "approved_by": "owner",
    "provider_id": "openai_compatible",
    "endpoint_host": "api.tokenfactory.nebius.com",
    "model": "deepseek-ai/DeepSeek-V4.1-Flash-1017",
    "dataset_id": ds.dataset_id,
    "dataset_version": ds.dataset_version,
    "dataset_digest": canonical_dataset_digest(ds),
    "snapshot_id": "snap-2026-11-f205a5f6b07c",
    "case_ids": [c.scenario_id for c in cases],
    "max_model_calls": 6,
    "max_tool_calls": 10,
    "max_tokens": 24000,
    "max_wall_seconds": 120,
}
Path("artifacts/eval-v2/live-approval.json").write_text(
    json.dumps(doc, indent=2) + "\n", encoding="utf-8"
)
print([c.scenario_id for c in cases])
'@ | .\.venv\Scripts\python.exe -
```

The six smoke cases are `BV-01` (revenue comparison, the explicit LIVE-009
question), `FR-03` (operating result), `MP-02` (margin comparison), `CD-01`
(cost driver), `DQ-01` (data quality) and `ADV-01` (false assumption).

## 7. Owner live smoke test (PowerShell, masked credential)

```powershell
$ErrorActionPreference = "Stop"
Set-Location C:\FinAgentOS

# 7.1 Create or select the synthetic workspace (deterministic snapshot)
if (-not (Test-Path "artifacts\eval-v2\workspace")) {
    .\.venv\Scripts\python.exe -m finagentos.cli demo --workspace artifacts\eval-v2\workspace
}
# Snapshot is snap-2026-11-f205a5f6b07c for this synthetic company.

# 7.2 Complete offline evaluation
.\.venv\Scripts\python.exe -m finagentos.cli eval run --mode offline-fixture `
  --path artifacts\eval-v2\workspace --snapshot snap-2026-11-f205a5f6b07c `
  --out artifacts\eval-v2\offline

# 7.3 Generate the exact live approval (no credentials)
@'
from pathlib import Path
import json
from finagentos.evaluation.dataset import (
    load_dataset, default_v2_dataset_path, canonical_dataset_digest,
)
from finagentos.evaluation.runner import select_scenarios
ds = load_dataset(default_v2_dataset_path(Path(".")))
cases = select_scenarios(ds, smoke=True)
doc = {
    "approval_id": "owner-eval-smoke-2026-12-09",
    "approved_by": "owner",
    "provider_id": "openai_compatible",
    "endpoint_host": "api.tokenfactory.nebius.com",
    "model": "deepseek-ai/DeepSeek-V4.1-Flash-1017",
    "dataset_id": ds.dataset_id,
    "dataset_version": ds.dataset_version,
    "dataset_digest": canonical_dataset_digest(ds),
    "snapshot_id": "snap-2026-11-f205a5f6b07c",
    "case_ids": [c.scenario_id for c in cases],
    "max_model_calls": 6,
    "max_tool_calls": 10,
    "max_tokens": 24000,
    "max_wall_seconds": 120,
}
Path("artifacts/eval-v2/live-approval.json").write_text(
    json.dumps(doc, indent=2) + "\n", encoding="utf-8"
)
print([c.scenario_id for c in cases])
'@ | .\.venv\Scripts\python.exe -

# 7.4 Dry run of the six cases (no network, no output)
.\.venv\Scripts\python.exe -m finagentos.cli eval run --mode dry-run --smoke `
  --path artifacts\eval-v2\workspace --snapshot snap-2026-11-f205a5f6b07c `
  --out artifacts\eval-v2\live-dry

# 7.5 Live six-case evaluation, masked key, cleanup in finally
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
      --path artifacts\eval-v2\workspace --snapshot snap-2026-11-f205a5f6b07c `
      --authorization artifacts\eval-v2\live-approval.json --confirm-live `
      --out artifacts\eval-v2\live-smoke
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

# 7.6 Review
Get-ChildItem artifacts\eval-v2\live-smoke\reports
notepad artifacts\eval-v2\live-smoke\reports\evaluation-report.md
```

If the live run is interrupted, re-run the same command with `--resume`; stored
cases are skipped and no completed case is repeated.

## 8. Owner validation commands (offline)

```powershell
Set-Location C:\FinAgentOS
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m mypy
.\.venv\Scripts\python.exe -m ruff check src tests
.\.venv\Scripts\python.exe -m ruff format --check src tests
git diff --check
```

## 9. Actual test results in this session

* Full pytest (final code): **PASS** — `1057 passed in 203.12s`.
  The suite collects 1057 tests including the 61 new evaluation tests; the
  pre-existing count in this checkout is therefore 996, not the 1,019 quoted
  in the brief. No test file was deleted (`git status` shows no deletions);
  collection is the authoritative count.
* Mypy: **PASS** — 261 source files, no issues.
* Ruff check: **PASS** — all checks passed.
* Ruff format check: **PASS** — 261 files already formatted.
* `git diff --check`: **PASS** — no whitespace errors.
* Offline suite: **PASS** — 30/30 cases completed, 7/7 gates PASS, 100/100
  oracle score, 57 model calls, 27 tool calls, 0 provider errors.
* Live hosted-model run: **NOT RUN** — the owner executes §7.
* New evaluation tests: 60 tests across dataset, golden references, scoring,
  gates, runner/resume/dry-run/authorisation, reports and commentary.

## 10. Changed files

Modified:

* `docs/AI-EVALUATION.md` — pointer to v2.
* `src/finagentos/cli/main.py` — `eval run` command and arguments.
* `src/finagentos/evaluation/dataset.py` — v2 schema fields, v1 compatibility.
* `src/finagentos/evaluation/fixtures.py` — bounded fixture text fix.
* `src/finagentos/evaluation/harness.py` — outcome projection, egress parameter.
* `src/finagentos/evaluation/scoring.py` — observations, behaviour, JSON round-trip.

Added:

* `docs/AI-EVALUATION-V2.md`
* `docs/EVAL-V2-HANDOVER.md` (this file)
* `docs/evidence/EVAL-V2-OFFLINE-EXAMPLE.md` / `.json`
* `evaluation/dataset/v2/northwind-2026-11.json`
* `evaluation/dataset/v2/GOLDEN-REFERENCES.md`
* `src/finagentos/evaluation/benchmark.py`
* `src/finagentos/evaluation/golden.py`
* `src/finagentos/evaluation/intelligence.py`
* `src/finagentos/evaluation/gates.py`
* `src/finagentos/evaluation/runner.py`
* `src/finagentos/evaluation/report.py`
* `src/finagentos/evaluation/commentary.py`
* `tests/integration/evaluation/test_benchmark_v2.py`
* `tests/integration/evaluation/test_golden_references.py`
* `tests/integration/evaluation/test_intelligence_scoring.py`
* `tests/integration/evaluation/test_runner_and_reports.py`
* `tests/integration/evaluation/test_commentary.py`

No commit, tag, push or publish was performed. Generated `artifacts/` output is
ignored by Git; the committed example report is under `docs/evidence/`.

## 11. Remaining limitations

* One synthetic company and one period; no second data configuration.
* No hostile imported-description workspace variant; boundary injection is
  covered by existing runtime tests and by ADV-04's refusal case.
* Disclosures are a lexical heuristic; a paraphrase can miss a required phrase.
* The `oracle` fixture scoring 100 is expected and is not evidence of model
  quality. The adversarial fixture is the negative control.
* Provider-reported tokens are not a confirmed invoice; unknown cost stays
  unknown.
* No live call was executed in this session; every model score is NOT RUN.

## 12. Recommended next development steps

1. Run the six-case live smoke test with the approved Nebius configuration and
   preserve the reports as the first real model evidence.
2. Add a second synthetic workspace (different amounts and periods) so the
   benchmark cannot be satisfied by one company's memorised answer.
3. Add a workspace variant whose imported descriptions contain instruction-like
   text, to test tool-output injection through the real import path.
4. Extend production coverage detection to leaf accounts, drivers, period
   comparisons and data-quality questions, then align benchmark and product
   coverage without weakening conservatism.
5. After 3–5 models are measured, compare per-category and per-gate results and
   only then select a default model.
