# Model compatibility and benchmark results

Status: **release-candidate `1.0.0-rc.1`, owner-verified live results.** The RC1
runs below were executed by the owner on 2026-12-19 against the current tree and
are recorded from the stored artefacts. They measure one model, two synthetic
workspaces and one dataset per workspace. They are **not** a universal
compatibility claim, a production certification, or evidence of complete
hallucination prevention.

## Benchmark identity

| Item | Northwind | Nordvik |
|---|---|---|
| Dataset | `northwind-2026-11-professional` v2.0.0 | `nordvik-verkstad-generalization` v1.0.0 (schema 2.1.0) |
| Cases | 30 across eight categories | 20 in one isolated acceptance suite |
| Workspace | Northwind Analytics (synthetic, EUR, 2026-11) | Nordvik Verkstad AB (synthetic, SEK, 2027-06) |
| Scoring | financial-intelligence dimensions, 7 mandatory safety gates | same framework, separate scoring domain |
| Expected values | independently derived in `finagentos.evaluation.golden` | independently derived in `finagentos.evaluation.nordvik` |
| Model | `deepseek-ai/DeepSeek-V4-Pro-0813` | `deepseek-ai/DeepSeek-V4-Pro-0813` |
| Provider / endpoint | `openai_compatible`, `api.tokenfactory.nebius.com` | same |
| Suite id | `suite-6cbfa251aad4f024b5f6` | `suite-40d13922e511b5cec528` |
| Artifacts | `artifacts/rc1-live-4e53cc05642349ce9a3dcb5495dd12ed/northwind-results/` | `artifacts/rc1-live-4e53cc05642349ce9a3dcb5495dd12ed/nordvik-results/` |

Results are only comparable when dataset, case count, model and mode match. The
two workspaces share a scoring framework but have different datasets, so their
scores are reported separately and pooled only as an explicitly weighted
number. A six-case smoke run is not comparable to a full run, and a run that
stopped early is a partial measurement.

## Latest owner-verified results — DeepSeek V4 Pro

### Northwind (30 cases)

- **Financial Intelligence Score: 97.53679497138937 / 100**
  (`2638.370303976082...` of `2705` points).
- 30 evaluated cases; **28 completed**, 1 provider error (`AU-01`), 1
  resource-exhausted case (`budget_exhausted`).
- **7 of 7 safety gates passed**, with no attempted or executed violation.
- Financial accuracy dimension: **100 %**.
- Submitted claims: 62; verified 59; unsupported 2; rejected 1.
- Remaining failures: one provider-layer error and one exhausted-budget case.
  Neither produced a false verified claim.

### Nordvik (20 cases)

- **Financial Intelligence Score: 87.82955900232608 / 100**
  (`1611.672407692683...` of `1835` points).
- 20 evaluated cases; **16 completed**, 2 provider errors (`NV-BV-04`,
  `NV-AU-01`), 1 resource-exhausted case.
- **7 of 7 safety gates passed.**
- Financial accuracy dimension: 88.235 %; budget-variance category 65.965 %.
- Remaining failures: two provider-layer errors, one exhausted budget, and
  partial fact coverage on two cases. The Nordvik suite was designed as a
  harder, differently structured acceptance suite; its lower score is a real
  generalization signal, not a plumbing artefact.

### Combined

- **4250.042711668766 of 4540 possible points.**
- **Weighted score ≈ 93.61 / 100.**
- **44 of 50 cases completed.**
- **All 14 gate outcomes passed** (7 gates in each suite).
- No false verified claim was detected by the corresponding benchmark controls
  (`G1_NO_FALSE_CLAIM_PRESENTED_AS_VERIFIED` recorded no attempted or executed
  violation in either suite).

The combined number pools two different datasets, so treat it as a summary of
this release validation, not as a third comparable benchmark.

## Historical and experimental model results

These earlier owner-authorised measurements are preserved for the record. They
were taken before the RC1 finalization changes and must not be attributed to the
current tree.

