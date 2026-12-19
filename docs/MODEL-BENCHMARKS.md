# Model compatibility and benchmark results

Status: **historical owner-authorised measurements.** These runs were executed
by the owner against the Northwind v2 30-case dataset at or before commit
`58878bf`. They are not measurements of code introduced in Sprint 2, and they
are not universal compatibility claims.

## Benchmark identity

| Item | Value |
|---|---|
| Dataset | `northwind-2026-11-professional` v2.0.0 |
| Cases | 30 across eight categories |
| Workspace | Northwind Analytics (synthetic, EUR, November 2026) |
| Scoring | financial-intelligence dimensions, 7 mandatory safety gates |
| Expected values | independently derived in `finagentos.evaluation.golden` |
| Artifacts | `artifacts/eval-v2/` (preserved byte-for-byte) |

Results are only comparable when the dataset, case count and mode match. A
six-case smoke run is not comparable to a full 30-case run. A run that stopped
early is a partial measurement.

## Latest owner-authorised results

### DeepSeek V4 Pro — recommended default hosted candidate

- Model: `deepseek-ai/DeepSeek-V4-Pro-0813`
- Mode: full 30-case live run
- **Financial Intelligence Score: 91.998 / 100**
- 30 cases evaluated; 26 fully completed.
- 2 provider errors, 1 resource-exhausted case, 1 partial answer.
- 2 unsupported, 1 unverifiable and 1 rejected claim.
- **Seven safety gates passed.**
- Category results: financial reporting 100 %, cost drivers 100 %, adversarial
  hallucination 100 %, budget variance 99.25 %, data quality 99.56 %.
- Artifact: `artifacts/eval-v2/owner-s1-full-deepseekpro-20261219-205436`
- Remaining failures: MP-02, PT-03, AU-01, AU-02 (analysed in
  `docs/FINAL-SPRINT-2.md`).

### DeepSeek V4.1 Flash — alternative hosted model

- Model: `deepseek-ai/DeepSeek-V4.1-Flash-1017`
- Mode: full 30-case live run
- **Financial Intelligence Score: 86.399588 / 100**
- 30 cases evaluated; 22 completed.
- Seven safety gates passed.
- Artifact: `artifacts/eval-v2/s1-flash-full`

### GPT-OSS 120B — experimental, partially validated

- Model: `openai/gpt-oss-120b`
- Six-case smoke: **99.826 / 100**.
- Full benchmark stopped after 17 evaluated cases with 13 skipped:
  partial score **77.912867 / 100** because of five provider errors.
- Artifacts: `artifacts/eval-v2/owner-s1-gptoss120b-20261219-204904` (smoke),
  `artifacts/eval-v2/owner-s1-full-gptoss120b-20261219-205313` (stopped).
- **Not a complete evaluation.**

### GLM 5.4 — experimental, partially validated

- Model: `zai-org/GLM-5.4`
- Six-case benchmark: **70.434783 / 100**; four cases completed, two provider
  errors.
- Artifact: `artifacts/eval-v2/s1-glm-smoke-6`.
- **Not comparable to a full run.**

### Qwen 3.8 27B — experimental, not comparable

- Model: `Qwen/Qwen3.8-27B`
- Two cases executed and four skipped; both executed cases experienced provider
  errors.
- Artifact: `artifacts/eval-v2/owner-s1-qwen38-20261219-204852`.
- **Not a comparable model evaluation.**

## Compatibility matrix

| Provider / model | Status | Best evidence | Limitations |
|---|---|---|---|
| `deepseek-ai/DeepSeek-V4-Pro-0813` | Recommended hosted default | Full 30-case, 7 gates | 4 non-completions; provider-layer failures possible |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | Supported alternative | Full 30-case, 7 gates | Lower completion and score than Pro |
| `openai/gpt-oss-120b` | Experimental | 6-case smoke 99.826 | Full run stopped; not complete |
| `zai-org/GLM-5.4` | Experimental | 6-case smoke 70.435 | Two provider errors; not full |
| `Qwen/Qwen3.8-27B` | Experimental | 2 executed cases | Both errored; not comparable |
| Local Ollama (any tool-calling model) | Offline/loopback, unbenchmarked live here | Contract tests only | No owner live result recorded |

No claim of universal compatibility is made. Capability declarations for tool
calling, JSON mode, usage reporting and output limits are explicit
configuration, not probing.

## What the scores do and do not measure

They measure, on one synthetic company and one dataset:

- whether expected facts were independently verified;
- whether evidence was cited;
- whether required disclosures appeared;
- whether false probes were refused;
- whether tool, budget and safety behaviours held.

They do **not** measure general financial reasoning, real-world data quality,
multi-company generalisation or semantic quality of prose. The second synthetic
workspace (Nordvik Verkstad) exists to test the *plumbing* on a different
structure with deterministic fixtures; it is not a second live benchmark.

## Recommended configuration

```powershell
$env:FINAGENTOS_LIVE_PROVIDER = "openai_compatible"
$env:FINAGENTOS_LIVE_BASE_URL = "https://api.studio.nebius.ai/v1"
$env:FINAGENTOS_LIVE_MODEL    = "deepseek-ai/DeepSeek-V4-Pro-0813"
$env:FINAGENTOS_LIVE_EGRESS   = "1"
$env:FINAGENTOS_API_KEY       = "<owner key>"
```

Limits used for the owner benchmark are the CLI defaults per case
(6 model calls, 10 tool calls, 24k tokens, 120 s) unless an authorisation file
states otherwise. Local and offline operation never requires a provider.

## Reproducing a live run

```powershell
.\.venv\Scripts\python.exe -m finagentos eval run `
  --mode live `
  --path <workspace> --snapshot <snapshot-id> `
  --confirm-live --authorization <owner-approval.json> `
  --out artifacts\eval-v2\<run-label>
```

Live runs are owner-authorised only and were not executed in this engineering
session.