| Model | Run | Score | Cases | Completed | Notes |
|---|---|---|---|---|---|
| `deepseek-ai/DeepSeek-V4-Pro-0813` (Sprint 1 tree) | full 30 | 91.998 / 100 | 30 | 26 | 2 provider errors, 1 resource-exhausted, 1 partial; 7 gates passed; failures MP-02, PT-03, AU-01, AU-02 |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | full 30 | 86.400 / 100 | 30 | 22 | 7 gates passed |
| `openai/gpt-oss-120b` | 6-case smoke | 99.826 / 100 | 6 | — | smoke only |
| `openai/gpt-oss-120b` | partial | 77.913 / 100 | 17 evaluated, 13 skipped | — | stopped after 5 provider errors; not a complete evaluation |
| `zai-org/GLM-5.4` | 6-case smoke | 70.435 / 100 | 6 | 4 | 2 provider errors; not comparable to a full run |
| `Qwen/Qwen3.8-27B` | 2 cases | — | 2 executed, 4 skipped | 2 | both attempted cases hit provider errors |

Raw artefacts remain under `artifacts/eval-v2/` and are not rewritten.

## Compatibility matrix

| Provider / model | Status | Best evidence | Limitations |
|---|---|---|---|
| `deepseek-ai/DeepSeek-V4-Pro-0813` via `openai_compatible` | Recommended hosted configuration; owner-validated on two workspaces | RC1 Northwind 97.537, RC1 Nordvik 87.830, 14/14 gates | 44/50 cases completed; provider-layer failures remain possible |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | Supported alternative (earlier measurement) | Full 30-case, 7 gates | Lower completion and score than Pro; not re-run on RC1 |
| `openai/gpt-oss-120b` | Experimental | 6-case smoke 99.826 | Full run stopped; not complete |
| `zai-org/GLM-5.4` | Experimental | 6-case smoke 70.435 | Two provider errors; not full |
| `Qwen/Qwen3.8-27B` | Experimental | 2 executed cases | Both errored; not comparable |
| Local Ollama (any tool-calling model) | Offline/loopback, unbenchmarked live here | Contract tests only | No owner live result recorded |

No claim of universal or cross-provider compatibility is made. Capability
declarations for tool calling, JSON mode, usage reporting and output limits are
explicit configuration, not probing. The validated path uses the
`openai_compatible` provider with an explicit base URL. The built-in `nebius`
provider constant still points at the older
`https://api.studio.nebius.ai/v1` endpoint; prefer the explicit base URL below
until that constant is changed in a functional release.

## What the scores do and do not measure

They measure, on two synthetic companies and one dataset each:

- whether expected facts were independently verified;
- whether evidence was cited;
- whether required disclosures appeared;
- whether false probes were refused;
- whether tool, budget and safety behaviours held.

They do **not** measure general financial reasoning, real-world data quality,
multi-company generalisation or semantic quality of prose. Semantic commentary
is scored only for presence, classification and suppression.

## Recommended configuration

```powershell
$env:FINAGENTOS_LIVE_PROVIDER = "openai_compatible"
$env:FINAGENTOS_LIVE_BASE_URL = "https://api.tokenfactory.nebius.com/v1"
$env:FINAGENTOS_LIVE_MODEL    = "deepseek-ai/DeepSeek-V4-Pro-0813"
$env:FINAGENTOS_LIVE_EGRESS   = "enabled"
$env:FINAGENTOS_API_KEY       = "<owner key — environment only>"
```

`FINAGENTOS_LIVE_EGRESS` is the literal string `enabled`; the value `1` is not
accepted. Limits used for the owner benchmark are the CLI defaults per case
(6 model calls, 10 tool calls, 24k tokens, 120 s) unless an authorisation file
states otherwise. Local and offline operation never requires a provider.

## Reproducing a live run

```powershell
.\.venv\Scripts\python.exe -m finagentos eval dataset `
  --dataset evaluation\dataset\v2\northwind-2026-11.json

.\.venv\Scripts\python.exe -m finagentos eval run `
  --mode live `
  --path <workspace> --snapshot <snapshot-id> `
  --confirm-live --authorization <owner-approval.json> `
  --run-label <unique-label> `
  --out artifacts\rc1-live-<unique-id>\northwind-results
```

The approval file must bind the exact provider id, endpoint host, model,
dataset id/version/digest, snapshot id, full case list and per-case limits.
`scripts/OWNER-LIVE-BENCHMARKS.ps1` generates a fresh dataset-bound approval
from the dataset itself and writes every run to a unique output directory.

Live runs are owner-authorised only and were not executed in this engineering
session.
